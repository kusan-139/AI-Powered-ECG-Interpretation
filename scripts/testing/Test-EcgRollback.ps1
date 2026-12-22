# Exercise the previous image, then return to the verified release, on an isolated network.
[CmdletBinding()]
param()
$EcgRoot = Split-Path -Parent (Split-Path -Parent $PSScriptRoot)
$ErrorActionPreference='Stop'
. (Join-Path $EcgRoot 'scripts\internal\PrivateRehearsal.ps1')
. (Join-Path $EcgRoot 'scripts\internal\PrivateStorage.ps1')
Assert-EcgStorage Rehearsal
$lock=Open-EcgRehearsalLock
try {
    $reports=Join-Path $EcgRoot '.runtime/docker/reports'
    $stamps=@{'verified-https.txt'='96d422d74bc018f33ded1202e10a6834543f24f5a6857f90a907b988cf5ddde4'
              'before-7f/verified-https.txt'='f209b4e7bcdfcb9f7bb3d673639ca04e8c7752df130ca60d4d7dcc286f949060'}
    foreach ($key in $stamps.Keys) {
        if ((Get-FileHash -LiteralPath (Join-Path $reports $key)).Hash -ne $stamps[$key]) {throw 'Unrecognized release pair.'}
    }
    $status=& (Join-Path $EcgRoot 'scripts\deployment\Invoke-EcgDocker.ps1') -Action HttpsInspect | ConvertFrom-Json
    if ($status.state -ne 'healthy') {throw 'Expected the verified D-drive gateway.'}
    $out=& wsl.exe -d ECG-Docker-D --cd $EcgRoot --exec sh docker/rollback.sh
    if ($LASTEXITCODE -or !$out -or @($out)[-1] -notmatch '^CLEAN (rollback-\d{8}-\d{6}-[0-9a-f]{12})$') {
        throw 'Isolated Docker rollback or cleanup failed.'
    }
    $dir=Join-Path $reports $Matches[1]
    $py=Join-Path $EcgRoot '.venv-local/Scripts/python.exe'
    & $py -B -I (Join-Path $EcgRoot 'tests/check_rollback.py') $dir
    if ($LASTEXITCODE) {throw 'Rollback evidence failed validation.'}
} finally {$lock.Dispose()}
