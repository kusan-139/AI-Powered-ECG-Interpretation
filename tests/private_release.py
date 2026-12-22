"""Read-only verification of this private Windows release. Never publishes or rolls back."""
import argparse
import json
from datetime import datetime, timezone
from pathlib import Path
import re
import shutil
from time import sleep, time

from api.monitor import backup_ok
from src.utils.provenance import digest_file, digest_json

PRIVATE = Path(".runtime/staging")
REPORTS = Path(".runtime/docker/reports")
REHEARSAL = "044675d735dd7d758053005d4a2e785545629daf6760cad10171af54ee2cb309"


def require(condition, check):
    if not condition:
        raise ValueError(check)


def read(path):
    return json.loads(path.read_bytes())


def check_history(data, image, identity, baselines):
    require(data["version"] == 2 and data["synthetic"] is True and data["web_image"] == image
            and data["https_identity"] == identity, "rollback evidence is for a different release")
    jobs = data["jobs"]
    require(set(jobs) == set(baselines) and len(jobs) == 7, "rollback coverage")
    for key, expected in baselines.items():
        job = jobs[key]
        require(job["baseline"] == expected and job["promoted_in_fixture"] is True
                and job["rollback"] is True, "rollback evidence mismatch")
    require(len({j["artifact"] for j in jobs.values()}) == len(jobs), "duplicate fixture artifacts")


def rollback():
    from api.batches import CONFIGS, baseline_hash
    from src.study.retrain import ROOT, key
    from api.project_benchmarks import read_benchmark

    evidence = REPORTS / "gpu-0ea02a02811465f5.json"
    require(digest_file(evidence) == REHEARSAL, "unrecognized GPU rehearsal")
    baselines = {}
    for name, (dataset, rate, arch) in CONFIGS.items():
        if dataset == "mitbih":
            checkpoint = Path("runs/mitbih/benchmark-v1/fitted/seed-42/checkpoint.pth")
            require(read_benchmark(dataset), "MIT-BIH benchmark")
        else:
            checkpoint = ROOT / key(arch, rate, "waveform", 42) / "checkpoint.pth"
        baselines[name] = digest_file(checkpoint)
        require(baselines[name] == baseline_hash(name), "baseline lock mismatch")
    image = (REPORTS / "verified-image.txt").read_text().strip()
    identity = digest_file(REPORTS / "verified-https.txt")
    check_history(read(evidence), image, identity, baselines)
    return dict(image=image, https_identity=identity, rehearsal_sha256=REHEARSAL,
                synthetic_history=True, baselines=baselines)


def serving():
    import requests
    from api.study import workflow_report
    from src.study.workflow import selections, select
    from docker.https_local import probe, ORIGIN

    probe()
    models = {}
    with requests.Session() as client:
        client.trust_env = False
        client.verify = str(PRIVATE / "localhost.crt")
        for origin in (ORIGIN, "http://127.0.0.1:8091"):
            page = client.get(origin + "/signin", timeout=10, allow_redirects=False)
            require(page.status_code == 200 and page.headers.get("Referrer-Policy") == "same-origin",
                    "stale form response policy")
            client.cookies.clear()

        def fetch(suffix):
            response = client.get(ORIGIN + "/api/workflow" + suffix, timeout=12, allow_redirects=False)
            require(response.status_code == 200, "workflow endpoint unavailable")
            return response.json()

        specs = selections(optional=True)
        expected = [dict(**s.descriptor(), name=s.name, available=True,
                         default=s == select(s.architecture, s.rate)) for s in specs]
        require(fetch("") == expected, "unexpected HTTPS workflow catalog")
        for spec in specs:
            report = workflow_report(spec)
            require(digest_json(report) == digest_json(fetch("/" + spec.name)), "HTTPS report drift")
            models[spec.name] = dict(checkpoint=report["checkpoint"], report=digest_json(report))
    return models


def validate_browser(data, lock, sources):
    require(data["synthetic"] is True and data["page_errors"] == 0
            and data["checkpoints"] == lock and len(lock) == 7
            and sorted(data["models"]) == sorted(lock)
            and data["sources"] == sources, "browser evidence mismatch")
    required = {"signin pending", "signin patient", "patient help", "signin researcher",
                "signin owner", "waveform attribution", "save comparison review",
                "mitbih 360 beat", "adjudication reflected in researcher history"}
    require(required.issubset(data["steps"]), "incomplete browser coverage")


def browser():
    paths = sorted(REPORTS.glob("browser-*.json"))
    require(paths and not paths[-1].is_symlink(), "run the private browser rehearsal")
    path = paths[-1]
    data = read(path)
    sources = {name: digest_file(Path(name)) for name in
               ("api/policy.py", "tests/browser/check.cjs", "tests/private_browser.py",
                "tests/browser/package-lock.json")}
    validate_browser(data, read(Path("runs/ptbxl/workflow-v1/lock-with-optional.json")), sources)
    return dict(sha256=digest_file(path), synthetic=True, checked_utc=data["checked_utc"], edge=data["edge"])


def recovery(restore):
    folder = PRIVATE / "backups"
    status = read(folder / "last-verified.json")
    require(backup_ok(folder, time()), "backup status")
    path = folder / status["file"]
    require(digest_file(path) == status["sha256"], "backup changed")
    if restore:
        from tests.staging_restore import drill
        require(shutil.disk_usage(PRIVATE).free >= 1024**3, "insufficient restore space")
        drill(path)
    return dict(archive_sha256=status["sha256"], completed=status["completed"], local_drill=restore)


def health(data, now, alerts):
    require(0 <= now - data["at"] <= 420 and data["backup_checked"] is True
            and data["native"] in ("present", "started") and data["https"]["state"] == "healthy"
            and not set(data["alerts"]) - {"disk"}, "stale or failed health check")
    require(alerts["at"] == data["at"] and alerts["pending"] is False
            and set(alerts["active"]) == set(data["alerts"]), "check local alert delivery")
    return dict(at=data["at"], disk_warning="disk" in data["alerts"])


def current_health():
    # A scheduled check publishes health, the HTTPS summary, then local alerts.
    # Never accept two different polling intervals as one completed observation.
    for attempt in range(31):
        data = read(PRIVATE / "health.json")
        alerts = read(PRIVATE / "alerts.json")
        if (alerts["at"] == data["at"] and alerts["pending"] is False) or attempt == 30:
            return health(data, time(), alerts)
        sleep(1)


def image_switch():
    from tests.check_rollback import evidence
    directory = REPORTS / "rollback-20261219-154946-0fc5e0f2e32b"
    path = directory / "summary.json"
    expected = "869855e2a7ecfc8e06e70321e51dd7120e7c8458bb2448d86c29f5c410e1868a"
    require(not path.is_symlink() and digest_file(path) == expected, "unrecognized rollback summary")
    history = read(path)
    history.pop("utc")
    require(history == evidence(directory), "rollback stages no longer match the verified summary")
    require(digest_file(REPORTS / "before-7f/verified-https.txt") ==
            "f209b4e7bcdfcb9f7bb3d673639ca04e8c7752df130ca60d4d7dcc286f949060",
            "retained HTTPS configuration changed")
    return dict(summary_sha256=expected, images=history["images"], checks=history["checks"],
                previous_browser_safe=False, synthetic=True)


def stable_polls(restart, journal, now, latest):
    boot = restart["boot"]
    require(restart["mode"] == "afterboot" and restart["serviceChecksPassed"] is True
            and restart["ready"] is True and restart["reserveBlocked"] is False
            and 0 < boot <= restart["at"] <= now <= restart["at"] + 420, "stale restart evidence")
    require(journal["version"] == 2 and journal["boot"] == boot and 2 <= len(journal["samples"]) <= 24,
            "need two scheduled observations from this boot")
    resume = restart["resume"]
    require(type(restart["bootRecord"]) is int and restart["bootRecord"] > 0
            and journal["record"] == restart["bootRecord"] and type(resume) is int
            and (resume == 0 or boot <= resume <= restart["at"]) and journal["resume"] == resume,
            "startup or resume evidence changed")
    a, b = journal["samples"][-2:]
    since = journal["stableSince"]
    require(type(since) is int and max(boot, resume) <= since <= a["started"],
            "need two healthy scheduled checks after the last resume or interruption")
    gap = journal["lastGap"]
    require(type(journal["gapCount"]) is int and journal["gapCount"] >= 0, "invalid gap count")
    if journal["gapCount"]:
        require(isinstance(gap, dict) and boot <= gap["previous"] < gap["next"] <= since
                and gap["next"] - gap["previous"] == gap["seconds"] > 420, "invalid monitoring gap")
    else:
        require(gap is None, "unexpected monitoring gap")
    for sample in (a, b):
        require(sample["ok"] is True and boot <= sample["started"] <= sample["at"] <= now
                and sample["at"] - sample["started"] <= 120, "failed scheduled check")
    require(b["at"] == latest and 0 <= now - latest <= 420
            and 240 <= b["started"] - a["started"] <= 360
            and b["httpsRestored"] is False and b["nativeStarted"] is False, "unstable recovery")
    require(any(restart["health"]["at"] == sample["at"] and
                restart["tasks"]["health"]["started"] == sample["started"] for sample in (a,b)),
            "task evidence not from the same poll")
    require(boot <= journal["first"]["started"] <= a["started"] and
            type(journal["firstStableAt"]) is int and
            journal["first"]["started"] < journal["firstStableAt"] <= latest, "inconsistent boot history")
    return dict(boot=boot, boot_record=journal["record"], resume=resume, stable_since=since,
                gaps=journal["gapCount"], last_gap=gap, starts=[a["started"], b["started"]], last=latest,
                first_observed=journal["first"]["started"], first_stable=journal["firstStableAt"])


def completed_journal(path, latest):
    # The task commits alert state before updating the journal under health.lock.
    for attempt in range(16):
        require(not path.is_symlink() and path.stat().st_size <= 65536, "invalid journal")
        data = read(path)
        if data["samples"] and data["samples"][-1]["at"] >= latest:
            return data
        if attempt < 15:
            sleep(1)
    raise ValueError("scheduled journal did not reach the latest health observation")


def completed_timings(path, samples):
    """Require matching finished runs, including work after the health report."""
    require(not path.is_symlink() and path.stat().st_size <= 131072, "invalid timing file")
    history = read(path)
    require(history["version"] == 1 and 2 <= len(history["runs"]) <= 48, "invalid timing history")
    runs = [row for row in history["runs"] if row["scheduled"] is True][-2:]
    require(len(runs) == len(samples) == 2, "missing scheduled timings")
    evidence = []
    for row, sample in zip(runs, samples):
        durations = row["durationsMs"]
        required = {"startup", "launch", "native", "inspect", "monitor", "dashboard", "alerts", "journal"}
        expected = "alert" if sample["diskWarning"] else "healthy"
        require(row["result"] == expected and row["timeout"] is None
                and row["stage"] in ("journal", "notification")
                and required <= durations.keys() <= required | {"recovery", "tls", "notification"}
                and ("tls" in durations or "recovery" in durations)
                and all(type(n) is int and n >= 0 for n in durations.values())
                and sum(durations.values()) == row["elapsedMs"] and 0 < row["elapsedMs"] < 120000
                and abs(row["at"] - durations["startup"]/1000 - sample["started"]) <= 10
                and sample["started"] <= row["at"] <= sample["at"], "incomplete scheduled timing")
        evidence.append(dict(started=sample["started"], elapsed_ms=row["elapsedMs"], stages_ms=durations))
    return evidence


def continuity(filename, latest):
    require(re.fullmatch(r"afterboot-[0-9]{8}T[0-9]{9}Z\.json", filename), "invalid restart filename")
    path = PRIVATE / filename
    require(not path.is_symlink(), "unexpected restart link")
    restart = read(path)
    require(type(restart["boot"]) is int, "invalid boot")
    journal = PRIVATE / f"continuity-v2-{restart['boot']}.json"
    observations = completed_journal(journal, latest)
    result = stable_polls(restart, observations, time(), latest)
    result["timings"] = completed_timings(PRIVATE / "monitor-timing.json", observations["samples"][-2:])
    return dict(**result, restart=filename, restart_sha256=digest_file(path))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--restore", action="store_true")
    parser.add_argument("--continuity", metavar="AFTERBOOT_REPORT")
    args = parser.parse_args()
    require(Path.cwd().drive.lower() == "d:", "use D")
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S%fZ")
    result = dict(version=1, public_authorized=False, failed=[])
    from tests.release_scan import scan
    checks = dict(sources=lambda: require(not scan(), "source scan"), rollback=rollback, serving=serving, browser=browser,
                  backup=lambda: recovery(args.restore),
                  health=current_health)
    if args.continuity:
        checks.update(image_switch=image_switch,
                      continuity=lambda: continuity(args.continuity, result["health"]["at"]))
    for name, run in checks.items():
        try:
            result[name] = run() or True
            print(name, "passed", flush=True)
        except Exception as exc:
            result["failed"].append(name)
            print(name, "failed", type(exc).__name__, flush=True)
    result["free_bytes"] = shutil.disk_usage(PRIVATE).free
    result["warnings"] = ["disk"] if result["free_bytes"] < 5*1024**3 else []
    if args.continuity and result["free_bytes"] < 1536*1024**2:
        result["failed"].append("disk_reserve")
        print("Continuity requires at least 1.5 GiB available on D.")
    result["checked_at"] = datetime.now(timezone.utc).isoformat()
    path = PRIVATE / ("release-" + stamp + ".json")
    with path.open("x", encoding="ascii") as stream:
        json.dump(result, stream, indent=2)
    print(path, digest_file(path), "warnings", result["warnings"])
    return int(bool(result["failed"]))


if __name__ == "__main__":
    raise SystemExit(main())
