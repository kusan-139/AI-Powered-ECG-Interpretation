# Start only the isolated staging service. Secrets are encrypted for this Windows account.
param([switch]$Worker,[switch]$CheckWorker,[switch]$RehearseWorker)
$EcgRoot = Split-Path -Parent (Split-Path -Parent $PSScriptRoot)
$ErrorActionPreference = 'Stop'
if ($CheckWorker -and $RehearseWorker) {throw 'Choose one worker diagnostic.'}
if ($CheckWorker -or $RehearseWorker) {$Worker=$true}
if ($Worker -and $EcgRoot -notlike 'D:\*') {throw 'Use the project on D for the GPU worker.'}
$private = Join-Path $EcgRoot '.runtime/staging'
$python = Join-Path $EcgRoot '.venv-local/Scripts/python.exe'

function Read-StagingValue([string]$Name) {
    $path = Join-Path $private ($Name + '.dpapi')
    $secure = Get-Content -LiteralPath $path | ConvertTo-SecureString
    return [pscredential]::new('staging', $secure).GetNetworkCredential().Password
}

Push-Location $EcgRoot
$previous = @{}
try {
    $isolated='^(ECG_|SUPABASE_|GOOGLE_|GEMINI_|PYTHON|PG|TEMP$|TMP$|TMPDIR$|CUDA_CACHE_PATH$|CUBLAS_WORKSPACE_CONFIG$|TORCH_HOME$|TORCHINDUCTOR_CACHE_DIR$|XDG_CACHE_HOME$|MPLCONFIGDIR$|TRITON_CACHE_DIR$)'
    foreach ($item in (Get-ChildItem Env: | Where-Object { $_.Name -match $isolated })) {
        $previous[$item.Name] = $item.Value
        [Environment]::SetEnvironmentVariable($item.Name, $null, 'Process')
    }
    $env:TEMP = $env:TMP = (Resolve-Path '.runtime/tmp').Path
    $env:PYTHONNOUSERSITE = '1'
    $env:ECG_DB_SCHEMA = 'ecg_staging'
    $env:ECG_CANDIDATE_DIR = Join-Path $private 'candidates'
    $env:ECG_STUDY_DIR = (Resolve-Path 'runs/ptbxl/paired-v1').Path
    $env:ECG_WORKFLOW_DIR = (Resolve-Path 'runs/ptbxl/workflow-v1').Path
    $env:ECG_PTBXL_CHECKPOINT = (Resolve-Path 'runs/ptbxl/benchmark-v1/fitted/seed-42/checkpoint.pth').Path
    $env:ECG_MITBIH_CHECKPOINT = (Resolve-Path 'runs/mitbih/benchmark-v1/fitted/seed-42/checkpoint.pth').Path
    if ($Worker) {
        if (!(Test-Path -LiteralPath '.runtime/cuda-cache')) {[void](New-Item -ItemType Directory -Path '.runtime/cuda-cache')}
        foreach ($dir in '.runtime','.runtime/tmp','.runtime/cuda','.runtime/staging','.runtime/cuda-cache') {
            if ((Get-Item -LiteralPath $dir).Attributes -band [IO.FileAttributes]::ReparsePoint) {throw 'Unexpected worker storage redirect.'}
        }
        if ((Test-Path -LiteralPath $env:ECG_CANDIDATE_DIR) -and
            ((Get-Item -LiteralPath $env:ECG_CANDIDATE_DIR).Attributes -band [IO.FileAttributes]::ReparsePoint)) {
            throw 'Unexpected candidate storage redirect.'
        }
        $env:PYTHONDONTWRITEBYTECODE='1'
        $env:TMPDIR=$env:TEMP
        $env:CUDA_CACHE_PATH=(Resolve-Path '.runtime/cuda-cache').Path
        $env:CUBLAS_WORKSPACE_CONFIG=':4096:8'
        $env:TORCH_HOME=Join-Path $env:TEMP 'torch'
        $env:TORCHINDUCTOR_CACHE_DIR=Join-Path $env:TEMP 'inductor'
        $env:TRITON_CACHE_DIR=Join-Path $env:TEMP 'triton'
        $env:MPLCONFIGDIR=Join-Path $env:TEMP 'mpl'
        $env:XDG_CACHE_HOME=Join-Path $env:TEMP 'cache'
        $env:PYTHONPATH = (Resolve-Path '.runtime/cuda').Path
        if ($RehearseWorker) {
            # The disposable run never decrypts a staging credential.
            & .\scripts\deployment\Invoke-EcgDocker.ps1 -Action Status
            Remove-Item Env:ECG_DB_SCHEMA,Env:ECG_CANDIDATE_DIR,Env:ECG_WORKFLOW_DIR,Env:PYTHONPATH
            . (Join-Path $EcgRoot 'scripts\internal\PrivateRehearsal.ps1')
            $lock=Open-EcgRehearsalLock
            try {
                & $python -m tests.hybrid_gpu
                if ($LASTEXITCODE) { throw 'Isolated GPU rehearsal failed.' }
            } finally {$lock.Dispose()}
            return
        }
        $env:ECG_WORKER_DB_URL = Read-StagingValue 'worker-url'
        if ($CheckWorker) {
            & $python -m api.worker --device cuda:0 --check
            if ($LASTEXITCODE) { throw 'Worker preflight failed.' }
            return
        }
        $env:ECG_TRAINING_SECRET = Read-StagingValue 'training'
        if ($env:ECG_TRAINING_SECRET.Length -lt 32) {throw 'Invalid training signing secret'}
        & $python -m api.worker --device cuda:0
    } else {
        $env:ECG_SUPABASE_DB_URL = Read-StagingValue 'web-url'
        $env:ECG_EVENT_DIR = $private
        $env:ECG_RECEIPT_SECRET = Read-StagingValue 'receipt'
        $env:ECG_OWNER_TOTP_SECRET = Read-StagingValue 'otp'
        if (Test-Path -LiteralPath (Join-Path $private 'smtp.dpapi')) {
            $mail = Read-StagingValue 'smtp' | ConvertFrom-Json
            foreach ($key in 'HOST','PORT','USER','PASSWORD','FROM') {
                [Environment]::SetEnvironmentVariable("ECG_SMTP_$key", $mail.$key, 'Process')
            }
            $mail = $null
        }
        $env:ECG_PROCESSING_TIMEOUT_SECONDS = '15'
        & $python -m api.serve --port 8091
    }
    if ($LASTEXITCODE) { throw 'ECG staging service exited with an error.' }
} finally {
    foreach ($item in (Get-ChildItem Env: | Where-Object { $_.Name -match $isolated })) {
        [Environment]::SetEnvironmentVariable($item.Name, $null, 'Process')
    }
    foreach ($entry in $previous.GetEnumerator()) {
        [Environment]::SetEnvironmentVariable($entry.Key, $entry.Value, 'Process')
    }
    Pop-Location
}
