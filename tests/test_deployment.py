import io
from base64 import b64encode
from concurrent.futures import ThreadPoolExecutor
from threading import Event
from time import monotonic
from types import SimpleNamespace

import pytest

pytestmark = pytest.mark.usefixtures("researcher_session")

from api.app import UploadBuffer, app
from api.policy import BoundedInference, origin_allowlist
from api.serve import settings
from api.waveform_upload import UploadError


@pytest.mark.parametrize(("configured", "required", "http", "status"), [
    ({}, ("ptbxl", "mitbih"), 503, "unavailable"),
    ({"ptbxl": object()}, ("ptbxl", "mitbih"), 503, "partial"),
    ({"mitbih": object()}, ("mitbih",), 200, "partial"),
    ({"ptbxl": object(), "mitbih": object()}, ("ptbxl", "mitbih"), 200, "ready"),
])
def test_liveness_and_required_model_readiness(monkeypatch, configured, required, http, status):
    monkeypatch.setitem(app.extensions, "ecg_predictors", configured)
    monkeypatch.setitem(app.config, "ECG_REQUIRED_MODELS", required)
    client = app.test_client()
    assert client.get("/api/live").json == {"status": "alive"}
    response = client.get("/api/ready")
    assert response.status_code == http
    assert response.json["status"] == status
    assert response.json["missing_required_models"] == [name for name in required if name not in configured]
    if set(configured) != {"ptbxl", "mitbih"}:
        missing = next(name for name in ("ptbxl", "mitbih") if name not in configured)
        assert client.get(f"/api/models/{missing}").status_code == 503


def test_explicit_origin_authentication_and_preflight(monkeypatch):
    origin = "https://research.example"
    username, password = "reviewer", "fixture-password-long"
    config = settings({"ECG_PUBLIC_ORIGIN": origin, "ECG_USERNAME": username, "ECG_PASSWORD": password,
                       "ECG_ALLOWED_ORIGINS": "https://portal.example"})
    for key, value in config.items():
        monkeypatch.setitem(app.config, key, value)
    client = app.test_client()
    path = "/api/predict_ecg_ptbxl"
    cors = {"Origin": "https://portal.example"}
    assert client.post(path, headers={"Origin": "https://unexpected.example"}).status_code == 403
    assert client.post(path, headers={"Origin": "null"}).status_code == 403
    assert client.post(path).json["error"]["code"] == "origin_required"
    response = client.options(path, headers={
        **cors, "Access-Control-Request-Method": "POST", "Access-Control-Request-Headers": "authorization, content-type",
    })
    assert response.status_code == 204
    assert response.headers["Access-Control-Allow-Origin"] == cors["Origin"]
    assert response.headers["Access-Control-Allow-Methods"] == "POST"
    assert "Origin" in response.headers["Vary"]
    assert client.options(path, headers={**cors, "Access-Control-Request-Method": "DELETE"}).status_code == 403
    response = client.get("/")
    assert response.status_code == 401 and response.headers["WWW-Authenticate"].startswith("Basic ")
    assert response.headers["Strict-Transport-Security"] == "max-age=31536000"
    authorization = "Basic " + b64encode(f"{username}:{password}".encode()).decode()
    assert client.get("/", headers={"Authorization": authorization}).status_code == 200
    assert client.get("/", headers={"Authorization": authorization, "Host": "untrusted.example"}).status_code == 400
    assert client.get("/api/live").status_code == 200


@pytest.mark.parametrize("origin", ["*", "http://example.com/", "https://user@example.com", "https://example.com:70000"])
def test_invalid_origin_configuration_fails_closed(origin):
    with pytest.raises(ValueError):
        origin_allowlist(origin)


def test_hosted_mode_requires_authentication():
    with pytest.raises(ValueError, match="configured credentials"):
        settings({"ECG_PUBLIC_ORIGIN": "https://research.example"})
    assert settings({})["DEBUG"] is False


def test_timeout_keeps_inference_slot_until_work_finishes():
    limiter = BoundedInference(1)
    started, release = Event(), Event()

    def inference():
        started.set()
        assert release.wait(3)
        return "complete"

    try:
        with ThreadPoolExecutor(max_workers=1) as client:
            result = client.submit(limiter.predict, inference, monotonic() + 0.1)
            assert started.wait(2)
            with pytest.raises(UploadError, match="deadline") as timeout:
                result.result(timeout=2)
            assert timeout.value.http_status == 504
            with pytest.raises(UploadError, match="busy") as busy:
                limiter.predict(lambda: pytest.fail("Started excessive inference work"), monotonic() + 5)
            assert busy.value.http_status == 503
            release.set()
    finally:
        release.set()
        limiter.close()


class PredictFixture:
    def __init__(self, report):
        self.report = report
        self.contract = {"quality": {}, "channels": ["II"]}
        metadata = {"bundle_version": 1, "architecture": "baseline", "dataset": {},
                    "semantics": {"task": "multilabel", "link": "sigmoid"}, "labels": [],
                    "calibration": {"method": "none"}, "decision_thresholds": {"method": "none"}}
        self.checkpoint = SimpleNamespace(checkpoint_sha256="ckpt", model_sha256="model", metadata=metadata)

    def prepare_waveform(self, *args, **kwargs):
        return "prepared"

    def predict_prepared_waveform(self, *args, **kwargs):
        return self.report


def test_limit_errors_are_structured_and_uploads_closed(monkeypatch):
    buffers = []
    original = UploadBuffer.__init__

    def record_buffer(self):
        original(self)
        buffers.append(self)

    def fail_processing(*args):
        raise UploadError("processing_busy", "Busy", "resource_limit", 503)

    monkeypatch.setattr(UploadBuffer, "__init__", record_buffer)
    monkeypatch.setitem(app.extensions, "ecg_predictors", {"ptbxl": PredictFixture(None)})
    monkeypatch.setitem(app.extensions, "ecg_inference", SimpleNamespace(predict=fail_processing))
    monkeypatch.setitem(app.config, "ECG_PROCESSING_TIMEOUT", 5)
    client = app.test_client()
    path = "/api/predict_ecg_ptbxl"
    def upload(size):
        return client.post(path, data={
            "source": "research_export", "format": "csv", "sample_rate_hz": "100", "input_mode": "record",
            "example_id": "fixture", "unit": "mV",
            "waveform": (io.BytesIO(b"II\n0.1\n" + b" " * size if size else b"II\n0.1"), "fixture.csv"),
        })

    response = upload(0)
    assert response.status_code == 503
    assert response.json["status"] == "resource_limit"
    assert response.headers["Retry-After"] == "1"
    assert response.json["request_id"] == response.headers["X-Request-ID"]
    response = upload(512 * 1024)
    assert response.status_code == 413 and response.json["error"]["code"] == "file_too_large"
    assert len(buffers) == 2 and all(buffer.closed for buffer in buffers)


def test_internal_failure_log_omits_request_content(monkeypatch, caplog):
    class Broken(PredictFixture):
        def prepare_waveform(self, *args, **kwargs):
            raise RuntimeError("private waveform or identifier")
    monkeypatch.setitem(app.extensions, "ecg_predictors", {"ptbxl": Broken(None)})
    response = app.test_client().post("/api/predict_ecg_ptbxl", json={
        "example_id": "private example", "samples": [[0.234567]], "sample_rate_hz": 100,
        "input_mode": "record", "channels": ["II"], "units": ["mV"],
    })
    assert response.status_code == 500
    assert response.json["request_id"] in caplog.text
    assert "private" not in caplog.text and "0.234567" not in caplog.text


def test_processing_budget_returns_structured_timeout(monkeypatch):
    monkeypatch.setitem(app.extensions, "ecg_predictors", {"ptbxl": PredictFixture(None)})
    monkeypatch.setitem(app.config, "ECG_PROCESSING_TIMEOUT", 1)
    clock = iter((0, 2))
    monkeypatch.setattr("api.app.monotonic", lambda: next(clock))
    monkeypatch.setattr("api.policy.monotonic", lambda: next(clock))
    response = app.test_client().post("/api/predict_ecg_ptbxl", json={
        "example_id": "fixture", "samples": [[0.25]], "sample_rate_hz": 100,
        "input_mode": "record", "channels": ["II"], "units": ["mV"],
    })
    assert response.status_code == 504
    assert response.json["status"] == response.json["error"]["code"] == "processing_timeout"
    assert "scores" not in response.json
