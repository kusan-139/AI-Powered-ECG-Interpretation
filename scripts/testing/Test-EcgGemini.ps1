# Local development probes only. No existing web service or database is reconfigured.
[CmdletBinding()]
param(
    [Parameter(Mandatory)][ValidateSet('Probe','Integration')][string]$Mode,
    [ValidatePattern('^gemini-[a-z0-9][a-z0-9.-]{0,75}$')][string]$Model='gemini-3.1-flash-lite'
)
$EcgRoot = Split-Path -Parent (Split-Path -Parent $PSScriptRoot)
$ErrorActionPreference = 'Stop'
$folder = Join-Path $EcgRoot '.runtime/staging'
$secretPath = Join-Path $folder 'gemini.dpapi'
$who = [Security.Principal.WindowsIdentity]::GetCurrent().Name
foreach ($file in $folder,$secretPath) {
    if ((Get-Item -LiteralPath $file).Attributes -band [IO.FileAttributes]::ReparsePoint) {
        throw 'Unexpected credential path'
    }
    if ((Get-Acl -LiteralPath $file).Access | Where-Object { $_.IdentityReference.Value -ne $who }) {
        throw 'Check private directory and key permissions'
    }
}
$py = (Resolve-Path (Join-Path $EcgRoot '.venv-local/Scripts/python.exe')).Path
$launch = [Diagnostics.ProcessStartInfo]::new()
$launch.FileName = $py
$launch.WorkingDirectory = $EcgRoot
$launch.UseShellExecute = $false
foreach ($name in @($launch.Environment.Keys)) {
    if ($name -match '^(ECG_|GOOGLE_|GEMINI_|SUPABASE_|PYTHON|PG|HTTP_PROXY$|HTTPS_PROXY$|ALL_PROXY$)') {
        [void]$launch.Environment.Remove($name)
    }
}
$launch.Environment['TMP'] = $launch.Environment['TEMP'] = Join-Path $EcgRoot '.runtime/tmp'
$launch.Environment['PYTHONPATH'] = Join-Path $EcgRoot '.runtime/pg17'
$launch.Environment['PYTHONNOUSERSITE'] = '1'
$launch.Environment['PYTHONIOENCODING'] = 'utf-8'
$launch.Environment['ECG_GEMINI_MODEL'] = $Model
$launch.Environment['ECG_GEMINI_PROFESSIONAL_ONLY'] = '1'
$launch.ArgumentList.Add('-m')
if ($Mode -eq 'Integration') {
    $launch.ArgumentList.Add('tests.gemini_live')
    $launch.ArgumentList.Add('--synthetic')
} else {
    $launch.ArgumentList.Add('api.check_gemini')
    $launch.ArgumentList.Add('--probe')
}
try {
    $key = Get-Content -LiteralPath $secretPath | ConvertTo-SecureString
} catch {
    throw 'Unable to decrypt the key as this Windows user.'
}
try {
    $launch.Environment['ECG_GEMINI_KEY'] = [pscredential]::new('local',$key).GetNetworkCredential().Password.Trim()
    if ($launch.Environment['ECG_GEMINI_KEY'] -notmatch '^[!-~]{20,512}$') {
        throw 'Expected a single API key from Google AI Studio.'
    }
    $child = [Diagnostics.Process]::Start($launch)
} finally {
    $key.Dispose()
    [void]$launch.Environment.Remove('ECG_GEMINI_KEY')
}
try {
    $child.WaitForExit()
    if ($child.ExitCode) {throw 'Gemini developer check did not pass. No application setting was changed.'}
} finally {
    $child.Dispose()
}
