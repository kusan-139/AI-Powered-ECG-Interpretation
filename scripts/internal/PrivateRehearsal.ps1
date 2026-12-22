# Serialize local rehearsals and release verification. Live web requests do not take this lock.
$EcgRoot = Split-Path -Parent (Split-Path -Parent $PSScriptRoot)
function Open-EcgRehearsalLock([ValidateSet('Rehearsal','Restore','Inspect')][string]$Operation='Rehearsal') {
    . (Join-Path $EcgRoot 'scripts\internal\PrivateStorage.ps1')
    Assert-EcgStorage $Operation
    if ($EcgRoot -notlike 'D:\*') {throw 'Rehearsals require D.'}
    $file=Join-Path $EcgRoot '.runtime/tmp/rehearsal.lock'
    foreach ($dir in $EcgRoot,(Join-Path $EcgRoot '.runtime'),(Split-Path $file),$file) {
        if ((Test-Path -LiteralPath $dir) -and ((Get-Item -LiteralPath $dir).Attributes -band [IO.FileAttributes]::ReparsePoint)) {
            throw 'Unexpected rehearsal path.'
        }
    }
    try {return [IO.File]::Open($file,'OpenOrCreate','ReadWrite','None')}
    catch [IO.IOException] {throw 'Cannot acquire the rehearsal lock. Run private verification and rehearsals one at a time.'}
}
