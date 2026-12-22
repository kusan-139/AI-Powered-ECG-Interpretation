#Requires -Version 7
[CmdletBinding()]
param(
    [ValidateSet('Prepare','Check','Configure','Export','Connect','Status','Stop','Recover','InstallTask')]
    [string]$Action='Check',
    [string]$Hostname,
    [switch]$EnableTunnel
)
$EcgRoot = Split-Path -Parent (Split-Path -Parent $PSScriptRoot)
$ErrorActionPreference='Stop'
$root=(Resolve-Path -LiteralPath $EcgRoot).Path
if ($root -notlike 'D:\*') {throw 'Use the project on D.'}
if ($Action -eq 'Connect' -and !$EnableTunnel) {throw 'Enabling automatic ngrok startup requires -EnableTunnel.'}
if ($Action -ne 'Connect' -and $EnableTunnel) {throw 'EnableTunnel only applies to Connect.'}
$dir=Join-Path $root '.runtime/docker/ngrok'
$vault=Join-Path $root '.runtime/staging'
function Assert-NgrokPath([string]$Path) {
    if ((Test-Path -LiteralPath $Path) -and ((Get-Item -Force -LiteralPath $Path).Attributes -band [IO.FileAttributes]::ReparsePoint)) {
        throw 'Unexpected gateway path redirect.'
    }
}
$parent=Get-Item -LiteralPath $root
while ($parent) {Assert-NgrokPath $parent.FullName; $parent=$parent.Parent}
foreach ($path in '.runtime','.runtime/docker','.runtime/docker/engine','.runtime/docker/engine/ext4.vhdx',
                  '.runtime/docker/reports','.runtime/docker/ngrok','.runtime/tmp') {
    Assert-NgrokPath (Join-Path $root $path)
}

Assert-NgrokPath $vault
$who=[Security.Principal.WindowsIdentity]::GetCurrent().Name
if ((Get-Acl -LiteralPath $vault).Access | Where-Object {$_.IdentityReference.Value -ne $who}) {throw 'Staging directory must be private.'}
$ErrorActionPreference='Stop'
$state=Join-Path $vault 'ngrok'
Assert-NgrokPath $state
New-Item -ItemType Directory -Force -Path $state | Out-Null
if ((Get-Acl -LiteralPath $state).Access | Where-Object {$_.IdentityReference.Value -ne $who}) {throw 'Private ngrok directory required.'}
$secretFile=Join-Path $state 'account.dpapi'
$enabled=Join-Path $state 'enabled.sha256'
$heartbeat=Join-Path $state 'watch.json'
$lock=Join-Path $state 'control.lock'
foreach ($p in $secretFile,$enabled,$heartbeat,$lock,(Join-Path $dir 'ngrok'),(Join-Path $dir 'vercel-site'),(Join-Path $dir 'vercel-site/index.html')) {Assert-NgrokPath $p}
function Write-NgrokState([string]$Status) {
    $payload=@{version=1;at=[DateTimeOffset]::UtcNow.ToString('o');status=$Status} | ConvertTo-Json -Compress
    [IO.File]::WriteAllText($heartbeat,$payload)
}
function Assert-DevDomain([string]$Value) {
    if ($Value -cnotmatch '\A[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\.ngrok-free\.(app|dev)\z' -or $Value -eq 'ecg-offline-test.ngrok-free.app') {
        throw 'Enter the exact assigned ngrok-free.app or ngrok-free.dev hostname only.'
    }
}
function Export-NgrokSite([string]$Value) {
    Assert-DevDomain $Value
    & (Join-Path $root '.venv-local/Scripts/python.exe') -I -B (Join-Path $root 'docker/ngrokbridge.py') export $Value
    if ($LASTEXITCODE) {throw 'Failed to generate isolated Vercel page.'}
}
if ($Action -eq 'InstallTask') {
    . (Join-Path $root 'scripts\internal\PrivateTasks.ps1')
    $pw=Get-EcgTaskShell
    $name='ECG Research - ngrok demo recovery'
    $argsTask='-NoProfile -NoLogo -NonInteractive -WindowStyle Hidden -File "'+$PSCommandPath+'" -Action Recover'
    $existing=Get-ScheduledTask -TaskName $name -TaskPath '\' -ErrorAction SilentlyContinue
    if (!$existing) {
        $run=New-ScheduledTaskAction -Execute $pw -WorkingDirectory $root -Argument $argsTask
        $principal=New-ScheduledTaskPrincipal -UserId $who -LogonType Interactive -RunLevel Limited
        $limits=New-ScheduledTaskSettingsSet -StartWhenAvailable -MultipleInstances IgnoreNew -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries -ExecutionTimeLimit (New-TimeSpan -Minutes 8)
        $login=New-ScheduledTaskTrigger -AtLogOn -User $who
        $timer=New-ScheduledTaskTrigger -Once -At (Get-Date).AddMinutes(5) -RepetitionInterval (New-TimeSpan -Minutes 5)
        Register-ScheduledTask -TaskName $name -TaskPath '\' -Action $run -Trigger @($login,$timer) -Principal $principal -Settings $limits -Description 'Restore an explicitly enabled ECG ngrok demonstration after Windows sign-in. Inactive until enrollment.' | Out-Null
    }
    $task=Get-ScheduledTask -TaskName $name -TaskPath '\'
    if ($task.Actions.Count -ne 1 -or $task.Actions.Execute -ne $pw -or $task.Actions.Arguments -ne $argsTask -or $task.Actions.WorkingDirectory -ne $root -or
        $task.Principal.RunLevel -ne 'Limited' -or $task.Principal.LogonType -ne 'Interactive' -or !$task.Settings.Enabled -or
        $task.Principal.UserId -notin $who,($who -split '\\')[-1],[Security.Principal.WindowsIdentity]::GetCurrent().User.Value -or
        $task.Settings.MultipleInstances -ne 'IgnoreNew' -or $task.Triggers.Count -ne 2 -or
        !($task.Triggers | Where-Object {$_.Enabled -and $_.CimClass.CimClassName -eq 'MSFT_TaskLogonTrigger'}) -or
        !($task.Triggers | Where-Object {$_.Enabled -and $_.Repetition.Interval -eq 'PT5M' -and !$_.Repetition.Duration})) {
        throw 'Unexpected task definition. Do not overwrite an existing task.'
    }
    Write-Host "$name verified. Only a successful Connect with -EnableTunnel enables recovery."
    return
}
if ($Action -eq 'Recover' -and !(Test-Path -LiteralPath $enabled)) {
    Write-NgrokState 'inactive'
    return
}
if ($Action -eq 'Prepare') {
    New-Item -ItemType Directory -Force -Path $dir | Out-Null
    $archive=Join-Path $dir 'ngrok-linux-amd64.tgz'
    Assert-NgrokPath $archive
    if (!(Test-Path -LiteralPath $archive)) {
        & curl.exe --disable --proto '=https' --proto-redir '=https' -fsSL --max-time 120 --retry 1 -o $archive 'https://bin.ngrok.com/c/bNyj1mQVY4c/ngrok-v3-stable-linux-amd64.tgz'
        if ($LASTEXITCODE) {throw 'Agent download failed.'}
    }
    if ((Get-FileHash -LiteralPath $archive).Hash -ne 'cdbf5c546bab1fd53cfe7444e6e58784ea5247d489ee3c1f57da18c3dcf69836') {throw 'Unexpected ngrok archive. Review the release and update the pins before using it.'}
    if (!(Test-Path -LiteralPath (Join-Path $dir 'ngrok'))) {
        & tar.exe -xzf $archive -C $dir ngrok
        if ($LASTEXITCODE) {throw 'Failed to unpack the agent.'}
    }
}
if ($Action -notin 'Stop','Status') {
    if ((Get-FileHash -LiteralPath (Join-Path $dir 'ngrok')).Hash -ne '2a641baf1f443f922594912084b9153454356f4f2cd3351f064ffece425cfb19') {throw 'Incorrect agent hash. Check Prepare.'}
    if ($Action -eq 'Prepare') {Write-Host 'Verified ngrok Linux amd64 3.39.16 on D.';return}
}
if ($Action -eq 'Export') {Export-NgrokSite $Hostname;return}
$control=[IO.File]::Open($lock,'OpenOrCreate','ReadWrite','None')
try {
if ($Action -eq 'Configure') {
    if (Test-Path -LiteralPath $enabled) {throw 'Run Stop before changing enrollment.'}
    Assert-DevDomain $Hostname
    $token=Read-Host 'ngrok agent authtoken (hidden)' -AsSecureString
    try {
        $plain=[pscredential]::new('agent',$token).GetNetworkCredential().Password
        if ($plain -cnotmatch '\A[A-Za-z0-9_.-]{20,256}\z') {throw 'Invalid authtoken format.'}
        $invite=[Convert]::ToHexString([Security.Cryptography.RandomNumberGenerator]::GetBytes(32)).ToLowerInvariant()
        $secure=(@{host=$Hostname;token=$plain;invite=$invite} | ConvertTo-Json -Compress) | ConvertTo-SecureString -AsPlainText -Force
        $secure | ConvertFrom-SecureString | Set-Content -LiteralPath $secretFile -Encoding ascii
        Write-Host 'Private invitation. Save in your password manager. Username guest. Password below.'
        Write-Host $invite
    } finally {
        $token.Dispose()
        if ($secure) {$secure.Dispose()}
        $plain=$null
        $invite=$null
    }
    Export-NgrokSite $Hostname
    return
}
if ($Action -eq 'Stop' -and (Test-Path -LiteralPath $enabled)) {Remove-Item -LiteralPath $enabled}
if ($Action -eq 'Recover' -and (!(Test-Path -LiteralPath $enabled) -or (Get-Content -LiteralPath $enabled -Raw).Trim() -ne (Get-FileHash -LiteralPath $secretFile).Hash)) {
    Write-NgrokState 'blocked'
    throw 'Missing or changed enrollment.'
}
# This reuses the existing engine guard and never launches an app or creates a distro.
$engine=Join-Path $root '.runtime/docker/engine'
$distro=Get-ChildItem 'HKCU:\Software\Microsoft\Windows\CurrentVersion\Lxss' | Get-ItemProperty | Where-Object DistributionName -eq 'ECG-Docker-D'
if (!$distro -or $distro.Version -ne 2 -or ($distro.BasePath -replace '^\\\\\?\\','').TrimEnd('\') -ne $engine) {
    throw 'Expected the existing D-drive engine for this checkout.'
}
if ($Action -in 'Check','Connect','Recover') {
    & (Join-Path $root 'scripts\setup\Setup-EcgLaptop.ps1') -Action Engine
}
$arguments=@('-d','ECG-Docker-D','--cd',$root,'--exec','sh','docker/ngrok.sh',$Action.ToLowerInvariant())
function Read-NgrokSetting([string]$Name) {
    $path=Join-Path $vault ($Name+'.dpapi')
    Assert-NgrokPath $path
    $secret=Get-Content -LiteralPath $path | ConvertTo-SecureString
    try {return [pscredential]::new('staging',$secret).GetNetworkCredential().Password}
    finally {$secret.Dispose()}
}

if ($Action -in 'Check','Stop','Status') {
    & wsl.exe @arguments
    if ($LASTEXITCODE) {throw "ngrok $Action failed."}
    if ($Action -eq 'Stop') {Write-NgrokState 'inactive'}
    if ($Action -eq 'Status' -and (Test-Path -LiteralPath $heartbeat)) {Get-Content -LiteralPath $heartbeat}
    return
}
foreach ($path in '.runtime/accounts','.runtime/accounts/supabase-prod-ca-2021.crt','.runtime/staging/candidates') {
    Assert-NgrokPath (Join-Path $root $path)
}
$settings=@{}
$encrypted=Get-Content -LiteralPath $secretFile | ConvertTo-SecureString
try {
    $enrollment=[pscredential]::new('agent',$encrypted).GetNetworkCredential().Password | ConvertFrom-Json -AsHashtable
    Assert-DevDomain $enrollment.host
    $settings.ECG_DB_SCHEMA='ecg_staging'
    $uri=Read-NgrokSetting 'web-url'
    if ($uri -notmatch '[?&]sslrootcert=[^&]+') {throw 'Missing Supabase CA.'}
    $settings.ECG_SUPABASE_DB_URL=$uri -replace '([?&]sslrootcert=)[^&]+','$1/run/supabase.crt'
    $settings.ECG_RECEIPT_SECRET=Read-NgrokSetting 'receipt'
    $settings.ECG_OWNER_TOTP_SECRET=Read-NgrokSetting 'otp'
    $mail=Read-NgrokSetting 'smtp' | ConvertFrom-Json
    foreach ($key in 'HOST','PORT','USER','PASSWORD','FROM') {$settings['ECG_SMTP_'+$key]=[string]$mail.$key}
    $enrollment.settings=$settings
    $enrollment | ConvertTo-Json -Depth 4 -Compress | & wsl.exe @arguments
    if ($LASTEXITCODE) {throw 'ngrok startup failed.'}
    if ($Action -eq 'Connect') {
        try {[IO.File]::WriteAllText($enabled,(Get-FileHash -LiteralPath $secretFile).Hash)}
        catch { $arguments[-1]='stop'; & wsl.exe @arguments; throw }
    }
    Write-NgrokState 'active'
    Write-Host ('https://'+$enrollment.host+'/open')
} finally {
    $encrypted.Dispose()
    $settings.Clear()
    $mail=$null
    $uri=$null
    $enrollment=$null
}
} catch {
    if ($Action -in 'Recover','Connect') {Write-NgrokState 'failed'}
    throw
} finally {$control.Dispose()}
