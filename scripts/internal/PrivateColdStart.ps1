# One bounded startup for the private HTTPS project, independent of health.lock.
param([switch]$Run,[ValidatePattern('^[0-9a-f]{32}$')][string]$ObservationId)

$EcgRoot = Split-Path -Parent (Split-Path -Parent $PSScriptRoot)
function Open-EcgColdLock([string]$Folder) {
    $file=Join-Path $Folder 'docker-startup.lock'
    if ((Test-Path -LiteralPath $file) -and ((Get-Item -LiteralPath $file -Force).Attributes -band [IO.FileAttributes]::ReparsePoint)) {
        throw 'Invalid startup lock.'
    }
    try {return [IO.File]::Open($file,'OpenOrCreate','ReadWrite','None')}
    catch [IO.IOException] {
        if (($_.Exception.HResult -band 65535) -notin 32,33) {throw}
        return $null
    }
}

function Assert-EcgColdEnabled([string]$Folder) {
    $marker=Join-Path $Folder 'recovery.enabled'
    if ((Test-Path -LiteralPath (Join-Path $Folder 'https.paused')) -or
        !(Test-Path -LiteralPath $marker -PathType Leaf) -or
        ((Get-Item -LiteralPath $marker).Attributes -band [IO.FileAttributes]::ReparsePoint)) {
        throw 'Private recovery disabled or paused.'
    }
}

function Wait-EcgColdRelay {
    foreach ($attempt in 1..9) {
        $binding=Get-EcgGatewayBindings
        if ($binding -eq 'relay') {return $true}
        if ($binding -ne 'absent') {throw 'Unexpected Windows listener during startup.'}
        if ($attempt -lt 9) {Start-Sleep -Milliseconds 750}
    }
    return $false
}

function Invoke-EcgColdAction($Action,$Poll) {
    & (Join-Path $EcgRoot 'scripts\deployment\Invoke-EcgDocker.ps1') -Action $Action -Supervised -Poll $Poll
}

function Invoke-EcgColdRecovery($Folder,$Poll) {
    $Poll.deadlines=@{inspect=540000;tls=510000}
    Assert-EcgColdEnabled $Folder
    Set-EcgPollStage $Poll inspect
    $before=Invoke-EcgColdAction HttpsInspect $Poll | ConvertFrom-Json
    if ($before.state -notin 'offline','stopped' -or (Get-EcgListener 8443) -ne 'absent') {
        throw 'Expected an inactive private stack.'
    }
    $Poll.entry.initial=$before.state
    if ($before.state -eq 'offline') {
        Set-EcgPollStage $Poll engine
        $null=Invoke-EcgColdAction HttpsEngine $Poll
        Set-EcgPollStage $Poll inspect
        $ready=Invoke-EcgColdAction HttpsInspect $Poll | ConvertFrom-Json
        if ($ready.state -ne 'stopped') {throw 'Expected verified local images and a stopped stack.'}
    }
    Assert-EcgColdEnabled $Folder
    Set-EcgPollStage $Poll publish
    try {
        $null=Invoke-EcgColdAction HttpsStart $Poll
    } catch {
        # Only a missing relay after successful Linux startup permits a second publication.
        if ($_.Exception.Message -ne 'Cold start missing Windows relay.') {throw}
        $info=Invoke-EcgColdAction HttpsInspect $Poll | ConvertFrom-Json
        Assert-EcgColdEnabled $Folder
        if ($info.state -ne 'healthy' -or (Get-EcgGatewayBindings) -ne 'absent' -or
            $Poll.clock.ElapsedMilliseconds -ge 350000 -or
            !(Request-EcgRelayRetry (Join-Path $Folder 'relay-retry.lock'))) {throw}
        Set-EcgPollStage $Poll republish
        $null=Invoke-EcgColdAction HttpsStop $Poll
        Assert-EcgColdEnabled $Folder
        $null=Invoke-EcgColdAction HttpsStart $Poll
    }
    Set-EcgPollStage $Poll inspect
    $info=Invoke-EcgColdAction HttpsInspect $Poll | ConvertFrom-Json
    Assert-EcgColdEnabled $Folder
    if ($info.state -ne 'healthy' -or (Get-EcgGatewayBindings) -ne 'dual') {
        throw 'Cold start did not establish both private listeners.'
    }
}

function Wait-EcgColdObservation($Poll,$Child) {
    # Include the native launcher and WSL boot in the deadline, then reserve
    # time for independent inspection, the dashboard, journal and alerts.
    $Poll.deadlines=@{inspect=150000;tls=160000;monitor=180000;dashboard=190000;journal=197000}
    $remaining=120000-$Poll.offset-$Poll.clock.ElapsedMilliseconds
    if ($remaining -le 0 -or !$Child.WaitForExit([int]$remaining)) {return 'starting'}
    if ($Child.ExitCode) {return 'failed'}
    return 'healthy'
}

function Start-EcgColdRecovery($Folder,$Poll) {
    Assert-EcgColdEnabled $Folder
    . (Join-Path $EcgRoot 'scripts\internal\PrivateTasks.ps1')
    $shell=Get-EcgTaskShell
    $tmp=Join-Path $EcgRoot '.runtime/tmp'
    $envs=@{TEMP=$tmp;TMP=$tmp;TMPDIR=$tmp}
    foreach ($key in [Environment]::GetEnvironmentVariables().Keys) {
        if ($key -match '^(ECG_|SUPABASE_|GOOGLE_|GEMINI_|PG|PYTHON)') {$envs[$key]=$null}
    }
    $Poll.entry.coldId=[guid]::NewGuid().ToString('N')
    $child=Start-Process -FilePath $shell -WorkingDirectory $EcgRoot -WindowStyle Hidden -PassThru -Environment $envs -ArgumentList @(
        '-NoLogo','-NoProfile','-NonInteractive','-File','.\scripts\internal\PrivateColdStart.ps1','-Run','-ObservationId',$Poll.entry.coldId)
    try {
        # A slow cold boot keeps its own lock. Never kill it when this observation ends.
        return Wait-EcgColdObservation $Poll $child
    } finally {$child.Dispose()}
}

if ($Run) {
    $ErrorActionPreference='Stop'
    if ($EcgRoot -notlike 'D:\*') {throw 'Cold start requires the project on D.'}
    . (Join-Path $EcgRoot 'scripts\internal\PrivateTasks.ps1')
    . (Join-Path $EcgRoot 'scripts\internal\PrivateMonitor.ps1')
    . (Join-Path $EcgRoot 'scripts\internal\PrivateServices.ps1')
    if ([Environment]::ProcessPath -ne (Get-EcgTaskShell)) {throw 'Expected the private task shell.'}
    $folder=Join-Path $EcgRoot '.runtime/staging'
    $lock=Open-EcgColdLock $folder
    if (!$lock) {throw 'Cold start already in progress.'}
    $result='failed'
    $poll=$null
    try {
        $poll=New-EcgPoll $folder $false -ColdStart
        $poll.entry.coldId=$ObservationId
        Invoke-EcgColdRecovery $folder $poll
        $result='healthy'
    } finally {
        try {if ($poll) {Set-EcgPollStage $poll done $result}} finally {$lock.Dispose()}
    }
}
