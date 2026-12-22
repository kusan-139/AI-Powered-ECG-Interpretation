# Compare the pre-restart Windows identity to the signed-in session that actually started Docker.
$EcgRoot = Split-Path -Parent (Split-Path -Parent $PSScriptRoot)
function Get-EcgFullBoot {
    $context=Get-EcgBootContext
    $event=Get-WinEvent -FilterHashtable @{LogName='System';ProviderName='Microsoft-Windows-Kernel-Boot';Id=27} -MaxEvents 1 -ErrorAction Stop
    $at=([DateTimeOffset]$event.TimeCreated).ToUnixTimeSeconds()
    if (!$event.RecordId -or $null -eq $event.Properties[0].Value -or [Math]::Abs($context.boot-$at) -gt 120) {
        throw 'Cannot associate the Windows boot type with the current startup event.'
    }
    $context.kind=[int]$event.Properties[0].Value
    $context.kindRecord=[long]$event.RecordId
    return $context
}

function Get-EcgBootReadiness($Before,$Current,$Monitors,$Starts) {
    if ($Current.boot -le $Before.boot -or $Current.record -eq $Before.record -or
        $Current.kindRecord -eq $Before.kindRecord -or $Current.kind -ne 0) {return 'waiting_for_full_restart'}
    $runs=@($Monitors | Where-Object {$_.scheduled -eq $true -and $_.bootRecord -eq $Current.record -and $_.taskStart -ge $Current.boot})
    $cold=@($Starts | Where-Object {$_.at -ge $Current.boot})
    if (!$cold.Count -or $cold[-1].result -eq 'running') {return 'waiting_for_startup'}
    $startup=$cold[-1]
    if ($startup.initial -ne 'offline' -or $startup.result -ne 'healthy' -or $startup.timeout -or
        $startup.coldId -cnotmatch '^[a-f0-9]{32}$' -or !$startup.durationsMs.ContainsKey('engine') -or
        !$startup.durationsMs.ContainsKey('publish') -or !$startup.durationsMs.ContainsKey('tls') -or
        !$startup.durationsMs.ContainsKey('relay')) {return 'check_docker_startup'}
    $launch=@($runs | Where-Object {$_.coldId -eq $startup.coldId -and $_.durationsMs.recovery -gt 0 -and
        $_.taskStart -le $startup.at -and $startup.at -le $_.taskStart+240})
    if ($launch.Count -ne 1) {return 'missing_scheduled_launch'}
    if ($runs.Count -lt 2) {return 'waiting_for_two_checks'}
    $a,$b=$runs[-2..-1]
    foreach ($check in $a,$b) {
        if ($check.result -notin 'healthy','alert' -or $check.timeout -or $check.elapsedMs -ge 120000 -or
            $check.taskStart -lt $launch[0].taskStart -or $check.taskStart -lt $Current.resume -or
            !$check.durationsMs.ContainsKey('dashboard') -or !$check.durationsMs.ContainsKey('journal')) {
            return 'waiting_for_two_checks'
        }
    }
    if ($b.taskStart-$a.taskStart -notin (240..360) -or $b.taskStart -lt $startup.at+$startup.elapsedMs/1000) {
        return 'waiting_for_two_checks'
    }
    return 'ready'
}

function Read-EcgBootWatch([string]$File) {
    $item=Get-Item -LiteralPath $File -Force -ErrorAction Stop
    if ($item.PSIsContainer -or $item.Length -gt 65536 -or ($item.Attributes -band [IO.FileAttributes]::ReparsePoint)) {
        throw 'Invalid Windows restart check path.'
    }
    $watch=Get-Content -LiteralPath $File -Raw | ConvertFrom-Json -AsHashtable
    if ($watch.version -ne 1 -or !$watch.before.record -or !$watch.before.boot) {throw 'Invalid Windows restart baseline.'}
    return $watch
}

function Write-EcgBootWatch([string]$File,$Data) {
    $temp=$File+'.'+[guid]::NewGuid().ToString('N')+'.tmp'
    try {
        $Data.updated=[DateTimeOffset]::UtcNow.ToUnixTimeSeconds()
        [IO.File]::WriteAllText($temp,($Data|ConvertTo-Json -Depth 9 -Compress))
        [IO.File]::Move($temp,$File,$true)
    } finally {if ([IO.File]::Exists($temp)) {[IO.File]::Delete($temp)}}
}

function Start-EcgBootCheckIfArmed($Folder,$Poll) {
    $file=Join-Path $Folder 'windows-boot-watch.json'
    if (!$Poll.entry.taskStart -or !(Test-Path -LiteralPath $file)) {return}
    $watch=Read-EcgBootWatch $file
    if ($watch.status -in 'passed','needs_review' -or $watch.before.record -eq $Poll.entry.bootRecord) {return}
    $shell=Join-Path $Folder 'task-pwsh/pwsh.exe'
    if ([Environment]::ProcessPath -ne $shell) {return}
    $tmp=Join-Path $EcgRoot '.runtime/tmp'
    $envs=@{TEMP=$tmp;TMP=$tmp;TMPDIR=$tmp}
    foreach ($key in [Environment]::GetEnvironmentVariables().Keys) {
        if ($key -match '^(ECG_|SUPABASE_|GOOGLE_|GEMINI_|PG|PYTHON)') {$envs[$key]=$null}
    }
    Start-Process -FilePath $shell -WorkingDirectory $EcgRoot -WindowStyle Hidden -Environment $envs -ArgumentList @(
        '-NoLogo','-NoProfile','-NonInteractive','-File','.\scripts\monitoring\Test-EcgWindowsBoot.ps1','-Observe')
}
