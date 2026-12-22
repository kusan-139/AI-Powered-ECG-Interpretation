#Requires -Version 5.1
# Reuse an installed laptop image. Starting a public tunnel requires separate consent.
[CmdletBinding(DefaultParameterSetName='Demo')]
param(
    [Parameter(ParameterSetName='Demo')][switch]$UseVerifiedImage,
    [Parameter(ParameterSetName='Host')][switch]$PrivateHttps
)
$ErrorActionPreference = 'Stop'
if ($PrivateHttps) {
    if ($PSVersionTable.PSVersion.Major -lt 7) {throw 'Use PowerShell 7 for private HTTPS.'}
    & (Join-Path $PSScriptRoot 'scripts\deployment\Invoke-EcgDocker.ps1') -Action HttpsStart
} else {
    & (Join-Path $PSScriptRoot 'scripts\setup\Setup-EcgLaptop.ps1') -Action Start -UseVerifiedImage:$UseVerifiedImage
}
