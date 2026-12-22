FROM python:3.13-slim-bookworm@sha256:f0fa218d5b06f9b9235024fa061cde2cb141f726de52134471053d2d9b5324a3
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 PYTHONNOUSERSITE=1 \
    OPENBLAS_NUM_THREADS=1 OMP_NUM_THREADS=1 MKL_NUM_THREADS=1 \
    HOME=/tmp MPLCONFIGDIR=/tmp/mpl XDG_CACHE_HOME=/tmp/cache \
    ECG_STUDY_DIR=/app/runs/ptbxl/paired-v1 ECG_WORKFLOW_DIR=/app/runs/ptbxl/workflow-v1 \
    ECG_PTBXL_CHECKPOINT=/app/runs/ptbxl/benchmark-v1/fitted/seed-42/checkpoint.pth \
    ECG_MITBIH_CHECKPOINT=/app/runs/mitbih/benchmark-v1/fitted/seed-42/checkpoint.pth \
    ECG_PROCESSING_TIMEOUT_SECONDS=15 ECG_REQUIRED_MODELS=ptbxl,mitbih
WORKDIR /app
COPY docker/requirements.lock /app/requirements.lock
RUN python -m pip install --disable-pip-version-check --only-binary=:all: --no-compile --no-cache-dir --require-hashes -r requirements.lock \
    && python -m pip check
COPY api/ /app/api/
COPY src/ /app/src/
COPY frontend/ /app/frontend/
USER 10001:10001
RUN python -c "from api.serve import app; import torch; assert torch.version.cuda is None"
EXPOSE 8080
HEALTHCHECK --interval=30s --timeout=8s --start-period=60s --retries=3 \
    CMD ["python","-c","import urllib.request,json; r=urllib.request.urlopen('http://127.0.0.1:8080/api/ready',timeout=6); exit(0 if json.load(r)['status']=='ready' else 1)"]
CMD ["python", "-m", "api.container_web"]
