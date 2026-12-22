# Run the browser rehearsal only against a disposable local database.
[CmdletBinding()]
param([switch]$Install)
$EcgRoot = Split-Path -Parent (Split-Path -Parent $PSScriptRoot)
$ErrorActionPreference='Stop'
if ($EcgRoot -notlike 'D:\*') {throw 'Use the D-drive project.'}
Push-Location $EcgRoot
$lock=$null
try {
    foreach ($path in '.','.runtime','.runtime/tmp','.runtime/node','.runtime/pg17','.venv-local','.runtime/docker/reports','.runtime/browser-test','.runtime/npm-cache') {
        if ((Test-Path -LiteralPath $path) -and ((Get-Item -LiteralPath $path).Attributes -band [IO.FileAttributes]::ReparsePoint)) {throw 'Unexpected storage redirect.'}
    }
    $work=Join-Path $EcgRoot '.runtime/browser-test'
    $start=[Diagnostics.ProcessStartInfo]::new()
    $start.UseShellExecute=$false
    $start.WorkingDirectory=$EcgRoot
    $envs=$start.Environment
    foreach ($key in @($envs.Keys)) {
        if ($key -match '^(ECG_|SUPABASE_|GOOGLE_|GEMINI_|PG|PYTHON|NODE_|NPM_|PLAYWRIGHT_|PWDEBUG|DEBUG)') {[void]$envs.Remove($key)}
    }
    $envs['TEMP']=$envs['TMP']=$envs['TMPDIR']=(Resolve-Path .runtime/tmp).Path
    $envs['PYTHONPATH']=(Resolve-Path .runtime/pg17).Path
    $envs['PLAYWRIGHT_BROWSERS_PATH']=Join-Path $work 'browsers'
    $envs['PLAYWRIGHT_SKIP_BROWSER_DOWNLOAD']='1'
    if ($Install) {
        . (Join-Path $EcgRoot 'scripts\internal\PrivateStorage.ps1')
        Assert-EcgStorage Rehearsal
        if (Test-Path (Join-Path $work 'node_modules')) {throw 'Playwright is already installed. Run without -Install.'}
        if (!(Test-Path $work)) {[void](New-Item -Path $work -ItemType Directory)}
        Copy-Item tests/browser/package.json,tests/browser/package-lock.json -Destination $work
        $envs['npm_config_cache']=Join-Path $EcgRoot '.runtime/npm-cache'
        $envs['npm_config_userconfig']=Join-Path $EcgRoot '.runtime/npm-userconfig'
        $envs['npm_config_prefix']=$work
        $start.FileName=(Resolve-Path .runtime/node/node.exe).Path
        $npm=Join-Path (Split-Path (Get-Command npm.cmd).Source) 'node_modules/npm/bin/npm-cli.js'
        foreach ($item in $npm,'ci','--prefix',$work,'--ignore-scripts','--no-fund','--no-audit') {$start.ArgumentList.Add($item)}
    } else {
        $expected=(Get-Content tests/browser/package.json -Raw|ConvertFrom-Json).dependencies.'playwright-core'
        $actual=(Get-Content (Join-Path $work 'node_modules/playwright-core/package.json') -Raw|ConvertFrom-Json).version
        if ($expected -ne $actual) {throw 'Check the pinned browser dependency.'}
        $start.FileName=(Resolve-Path .venv-local/Scripts/python.exe).Path
        foreach ($item in '-s','-B','-m','tests.private_browser') {$start.ArgumentList.Add($item)}
    }
    . (Join-Path $EcgRoot 'scripts\internal\PrivateRehearsal.ps1')
    $lock=Open-EcgRehearsalLock
    $child=[Diagnostics.Process]::Start($start)
    try {
        $child.WaitForExit()
        if ($child.ExitCode) {throw 'Browser setup or rehearsal failed.'}
    } finally {$child.Dispose()}
} finally {
    if ($lock) {$lock.Dispose()}
    Pop-Location
}
