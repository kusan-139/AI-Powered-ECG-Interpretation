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
    docker compose --env-file docker/compose.env -p ecg-gateway -f compose.yaml -f docker/staging.yaml \
        -f docker/https.yaml -f docker/gateway.yaml -f docker/gateway-live.yaml "$@"
}
case "$1" in
    stop) live down --volumes; exit ;;
    status) live ps -a; exit ;;
    check|connect) ;;
    *) exit 1 ;;
esac
reports=.runtime/docker/reports
stamp="$reports/verified-gateway.txt"
binary=.runtime/docker/cloudflared
test "$(sha256sum "$binary/cloudflared-2026.12.2" | cut -d' ' -f1)" = 758796d8fdea3c095a6899865e50a7a80b99d12d63a6e0e881ac14dcb1da51c2
test "$(sha256sum "$binary/pyjwt.whl" | cut -d' ' -f1)" = 42d59d631f7768a1028a64c7ff581a9bf7519804daf91fc5b6c56e30eec5e193
image=$(docker image inspect --format '{{.Id}}' ecg-research:phase7a)
test "$image" = "$(cat "$reports/verified-image.txt")" || { echo "Run private Verify first."; exit 1; }
identity() {
    docker image inspect --format '{{.Id}}' ecg-research:phase7a
    sha256sum scripts/deployment/Invoke-EcgGateway.ps1 compose.yaml docker/compose.env docker/benchmark.yaml docker/check.yaml docker/https.yaml \
        docker/https_local.py docker/staging.yaml docker/gateway* tests/docker_gateway.py tests/docker_smoke.py \
        "$binary/cloudflared-2026.12.2" "$binary/pyjwt.whl"
}
expected=$(identity)
live config --format json </dev/null | docker run --rm -i --read-only --network none --cap-drop ALL \
    --security-opt no-new-privileges "$image" python -c 'import json, sys
s=json.load(sys.stdin)["services"]
assert set(s)=={"web","edge","connector","setup"}
assert not any(v.get("ports") or v.get("privileged") for v in s.values())
assert s["setup"]["network_mode"]=="none"
assert all(s[k]["network_mode"]=="service:web" for k in ("edge","connector"))
assert all(v["read_only"] and v["user"]=="10001:10001" for v in s.values())
print("Hosted configuration validated with no port mappings")'
if test "$1" = check; then
    id="gateway-$(date -u +%Y%m%d-%H%M%S)-$$"
    out="$reports/$id"
    mkdir "$out"
    echo "Evidence: $out"
    export BENCH_CPU=1 BENCH_RAM=2048
    ECG_CHECK_PASSWORD=$(od -An -N24 -tx1 /dev/urandom | tr -d ' \n')
    test "${#ECG_CHECK_PASSWORD}" = 48
    export ECG_CHECK_PASSWORD
    check() {
        docker compose --env-file docker/compose.env -p "$id" -f compose.yaml -f docker/benchmark.yaml \
            -f docker/https.yaml -f docker/gateway.yaml -f docker/gateway-check.yaml "$@"
    }
    check config --quiet
    trap 'check down --volumes' EXIT
    check up --no-build -d --wait --wait-timeout 85 db
    check up --no-build -d web edge connector
    test "$(docker network inspect --format '{{.Internal}}' "${id}_test")" = true
    for cid in $(check ps -q); do test -z "$(docker port "$cid")"; done
    test "$(docker inspect --format '{{.Image}}' "$(check ps -q web)")" = "$image"
    check exec -T connector cloudflared --version | tee "$out/version.txt"
    if ! check run --no-deps --rm -T driver | tee "$out/check.log"; then
        check logs --tail=10 edge web connector
        exit 1
    fi
    check logs --no-log-prefix connector | tee -a "$out/check.log"
    check exec -T connector test -f /tmp/validated
    test "$(docker inspect --format '{{.State.Health.Status}}' "$(check ps -q web)")" = healthy
    check exec -T web sh -c 'cat /sys/fs/cgroup/memory.events' > "$out/memory.txt"
    grep -q '^oom_kill 0$' "$out/memory.txt"
    check exec -T edge nginx -t
    check exec -T web python -c 'import json,pathlib
p=pathlib.Path("/run/events/requests.jsonl")
rows=[json.loads(s) for s in p.read_text().splitlines()]
assert rows and all(set(r)=={"endpoint","ms","at","status"} for r in rows)
assert not pathlib.Path("/run/webconf/settings.json").exists()
print("Redacted app events:",len(rows))' | tee -a "$out/check.log"
    test "$expected" = "$(identity)"
    printf '%s\n' "$expected" > "$out/identity.txt"
    cp "$out/identity.txt" "$stamp"
    echo "Offline gateway passed: $out"
    exit
fi
test -s "$stamp" && test "$expected" = "$(cat "$stamp")" || { echo "Run Check for this gateway first."; exit 1; }
test -z "$(live ps -aq </dev/null)" || { echo "Gateway project already exists."; exit 1; }
trap 'live down --volumes' EXIT
live up -d --no-build web edge connector </dev/null
for cid in $(live ps -q </dev/null); do test -z "$(docker port "$cid" </dev/null)"; done
test "$(docker inspect --format '{{.Image}}' "$(live ps -q web </dev/null)" </dev/null)" = "$image"
live run --no-deps --rm -T setup
for i in $(seq 1 75); do
    if live exec -T connector python -c 'import requests; exit(requests.get("http://127.0.0.1:2041/ready",timeout=2).status_code!=200)' >/dev/null 2>&1; then
        live exec -T edge nginx -t
        trap - EXIT
        echo "Connector registered. Verify external Access denial and authenticated application traffic separately."
        exit 0
    fi
    sleep 2
done
echo "Tunnel did not become ready. Rolling back the gateway only." >&2
exit 1
