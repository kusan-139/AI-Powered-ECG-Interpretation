[CmdletBinding(DefaultParameterSetName='Normal')]
param([Parameter(ParameterSetName='Setup')][switch]$Provision,
      [Parameter(ParameterSetName='Run')][switch]$ForceBackup)
$ErrorActionPreference = 'Stop'
$root = Join-Path $PSScriptRoot '.runtime/staging'
$identity = [Security.Principal.WindowsIdentity]::GetCurrent().Name
foreach ($folder in $root,(Join-Path $root 'backups')) {
    if ((Get-Item -LiteralPath $folder).Attributes -band [IO.FileAttributes]::ReparsePoint) { throw 'Unexpected backup directory' }
    if ((Get-Acl -LiteralPath $folder).Access | Where-Object { $_.IdentityReference.Value -ne $identity }) {
        throw 'Backup folder must be private to this Windows user'
    }
}
Push-Location $PSScriptRoot
$previous = @{}
try {
    foreach ($name in 'PYTHONPATH','TMP','TEMP','PYTHONNOUSERSITE') {
        $previous[$name] = [Environment]::GetEnvironmentVariable($name,'Process')
    }
    $env:TEMP = $env:TMP = (Resolve-Path .runtime/tmp).Path
    $env:PYTHONPATH = (Resolve-Path .runtime/pg17).Path
    $env:PYTHONNOUSERSITE = '1'
    $params = @('-m','tests.daily_backup')
    if ($Provision) { $params += '--provision' }
    if ($ForceBackup) { $params += '--force' }
    & (Resolve-Path .venv-local/Scripts/python.exe).Path @params
    if ($LASTEXITCODE) { throw 'ECG backup did not complete. Check the private backup status.' }
} finally {
    foreach ($item in $previous.GetEnumerator()) {
        [Environment]::SetEnvironmentVariable($item.Key,$item.Value,'Process')
    }
    Pop-Location
}
