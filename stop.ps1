#Requires -Version 5.1
# The laptop demo uses a temporary database. Stopping the demo discards its data.
[CmdletBinding()]
param([switch]$PrivateHttps)
$ErrorActionPreference = 'Stop'
if ($PrivateHttps) {
    if ($PSVersionTable.PSVersion.Major -lt 7) {throw 'Use PowerShell 7 for private HTTPS.'}
    & (Join-Path $PSScriptRoot 'scripts\deployment\Invoke-EcgDocker.ps1') -Action HttpsStop
} else {
    & (Join-Path $PSScriptRoot 'scripts\setup\Setup-EcgLaptop.ps1') -Action Stop
}
