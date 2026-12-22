#!/bin/sh
# Called inside the existing ECG-Docker-D WSL distribution only.
set -eu
test "${WSL_DISTRO_NAME:-}" = ECG-Docker-D || { echo 'Expected ECG-Docker-D' >&2; exit 1; }
case "$PWD" in /mnt/d/*) ;; *) echo 'Start from the project on D' >&2; exit 1;; esac
test -f Dockerfile && test -f docker/compose.env || exit 1
unset DOCKER_CONTEXT DOCKER_TLS_VERIFY DOCKER_CERT_PATH COMPOSE_FILE COMPOSE_PROFILES
export DOCKER_HOST=unix:///var/run/docker.sock
export DOCKER_CONFIG=/root/.docker
if ! docker info >/dev/null 2>&1; then
    if pidof dockerd >/dev/null; then echo "Waiting for the D-drive engine"
    else
        nohup dockerd --host=unix:///var/run/docker.sock --data-root=/var/lib/docker \
            --log-driver=local --log-opt max-size=4m --log-opt max-file=2 \
            </dev/null >>/var/log/ecg-docker.log 2>&1 &
    fi
    for i in $(seq 1 45); do docker info >/dev/null 2>&1 && break; sleep 1; done
fi
test "$(docker info --format '{{.DockerRootDir}}')" = /var/lib/docker
test "$(stat -c %d /)" = "$(stat -c %d /var/lib/docker)"
if test -d /var/lib/containerd; then test "$(stat -c %d /)" = "$(stat -c %d /var/lib/containerd)"; fi
compose() { docker compose --env-file docker/compose.env --project-name ecg-private -f compose.yaml "$@"; }
image_id() { docker image inspect --format '{{.Id}}' ecg-research:phase7a </dev/null; }
verified=.runtime/docker/reports/verified-image.txt
mkdir -p .runtime/docker/reports
case "$1" in
httpscheck|httpsstart|httpsstatus|httpsstop|checkmail)
    . ./docker/https.sh
    ;;
benchmark)
    image=$(image_id)
    test -s "$verified" && test "$image" = "$(cat "$verified")" || { echo 'Run Verify for this image before Benchmark.' >&2; exit 1; }
    . ./docker/benchmark.sh
    ;;
build)
    compose config --quiet
    docker build --progress=plain -t ecg-research:phase7a .
    ;;
verify)
    image=$(image_id)
    export ECG_CHECK_PASSWORD="$(od -An -N24 -tx1 /dev/urandom | tr -d ' \n')"
    test "${#ECG_CHECK_PASSWORD}" = 48
    check() { docker compose --env-file docker/compose.env -p "ecg-check-$$" -f compose.yaml -f docker/check.yaml "$@"; }
    check config --quiet
    trap 'check down --volumes --remove-orphans' EXIT
    check up --wait --wait-timeout 90 db
    check run --rm -T web
    test "$image" = "$(image_id)"
    echo "$image" > "$verified"
    ;;
start)
    if test -n "$(compose ps -q web </dev/null)"; then echo 'Private web is already running.' >&2; exit 1; fi
    image=$(image_id)
    test -s "$verified" && test "$image" = "$(cat "$verified")" || { echo 'Run Verify for this image before Start.' >&2; exit 1; }
    compose -f docker/staging.yaml up --force-recreate --no-build -d web </dev/null
    test "$image" = "$(docker inspect --format '{{.Image}}' "$(compose ps -q web </dev/null)" </dev/null)"
    compose exec -T web python -m api.container_web --provision
    for i in $(seq 1 60); do
        state=$(docker inspect --format '{{.State.Status}}/{{.State.Health.Status}}' "$(compose ps -aq web)")
        case "$state" in
            running/healthy) break ;;
            running/starting) sleep 2 ;;
            *) echo "Web container state: $state" >&2; exit 1 ;;
        esac
    done
    test "$state" = running/healthy
    ;;
status) compose ps ;;
stop) compose down ;;
*) exit 2 ;;
esac
