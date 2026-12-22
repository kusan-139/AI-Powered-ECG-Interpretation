"""Validate isolated HTTP and kernel evidence and preserve a compact, shareable summary."""
from collections import Counter
import hashlib
import json
from math import ceil, isfinite
from pathlib import Path
import re
import sys

PROFILES = ("1-2048", "0.5-512", "0.1-512")
COUNTS = dict(first=8, warm=32, compare=2, ig=1, parallel2=6, parallel4=12, recovery=1)


def latency(values):
    if not values:
        return {}
    ordered = sorted(values)
    if any(not isfinite(v) or v <= 0 for v in values):
        raise ValueError("Invalid timing")
    return {f"p{q}_ms":ordered[ceil(q*len(values)/100)-1] for q in (50,95,100)}


def summarize(events):
    codes = Counter(str(e["status"]) for e in events)
    ok = [e["ms"] for e in events if e["status"] == 200]
    return {"count":len(events), "http":dict(codes), **latency(ok)}


def profile(folder):
    cpu, mib = map(float, folder.name.split("-"))
    status, killed, exitcode, nano, size, _ = (folder/"state.txt").read_text().split()
    if int(nano) != cpu*1e9 or int(size) != mib*2**20:
        raise ValueError("Docker resource mismatch")
    if killed == "true":
        return {"result":"OOM", "exit":int(exitcode)}
    if status != "running" or int((folder/"driver.exit").read_text()) != 0:
        raise ValueError("Driver or server failed")
    counters = {}
    for line in (folder/"counters.txt").read_text().splitlines():
        key, *values = line.split()
        if key == "cpu_max":
            if int(values[0])/int(values[1]) != cpu:
                raise ValueError("CPU quota mismatch")
            counters["cpu_quota"] = int(values[0])
        elif key == "rss_peak_kib":
            counters[key] = max(counters.get(key, 0), int(values[0]))
        elif key != "swap_max":
            counters[key] = int(values[0])
    if not counters["cpu_quota"] or counters["memory_max"] != int(size) or counters["oom_kill"] or counters["oom"]:
        raise ValueError("Memory check failed")
    rows = [json.loads(line) for line in (folder/"events.jsonl").read_text().splitlines()]
    by = {phase:[r for r in rows if r["phase"] == phase] for phase in COUNTS}
    if {k:len(v) for k,v in by.items()} != COUNTS or len(rows) != sum(COUNTS.values())+3:
        raise ValueError("Incomplete HTTP checks")
    if rows[0]["phase"] != "ready" or rows[1]["phase"] != "inputs" or rows[-1] != dict(phase="complete", quota=429, retry=True):
        raise ValueError("Missing readiness, identity or quota evidence")
    names = rows[1]["checkpoints"]
    if (len(names) != 8 or "mitbih" not in names or set(names) != set(rows[1]["files"])
            or not all(re.fullmatch("[a-f0-9]{64}", v) for v in [*names.values(), *rows[1]["files"].values()])
            or Counter(e["name"] for e in by["first"]) != Counter(list(names))
            or Counter(e["name"] for e in by["warm"]) != Counter({n:4 for n in names})):
        raise ValueError("Missing workflows")
    degraded = False
    for phase, events in by.items():
        for e in events:
            if e["status"] == 200:
                continue
            if phase == "parallel4" and e["status"] == 503 and e["error"] == "processing_busy":
                continue
            if (e["status"], e["error"]) in {(504,"processing_timeout"), (503,"processing_busy")}:
                degraded = True
                continue
            raise ValueError("Unexpected HTTP error in "+phase)
    if not any(e["status"]==200 for e in by["parallel4"]):
        degraded = True
    peak = round(counters["peak_bytes"]/2**20,2)
    rss = round(counters["rss_peak_kib"]/1024,2)
    result = "headroom" if max(peak,rss) <= mib*.8 and not counters["swap_peak"] else "constrained"
    if degraded:
        result = "degraded"
    return dict(result=result, ready_ms=rows[0]["ms"], cgroup_peak_mib=peak, rss_peak_mib=rss,
                swap_peak_bytes=counters["swap_peak"], cpu_seconds=round(counters["usage_usec"]/1e6,3),
                throttled_periods=counters["nr_throttled"], inputs=rows[1],
                phases={k:summarize(v) for k,v in by.items()},
                warm_by_model={n:summarize([r for r in by["warm"] if r["name"]==n]) for n in names})


def main(root):
    data = dict(version=1, run=root.name, image=(root/"image.txt").read_text().strip(),
                image_bytes=int((root/"image.bytes").read_text()), profiles={})
    if not re.fullmatch(r"sha256:[a-f0-9]{64}", data["image"]) or data["image_bytes"] <= 0:
        raise ValueError("Invalid image evidence")
    errors = []
    inputs = None
    for name in PROFILES:
        try:
            value = profile(root/name)
            if "inputs" in value:
                current = value.pop("inputs")
                if inputs is not None and inputs != current:
                    raise ValueError("Inputs differ between profiles")
                inputs = current
        except (ValueError, KeyError, IndexError, OSError) as exc:
            value = {"result":"incomplete"}
            errors.append(name)
            print(name, "invalid evidence:", type(exc).__name__)
        data["profiles"][name] = value
        print(name, value["result"], "ready ms",value.get("ready_ms"), "peak MiB",value.get("cgroup_peak_mib"),
              "warm",value.get("phases",{}).get("warm"))
    data["inputs"] = inputs
    data["sha256"] = {p.relative_to(root).as_posix():hashlib.sha256(p.read_bytes()).hexdigest()
                      for p in sorted(root.rglob("*")) if p.is_file() and p.name!="summary.json"}
    (root/"summary.json").write_text(json.dumps(data, indent=2)+"\n", encoding="utf-8")
    return int(bool(errors) or data["profiles"][PROFILES[0]]["result"] != "headroom")


if __name__ == "__main__":
    sys.exit(main(Path(sys.argv[1])))
