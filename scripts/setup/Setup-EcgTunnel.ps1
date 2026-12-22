#Requires -Version 7
# Run on the provisioned Windows staging host. Default action never starts a tunnel.
[CmdletBinding(DefaultParameterSetName='Enroll')]
param(
    [Parameter(ParameterSetName='Check')][switch]$CheckOnly,
    [Parameter(ParameterSetName='Enroll')][switch]$EnableTunnel
)
$EcgRoot = Split-Path -Parent (Split-Path -Parent $PSScriptRoot)
$ErrorActionPreference = 'Stop'
$root = (Resolve-Path -LiteralPath $EcgRoot).Path
if ($root -notlike 'D:\*') { throw 'Use the provisioned D-drive project.' }
$manager = Join-Path $root 'scripts\deployment\Invoke-EcgNgrok.ps1'
$state = Join-Path $root '.runtime\staging\ngrok'
$account = Join-Path $state 'account.dpapi'
$enabled = Join-Path $state 'enabled.sha256'
$site = Join-Path $root '.runtime\docker\ngrok\vercel-site'
if (!(Test-Path -LiteralPath $manager -PathType Leaf)) {throw 'This command needs the full staging checkout.'}

# Call the existing manager directly so its private prompt stays interactive and errors stop the sequence.
& $manager -Action Prepare
if (!$CheckOnly -and (Test-Path -LiteralPath $enabled)) {
    & $manager -Action Status
    Write-Host 'Recovery is already enabled. Stop before replacing the enrollment.'
    return
}
& $manager -Action Check
if ($CheckOnly) {return}
& $manager -Action InstallTask
if (!(Test-Path -LiteralPath $account -PathType Leaf)) {
    $domain = (Read-Host 'Paste the assigned ngrok hostname only, without https:// or /open').Trim().ToLowerInvariant()
    & $manager -Action Configure -Hostname $domain
} else {
    Write-Host 'Reusing the encrypted ngrok enrollment and existing invitation.'
}
if (!(Test-Path -LiteralPath $account -PathType Leaf)) {throw 'Enrollment is missing.'}
$files = @(Get-ChildItem -Force -LiteralPath $site)
if ($files.Count -ne 1 -or $files[0].Name -cne 'index.html' -or $files[0].PSIsContainer) {
    throw 'The Vercel folder must contain only index.html. Follow docs/NGROK.md to regenerate the page.'
}
if ($EnableTunnel) {
    & $manager -Action Connect -EnableTunnel
    & $manager -Action Status
    Write-Host 'Verify the /open address externally before uploading the Vercel page.'
} else {
    Write-Host 'Local setup complete. No tunnel was opened and nothing was uploaded.'
}
Write-Host "Vercel page folder on D: $site"
