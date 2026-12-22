"""One-command operator flow. Replace every external action with a local recorder."""
import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
PWSH = ROOT / ".runtime/staging/task-pwsh/pwsh.exe"
pytestmark = pytest.mark.skipif(not PWSH.is_file(), reason="Needs the D-drive host's PowerShell 7")
MANAGER = r"""
param([string]$Action, [string]$Hostname, [switch]$EnableTunnel)
$ErrorActionPreference='Stop'
Set-Location (Split-Path -Parent (Split-Path -Parent $PSScriptRoot))
Add-Content -LiteralPath ./calls.txt -Value $Action
if ($Action -eq 'Check' -and (Test-Path ./fail)) {throw 'Simulated failed rehearsal'}
if ($Action -eq 'Configure') {
    if ($Hostname -cne 'fixture.ngrok-free.dev') {throw 'Wrong domain'}
    New-Item -ItemType Directory -Force .runtime/staging/ngrok | Out-Null
    New-Item -ItemType Directory -Force .runtime/docker/ngrok/vercel-site | Out-Null
    Set-Content .runtime/staging/ngrok/account.dpapi 'fixture'
    Set-Content .runtime/docker/ngrok/vercel-site/index.html 'fixture'
}
if ($Action -eq 'Connect' -and !$EnableTunnel) {throw 'Missing activation'}
"""


@pytest.fixture()
def run_setup(tmp_path):
    if tmp_path.drive.lower() != "d:":
        pytest.skip("Set TEMP, TMP and TMPDIR to the project's .runtime/tmp folder on D.")
    script = tmp_path / "scripts/setup/Setup-EcgTunnel.ps1"
    script.parent.mkdir(parents=True)
    (tmp_path / "scripts/deployment").mkdir()
    shutil.copyfile(ROOT / script.relative_to(tmp_path), script)
    (tmp_path / "scripts/deployment/Invoke-EcgNgrok.ps1").write_text(MANAGER, encoding="utf-8")

    def run(*args, success=True):
        record = tmp_path / "calls.txt"
        record.write_text("", encoding="utf-8")
        result = subprocess.run([PWSH, "-NoProfile", "-File", script, *args],
                                input="Fixture.ngrok-free.dev\n", cwd=tmp_path,
                                capture_output=True, text=True, timeout=25)
        assert (result.returncode == 0) == success, result.stderr
        return record.read_text(encoding="utf-8").splitlines()

    return run


def test_host_setup_defaults_and_opt_in(run_setup, tmp_path):
    assert run_setup("-CheckOnly") == ["Prepare", "Check"]
    assert run_setup() == ["Prepare", "Check", "InstallTask", "Configure"]
    assert run_setup("-EnableTunnel") == ["Prepare", "Check", "InstallTask", "Connect", "Status"]
    (tmp_path / ".runtime/staging/ngrok/enabled.sha256").touch()
    assert run_setup("-EnableTunnel") == ["Prepare", "Status"]


def test_host_setup_fails_closed(run_setup, tmp_path):
    (tmp_path / "fail").touch()
    assert run_setup("-EnableTunnel", success=False) == ["Prepare", "Check"]
    assert run_setup("-CheckOnly", "-EnableTunnel", success=False) == []


def test_host_first_connect_and_unsafe_export(run_setup, tmp_path):
    assert run_setup("-EnableTunnel") == ["Prepare", "Check", "InstallTask", "Configure", "Connect", "Status"]
    (tmp_path / ".runtime/docker/ngrok/vercel-site/unexpected.txt").touch()
    assert run_setup("-EnableTunnel", success=False) == ["Prepare", "Check", "InstallTask"]
