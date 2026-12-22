"""Stable serialization and content identities for research artifacts."""

import hashlib
import json
import subprocess
from importlib.metadata import version
from pathlib import Path


PROJECT = Path(__file__).resolve().parents[2]


def canonical_json(value) -> bytes:
    return json.dumps(value, sort_keys=True, ensure_ascii=False, allow_nan=False, separators=(",", ":")).encode("utf-8")


def digest_json(value) -> str:
    return hashlib.sha256(canonical_json(value)).hexdigest()


def digest_file(path: Path) -> str:
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def is_digest(value) -> bool:
    return isinstance(value, str) and len(value) == 64 and all(c in "0123456789abcdef" for c in value)


def source_tree_digest(paths) -> str:
    return digest_json({path.relative_to(PROJECT).as_posix(): digest_file(path) for path in sorted(paths)})


def dependency_versions(*packages: str) -> dict:
    return {package: version(package) for package in packages}


def code_revision() -> dict:
    revision = None
    try:
        revision = subprocess.run(
            ["git", "rev-parse", "HEAD"], cwd=PROJECT, capture_output=True, text=True, check=True,
        ).stdout.strip()
    except (OSError, subprocess.CalledProcessError):
        pass
    return {"git_commit": revision, "source_sha256": source_tree_digest((PROJECT / "src").rglob("*.py"))}
