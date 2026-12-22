# Private timing rehearsal. Never reuse the staging database or owner credentials.
[CmdletBinding()]
param([switch]$ConnectionsOnly)
$EcgRoot = Split-Path -Parent (Split-Path -Parent $PSScriptRoot)
$ErrorActionPreference='Stop'
. (Join-Path $EcgRoot 'scripts\internal\PrivateRehearsal.ps1')
. (Join-Path $EcgRoot 'scripts\internal\PrivateLoopback.ps1')
$lock=Open-EcgRehearsalLock
try {
    $info=& (Join-Path $EcgRoot 'scripts\deployment\Invoke-EcgDocker.ps1') -Action HttpsInspect | ConvertFrom-Json
    if ($info.state -ne 'healthy' -or (Get-EcgGatewayBindings) -ne 'dual') {throw 'Check the private HTTPS listeners.'}
    $start=[Diagnostics.ProcessStartInfo]::new()
    $start.FileName=Join-Path $EcgRoot '.venv-local/Scripts/python.exe'
    $start.WorkingDirectory=$EcgRoot
    $start.UseShellExecute=$false
    foreach ($key in @($start.Environment.Keys)) {
        if ($key -match '^(ECG_|PG|SUPABASE_|GOOGLE_|GEMINI_|PYTHON)') {[void]$start.Environment.Remove($key)}
    }
    $start.Environment['TMPDIR']=$start.Environment['TEMP']=$start.Environment['TMP']=Join-Path $EcgRoot '.runtime/tmp'
    $start.Environment['PYTHONDONTWRITEBYTECODE']='1'
    function Invoke-EcgLatencyCheck([string]$Arguments) {
        $start.Arguments=$Arguments
        $child=[Diagnostics.Process]::Start($start)
        try {
            $child.WaitForExit()
            if ($child.ExitCode) {throw 'Private timing verification failed.'}
        } finally {$child.Dispose()}
    }
    Invoke-EcgLatencyCheck '-I -B tests/localhost_latency.py after'
    if (!$ConnectionsOnly) {
        if (Get-NetTCPConnection -LocalPort 18443 -State Listen -ErrorAction SilentlyContinue) {throw 'Test port 18443 in use.'}
        Invoke-EcgLatencyCheck '-s -B -m tests.windows_predictions'
    }
} finally {$lock.Dispose()}
