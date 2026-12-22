# No process or network calls. Exercise the actual recovery branching with fake listeners.
$ErrorActionPreference='Stop'
. (Join-Path $PSScriptRoot '../scripts/internal/PrivateServices.ps1')
function Assert-EcgPlan($state,$listener,$recover,$paused,$expected) {
    $plan=Get-EcgGatewayPlan $state $listener $recover $paused
    if ($plan -ne $expected) {throw "$state/$listener returned $plan, expected $expected"}
}
foreach ($state in 'offline','stopped') {
    Assert-EcgPlan $state absent $true $false start
    Assert-EcgPlan $state relay $true $false conflict
    Assert-EcgPlan $state absent $false $false $state
}
foreach ($state in 'offline','stopped','partial','healthy','unhealthy','starting','unverified') {
    Assert-EcgPlan $state conflict $true $false conflict
    Assert-EcgPlan $state absent $true $true paused
}
foreach ($state in 'starting','unhealthy','unverified','healthy') {
    Assert-EcgPlan $state relay $true $false $state
}
Assert-EcgPlan partial relay $true $false repair
Assert-EcgPlan partial absent $false $false partial
Assert-EcgPlan healthy absent $true $false unreachable
& {
    $root=Split-Path $PSScriptRoot
    function Get-CimInstance([string]$Filter,[string]$ClassName,[string]$Namespace,[int]$OperationTimeoutSec) {
        if ($ClassName -eq 'MSFT_NetTCPConnection') {
            if ($Filter -ne 'State=2 AND LocalPort=8443' -or $Namespace -ne 'root/StandardCimv2' -or
                $OperationTimeoutSec -ne 8) {throw 'Unexpected listener query'}
            return $bindings
        }
        if ($Filter -eq 'ProcessId=123') {return @{Name='wslrelay.exe'}}
        if ($Filter -eq 'ProcessId=456') {
            return @{ExecutablePath=(Join-Path $root '.runtime/python/python.exe')
                CommandLine=('python.exe -I -B "'+(Join-Path $root 'docker/windows_loopback.py')+'"')}
        }
        return @{Name='python.exe';ExecutablePath='unknown'}
    }
    $v4=@{LocalAddress='127.0.0.1';LocalPort=8443;OwningProcess=123}
    $v6=@{LocalAddress='::1';LocalPort=8443;OwningProcess=456}
    $bindings=@($v4,$v6)
    if ((Get-EcgGatewayBindings) -ne 'dual' -or (Get-EcgListener 8443) -ne 'relay') {throw 'Expected both listeners'}
    $bindings=@($v6)
    if ((Get-EcgGatewayBindings) -ne 'bridge' -or (Get-EcgListener 8443) -ne 'absent') {throw 'Missing WSL relay'}
    $bindings=@($v4)
    if ((Get-EcgGatewayBindings) -ne 'relay') {throw 'Expected only the IPv4 relay'}
    foreach ($address in '::','::1','0.0.0.0','127.0.0.1') {
        $bindings=@($v4,@{LocalAddress=$address;LocalPort=8443;OwningProcess=987})
        if ((Get-EcgListener 8443) -ne 'conflict') {throw 'Accepted unrelated port owner'}
    }
}
foreach ($case in @(
    @('healthy','absent',$true,$false,'republish'),
    @('healthy','absent',$false,$false,'unreachable'),
    @('healthy','absent',$true,$true,'paused'),
    @('healthy','conflict',$true,$false,'conflict'),
    @('healthy','relay',$true,$false,'healthy'),
    @('unverified','absent',$true,$false,'unverified'),
    @('unhealthy','absent',$true,$false,'unhealthy'),
    @('starting','absent',$true,$false,'starting')
)) {
    if ((Get-EcgGatewayPlan $case[0] $case[1] $case[2] $case[3] $true) -ne $case[4]) {throw 'Unsafe relay decision'}
}
$testMarker=Join-Path $PSScriptRoot ("../.runtime/tmp/relay-"+[guid]::NewGuid()+".lock")
try {
    if (!(Request-EcgRelayRetry $testMarker) -or (Request-EcgRelayRetry $testMarker)) {throw 'Missing cooldown'}
    [IO.File]::SetLastWriteTimeUtc($testMarker,[DateTime]::UtcNow.AddMinutes(-31))
    if (!(Request-EcgRelayRetry $testMarker) -or (Request-EcgRelayRetry $testMarker)) {throw 'Cooldown renewal failed'}
} finally {
    if (Test-Path -LiteralPath $testMarker) {Remove-Item -LiteralPath $testMarker}
}
function Get-EcgListener([int]$Port) {
    if ($Port -ne 8091) {throw 'Unexpected port'}
    return $script:listenerState
}
function Start-Process {throw 'Unexpected service launch'}
function Get-CimInstance {return $null}
foreach ($script:listenerState in 'present','conflict') {
    if ((Start-EcgNativeIfNeeded $true) -ne $script:listenerState) {throw 'Listener was ignored'}
}
$script:listenerState='absent'
if ((Start-EcgNativeIfNeeded $false) -ne 'absent') {throw 'Unexpected repair in check-only mode'}
function Get-CimInstance {
    return @{ExecutablePath=(Join-Path (Split-Path $PSScriptRoot) '.venv-local/Scripts/python.exe')
             CommandLine='python -m api.serve --port 8091'}
}
if ((Start-EcgNativeIfNeeded $true) -ne 'starting') {throw 'Duplicate start'}
$script:listenerState='present'
function Test-Path([string]$LiteralPath) {
    if ($LiteralPath -notlike '*https.paused') {throw 'Unexpected path'}
    return $true
}
$result=Get-EcgPrivateServices $true
if ($result.https.state -ne 'paused' -or $result.restored -or $result.native -ne 'present') {
    throw 'A manual HTTPS pause must not interfere with the native app'
}
Write-Output 'Private service recovery decisions passed'
