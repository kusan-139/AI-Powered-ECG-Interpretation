"""Restore pinned public ECG datasets using Python 3.10+ and Git. No credentials."""
import argparse
from contextlib import contextmanager
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile
from urllib.request import Request, urlopen

ROOT = Path(__file__).resolve().parents[1]
REPO = "https://github.com/kusan-139/Automated-ECG-interpretation-using-AI-"
SUMS = {
    "mitbih": "b61158a96d5f2ca80edfb354a9a66a6324836c390a84e1966dcee2b907d6be43",
    "ptbxl": "b7224b92b341511ec3ceb13dc6652079b2c36a06504bcb49506f157f51dc695d",
}


def require(test, message):
    if not test:
        raise ValueError(message)


def digest(path):
    h = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def plan():
    config = json.loads((ROOT / "data/batches.json").read_bytes())
    require(config["version"] == 1 and len(config["raw"]) == 14, "Unexpected dataset version")
    groups = [{} for _ in range(14)]
    for study, expected in SUMS.items():
        prefix = "data/" + study + "/"
        name = prefix + "SHA256SUMS.txt"
        require(digest(ROOT / name) == expected, "Restore the original " + name + " from main")
        groups[0][name] = expected
        for line in (ROOT / name).read_text(encoding="ascii").splitlines():
            sha, path = line.split()
            index = 0
            if path.startswith("records"):
                block = int(path.split("/")[1]) // 1000
                index = 1 + block // 11 if path.startswith("records100/") else 3 + block // 2
            groups[index][prefix + path] = sha
    result = []
    for i, (batch, files) in enumerate(zip(config["raw"], groups), 1):
        require(batch["tag"] == f"ecg-data-v1-{i:02d}" and batch["files"] == len(files),
                "Invalid batch metadata")
        result.append((batch, files))
    derived = config["derived"]
    require(derived["tag"] == "ecg-derived-v1" and len(derived["files"]) == 51, "Missing derivatives")
    result.append((derived, {item["path"]: item["sha256"] for item in derived["files"]}))
    return result


def destination(rel):
    parts = rel.split("/")
    require(parts[0] in ("data", "prepared") and all(
        re.fullmatch(r"[a-zA-Z0-9_.+-]+", p) and p not in (".", "..", ".git") for p in parts
    ), "Unexpected path in manifest")
    path = ROOT / rel
    require(path.resolve() == path and not path.is_symlink(), "Unexpected link at " + rel)
    return path


def install(path, source, size, sha):
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(dir=path.parent, prefix=".partial-", delete=False) as out:
        tmp = Path(out.name)
        h = hashlib.sha256()
        try:
            while size:
                chunk = source.read(min(size, 1024 * 1024))
                require(chunk, "Truncated download for " + path.name)
                out.write(chunk)
                h.update(chunk)
                size -= len(chunk)
            require(h.hexdigest() == sha, "Checksum mismatch for " + path.name)
            out.close()
            if os.name == "nt":
                tmp.rename(path)  # Windows rename fails if the destination appeared.
            else:
                os.link(tmp, path)
        finally:
            out.close()
            tmp.unlink(missing_ok=True)


@contextmanager
def fetch(batch):
    tag, oid = batch["tag"], batch["commit"]
    require(re.fullmatch("[a-f0-9]{40}", oid), "Invalid commit ID")
    with tempfile.TemporaryDirectory(dir=ROOT / "data", prefix=".partial-") as temp:
        env = {k: v for k, v in os.environ.items() if not k.upper().startswith("GIT_")}
        env.update(GIT_TERMINAL_PROMPT="0", TMP=temp, TEMP=temp, TMPDIR=temp)
        git = ["git", "-c", "credential.helper=", "-c", "gc.auto=0", "--git-dir=" + temp]
        subprocess.run(git + ["init", "--bare", "-q"], env=env, check=True)
        subprocess.run(git + ["fetch", "-q", "--depth=1", "--no-tags", REPO + ".git",
                              "refs/tags/" + tag], env=env, check=True)
        actual = subprocess.check_output(git + ["rev-parse", "FETCH_HEAD"], env=env).decode().strip()
        require(actual == oid, "Git tag changed: " + tag)
        yield git, env


def git_files(batch, missing):
    with fetch(batch) as (git, env):
        tree = subprocess.check_output(git + ["ls-tree", "-rz", batch["commit"]], env=env)
        objects = {}
        for entry in tree.rstrip(b"\0").split(b"\0"):
            meta, name = entry.decode("ascii").split("\t")
            mode, kind, oid = meta.split()
            require(mode == "100644" and kind == "blob", "Unsupported Git entry")
            objects[name] = oid
        require(missing.keys() <= objects.keys(), "Incomplete batch")
        with subprocess.Popen(git + ["cat-file", "--batch"], env=env, stdin=subprocess.PIPE,
                              stdout=subprocess.PIPE) as process:
            try:
                for rel, (path, sha) in missing.items():
                    oid = objects[rel]
                    process.stdin.write((oid + "\n").encode())
                    process.stdin.flush()
                    key, kind, size = process.stdout.readline().decode().split()
                    require(key == oid and kind == "blob", "Invalid object")
                    install(path, process.stdout, int(size), sha)
                    require(process.stdout.read(1) == b"\n", "Invalid Git output")
                process.stdin.close()
                require(process.wait() == 0, "Git read failed")
            except BaseException:
                process.kill()
                raise


def restore(batch, files, verify_only):
    print(f"{batch['tag']}  {len(files):,} files", flush=True)
    missing = {}
    for rel, sha in files.items():
        path = destination(rel)
        if path.exists():
            require(digest(path) == sha, "Existing file differs. Preserve it and move it aside before retrying: " + rel)
        else:
            missing[rel] = path, sha
    if verify_only and missing:
        raise ValueError(f"{len(missing)} missing files including {next(iter(missing))}")
    if batch["tag"] == "ecg-derived-v1":
        for item in batch["files"]:
            rel = item["path"]
            if "asset" in item and rel in missing:
                path, sha = missing.pop(rel)
                require(item["asset"] == rel.replace("/", "__"), "Invalid release asset")
                url = REPO + "/releases/download/ecg-derived-v1/" + item["asset"]
                print("Downloading", rel, flush=True)
                with urlopen(Request(url, headers={"User-Agent": "ECG-Research-Data/1"}), timeout=120) as response:
                    install(path, response, item["size"], sha)
    if missing:
        git_files(batch, missing)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--raw-only", action="store_true", help="Skip the prepared manifests and legacy NumPy arrays")
    mode.add_argument("--batch", type=int, choices=range(1, 16), help="One batch, 1–14 raw or 15 derived")
    parser.add_argument("--verify-only", action="store_true", help="Check all selected files offline")
    args = parser.parse_args()
    batches = plan()
    if args.raw_only:
        batches = batches[:-1]
    if args.batch:
        batches = [batches[args.batch - 1]]
    for batch, files in batches:
        restore(batch, files, args.verify_only)
    print(f"Verified {sum(len(files) for _, files in batches):,} files under {ROOT}")


if __name__ == "__main__":
    try:
        main()
    except (OSError, ValueError, subprocess.CalledProcessError) as exc:
        sys.exit(f"Stopped: {exc}. Correct the issue and run the same command again.")
