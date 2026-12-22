# Run interactively as the Windows user that owns the private staging directory.
$EcgRoot = Split-Path -Parent (Split-Path -Parent $PSScriptRoot)
$ErrorActionPreference = 'Stop'
$private = Join-Path $EcgRoot '.runtime/staging'
if (-not (Test-Path -LiteralPath (Join-Path $private 'web-url.dpapi'))) {
    throw 'Provision the private staging directory before configuring mail.'
}
$smtpHost = (Read-Host 'SMTP host name').Trim()
$port = (Read-Host 'Port (465 for TLS or 587 for STARTTLS)').Trim()
$sender = (Read-Host 'Verified sender email address').Trim()
$login = (Read-Host 'SMTP login').Trim()
if ($smtpHost -notmatch '^[a-zA-Z0-9.-]+$' -or $port -notin '465','587' -or
    $sender -notmatch '^[^@\s]+@[^@\s]+\.[^@\s]+$' -or -not $login) {
    throw 'Check host name, port, sender and SMTP login.'
}
$password = Read-Host 'SMTP password or provider-issued app password' -AsSecureString
if (-not $password.Length) { throw 'An SMTP password is required.' }
try {
    $values = @{
        HOST=$smtpHost; PORT=$port; USER=$login; FROM=$sender
        PASSWORD=[pscredential]::new($login,$password).GetNetworkCredential().Password
    }
    $encrypted = ($values | ConvertTo-Json -Compress) | ConvertTo-SecureString -AsPlainText -Force |
        ConvertFrom-SecureString
    Set-Content -LiteralPath (Join-Path $private 'smtp.dpapi') -Value $encrypted -Encoding ascii
    Write-Host 'Encrypted mail settings saved. Restart the staging web process and verify delivery to your own inbox.'
} finally {
    $values = $null
    $password.Dispose()
}
