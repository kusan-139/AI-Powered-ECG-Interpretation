# Run from the repository in a separate local Windows process. Re-run to resume completed fits.
$EcgRoot = Split-Path -Parent (Split-Path -Parent $PSScriptRoot)
$ErrorActionPreference = 'Stop'
$root = $EcgRoot
$run = Join-Path $root 'runs\ptbxl\fusion-v2'
$python = Join-Path $root '.venv-local\Scripts\python.exe'
New-Item -ItemType Directory -Force -Path $run | Out-Null
if (Test-Path -LiteralPath (Join-Path $run 'results.json')) {
    Write-Output "Results already saved in $run"
    return
}
$env:PYTHONPATH = (Resolve-Path (Join-Path $root '.runtime\cuda')).Path
$env:TEMP = (Resolve-Path (Join-Path $root '.runtime\tmp')).Path
$env:TMP = $env:TEMP
$env:TORCH_HOME = Join-Path $root '.runtime\torch'
$env:TORCHINDUCTOR_CACHE_DIR = Join-Path $root '.runtime\torchinductor_ecg'
$env:CUDA_CACHE_PATH = Join-Path $root '.runtime\cuda-cache'
$env:PYTHONDONTWRITEBYTECODE = '1'
$env:PYTHONNOUSERSITE = '1'
$env:CUBLAS_WORKSPACE_CONFIG = ':4096:8'
$env:OMP_NUM_THREADS = '2'
$env:MKL_NUM_THREADS = '2'
$tag = Get-Date -Format 'yyyyMMdd-HHmmss-fff'
$proc = Start-Process -FilePath $python -WorkingDirectory $root -WindowStyle Hidden -PassThru -ArgumentList '-u','-m','src.study.fusion' -RedirectStandardOutput (Join-Path $run "$tag.log") -RedirectStandardError (Join-Path $run "$tag.err")
Write-Output "Launched PID $($proc.Id). Read $run\status.json and $tag.log for progress."
