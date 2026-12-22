$EcgRoot = Split-Path -Parent (Split-Path -Parent $PSScriptRoot)
function Get-EcgListeningSockets([ValidateSet(8091,8443)][int]$Port) {
    # Query only listening sockets for this port, including wildcard and IPv6 binds.
    Get-CimInstance -Namespace root/StandardCimv2 -ClassName MSFT_NetTCPConnection -Filter "State=2 AND LocalPort=$Port" -OperationTimeoutSec 8 -ErrorAction Stop
}

# Only the D-drive Python process running our fixed bridge can own the IPv6 port.
function Get-EcgGatewayBindings {
    $rows=@(Get-EcgListeningSockets 8443)
    $v4=$false
    $v6=$false
    foreach ($row in $rows) {
        $owner=Get-CimInstance Win32_Process -Filter "ProcessId=$($row.OwningProcess)" -OperationTimeoutSec 8 -ErrorAction Stop
        if ($row.LocalAddress -eq '127.0.0.1' -and !$v4 -and $owner.Name -eq 'wslrelay.exe') {
            $v4=$true
        } elseif ($row.LocalAddress -eq '::1' -and !$v6 -and
            $owner.ExecutablePath -eq (Join-Path $EcgRoot '.runtime/python/python.exe') -and
            $owner.CommandLine -and $owner.CommandLine.EndsWith(' -I -B "'+(Join-Path $EcgRoot 'docker/windows_loopback.py')+'"')) {
            $v6=$true
        } else {return 'conflict'}
    }
    if ($v4 -and $v6) {return 'dual'}
    if ($v4) {return 'relay'}
    if ($v6) {return 'bridge'}
    return 'absent'
}

function Stop-EcgIPv6 {
    $state=Get-EcgGatewayBindings
    if ($state -notin 'dual','bridge') {return}
    $stop=Join-Path $EcgRoot '.runtime/staging/https-ipv6.stop'
    if (!(Test-Path -LiteralPath $stop)) {[void](New-Item -ItemType File -Path $stop -ErrorAction Stop)}
    foreach ($attempt in 1..12) {
        Start-Sleep -Milliseconds 300
        if ((Get-EcgGatewayBindings) -notin 'dual','bridge') {return}
    }
    throw 'The private IPv6 bridge did not stop.'
}

function Start-EcgIPv6 {
    $state=Get-EcgGatewayBindings
    if ($state -eq 'dual') {return}
    if ($state -ne 'relay') {throw 'Expected the private WSL loopback listener.'}
    $root=$EcgRoot
    $python=Join-Path $root '.runtime/python/python.exe'
    $scriptPath=Join-Path $root 'docker/windows_loopback.py'
    $stop=Join-Path $root '.runtime/staging/https-ipv6.stop'
    if ($root -notlike 'D:\*') {throw 'Use D for the private bridge.'}
    foreach ($item in '.', '.runtime','.runtime/python','.runtime/tmp','.runtime/staging','docker',
              '.runtime/staging/localhost.crt','docker/windows_loopback.py','.runtime/python/python.exe') {
        if ((Get-Item -LiteralPath (Join-Path $root $item) -ErrorAction Stop).Attributes -band [IO.FileAttributes]::ReparsePoint) {
            throw 'Unexpected bridge path redirect.'
        }
    }
    if (Test-Path -LiteralPath (Join-Path $root '.runtime/staging/https.paused')) {throw 'Manual HTTPS pause is active.'}
    if (Test-Path -LiteralPath $stop) {
        $file=Get-Item -LiteralPath $stop -Force
        if ($file.PSIsContainer -or $file.Length -or ($file.Attributes -band [IO.FileAttributes]::ReparsePoint)) {
            throw 'Invalid private IPv6 stop marker.'
        }
        Remove-Item -LiteralPath $stop -ErrorAction Stop
    }
    $tmp=Join-Path $root '.runtime/tmp'
    $envs=@{TEMP=$tmp;TMP=$tmp;TMPDIR=$tmp}
    foreach ($key in [Environment]::GetEnvironmentVariables().Keys) {
        if ($key -match '^(ECG_|SUPABASE_|GOOGLE_|GEMINI_|PG|PYTHON)') {$envs[$key]=$null}
    }
    $child=Start-Process -FilePath $python -ArgumentList ('-I -B "'+$scriptPath+'"') -WorkingDirectory $root -Environment $envs -PassThru -WindowStyle Hidden
    try {
        foreach ($attempt in 1..18) {
            if ($child.WaitForExit(300)) {throw 'IPv6 bridge failed to initialize.'}
            if ((Get-EcgGatewayBindings) -eq 'dual') {return}
        }
        throw 'Private IPv6 listener was not verified.'
    } finally {$child.Dispose()}
}
