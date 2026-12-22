"""Scientific contracts and consent-only integration checks for the paired release."""
import copy
import hashlib
import io
import json
import sqlite3
from pathlib import Path
from types import SimpleNamespace

import numpy as np
import pytest

pytestmark = pytest.mark.usefixtures("researcher_session")
import torch

from api.app import app
from api.study import evidence
from src.study.attribution import explain
from src.study.context import encode, group_fold, regression, scale
from src.study.curate import curate, snapshot, targets, partition
from src.study.device import preflight
from src.study.evaluate import ROOT, bootstrap, read
from src.study.feedback import initialize, adjudicate, records, delete, export, authorize, database, save
from src.study.paired import LABELS5, PTBXL_LEADS, audit, validate_header
from src.study.retrain import eligible
from src.utils.provenance import digest_json


def test_preflight_never_implicitly_uses_cpu(monkeypatch):
    monkeypatch.setattr(torch.cuda, "is_available", lambda: False)
    with pytest.raises(RuntimeError, match="--device cpu"):
        preflight()
    device, report = preflight("cpu")
    assert device.type == "cpu" and report["backward"]


def test_native_headers_patient_disjoint():
    base = Path("00001_hr")
    header = SimpleNamespace(fs=500, sig_len=5000, n_sig=12, file_name=["00001_hr.dat"] * 12,
                             fmt=["16"]*12, sig_name=list(PTBXL_LEADS), units=["mV"]*12,
                             adc_gain=[1000.]*12, baseline=[0]*12)
    validate_header(header, base, 500)
    for field, wrong in (("sig_len", 1000), ("fs", 100), ("sig_name", ["I"]*12), ("units", ["V"]*12)):
        bad = copy.deepcopy(header)
        setattr(bad, field, wrong)
        with pytest.raises(ValueError):
            validate_header(bad, base, 500)
    with pytest.raises(ValueError, match="leakage"):
        audit([dict(patient_id="1", ecg_id="A", fold=8, partition="train"),
               dict(patient_id="1", ecg_id="B", fold=10, partition="test")])


def test_context_and_grouped_imputer_leakage():
    rows = [dict(patient_id=str(i//2), partition="train" if i < 20 else "validation",
                 context=dict(age=20+i, sex=i%2, height=155+i, weight=53+i)) for i in range(24)]
    schema = scale(rows)
    assert schema["stats"]["age"][0] == 29.5
    old = dict(age=300, sex=None, height=None, weight=None)
    assert encode(old, schema, "both")[[1,2,5,7,10]].tolist() == [1,0,1,1,1]
    assert encode(dict(old, age=None), schema, "both")[2] == 1
    assert encode(old, schema, "estimated", {"height":160, "weight":65})[[7,8,10,11]].tolist() == [1,1,1,1]
    waves = torch.randn(len(rows), 12, 30)
    before, coeff = regression(rows, waves, torch.device("cpu"))
    for r in rows:
        if r["partition"] != "train" or group_fold(r["patient_id"]) == group_fold("0"):
            r["context"]["height"] += 50
    after, _ = regression(rows, waves, torch.device("cpu"))
    np.testing.assert_allclose(before["height"][:2], after["height"][:2])
    rows[-1]["context"]["weight"] += 99
    _, updated = regression(rows, waves, torch.device("cpu"))
    assert coeff["weight-2"] == updated["weight-2"]


def test_paired_bootstrap_same_patients():
    truth = np.array([[1,0],[0,1],[1,0],[0,1]], dtype=bool)
    scores = np.array([[.8,.2],[.3,.9],[.6,.2],[.4,.6]])
    first = bootstrap(truth,scores,["a","a","b","b"])
    assert np.allclose(first[1], 1)
    np.testing.assert_array_equal(first, bootstrap(truth,scores,["a","a","b","b"]))


@pytest.mark.parametrize("rate", [100,500])
def test_integrated_gradient_lead_and_time_alignment(rate):
    class Linear(torch.nn.Module):
        def forward(self, signal, context):
            return signal[:, 4, rate*3:rate*3+5] + context
    model = Linear()
    model.rate = rate
    values, error = explain(model, torch.ones(1,12,rate*10), torch.ones(1,5), "HYP", "ig")
    assert error == 0 and values.nonzero().tolist() == [[4,rate*3+1]]


@pytest.fixture
def private(tmp_path, monkeypatch):
    initialize(tmp_path)
    monkeypatch.setitem(app.config, "RESEARCH_PRIVATE", tmp_path)
    monkeypatch.setenv("ECG_STUDY_DIR", str(ROOT.resolve()))
    monkeypatch.setenv("ECG_MITBIH_CHECKPOINT", str(Path("runs/mitbih/benchmark-v1/fitted/seed-42/checkpoint.pth").resolve()))
    return tmp_path


def legacy_fixture(root,identity):
    """Copy one verified staged submission to the offline legacy compatibility tests."""
    from api.account_db import connection
    with connection(app.config["ECG_SUPABASE_DB_URL"]) as db:
        row = db.execute("SELECT raw,payload,submission FROM ecg_accounts.reviews JOIN ecg_accounts.sources USING(sha) "
                         "WHERE id=%s",(identity,)).fetchone()
    review = row["submission"]
    assert review.pop("retain")
    return save(root,row["raw"],row["payload"],dict(review,reviewer="fixture"))["review_id"]


def csv_bytes(rate):
    t = np.arange(rate*10)/rate
    values = np.sin(2*np.pi*7.13*t[:,None] + np.arange(12)[None,:])
    stream = io.StringIO()
    np.savetxt(stream, np.column_stack((t,values)), delimiter=",", fmt="%.9f",
               header="time_s," + ",".join(PTBXL_LEADS), comments="")
    return stream.getvalue().encode()


def analyze(client, dataset, raw, rate, candidate=None, context=None):
    form = dict(source="research_export", example_id="fixture", waveform=(io.BytesIO(raw),"test"),
                sample_rate_hz=str(rate), input_mode="record" if dataset=="ptbxl" else "presegmented_beat",
                format="csv" if dataset=="ptbxl" else "xml")
    if dataset == "ptbxl":
        form["unit"] = "mV"
    if context is not None:
        form["context"] = json.dumps(context)
    query = "?candidate=" + candidate + "&compare=1" if candidate else ""
    return client.post("/api/predict_ecg_" + dataset + query, data=form)


@pytest.mark.parametrize("rate", [100,500])
def test_comparison_feedback_roundtrip(private, rate, monkeypatch):
    client = app.test_client()
    raw = csv_bytes(rate)
    name = "transformer-100-both-42" if rate == 100 else "transformer-500-waveform-42"
    response = analyze(client, "ptbxl", raw, rate, name, {"age":300} if rate==100 else None)
    assert response.status_code == 200, response.json.get("error")
    result = response.json
    assert result["input"]["sample_count"] == rate*10
    assert len(result["comparisons"]) == (3 if rate==100 else 2)
    reviewed = next(r for r in result["comparisons"] if r["model"]["architecture"]=="resnet1d")
    assert reviewed["lineage"]["input_sha256"] == result["lineage"]["input_sha256"]
    assert reviewed["request_id"] != result["request_id"]
    assert not list(records(private))
    def submit(data, key=True):
        return client.post("/api/feedback", data=dict(receipt=reviewed["receipt"],waveform=(io.BytesIO(data),"x"),
                           review=json.dumps(dict(retain=True,verdict="incorrect",labels={"CD":"present"}))),
                           headers={} if key else {"X-CSRF-Token":"wrong"})
    assert submit(raw,False).status_code == 403
    assert submit(raw+b" ").status_code == 400
    first = submit(raw).json
    assert first["status"] == "pending" and first == submit(raw).json
    legacy_fixture(private,first["review_id"])
    row, = records(private)
    assert row["raw"] == raw and row["payload"]["request_id"] == reviewed["request_id"]
    subject, recording = digest_json("group"), digest_json("record")
    adjudicate(private, row["id"], "adjudicator", "approve", subject=subject, recording=recording, independent=True)
    row, = records(private)
    accepted, _ = curate([row], {})
    assert accepted[0]["mask"] == [True, False, False, False, False]
    assert not curate([row], {row["payload"]["physical_sha256"]:"test"})[0]
    conflicting = dict(row, id="other", labels={"CD":"absent"})
    assert not curate([row,conflicting],{})[0]
    assert len(curate([row,dict(row,id="other")],{})[0]) == 1
    export(private, private/"export")
    assert next((private/"export").glob("*.csv")).exists()
    snap = snapshot(private, private/"data")
    assert len(snap["recipe"]["rows"]) == 1
    with pytest.raises(ValueError, match="Insufficient"):
        eligible(snap["recipe"]["rows"],"ptbxl",rate)
    delete(private, row["id"])
    assert not list(records(private))
    with pytest.raises(PermissionError):
        authorize(private,"curator","wrong")


def test_mit_review_and_unresolved_classes(private):
    raw = Path("runs/phase6-smoke/mitbih.xml").read_bytes()
    client = app.test_client()
    result = analyze(client, "mitbih", raw, 360).json
    saved = client.post("/api/feedback", data=dict(receipt=result["receipt"], waveform=(io.BytesIO(raw),"x.xml"),
                        review=json.dumps(dict(retain=True,verdict="correct",labels={}))))
    legacy_fixture(private,saved.json["review_id"])
    assert saved.json["saved"] and next(records(private))["raw"] == raw
    assert targets("mitbih",{"beat":"uncertain"}) is None and targets("mitbih",{}) is None
    assert targets("mitbih",{"beat":"V"}) == (2,[True])
    assert targets("ptbxl",{}) is None


def test_failed_review_rolls_back_original_and_prediction(private):
    raw = b"exact original"
    payload = dict(sha=hashlib.sha256(raw).hexdigest(), dataset="ptbxl", request_id="first")
    with database(private) as db:
        db.execute("""CREATE TRIGGER fail_history BEFORE INSERT ON history
                      BEGIN SELECT RAISE(ABORT, 'injected partial failure'); END""")
    with pytest.raises(sqlite3.IntegrityError, match="partial failure"):
        save(private, raw, payload, dict(reviewer="r1", verdict="correct", labels={}))
    with database(private) as db:
        for table in ("originals", "predictions", "reviews", "history"):
            assert db.execute(f"SELECT count(*) FROM {table}").fetchone()[0] == 0


def test_equivalent_and_alternate_rate_reviews_share_one_subject(private):
    client = app.test_client()
    subject, recording = digest_json("subject"), digest_json("ecg")
    for index, rate in enumerate((100, 100, 500)):
        raw = csv_bytes(rate)
        if index == 1:
            raw = raw.replace(b"\n", b"\r\n")
        result = analyze(client, "ptbxl", raw, rate, f"transformer-{rate}-waveform-42").json
        response = client.post("/api/feedback", data=dict(receipt=result["receipt"],
            waveform=(io.BytesIO(raw),"source.csv"), review=json.dumps(
                dict(retain=True,verdict="correct",labels={"MI":"absent"}))))
        adjudicate(private, legacy_fixture(private,response.json["review_id"]), "curator", "approve",
                   subject=subject, recording=recording, independent=True)
    items = list(records(private))
    assert len({r["payload"]["sha"] for r in items}) == 3
    assert len({r["payload"]["physical_sha256"] for r in items}) == 2
    rows, quarantine = curate(items, {})
    assert not quarantine and sorted(r["rate"] for r in rows) == [100, 500]
    assert all(r["partition"] == partition(subject) and len(r["reviews"]) == 3 for r in rows)
    items[0]["subject"] = digest_json("other subject")
    assert not curate(items, {})[0]


def test_500hz_xml_and_embedded_rate(private):
    signal = np.sin(np.arange(5000) * .09)
    leads = "".join(f'<lead name="{name}" unit="mV"/>' for name in PTBXL_LEADS)
    samples = "".join("<sample>" + " ".join([f"{s:.8f}"]*12) + "</sample>" for s in signal)
    raw = ('<ecg xmlns="urn:ecg-research:waveform:1" sample_rate_hz="500" input_mode="record">'
           f'<leads>{leads}</leads><samples>{samples}</samples></ecg>').encode()
    def upload(data):
        return app.test_client().post("/api/predict_ecg_ptbxl?candidate=resnet1d-500-waveform-42",
            data=dict(source="research_export", example_id="native", format="xml", sample_rate_hz="500",
                      input_mode="record", waveform=(io.BytesIO(data), "source.xml")))
    result = upload(raw)
    assert result.status_code == 200 and result.json["input"]["sample_count"] == 5000
    assert upload(raw.replace(b'hz="500"', b'hz="100"')).status_code in (400,422)


def test_report_binding_and_rate_mismatch(private, monkeypatch):
    client = app.test_client()
    name = "transformer-100-waveform-42"
    result = client.get("/api/study/" + name)
    assert result.status_code == 200 and result.json["checkpoint"] == read(ROOT/"lock.json")["checkpoints"][name]
    assert analyze(client,"ptbxl",csv_bytes(100),100,"bilstm-500-waveform-42").status_code == 422
    assert analyze(client,"ptbxl",csv_bytes(100),100,"transformer-100-estimated-42").status_code == 503
    monkeypatch.setattr("api.study.digest_file",lambda path:"0"*64)
    assert client.get("/api/study/" + name).status_code == 404


def test_explanation_binds_fixed_context_and_withholds_failed_models(private):
    client = app.test_client()
    raw = csv_bytes(100)
    result = analyze(client, "ptbxl", raw, 100, "transformer-100-both-42",
                     {"age":300, "sex":0, "height":None, "weight":71.5}).json
    def request_map(item, method="ig", original=raw):
        return client.post("/api/explain", data=dict(receipt=item["receipt"], method=method, label="CD",
                           waveform=(io.BytesIO(original),"source.csv")))
    for method, channels in (("ig",12), ("cam",1)):
        response = request_map(result, method)
        assert response.status_code == 200, response.json.get("error")
        data = response.json
        assert data["fixed_context"] and data["request_id"] == result["request_id"]
        assert data["checkpoint"] == result["model"]["checkpoint_sha256"]
        assert data["across_leads"] == (channels == 1)
        assert np.asarray(data["values"]).shape == (channels,1000)
    failed = next(r for r in result["comparisons"] if r["model"]["architecture"] == "bilstm")
    assert not failed["model"]["methods"]
    assert request_map(failed).status_code == 422
    assert request_map(result, original=raw+b" ").status_code == 400
    assert request_map(dict(result, receipt="tampered")).status_code == 400
    assert not list(records(private))


def test_quality_flag_and_review_history_survive_feedback(private):
    client = app.test_client()
    raw = ((",".join(PTBXL_LEADS)+"\n") + ("0,"*11+"0\n")*1000).encode()
    result = analyze(client, "ptbxl", raw, 100, "transformer-100-waveform-42").json
    assert result["status"] == "poor_signal_quality"
    response = client.post("/api/feedback", data=dict(receipt=result["receipt"],
        waveform=(io.BytesIO(raw),"source.csv"), review=json.dumps(dict(retain=True,verdict="unsure"))))
    identity = legacy_fixture(private,response.json["review_id"])
    adjudicate(private, identity, "curator", "uncertain")
    adjudicate(private, identity, "curator", "correct", labels={"HYP":"absent"})
    adjudicate(private, identity, "curator", "approve", subject=digest_json("p"),
               recording=digest_json("e"), independent=True)
    with database(private) as db:
        assert [r[0] for r in db.execute("SELECT action FROM history ORDER BY seq")] == [
            "pending", "uncertain", "correct", "approve"]
    row, = records(private)
    assert row["payload"]["quality"]["status"] == "failed"
    assert row["payload"]["scores"] is None
    assert curate([row],{})[1][0]["reason"] == "quality exclusion"
