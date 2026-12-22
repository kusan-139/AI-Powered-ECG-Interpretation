# Run privately on the Windows account that prepared staging.
$EcgRoot = Split-Path -Parent (Split-Path -Parent $PSScriptRoot)
$ErrorActionPreference = 'Stop'
if ([Console]::IsOutputRedirected) { throw 'Open a private interactive PowerShell window.' }
$private = Join-Path $EcgRoot '.runtime/staging'
function Show-StagingSecret([string]$Name, [string]$Label) {
    $path = Join-Path $private ($Name + '.dpapi')
    $secure = Get-Content -LiteralPath $path | ConvertTo-SecureString
    $secret = [pscredential]::new('staging',$secure).GetNetworkCredential().Password
    [Console]::WriteLine($Label + '  ' + $secret)
}
Write-Host 'ECG Research staging - http://127.0.0.1:8091/signin'
Write-Host 'Use the username you assigned during owner provisioning.'
Write-Host 'Save the password in your password manager. Add the setup key to your authenticator as a time-based account.'
Write-Host 'Use SHA-1, 6 digits, 30 seconds. Enter the current six-digit code on the sign-in page.'
if (Test-Path -LiteralPath (Join-Path $private 'password.dpapi')) {
    Show-StagingSecret 'password' 'Initial password (obsolete after a change or reset)'
}
Show-StagingSecret 'otp' 'Authenticator setup key'
$null = Read-Host 'Press Enter to clear this screen after saving both'
Clear-Host
