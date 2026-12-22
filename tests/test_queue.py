import io
import json
import pytest
import torch
from pathlib import Path
from unittest.mock import patch
from api.app import app
from api.account_db import connection
from tests.account_support import signed_in


def test_private_review(account_url,monkeypatch):
    monkeypatch.setitem(app.config,"ECG_SUPABASE_DB_URL",account_url)
    monkeypatch.setenv("ECG_MITBIH_CHECKPOINT",str(Path("runs/mitbih/benchmark-v1/fitted/seed-42/checkpoint.pth").resolve()))
    client,other = [signed_in(app.test_client()) for _ in range(2)]
    from tests.feedback_smoke import example
    raw = example(23970,"mitbih")
    form = dict(waveform=(io.BytesIO(raw),"x.xml"),source="research_export",format="xml",sample_rate_hz="360",
                example_id="feedback",input_mode="presegmented_beat")
    prediction = client.post("/api/predict_ecg_mitbih",data=form).json
    def save(user,source=raw,retain=True):
        return user.post("/api/feedback",data=dict(waveform=(io.BytesIO(source),"x.xml"),receipt=prediction["receipt"],
                         review=json.dumps(dict(retain=retain,verdict="incorrect",labels={"beat":"N"}))))
    assert save(other).status_code==403
    assert save(client,raw+b" ").status_code==400
    assert save(client,retain=False).status_code==400
    with patch("itsdangerous.TimestampSigner.get_timestamp",return_value=9999999999):
        assert save(client).status_code==400
    result = save(client).json
    assert result["status"]=="pending" and save(client).json==result
    path = "/api/reviews/"+result["review_id"]
    assert other.get(path).status_code==404
    assert client.get(path).json["payload"]["request_id"]==prediction["request_id"]
    assert client.get("/reviews").status_code==200
    with connection(account_url) as db:
        row = db.execute("SELECT * FROM ecg_accounts.reviews r JOIN ecg_accounts.sources USING(sha) WHERE id=%s",
                         (result["review_id"],)).fetchone()
        assert row["raw"]==raw and row["submitted_name"]=="Fixture Doctor" and not row["independent"]
    from concurrent.futures import ThreadPoolExecutor
    from tests.owner_support import owner_client
    from api.batches import current_inputs
    from api.worker import once
    monkeypatch.setenv("ECG_OWNER_TOTP_SECRET","A"*32)
    from tests.account_postgres import restricted
    monkeypatch.setenv("ECG_WORKER_DB_URL",restricted(account_url,"ecg_worker"))
    monkeypatch.setenv("ECG_TRAINING_SECRET","B"*32)
    monkeypatch.setenv("ECG_CANDIDATE_DIR",".runtime/tmp")
    monkeypatch.setitem(app.config,"ECG_SUPABASE_DB_URL",restricted(account_url,"ecg_runtime"))
    owner = owner_client(app,account_url)
    identity = result["review_id"]
    detail = "/admin/reviews/"+identity
    page = owner.get(detail).text
    assert "Fixture Doctor" in page and 'name="target_beat"' in page
    page = owner.get("/admin").text
    assert "Training runs" in page and "Waiting for more approved patients" in page
    assert "Private worker" in page and "0 / 20" in page
    assert owner.get("/admin?status=bad").status_code==400
    assert client.post("/admin/train",data={"config":"mitbih-360"}).status_code==403
    assert client.get(detail).status_code==403
    def eligible():
        with connection(account_url) as db:
            return identity in current_inputs(db,"mitbih-360")
    assert not eligible()
    job = owner.post("/admin/train",data={"config":"transformer-100"}).location
    from api.worker import inspect_queue
    before = inspect_queue()
    assert before["jobs"].get("queued") == 1
    assert before["coverage"][100]["blocked"].startswith("Insufficient approved")
    assert len(before["baselines"]) == 7
    assert inspect_queue() == before
    with monkeypatch.context() as guard:
        guard.setenv("ECG_WORKER_DB_URL", app.config["ECG_SUPABASE_DB_URL"])
        with pytest.raises(RuntimeError, match="dedicated restricted worker"):
            inspect_queue()
    assert once()
    assert "Insufficient approved" in owner.get(job).text
    assert owner.post("/admin/train",data={"config":"transformer-100"}).location==job
    assert once() and "Attempt 2" in owner.get(job).text
    assert owner.post("/admin/train",data={"config":"transformer-100"}).location==job
    with patch("api.worker.process", side_effect=torch.cuda.OutOfMemoryError("private device details")):
        assert once("cuda:0")
    failed = owner.get(job).text
    assert "CUDA out of memory" in failed and "private device details" not in failed
    assert inspect_queue()["jobs"]["failed"] >= 1
    assert owner.post("/admin/train",data={"config":"transformer-100"}).location==job
    assert once() and "Attempt 4" in owner.get(job).text
    def decide(action,version):
        return owner.post(detail,data=dict(action=action,version=version,reason="synthetic",subject="1"*64,
                           recording="2"*64,independent="yes",correction='{"beat":"S"}')).status_code
    for version,action in enumerate(("uncertain","reject"),1):
        assert decide(action,version)==303
        assert not eligible()
    assert owner.post(detail,data=dict(action="correct",version=3,reason="fixed",target_beat="S")).status_code==303
    assert not eligible()
    assert client.get("/reviews").text.find("beat S")>=0
    assert owner.post(detail,data=dict(action="approve",version=4,reason="missing lineage")).status_code==400
    with ThreadPoolExecutor(2) as pool:
        assert sorted(pool.map(lambda _:decide("approve",4),range(2)))==[303,409]
    assert eligible()
    assert decide("approve",5)==409
    assert "Recent check-in" in owner.get("/admin").text
    assert owner.post("/admin/settings/automatic",data=dict(enable="yes")).status_code==303
    assert not once()
    assert owner.post("/admin/settings/automatic",data=dict(enable="no")).status_code==303
    with connection(account_url) as db:
        assert db.execute("SELECT count(*) AS n FROM ecg_accounts.jobs").fetchone()["n"]==1
    path = owner.post("/admin/train",data={"config":"mitbih-360"}).location
    assert other.post("/reviews/"+identity+"/withdraw").status_code==404
    assert client.post("/reviews/"+identity+"/withdraw").status_code==303
    assert not eligible()
    assert "Invalidated" in owner.get(path).text
    with connection(account_url) as db:
        assert db.execute("SELECT raw FROM ecg_accounts.sources WHERE sha=%s",(row["sha"],)).fetchone()["raw"] is None
    assert decide("approve",6)==409
    # Independently review a fresh prediction and exercise contributor revalidation.
    form["waveform"] = (io.BytesIO(raw),"x.xml")
    prediction = other.post("/api/predict_ecg_mitbih",data=form).json
    identity = save(other).json["review_id"]
    detail = "/admin/reviews/"+identity
    assert decide("approve",1)==303 and eligible()
    author = other.get("/api/reviews/"+identity).json["payload"]["author"]
    for revision,outcome in enumerate(("license_suspended","reopen","active_match","identity_proof"),1):
        decision = owner.post(f"/admin/credentials/{author}",data=dict(revision=revision,action=outcome,
                              source="synthetic register",reason="synthetic holder",suspension_confirmed="yes",
                              registry_checked="yes",holder_checked="yes"))
        assert decision.status_code==303
        assert other.get("/api/reviews/"+identity).status_code==401
        assert not eligible()
        assert identity in owner.get("/admin?status=flagged").text
        assert decide("approve",3)==409
    assert owner.post(detail,data=dict(action="approve",version=3,reason="independent recheck",subject="1"*64,
                      recording="2"*64,independent="yes",revalidate="yes")).status_code==303
    assert eligible()
