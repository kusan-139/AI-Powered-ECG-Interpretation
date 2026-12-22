# Default is inspection only. Exercise stops only the two supervised private web services.
[CmdletBinding()]
param([switch]$Exercise,[switch]$AfterBoot,[switch]$PassThru)
$EcgRoot = Split-Path -Parent (Split-Path -Parent $PSScriptRoot)
$ErrorActionPreference='Stop'
if ($Exercise -and $AfterBoot) {throw 'Choose one restart check.'}
. (Join-Path $EcgRoot 'scripts\internal\PrivateTasks.ps1')
. (Join-Path $EcgRoot 'scripts\internal\PrivateServices.ps1')
. (Join-Path $EcgRoot 'scripts\internal\PrivateContinuity.ps1')
. (Join-Path $EcgRoot 'scripts\internal\PrivateStorage.ps1')
. (Join-Path $EcgRoot 'scripts\internal\PrivateRehearsal.ps1')
Assert-EcgStorage Inspect
$shell=Get-EcgTaskShell
$folder=Join-Path $EcgRoot '.runtime/staging'
$docker=Join-Path $EcgRoot 'scripts\deployment\Invoke-EcgDocker.ps1'
$context=Get-EcgBootContext
$boot=$context.boot
$tasks=@{}
foreach ($spec in Get-EcgTaskSpecs) {
    $task=Get-ScheduledTask -TaskPath '\' -TaskName $spec.name
    Assert-EcgTask $task $spec $shell
    if ($spec.role -eq 'health' -and $task.Settings.ExecutionTimeLimit -ne 'PT4M') {
        throw 'Check the four-minute health task limit. Use scripts\monitoring\Test-EcgHealth.ps1 -TaskLimitMinutes 4 when idle.'
    }
    $tasks[$spec.role]=$task
}
if (!(Test-Path (Join-Path $folder 'recovery.enabled') -PathType Leaf) -or
    (Test-Path (Join-Path $folder 'https.paused'))) {throw 'Recovery is disabled or paused.'}
if ($AfterBoot) {
    $last=Get-ChildItem -LiteralPath $folder -Filter 'exercise-*.json' -File | Sort-Object Name | Select-Object -Last 1
    $prior=if ($last) {Get-Content $last.FullName -Raw | ConvertFrom-Json}
    if (!$prior.boot -or $prior.boot -ge $boot -or $prior.at -lt $prior.boot -or $prior.at -ge $boot -or
        $prior.mode -ne 'exercise' -or
        $prior.ready -eq $false -or $prior.health.native -ne 'started' -or
        $prior.health.https.state -ne 'healthy' -or !$prior.health.https.restored) {
        throw 'No successful exercise from an earlier Windows boot. No reboot was performed.'
    }
}

function Wait-EcgTaskRun($Task,[int]$Timeout) {
    $before=(Get-ScheduledTaskInfo -InputObject $Task).LastRunTime
    Start-ScheduledTask -InputObject $Task
    $deadline=[DateTime]::UtcNow.AddSeconds($Timeout)
    do {
        Start-Sleep -Seconds 2
        $current=Get-ScheduledTask -TaskName $Task.TaskName -TaskPath '\'
        $info=Get-ScheduledTaskInfo -InputObject $current
        if ($info.LastRunTime -gt $before -and $current.State -eq 'Ready') {return}
    } while ([DateTime]::UtcNow -lt $deadline)
    throw "Timed out waiting for $($Task.TaskName)."
}

function Assert-EcgPrivateWeb {
    if ((Get-EcgListener 8091) -ne 'present' -or (Get-EcgGatewayBindings) -ne 'dual' -or
        (& $docker -Action HttpsInspect | ConvertFrom-Json).state -ne 'healthy') {
        throw 'Expected both verified private listeners.'
    }
}
function Test-EcgProcessTree([string]$Suffix) {
    $processes=@(Get-CimInstance Win32_Process -Filter "Name='python.exe'" |
        Where-Object {$_.CommandLine -and $_.CommandLine.EndsWith($Suffix) -and $_.ExecutablePath -in
            (Join-Path $EcgRoot '.runtime/python/python.exe'),(Join-Path $EcgRoot '.venv-local/Scripts/python.exe')})
    $wrapper=@($processes|Where-Object ExecutablePath -eq (Join-Path $EcgRoot '.venv-local/Scripts/python.exe'))
    if ($processes.Count -ne 2 -or $wrapper.Count -ne 1 -or $wrapper[0].ProcessId -notin $processes.ParentProcessId) {return $false}
    $launch=Get-CimInstance Win32_Process -Filter "ProcessId=$($wrapper[0].ParentProcessId)"
    return $launch.ExecutablePath -eq $shell
}

if ($Exercise) {
    $lock=Open-EcgRehearsalLock
    try {
        Assert-EcgPrivateWeb
        if ($tasks.backup.State -ne 'Ready' -or $tasks.worker.State -ne 'Running') {throw 'Check worker and backup status.'}
        Wait-EcgTaskRun $tasks.backup 120
        if ((Get-ScheduledTaskInfo -InputObject $tasks.backup).LastTaskResult -ne 0) {throw 'Backup task failed.'}
        $healthLock=[IO.File]::Open((Join-Path $folder 'health.lock'),'Open','ReadWrite','None')
        $stopped=$false
        try {
            if ((Get-ScheduledTask -TaskName $tasks.health.TaskName -TaskPath '\').State -ne 'Ready') {throw 'Health task busy.'}
            if (Get-NetTCPConnection -State Established -ErrorAction SilentlyContinue | Where-Object LocalPort -in 8091,8443) {
                throw 'A private site has active clients.'
            }
            $web=Get-Process -Id (Get-NetTCPConnection -State Listen -LocalPort 8091).OwningProcess
            [void]$web.Handle
            if ((Get-EcgListener 8091) -ne 'present' -or $web.Path -ne (Join-Path $EcgRoot '.runtime/python/python.exe')) {
                throw 'Web process changed.'
            }
            $stopped=$true
            & $docker -Action HttpsStop -Supervised
            if ($web.HasExited -or (Get-EcgListener 8091) -ne 'present' -or
                (Get-NetTCPConnection -State Listen -LocalPort 8091).OwningProcess -ne $web.Id -or
                (Get-NetTCPConnection -State Established -ErrorAction SilentlyContinue | Where-Object LocalPort -eq 8091)) {
                throw 'Native process changed or is busy.'
            }
            Stop-Process -InputObject $web
            Start-Sleep -Seconds 3
            if ((Get-EcgListener 8091) -ne 'absent' -or (Get-EcgGatewayBindings) -ne 'absent') {throw 'Listeners did not stop.'}
            Write-Output 'Both staging listeners absent. Starting the existing health task.'
        } finally {
            $healthLock.Dispose()
            if ($stopped) {Wait-EcgTaskRun $tasks.health 135}
        }
    } finally {$lock.Dispose()}
}
Assert-EcgPrivateWeb
if (!(Test-EcgProcessTree ' -m api.worker --device cuda:0') -or !(Test-EcgProcessTree ' -m api.serve --port 8091')) {
    throw 'Check worker or web process count and D-drive parent identity.'
}
$health=Get-Content (Join-Path $folder 'health.json') -Raw | ConvertFrom-Json
$alerts=Get-Content (Join-Path $folder 'alerts.json') -Raw | ConvertFrom-Json
$now=[DateTimeOffset]::UtcNow.ToUnixTimeSeconds()
if ($health.at -lt $boot -or $health.at -lt $context.resume -or $health.at -gt $now -or $now-$health.at -gt 420 -or !$health.recovery -or
    !$health.backup_checked -or $health.https.state -ne 'healthy' -or $health.native -notin 'started','present' -or
    $alerts.pending -or $alerts.at -ne $health.at -or
    (($alerts.active | Sort-Object) -join ',') -ne (($health.alerts | Sort-Object) -join ',') -or
    @($health.alerts | Where-Object {$_ -notin 'disk','disk_reserve','disk_critical'}).Count) {
    throw 'Check current health, alerts and recovery status.'
}
if ($Exercise -and ($health.native -ne 'started' -or !$health.https.restored)) {throw 'Missing recovery evidence.'}
$checks=@{}
foreach ($role in $tasks.Keys) {
    $info=Get-ScheduledTaskInfo -InputObject $tasks[$role]
    $last=([DateTimeOffset]$info.LastRunTime).ToUnixTimeSeconds()
    if ($role -eq 'health' -and $last -lt $context.resume) {throw 'Wait for a completed health task after resume.'}
    $expected=if ($role -eq 'worker') {267009} elseif ($role -eq 'health' -and $health.alerts.Count) {1} else {0}
    if ($last -lt $boot -or $info.LastTaskResult -ne $expected) {throw "Check the $role task result."}
    $checks[$role]=@{started=$last;result=$info.LastTaskResult;onD=$true}
}
$mode=if ($Exercise) {'exercise'} elseif ($AfterBoot) {'afterboot'} else {'readiness'}
$out=Join-Path $folder ($mode+'-'+[DateTime]::UtcNow.ToString('yyyyMMddTHHmmssfffZ')+'.json')
$free=[IO.DriveInfo]::new('D').AvailableFreeSpace
$blocked=!(Get-EcgSpacePlan $free Rehearsal).allowed -or
    'disk_reserve' -in $health.alerts -or 'disk_critical' -in $health.alerts
$data=@{mode=$mode;boot=$boot;at=$now;tasks=$checks;freeBytes=$free
    bootRecord=$context.record;resume=$context.resume;healthLimit=$tasks.health.Settings.ExecutionTimeLimit
    serviceChecksPassed=$true;reserveBlocked=$blocked;ready=(!$blocked)
    health=$health;runtime=(Get-FileHash -LiteralPath $shell).Hash;workerRequiresAC=$tasks.worker.Settings.DisallowStartIfOnBatteries}
$data|ConvertTo-Json -Depth 7|Out-File -NoClobber -FilePath $out -Encoding ascii
if (!$PassThru) {Write-Output "Verified services ($mode). $out"}
if ($blocked) {throw 'D-drive reserve blocked readiness. Require 1.5 GiB free and a fresh health sample.'}
if ($PassThru) {Get-Item -LiteralPath $out}
