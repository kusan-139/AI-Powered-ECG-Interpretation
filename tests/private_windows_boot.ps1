$ErrorActionPreference='Stop'
. (Join-Path $PSScriptRoot '../scripts/internal/PrivateBootCheck.ps1')
$before=@{boot=100;record=1;kindRecord=2}
$current=@{boot=400;record=4;kindRecord=5;kind=0;resume=0}
$id=[guid]::NewGuid().ToString('N')
$first=@{scheduled=$true;bootRecord=4;taskStart=410;result='healthy';coldId=$id;elapsedMs=70000
    durationsMs=@{recovery=45000;dashboard=1000;journal=1000}}
$next=@{scheduled=$true;bootRecord=4;taskStart=710;result='healthy';elapsedMs=12000
    durationsMs=@{dashboard=1000;journal=1000}}
$startup=@{at=420;initial='offline';coldId=$id;result='healthy';elapsedMs=42000
    durationsMs=@{engine=2000;publish=30000;relay=1000;tls=4000}}
function Assert-EcgWindowsEvidence($expected,$boot,$a,$b,$cold) {
    $result=Get-EcgBootReadiness $before $boot @($a,$b) @($cold)
    if ($result -ne $expected) {throw "Expected $expected, got $result"}
}
Assert-EcgWindowsEvidence ready $current $first $next $startup
foreach ($change in @(@{record=1},@{kindRecord=2},@{kind=1},@{kind=2},@{boot=100})) {
    $boot=$current.Clone()
    foreach ($key in $change.Keys) {$boot[$key]=$change[$key]}
    Assert-EcgWindowsEvidence waiting_for_full_restart $boot $first $next $startup
}
foreach ($change in @(@{scheduled=$false},@{coldId='wrong'},@{bootRecord=3},@{taskStart=399})) {
    $a=$first.Clone()
    foreach ($key in $change.Keys) {$a[$key]=$change[$key]}
    Assert-EcgWindowsEvidence missing_scheduled_launch $current $a $next $startup
}
foreach ($change in @(@{result='interrupted'},@{timeout='dashboard'},@{elapsedMs=120000},@{taskStart=790})) {
    $b=$next.Clone()
    foreach ($key in $change.Keys) {$b[$key]=$change[$key]}
    Assert-EcgWindowsEvidence waiting_for_two_checks $current $first $b $startup
}
$cold=$startup.Clone()
$cold.at=380
Assert-EcgWindowsEvidence waiting_for_startup $current $first $next $cold
$cold=$startup.Clone()
$cold.initial='stopped'
Assert-EcgWindowsEvidence check_docker_startup $current $first $next $cold
$cold=$startup.Clone()
$cold.result='failed'
Assert-EcgWindowsEvidence check_docker_startup $current $first $next $cold
$slow=$first.Clone()
$slow.result='alert'
$slow.elapsedMs=132000
$slowStart=$startup.Clone()
$slowStart.elapsedMs=161000
$last=$next.Clone()
$last.taskStart=1010
if ((Get-EcgBootReadiness $before $current @($slow,$next,$last) @($slowStart)) -ne 'ready') {
    throw 'Failed to associate slow startup with two later healthy polls.'
}
$base=(Resolve-Path (Join-Path $PSScriptRoot '../.runtime/tmp')).Path
if ($base -notlike 'D:\*') {throw 'Use private temporary files on D.'}
$file=Join-Path $base "test-boot-$id.json"
try {
    Write-EcgBootWatch $file @{version=1;before=$before;status='waiting_for_full_restart'}
    if ((Read-EcgBootWatch $file).before.record -ne 1) {throw 'Baseline did not survive serialization.'}
} finally {
    if (Test-Path -LiteralPath $file) {Remove-Item -LiteralPath $file}
}
Write-Output 'Full Windows boot, scheduled launcher correlation, cold evidence and delayed recovery checks passed.'
