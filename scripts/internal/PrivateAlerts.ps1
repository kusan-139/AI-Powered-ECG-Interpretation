# Called only after Test-EcgHealth validates the private directory and takes its lock.
param([switch]$Notify)
$EcgRoot = Split-Path -Parent (Split-Path -Parent $PSScriptRoot)
function Get-EcgAlertCodes($Codes) {
    $pattern='^(models|web|worker|failed|backlog|mail|logs|stale_logs|database|backup|disk|disk_reserve|disk_critical|monitor|dashboard|unknown|native_(absent|starting|failed|conflict)|https_(offline|stopped|partial|unverified|unhealthy|starting|unreachable|conflict|paused|probe_failed|failed|logs|stale_logs|certificate_invalid|certificate_expiring)|(https_)?http_(denied|failed|limited|slow|total))$'
    foreach ($code in $Codes) {
        if ($code -is [string] -and $code -cmatch $pattern) {$code} else {'unknown'}
    }
}

function Read-EcgAlerts([string]$Path) {
    if (!(Test-Path -LiteralPath $Path)) {
        return @{version=1;at=0;active=@();changes=@();pending=$false}
    }
    $file=Get-Item -LiteralPath $Path
    if (($file.Attributes -band [IO.FileAttributes]::ReparsePoint) -or $file.Length -gt 524288) {throw 'Invalid private alerts file.'}
    $data=Get-Content -LiteralPath $Path -Raw | ConvertFrom-Json -AsHashtable
    if ($data.version -ne 1 -or $data.changes.Count -gt 100 -or $data.at -isnot [long]) {throw 'Invalid alert history.'}
    return $data
}

function Write-EcgAlerts([string]$Path,$State) {
    $temp=$Path+'.'+[guid]::NewGuid().ToString('N')+'.tmp'
    [IO.File]::WriteAllText($temp,($State | ConvertTo-Json -Compress -Depth 5))
    [IO.File]::Move($temp,$Path,$true)
}

function Send-EcgDesktopAlert($Change) {
    Add-Type -AssemblyName System.Windows.Forms
    $parts=@()
    foreach ($key in 'opened','cleared') {
        $codes=@(Get-EcgAlertCodes $Change[$key])
        if (!$codes.Count) {continue}
        $labels=foreach ($code in $codes) {
            switch ($code) {
                'disk' {'D below 5 GiB free'}
                'disk_reserve' {'D below 1.5 GiB, new batches and rehearsals paused'}
                'disk_critical' {'D below 1 GiB, backup space critical'}
                default {$code.Replace('_',' ')}
            }
        }
        $parts+=($key+' · '+($labels -join ', '))
    }
    $message=($parts -join [Environment]::NewLine)
    if ($message.Length -gt 220) {$message=$message.Substring(0,216)+' ...'}
    $icon=[System.Windows.Forms.NotifyIcon]::new()
    try {
        $icon.Icon=[Drawing.SystemIcons]::Information
        $icon.Visible=$true
        $kind=if ($Change.opened.Count) {'Warning'} else {'Info'}
        $icon.ShowBalloonTip(5000,'ECG Research | Private staging',$message,$kind)
        Start-Sleep -Seconds 6
    } finally {
        $icon.Visible=$false
        $icon.Dispose()
    }
}

function Update-EcgAlerts([string]$Path,[long]$At,$Codes,[switch]$DeferDelivery) {
    $state=Read-EcgAlerts $Path
    if ($At -lt $state.at) {throw 'Older health result rejected.'}
    $active=@(Get-EcgAlertCodes $Codes | Sort-Object -Unique)
    $opened=@($active | Where-Object {$_ -notin $state.active})
    $cleared=@($state.active | Where-Object {$_ -notin $active})
    if ($opened.Count -or $cleared.Count) {
        $change=@{at=$At;opened=$opened;cleared=$cleared}
        $state.changes=@(($state.changes+@($change)) | Select-Object -Last 100)
        $state.pending=$true
    }
    $state.at=$At
    $state.active=$active
    Write-EcgAlerts $Path $state
    if ($DeferDelivery) {return $state}
    Send-EcgPendingAlert $Path $state
}

function Send-EcgPendingAlert([string]$Path,$State,$Poll=$null) {
    if ($state.pending) {
        if ($Poll) {
            $shell=Join-Path $EcgRoot '.runtime/staging/task-pwsh/pwsh.exe'
            $argsList=@('-NoLogo','-NoProfile','-NonInteractive','-WindowStyle','Hidden','-File',
                        (Join-Path $EcgRoot 'scripts\internal\PrivateAlerts.ps1'),'-Notify')
            $line=$state.changes[-1] | ConvertTo-Json -Compress
            try {
                $null=Invoke-EcgMonitorTool $Poll $shell $argsList 45000 205000 $line
            } catch {
                # Never persist exception text, stack traces or notification bodies.
                $Poll.entry.notificationFailure=if ($_.Exception -is [TimeoutException]) {'deadline'}
                    elseif ($_.Exception -is [ComponentModel.Win32Exception]) {'launch'}
                    else {'delivery'}
                throw
            }
        } else {Send-EcgDesktopAlert $state.changes[-1]}
        $state.pending=$false
        Write-EcgAlerts $Path $state
    }
}

if ($Notify) {
    $ErrorActionPreference='Stop'
    Send-EcgDesktopAlert ([Console]::ReadLine() | ConvertFrom-Json -AsHashtable)
}

function Show-EcgAlerts([string]$Path) {
    $state=Read-EcgAlerts $Path
    if ([DateTimeOffset]::UtcNow.ToUnixTimeSeconds()-$state.at -gt 420) {Write-Warning 'Local monitoring is missing or stale.'}
    if ($state.pending) {Write-Warning 'Windows notification pending.'}
    Write-Output ('Active issues · '+(@(Get-EcgAlertCodes $state.active) -join ', '))
    foreach ($change in $state.changes) {
        [pscustomobject]@{
            UTC=[DateTimeOffset]::FromUnixTimeSeconds($change.at).UtcDateTime.ToString('u')
            Opened=@(Get-EcgAlertCodes $change.opened) -join ', '
            Cleared=@(Get-EcgAlertCodes $change.cleared) -join ', '
        }
    }
}
