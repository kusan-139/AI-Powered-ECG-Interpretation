# Sourced by private.sh after the D-drive and verified-image checks.
set -o pipefail
echo "$2" | grep -Eq '^capacity-[0-9]{8}-[0-9]{6}-[a-f0-9]{8}$'
out=.runtime/docker/reports/$2
mkdir "$out"
echo "$image" > "$out/image.txt"
docker image inspect --format '{{.Size}}' "$image" > "$out/image.bytes"
project="ecg-$2"
bench() { docker compose --env-file docker/compose.env -p "$project" -f compose.yaml -f docker/benchmark.yaml "$@"; }
cleanup() { bench down --volumes --remove-orphans; }
profile() {
    export BENCH_CPU=$1 BENCH_RAM=$2
    export ECG_CHECK_PASSWORD="$(od -An -N24 -tx1 /dev/urandom | tr -d ' \n')"
    test "${#ECG_CHECK_PASSWORD}" = 48
    dir="$out/$1-$2"
    mkdir "$dir"
    echo "Testing $1 CPU / $2 MiB"
    bench config --quiet
    trap cleanup EXIT
    bench up -d --no-build --wait --wait-timeout 75 db
    bench up -d --no-build web
    cid=$(bench ps -q web)
    test "$image" = "$(docker inspect --format '{{.Image}}' "$cid")"
    test -z "$(docker port "$cid")"
    test "$(docker network inspect --format '{{.Internal}}' "${project}_test")" = true
    # Only the first line goes to the temporary settings provisioner. No credentials in the report.
    rc=0
    bench run --rm --no-deps -T driver | (
        IFS= read -r settings || exit 1
        printf '%s\n' "$settings" | bench exec -T web python -m api.container_web --provision || exit 1
        unset settings
        cat > "$dir/events.jsonl"
    ) || rc=$?
    docker inspect --format '{{.State.Status}} {{.State.OOMKilled}} {{.State.ExitCode}} {{.HostConfig.NanoCpus}} {{.HostConfig.Memory}} {{.HostConfig.MemorySwap}}' "$cid" > "$dir/state.txt"
    if test "$(docker inspect --format '{{.State.Running}}' "$cid")" = true; then
        bench exec -T web sh -c '
          set -eu
          cd /sys/fs/cgroup
          echo memory_max $(cat memory.max)
          echo swap_max $(cat memory.swap.max)
          echo swap_peak $(cat memory.swap.peak)
          echo cpu_max $(cat cpu.max)
          echo peak_bytes $(cat memory.peak)
          cat memory.events cpu.stat
          awk "/^VmHWM:/{print \"rss_peak_kib\", \$2}" /proc/[0-9]*/status
        ' > "$dir/counters.txt"
    fi
    echo "$rc" > "$dir/driver.exit"
    cleanup
    trap - EXIT
}
profile 1 2048
profile 0.5 512
profile 0.1 512
test "$image" = "$(image_id)"
echo "Evidence: $out"
