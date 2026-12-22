# Host-side admission checks. These never remove user data or disable monitoring.
$EcgRoot = Split-Path -Parent (Split-Path -Parent $PSScriptRoot)
function Get-EcgSpacePlan([long]$FreeBytes,[ValidateSet('Inspect','Restore','Rehearsal','Build')][string]$Operation) {
    $minimum=@{Inspect=0L;Restore=1GB;Rehearsal=1536MB;Build=5GB}[$Operation]
    $level=if ($FreeBytes -lt 1GB) {'critical'} elseif ($FreeBytes -lt 5GB) {'warning'} else {'normal'}
    return [pscustomobject]@{level=$level;freeBytes=$FreeBytes;minimumBytes=$minimum;allowed=($FreeBytes -ge $minimum)}
}

function Assert-EcgStorage([string]$Operation) {
    if ($EcgRoot -notlike 'D:\*') {throw 'Use the D-drive repository.'}
    foreach ($dir in '.','.runtime','.runtime/tmp','.runtime/docker','.runtime/docker/reports') {
        if ((Get-Item -LiteralPath (Join-Path $EcgRoot $dir)).Attributes -band [IO.FileAttributes]::ReparsePoint) {
            throw 'Unexpected project storage redirect.'
        }
    }
    $plan=Get-EcgSpacePlan ([IO.DriveInfo]::new('D').AvailableFreeSpace) $Operation
    if (!$plan.allowed) {
        throw ('D has {0:N2} GiB free. {1} requires {2:N2} GiB. No files were removed.' -f ($plan.freeBytes/1GB),$Operation,($plan.minimumBytes/1GB))
    }
}
