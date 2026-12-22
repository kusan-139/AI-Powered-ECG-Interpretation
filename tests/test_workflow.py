"""Selected PTB-XL input contracts, encoded missingness and prediction routes."""
import copy
import gzip
import io
import json

import numpy as np
import pytest

pytestmark = pytest.mark.usefixtures("researcher_session")
import torch

from api.app import app
from src.study import context, workflow
from src.study.feedback import initialize
from src.study.paired import LABELS5, PTBXL_LEADS, load, read_array
from src.utils.provenance import digest_file

CASES = [
    ("transformer", 100, "weight"), ("transformer", 500, "waveform"),
    ("bilstm", 100, "waveform"), ("bilstm", 500, "waveform"),
    ("resnet1d", 100, "waveform"), ("resnet1d", 500, "both"),
    ("bilstm", 500, "weight"),
]


@pytest.fixture
def client(tmp_path, monkeypatch):
    initialize(tmp_path)
    monkeypatch.setitem(app.config, "RESEARCH_PRIVATE", tmp_path)
    monkeypatch.setenv("ECG_WORKFLOW_DIR", str(workflow.ROOT.resolve()))
    return app.test_client()


def predict(client, query, rate, data=None):
    # Build a portable CSV fixture without depending on files in the server's runtime directory.
    time = np.arange(10*rate)/rate
    samples = np.sin(2*np.pi*7.13*time[:,None] + np.arange(12))
    stream = io.BytesIO()
    np.savetxt(stream,np.column_stack((time,samples)),delimiter=",",fmt="%.8f",
               header="time_s,"+",".join(PTBXL_LEADS),comments="")
    stream.seek(0)
    form = dict(waveform=(stream,"ecg.csv"), source="research_export",
                format="csv", sample_rate_hz=str(rate), input_mode="record", unit="mV", example_id="test-ecg")
    if data is not None:
        form["context"] = json.dumps(data)
    return client.post("/api/predict_ecg_ptbxl?" + query,data=form)


def test_selection():
    assert {s.config for s in workflow.selections()} == set(CASES[:-1])
    assert {s.config for s in workflow.selections(True)} == set(CASES)
    for args in [("cnn",100), ("bilstm",360), ("transformer",100,"both"), ("resnet1d",500,"waveform")]:
        with pytest.raises(ValueError):
            workflow.select(*args)


@pytest.mark.parametrize("arch,rate,mode", CASES)
def test_serving(client, arch, rate, mode):
    spec = workflow.select(arch,rate,mode)
    if not (workflow.ROOT/spec.name/"release.json").exists():
        pytest.skip("Requires published workflow checkpoint " + spec.name)
    query = f"architecture={arch}&rate={rate}"
    if spec != workflow.select(arch,rate):
        query += "&mode=" + mode
    data = None if mode == "waveform" else {"age":54,"sex":1,"weight":None}
    if mode == "both":
        data["height"] = None
    response = predict(client,query,rate,data)
    assert response.status_code == 200, response.json.get("error")
    result = response.json
    assert set(result["scores"]) == set(LABELS5)
    assert result["model"]["workflow"] == spec.descriptor()
    assert result["model"]["context"] == data
    assert result["model"]["checkpoint_sha256"] == digest_file(workflow.ROOT/spec.name/"checkpoint.pth")
    assert result["input"]["sample_count"] == rate*10
    if mode != "waveform":
        blank = predict(client,query,rate)
        assert blank.status_code == 200 and blank.json["model"]["candidate"] == spec.name


def test_rejects_mismatches(client):
    for query in ("architecture=cnn&rate=100", "candidate=bilstm-500-weight-42&mode=waveform",
                  "candidate=bilstm-500-weight-42&architecture=transformer", "candidate=bilstm-500-weight-42&rate=100",
                  "candidate=transformer-100-both-42", "architecture=bilstm&rate=500&mode=both"):
        assert predict(client,query,100).status_code == 400
    if not (workflow.ROOT/"bilstm-500-waveform-42/release.json").exists():
        pytest.skip("Requires published workflow checkpoints")
    assert predict(client,"architecture=bilstm&rate=500",500,{"weight":72}).json["error"]["code"] == "invalid_context"
    assert predict(client,"architecture=transformer&rate=100",100,{"height":172}).json["error"]["code"] == "invalid_context"
    wrong = predict(client,"architecture=bilstm&rate=500",100)
    assert wrong.status_code == 422 and wrong.json["error"]["code"] == "unexpected_sample_rate"


def test_checkpoint_schema_and_training_serving_parity():
    spec = workflow.select("resnet1d",500)
    path = workflow.ROOT/spec.name/"checkpoint.pth"
    if not path.exists():
        pytest.skip("Requires trained workflow checkpoint")
    _,meta = workflow.load_checkpoint(path,spec)
    _,rows = load()
    values = dict(age=300,sex=0,height=None,weight=None)
    _,vec = workflow.encode(meta,values)
    trained = context.context_tensor([{"context":values}],meta["metadata_schema"],spec.mode)
    torch.testing.assert_close(vec,trained)
    assert vec[0,[1,2,6,7,8,9,10,11]].tolist() == [1,0,0,1,0,0,1,0]
    for height,weight in [(180,None),(None,72),(180,72)]:
        _,vec = workflow.encode(meta,dict(values,height=height,weight=weight))
        assert vec[0,[7,8,10,11]].tolist() == [height is None,0,weight is None,0]
    assert meta["metadata_schema"] == context.scale([r for r in rows if r["partition"]=="train"])
    with pytest.raises(ValueError):
        workflow.load_checkpoint(path,workflow.select("transformer",500))
    corrupted = copy.deepcopy(meta)
    corrupted["workflow"]["fields"].reverse()
    with pytest.raises(ValueError):
        workflow.validate(corrupted)
    corrupted = copy.deepcopy(meta)
    corrupted["metadata_schema"]["encoding"] = "no missing flags"
    with pytest.raises(ValueError):
        workflow.validate(corrupted)


def test_served_scores_reproduce_saved_fold10_predictions(client):
    specs = workflow.selections(optional=True)
    if any(not (workflow.ROOT/s.name/"release.json").exists() for s in specs):
        pytest.skip("Requires seven published checkpoints and paired PTB-XL data")
    _,rows = load()
    row = next(r for r in rows if r["fold"] == 10)
    for spec in specs:
        with gzip.open(workflow.ROOT/spec.name/"test.jsonl.gz","rt") as stream:
            reference = json.loads(next(stream))
        assert row["ecg_id"] == reference["ecg_id"]
        physical = read_array(row["sources"][str(spec.rate)],spec.rate)
        body = dict(samples=physical.tolist(),channels=list(PTBXL_LEADS),units=["mV"]*12,
                    sample_rate_hz=spec.rate,input_mode="record",example_id="parity-check")
        if spec.mode != "waveform":
            body["context"] = {k:row["context"][k] for k in spec.descriptor()["fields"]}
        result = client.post("/api/predict_ecg_ptbxl?candidate="+spec.name,json=body)
        assert result.status_code == 200, result.json.get("error")
        served = [result.json["scores"][k] for k in LABELS5]
        model,meta = workflow.load_checkpoint(workflow.ROOT/spec.name/"checkpoint.pth",spec)
        normalized = torch.from_numpy(np.ascontiguousarray((physical-physical.mean(0)).T,dtype=np.float32))[None]
        fixed = context.context_tensor([row],meta["metadata_schema"],spec.mode) if meta["metadata_schema"] else None
        with torch.inference_mode():
            expected = torch.sigmoid(model(normalized,fixed).double()/meta["temperature"])[0]
        assert served == pytest.approx(expected.tolist(),abs=1e-7)
        # The published batch ran on CUDA. The request runs one recording on CPU.
        assert served == pytest.approx(reference["scores"],abs=1e-3)
        print(spec.name,"max CPU/GPU probability difference",np.max(np.abs(np.subtract(served,reference["scores"]))))
        assert result.json["decision"]["labels"] == [k for k,d in zip(LABELS5,reference["decisions"]) if d]
