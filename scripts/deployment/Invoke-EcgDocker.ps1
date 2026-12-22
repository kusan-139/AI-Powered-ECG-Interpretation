# PowerShell 7. All Docker operations run in the project-specific WSL distribution.
[CmdletBinding()]
param([Parameter(Mandatory)][ValidateSet('Build','Verify','Start','Status','Stop','Benchmark',
    'HttpsCheck','HttpsStart','HttpsStatus','HttpsStop','HttpsInspect','HttpsReport','HttpsEngine','CheckMail')][string]$Action,
    [switch]$Supervised,[hashtable]$Poll)
$EcgRoot = Split-Path -Parent (Split-Path -Parent $PSScriptRoot)
$ErrorActionPreference='Stop'
$root=(Resolve-Path -LiteralPath $EcgRoot).Path
if ($root -notlike 'D:\*') {throw 'Run the project from D.'}
$distro='ECG-Docker-D'
$linux=Get-ChildItem 'HKCU:\Software\Microsoft\Windows\CurrentVersion\Lxss' | Get-ItemProperty | Where-Object DistributionName -eq $distro
$engine=Join-Path $root '.runtime\docker\engine'
if (!$linux -or ($linux.BasePath -replace '^\\\\\?\\','').TrimEnd('\') -ne $engine) {
    throw 'Expected the existing ECG-Docker-D distro in this project. Docker Desktop is never used as a fallback.'
}
foreach ($path in $root,(Join-Path $root '.runtime'),(Join-Path $root '.runtime\docker'),$engine,(Join-Path $engine 'ext4.vhdx')) {
    if ((Get-Item -LiteralPath $path).Attributes -band [IO.FileAttributes]::ReparsePoint) {throw 'Unexpected storage redirect.'}
}
$arguments=@('-d',$distro,'--cd',$root,'--exec','sh','docker/private.sh',$Action.ToLowerInvariant())
if ($Action -in 'Build','Verify','Benchmark','HttpsCheck') {
    . (Join-Path $root 'scripts\internal\PrivateStorage.ps1')
    if ($Action -eq 'Build') {Assert-EcgStorage Build}
    else {Assert-EcgStorage Rehearsal}
}
$envDir=Join-Path $root '.runtime/staging'
$pause=Join-Path $envDir 'https.paused'
. (Join-Path $root 'scripts\internal\PrivateLoopback.ps1')
if ($Action -in 'HttpsStop','HttpsInspect','HttpsReport','HttpsStart','HttpsEngine') {
    $who=[Security.Principal.WindowsIdentity]::GetCurrent().Name
    if (((Get-Item -LiteralPath $envDir).Attributes -band [IO.FileAttributes]::ReparsePoint) -or
        ((Get-Acl -LiteralPath $envDir).Access|Where-Object {$_.IdentityReference.Value -ne $who})) {
        throw 'Staging must be private to this Windows user.'
    }
    if ($Action -in 'HttpsInspect','HttpsReport') {
        $arguments[-2]='docker/health.sh'
        if ($Poll) {
            if ($Action -eq 'HttpsInspect') {
                Invoke-EcgMonitorTool $Poll 'wsl.exe' $arguments 35000 $Poll.deadlines.inspect
            } else {
                $report=Join-Path $envDir 'health.json'
                if ((Get-Item -LiteralPath $report).Attributes -band [IO.FileAttributes]::ReparsePoint) {throw 'Invalid report path.'}
                $null=Invoke-EcgMonitorTool $Poll 'wsl.exe' $arguments 24000 $Poll.deadlines.dashboard (Get-Content -LiteralPath $report -Raw)
            }
            return
        }
        if ($Action -eq 'HttpsInspect') { & wsl.exe @arguments }
        else {
            $report=Join-Path $envDir 'health.json'
            if ((Get-Item -LiteralPath $report).Attributes -band [IO.FileAttributes]::ReparsePoint) {throw 'Invalid report path.'}
            Get-Content -LiteralPath $report -Raw | & wsl.exe @arguments
        }
        if ($LASTEXITCODE) {throw 'HTTPS service inspection or report delivery failed.'}
        return
    }
    if ($Supervised -and (Test-Path -LiteralPath $pause)) {throw 'Manual HTTPS pause is active.'}
    if ($Action -eq 'HttpsEngine') {
        if (!$Supervised -or !$Poll.cold) {throw 'Engine startup requires a supervised cold start.'}
        # Reuse the stamped engine bootstrap. Status never starts the manual web project.
        $arguments[-1]='status'
        $null=Invoke-EcgMonitorTool $Poll 'wsl.exe' $arguments 110000 140000
        return
    }
    if ($Action -eq 'HttpsStop' -and !$Supervised -and !(Test-Path -LiteralPath $pause)) {
        [void](New-Item -ItemType File -Path $pause)
    }
    if ($Action -eq 'HttpsStop' -or (Get-EcgGatewayBindings) -eq 'bridge') {Stop-EcgIPv6}
}
function Read-StagingSetting([string]$Name) {
    $path=Join-Path $envDir ($Name+'.dpapi')
    if ((Get-Item -LiteralPath $path).Attributes -band [IO.FileAttributes]::ReparsePoint) {throw 'Unexpected credential path.'}
    $secure=Get-Content -LiteralPath $path|ConvertTo-SecureString
    try {return [pscredential]::new('staging',$secure).GetNetworkCredential().Password}
    finally {$secure.Dispose()}
}
$python=Join-Path $root '.venv-local/Scripts/python.exe'
if ($Action -in 'Start','HttpsStart','CheckMail') {
    $who=[Security.Principal.WindowsIdentity]::GetCurrent().Name
    if (((Get-Item -LiteralPath $envDir).Attributes -band [IO.FileAttributes]::ReparsePoint) -or
        ((Get-Acl -LiteralPath $envDir).Access|Where-Object {$_.IdentityReference.Value -ne $who})) {
        throw 'Staging must be private to this Windows user.'
    }
    if ($Action -eq 'CheckMail') {
        Read-StagingSetting 'smtp' | & wsl.exe @arguments
        if ($LASTEXITCODE) {throw 'SMTP verification failed.'}
        return
    }
    $candidates=Join-Path $envDir 'candidates'
    if (!(Test-Path -LiteralPath $candidates)) {[void](New-Item -ItemType Directory -Path $candidates)}
    if ((Get-Item -LiteralPath $candidates).Attributes -band [IO.FileAttributes]::ReparsePoint) {throw 'Unexpected candidate path.'}
    $port=if ($Action -eq 'HttpsStart') {8443} else {8092}
    if ($port -eq 8443) {
        if (Get-EcgListeningSockets 8443) {throw "Port $port is in use."}
    } elseif (Get-NetTCPConnection -LocalPort $port -State Listen -ErrorAction SilentlyContinue) {throw "Port $port is in use."}
    $settings=@{
        ECG_DB_SCHEMA='ecg_staging'
        ECG_SUPABASE_DB_URL=Read-StagingSetting 'web-url'
        ECG_RECEIPT_SECRET=Read-StagingSetting 'receipt'
        ECG_OWNER_TOTP_SECRET=Read-StagingSetting 'otp'
    }
    try {
        $ca=Get-Item -LiteralPath (Join-Path $root '.runtime/accounts/supabase-prod-ca-2021.crt')
        if ($ca.Attributes -band [IO.FileAttributes]::ReparsePoint) {throw 'Unexpected certificate path.'}
        if ($settings.ECG_SUPABASE_DB_URL -notmatch '[?&]sslrootcert=[^&]+') {throw 'Expected a configured Supabase root CA.'}
        $settings.ECG_SUPABASE_DB_URL=$settings.ECG_SUPABASE_DB_URL -replace '([?&]sslrootcert=)[^&]+','$1/run/supabase.crt'
        if (Test-Path -LiteralPath (Join-Path $envDir 'smtp.dpapi')) {
            $mail=Read-StagingSetting 'smtp'|ConvertFrom-Json
            foreach ($name in 'HOST','PORT','USER','PASSWORD','FROM') {$settings['ECG_SMTP_'+$name]=[string]$mail.$name}
        }
        if ($Action -eq 'HttpsStart') {
            $seal=Join-Path $envDir 'localhost-tls.dpapi'
            if (!(Test-Path -LiteralPath $seal)) {
                $json=& $python -I -B (Join-Path $root 'docker/https_local.py') certificate
                if ($LASTEXITCODE -or !$json) {throw 'Certificate generation failed.'}
                $secure=ConvertTo-SecureString -String $json -AsPlainText -Force
                try { [IO.File]::WriteAllText($seal,($secure|ConvertFrom-SecureString)) }
                finally { $secure.Dispose(); $json=$null }
            }
            $tls=Read-StagingSetting 'localhost-tls' | ConvertFrom-Json
            $cert=Join-Path $envDir 'localhost.crt'
            if ((Test-Path -LiteralPath $cert) -and ((Get-Item -LiteralPath $cert).Attributes -band [IO.FileAttributes]::ReparsePoint)) {throw 'Unexpected local certificate path.'}
            [IO.File]::WriteAllText($cert,$tls.cert)
            $payload=@{tls=$tls;settings=$settings}|ConvertTo-Json -Depth 4 -Compress
            try {
                if ($Poll.cold) {$null=Invoke-EcgMonitorTool $Poll 'wsl.exe' $arguments 210000 480000 $payload}
                elseif ($Poll) {$null=Invoke-EcgMonitorTool $Poll 'wsl.exe' $arguments 150000 150000 $payload}
                else {$payload | & wsl.exe @arguments}
            } finally {$payload=$null}
        } else {
            $settings | ConvertTo-Json -Compress | & wsl.exe @arguments
        }
        if (!$Poll -and $LASTEXITCODE) {throw 'Container initialization failed.'}
    } finally {
        $settings.Clear()
        $mail=$null
        $tls=$null
    }
    if ($Action -eq 'HttpsStart') {
        if ($Poll) {
            if ($Poll.cold) {
                Set-EcgPollStage $Poll relay
                if (!(Wait-EcgColdRelay)) {throw 'Cold start missing Windows relay.'}
            }
            Set-EcgPollStage $Poll tls
            $null=Invoke-EcgMonitorTool $Poll $python @('-I','-B',(Join-Path $root 'docker/https_local.py'),'probe') 18000 $Poll.deadlines.tls
        } else {
            & $python -I -B (Join-Path $root 'docker/https_local.py') probe
            if ($LASTEXITCODE) {throw 'The Windows HTTPS probe failed.'}
        }
        if (!$Supervised -and (Test-Path -LiteralPath $pause)) {Remove-Item -LiteralPath $pause}
        Start-EcgIPv6
        return
    }
    foreach ($attempt in 1..90) {
        Start-Sleep -Seconds 1
        try {
            $ready=Invoke-RestMethod 'http://127.0.0.1:8092/api/ready' -NoProxy -TimeoutSec 3
            if ($ready.status -eq 'ready') {
                Write-Output 'Private Docker staging ready at http://127.0.0.1:8092/signin'
                return
            }
        } catch {}
    }
    throw 'No ready endpoint on 127.0.0.1:8092. Check the WSL engine status and port forwarding.'
}
if ($Action -eq 'Benchmark') {
    $output=Join-Path $root '.runtime/docker/reports'
    if ((Get-Item -LiteralPath $output).Attributes -band [IO.FileAttributes]::ReparsePoint) {throw 'Unexpected report redirect.'}
    $id='capacity-'+[DateTime]::UtcNow.ToString('yyyyMMdd-HHmmss')+'-'+[guid]::NewGuid().ToString('N').Substring(0,8)
    & wsl.exe @arguments $id
    if ($LASTEXITCODE) {throw "Capacity run incomplete. Inspect $output\$id."}
    & (Join-Path $root '.venv-local/Scripts/python.exe') -I -B (Join-Path $root 'tests/capacity_report.py') (Join-Path $output $id)
    if ($LASTEXITCODE) {throw 'Capacity verification failed. Check the report.'}
    return
}
if ($Poll -and $Action -eq 'HttpsStop') {
    if ($Poll.cold) {$null=Invoke-EcgMonitorTool $Poll 'wsl.exe' $arguments 30000 400000}
    else {$null=Invoke-EcgMonitorTool $Poll 'wsl.exe' $arguments 15000 60000}
    return
}
& wsl.exe @arguments
if ($LASTEXITCODE) {throw "Docker $Action failed in the private distro."}
if ($Action -eq 'HttpsStatus') {
    & $python -I -B (Join-Path $root 'docker/https_local.py') probe
    if ($LASTEXITCODE) {throw 'The Windows HTTPS probe failed.'}
}
