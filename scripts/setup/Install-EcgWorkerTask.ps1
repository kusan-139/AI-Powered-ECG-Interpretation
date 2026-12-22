# Run from PowerShell 7 under the Windows user who provisioned staging.
$EcgRoot = Split-Path -Parent (Split-Path -Parent $PSScriptRoot)
$ErrorActionPreference = 'Stop'
$name = 'ECG Research - Private staging worker'
$who = [Security.Principal.WindowsIdentity]::GetCurrent().Name
$runner = (Resolve-Path -LiteralPath (Join-Path $EcgRoot 'scripts\deployment\Start-EcgStaging.ps1')).Path
$private = (Resolve-Path -LiteralPath (Join-Path $EcgRoot '.runtime/staging')).Path
if ((Get-Item -LiteralPath $private).Attributes -band [IO.FileAttributes]::ReparsePoint) {
    throw 'Unexpected staging directory'
}
if ((Get-Acl -LiteralPath $private).Access | Where-Object { $_.IdentityReference.Value -ne $who }) {
    throw 'Staging directory must be private to the provisioning user'
}
foreach ($key in 'worker-url.dpapi','training.dpapi','receipt.dpapi') {
    if (-not (Test-Path -LiteralPath (Join-Path $private $key) -PathType Leaf)) {throw 'Missing private worker configuration'}
}
function Get-InstallationValue([string]$File) {
    $value = Get-Content -LiteralPath (Join-Path $private $File) | ConvertTo-SecureString
    return [pscredential]::new('staging',$value).GetNetworkCredential().Password
}
if ((Get-InstallationValue 'training.dpapi') -ceq (Get-InstallationValue 'receipt.dpapi')) {
    throw 'Configure independent receipt and training keys before installing'
}
. (Join-Path $EcgRoot 'scripts\internal\PrivateTasks.ps1')
$action = New-ScheduledTaskAction -Execute (Get-EcgTaskShell) -WorkingDirectory $EcgRoot -Argument ('-NoLogo -NoProfile -NonInteractive -WindowStyle Hidden -File "' + $runner + '" -Worker')
$principal = New-ScheduledTaskPrincipal -UserId $who -LogonType Interactive -RunLevel Limited
$login = New-ScheduledTaskTrigger -AtLogOn -User $who
$settings = New-ScheduledTaskSettingsSet -StartWhenAvailable -MultipleInstances IgnoreNew -ExecutionTimeLimit ([TimeSpan]::Zero) -RestartCount 3 -RestartInterval (New-TimeSpan -Minutes 2) -DontStopIfGoingOnBatteries
if (Get-ScheduledTask -TaskName $name -ErrorAction SilentlyContinue) {
    throw 'Task already exists. Verify the registered action and use Start-ScheduledTask.'
}
Register-ScheduledTask -TaskName $name -Action $action -Trigger $login -Settings $settings -Principal $principal -Description 'Poll the private ECG staging queue as a restricted DB worker. No automatic deployment.' | Select-Object TaskName,State
Start-ScheduledTask -TaskName $name
