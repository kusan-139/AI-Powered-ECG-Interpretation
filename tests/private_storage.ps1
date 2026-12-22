$ErrorActionPreference='Stop'
. (Join-Path $PSScriptRoot '../scripts/internal/PrivateStorage.ps1')
. (Join-Path $PSScriptRoot '../scripts/internal/PrivateAlerts.ps1')
foreach ($item in @(
    @{operation='Restore';minimum=1GB}
    @{operation='Rehearsal';minimum=1536MB}
    @{operation='Build';minimum=5GB}
)) {
    if ((Get-EcgSpacePlan ($item.minimum-1) $item.operation).allowed) {throw 'Admitted below minimum'}
    if (!(Get-EcgSpacePlan $item.minimum $item.operation).allowed) {throw 'Blocked at minimum'}
}
if (!(Get-EcgSpacePlan 0 Inspect).allowed) {throw 'Blocked monitoring'}
if ((Get-EcgSpacePlan 1GB Inspect).level -ne 'warning' -or (Get-EcgSpacePlan (1GB-1) Inspect).level -ne 'critical') {throw 'Wrong severity'}
$codes=@(Get-EcgAlertCodes @('disk','disk_reserve','disk_critical'))
if (($codes -join ',') -ne 'disk,disk_reserve,disk_critical') {throw 'Unknown disk alerts'}
Write-Output 'Storage boundaries, alert codes and inspection availability passed.'
