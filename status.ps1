#Requires -Version 5.1
# Inspect the local laptop demo or the separately provisioned HTTPS stack.
[CmdletBinding()]
param([switch]$PrivateHttps)
$ErrorActionPreference = 'Stop'
if ($PrivateHttps) {
    if ($PSVersionTable.PSVersion.Major -lt 7) {throw 'Use PowerShell 7 for private HTTPS.'}
    & (Join-Path $PSScriptRoot 'scripts\deployment\Invoke-EcgDocker.ps1') -Action HttpsStatus
} else {
    Write-Host 'Laptop demo on 127.0.0.1:18092. An empty table means the demo is stopped.'
    & (Join-Path $PSScriptRoot 'scripts\setup\Setup-EcgLaptop.ps1') -Action Status
}
