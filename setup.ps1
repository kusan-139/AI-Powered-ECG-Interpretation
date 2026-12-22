#Requires -Version 5.1
# First run on a Windows laptop. The disposable demo listens only on localhost.
[CmdletBinding()]
param([switch]$UseVerifiedImage)
$ErrorActionPreference = 'Stop'
& (Join-Path $PSScriptRoot 'scripts\setup\Setup-EcgLaptop.ps1') -Action Up -UseVerifiedImage:$UseVerifiedImage
