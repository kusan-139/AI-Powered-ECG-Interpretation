# Real disposable probe processes. No live service, dashboard or desktop changes.
$ErrorActionPreference='Stop'
. (Join-Path $PSScriptRoot '../scripts/internal/PrivateMonitor.ps1')
. (Join-Path $PSScriptRoot '../scripts/internal/PrivateAlerts.ps1')
$root=(Resolve-Path (Join-Path $PSScriptRoot '..')).Path
$base=Join-Path $root '.runtime/tmp'
if ($base -notlike 'D:\*' -or ((Get-Item $base).Attributes -band [IO.FileAttributes]::ReparsePoint)) {throw 'Expected temporary storage on D.'}
$dir=Join-Path $base ('monitor-'+[guid]::NewGuid().ToString('N'))
$python=Join-Path $root '.venv-local/Scripts/python.exe'
$alerts=Join-Path $dir 'alerts.json'
$script:sent=0
function Send-EcgDesktopAlert($Change) {$script:sent++}
[void](New-Item -ItemType Directory -Path $dir)
try {
    & {
        $events=@(
            @{Id=107;RecordId=24218;TimeCreated=[DateTimeOffset]::FromUnixTimeSeconds(1797848259)},
            @{Id=42;RecordId=24213;TimeCreated=[DateTimeOffset]::FromUnixTimeSeconds(1797848258)}
        )
        function Get-WinEvent {return $events}
        $stale=New-EcgPoll $dir $true 10996040
        $stale.entry.at=1797859255
        if (!(Test-EcgSuspendedPoll $stale)) {throw 'Missed launch during sleep.'}
        Set-EcgPollStage $stale done suspended
        if ((Read-EcgTimings $stale.path).result -ne 'suspended') {throw 'Lost the sleep record.'}
        $stale.entry.at+=600
        if (Test-EcgSuspendedPoll $stale) {throw 'Unrelated sleep masked a real timeout.'}
        $stale.entry.at-=600
        $events[0].RecordId=24210
        if (Test-EcgSuspendedPoll $stale) {throw 'Reversed power events masked a real timeout.'}
    }
    foreach ($line in '','sentinel'.PadRight(262144,'x')) {
        $p=New-EcgPoll $dir $true
        Set-EcgPollStage $p inspect
        try {
            $null=Invoke-EcgMonitorTool $p $python @('-I','-B','-c','import time;time.sleep(20)') 500 10000 $line
            throw 'Accepted stalled subprocess.'
        } catch [TimeoutException] {}
        if ($p.entry.timeout -ne 'inspect' -or $p.clock.ElapsedMilliseconds -gt 6000) {throw 'Late or missing timeout.'}
        Set-EcgPollStage $p done alert
    }
    $p=New-EcgPoll $dir $false
    Set-EcgPollStage $p dashboard
    $code='import os,sys;assert all(os.environ[k].lower().startswith("d:") for k in ("TEMP","TMP","TMPDIR"));print(sys.stdin.read().strip())'
    $out=Invoke-EcgMonitorTool $p $python @('-I','-B','-c',$code) 5000 10000 'sentinel'
    if ($out.Trim() -ne 'sentinel') {throw 'Probe could not recover after a timeout.'}
    try {
        $null=Invoke-EcgMonitorTool $p $python @('-I','-B','-c','import sys;sys.exit("sentinel")') 5000 10000
        throw 'Accepted failed probe.'
    } catch {if ($_.Exception.Message -ne 'Private monitor subprocess failed.') {throw}}
    if ($p.entry.dashboardFailure -ne 'delivery') {throw 'Missing dashboard diagnostic.'}
    foreach ($exitCode in 41,42) {
        try {
            $null=Invoke-EcgMonitorTool $p $python @('-I','-B','-c',"raise SystemExit($exitCode)") 5000 30000
            throw 'Accepted failed delivery.'
        } catch {if ($_.Exception.Message -ne 'Private monitor subprocess failed.') {throw}}
        $expected=if ($exitCode -eq 41) {'freshness'} else {'readback'}
        if ($p.entry.dashboardFailure -ne $expected) {throw 'Incorrect dashboard diagnostic.'}
    }
    # Simulate a forced exit before the last timing write and a late next poll.
    $p=New-EcgPoll $dir $true 205001
    if ($p.history.runs[-2].result -ne 'interrupted') {throw 'Lost interrupted run.'}
    Set-EcgPollStage $p notification
    $state=Update-EcgAlerts $alerts 1 @('monitor') -DeferDelivery
    try {
        Send-EcgPendingAlert $alerts $state $p
        throw 'Expired budget was ignored.'
    } catch [TimeoutException] {}
    if ($p.entry.timeout -ne 'notification' -or $p.entry.notificationFailure -ne 'deadline' -or
        !(Read-EcgAlerts $alerts).pending) {throw 'Lost pending notice.'}
    Update-EcgAlerts $alerts 2 @('monitor')
    if ((Read-EcgAlerts $alerts).pending -or $script:sent -ne 1) {throw 'Delivery retry failed.'}
    Set-EcgPollStage $p done failed
    if ((Get-Content $p.path -Raw) -match 'sentinel|python|ECG_') {throw 'Probe contents in timing history.'}
    $p=New-EcgPoll $dir $true 51000
    try {
        Start-EcgRecoveryBudget $p
        throw 'Started a late repair.'
    } catch {if ($_.Exception.Message -ne 'Insufficient recovery time.') {throw}}
    if ($p.deadlines.monitor -ne 140000) {throw 'Late repair altered the normal deadline.'}
    $p=New-EcgPoll $dir $true 22000
    Start-EcgRecoveryBudget $p
    if ($p.deadlines.inspect -ne 165000 -or $p.deadlines.monitor -ne 180000 -or
        $p.deadlines.journal -ge 205000) {throw 'Invalid cold-start budget.'}
    Set-EcgPollStage $p tls
    Set-EcgPollStage $p inspect
    Set-EcgPollStage $p done healthy
    if (($p.entry.durationsMs.Values | Measure-Object -Sum).Sum -ne $p.entry.elapsedMs) {throw 'Double-counted stage time.'}
    foreach ($index in 1..49) {
        $p=New-EcgPoll $dir $true
        Set-EcgPollStage $p done healthy
    }
    if (@(Read-EcgTimings $p.path).Count -ne 48) {throw 'Unbounded timing history.'}
    Write-Output 'Private monitor deadlines, blocked input, recovery, notification retry and timing history passed.'
} finally {
    foreach ($file in $alerts,(Join-Path $dir 'monitor-timing.json')) {
        if (Test-Path -LiteralPath $file) {Remove-Item -LiteralPath $file}
    }
    [IO.Directory]::Delete($dir)
}
