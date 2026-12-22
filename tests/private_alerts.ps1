# Exercise state transitions on D with a simulated desktop notification sink.
$ErrorActionPreference='Stop'
. (Join-Path $PSScriptRoot '../scripts/internal/PrivateAlerts.ps1')
$dir=(Resolve-Path (Join-Path $PSScriptRoot '../.runtime/tmp')).Path
if ($dir -notlike 'D:\*') {throw 'Expected D.'}
$path=Join-Path $dir ('alerts-'+[guid]::NewGuid().ToString('N')+'.json')
$script:sent=0
function Send-EcgDesktopAlert($Change) {
    $script:sent++
    if ($script:sent -eq 3) {throw 'fixture unavailable'}
}
try {
    Update-EcgAlerts $path 1 @()
    Update-EcgAlerts $path 2 @('disk','disk')
    Update-EcgAlerts $path 3 @('disk')
    Update-EcgAlerts $path 4 @('database')
    $state=Read-EcgAlerts $path
    if ($script:sent -ne 2 -or $state.changes.Count -ne 2 -or $state.changes[1].cleared[0] -ne 'disk') {throw 'Wrong transitions'}
    try {Update-EcgAlerts $path 5 @()} catch {if ($_.Exception.Message -ne 'fixture unavailable') {throw}}
    if (!(Read-EcgAlerts $path).pending) {throw 'Lost pending event'}
    Update-EcgAlerts $path 6 @()
    if ((Read-EcgAlerts $path).pending -or $script:sent -ne 4) {throw 'Retry failed'}
    try {Update-EcgAlerts $path 4 @('database'); throw 'Accepted older result'} catch {
        if ($_.Exception.Message -ne 'Older health result rejected.') {throw}
    }
    foreach ($i in 7..111) {
        Update-EcgAlerts $path $i @(if ($i%2) {'disk'} else {'payload@invalid.test'})
    }
    if ((Read-EcgAlerts $path).changes.Count -ne 100 -or (Get-Content $path -Raw) -match 'payload') {throw 'Retention or redaction failed'}
    Write-Output 'Private alert transition, retry, retention and redaction checks passed.'
} finally {
    if (Test-Path -LiteralPath $path) {Remove-Item -LiteralPath $path}
}
