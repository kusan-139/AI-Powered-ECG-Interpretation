# PowerShell 7. Use a separate administrative login for the approved target.
param([string]$ImportAccounts)
$EcgRoot = Split-Path -Parent (Split-Path -Parent $PSScriptRoot)
$ErrorActionPreference = 'Stop'
$previous = $env:ECG_MIGRATION_DB_URL
try {
    if (!$previous) { $env:ECG_MIGRATION_DB_URL = Read-Host 'Migration PostgreSQL URI for the approved database' -MaskInput }
    $arguments = @('-m','api.account_db')
    if ($ImportAccounts) { $arguments += @('--import-sqlite',(Resolve-Path -LiteralPath $ImportAccounts).Path) }
    Push-Location $EcgRoot
    try {
        & .\.venv-local\Scripts\python.exe @arguments
        if ($LASTEXITCODE) { throw 'Migration failed. Check the target and migration privileges.' }
    } finally { Pop-Location }
} finally { $env:ECG_MIGRATION_DB_URL = $previous }
