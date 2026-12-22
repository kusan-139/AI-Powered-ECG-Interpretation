# Arm an observation only. This script never restarts Windows or launches Docker.
[CmdletBinding()]
param([switch]$Arm,[switch]$Observe)
$EcgRoot = Split-Path -Parent (Split-Path -Parent $PSScriptRoot)
$ErrorActionPreference='Stop'
if ($Arm -and $Observe) {throw 'Choose one Windows boot action.'}
if ($EcgRoot -notlike 'D:\*') {throw 'Expected the private D-drive project.'}
foreach ($part in 'PrivateTasks','PrivateContinuity','PrivateMonitor','PrivateBootCheck','PrivateColdStart') {
    . (Join-Path $EcgRoot "scripts\internal\$part.ps1")
}
$shell=Get-EcgTaskShell
if ([Environment]::ProcessPath -ne $shell) {throw 'Use the private task shell.'}
$folder=Join-Path $EcgRoot '.runtime/staging'
$path=Join-Path $folder 'windows-boot-watch.json'
if (!$Arm -and !$Observe) {
    $status=Read-EcgBootWatch $path
    $status | ConvertTo-Json -Depth 9
    return
}
$lockPath=Join-Path $folder 'windows-boot.lock'
if ((Test-Path -LiteralPath $lockPath) -and ((Get-Item -LiteralPath $lockPath).Attributes -band [IO.FileAttributes]::ReparsePoint)) {
    throw 'Unexpected Windows boot lock.'
}
$lock=[IO.File]::Open($lockPath,'OpenOrCreate','ReadWrite','None')
try {
    $previous=if (Test-Path -LiteralPath $path) {Read-EcgBootWatch $path}
    $context=Get-EcgFullBoot
    if ($Arm) {
        Assert-EcgColdEnabled $folder
        if ($previous -and $previous.status -notin 'passed','needs_review') {
            throw 'A Windows restart check is already armed.'
        }
        # Validate the current tasks, disk reserve and services before recording the baseline.
        $snapshot=& (Join-Path $EcgRoot 'scripts\testing\Test-EcgRestart.ps1') -PassThru
        $baseline=Get-Content -LiteralPath $snapshot.FullName -Raw | ConvertFrom-Json
        if (!$baseline.ready -or $baseline.bootRecord -ne $context.record) {throw 'Invalid pre-restart state.'}
        $watch=@{version=1;before=$context;baseline=$snapshot.Name;baselineHash=(Get-FileHash -LiteralPath $snapshot.FullName).Hash
            armed=[DateTimeOffset]::UtcNow.ToUnixTimeSeconds();status='waiting_for_full_restart';attempts=0}
        Write-EcgBootWatch $path $watch
        Write-Output "Armed on Windows startup record $($context.record). Waiting for a later full Windows boot."
        return
    }
    if (!$previous -or $previous.status -in 'passed','needs_review') {return}
    $watch=$previous
    $watch.after=$context
    $monitors=@(Read-EcgTimings (Join-Path $folder 'monitor-timing.json'))
    $starts=@(Read-EcgTimings (Join-Path $folder 'docker-startup.json'))
    $watch.status=Get-EcgBootReadiness $watch.before $context $monitors $starts
    if ($watch.status -ne 'ready') {
        Write-EcgBootWatch $path $watch
        Write-Output $watch.status
        return
    }
    # Run outside the health lock, after Task Scheduler records the last result.
    $name='ECG Research - Private staging health'
    foreach ($i in 1..20) {
        $task=Get-ScheduledTask -TaskName $name -TaskPath '\'
        if ($task.State -eq 'Ready') {break}
        Start-Sleep -Seconds 1
    }
    $info=Get-ScheduledTaskInfo -InputObject $task
    if ($task.State -ne 'Ready' -or $info.LastTaskResult -notin 0,1 -or
        ([DateTimeOffset]$info.LastRunTime).ToUnixTimeSeconds() -ne $monitors[-1].taskStart) {
        $watch.status='waiting_for_task_completion'
        Write-EcgBootWatch $path $watch
        return
    }
    if ($watch.attempts -ge 3) {
        $watch.status='needs_review'
        Write-EcgBootWatch $path $watch
        return
    }
    $watch.attempts++
    $watch.status='checking_release'
    $watch.startup=$starts[-1]
    $watch.taskResult=$info.LastTaskResult
    Write-EcgBootWatch $path $watch
    try {
        if ($watch.baseline -notmatch '^readiness-[0-9]{8}T[0-9]{9}Z\.json$' -or
            (Get-FileHash -LiteralPath (Join-Path $folder $watch.baseline)).Hash -ne $watch.baselineHash -or
            $context.boot -le $watch.armed) {throw 'Invalid restart baseline.'}
        $began=[DateTime]::UtcNow
        & (Join-Path $EcgRoot 'scripts\testing\Test-EcgRelease.ps1') -Continuity -Restore
        $file=Get-ChildItem -LiteralPath $folder -Filter 'release-*.json' -File |
            Where-Object LastWriteTimeUtc -ge $began | Sort-Object Name | Select-Object -Last 1
        if (!$file -or ($file.Attributes -band [IO.FileAttributes]::ReparsePoint)) {throw 'Missing fresh report.'}
        $release=Get-Content -LiteralPath $file.FullName -Raw | ConvertFrom-Json
        if ($release.failed.Count -or !$release.backup.local_drill -or $release.continuity.boot_record -ne $context.record -or
            $release.continuity.timings.Count -ne 2 -or $release.continuity.starts[-1] -ne $monitors[-1].taskStart) {
            throw 'Unmatched restart and release evidence.'
        }
        $watch.release=$file.Name
        $watch.releaseHash=(Get-FileHash -LiteralPath $file.FullName).Hash
        $watch.warnings=@($release.warnings)
        $watch.checks=$release.continuity.timings
        $watch.status='passed'
    } catch {
        $watch.status=if ($watch.attempts -ge 3) {'needs_review'} else {'retry_release'}
        Write-EcgBootWatch $path $watch
        throw 'Post-restart release verification did not pass. Review the private status and release reports.'
    }
    Write-EcgBootWatch $path $watch
    $archive=Join-Path $folder "windows-boot-$($context.record)-$($watch.armed).json"
    [IO.File]::Copy($path,$archive,$false)
    Write-Output "Full Windows restart verified. $archive"
} finally {$lock.Dispose()}
