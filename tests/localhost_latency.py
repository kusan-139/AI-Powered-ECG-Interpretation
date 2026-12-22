"""Measure new connections from Windows with the normal resolver and pinned TLS."""
from datetime import datetime, timezone
import hashlib
import http.client
import json
from pathlib import Path
import ssl
import statistics
import sys
import time


ROOT = Path(__file__).resolve().parents[1]


def measure(path, count):
    ca = ROOT / ".runtime/staging/localhost.crt"
    rows = []
    for _ in range(count):
        context = ssl.create_default_context(cafile=str(ca))
        conn = http.client.HTTPSConnection("localhost", 8443, timeout=10, context=context)
        try:
            start = time.perf_counter()
            conn.connect()
            connected = time.perf_counter()
            peer = conn.sock.getpeername()[0]
            if peer not in ("::1", "127.0.0.1"):
                raise RuntimeError("Unexpected destination")
            conn.request("GET", path, headers={"Connection": "close"})
            response = conn.getresponse()
            body = response.read()
            end = time.perf_counter()
            if response.status != 200 or "no-store" not in response.getheader("Cache-Control", ""):
                raise RuntimeError("Unexpected response")
            if path == "/api/workflow":
                catalog = json.loads(body)
                if len(catalog) != 7 or not all(item["available"] for item in catalog):
                    raise RuntimeError("Incomplete workflow catalog")
            rows.append(dict(peer=peer, connect_ms=round(1000*(connected-start), 2),
                             total_ms=round(1000*(end-start), 2)))
        finally:
            conn.close()
        time.sleep(.2)
    return dict(rows=rows, median_ms=statistics.median(row["total_ms"] for row in rows),
                median_connect_ms=statistics.median(row["connect_ms"] for row in rows))


if __name__ == "__main__":
    if ROOT.drive.lower() != "d:" or sys.argv[1:] not in (["before"], ["after"]):
        raise SystemExit("Use the D-drive staging launcher")
    phase = sys.argv[1]
    reports = ROOT / ".runtime/docker/reports"
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S%fZ")
    results = {p: measure(p, 5) for p in ("/signin", "/api/workflow")}
    report = dict(utc=stamp, phase=phase, fresh=True, results=results,
                  image=(reports/"verified-image.txt").read_text().strip(),
                  cert=hashlib.sha256((ROOT/".runtime/staging/localhost.crt").read_bytes()).hexdigest())
    dest = reports / f"localhost-{phase}-{stamp}.json"
    with dest.open("x",encoding="ascii") as stream:
        json.dump(report,stream,indent=2)
    print(dest.name, json.dumps(results))
    if phase == "after" and any(row["peer"] != "::1" or row["connect_ms"] >= 500
                                for v in results.values() for row in v["rows"]):
        raise SystemExit("Expected IPv6 loopback TLS in under 500 ms on every new connection")
