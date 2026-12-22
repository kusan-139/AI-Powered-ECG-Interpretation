from hashlib import sha256
import json
from unittest.mock import patch

import pytest
import torch

from api.batches import baseline_hash, readiness
from api.deployment import verified_artifact
from src.data.signal_contract import LABELS
from src.study.curate import curate, partition
from src.utils.provenance import digest_json


def test_preview_counts_masking_and_class_coverage():
    rows=[]
    for i in range(800):
        subject=digest_json(i)
        rows.append(dict(subject=subject, partition=partition(subject), recording=subject,dataset="ptbxl",
                         rate=500,reviews=[subject],mask=[True]*5,target=[0]*5))
    check=readiness(rows,[],"ptbxl",500)
    assert "both outcomes" in check["blocked"]
    assert not readiness(rows,[],"ptbxl",100)["patients"]["train"]
    for i,row in enumerate(rows):
        row["target"]=[i%2]*5
    assert not readiness(rows,[],"ptbxl",500)["blocked"]
    for row in rows:
        row["mask"][0]=False
    check=readiness(rows,[{"reason":"conflicting approved targets"}],"ptbxl",500)
    assert check["patients"]["train"]>0 and check["patients"]["test"]==0
    assert check["exclusions"]["conflicting approved targets"]==1 and check["blocked"]


def test_duplicate_integrity_and_quarantine():
    p=dict(dataset="mitbih",sha="1"*64,physical_sha256="2"*64,quality={"status":"passed"},
           input={"sample_rate_hz":360},request_id="p1")
    row=dict(id="a",seq=1,subject="3"*64,recording="4"*64,action="approve",
             independent=True,payload=p,labels={"beat":"N"},raw=b"bad")
    other=dict(row,id="b",raw=b"good")
    rows,_=curate([row,other],{},preview=True)
    assert len(rows)==1 and len(rows[0]["reviews"])==2
    with pytest.raises(ValueError,match="digest"):
        curate([row,other],{})
    rows,q=curate([row,dict(other,labels={"beat":"F"})],{},preview=True)
    assert not rows and q[0]["reason"]=="conflicting approved targets"


def test_deployment_requires_unchanged_evaluation(tmp_path,monkeypatch):
    monkeypatch.setenv("ECG_CANDIDATE_DIR",str(tmp_path))
    config="mitbih-360"
    sha=baseline_hash(config)
    run=dict(id="a"*64,config=config,baseline_hash=sha,attempts=1,snapshot="b"*64)
    directory=tmp_path/run["id"]/"1"/"evaluation"
    directory.mkdir(parents=True)
    path=directory/"candidate.pth"
    plan=dict(baseline=sha,snapshot=run["snapshot"])
    torch.save(dict(plan=plan,labels=list(LABELS["mitbih"])),path)
    run["artifact"]=sha256(path.read_bytes()).hexdigest()
    lock=dict(reference=sha,protocol=digest_json(plan),candidate=run["artifact"])
    report=dict(lock=lock,protocol=plan,results=dict(candidate={},original={}),promotion="requires_review")
    run["report"]=report
    for name,content in (("lock",lock),("protocol",plan),("report",report)):
        (directory/(name+".json")).write_text(json.dumps(content))
    assert verified_artifact(run)["plan"]==plan
    with patch("api.deployment.baseline_hash",return_value="e"*64), pytest.raises(ValueError):
        verified_artifact(run)
    report["results"]["candidate"]["accuracy"]=1
    with pytest.raises(ValueError,match="Evaluation"):
        verified_artifact(run)
    report["results"]["candidate"].clear()
    path.write_bytes(b"changed")
    with pytest.raises(ValueError,match="Artifact"):
        verified_artifact(run)
