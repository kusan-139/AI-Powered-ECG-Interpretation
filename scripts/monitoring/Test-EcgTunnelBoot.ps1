#Requires -Version 7
# Observe only. Never launch Docker, request a reboot or trigger recovery here.
[CmdletBinding()]
param([ValidateSet('Arm','Observe','Status')][string]$Action='Status')
$EcgRoot = Split-Path -Parent (Split-Path -Parent $PSScriptRoot)
$ErrorActionPreference='Stop'
if ($EcgRoot -notlike 'D:\*') {throw 'Use the provisioned D-drive checkout.'}
$root=$EcgRoot
$env:TEMP=$env:TMP=$env:TMPDIR=Join-Path $root '.runtime/tmp'
$folder=Join-Path $root '.runtime/staging/ngrok'
$path=Join-Path $folder 'boot-observation.json'
$who=[Security.Principal.WindowsIdentity]::GetCurrent().Name
foreach ($p in $folder,$path,(Join-Path $folder 'watch.json')) {
    if ((Test-Path -LiteralPath $p) -and (((Get-Item -LiteralPath $p -Force).Attributes -band [IO.FileAttributes]::ReparsePoint) -or
        ((Get-Acl -LiteralPath $p).Access | Where-Object {$_.IdentityReference.Value -ne $who}))) {throw 'Private observation path required.'}
}
$state=if (Test-Path -LiteralPath $path) {Get-Content -Raw -LiteralPath $path|ConvertFrom-Json -AsHashtable -DateKind String}
if ($Action -eq 'Status') {
    if (!$state) {'No observation armed.'} else {$state | ConvertTo-Json -Depth 6}
    return
}
if ($Action -eq 'Observe' -and (!$state -or $state.status -ne 'waiting')) {return}
. (Join-Path $root 'scripts\internal\PrivateContinuity.ps1')
. (Join-Path $root 'scripts\internal\PrivateBootCheck.ps1')
$boot=Get-EcgFullBoot
$pw=Join-Path $root '.runtime\staging\task-pwsh\pwsh.exe'
$probe=Join-Path $root 'scripts\testing\Test-EcgPublicLink.ps1'
$recovery=Join-Path $root 'scripts\deployment\Invoke-EcgNgrok.ps1'
$name='ECG Research - ngrok demo recovery'
$observer='ECG Research - public link restart check'
function Save-TunnelObservation {
    $temp=Join-Path $folder ([guid]::NewGuid().ToString('N')+'.tmp')
    [IO.File]::WriteAllText($temp,($state|ConvertTo-Json -Depth 6))
    [IO.File]::Move($temp,$path,$true)
}
function Get-TunnelObservation {
    $task=Get-ScheduledTask -TaskName $name -TaskPath '\'
    $info=Get-ScheduledTaskInfo -InputObject $task
    $heartbeat=Get-Content -LiteralPath (Join-Path $folder 'watch.json') -Raw | ConvertFrom-Json -DateKind String
    $start=([DateTimeOffset]$info.LastRunTime).ToUnixTimeSeconds()
    $beat=([DateTimeOffset]$heartbeat.at).ToUnixTimeSeconds()
    if ($task.State -ne 'Ready' -or $info.LastTaskResult -ne 0 -or $start -lt $boot.boot -or
        $heartbeat.status -ne 'active' -or $beat -lt $start -or $beat -gt $start+480 -or
        [DateTimeOffset]::UtcNow.ToUnixTimeSeconds()-$beat -gt 420) {return}
    $list=(& wsl.exe --list --running --quiet) -replace '\x00',''
    if ($LASTEXITCODE -or 'ECG-Docker-D' -notin @($list|ForEach-Object {$_.Trim()})) {return}
    $agent=& wsl.exe -d ECG-Docker-D --exec docker inspect --format '{{.State.Health.Status}} {{.State.StartedAt}}' ecg-ngrok-agent-1
    if ($LASTEXITCODE -or $agent -notmatch '^healthy (\S+)$') {return}
    $started=([DateTimeOffset]$Matches[1]).ToUnixTimeSeconds()
    if ($started -lt $boot.boot -or $started -gt $beat+5) {return}
    return @{taskStart=$start;taskResult=0;heartbeat=$beat;agentStart=$started}
}
if ($Action -eq 'Arm') {
    if ($state -and $state.status -eq 'waiting') {throw 'Already armed.'}
    & $pw -NoProfile -File $recovery -Action InstallTask
    if ($LASTEXITCODE) {throw 'Recovery task validation failed.'}
    $baseline=Get-TunnelObservation
    if (!$baseline) {throw 'Wait for a successful scheduled check before arming.'}
    & $pw -NoProfile -File $probe
    if ($LASTEXITCODE) {throw 'Public baseline failed.'}
    $arg='-NoProfile -NonInteractive -WindowStyle Hidden -File "'+$PSCommandPath+'" -Action Observe'
    $existing=Get-ScheduledTask -TaskName $observer -TaskPath '\' -ErrorAction SilentlyContinue
    if (!$existing) {
        $run=New-ScheduledTaskAction -Execute $pw -WorkingDirectory $root -Argument $arg
        $principal=New-ScheduledTaskPrincipal -UserId $who -LogonType Interactive -RunLevel Limited
        $trigger=New-ScheduledTaskTrigger -AtLogOn -User $who
        $settings=New-ScheduledTaskSettingsSet -MultipleInstances IgnoreNew -StartWhenAvailable -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries -ExecutionTimeLimit (New-TimeSpan -Minutes 25)
        Register-ScheduledTask -TaskName $observer -TaskPath '\' -Action $run -Trigger $trigger -Principal $principal -Settings $settings -Description 'Observe one full restart of the ngrok demo. No startup or repair actions.' | Out-Null
        $existing=Get-ScheduledTask -TaskName $observer -TaskPath '\'
    }
    if ($existing.Actions.Count -ne 1 -or $existing.Actions.Execute -ne $pw -or $existing.Actions.Arguments -ne $arg -or
        $existing.Actions.WorkingDirectory -ne $root -or $existing.Principal.RunLevel -ne 'Limited' -or
        $existing.Principal.LogonType -ne 'Interactive' -or !$existing.Settings.Enabled -or
        $existing.Principal.UserId -notin $who,($who -split '\\')[-1],[Security.Principal.WindowsIdentity]::GetCurrent().User.Value -or
        $existing.Triggers.Count -ne 1 -or !$existing.Triggers[0].Enabled -or $existing.Triggers[0].CimClass.CimClassName -ne 'MSFT_TaskLogonTrigger') {throw 'Unexpected observer definition.'}
    $state=@{version=1;before=$boot;baseline=$baseline;armed=[DateTimeOffset]::UtcNow.ToUnixTimeSeconds();status='waiting'
        probe=(Get-FileHash $probe).Hash;recovery=(Get-FileHash $recovery).Hash;origin=(Get-FileHash (Join-Path $root '.runtime/docker/ngrok/vercel-site/index.html')).Hash}
    Save-TunnelObservation
    "Armed on boot $($boot.record). Waiting for a later full Windows restart and sign-in."
    return
}
if ($boot.boot -le $state.armed -or $boot.record -eq $state.before.record -or $boot.kindRecord -eq $state.before.kindRecord -or $boot.kind -ne 0) {
    'Waiting for a later full Windows restart.'
    return
}
$state.after=$boot
$state.checks=@()
$until=[DateTime]::UtcNow.AddMinutes(19)
while ([DateTime]::UtcNow -lt $until) {
    try {
        $sample=Get-TunnelObservation
        if ($sample -and $sample.agentStart -ne $state.baseline.agentStart -and
            (!$state.checks.Count -or $sample.taskStart -gt $state.checks[-1].taskStart)) {
            if ($state.probe -ne (Get-FileHash $probe).Hash -or $state.recovery -ne (Get-FileHash $recovery).Hash -or
                $state.origin -ne (Get-FileHash (Join-Path $root '.runtime/docker/ngrok/vercel-site/index.html')).Hash) {
                $state.status='changed_release'
                break
            }
            & $pw -NoProfile -File $probe
            if ($LASTEXITCODE -eq 0) {
                $sample.publicVerified=[DateTimeOffset]::UtcNow.ToUnixTimeSeconds()
                $state.checks+=@($sample)
                Save-TunnelObservation
                if ($state.checks.Count -ge 2 -and $sample.taskStart-$state.checks[-2].taskStart -in (240..360) -and
                    $sample.agentStart -eq $state.checks[-2].agentStart) {
                    $state.status='passed'
                    break
                }
            }
        }
    } catch {$state.lastFailure=$_.Exception.GetType().Name}
    Start-Sleep -Seconds 20
}
if ($state.status -eq 'waiting') {$state.status='needs_review'}
Save-TunnelObservation
[IO.File]::Copy($path,(Join-Path $folder "boot-$($boot.record)-$($state.armed).json"),$false)
if ($state.status -ne 'passed') {throw 'Public recovery requires review.'}
'Two scheduled checks and public verification passed after a full restart.'
