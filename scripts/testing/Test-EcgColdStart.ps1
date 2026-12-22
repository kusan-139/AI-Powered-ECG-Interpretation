# Run a real cold-start rehearsal only on the idle, dedicated private engine.
[CmdletBinding()]
param([switch]$Exercise,[switch]$Verify)
$EcgRoot = Split-Path -Parent (Split-Path -Parent $PSScriptRoot)
$ErrorActionPreference='Stop'
if ($Exercise -and $Verify) {throw 'Choose exercise or verification.'}
if ($EcgRoot -notlike 'D:\*') {throw 'Run the cold-start check from D.'}
. (Join-Path $EcgRoot 'scripts\internal\PrivateTasks.ps1')
. (Join-Path $EcgRoot 'scripts\internal\PrivateServices.ps1')
. (Join-Path $EcgRoot 'scripts\internal\PrivateColdStart.ps1')
. (Join-Path $EcgRoot 'scripts\internal\PrivateRehearsal.ps1')
. (Join-Path $EcgRoot 'scripts\internal\PrivateMonitor.ps1')
$folder=Join-Path $EcgRoot '.runtime/staging'
$shell=Get-EcgTaskShell
$spec=Get-EcgTaskSpecs | Where-Object role -eq health
$task=Get-ScheduledTask -TaskName $spec.name -TaskPath '\'
Assert-EcgTask $task $spec $shell
if ($task.Settings.ExecutionTimeLimit -ne 'PT4M') {throw 'Check the health task limit.'}
Assert-EcgColdEnabled $folder
$docker=Join-Path $EcgRoot 'scripts\deployment\Invoke-EcgDocker.ps1'
if ($Verify) {
    $off=Get-ChildItem -LiteralPath $folder -File -Filter 'cold-offline-*.json' | Sort-Object Name | Select-Object -Last 1
    $release=Get-ChildItem -LiteralPath $folder -File -Filter 'release-*.json' | Sort-Object Name | Select-Object -Last 1
    foreach ($file in $off,$release) {
        if (!$file -or ($file.Attributes -band [IO.FileAttributes]::ReparsePoint)) {throw 'Expected rehearsal and release artifacts.'}
    }
    $event=Get-Content -LiteralPath $off.FullName -Raw | ConvertFrom-Json
    $report=Get-Content -LiteralPath $release.FullName -Raw | ConvertFrom-Json
    $start=@(Read-EcgTimings (Join-Path $folder 'docker-startup.json') | Where-Object at -ge $event.offline)
    if ($start.Count -ne 1 -or $start[0].result -ne 'healthy' -or $start[0].initial -ne 'offline' -or $start[0].timeout) {
        throw 'Expected one successful startup from an offline engine.'
    }
    $cold=$start[0]
    foreach ($stage in 'engine','publish','relay','tls','inspect') {
        if (!$cold.durationsMs.ContainsKey($stage)) {throw 'Incomplete startup evidence.'}
    }
    $history=@(Read-EcgTimings (Join-Path $folder 'monitor-timing.json') | Where-Object at -ge $event.offline)
    $first=$history[0]
    $pair=$report.continuity.timings
    $last=Get-ScheduledTaskInfo -InputObject $task
    if ($event.engine -ne 'ECG-Docker-D' -or $event.daemon -ne 'stopped' -or $event.windowsPort -ne 'absent' -or
        $event.offline -ge $event.next -or !$first.scheduled -or !$first.durationsMs.recovery -or
        [Math]::Abs($first.at-$first.durationsMs.startup/1000-$event.next) -gt 10 -or
        $cold.at -lt $first.at -or $cold.at -gt $first.at+$first.elapsedMs/1000+2 -or
        $report.failed.Count -or !$report.backup.local_drill -or $pair.Count -ne 2 -or
        $pair[0].started -lt $event.next-2 -or $pair[1].started -lt $cold.at+$cold.elapsedMs/1000 -or
        $report.continuity.boot -gt $event.offline -or $task.State -ne 'Ready' -or $last.LastTaskResult -ne 0 -or
        ([DateTimeOffset]$last.LastRunTime).ToUnixTimeSeconds() -ne $pair[1].started) {
        throw 'Run a fresh continuity and restore verification after two healthy scheduled observations.'
    }
    if ((Get-EcgGatewayBindings) -ne 'dual' -or (Get-EcgListener 8091) -ne 'present' -or
        (& $docker -Action HttpsInspect | ConvertFrom-Json).state -ne 'healthy') {throw 'Private listeners not ready.'}
    $out=Join-Path $folder ('cold-verified-'+[DateTime]::UtcNow.ToString('yyyyMMddTHHmmssfffZ')+'.json')
    @{version=1;offline=$off.Name;offlineHash=(Get-FileHash $off.FullName).Hash;startup=$cold
      scheduled=$first;release=$release.Name;releaseHash=(Get-FileHash $release.FullName).Hash
      checks=$pair;listeners='dual';taskResult=$last.LastTaskResult} |
        ConvertTo-Json -Depth 7 | Out-File -LiteralPath $out -NoClobber -Encoding ascii
    Get-FileHash -LiteralPath $out | Format-List Hash,Path
    return
}
if (!$Exercise) {
    $runs=@(Read-EcgTimings (Join-Path $folder 'docker-startup.json'))
    $runs | Select-Object -Last 3 | ConvertTo-Json -Depth 5
    return
}
$rehearsal=Open-EcgRehearsalLock
$healthLock=$coldLock=$null
try {
    foreach ($name in 'health.lock','docker-startup.lock') {
        $file=Join-Path $folder $name
        if ((Test-Path -LiteralPath $file) -and ((Get-Item $file).Attributes -band [IO.FileAttributes]::ReparsePoint)) {throw 'Unexpected lock path.'}
    }
    $healthLock=[IO.File]::Open((Join-Path $folder 'health.lock'),'OpenOrCreate','ReadWrite','None')
    $coldLock=Open-EcgColdLock $folder
    if (!$coldLock -or $task.State -ne 'Ready' -or (Get-EcgListener 8091) -ne 'present' -or
        (Get-EcgGatewayBindings) -ne 'dual' -or (& $docker -Action HttpsInspect | ConvertFrom-Json).state -ne 'healthy') {
        throw 'Expected an idle task and verified private services.'
    }
    $names=@(& wsl.exe -d ECG-Docker-D --exec docker --host unix:///var/run/docker.sock ps --format '{{.Names}}')
    if ($LASTEXITCODE -or (($names|Sort-Object) -join ',') -ne 'ecg-https-edge-1,ecg-https-web-1') {
        throw 'Other containers are running. Leave the engine alone.'
    }
    $next=(Get-ScheduledTaskInfo -InputObject $task).NextRunTime
    if (($next-(Get-Date)).TotalSeconds -lt 65) {throw 'Wait for the next scheduled check before exercising.'}
    if (Get-CimInstance -Namespace root/StandardCimv2 -ClassName MSFT_NetTCPConnection -Filter 'State=5 AND LocalPort=8443' -OperationTimeoutSec 8) {
        throw 'Private HTTPS has connected clients.'
    }
    Assert-EcgColdEnabled $folder
    $before=[DateTimeOffset]::UtcNow.ToUnixTimeSeconds()
    $null=& $docker -Action HttpsStop -Supervised
    # Shut down only this idle daemon, allowing WSL to exit on its own.
    $shutdown='set -eu
    test "$WSL_DISTRO_NAME" = ECG-Docker-D
    running=$(docker --host unix:///var/run/docker.sock ps -q)
    test -z "$running"
    pid=$(cat /var/run/docker.pid)
    test "$(pidof dockerd)" = "$pid"
    test "$(cat /proc/$pid/comm)" = dockerd
    kill -TERM "$pid"
    for i in $(seq 1 30); do test -d "/proc/$pid" || exit 0; sleep 1; done
    exit 1'
    & wsl.exe -d ECG-Docker-D --exec sh -c ($shutdown.Replace("`r",''))
    if ($LASTEXITCODE -or (Get-EcgGatewayBindings) -ne 'absent') {throw 'Cold state not verified.'}
    $off=[DateTimeOffset]::UtcNow.ToUnixTimeSeconds()
    $path=Join-Path $folder ("cold-offline-$off.json")
    @{before=$before;offline=$off;next=([DateTimeOffset]$next).ToUnixTimeSeconds();engine='ECG-Docker-D'
      windowsPort='absent';daemon='stopped'} | ConvertTo-Json | Out-File -LiteralPath $path -NoClobber -Encoding ascii
    Write-Output "Verified cold state. Waiting for normal scheduling at $next. Evidence $path"
} finally {
    if ($coldLock) {$coldLock.Dispose()}
    if ($healthLock) {$healthLock.Dispose()}
    $rehearsal.Dispose()
}
