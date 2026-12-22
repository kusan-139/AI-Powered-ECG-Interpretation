#!/bin/sh
# Disposable Windows-to-Docker test. stdin carries the one-time test password.
set -eu
set -o pipefail
test "${WSL_DISTRO_NAME:-}" = ECG-Docker-D
case "$PWD" in /mnt/d/*) ;; *) exit 1 ;; esac
unset DOCKER_CONTEXT DOCKER_CERT_PATH DOCKER_TLS_VERIFY COMPOSE_FILE COMPOSE_PROFILES
export DOCKER_HOST=unix:///var/run/docker.sock DOCKER_CONFIG=/root/.docker
test "$(sh docker/health.sh httpsinspect | grep -c '"state": "healthy"')" = 1
image=$(cat .runtime/docker/reports/verified-image.txt)
id="timing-$(od -An -N8 -tx1 /dev/urandom | tr -d ' ')"
export BENCH_CPU=1 BENCH_RAM=2048
export ECG_CHECK_PASSWORD="$(od -An -N24 -tx1 /dev/urandom | tr -d ' \n')"
stack() {
    docker compose --env-file docker/compose.env -p "$id" -f compose.yaml -f docker/benchmark.yaml \
        -f docker/https.yaml -f docker/https-check.yaml -f docker/latency.yaml "$@"
}
read -r secret
test "${#secret}" = 48
test -z "$(stack ps -aq </dev/null)"
cleanup() { stack down --volumes --remove-orphans </dev/null; }
trap cleanup EXIT
stack up --no-build -d --wait --wait-timeout 90 db </dev/null
test "$(docker network inspect --format '{{.Driver}}' "${id}_test")" = bridge
binding=$(docker port "$(stack ps -q db </dev/null)")
test "$binding" = '8443/tcp -> 127.0.0.1:18443' || { echo 'Unexpected fixture port mapping' >&2; exit 1; }
stack up --no-build -d web edge </dev/null
web=$(stack ps -q web </dev/null)
test "$(docker inspect -f '{{.Image}}' "$web")" = "$image"
test "$(docker inspect -f '{{.HostConfig.NanoCpus}} {{.HostConfig.Memory}}' "$web")" = '1000000000 2147483648'
printf '%s\n' "$secret" | stack run --rm --no-deps -T driver
unset secret
echo READY
read -r end
test "$end" = DONE
test "$(docker inspect -f '{{.State.Health.Status}}' "$web")" = healthy
test "$(docker inspect -f '{{.State.OOMKilled}}' "$web")" = false
cleanup
trap - EXIT
test -z "$(stack ps -aq)"
test -z "$(docker volume ls -q --filter "label=com.docker.compose.project=$id")"
test -z "$(docker network ls -q --filter "label=com.docker.compose.project=$id")"
echo CLEAN
