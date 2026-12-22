$ErrorActionPreference='Stop'
. (Join-Path $PSScriptRoot '../scripts/internal/PrivateContinuity.ps1')
$dir=Join-Path $PSScriptRoot ('../.runtime/tmp/continuity-'+[guid]::NewGuid().ToString('N'))
$null=New-Item -ItemType Directory -Path $dir
$path=Join-Path $dir 'continuity-v2-100.json'
$context=@{boot=100;record=7;resume=0}
$sample=@{at=140;recovery=$true;backup_checked=$true;native='started';https=@{restored=$true;state='healthy'}
    privateFixture='omit-me'}
try {
    Add-EcgObservation $dir $context 120 $sample @()
    $sample.at+=300
    Add-EcgObservation $dir $context 420 $sample @()
    $sample.native='present'
    $sample.https.restored=$false
    $sample.at+=300
    Add-EcgObservation $dir $context 720 $sample @('dashboard')
    $sample.at+=300
    Add-EcgObservation $dir $context 1020 $sample @()
    $sample.at+=600
    Add-EcgObservation $dir $context 1620 $sample @()
    if ((Get-Content $path -Raw | ConvertFrom-Json).firstStableAt) {throw 'Accepted a broken interval'}
    foreach ($n in 1..30) {
        $sample.at+=300
        Add-EcgObservation $dir $context (1620+300*$n) $sample @('disk')
    }
    $raw=Get-Content $path -Raw
    $data=$raw | ConvertFrom-Json
    if ($raw.Contains('omit-me') -or $data.firstStableAt -ne 1940 -or $data.samples.Count -ne 24 -or
        !$data.first.httpsRestored -or !$data.first.nativeStarted -or !$data.samples[-1].diskWarning) {
        throw 'Incorrect history or private data retained'
    }
    $rejected=$false
    try {Add-EcgObservation $dir $context 10620 $sample @()} catch {$rejected=$true}
    if (!$rejected) {throw 'Accepted a duplicate observation'}
    $sample.at=11101
    if ($data.gapCount -ne 1 -or $data.lastGap.seconds -ne 600 -or $data.stableSince -ne 1620) {throw 'Lost gap evidence'}
    Add-EcgObservation $dir @{boot=11000;record=8;resume=0} 11100 $sample @('disk_reserve')
    $new=Get-Content (Join-Path $dir 'continuity-v2-11000.json') -Raw | ConvertFrom-Json
    if ($new.first.ok -or $new.firstStableAt -or $new.samples.Count -ne 1) {throw 'Cross-boot contamination'}
    # One real boot, two legacy timestamp estimates and a four-hour gap.
    $v2=@{boot=21000;record=19;resume=35400}
    foreach ($part in @(@(20999,21100),@(20997,35500))) {
        $entry=@{started=$part[1];at=$part[1]+9;ok=$true;nativeStarted=$false;httpsRestored=$false
            diskWarning=$false;fixture='omit-me'}
        $old=@{version=1;boot=$part[0];samples=@($entry)}
        $old | ConvertTo-Json -Depth 4 | Set-Content -LiteralPath (Join-Path $dir "continuity-$($part[0]).json")
    }
    $prior=New-EcgJournal $dir $v2
    if ($prior.lastGap.seconds -ne 14400 -or $prior.samples.Count -ne 2 -or $prior.stableSince) {throw 'Missed sleep gap'}
    $sample.at=35810
    Add-EcgObservation $dir $v2 35800 $sample @()
    $target=Join-Path $dir 'continuity-v2-21000.json'
    $migrated=Read-EcgJournal $target
    if ((Show-EcgContinuity $dir $v2 35820 | Out-String) -notmatch 'Two scheduled checks passed') {
        throw 'Did not recognize stable state'
    }
    $expired=Show-EcgContinuity $dir $v2 36400 3>&1 | Out-String
    if ($expired -notmatch 'stale' -or $expired -match 'checks passed') {throw 'Accepted old evidence'}
    if ($migrated.stableSince -ne 35500 -or $migrated.samples.Count -ne 3 -or
        (Get-Content $target -Raw).Contains('omit-me')) {throw 'Unsafe legacy import'}
    $v2.resume=35900
    if ((Show-EcgContinuity $dir $v2 35910 3>&1 | Out-String) -notmatch 'after wake') {
        throw 'Did not detect a recent resume'
    }
    $sample.at=36110
    Add-EcgObservation $dir $v2 36100 $sample @()
    if ((Read-EcgJournal $target).stableSince) {throw 'Accepted pre-resume pair'}
    $v2.record=20
    $sample.at=36410
    $rejected=$false
    try {Add-EcgObservation $dir $v2 36400 $sample @()} catch {$rejected=$true}
    if (!$rejected) {throw 'Accepted mismatched boot record'}
    Write-Output 'Continuity intervals, redaction, boot isolation, sleep recovery and legacy import passed.'
} finally {
    foreach ($name in 'continuity-20999.json','continuity-20997.json','continuity-v2-21000.json') {
        $temp=Join-Path $dir $name
        if (Test-Path -LiteralPath $temp) {Remove-Item -LiteralPath $temp}
    }
    foreach ($p in $path,(Join-Path $dir 'continuity-v2-11000.json')) {
        if (Test-Path -LiteralPath $p) {Remove-Item -LiteralPath $p}
    }
    [IO.Directory]::Delete($dir)
}
