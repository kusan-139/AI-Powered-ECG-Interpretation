#!/bin/sh
# Observe the existing project only. Starting a stopped service is a separate Windows action.
set -eu
test "${WSL_DISTRO_NAME:-}" = ECG-Docker-D
case "$PWD" in /mnt/d/*) ;; *) exit 1 ;; esac
unset DOCKER_CONTEXT DOCKER_CERT_PATH DOCKER_TLS_VERIFY COMPOSE_FILE COMPOSE_PROFILES
export DOCKER_HOST=unix:///var/run/docker.sock DOCKER_CONFIG=/root/.docker
state() {
    test "$1" != healthy
    test "$action" = httpsinspect || exit 1
    printf '{"state":"%s"}\n' "$1"
    exit 0
}
action=$1
case "$action" in httpsinspect|httpsreport) ;; *) exit 1 ;; esac
stamp=.runtime/docker/reports/verified-https.txt
test -s "$stamp" || state unverified
image=$(cat .runtime/docker/reports/verified-image.txt)
test -n "$image" || state unverified
expected=$(
    echo "$image"
    sha256sum compose.yaml docker/https.yaml docker/https-check.yaml docker/staging.yaml docker/https_local.py \
        docker/localhost.nginx docker/https.sh docker/private.sh tests/docker_https.py
)
test "$(cat "$stamp")" = "$expected" || state unverified
root=$(docker info --format '{{.DockerRootDir}}' 2>/dev/null) || state offline
test "$root" = /var/lib/docker
test "$(stat -c %d /)" = "$(stat -c %d /var/lib/docker)"
if test -d /var/lib/containerd; then test "$(stat -c %d /)" = "$(stat -c %d /var/lib/containerd)"; fi
test "$image" = "$(docker image inspect --format '{{.Id}}' ecg-research:phase7a)" || state unverified
edge_image=$(awk '/image: nginx:/{print $2}' docker/https.yaml)
docker image inspect "$edge_image" >/dev/null 2>&1 || state unverified
# One consistent service list without loading three copies of the Compose plugin.
# Repeat the integrity checks independently on delivery, even during a restart.
services=$(docker ps --no-trunc --filter label=com.docker.compose.project=ecg-https --filter status=running \
    --format '{{.ID}} {{.Label "com.docker.compose.service"}}' </dev/null)
web= edge=
while read -r id service; do
    test -n "$id" || continue
    case "$service" in
        setup) state starting ;;
        web) test -z "$web" || state unverified; web=$id ;;
        edge) test -z "$edge" || state unverified; edge=$id ;;
        *) state unverified ;;
    esac
done <<EOF
$services
EOF
if test -z "$web$edge"; then state stopped; fi
if test -n "$web"; then
    details=$(docker inspect --format '{{.Image}} {{.State.Health.Status}}' "$web")
    test "${details% *}" = "$image" || state unverified
    health=${details##* }
    test "$(docker port "$web")" = '8443/tcp -> 127.0.0.1:8443' || state unverified
fi
if test -n "$edge"; then
    details=$(docker inspect --format '{{.Config.Image}} {{.HostConfig.NetworkMode}}' "$edge")
    test "${details% *}" = "$edge_image" || state unverified
    network=${details##* }
fi
if test -z "$web" || test -z "$edge"; then
    if test -n "$web" && test "$health" = starting; then
        state starting
    fi
    state partial
fi
test "$network" = "container:$web" || state unverified
case "$health" in
    healthy) ;;
    starting) state starting ;;
    *) state unhealthy ;;
esac
if test "$action" = httpsinspect; then
    docker exec "$web" python -c '
from pathlib import Path
from time import time
import json
from api.operations import summarize
root=Path("/run/ecg")
now=int(time())
counts,alerts=summarize(root,now)
print(json.dumps(dict(state="healthy",requests=counts,alerts=alerts,
    fresh=now-(root/"requests.jsonl").stat().st_mtime<300)))'
else
    docker exec -i -e ECG_EVENT_DIR=/run/ecg "$web" python -c '
import json, sys, time
from pathlib import Path
from api.monitor import summary
data=json.loads(sys.stdin.buffer.read(8192))
if not 0 <= time.time()-data["at"] < 120 or data["https"]["state"]!="healthy":
    raise SystemExit(41)
# Publish only operational values. Never copy the host logs or settings.
out={k:data[k] for k in ("at","utc","alerts","backup_checked")}
out["requests"]=data["https"]["requests"]
tmp=Path("/run/ecg/health.tmp")
tmp.write_text(json.dumps(out),encoding="ascii")
tmp.replace("/run/ecg/health.json")
if summary() != out:
    raise SystemExit(42)'
fi
