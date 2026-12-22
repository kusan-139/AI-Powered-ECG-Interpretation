# Read only. A restore rehearsal uses a temporary PostgreSQL instance on D.
[CmdletBinding()]
param([switch]$Restore,[switch]$Continuity)
$EcgRoot = Split-Path -Parent (Split-Path -Parent $PSScriptRoot)
$ErrorActionPreference='Stop'
if ($EcgRoot -notlike 'D:\*') {throw 'Run this check from D.'}
. (Join-Path $EcgRoot 'scripts\internal\PrivateRehearsal.ps1')
$operation=if ($Restore) {'Restore'} else {'Inspect'}
$lock=Open-EcgRehearsalLock $operation
Push-Location $EcgRoot
try {
    $who=[Security.Principal.WindowsIdentity]::GetCurrent().Name
    foreach ($path in '.','.runtime','.runtime/staging','.runtime/staging/backups','.runtime/pg17','.runtime/tmp','.venv-local','.runtime/docker/reports','runs') {
        if ((Get-Item -LiteralPath $path).Attributes -band [IO.FileAttributes]::ReparsePoint) {throw 'Unexpected storage redirect.'}
        if ($path -like '.runtime/staging*' -and ((Get-Acl -LiteralPath $path).Access|Where-Object {$_.IdentityReference.Value -ne $who})) {
            throw 'Staging must be private.'
        }
    }
    $status=& .\scripts\deployment\Invoke-EcgDocker.ps1 -Action HttpsInspect | ConvertFrom-Json
    if ($status.state -ne 'healthy') {throw 'Verify the private HTTPS stack before running the release check.'}
    $start=[Diagnostics.ProcessStartInfo]::new()
    $start.UseShellExecute=$false
    $start.WorkingDirectory=$EcgRoot
    $start.FileName=(Resolve-Path '.venv-local/Scripts/python.exe').Path
    foreach ($key in @($start.Environment.Keys)) {
        if ($key -match '^(ECG_|SUPABASE_|GOOGLE_|GEMINI_|PG|PYTHON)') {[void]$start.Environment.Remove($key)}
    }
    $start.Environment['TMPDIR']=$start.Environment['TEMP']=$start.Environment['TMP']=(Resolve-Path '.runtime/tmp').Path
    $start.Environment['PYTHONPATH']=(Resolve-Path '.runtime/pg17').Path
    foreach ($arg in '-B','-s','-m','tests.private_release') {$start.ArgumentList.Add($arg)}
    if ($Restore) {$start.ArgumentList.Add('--restore')}
    if ($Continuity) {
        $prior='sha256:c88b790498cda1999f9828e0731d22edc24322780a4c5e3fd3088befd7e9ca07'
        $retained=& wsl.exe -d ECG-Docker-D --exec docker --host unix:///var/run/docker.sock image inspect --format '{{.Id}}' ecg-research:rollback-7e
        if ($LASTEXITCODE -or $retained -cne $prior) {throw 'Missing retained rollback image on D.'}
        $artifact=& .\scripts\testing\Test-EcgRestart.ps1 -AfterBoot -PassThru
        $start.ArgumentList.Add('--continuity')
        $start.ArgumentList.Add($artifact.Name)
    }
    $child=[Diagnostics.Process]::Start($start)
    try {
        $child.WaitForExit()
        if ($child.ExitCode) { throw 'Private release checks failed. Review the listed checks on D.' }
    } finally {$child.Dispose()}
} finally {$lock.Dispose(); Pop-Location}
