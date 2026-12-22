# Migrate only the registered ECG staging actions. Never replace a running process here.
[CmdletBinding()]
param([switch]$PrepareOnly)
$EcgRoot = Split-Path -Parent (Split-Path -Parent $PSScriptRoot)
$ErrorActionPreference='Stop'
. (Join-Path $EcgRoot 'scripts\internal\PrivateTasks.ps1')
. (Join-Path $EcgRoot 'scripts\internal\PrivateStorage.ps1')
Assert-EcgStorage Inspect
$private=Join-Path $EcgRoot '.runtime/staging'
$target=Join-Path $private 'task-pwsh'
$who=[Security.Principal.WindowsIdentity]::GetCurrent().Name
if (((Get-Item -LiteralPath $private).Attributes -band [IO.FileAttributes]::ReparsePoint) -or
    ((Get-Acl -LiteralPath $private).Access|Where-Object {$_.IdentityReference.Value -ne $who})) {throw 'Use the provisioning Windows account.'}
$original=Join-Path $PSHOME 'pwsh.exe'
if (!(Test-Path -LiteralPath $target)) {
    $signature=Get-AuthenticodeSignature -LiteralPath $original
    if ($PSVersionTable.PSVersion.Major -ne 7 -or $signature.Status -ne 'Valid' -or
        $signature.SignerCertificate.Subject -notmatch 'O=Microsoft Corporation,') {throw 'Expected a signed Microsoft PowerShell 7 installation.'}
    $entries=Get-ChildItem -LiteralPath $PSHOME -Force -Recurse
    if ($entries|Where-Object {$_.Attributes -band [IO.FileAttributes]::ReparsePoint}) {throw 'Unexpected runtime redirect.'}
    $files=@($entries|Where-Object {!$_.PSIsContainer})
    $bytes=($files|Measure-Object Length -Sum).Sum
    if ([IO.DriveInfo]::new('D').AvailableFreeSpace -lt (1536MB+$bytes+16MB)) {throw 'Insufficient D space for the private runtime and reserve.'}
    $stage=Join-Path $private ('task-prepare-'+[guid]::NewGuid().ToString('N'))
    [void](New-Item -ItemType Directory -Path $stage)
    foreach ($item in Get-ChildItem -LiteralPath $PSHOME -Force) {
        Copy-Item -LiteralPath $item.FullName -Destination $stage -Recurse -Force
    }
    foreach ($file in $files) {
        $copy=Join-Path $stage ([IO.Path]::GetRelativePath($PSHOME,$file.FullName))
        if ((Get-FileHash -LiteralPath $file.FullName).Hash -ne (Get-FileHash -LiteralPath $copy).Hash) {throw 'Task runtime copy failed verification.'}
    }
    [IO.Directory]::Move($stage,$target)
    Write-Output "Verified $($files.Count) runtime files on D ($bytes bytes)."
}
$shell=Get-EcgTaskShell
& $shell -NoLogo -NoProfile -NonInteractive -Command 'if ($PSVersionTable.PSVersion.Major -ne 7 -or $PSHOME -notlike "D:\*") {exit 1}; $PSVersionTable.PSVersion.ToString()'
if ($LASTEXITCODE) {throw 'Private PowerShell test failed.'}
if ($PrepareOnly) {return}
$tasks=@{}
foreach ($spec in Get-EcgTaskSpecs) {
    $task=Get-ScheduledTask -TaskPath '\' -TaskName $spec.name
    if ($task.Actions.Execute -eq $shell) {Assert-EcgTask $task $spec $shell;continue}
    Assert-EcgTask $task $spec $original
    $tasks[$spec.name]=$task
}
if (!$tasks.Count) {Write-Output 'Task actions already use D.';return}
$folder=Join-Path $private ('task-actions-'+[DateTime]::UtcNow.ToString('yyyyMMddTHHmmssfffZ'))
[void](New-Item -ItemType Directory -Path $folder)
foreach ($spec in Get-EcgTaskSpecs) {
    if ($tasks.ContainsKey($spec.name)) {
        Export-ScheduledTask -TaskPath '\' -TaskName $spec.name | Set-Content -LiteralPath (Join-Path $folder ($spec.role+'.xml')) -Encoding Unicode
    }
}
$changed=@()
try {
    foreach ($spec in Get-EcgTaskSpecs) {
        $task=$tasks[$spec.name]
        if (!$task) {continue}
        $action=New-ScheduledTaskAction -Execute $shell -WorkingDirectory $EcgRoot -Argument $task.Actions.Arguments
        [void](Set-ScheduledTask -TaskName $spec.name -TaskPath '\' -Action $action)
        $changed+=$spec.name
        Assert-EcgTask (Get-ScheduledTask -TaskPath '\' -TaskName $spec.name) $spec $shell
        Write-Output "Verified task action on D for $($spec.role)."
    }
} catch {
    foreach ($name in $changed) {[void](Set-ScheduledTask -TaskName $name -TaskPath '\' -Action $tasks[$name].Actions)}
    throw
}
Write-Output "Previous definitions saved under $folder."
