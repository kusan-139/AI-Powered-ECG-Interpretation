#Requires -Version 7
[CmdletBinding()]
param(
    [ValidateSet('Prepare','Check','Connect','Status','Stop')]
    [string]$Action='Check',
    [string]$Hostname,
    [string]$Team,
    [string]$Audience,
    [switch]$EnableTunnel
)
$EcgRoot = Split-Path -Parent (Split-Path -Parent $PSScriptRoot)
$ErrorActionPreference='Stop'
$root=(Resolve-Path -LiteralPath $EcgRoot).Path
if ($root -notlike 'D:\*') {throw 'Use the project on D.'}
if ($Action -eq 'Connect' -and !$EnableTunnel) {throw 'Connecting to a named tunnel requires -EnableTunnel.'}
if ($Action -ne 'Connect' -and $EnableTunnel) {throw 'EnableTunnel only applies to Connect.'}
$dir=Join-Path $root '.runtime/docker/cloudflared'
$vault=Join-Path $root '.runtime/staging'
function Assert-GatewayPath([string]$Path) {
    if ((Test-Path -LiteralPath $Path) -and ((Get-Item -Force -LiteralPath $Path).Attributes -band [IO.FileAttributes]::ReparsePoint)) {
        throw 'Unexpected gateway path redirect.'
    }
}
$parent=Get-Item -LiteralPath $root
while ($parent) {Assert-GatewayPath $parent.FullName; $parent=$parent.Parent}
foreach ($path in '.runtime','.runtime/docker','.runtime/docker/engine','.runtime/docker/engine/ext4.vhdx',
                  '.runtime/docker/reports','.runtime/docker/cloudflared','.runtime/tmp') {
    Assert-GatewayPath (Join-Path $root $path)
}
function Get-GatewayDependency([string]$Name,[string]$Url,[string]$Hash) {
    $file=Join-Path $dir $Name
    Assert-GatewayPath $file
    if (!(Test-Path -LiteralPath $file)) {
        if ($Action -ne 'Prepare') {throw 'Run Prepare to install the verified connector and JWT dependencies.'}
        $download=Join-Path $dir ([guid]::NewGuid().ToString()+'.download')
        & curl.exe --disable --proto '=https' --proto-redir '=https' -fsSL --max-time 150 --retry 1 -o $download $Url
        if ($LASTEXITCODE -or (Get-FileHash -LiteralPath $download).Hash -ne $Hash) {throw "Download or checksum failed for $Name"}
        Move-Item -LiteralPath $download -Destination $file
    }
    if ((Get-FileHash -LiteralPath $file).Hash -ne $Hash) {throw "Unexpected $Name checksum."}
    Write-Host "$Name SHA-256 verified"
}
if ($Action -notin 'Stop','Status') {
    if ($Action -eq 'Prepare') {New-Item -ItemType Directory -Force -Path $dir | Out-Null}
    Get-GatewayDependency 'cloudflared-2026.12.2' 'https://github.com/cloudflare/cloudflared/releases/download/2026.12.2/cloudflared-linux-amd64' '758796d8fdea3c095a6899865e50a7a80b99d12d63a6e0e881ac14dcb1da51c2'
    Get-GatewayDependency 'pyjwt.whl' 'https://files.pythonhosted.org/packages/50/ca/44de4e75f8aadc457f0634be3b542815078ded46dca30efb960edeecad6e/pyjwt-2.15.1-py3-none-any.whl' '42d59d631f7768a1028a64c7ff581a9bf7519804daf91fc5b6c56e30eec5e193'
    if ($Action -eq 'Prepare') {return}
}
# This reuses the existing engine guard and never launches an app or creates a distro.
$engine=Join-Path $root '.runtime/docker/engine'
$distro=Get-ChildItem 'HKCU:\Software\Microsoft\Windows\CurrentVersion\Lxss' | Get-ItemProperty | Where-Object DistributionName -eq 'ECG-Docker-D'
if (!$distro -or $distro.Version -ne 2 -or ($distro.BasePath -replace '^\\\\\?\\','').TrimEnd('\') -ne $engine) {
    throw 'Expected the existing D-drive engine for this checkout.'
}
if ($Action -in 'Check','Connect') {
    & (Join-Path $root 'scripts\setup\Setup-EcgLaptop.ps1') -Action Engine
}
$arguments=@('-d','ECG-Docker-D','--cd',$root,'--exec','sh','docker/gateway.sh',$Action.ToLowerInvariant())
function Read-GatewaySetting([string]$Name) {
    $path=Join-Path $vault ($Name+'.dpapi')
    Assert-GatewayPath $path
    $secret=Get-Content -LiteralPath $path | ConvertTo-SecureString
    try {return [pscredential]::new('staging',$secret).GetNetworkCredential().Password}
    finally {$secret.Dispose()}
}
if ($Action -ne 'Connect') {
    & wsl.exe @arguments
    if ($LASTEXITCODE) {throw "Gateway $Action failed."}
    return
}
if ($Hostname -cnotmatch '^([a-z0-9][a-z0-9-]*\.)+[a-z]{2,63}$' -or $Team -cnotmatch '^[a-z0-9][a-z0-9-]{0,62}$' -or $Audience -cnotmatch '^[a-f0-9]{64}$') {
    throw 'Provide an exact lowercase DNS hostname, Access team slug and application audience.'
}
Assert-GatewayPath $vault
$who=[Security.Principal.WindowsIdentity]::GetCurrent().Name
if ((Get-Acl -LiteralPath $vault).Access | Where-Object {$_.IdentityReference.Value -ne $who}) {throw 'Staging directory must be private.'}
foreach ($path in '.runtime/accounts','.runtime/accounts/supabase-prod-ca-2021.crt','.runtime/staging/candidates') {
    Assert-GatewayPath (Join-Path $root $path)
}
# Dedicated locally managed tunnel credentials only. Do not persist them here.
$secret=Read-Host 'Single-line TunnelID, AccountTag and TunnelSecret credentials JSON (hidden)' -AsSecureString
$settings=@{}
try {
    try {$credentials=[pscredential]::new('tunnel',$secret).GetNetworkCredential().Password | ConvertFrom-Json -AsHashtable}
    catch {throw 'Invalid tunnel credentials JSON.'}
    $settings.ECG_DB_SCHEMA='ecg_staging'
    $uri=Read-GatewaySetting 'web-url'
    if ($uri -notmatch '[?&]sslrootcert=[^&]+') {throw 'Missing Supabase CA.'}
    $settings.ECG_SUPABASE_DB_URL=$uri -replace '([?&]sslrootcert=)[^&]+','$1/run/supabase.crt'
    $settings.ECG_RECEIPT_SECRET=Read-GatewaySetting 'receipt'
    $settings.ECG_OWNER_TOTP_SECRET=Read-GatewaySetting 'otp'
    $mail=Read-GatewaySetting 'smtp' | ConvertFrom-Json
    foreach ($key in 'HOST','PORT','USER','PASSWORD','FROM') {$settings['ECG_SMTP_'+$key]=[string]$mail.$key}
    @{settings=$settings;host=$Hostname;team=$Team;audience=$Audience;credentials=$credentials} |
        ConvertTo-Json -Depth 4 -Compress | & wsl.exe @arguments
    if ($LASTEXITCODE) {throw 'Gateway activation failed.'}
} finally {
    $secret.Dispose()
    $credentials=$null
    $settings.Clear()
    $mail=$null
    $uri=$null
}
