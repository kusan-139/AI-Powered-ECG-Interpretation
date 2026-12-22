#!/bin/sh
# Called by tests.hybrid_gpu with fresh random test credentials on stdin.
set -eu
test "${WSL_DISTRO_NAME:-}" = ECG-Docker-D
case "$PWD" in /mnt/d/*) ;; *) exit 1 ;; esac
unset DOCKER_CONTEXT DOCKER_CERT_PATH DOCKER_TLS_VERIFY COMPOSE_FILE COMPOSE_PROFILES
export DOCKER_HOST=unix:///var/run/docker.sock DOCKER_CONFIG=/root/.docker
test "$(docker info --format '{{.DockerRootDir}}')" = /var/lib/docker
test "$(stat -c %d /)" = "$(stat -c %d /var/lib/docker)"
echo "$1" | grep -Eq '^gpu-[0-9a-f]{16}$'
export ECG_HYBRID_RUN="$1" BENCH_CPU=1 BENCH_RAM=2048
echo "$3" | grep -Eq '^hybrid-[a-z0-9_]{8}$'
export ECG_TEST_FOLDER="$3"
IFS= read -r ECG_CHECK_PASSWORD
test "${#ECG_CHECK_PASSWORD}" = 48
export ECG_CHECK_PASSWORD
stack() {
    docker compose --env-file docker/compose.env -p "$ECG_HYBRID_RUN" -f compose.yaml -f docker/benchmark.yaml \
        -f docker/https.yaml -f docker/https-check.yaml -f docker/hybrid.yaml "$@"
}
if test "$2" = down; then
    stack down --volumes --remove-orphans
    exit
fi
stamp=.runtime/docker/reports/verified-https.txt
image=$(docker image inspect --format '{{.Id}}' ecg-research:phase7a)
test "$(head -1 "$stamp")" = "$image"
tail -n +2 "$stamp" | sha256sum -c - >/dev/null
case "$2" in
    db)
        stack up --no-build -d --wait --wait-timeout 90 db
        cid=$(stack ps -q db)
        for port in 5432 8443; do
            addr=$(docker port "$cid" "$port/tcp")
            echo "$addr" | grep -E '^127\.0\.0\.1:[0-9]+$'
        done
        ;;
    web)
        stack up --no-build -d web edge </dev/null
        cid=$(stack ps -q web </dev/null)
        test "$image" = "$(docker inspect --format '{{.Image}}' "$cid")"
        test "$(docker inspect --format '{{range .Mounts}}{{if eq .Destination "/candidates"}}{{.RW}}{{end}}{{end}}' "$cid")" = false
        stack run --rm --no-deps -T driver python -c 'import json,sys
from https_local import write_config
payload=json.load(sys.stdin)
write_config(payload["config"],payload["tls"],rehearsal=True)'
        ;;
    *) exit 2 ;;
esac
