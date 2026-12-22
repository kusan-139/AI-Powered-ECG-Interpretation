# Sourced after D-drive, distro, filesystem and local engine validation.
set -o pipefail
live() {
    docker compose --env-file docker/compose.env -p ecg-https -f compose.yaml -f docker/staging.yaml -f docker/https.yaml "$@"
}
case "$1" in
    httpsstop) live down --volumes; exit ;;
    httpsstatus) live ps -a; exit ;;
esac
image=$(image_id)
test -s "$verified" && test "$image" = "$(cat "$verified")" || { echo 'Run Verify before this step.' >&2; exit 1; }
if test "$1" = checkmail; then
    docker run -i --rm --user 10001:10001 --read-only --cap-drop ALL --security-opt no-new-privileges \
        -v "$PWD/docker/https_local.py:/app/https_local.py:ro" "$image" python -m https_local mail
    exit
fi
edge_image=$(awk '/image: nginx:/{print $2}' docker/https.yaml)
docker image inspect "$edge_image" >/dev/null 2>&1 || docker pull "$edge_image" </dev/null
identity() {
    echo "$image"
    sha256sum compose.yaml docker/https.yaml docker/https-check.yaml docker/staging.yaml docker/https_local.py \
        docker/localhost.nginx docker/https.sh docker/private.sh tests/docker_https.py
}
stamp=.runtime/docker/reports/verified-https.txt
expected=$(identity)
if test "$1" = httpscheck; then
    export BENCH_CPU=1 BENCH_RAM=2048
    export ECG_CHECK_PASSWORD="$(od -An -N24 -tx1 /dev/urandom | tr -d ' \n')"
    id="tls-$(date -u +%Y%m%d-%H%M%S)-$$"
    out=.runtime/docker/reports/$id
    mkdir "$out"
    echo "$image" > "$out/image.txt"
    echo "$edge_image" > "$out/edge.txt"
    teststack() {
        docker compose --env-file docker/compose.env -p "$id" -f compose.yaml -f docker/benchmark.yaml \
            -f docker/https.yaml -f docker/https-check.yaml "$@"
    }
    teststack config --quiet
    trap 'teststack down --volumes --remove-orphans' EXIT
    teststack up --no-build -d --wait --wait-timeout 75 db
    teststack up --no-build -d web edge
    cid=$(teststack ps -q web)
    test "$image" = "$(docker inspect --format '{{.Image}}' "$cid")"
    test "$(docker network inspect --format '{{.Internal}}' "${id}_test")" = true
    for container in $(teststack ps -q); do test -z "$(docker port "$container")"; done
    docker inspect --format '{{.HostConfig.NanoCpus}} {{.HostConfig.Memory}}' "$cid" > "$out/limits.txt"
    test "$(cat "$out/limits.txt")" = '1000000000 2147483648'
    if ! teststack run --no-deps --rm -T driver | tee "$out/check.log" | grep -v '^RESULT '; then
        teststack ps -a
        teststack logs --tail=8 edge web
        exit 1
    fi
    sed -n 's/^RESULT //p' "$out/check.log" > "$out/results.json"
    test -s "$out/results.json"
    teststack exec -T web python -c 'import json,pathlib
p=pathlib.Path("/run/ecg/requests.jsonl")
rows=[json.loads(s) for s in p.read_text().splitlines()]
assert len(rows)>=120 and all(set(r)=={"endpoint","ms","at","status"} for r in rows)
assert not pathlib.Path("/run/webconf/settings.json").exists()
print("Redacted events",len(rows))'
    teststack exec -T web sh -c 'cd /sys/fs/cgroup; cat memory.peak memory.swap.peak memory.events' > "$out/memory.txt"
    grep -q '^oom_kill 0$' "$out/memory.txt"
    test "$(docker inspect --format '{{.State.Health.Status}}' "$cid")" = healthy
    test "$expected" = "$(identity)"
    test "$image" = "$(image_id)"
    echo "$expected" > "$out/identity.txt"
    cp "$out/identity.txt" "$stamp"
    echo "HTTPS checks passed: $out"
    exit
fi
test "$1" = httpsstart
test -s "$stamp" && test "$expected" = "$(cat "$stamp")" || { echo 'Run HttpsCheck for this image and configuration first.' >&2; exit 1; }
live config --quiet </dev/null
test -z "$(live ps -q </dev/null)" || { echo 'HTTPS is already running.' >&2; exit 1; }
trap 'live down --volumes' EXIT
live up -d --no-build --force-recreate web edge </dev/null
cid=$(live ps -q web </dev/null)
test "$image" = "$(docker inspect --format '{{.Image}}' "$cid")"
test "$(docker port "$cid" 8443/tcp)" = '127.0.0.1:8443'
test "$(image_id)" = "$image"
live run -T --rm --no-deps setup
for i in $(seq 1 60); do
    if test "$(docker inspect --format '{{.State.Health.Status}}' "$cid")" = healthy; then
        live exec -T edge nginx -t
        trap - EXIT
        live ps
        exit
    fi
    sleep 2
done
exit 1
