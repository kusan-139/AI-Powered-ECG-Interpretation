# The actual registered task names and script arguments, shared by migration and diagnostics.
function Get-EcgTaskSpecs {
    @(
        @{role='health';name='ECG Research - Private staging health';file='Test-EcgHealth.ps1';extra='';flags='-NoLogo -NonInteractive -NoProfile'}
        @{role='worker';name='ECG Research - Private staging worker';file='Start-EcgStaging.ps1';extra=' -Worker';flags='-NoLogo -NoProfile -NonInteractive'}
        @{role='backup';name='ECG Research - Daily staging backup';file='Invoke-EcgBackup.ps1';extra='';flags='-NoLogo -NoProfile -NonInteractive'}
    )
}

function Get-EcgTaskShell {
    $folder=Join-Path $PSScriptRoot '.runtime/staging'
    $shell=Join-Path $folder 'task-pwsh/pwsh.exe'
    $who=[Security.Principal.WindowsIdentity]::GetCurrent().Name
    if ($PSScriptRoot -notlike 'D:\*' -or ((Get-Acl -LiteralPath $folder).Access|Where-Object {$_.IdentityReference.Value -ne $who})) {
        throw 'Use the private D-drive installation under the provisioning user.'
    }
    foreach ($path in $PSScriptRoot,(Join-Path $PSScriptRoot '.runtime'),$folder,(Split-Path $shell),$shell) {
        if ((Get-Item -LiteralPath $path).Attributes -band [IO.FileAttributes]::ReparsePoint) {throw 'Unexpected runtime path.'}
    }
    $signature=Get-AuthenticodeSignature -LiteralPath $shell
    if ($signature.Status -ne 'Valid' -or $signature.SignerCertificate.Subject -notmatch 'O=Microsoft Corporation,') {
        throw 'Check the local PowerShell signature.'
    }
    return $shell
}

function Assert-EcgTask($Task,$Spec,[string]$Shell) {
    $user=[Security.Principal.WindowsIdentity]::GetCurrent()
    $file=Join-Path $PSScriptRoot $Spec.file
    $expected=$Spec.flags+' -WindowStyle Hidden -File "'+$file+'"'+$Spec.extra
    if ($Task.TaskPath -ne '\' -or $Task.TaskName -ne $Spec.name -or
        $Task.Principal.UserId -notin $user.Name,$user.User.Value,($user.Name -split '\\')[-1] -or
        $Task.Principal.RunLevel -ne 'Limited' -or $Task.Principal.LogonType -ne 'Interactive' -or
        $Task.Actions.Count -ne 1 -or $Task.Actions.Execute -ne $Shell -or
        $Task.Actions.Arguments -ne $expected -or $Task.Actions.WorkingDirectory -ne $PSScriptRoot -or
        !$Task.Settings.Enabled -or !$Task.Settings.StartWhenAvailable -or $Task.Settings.MultipleInstances -ne 'IgnoreNew') {
        throw "Check registration for $($Spec.name)."
    }
    $triggers=@($Task.Triggers|Where-Object Enabled)
    $login=@($triggers|Where-Object {$_.CimClass.CimClassName -eq 'MSFT_TaskLogonTrigger' -and
        $_.UserId -in $user.Name,$user.User.Value,($user.Name -split '\\')[-1]})
    $daily=@($triggers|Where-Object {$_.CimClass.CimClassName -eq 'MSFT_TaskDailyTrigger' -and
        $_.DaysInterval -eq 1 -and ([DateTimeOffset]$_.StartBoundary).ToLocalTime().ToString('HH:mm') -eq '02:00'})
    $interval=@($triggers|Where-Object {$_.CimClass.CimClassName -eq 'MSFT_TaskTimeTrigger' -and
        $_.Repetition.Interval -eq 'PT5M' -and !$_.Repetition.Duration -and !$_.EndBoundary})
    if (($Spec.role -eq 'health' -and ($triggers.Count -ne 1 -or $interval.Count -ne 1)) -or
        ($Spec.role -eq 'worker' -and ($triggers.Count -ne 1 -or $login.Count -ne 1)) -or
        ($Spec.role -eq 'backup' -and ($triggers.Count -ne 2 -or $login.Count -ne 1 -or $daily.Count -ne 1))) {
        throw "Unexpected trigger for $($Spec.name)."
    }
}
