"""Exercise supervised feedback plumbing in a disposable database using synthetic signals."""
import io
import itertools
import json
import os
import secrets
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

import numpy as np
import torch

from api.app import app
from src.study import retrain
from api import worker
from api.account_db import connection
from tests.owner_support import owner_client
from src.study.curate import partition
from src.study.device import preflight
from src.study.paired import LABELS5, PTBXL_LEADS
from src.study.train import ROOT
from src.utils.provenance import digest_json


def example(index, dataset, rate=100):
    rng = np.random.default_rng(index)
    if dataset == "ptbxl":
        data = io.StringIO()
        np.savetxt(data, rng.normal(0, .12, (10*rate,12)), fmt="%.6f", delimiter=",",
                   header=",".join(PTBXL_LEADS), comments="")
        return data.getvalue().encode()
    values = rng.normal(0, .12, (200,2))
    samples = "".join(f"<sample>{a:.6f} {b:.6f}</sample>" for a,b in values)
    return ('<ecg xmlns="urn:ecg-research:waveform:1" sample_rate_hz="360" input_mode="presegmented_beat">'
            '<leads><lead name="MLII" unit="mV"/><lead name="V1" unit="mV"/></leads>'
            f'<samples>{samples}</samples></ecg>').encode()


def submit(client, owner, dataset, part, count, counter, rate=100):
    multi = dataset == "ptbxl"
    for i in range(count):
        index = next(counter)
        while partition(digest_json(index)) != part:
            index = next(counter)
        raw = example(index, dataset, rate)
        form = dict(source="research_export", example_id="synthetic", waveform=(io.BytesIO(raw),"generated"),
                    format="csv" if multi else "xml", sample_rate_hz=str(rate) if multi else "360",
                    input_mode="record" if multi else "presegmented_beat")
        if multi:
            form["unit"] = "mV"
        url = "/api/predict_ecg_" + dataset + (f"?candidate=transformer-{rate}-waveform-42" if multi else "")
        result = client.post(url, data=form)
        assert result.status_code == 200, result.json.get("error")
        if multi:
            labels = {label:"present" if (i+j)%2 else "absent" for j,label in enumerate(LABELS5)}
            if part == "train" and i == 0:
                labels.pop("HYP")
        else:
            labels = {"beat":"NSVFQ"[i%5]}
        response = client.post("/api/feedback", data=dict(
            waveform=(io.BytesIO(raw),"generated"), receipt=result.json["receipt"],
            review=json.dumps(dict(retain=True,verdict="incorrect",labels=labels))))
        assert response.json["status"] == "pending"
        decision = dict(action="approve",version=1,reason="Synthetic independent target",subject=digest_json(index),
                        recording=digest_json(["record",index]),independent="yes")
        path = "/admin/reviews/"+response.json["review_id"]
        assert owner.post(path,data=decision).status_code==303
        if i==0:
            assert owner.post(path,data=decision).status_code==409


def main():
    preflight()
    torch.set_num_threads(2)
    with TemporaryDirectory(dir=".runtime/tmp") as folder:
        root = Path(folder).resolve()
        env = dict(ECG_TRAINING_SECRET=secrets.token_hex(32),ECG_RECEIPT_SECRET=secrets.token_hex(32),
                   ECG_CANDIDATE_DIR=str(root),ECG_OWNER_TOTP_SECRET="A"*32,ECG_STUDY_DIR=str(ROOT.resolve()),
                   ECG_MITBIH_CHECKPOINT=str(Path("runs/mitbih/benchmark-v1/fitted/seed-42/checkpoint.pth").resolve()))
        from tests.account_postgres import temporary_accounts, restricted
        with (temporary_accounts() as database_url, patch.dict(os.environ,dict(env,ECG_WORKER_DB_URL=database_url)),
              patch.dict(app.config,ECG_SUPABASE_DB_URL=database_url)):
            os.environ.pop("ECG_WORKFLOW_DIR",None)
            os.environ["ECG_WORKER_DB_URL"] = restricted(database_url,"ecg_worker")
            owner = owner_client(app,database_url)
            counter = itertools.count()
            from tests.account_support import form_post, register
            from api.accounts import CSRF_COOKIE
            app.config["ECG_SUPABASE_DB_URL"] = restricted(database_url,"ecg_runtime")
            client = app.test_client()
            creds = dict(username="synthetic-doctor",password=secrets.token_hex(16))
            fields = dict(creds,role="researcher",full_name="Synthetic Doctor",jurisdiction="India",
                          council="Fixture Council",registration_id="000192")
            assert register(client,fields).status_code==303
            with connection(database_url) as db:
                uid = db.execute("SELECT id FROM ecg_accounts.users WHERE username=%s",(creds["username"],)).fetchone()["id"]
            for revision,action in enumerate(("active_match","institutional_contact"),1):
                check = owner.post(f"/admin/credentials/{uid}",data=dict(revision=revision,action=action,
                                   source="synthetic register",reason="controlled fixture",
                                   registry_checked="yes",holder_checked="yes"))
                assert check.status_code==303
            assert form_post(client,"/signin",creds).location=="/dashboard"
            client.environ_base["HTTP_X_CSRF_TOKEN"]=client.get_cookie(CSRF_COOKIE).value
            for dataset in ("ptbxl","mitbih"):
                for part, count in retrain.MINIMUM.items():
                    if dataset == "mitbih" and part == "decision":
                        continue
                    submit(client,owner,dataset,part,count,counter)
                    print(dataset,part,count,"reviewed",flush=True)
            for dataset,config in (("ptbxl","transformer-100"),("mitbih","mitbih-360")):
                path = owner.post("/admin/train",data=dict(config=config)).location
                assert owner.post("/admin/train",data=dict(config=config)).location==path
                assert worker.once()
                with connection(database_url) as db:
                    job = db.execute("SELECT * FROM ecg_accounts.jobs WHERE config=%s",(config,)).fetchone()
                assert job["state"]=="ready",job["failure"]
                report = job["report"]
                print(dataset,"snapshot",job["snapshot"],"baseline",job["baseline_hash"],
                      "candidate",job["artifact"],"test patients",report["protocol"]["patients"]["test"],flush=True)
                assert report["protocol"]["device"]=="cuda:0"
                url = "/api/models/"+dataset+("?candidate=transformer-100-waveform-42" if dataset=="ptbxl" else "")
                def served():
                    return client.get(url).json["model"]["checkpoint_sha256"]
                assert served()==report["lock"]["reference"]
                assert "Frozen baseline and candidate" in owner.get(path).text
                promote=dict(action="promote",reason="staging",release_seq=0,artifact=job["artifact"])
                assert owner.post(path,data=dict(promote,artifact="0"*64)).status_code==409
                assert owner.post(path,data=promote).status_code==303
                assert owner.post(path,data=promote).status_code==409
                assert served()==job["artifact"]
                endpoint = "/api/predict_ecg_"+dataset
                data = dict(source="research_export",example_id="staging",waveform=(io.BytesIO(example(9701,dataset)),"input"))
                if dataset=="ptbxl":
                    os.environ["ECG_WORKFLOW_DIR"] = str(Path("runs/ptbxl/workflow-v1").resolve())
                    assert job["id"] in client.get("/ptbxl.html").text
                    endpoint += "?release="+job["id"]
                    data.update(format="csv",unit="mV",sample_rate_hz="100",input_mode="record")
                else:
                    data.update(format="xml",sample_rate_hz="360",input_mode="presegmented_beat")
                prediction = client.post(endpoint,data=data)
                assert prediction.status_code==200 and prediction.json["model"]["checkpoint_sha256"]==job["artifact"]
                os.environ.pop("ECG_WORKFLOW_DIR",None)
                with connection(database_url) as db:
                    seq=db.execute("SELECT max(seq) AS seq FROM ecg_accounts.releases WHERE config=%s",(config,)).fetchone()["seq"]
                rollback=dict(action="rollback",reason="staging",release_seq=seq)
                assert owner.post(path,data=rollback).status_code==303
                assert owner.post(path,data=rollback).status_code==409
                assert served()==report["lock"]["reference"]
                assert report["promotion"] == "requires_review"
                assert report["results"]["candidate"]["classification"]["patients"] == 10
                print(dataset, "synthetic workflow passed, no performance claim")


if __name__ == "__main__":
    main()
