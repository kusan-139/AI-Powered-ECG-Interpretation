# Run from the project root with PowerShell 7 and api.serve running locally.
param(
    [string]$BaseUrl = 'http://127.0.0.1:8080',
    [string]$Csv100 = 'runs/phase6-smoke/ptbxl.csv',
    [string]$Csv500 = '.runtime/ptbxl-500.csv',
    [Microsoft.PowerShell.Commands.WebRequestSession]$WebSession
)
$ErrorActionPreference = 'Stop'
if (!$WebSession) { $WebSession = & "$PSScriptRoot/../scripts/deployment/Open-EcgSession.ps1" -BaseUrl $BaseUrl }
$catalog = Invoke-RestMethod "$BaseUrl/api/workflow"
if ($catalog.Count -ne 7 -or @($catalog | Where-Object default).Count -ne 6) {
    throw 'Expected six defaults and one research variant.'
}
foreach ($spec in $catalog) {
    if (!$spec.available) { throw "Unavailable checkpoint $($spec.name)" }
    $query = "architecture=$($spec.architecture)&rate=$($spec.rate)"
    if (!$spec.default) { $query += "&mode=$($spec.mode)" }
    $csv = if ($spec.rate -eq 100) { $Csv100 } else { $Csv500 }
    $form = @{
        waveform = Get-Item -LiteralPath $csv
        source = 'research_export'
        format = 'csv'
        unit = 'mV'
        input_mode = 'record'
        sample_rate_hz = [string]$spec.rate
        example_id = 'workflow-check'
    }
    if ($spec.fields.Count) {
        $context = @{ age = 58; sex = 1; weight = 68 }
        if ($spec.fields -contains 'height') { $context.height = $null; $context.weight = $null }
        $form.context = ConvertTo-Json $context -Compress
    }
    $result = Invoke-RestMethod -Method Post -Uri "$BaseUrl/api/predict_ecg_ptbxl?${query}&compare=1" -Form $form -WebSession $WebSession
    $report = Invoke-RestMethod "$BaseUrl/api/workflow/$($spec.name)"
    if ($result.model.candidate -ne $spec.name -or $result.model.checkpoint_sha256 -ne $report.checkpoint -or
        $result.input.sample_count -ne 10*$spec.rate -or $result.scores.PSObject.Properties.Name.Count -ne 5 -or
        $result.model.workflow.mode -ne $spec.mode -or $result.comparisons.Count -lt 2) {
        throw "Prediction identity, shape or comparison mismatch for $($spec.name)"
    }
    foreach ($comparison in $result.comparisons) {
        if ($comparison.lineage.raw_input_sha256 -ne $result.lineage.raw_input_sha256) {
            throw 'Comparison used different waveform bytes.'
        }
    }
    [pscustomobject]@{ Checkpoint = $spec.name; Samples = $result.input.sample_count; Status = $result.status; SHA256 = $report.checkpoint }
}
