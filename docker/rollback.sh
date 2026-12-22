#!/bin/sh
# Never operate on live Compose projects or retag either image.
set -eu
set -o pipefail
test "${WSL_DISTRO_NAME:-}" = ECG-Docker-D
case "$PWD" in /mnt/d/*) ;; *) exit 1 ;; esac
unset DOCKER_CONTEXT DOCKER_TLS_VERIFY DOCKER_CERT_PATH COMPOSE_FILE COMPOSE_PROFILES
export DOCKER_HOST=unix:///var/run/docker.sock DOCKER_CONFIG=/root/.docker
test "$(sh docker/health.sh httpsinspect | grep -c '"state": "healthy"')" = 1
reports=.runtime/docker/reports
current=$(cat "$reports/verified-image.txt")
previous=$(cat "$reports/before-7f/verified-image.txt")
test "$current" != "$previous"
test "$current" = "$(docker image inspect -f '{{.Id}}' ecg-research:phase7f)"
test "$previous" = "$(docker image inspect -f '{{.Id}}' ecg-research:rollback-7e)"
cmp "$reports/verified-https.txt" "$reports/phase7f-verified/verified-https.txt"
test "$(head -1 "$reports/before-7f/verified-https.txt")" = "$previous"
test "$(tail -n +2 "$reports/before-7f/verified-https.txt")" = "$(tail -n +2 "$reports/verified-https.txt")"
id="rollback-$(date -u +%Y%m%d-%H%M%S)-$(od -An -N6 -tx1 /dev/urandom | tr -d ' ')"
out="$reports/$id"
mkdir "$out"
export BENCH_CPU=1 BENCH_RAM=2048
export ECG_CHECK_PASSWORD="$(od -An -N24 -tx1 /dev/urandom | tr -d ' \n')"
test "${#ECG_CHECK_PASSWORD}" = 48
export ECG_DRILL_IMAGE=ecg-research:phase7f ECG_DRILL_STEP=current
stack() {
    docker compose --env-file docker/compose.env -p "$id" -f compose.yaml -f docker/benchmark.yaml \
        -f docker/https.yaml -f docker/https-check.yaml -f docker/rollback.yaml "$@"
}
stack config --quiet
test -z "$(stack ps -aq)"
cleanup() { stack down --volumes --remove-orphans; }
trap cleanup EXIT
stack up --no-build -d --wait --wait-timeout 90 db
db=$(stack ps -q db)
test "$(docker network inspect --format '{{.Internal}}' "${id}_test")" = true
test -z "$(docker port "$db")"
for step in current previous restored; do
    export ECG_DRILL_STEP="$step"
    if test "$step" = previous; then
        export ECG_DRILL_IMAGE=ecg-research:rollback-7e
        expected=$previous
    else
        export ECG_DRILL_IMAGE=ecg-research:phase7f
        expected=$current
    fi
    stack up --no-build --no-deps -d web edge
    web=$(stack ps -q web)
    test "$(docker inspect -f '{{.Image}}' "$web")" = "$expected"
    test "$db" = "$(stack ps -q db)"
    for service in web edge; do
        cid=$(stack ps -q "$service")
        test -z "$(docker port "$cid")"
        test "$(docker inspect -f '{{.HostConfig.NetworkMode}}' "$cid")" = "container:$db"
    done
    echo "$expected" > "$out/$step.image"
    stack run --no-deps --rm -T driver | sed -n 's/^RESULT //p' > "$out/$step.json"
    test -s "$out/$step.json"
    echo "$step passed on $expected"
    stack rm -sf edge web
done
cleanup
trap - EXIT
for kind in ps network volume; do
    if test "$kind" = ps; then
        test -z "$(docker ps -aq --filter "label=com.docker.compose.project=$id")"
    else
        test -z "$(docker "$kind" ls -q --filter "label=com.docker.compose.project=$id")"
    fi
done
test "$(docker image inspect -f '{{.Id}}' ecg-research:phase7a)" = "$current"
test "$(sh docker/health.sh httpsinspect | grep -c '"state": "healthy"')" = 1
echo "CLEAN $id"
