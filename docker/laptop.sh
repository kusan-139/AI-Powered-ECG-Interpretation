#!/bin/sh
# Run from the trusted project root. This stack never starts ecg-private or ecg-https.
set -eu
fail() { echo "$*" >&2; exit 1; }
test -f Dockerfile && test -f docker/compose.env || fail "Run from the project root."
action=${1:-up}
case "$action" in engine|build|up|start|status|stop) ;; *) fail "Unknown action.";; esac
unset DOCKER_CONTEXT DOCKER_TLS_VERIFY DOCKER_CERT_PATH COMPOSE_FILE COMPOSE_PROFILES
export DOCKER_HOST=unix:///var/run/docker.sock
if [ -n "${WSL_DISTRO_NAME:-}" ]; then
    test "$WSL_DISTRO_NAME" = ECG-Docker-D || fail "Use scripts/setup/Setup-EcgLaptop.ps1 in Windows."
    case "$PWD" in /mnt/d/*) ;; *) fail "Project must be on D.";; esac
    export DOCKER_CONFIG=/root/.docker
    if ! command -v dockerd >/dev/null || ! docker compose version >/dev/null 2>&1 || ! docker buildx version >/dev/null 2>&1; then
        case "$action" in up|engine) apk add --no-cache ca-certificates docker docker-cli-compose docker-cli-buildx ;;
            *) fail "Install the engine first.";; esac
    fi
    if ! docker info >/dev/null 2>&1; then
        if ! pidof dockerd >/dev/null; then
            nohup dockerd --host=unix:///var/run/docker.sock --data-root=/var/lib/docker \
                --log-driver=local --log-opt max-size=4m --log-opt max-file=2 \
                </dev/null >>/var/log/ecg-docker.log 2>&1 &
        fi
        for i in $(seq 1 60); do docker info >/dev/null 2>&1 && break; sleep 1; done
    fi
    test "$(docker info --format '{{.DockerRootDir}}')" = /var/lib/docker || fail "Check /var/log/ecg-docker.log."
    for dir in /var/lib/docker /var/lib/containerd; do
        if test -d "$dir"; then
            test "$(stat -c %d /)" = "$(stat -c %d "$dir")" || fail "Unexpected engine disk."
        fi
    done
fi
test "$(docker info --format '{{.OSType}}/{{.Architecture}}')" = linux/x86_64 || fail "Requires x86-64 Linux Docker."
docker compose version
test "$action" != engine || exit 0
export ECG_LAPTOP_IMAGE=ecg-research:laptop
if test "${2:-}" = verified; then
    stamp=.runtime/docker/reports/verified-image.txt
    id=$(docker image inspect --format '{{.Id}}' ecg-research:phase7a)
    test -s "$stamp" && test "$id" = "$(cat "$stamp")" || fail "Missing or mismatched verified image."
    export ECG_LAPTOP_IMAGE=ecg-research:phase7a
fi
ECG_LAPTOP_DB_PASSWORD=$(od -An -N24 -tx1 /dev/urandom | tr -d ' \n')
test "${#ECG_LAPTOP_DB_PASSWORD}" = 48 || fail "Password generation failed."
export ECG_LAPTOP_DB_PASSWORD
demo() { docker compose --env-file docker/compose.env -p ecg-laptop -f compose.yaml -f docker/laptop.yaml "$@"; }
demo config --quiet
case "$action" in
    status) demo ps -a; exit ;;
    stop) demo down; exit ;;
esac
for file in runs/ptbxl/workflow-v1/lock-with-optional.json runs/ptbxl/paired-v1/reports.json \
    runs/ptbxl/benchmark-v1/fitted/seed-42/checkpoint.pth runs/mitbih/benchmark-v1/fitted/seed-42/checkpoint.pth \
    supabase/migrations/*.sql examples/synthetic-ecg/synthetic-ptbxl-100hz.csv \
    examples/synthetic-ecg/synthetic-ptbxl-500hz.csv examples/synthetic-ecg/synthetic-mitbih-360hz.csv; do
    test -s "$file" || fail "Missing $file. See docs/LAPTOP_SETUP.md."
done
test -z "$(demo ps -aq)" || fail "Demo already exists. Check status or stop it before starting a fresh session."
if test "$ECG_LAPTOP_IMAGE" = ecg-research:laptop && test "$action" != start; then
    demo build web
fi
test "$action" != build || exit 0
docker image inspect "$ECG_LAPTOP_IMAGE" >/dev/null
trap 'echo "Removing incomplete laptop session." >&2; demo down' EXIT
demo up -d --wait --wait-timeout 100 db
demo up -d --no-deps --no-build web
printf '%s\n' "$ECG_LAPTOP_DB_PASSWORD" | demo exec -T web python -m laptop
trap - EXIT
