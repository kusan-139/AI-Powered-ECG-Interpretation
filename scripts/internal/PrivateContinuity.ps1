param([switch]$ReadScheduledContext)
# LastBootUpTime can shift after sleep. Use the system startup event for a stable identity.
$EcgRoot = Split-Path -Parent (Split-Path -Parent $PSScriptRoot)
function Get-EcgBootContext {
    $event=Get-WinEvent -FilterHashtable @{LogName='System';ProviderName='Microsoft-Windows-Kernel-General';Id=12} -MaxEvents 1 -ErrorAction Stop
    $boot=([DateTimeOffset]$event.TimeCreated).ToUnixTimeSeconds()
    $estimate=([DateTimeOffset](Get-CimInstance Win32_OperatingSystem).LastBootUpTime).ToUnixTimeSeconds()
    if (!$event.RecordId -or [Math]::Abs($boot-$estimate) -gt 120) {throw 'Check Windows startup event and clock.'}
    $resume=0L
    try {
        $wake=Get-WinEvent -FilterHashtable @{LogName='System';ProviderName='Microsoft-Windows-Power-Troubleshooter';Id=1} -MaxEvents 1 -ErrorAction Stop
        if ($wake.RecordId -gt $event.RecordId) {$resume=([DateTimeOffset]$wake.TimeCreated).ToUnixTimeSeconds()}
    } catch {
        if ($_.FullyQualifiedErrorId -notlike 'NoMatchingEventsFound*') {throw}
    }
    if ($resume -and $resume -lt $boot) {throw 'Check Windows resume event and clock.'}
    return @{boot=$boot;record=[long]$event.RecordId;resume=$resume}
}

function Read-EcgJournal([string]$Path) {
    $item=Get-Item -LiteralPath $Path -Force
    if ($item.PSIsContainer -or $item.Length -gt 65536 -or
        ($item.Attributes -band [IO.FileAttributes]::ReparsePoint)) {throw 'Invalid journal path.'}
    $data=Get-Content -LiteralPath $Path -Raw | ConvertFrom-Json -AsHashtable
    if ($data.samples.Count -notin (1..24)) {throw 'Invalid monitor history.'}
    return $data
}

function Add-EcgJournalSample($Data,$Sample) {
    $previous=$Data.samples[-1]
    if ($previous -and $previous.started -ge $Sample.started) {throw 'Duplicate or out-of-order observation.'}
    if (!$Data.first) {$Data.first=$Sample}
    $delta=$Sample.started-$previous.started
    if ($previous -and $delta -gt 420) {
        $Data.gapCount++
        $Data.lastGap=@{previous=$previous.started;next=$Sample.started;seconds=$delta}
    }
    $stable=($previous -and $previous.ok -and $Sample.ok -and !$Sample.nativeStarted -and
        !$Sample.httpsRestored -and $delta -ge 240 -and $delta -le 360)
    if ($stable -and !$Data.firstStableAt) {$Data.firstStableAt=$Sample.at}
    if (!$stable -or $previous.started -lt $Data.resume) {$Data.stableSince=$null}
    elseif (!$Data.stableSince) {$Data.stableSince=$previous.started}
    $Data.samples=@(($Data.samples+@($Sample)) | Select-Object -Last 24)
}

function New-EcgJournal([string]$Folder,$Context) {
    $data=@{version=2;boot=$Context.boot;record=$Context.record;resume=$Context.resume;first=$null
        samples=@();firstStableAt=$null;stableSince=$null;gapCount=0;lastGap=$null}
    # Only read legacy samples near this boot and observed after the actual startup event.
    $samples=foreach ($file in Get-ChildItem -LiteralPath $Folder -File -Filter 'continuity-*.json') {
        if ($file.Name -notmatch '^continuity-([0-9]{1,11})\.json$') {continue}
        $oldBoot=[long]$Matches[1]
        if ([Math]::Abs($oldBoot-$Context.boot) -gt 30) {continue}
        $old=Read-EcgJournal $file.FullName
        if ($old.version -ne 1 -or $old.boot -ne $oldBoot) {throw 'Unexpected legacy journal identity.'}
        foreach ($row in $old.samples) {
            if ($row.started -lt $Context.boot) {continue}
            if ($row.started -isnot [long] -or $row.at -isnot [long] -or $row.at -lt $row.started -or
                $row.at-$row.started -gt 120) {throw 'Invalid prior sample time.'}
            $copy=@{started=$row.started;at=$row.at}
            foreach ($name in 'ok','nativeStarted','httpsRestored','diskWarning') {
                if ($row[$name] -isnot [bool]) {throw 'Invalid prior sample status.'}
                $copy[$name]=$row[$name]
            }
            $copy
        }
    }
    foreach ($row in $samples | Sort-Object { $_.started }) {Add-EcgJournalSample $data $row}
    return $data
}

# Caller holds health.lock in the private staging folder.
function Add-EcgObservation([string]$Folder,$Context,[long]$Started,$Report,$Codes) {
    $Boot=[long]$Context.boot
    $at=[long]$Report.at
    if ($Boot -le 0 -or $Started -lt $Boot -or $at -lt $Started -or $at-$Started -gt 205) {
        throw 'Invalid monitor interval.'
    }
    $path=Join-Path $Folder "continuity-v2-$Boot.json"
    if (Test-Path -LiteralPath $path) {
        $data=Read-EcgJournal $path
        if ($data.version -ne 2 -or $data.boot -ne $Boot -or $data.record -ne $Context.record -or
            $data.resume -gt $Context.resume) {throw 'Inconsistent boot history.'}
        $data.resume=$Context.resume
    } else {$data=New-EcgJournal $Folder $Context}
    $ok=($Report.recovery -and $Report.backup_checked -and $Report.native -in 'present','started' -and
        $Report.https.state -eq 'healthy' -and !@($Codes | Where-Object {$_ -ne 'disk'}).Count)
    $sample=@{started=$Started;at=$at;ok=$ok;nativeStarted=($Report.native -eq 'started')
        httpsRestored=($Report.https.restored -eq $true);diskWarning=('disk' -in $Codes)}
    Add-EcgJournalSample $data $sample
    $temp=$path+'.'+[guid]::NewGuid().ToString('N')+'.tmp'
    try {
        [IO.File]::WriteAllText($temp,($data | ConvertTo-Json -Depth 5 -Compress))
        [IO.File]::Move($temp,$path,$true)
    } finally {if ([IO.File]::Exists($temp)) {[IO.File]::Delete($temp)}}
}

function Show-EcgContinuity([string]$Folder,$Context,[long]$Now) {
    $path=Join-Path $Folder "continuity-v2-$($Context.boot).json"
    if (!(Test-Path -LiteralPath $path)) {Write-Warning 'Waiting for the first scheduled sample.'; return}
    $data=Read-EcgJournal $path
    if ($data.version -ne 2 -or $data.record -ne $Context.record -or $data.boot -ne $Context.boot) {
        throw 'The monitor record belongs to another boot.'
    }
    $last=$data.samples[-1]
    $age=$Now-$last.at
    if ($Context.resume) {
        Write-Output ('Last Windows resume · '+[DateTimeOffset]::FromUnixTimeSeconds($Context.resume).ToLocalTime().ToString('yyyy-MM-dd HH:mm:ss zzz'))
    }
    if ($data.gapCount) {
        $gap=$data.lastGap
        $start=[DateTimeOffset]::FromUnixTimeSeconds($gap.previous).ToLocalTime().ToString('yyyy-MM-dd HH:mm:ss zzz')
        Write-Output ("Monitoring gaps · $($data.gapCount). Latest interval between checks began at $start and lasted $($gap.seconds) seconds. Availability during that interval is unknown.")
    }
    if ($age -lt 0 -or $age -gt 420) {Write-Warning 'Scheduled evidence is stale or the clock changed.'}
    elseif ($data.resume -ne $Context.resume -or $last.started -lt $Context.resume) {Write-Warning 'Waiting for the first scheduled check after wake.'}
    elseif (!$last.ok) {Write-Warning 'The latest scheduled check needs attention.'}
    elseif (!$data.stableSince) {Write-Warning 'Waiting for a second healthy scheduled check.'}
    else {Write-Output "Two scheduled checks passed. Latest observation is $age seconds old."}
}

if ($ReadScheduledContext) {
    # Read-only helper. Bound Windows event log and Task Scheduler queries together.
    $ErrorActionPreference='Stop'
    $task=Get-ScheduledTask -TaskName 'ECG Research - Private staging health' -TaskPath '\'
    if ($task.State -ne 'Running' -or $task.Actions.Execute -ne [Environment]::ProcessPath) {return}
    $run=Get-ScheduledTaskInfo -InputObject $task
    $context=Get-EcgBootContext
    $context.started=([DateTimeOffset]$run.LastRunTime).ToUnixTimeSeconds()
    $context | ConvertTo-Json -Compress
}

function Record-EcgTaskObservation([string]$Folder,$Report,$Codes,$Poll) {
    $shell=Join-Path $Folder 'task-pwsh/pwsh.exe'
    if ([Environment]::ProcessPath -ne $shell) {return}
    $options=@('-NoLogo','-NoProfile','-NonInteractive','-File',
               (Join-Path $EcgRoot 'scripts\internal\PrivateContinuity.ps1'),'-ReadScheduledContext')
    $json=Invoke-EcgMonitorTool $Poll $shell $options 45000 $Poll.deadlines.journal
    if (!$json) {return}
    $context=$json | ConvertFrom-Json -AsHashtable
    $started=$context.started
    $processStart=([DateTimeOffset][Diagnostics.Process]::GetCurrentProcess().StartTime).ToUnixTimeSeconds()
    if ([Math]::Abs($started-$processStart) -gt 10) {return}
    Add-EcgObservation $Folder $context $started $Report $Codes
    $Poll.entry.taskStart=$started
    $Poll.entry.bootRecord=$context.record
}
