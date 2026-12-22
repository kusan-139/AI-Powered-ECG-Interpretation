# One clock for the entire poll. Reserve 35s before the 240s Windows backstop.
$EcgRoot = Split-Path -Parent (Split-Path -Parent $PSScriptRoot)
function Read-EcgTimings([string]$File) {
    if (Test-Path -LiteralPath $file) {
        $item=Get-Item -LiteralPath $file -Force
        if ($item.PSIsContainer -or $item.Length -gt 131072 -or
            ($item.Attributes -band [IO.FileAttributes]::ReparsePoint)) {throw 'Invalid monitor timing file.'}
        $old=Get-Content -LiteralPath $file -Raw | ConvertFrom-Json -AsHashtable
        if ($old.version -ne 1 -or $old.runs.Count -gt 48) {throw 'Invalid monitor timing history.'}
        return $old.runs
    }
}

function New-EcgPoll([string]$Folder,[bool]$Scheduled,[long]$StartupMs=0,[switch]$ColdStart) {
    $clock=[Diagnostics.Stopwatch]::StartNew()
    $at=[DateTimeOffset]::UtcNow.ToUnixTimeSeconds()
    $file=Join-Path $Folder $(if ($ColdStart) {'docker-startup.json'} else {'monitor-timing.json'})
    $rows=@(Read-EcgTimings $file | Select-Object -Last 47)
    if ($rows.Count -and $rows[-1].result -eq 'running') {$rows[-1].result='interrupted'}
    $entry=@{at=$at;scheduled=$Scheduled;result='running'
        stage='startup';elapsedMs=$StartupMs;durationsMs=@{};timeout=$null}
    return @{path=$file;clock=$clock;offset=$StartupMs;cold=[bool]$ColdStart
        deadlines=@{inspect=112000;tls=105000;monitor=140000;dashboard=159000;journal=179000}
        history=@{version=1;runs=$rows+@($entry)};entry=$entry;since=0L}
}

function Start-EcgRecoveryBudget($Poll) {
    # Cold engine and model loading can take over two minutes on this disk.
    # Never start dismantling a stack late in a check. A later poll can retry.
    if ((Get-EcgWaitMs $Poll 150000 150000) -lt 100000) {throw 'Insufficient recovery time.'}
    $Poll.deadlines=@{inspect=165000;tls=160000;monitor=180000;dashboard=190000;journal=197000}
    Set-EcgPollStage $Poll recovery
}

function Test-EcgSuspendedPoll($Poll) {
    # A task can be dispatched as Windows sleeps and only enter the script hours later.
    # Require a matching sleep/resume pair. Keep real late launches visible as faults.
    if (!$Poll.entry.scheduled -or ($Poll.offset+$Poll.clock.ElapsedMilliseconds) -lt 112000) {return $false}
    $started=$Poll.entry.at-[Math]::Ceiling($Poll.offset/1000)
    try {
        $events=@(Get-WinEvent -FilterHashtable @{LogName='System';ProviderName='Microsoft-Windows-Kernel-Power';Id=42,107} -MaxEvents 2 -ErrorAction Stop)
        if ($events.Count -ne 2 -or $events[0].Id -ne 107 -or $events[1].Id -ne 42 -or
            $events[0].RecordId -le $events[1].RecordId) {return $false}
        $sleep=([DateTimeOffset]$events[1].TimeCreated).ToUnixTimeSeconds()
        $resume=([DateTimeOffset]$events[0].TimeCreated).ToUnixTimeSeconds()
        if ($sleep -lt $started-5 -or $resume -lt $started-5 -or $sleep -gt $started+205) {return $false}
        $Poll.entry.sleepRecord=$events[1].RecordId
        $Poll.entry.resumeRecord=$events[0].RecordId
        return $true
    } catch {return $false}
}

function Set-EcgPollStage($Poll,
    [ValidateSet('launch','native','inspect','recovery','tls','monitor','dashboard','alerts','journal','notification','engine','publish','relay','republish','done')]
    [string]$Stage,[ValidateSet('running','healthy','alert','failed','suspended')][string]$Result='running') {
    if (!$Poll) {return}
    $now=$Poll.offset+$Poll.clock.ElapsedMilliseconds
    $entry=$Poll.entry
    $entry.durationsMs[$entry.stage]+=$now-$Poll.since
    $Poll.since=$now
    $entry.elapsedMs=$now
    if ($Stage -ne 'done') {$entry.stage=$Stage}
    $entry.result=$Result
    $temp=$Poll.path+'.'+[guid]::NewGuid().ToString('N')+'.tmp'
    try {
        [IO.File]::WriteAllText($temp,($Poll.history | ConvertTo-Json -Depth 6 -Compress))
        # A status viewer can hold a brief Windows sharing lock across a rename.
        for ($retry=0; ; $retry++) {
            try {[IO.File]::Move($temp,$Poll.path,$true); break}
            catch [IO.IOException] {
                if ($retry -ge 4 -or ($_.Exception.HResult -band 65535) -notin 32,33) {throw}
                Start-Sleep -Milliseconds 60
            }
        }
    } finally {if ([IO.File]::Exists($temp)) {[IO.File]::Delete($temp)}}
}

function Get-EcgWaitMs($Poll,[int]$LimitMs,[int]$DeadlineMs) {
    $left=$DeadlineMs-$Poll.offset-$Poll.clock.ElapsedMilliseconds
    if ($left -le 0) {
        if (!$Poll.entry.timeout) {$Poll.entry.timeout=$Poll.entry.stage}
        throw [TimeoutException]::new('Private monitor budget exhausted.')
    }
    return [int][Math]::Min([long]$LimitMs,[long]$left)
}

function Stop-EcgProbeProcess([Diagnostics.Process]$Child) {
    # Only called on the process handle returned by our own short-lived probe.
    if (!$Child.HasExited) {
        try {$Child.Kill($true)} catch [InvalidOperationException] {}
        [void]$Child.WaitForExit(1500)
    }
}

function Wait-EcgProbeProcess($Poll,[Diagnostics.Process]$Child,[int]$LimitMs,[int]$DeadlineMs,[string]$Line='') {
    if ($Line) {
        # Even writing stdin can hang if a stalled reader fills the pipe.
        $write=$Child.StandardInput.WriteLineAsync($Line)
        if (!$write.Wait((Get-EcgWaitMs $Poll $LimitMs $DeadlineMs))) {
            if (!$Poll.entry.timeout) {$Poll.entry.timeout=$Poll.entry.stage}
            throw [TimeoutException]::new('Private monitor input timed out.')
        }
    }
    $Child.StandardInput.Close()
    if (!$Child.WaitForExit((Get-EcgWaitMs $Poll $LimitMs $DeadlineMs))) {
        if (!$Poll.entry.timeout) {$Poll.entry.timeout=$Poll.entry.stage}
        throw [TimeoutException]::new('Private monitor step exceeded its deadline.')
    }
}

function Invoke-EcgMonitorTool($Poll,[string]$Exe,[string[]]$Arguments,[int]$LimitMs,[int]$DeadlineMs,
                               [string]$Line='') {
    $start=[Diagnostics.ProcessStartInfo]::new()
    $start.UseShellExecute=$false
    $start.CreateNoWindow=$true
    $start.FileName=$Exe
    $start.WorkingDirectory=$EcgRoot
    $start.RedirectStandardInput=$true
    $start.RedirectStandardOutput=$true
    $start.RedirectStandardError=$true
    foreach ($arg in $Arguments) {$start.ArgumentList.Add($arg)}
    foreach ($key in @($start.Environment.Keys)) {
        if ($key -match '^(ECG_|SUPABASE_|GOOGLE_|GEMINI_|PG|PYTHON)') {[void]$start.Environment.Remove($key)}
    }
    $start.Environment['TMPDIR']=$start.Environment['TMP']=$start.Environment['TEMP']=Join-Path $EcgRoot '.runtime/tmp'
    $DeadlineMs=[Math]::Min($DeadlineMs,[int]($Poll.offset+$Poll.clock.ElapsedMilliseconds+$LimitMs))
    $null=Get-EcgWaitMs $Poll $LimitMs $DeadlineMs
    $child=[Diagnostics.Process]::Start($start)
    try {
        $output=$child.StandardOutput.ReadToEndAsync()
        $discard=$child.StandardError.ReadToEndAsync()
        Wait-EcgProbeProcess $Poll $child $LimitMs $DeadlineMs $Line
        if ($child.ExitCode -ne 0) {
            if ($Poll.entry.stage -eq 'dashboard') {
                $Poll.entry.dashboardFailure=switch ($child.ExitCode) {
                    41 {'freshness'}
                    42 {'readback'}
                    default {'delivery'}
                }
            }
            throw 'Private monitor subprocess failed.'
        }
        if (![Threading.Tasks.Task]::WaitAll([Threading.Tasks.Task[]]@($output,$discard),(Get-EcgWaitMs $Poll 1000 $DeadlineMs))) {
            if (!$Poll.entry.timeout) {$Poll.entry.timeout=$Poll.entry.stage}
            throw [TimeoutException]::new('Private monitor output timed out.')
        }
        return $output.Result
    } finally {
        try {Stop-EcgProbeProcess $child} finally {$child.Dispose()}
    }
}
