"""Check the Windows entry points from an unrelated working directory."""
import json
from pathlib import Path
import shutil
import subprocess

import pytest

ROOT = Path(__file__).resolve().parents[1]
PWSH = ROOT / ".runtime/staging/task-pwsh/pwsh.exe"
COMMANDS = {"setup": "Up", "start": "Start", "stop": "Stop", "status": "Status"}


def test_windows_layout():
    assert {p.stem for p in ROOT.glob("*.ps1")} == set(COMMANDS)
    assert {p.name for p in (ROOT / "scripts").iterdir() if p.is_dir()} == {
        "setup", "deployment", "monitoring", "testing", "training", "internal", "backup"
    }
    for path in ("scripts/setup/Setup-EcgLaptop.ps1", "scripts/deployment/Invoke-EcgDocker.ps1",
                 "scripts/monitoring/Test-EcgHealth.ps1", "scripts/backup/Invoke-EcgBackup.ps1"):
        assert (ROOT / path).is_file()


@pytest.mark.skipif(not PWSH.is_file(), reason="Needs the private PowerShell 7 runtime")
@pytest.mark.parametrize("name,flag,action", [
    *((name, "", action) for name, action in COMMANDS.items()),
    ("setup", "-UseVerifiedImage", "Up"), ("start", "-UseVerifiedImage", "Start"),
    ("start", "-PrivateHttps", "HttpsStart"), ("stop", "-PrivateHttps", "HttpsStop"),
    ("status", "-PrivateHttps", "HttpsStatus"),
])
def test_dispatch(tmp_path, name, flag, action):
    checkout = tmp_path / "example checkout"
    checkout.mkdir()
    entry = checkout / f"{name}.ps1"
    shutil.copyfile(ROOT / entry.name, entry)
    for target in ("scripts/setup/Setup-EcgLaptop.ps1", "scripts/deployment/Invoke-EcgDocker.ps1"):
        file = checkout / target
        file.parent.mkdir(parents=True)
        file.write_text(
            "param([string]$Action,[switch]$UseVerifiedImage)\n"
            "@{mode=$Action; verified=[bool]$UseVerifiedImage; "
            "folder=(Split-Path -Leaf $PSScriptRoot)} | ConvertTo-Json -Compress\n",
            encoding="utf-8",
        )
    run = subprocess.run([PWSH, "-NoProfile", "-NonInteractive", "-File", entry]
                         + ([flag] if flag else []), check=True, cwd=tmp_path,
                         text=True, capture_output=True, timeout=60)
    # The status command also prints a human-readable port hint.
    payload, = [line for line in run.stdout.splitlines() if line.startswith("{")]
    assert json.loads(payload) == {
        "mode": action, "verified": flag == "-UseVerifiedImage",
        "folder": "deployment" if flag == "-PrivateHttps" else "setup",
    }
