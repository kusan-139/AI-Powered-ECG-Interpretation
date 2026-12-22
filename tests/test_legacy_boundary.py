import hashlib
from html.parser import HTMLParser
from pathlib import Path

import pytest

pytestmark = pytest.mark.usefixtures("researcher_session")

from api.app import app
from api import project_benchmarks
from src.utils.artifacts import LEGACY_MODELS, create_historical_run_dir


class UploadControls(HTMLParser):
    def __init__(self):
        super().__init__()
        self.controls = []

    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)
        if tag == "fieldset" and attrs.get("id") == "upload-fields":
            self.controls.append(attrs)
        if tag == "button" and attrs.get("id") in {"print-result", "download-result"}:
            self.controls.append(attrs)


def test_landing_opens_the_existing_dashboard():
    client = app.test_client()
    landing = client.get("/")
    assert landing.status_code == 200
    assert 'href="/dashboard">Try now' in landing.text
    assert 'href="/features"' in landing.text
    assert "Two classification tasks" not in landing.text
    assert 'href="https://physionet.org/content/ptb-xl/1.0.3/"' in landing.text
    assert 'href="https://physionet.org/content/mitdb/1.0.0/"' in landing.text
    features = client.get("/features")
    assert features.status_code == 200
    assert "Two classification tasks" in features.text
    assert 'href="/dashboard">Try now' in features.text
    assert 'id="benchmarks"' not in features.text
    assert 'href="https://github.com/kusan-139"' in landing.text
    assert 'Kusan Chakraborty' in landing.text
    dashboard = client.get("/dashboard")
    assert dashboard.status_code == 200
    assert 'href="ptbxl.html"' in dashboard.text
    assert 'href="mitbih.html"' in dashboard.text
    assert client.get("/static/css/landing.css").status_code == 200


def test_landing_video_supports_byte_ranges():
    client = app.test_client()
    url = "/media/ECG_monitor_running_heart_rhythm.mp4"
    loop_url = "/static/video/ecg-monitor-loop.mp4"
    landing = client.get("/").text
    assert landing.index(f'<source src="{loop_url}" type="video/mp4">') < landing.index(f'<source src="{url}" type="video/mp4">')
    assert "</video>\n    <figcaption>3-second excerpt from a development example</figcaption>" in landing
    original = Path(__file__).resolve().parents[1] / "frontend" / Path(url).name
    with client.get(url, headers={"Range": "bytes=0-15"}) as response, original.open("rb") as file:
        assert response.status_code == 206
        assert response.mimetype == "video/mp4"
        assert response.headers["Content-Range"] == f"bytes 0-15/{original.stat().st_size}"
        assert response.data == file.read(16)
    with client.get(loop_url, headers={"Range": "bytes=0-15"}) as response:
        assert response.status_code == 206
        assert response.mimetype == "video/mp4"
        assert response.data[4:8] == b"ftyp"


def test_project_page_reports_missing_benchmarks(monkeypatch, tmp_path):
    monkeypatch.setattr(project_benchmarks, "BENCHMARK_ROOT", tmp_path)
    response = app.test_client().get("/")
    assert response.status_code == 200
    assert response.text.count("The saved benchmark reports or training histories are missing") == 2


def test_legacy_archive_matches_original_artifacts():
    archive = LEGACY_MODELS / "legacy"
    checksums = archive.joinpath("SHA256SUMS.txt").read_text().splitlines()
    assert len(checksums) == 8
    for entry in checksums:
        digest, filename = entry.split(maxsplit=1)
        assert hashlib.sha256(archive.joinpath(filename).read_bytes()).hexdigest() == digest


def test_historical_training_cannot_overwrite_a_run_or_the_archive(tmp_path, monkeypatch):
    # Model the archive with a path alias that resolves through "..".
    import src.utils.artifacts as artifacts

    archive_parent = tmp_path / "models"
    archive = archive_parent / "legacy"
    archive.mkdir(parents=True)
    original = archive / "ptbxl_best.pth"
    original.write_bytes(b"original")
    monkeypatch.setattr(artifacts, "LEGACY_MODELS", archive_parent.resolve())

    with pytest.raises(ValueError, match="historical artifacts"):
        create_historical_run_dir(archive / ".." / "legacy")
    assert original.read_bytes() == b"original"

    run = create_historical_run_dir(tmp_path / "runs" / "experiment")
    assert "Historical protocol" in run.joinpath("README.md").read_text()
    with pytest.raises(FileExistsError):
        create_historical_run_dir(run)


def test_application_does_not_serve_a_legacy_prediction(monkeypatch):
    # The app has no checkpoint loading fallback, even when run outside the project root.
    monkeypatch.chdir(Path(__file__).resolve().parent)
    monkeypatch.setenv("ECG_PTBXL_CHECKPOINT", str(LEGACY_MODELS / "legacy" / "ptbxl_best.pth"))
    monkeypatch.delenv("ECG_MITBIH_CHECKPOINT", raising=False)
    client = app.test_client()
    response = client.get("/api/health")
    assert response.status_code == 503
    assert response.json["status"] == "unavailable"
    assert response.json["ptbxl_model_loaded"] is False
    assert response.json["mitbih_model_loaded"] is False

    for dataset in ("ptbxl", "mitbih"):
        response = client.post(f"/api/predict_ecg_{dataset}", json={"ecg": [[1, 2]]})
        assert response.status_code == 503
        assert response.json["status"] == "model_unavailable"
        assert response.json["error"]["code"] == "checkpoint_unavailable"
        assert response.json["model"] is None
        assert "scores" not in response.json


@pytest.mark.parametrize("page", ["/ptbxl.html", "/mitbih.html"])
def test_unavailable_page_has_no_active_uploads_or_reports(page):
    response = app.test_client().get(page)
    assert response.status_code == 200
    html = response.get_data(as_text=True)
    parser = UploadControls()
    parser.feed(html)
    assert len(parser.controls) == 3
    assert "disabled" in parser.controls[0]
    assert all("hidden" in control for control in parser.controls[1:])
    assert "Checking the research checkpoint" in html
    assert "Rhythm Appears Normal" not in html
    assert "Irregularity Detected" not in html
    assert "Apple Watch" not in html
    assert "Fitbit" not in html
