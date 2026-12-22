#Requires -Version 7
# Explicit operator action only. No passwords in process arguments, output or artifacts.
[CmdletBinding()]
param([switch]$TemporaryStagingPatient)
$EcgRoot = Split-Path -Parent (Split-Path -Parent $PSScriptRoot)
$ErrorActionPreference='Stop'
if (!$TemporaryStagingPatient -or $EcgRoot -notlike 'D:\*') {throw 'Explicit -TemporaryStagingPatient on the D-drive host required.'}
Set-Location -LiteralPath $EcgRoot
$env:TEMP=$env:TMP=$env:TMPDIR=(Resolve-Path .runtime/tmp).Path
$env:PYTHONDONTWRITEBYTECODE='1'
$py=(Resolve-Path .venv-local/Scripts/python.exe).Path
$pw=(Resolve-Path .runtime/staging/task-pwsh/pwsh.exe).Path
& $pw -NoProfile -File .\scripts\testing\Test-EcgPublicLink.ps1
if ($LASTEXITCODE) {throw 'Public preflight failed.'}
$instance=& wsl.exe -d ECG-Docker-D --exec docker exec ecg-ngrok-agent-1 cat /tmp/instance
if ($LASTEXITCODE) {throw 'Agent unavailable.'}
$identity=$instance|ConvertFrom-Json
$encrypted=Get-Content -LiteralPath .runtime/staging/ngrok/account.dpapi|ConvertTo-SecureString
try {
    $config=[pscredential]::new('agent',$encrypted).GetNetworkCredential().Password | ConvertFrom-Json -AsHashtable
    if ($identity[0] -cne $config.host -or $identity[1] -cnotmatch '^[a-f0-9]{32}$') {throw 'Unexpected local instance.'}
    @{host=$config.host;instance=$identity[1];invite=$config.invite} | ConvertTo-Json -Compress |
        & $py -I -B tests/public_predictions.py --temporary-staging-patient
    if ($LASTEXITCODE) {throw 'Public prediction verification failed. Check the redacted result.'}
} finally {
    $encrypted.Dispose()
    $config=$null
}
