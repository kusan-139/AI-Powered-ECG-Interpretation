# Focused offline software checks, using the existing D-drive Python and PostgreSQL.
[CmdletBinding()]
param()
$EcgRoot = Split-Path -Parent (Split-Path -Parent $PSScriptRoot)
$ErrorActionPreference='Stop'
. (Join-Path $EcgRoot 'scripts\internal\PrivateRehearsal.ps1')
$lock=Open-EcgRehearsalLock
try {
    foreach ($path in '.venv-local','.venv-local/Scripts','.venv-local/Scripts/python.exe','.runtime/pg17','.runtime/node','.runtime/node/node.exe') {
        if ((Get-Item -LiteralPath (Join-Path $EcgRoot $path)).Attributes -band [IO.FileAttributes]::ReparsePoint) {
            throw 'Unexpected local test runtime redirect.'
        }
    }
    foreach ($name in 'service_recovery','private_storage','private_alerts','private_continuity','private_monitor','private_cold_start','private_windows_boot') {
        & (Join-Path $EcgRoot "tests/$name.ps1")
    }
    function Invoke-EcgPrivateTest([string]$Exe,[string[]]$Arguments) {
        $start=[Diagnostics.ProcessStartInfo]::new()
        $start.UseShellExecute=$false
        $start.WorkingDirectory=$EcgRoot
        $start.FileName=Join-Path $EcgRoot $Exe
        foreach ($key in @($start.Environment.Keys)) {
            if ($key -match '^(ECG_|SUPABASE_|GOOGLE_|GEMINI_|PG|PYTHON|PYTEST|PIP_|NODE_)') {
                [void]$start.Environment.Remove($key)
            }
        }
        $start.Environment['TMPDIR']=$start.Environment['TEMP']=$start.Environment['TMP']=Join-Path $EcgRoot '.runtime/tmp'
        $start.Environment['PYTHONPATH']=Join-Path $EcgRoot '.runtime/pg17'
        $start.Environment['PYTHONNOUSERSITE']='1'
        $start.Environment['PYTHONDONTWRITEBYTECODE']='1'
        foreach ($arg in $Arguments) {$start.ArgumentList.Add($arg)}
        $child=[Diagnostics.Process]::Start($start)
        try {
            $child.WaitForExit()
            if ($child.ExitCode) {throw 'Private test failed. Review the preceding test output.'}
        } finally {$child.Dispose()}
    }
    $python='.venv-local/Scripts/python.exe'
    Invoke-EcgPrivateTest $python @('-s','-B','-m','pytest','-q','--tb=short','-p','no:cacheprovider',
        'tests/test_release_continuity.py','tests/test_accounts.py','tests/test_private_continuity.py',
        'tests/test_service_recovery.py','tests/test_private_release.py','tests/test_private_https.py',
        'tests/test_production_security.py','tests/test_deployment.py','tests/test_windows_loopback.py')
    Invoke-EcgPrivateTest $python @('-s','-B','-m','pip','--no-cache-dir','--disable-pip-version-check','check')
    foreach ($file in Get-ChildItem -LiteralPath (Join-Path $EcgRoot 'tests') -Filter 'test_*frontend.cjs' -File) {
        Invoke-EcgPrivateTest '.runtime/node/node.exe' @($file.FullName)
    }
    Write-Output 'Private software checks passed.'
} finally {$lock.Dispose()}
