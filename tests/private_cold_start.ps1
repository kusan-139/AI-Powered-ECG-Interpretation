# Exercise the production state transitions with no real Docker or service changes.
$ErrorActionPreference='Stop'
. (Join-Path $PSScriptRoot '../scripts/internal/PrivateServices.ps1')
. (Join-Path $PSScriptRoot '../scripts/internal/PrivateMonitor.ps1')
. (Join-Path $PSScriptRoot '../scripts/internal/PrivateColdStart.ps1')
$base=(Resolve-Path (Join-Path $PSScriptRoot '../.runtime/tmp')).Path
if ($base -notlike 'D:\*' -or ((Get-Item $base).Attributes -band [IO.FileAttributes]::ReparsePoint)) {throw 'Expected temporary storage on D.'}
$dir=Join-Path $base ('cold-'+[guid]::NewGuid().ToString('N'))
[void](New-Item -ItemType Directory -Path $dir)
function Get-EcgListener {return 'absent'}
function Get-EcgGatewayBindings {return $script:binding}
function Start-Sleep {}
function Invoke-EcgColdAction($Action,$Poll) {
    $script:actions+=$Action
    switch ($Action) {
        HttpsInspect {return (@{state=$script:current}|ConvertTo-Json -Compress)}
        HttpsEngine {$script:current=if ($script:case -eq 'badImage') {'unverified'} else {'stopped'}}
        HttpsStart {
            if ($script:case -eq 'tls') {throw 'Pin failure.'}
            $script:current='healthy'
            if ($script:case -in 'relay','cooldown','conflict' -and 'HttpsStop' -notin $script:actions) {
                $script:binding=if ($script:case -eq 'conflict') {'conflict'} else {'absent'}
                throw 'Cold start missing Windows relay.'
            }
            $script:binding='dual'
        }
        HttpsStop {$script:current='stopped'}
        default {throw 'Unexpected command.'}
    }
}
try {
    # Replay the first full Windows boot. Startup began 33.32 s into this poll
    # and needed another 67.266 s to pass both the TLS and container checks.
    $child=[pscustomobject]@{ExitCode=0;required=67266;waited=0}
    $child|Add-Member -MemberType ScriptMethod -Name WaitForExit -Value {
        param($limit)
        $this.waited=$limit
        return $limit -ge $this.required
    }
    $observed=New-EcgPoll $dir $true 33320
    if ((Wait-EcgColdObservation $observed $child) -ne 'healthy' -or
        $child.waited -gt 86680 -or $observed.deadlines.inspect -le 120000) {throw 'Early startup alert.'}
    $child.required=100000
    if ((Wait-EcgColdObservation $observed $child) -ne 'starting') {throw 'Unfinished helper reported as healthy.'}
    $child.required=1
    $child.ExitCode=1
    if ((Wait-EcgColdObservation $observed $child) -ne 'failed') {throw 'Missed failed helper.'}
    $child.waited=0
    if ((Wait-EcgColdObservation (New-EcgPoll $dir $true 120001) $child) -ne 'starting' -or $child.waited) {
        throw 'Waited past the recovery observation deadline.'
    }
    $first=Open-EcgColdLock $dir
    try {if (!$first -or (Open-EcgColdLock $dir)) {throw 'Duplicate startup allowed.'}}
    finally {$first.Dispose()}
    $again=Open-EcgColdLock $dir
    $again.Dispose()
    foreach ($script:binding in 'relay','absent','conflict') {
        $failed=$false
        try {$ready=Wait-EcgColdRelay} catch {$failed=$true}
        if (($failed -ne ($script:binding -eq 'conflict')) -or
            (!$failed -and ($ready -ne ($script:binding -eq 'relay')))) {throw 'Wrong relay decision.'}
    }
    foreach ($script:case in 'disabled','paused','badImage','tls','conflict','offline','stopped','relay','cooldown') {
        $script:current=if ($script:case -eq 'stopped') {'stopped'} else {'offline'}
        $script:actions=@()
        $script:binding='absent'
        if ($script:case -eq 'paused') {
            [void](New-Item -Path (Join-Path $dir 'recovery.enabled') -ItemType File)
            [void](New-Item -Path (Join-Path $dir 'https.paused') -ItemType File)
        }
        $p=New-EcgPoll $dir $false -ColdStart
        $failed=$false
        try {Invoke-EcgColdRecovery $dir $p} catch {$failed=$true}
        if ($script:case -eq 'paused') {Remove-Item -LiteralPath (Join-Path $dir 'https.paused')}
        if ($failed -ne ($script:case -notin 'offline','stopped','relay')) {throw "Unexpected startup outcome $script:case"}
        if ($script:case -in 'disabled','paused' -and $script:actions.Count) {throw 'Ignored manual controls.'}
        if (($script:case -eq 'relay') -ne ('HttpsStop' -in $script:actions)) {throw 'Unsafe republish.'}
        if ($script:case -eq 'badImage' -and 'HttpsStart' -in $script:actions) {throw 'Unverified image.'}
        if ($script:case -eq 'stopped' -and 'HttpsEngine' -in $script:actions) {throw 'Unnecessary bootstrap.'}
        if ($script:case -eq 'offline' -and ($script:actions -join ',') -ne 'HttpsInspect,HttpsEngine,HttpsInspect,HttpsStart,HttpsInspect') {throw 'Incomplete startup checks.'}
    }
    if (Test-Path -LiteralPath (Join-Path $dir 'monitor-timing.json')) {throw 'Overwrote monitor evidence.'}
    Write-Output 'Private cold start, single instance, pause, verification and relay retry checks passed.'
} finally {
    foreach ($name in 'docker-startup.json','docker-startup.lock','relay-retry.lock','recovery.enabled','https.paused') {
        $path=Join-Path $dir $name
        if (Test-Path -LiteralPath $path) {Remove-Item -LiteralPath $path}
    }
    [IO.Directory]::Delete($dir)
}
