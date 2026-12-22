#Requires -Version 5.1
[CmdletBinding()]
param(
    [ValidateSet('Up','Engine','Build','Start','Status','Stop')]
    [string]$Action = 'Up',
    [switch]$UseVerifiedImage
)
$EcgRoot = Split-Path -Parent (Split-Path -Parent $PSScriptRoot)
$ErrorActionPreference = 'Stop'
$root = (Resolve-Path -LiteralPath $EcgRoot).Path
if ($root -notlike 'D:\*') { throw 'Extract the project onto D first.' }
if ($env:PROCESSOR_ARCHITECTURE -ne 'AMD64') { throw 'Use x64 Windows and a 64-bit PowerShell.' }
if ($UseVerifiedImage -and $Action -notin 'Up','Start') { throw 'UseVerifiedImage is for Up or Start.' }
$cache = Join-Path $root '.runtime\docker'
$engine = Join-Path $cache 'engine'
$distro = 'ECG-Docker-D'
$registry = 'HKCU:\Software\Microsoft\Windows\CurrentVersion\Lxss'
function Get-LaptopDistribution {
    if (Test-Path -LiteralPath $registry) {
        Get-ChildItem -LiteralPath $registry | Get-ItemProperty | Where-Object DistributionName -eq $distro
    }
}
function Test-LaptopLocation([string]$Path) {
    if ((Test-Path -LiteralPath $Path) -and
        ((Get-Item -LiteralPath $Path -Force).Attributes -band [IO.FileAttributes]::ReparsePoint)) {
        throw "Refusing redirected path $Path"
    }
}
$dir = Get-Item -LiteralPath $root
while ($dir) { Test-LaptopLocation $dir.FullName; $dir = $dir.Parent }
foreach ($path in (Join-Path $root '.runtime'),$cache,$engine,(Join-Path $engine 'ext4.vhdx')) {
    Test-LaptopLocation $path
}
if ($Action -in 'Up','Start','Build') {
    foreach ($file in 'runs\ptbxl\workflow-v1\lock-with-optional.json','runs\ptbxl\paired-v1\reports.json',
        'runs\ptbxl\benchmark-v1\fitted\seed-42\checkpoint.pth','runs\mitbih\benchmark-v1\fitted\seed-42\checkpoint.pth') {
        if (!(Test-Path -LiteralPath (Join-Path $root $file) -PathType Leaf)) {
            throw "Missing $file. Obtain the authorized model bundle. See docs/LAPTOP_SETUP.md."
        }
    }
}
$linux = Get-LaptopDistribution
$building = $Action -in 'Up','Build' -and !$UseVerifiedImage
$minimum = if ($building) { 5GB } elseif ($Action -in 'Status','Stop') { 0 } else { 1536MB }
if ((Get-PSDrive D).Free -lt $minimum) { throw "Insufficient space on D. This action needs at least $minimum free bytes." }
if (!$linux) {
    if ($Action -notin 'Up','Engine' -or $UseVerifiedImage) { throw 'Run the Engine or Up action first.' }
    if (Test-Path -LiteralPath $engine) { throw 'Engine path already exists. Check wsl --list --verbose and the Windows account. Do not overwrite a virtual disk.' }
    if (!(Get-Command wsl.exe -ErrorAction SilentlyContinue)) { throw 'Install WSL 2 and restart first. See docs/LAPTOP_SETUP.md.' }
    wsl.exe --version
    if ($LASTEXITCODE) { throw 'Enable WSL 2 first. See docs/LAPTOP_SETUP.md.' }
    New-Item -ItemType Directory -Path $cache -Force | Out-Null
    $archive = 'alpine-minirootfs-3.25.1-x86_64.tar.gz'
    $file = Join-Path $cache $archive
    Test-LaptopLocation $file
    if (!(Test-Path -LiteralPath $file)) {
        Invoke-WebRequest -UseBasicParsing -Uri "https://dl-cdn.alpinelinux.org/alpine/v3.25/releases/x86_64/$archive" -OutFile $file
    }
    if ((Get-FileHash -LiteralPath $file -Algorithm SHA256).Hash -ne 'b1382140c8e6c1b83d2aa7a1e2f1ea96d049110e9e75f79ea64af63ec0fa5a53') {
        throw 'Alpine checksum mismatch. Check the archive on D before retrying.'
    }
    wsl.exe --import $distro $engine $file --version 2
    if ($LASTEXITCODE) { throw 'WSL import failed. Check virtualization and WSL status.' }
    $linux = Get-LaptopDistribution
}
if (!$linux -or $linux.Version -ne 2 -or ($linux.BasePath -replace '^\\\\\?\\','').TrimEnd('\') -ne $engine) {
    throw 'Expected ECG-Docker-D in this project on D under WSL 2. Use its original folder.'
}
$disk = Join-Path $engine 'ext4.vhdx'
Test-LaptopLocation $disk
if (!(Test-Path -LiteralPath $disk -PathType Leaf)) { throw 'Missing D-drive WSL disk.' }
$image = if ($UseVerifiedImage) { 'verified' } else { 'laptop' }
wsl.exe -d $distro --cd $root --exec sh docker/laptop.sh $Action.ToLowerInvariant() $image
if ($LASTEXITCODE) { throw "Laptop $Action failed. See docs/LAPTOP_SETUP.md." }
if ($Action -in 'Up','Start') {
    $ready = $false
    for ($i=0; $i -lt 10; $i++) {
        $response = $null
        try {
            $probe = [Net.WebRequest]::Create('http://127.0.0.1:18092/api/ready')
            $probe.Proxy = $null
            $probe.Timeout = 6000
            $response = $probe.GetResponse()
            $ready = $response.StatusCode -eq 200
            if ($ready) { break }
        } catch { Start-Sleep -Seconds 1 }
        finally { if ($response) { $response.Dispose() } }
    }
    if (!$ready) { throw 'Internal tests passed but Windows cannot reach port 18092. See WSL troubleshooting.' }
    Write-Host 'Windows loopback check passed.'
}
