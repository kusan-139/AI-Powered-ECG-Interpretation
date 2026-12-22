"""Only accept a complete, isolated image switch with unchanged review and model identities."""
import hashlib
import json
from pathlib import Path
import re
import sys
from datetime import datetime, timezone

ROOT = Path(__file__).resolve().parents[1]
STEPS = ("current", "previous", "restored")


def verify(rows, images, current, previous, checkpoints):
    if current == previous or images != [current, previous, current]:
        raise ValueError("Image sequence mismatch")
    if len(rows) != 3 or len(checkpoints) != 8:
        raise ValueError("Missing coverage")
    for step, row in zip(STEPS, rows):
        if row["step"] != step or row["synthetic"] is not True or row["checkpoints"] != checkpoints:
            raise ValueError("Incorrect step or stale checkpoint")
        if row["referrer_policy"] != ("no-referrer" if step == "previous" else "same-origin"):
            raise ValueError("Unexpected browser policy")
        if row["opaque_origin_status"] != 403:
            raise ValueError("Unexpected opaque origin handling")
        if not re.fullmatch("[0-9a-f]{64}", row["pending_sha256"]) or row["pending_sha256"] != rows[0]["pending_sha256"]:
            raise ValueError("Review changed")


def evidence(directory):
    base = ROOT / ".runtime/docker/reports"
    if directory.resolve().parent != base.resolve() or not re.fullmatch("rollback-[0-9]{8}-[0-9]{6}-[a-f0-9]{12}",directory.name):
        raise ValueError("Invalid evidence directory")
    if directory.is_symlink() or any((directory / (s+ext)).is_symlink() for s in STEPS for ext in (".json",".image")):
        raise ValueError("Unexpected rollback evidence link")
    rows = [json.loads((directory / (s+".json")).read_bytes()) for s in STEPS]
    images = [(directory / (s+".image")).read_text().strip() for s in STEPS]
    current = (base/"verified-image.txt").read_text().strip()
    previous = (base/"before-7f/verified-image.txt").read_text().strip()
    checkpoints = json.loads((ROOT/"runs/ptbxl/workflow-v1/lock-with-optional.json").read_bytes())
    lock = json.loads((ROOT/"runs/mitbih/benchmark-v1/fitted/lock.json").read_bytes())
    checkpoints["mitbih"] = lock["artifacts"]["42"]["checkpoint.pth"]
    verify(rows, images, current, previous, checkpoints)
    return dict(steps=list(STEPS), images=images,
                   checks=24, synthetic=True, review_unchanged=True, previous_browser_safe=False,
                   pending_sha256=rows[0]["pending_sha256"], checkpoints=checkpoints)


def main(directory):
    summary = dict(utc=datetime.now(timezone.utc).isoformat(), **evidence(directory))
    path = directory/"summary.json"
    with path.open("x",encoding="ascii") as out:
        json.dump(summary,out,indent=2)
    print("24 predictions verified. Pending review unchanged. Prior image unsuitable for browser sign-in.")
    print(path, hashlib.sha256(path.read_bytes()).hexdigest())


if __name__ == "__main__":
    main(Path(sys.argv[1]))
