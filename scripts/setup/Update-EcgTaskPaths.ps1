#Requires -Version 7
# Upgrade the five known tasks in place. The default is a read-only preview.
[CmdletBinding(SupportsShouldProcess)]
param([switch]$Apply)
$ErrorActionPreference = 'Stop'
$EcgRoot = Split-Path -Parent (Split-Path -Parent $PSScriptRoot)
. (Join-Path $EcgRoot 'scripts\internal\PrivateTasks.ps1')
$shell = Get-EcgTaskShell
$specs = @(Get-EcgTaskSpecs) + @(
    @{name='ECG Research - ngrok demo recovery'; file='scripts\deployment\Invoke-EcgNgrok.ps1';
      flags='-NoProfile -NoLogo -NonInteractive'; extra=' -Action Recover'}
    @{name='ECG Research - public link restart check'; file='scripts\monitoring\Test-EcgTunnelBoot.ps1';
      flags='-NoProfile -NonInteractive'; extra=' -Action Observe'}
)
$user = [Security.Principal.WindowsIdentity]::GetCurrent()
$known = Get-ScheduledTask -TaskPath '\' | Where-Object TaskName -in $specs.name
$changes = foreach ($task in $known) {
    $spec = $specs | Where-Object name -eq $task.TaskName
    $action = $task.Actions[0]
    $file = Join-Path $EcgRoot $spec.file
    $old = Join-Path $EcgRoot (Split-Path -Leaf $file)
    $prefix = $spec.flags + ' -WindowStyle Hidden -File "'
    $expected = $prefix + $file + '"' + $spec.extra
    if ($task.Actions.Count -ne 1 -or $action.Execute -ne $shell -or
        $action.WorkingDirectory -ne $EcgRoot -or $task.Principal.RunLevel -ne 'Limited' -or
        $task.Principal.LogonType -ne 'Interactive' -or
        $task.Principal.UserId -notin $user.Name,$user.User.Value,($user.Name -split '\\')[-1] -or
        $action.Arguments -notin $expected,($prefix + $old + '"' + $spec.extra)) {
        throw "Unexpected task definition for $($task.TaskName). Review it manually."
    }
    foreach ($part in 'scripts',(Split-Path $spec.file),$spec.file) {
        if ((Get-Item -LiteralPath (Join-Path $EcgRoot $part)).Attributes -band [IO.FileAttributes]::ReparsePoint) {
            throw "Redirected scripts path for $($task.TaskName)."
        }
    }
    if ($action.Arguments -eq $expected) {continue}
    if ($task.State -eq 'Running' -and $spec.role -ne 'worker') {throw "Wait for $($task.TaskName) to finish."}
    [pscustomobject]@{Name=$task.TaskName; Before=$action; After=$expected}
}
if (!$changes) {Write-Host 'No matching tasks need updates.'; return}
$done = @()
try {
    foreach ($change in $changes) {
        $name = $change.Name
        if (!$Apply) {Write-Output "$name -> $($change.After)"; continue}
        if (!$PSCmdlet.ShouldProcess($name,'Change script path')) {continue}
        $now = Get-ScheduledTask -TaskPath '\' -TaskName $name
        if ($now.Actions.Count -ne 1 -or $now.Actions.Arguments -ne $change.Before.Arguments -or
            $now.Actions.Execute -ne $shell -or $now.Actions.WorkingDirectory -ne $EcgRoot) {
            throw "Task changed during migration: $name"
        }
        $action = New-ScheduledTaskAction -Execute $shell -WorkingDirectory $EcgRoot -Argument $change.After
        Set-ScheduledTask -TaskPath '\' -TaskName $name -Action $action | Out-Null
        $done += $change
        if ((Get-ScheduledTask -TaskPath '\' -TaskName $name).Actions[0].Arguments -ne $change.After) {
            throw "Could not verify $name."
        }
        Write-Output "Updated $name"
    }
} catch {
    foreach ($change in $done) {
        Set-ScheduledTask -TaskPath '\' -TaskName $change.Name -Action $change.Before | Out-Null
    }
    throw
}
