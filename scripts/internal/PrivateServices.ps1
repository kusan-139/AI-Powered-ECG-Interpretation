# Called by Test-EcgHealth under its single-writer lock. Never stop a Windows process.
$EcgRoot = Split-Path -Parent (Split-Path -Parent $PSScriptRoot)
. (Join-Path $EcgRoot 'scripts\internal\PrivateLoopback.ps1')
function Get-EcgListener([int]$Port) {
    if ($Port -eq 8443) {
        $bindings=Get-EcgGatewayBindings
        if ($bindings -eq 'dual') {return 'relay'}
        if ($bindings -eq 'bridge') {return 'absent'}
        return $bindings
    }
    $listeners=@(Get-EcgListeningSockets $Port)
    if (!$listeners.Count) {return 'absent'}
    if ($listeners.Count -ne 1 -or $listeners[0].LocalAddress -ne '127.0.0.1') {return 'conflict'}
    $process=Get-CimInstance Win32_Process -Filter "ProcessId=$($listeners[0].OwningProcess)" -OperationTimeoutSec 8 -ErrorAction Stop
    if ($Port -eq 8091 -and $process.CommandLine -match ' -m api\.serve --port 8091$' -and
        $process.ExecutablePath -eq (Join-Path $EcgRoot '.runtime/python/python.exe')) {
        $parent=Get-CimInstance Win32_Process -Filter "ProcessId=$($process.ParentProcessId)" -OperationTimeoutSec 8 -ErrorAction Stop
        if ($parent.ExecutablePath -eq (Join-Path $EcgRoot '.venv-local/Scripts/python.exe')) {return 'present'}
    }
    return 'conflict'
}

function Get-EcgGatewayPlan($State,$Listener,[bool]$Recover,[bool]$Paused,[bool]$RelayRetryAllowed=$false) {
    if ($Paused) {return 'paused'}
    if ($Listener -eq 'conflict') {return 'conflict'}
    if ($State -in 'offline','stopped') {
        if ($Listener -ne 'absent') {return 'conflict'}
        if ($Recover) {return 'start'}
    }
    if ($State -eq 'partial' -and $Recover) {return 'repair'}
    if ($State -eq 'healthy' -and $Listener -eq 'absent' -and $Recover -and $RelayRetryAllowed) {return 'republish'}
    if ($State -eq 'healthy' -and $Listener -ne 'relay') {return 'unreachable'}
    return $State
}

# Under health.lock, limit port republishing even when the pinned probe fails.
function Request-EcgRelayRetry([string]$Marker) {
    if (Test-Path -LiteralPath $Marker) {
        $item=Get-Item -LiteralPath $Marker -Force
        if ($item.PSIsContainer -or ($item.Attributes -band [IO.FileAttributes]::ReparsePoint) -or
            $item.LastWriteTimeUtc -gt [DateTime]::UtcNow.AddMinutes(-30)) {return $false}
        $item.LastWriteTimeUtc=[DateTime]::UtcNow
    } else {
        [void](New-Item -Path $Marker -ItemType File -ErrorAction Stop)
    }
    return $true
}

function Start-EcgNativeIfNeeded([bool]$Recover,$Poll=$null) {
    $listener=Get-EcgListener 8091
    if ($listener -ne 'absent' -or !$Recover) {return $listener}
    $venv=Join-Path $EcgRoot '.venv-local/Scripts/python.exe'
    $booting=Get-CimInstance Win32_Process -Filter "Name='python.exe'" -OperationTimeoutSec 6 -ErrorAction Stop |
        Where-Object {$_.ExecutablePath -eq $venv -and $_.CommandLine -match ' -m api\.serve --port 8091$'}
    if ($booting) {return 'starting'}
    . (Join-Path $EcgRoot 'scripts\internal\PrivateTasks.ps1')
    $launcher=Start-Process -FilePath (Get-EcgTaskShell) -WorkingDirectory $EcgRoot -WindowStyle Hidden -PassThru -ArgumentList @(
        '-NoProfile','-NoLogo','-NonInteractive','-File','.\scripts\deployment\Start-EcgStaging.ps1')
    try {
        foreach ($attempt in 1..25) {
            # The persistent launcher may still be loading the models after a cold boot.
            if ($Poll -and ($Poll.offset+$Poll.clock.ElapsedMilliseconds -ge 45000)) {return 'starting'}
            if ($launcher.WaitForExit(1000)) {return 'failed'}
            $listener=Get-EcgListener 8091
            if ($listener -eq 'present') {return 'started'}
            if ($listener -ne 'absent') {return 'conflict'}
        }
        return 'starting'
    } finally {$launcher.Dispose()}
}

function Get-EcgPrivateServices([bool]$Recover,$Poll=$null) {
    $docker=Join-Path $EcgRoot 'scripts\deployment\Invoke-EcgDocker.ps1'
    $pause=Join-Path $EcgRoot '.runtime/staging/https.paused'
    $result=@{recovery=$Recover;native='failed';https=@{state='failed'};restored=$false}
    if ($Poll) {Set-EcgPollStage $Poll native}
    try {$result.native=Start-EcgNativeIfNeeded $Recover $Poll} catch {$result.native='failed'}
    if (Test-Path -LiteralPath $pause) {
        $result.https.state='paused'
        return $result
    }
    try {
        $folder=Join-Path $EcgRoot '.runtime/staging'
        if ($Poll) {
            $idle=Open-EcgColdLock $folder
            if (!$idle) {
                $result.https.state='starting'
                return $result
            }
            $idle.Dispose()
        }
        if ($Poll) {Set-EcgPollStage $Poll inspect}
        $info=& $docker -Action HttpsInspect -Poll $Poll | ConvertFrom-Json
        $bindings=Get-EcgGatewayBindings
        $listener=switch ($bindings) {'dual' {'relay'} 'bridge' {'absent'} default {$bindings}}
        $plan=Get-EcgGatewayPlan $info.state $listener $Recover (Test-Path -LiteralPath $pause)
        if ($plan -eq 'unreachable' -and $Recover) {
            $markerPath=Join-Path $EcgRoot '.runtime/staging/relay-retry.lock'
            $plan=Get-EcgGatewayPlan $info.state (Get-EcgListener 8443) $Recover (Test-Path -LiteralPath $pause) $true
        }
        if ($plan -eq 'start' -and $Poll) {
            Set-EcgPollStage $Poll recovery
            $result.https.state=Start-EcgColdRecovery $folder $Poll
            if ($result.https.state -ne 'healthy') {return $result}
            Set-EcgPollStage $Poll inspect
            $info=& $docker -Action HttpsInspect -Poll $Poll | ConvertFrom-Json
            if ($info.state -ne 'healthy' -or (Get-EcgGatewayBindings) -ne 'dual') {
                throw 'Cold start verification failed.'
            }
            $result.restored=$true
            $result.https=$info
            return $result
        }
        if ($plan -in 'start','repair','republish') {
            if ($Poll) {Start-EcgRecoveryBudget $Poll}
            if ($plan -eq 'republish' -and !(Request-EcgRelayRetry $markerPath)) {
                $result.https.state='unreachable'
                return $result
            }
            if ($plan -in 'repair','republish') {
                # A healthy Linux port can lack its Windows relay after sign-in.
                $null=& $docker -Action HttpsStop -Supervised -Poll $Poll
            }
            $null=& $docker -Action HttpsStart -Supervised -Poll $Poll
            $result.restored=$true
            if ($Poll) {Set-EcgPollStage $Poll inspect}
            $info=& $docker -Action HttpsInspect -Poll $Poll | ConvertFrom-Json
            $plan=Get-EcgGatewayPlan $info.state (Get-EcgListener 8443) $false (Test-Path -LiteralPath $pause)
        }
        if ($plan -eq 'healthy' -and !$result.restored) {
            if ($Recover -and $bindings -ne 'dual') {Start-EcgIPv6}
            $python=Join-Path $EcgRoot '.venv-local/Scripts/python.exe'
            if ($Poll) {
                Set-EcgPollStage $Poll tls
                try {
                    $null=Invoke-EcgMonitorTool $Poll $python @('-I','-B',(Join-Path $EcgRoot 'docker/https_local.py'),'probe') 20000 $Poll.deadlines.tls
                    $result.https=$info
                } catch {$result.https.state='probe_failed'}
            } else {
                $null=& $python -I -B (Join-Path $EcgRoot 'docker/https_local.py') probe 2>$null
                if ($LASTEXITCODE) {$result.https.state='probe_failed'}
                else {$result.https=$info}
            }
        } elseif ($plan -eq 'healthy') {
            # HttpsStart already required the Windows certificate and application probe.
            $result.https=$info
        } else {$result.https.state=$plan}
    } catch {$result.https.state='failed'}
    return $result
}
