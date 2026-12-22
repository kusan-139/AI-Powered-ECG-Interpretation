#!/bin/sh
set -eu
set -o pipefail
test "${WSL_DISTRO_NAME:-}" = ECG-Docker-D
case "$PWD" in /mnt/d/*) ;; *) exit 1;; esac
unset DOCKER_CONTEXT DOCKER_TLS_VERIFY DOCKER_CERT_PATH COMPOSE_FILE COMPOSE_PROFILES
export DOCKER_HOST=unix:///var/run/docker.sock DOCKER_CONFIG=/root/.docker
test "$(docker info --format '{{.DockerRootDir}}')" = /var/lib/docker
test "$(stat -c %d /)" = "$(stat -c %d /var/lib/docker)"
live() {
    docker compose --env-file docker/compose.env -p ecg-ngrok -f compose.yaml -f docker/staging.yaml \
        -f docker/https.yaml -f docker/ngrok.yaml -f docker/ngrok-live.yaml "$@"
}
case "$1" in
    stop) live down --volumes; exit ;;
    status) live ps -a; exit ;;
    check|connect|recover) ;;
    *) exit 1 ;;
esac
reports=.runtime/docker/reports
stamp="$reports/verified-ngrok.txt"
binary=.runtime/docker/ngrok
test "$(sha256sum "$binary/ngrok" | cut -d' ' -f1)" = 2a641baf1f443f922594912084b9153454356f4f2cd3351f064ffece425cfb19
image=$(docker image inspect --format '{{.Id}}' ecg-research:phase7a)
test "$image" = "$(cat "$reports/verified-image.txt")" || { echo "Run private Verify first."; exit 1; }
identity() {
    docker image inspect --format '{{.Id}}' ecg-research:phase7a
    sha256sum scripts/deployment/Invoke-EcgNgrok.ps1 compose.yaml docker/compose.env docker/benchmark.yaml docker/check.yaml docker/https.yaml \
        docker/https_local.py docker/staging.yaml docker/ngrok* tests/docker_ngrok.py tests/docker_smoke.py \
        vercel-link/index.html "$binary/ngrok"
}
expected=$(identity)
live config --format json </dev/null | docker run --rm -i --read-only --network none --cap-drop ALL \
    --security-opt no-new-privileges "$image" python -c 'import json, sys
s=json.load(sys.stdin)["services"]
assert set(s)=={"web","edge","agent","setup"}
assert not any(v.get("ports") or v.get("privileged") for v in s.values())
assert s["setup"]["network_mode"]=="none"
assert all(s[k]["network_mode"]=="service:web" for k in ("edge","agent"))
assert all(v["read_only"] and v["user"]=="10001:10001" for v in s.values())
print("Hosted configuration validated with no port mappings")'
if test "$1" = check; then
    id="ngrok-$(date -u +%Y%m%d-%H%M%S)-$$"
    out="$reports/$id"
    mkdir "$out"
    echo "Evidence: $out"
    export BENCH_CPU=1 BENCH_RAM=2048
    ECG_CHECK_PASSWORD=$(od -An -N24 -tx1 /dev/urandom | tr -d ' \n')
    test "${#ECG_CHECK_PASSWORD}" = 48
    export ECG_CHECK_PASSWORD
    check() {
        docker compose --env-file docker/compose.env -p "$id" -f compose.yaml -f docker/benchmark.yaml \
            -f docker/https.yaml -f docker/ngrok.yaml -f docker/ngrok-check.yaml "$@"
    }
    check config --quiet
    trap 'check down --volumes' EXIT
    check up --no-build -d --wait --wait-timeout 85 db
    check up --no-build -d web edge agent
    test "$(docker network inspect --format '{{.Internal}}' "${id}_test")" = true
    for cid in $(check ps -q); do test -z "$(docker port "$cid")"; done
    test "$(docker inspect --format '{{.Image}}' "$(check ps -q web)")" = "$image"
    check exec -T agent ngrok version | tee "$out/version.txt"
    if ! check run --no-deps --rm -T driver | tee "$out/check.log"; then
        check logs --tail=10 edge web agent
        exit 1
    fi
    check logs --no-log-prefix agent | tee -a "$out/check.log"
    check exec -T agent python -m ngrokbridge health
    test "$(docker inspect --format '{{.State.Health.Status}}' "$(check ps -q web)")" = healthy
    check exec -T web sh -c 'cat /sys/fs/cgroup/memory.events' > "$out/memory.txt"
    grep -q '^oom_kill 0$' "$out/memory.txt"
    check exec -T edge nginx -t
    # Rehearse the local probe used by Docker health checks during a gateway outage.
    check pause edge
    if check exec -T agent python -m ngrokbridge health >/dev/null 2>&1; then
        check unpause edge
        exit 1
    fi
    check unpause edge
    check exec -T agent python -m ngrokbridge health
    echo "Gateway outage detected and recovery verified" | tee -a "$out/check.log"
    check exec -T web python -c 'import json,pathlib
p=pathlib.Path("/run/events/requests.jsonl")
rows=[json.loads(s) for s in p.read_text().splitlines()]
assert rows and all(set(r)=={"endpoint","ms","at","status"} for r in rows)
assert not pathlib.Path("/run/webconf/settings.json").exists()
print("Redacted app events:",len(rows))' | tee -a "$out/check.log"
    test "$expected" = "$(identity)"
    printf '%s\n' "$expected" > "$out/identity.txt"
    cp "$out/identity.txt" "$stamp"
    echo "Offline ngrok passed: $out"
    exit
fi
test -s "$stamp" && test "$expected" = "$(cat "$stamp")" || { echo "Run Check for this ngrok first."; exit 1; }
healthy() {
    for service in agent web; do
        container=$(live ps -q "$service" </dev/null)
        test -n "$container" && test "$(docker inspect --format '{{.State.Health.Status}}' "$container" </dev/null)" = healthy || return 1
    done
    test -n "$(live ps --status running -q edge </dev/null)"
}
if test -n "$(live ps -aq </dev/null)"; then
    if test "$1" != recover; then echo "Stop the active ngrok project first."; exit 1; fi
    if healthy; then echo "ngrok healthy."; exit 0; fi
    live down --volumes </dev/null
fi
trap 'live down --volumes' EXIT
live up -d --no-build web edge agent </dev/null
for cid in $(live ps -q </dev/null); do test -z "$(docker port "$cid" </dev/null)"; done
test "$(docker inspect --format '{{.Image}}' "$(live ps -q web </dev/null)" </dev/null)" = "$image"
live run --no-deps --rm -T setup
for i in $(seq 1 55); do
    if healthy; then
        live exec -T edge nginx -t
        trap - EXIT
        echo "ngrok HTTPS challenge verified at the assigned hostname."
        exit 0
    fi
    test -n "$(live ps --status running -q agent)" || break
    sleep 2
done
echo "Agent not ready. Rolling back the ngrok project." >&2
exit 1
