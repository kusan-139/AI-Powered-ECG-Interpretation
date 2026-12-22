"""Offline regression tests for the opt-in public Patient probe."""
from unittest.mock import Mock

import pytest

from tests import public_predictions as probe


def test_synthetic_fingerprints_and_lengths():
    for rate, n in ((100, 1000), (500, 5000), (360, 200)):
        assert len(probe.fixture(rate).splitlines()) == n + 1


def test_patient_response_does_not_leak_research_fields():
    reply = Mock(headers={"Cache-Control": "no-store", "X-Request-ID": "fixture"})
    row = dict(dataset="ptbxl", candidate="synthetic", request_id="fixture", status="classification",
               input=dict(sample_rate_hz=100, sample_count=1000), summary="Fixture only",
               waveform=dict(samples=[[]]*1000, channels=list(range(12))))
    reply.json.return_value = row
    assert probe.validate(reply, "ptbxl", 100, "synthetic")["sample_count"] == 1000
    for key in ("receipt", "scores", "model", "decision"):
        reply.json.return_value = dict(row, **{key: {}})
        with pytest.raises(probe.CheckError):
            probe.validate(reply, "ptbxl", 100, "synthetic")
    reply.json.return_value = row
    with pytest.raises(probe.CheckError):
        probe.validate(reply, "ptbxl", 500, "synthetic")
    with pytest.raises(probe.CheckError):
        probe.validate(reply, "ptbxl", 100, "other")


def test_wrong_instance_receives_no_invitation(tmp_path, monkeypatch):
    site = tmp_path / ".runtime/docker/ngrok/vercel-site"
    site.mkdir(parents=True)
    host = "demo.ngrok-free.dev"
    html = f'<a href="https://{host}/open">Open</a>'.encode()
    (site / "index.html").write_bytes(html)
    monkeypatch.setattr(probe, "ROOT", tmp_path)
    session = Mock(auth=None)
    session.request.side_effect = [Mock(status_code=200, content=html),
                                   Mock(status_code=401, headers={"X-ECG-Instance": "wrong"})]
    values = dict(ECG_VERCEL_ORIGIN="https://example.vercel.app", ECG_NGROK_HOST=host)
    with pytest.raises(probe.CheckError, match="identity"):
        probe.open_site(session, dict(host=host, instance="expected", invite="unused"), values)
    assert session.auth is None and session.request.call_count == 2
    assert all(not call.kwargs["allow_redirects"] for call in session.request.call_args_list)


def test_cleanup_on_prediction_failure(monkeypatch):
    from contextlib import nullcontext
    db = Mock()
    db.execute.return_value.fetchone.side_effect = [{"id": 123}, None]
    monkeypatch.setattr(probe, "connection", lambda *args, **kwargs: nullcontext(db))
    monkeypatch.setattr(probe, "configured_url", lambda: "postgresql://db.abcdefghijklmnopqrst.supabase.co/db")
    monkeypatch.setattr(probe, "generate_password_hash", lambda password: "fixture")
    monkeypatch.setattr(probe, "os", Mock(environ={}))
    with pytest.raises(RuntimeError, match="synthetic"):
        with probe.patient("abcdefghijklmnopqrst") as (user, _):
            raise RuntimeError("synthetic")
    insert, delete, check = db.execute.call_args_list
    assert "INSERT INTO ecg_staging.users" in insert.args[0]
    assert "DELETE FROM ecg_staging.users" in delete.args[0]
    assert delete.args[1] == (123, user, "fixture")
    assert "ecg_staging.sessions" in check.args[0]
