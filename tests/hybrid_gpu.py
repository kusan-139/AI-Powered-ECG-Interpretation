"""Exercise Windows CUDA -> an isolated, restricted Docker database and HTTPS site."""
import base64
from contextlib import contextmanager
import itertools
import json
import os
from pathlib import Path
import secrets
import subprocess
import sys
from tempfile import TemporaryDirectory
import time
from unittest.mock import patch

import requests
import torch

from api import worker
from api.account_db import connection, initialize
from api.accounts import CSRF_COOKIE, SESSION_COOKIE
from api.app import app
from api.batches import CONFIGS
from docker.https_local import ORIGIN, certificate
from src.study import retrain
from src.utils.provenance import digest_file
from tests.account_postgres import restricted
from tests.account_support import signed_in
from tests.feedback_smoke import submit, example
from tests.owner_support import owner_client

ROOT = Path(__file__).resolve().parents[1]


def cuda_environment():
    # Keep the fixture generator on CPU. Only the short-lived preflight and worker
    # processes should load the CUDA libraries and own a GPU context.
    env = {k:v for k,v in os.environ.items() if not k.startswith("ECG_")}
    env["PYTHONPATH"] = str(ROOT/".runtime/cuda")
    return env


@contextmanager
def isolated_stack(name, password):
    def compose(action, data=None):
        payload = password + "\n" + (json.dumps(data) if data else "")
        command = ["wsl.exe","-d","ECG-Docker-D","--cd",str(ROOT),"--exec","sh","docker/hybrid.sh",name,action,os.environ["ECG_TEST_FOLDER"]]
        result = subprocess.run(command,input=payload.encode(),stdout=subprocess.PIPE,check=True,timeout=180)
        return result.stdout.decode().strip().splitlines()
    try:
        ports = compose("db")
        assert len(ports) == 2 and all(p.startswith("127.0.0.1:") for p in ports)
        db, web = (int(p.split(":")[1]) for p in ports)
        assert db != web and min(db,web)>1024
        yield f"postgresql://postgres:{password}@127.0.0.1:{db}/ecg_test", f"https://localhost:{web}", compose
    finally:
        compose("down")


def https(client, base, pin):
    session = requests.Session()
    session.trust_env = False
    session.verify = str(pin)
    session.headers.update({"Host":"localhost:8443","Origin":ORIGIN,
                            "X-CSRF-Token":client.get_cookie(CSRF_COOKIE).value})
    for key in (CSRF_COOKIE,SESSION_COOKIE):
        session.cookies.set(key,client.get_cookie(key).value,secure=True)

    def send(path, status=200, **fields):
        for attempt in range(2):
            r = session.request("POST" if fields else "GET", base+path, timeout=35,
                                allow_redirects=False, **fields)
            if r.status_code==429 and attempt==0:
                time.sleep(min(61, int(r.headers["Retry-After"])+1))
                continue
            assert r.status_code==status,(path,r.status_code,status)
            return r
    return send


def verify_release(job, owner, researcher, url):
    dataset, rate, arch = CONFIGS[job["config"]]
    artifact = job["artifact"]
    path = "/admin/jobs/"+job["id"]
    multi = dataset=="ptbxl"
    query = "?release="+job["id"] if multi else ""
    def inactive():
        if multi:
            researcher("/api/models/ptbxl"+query,409)
        else:
            assert researcher("/api/models/mitbih").json()["model"]["checkpoint_sha256"]==job["baseline_hash"]
    inactive()
    assert "Frozen baseline and candidate" in owner(path).text
    promote = dict(action="promote",reason="synthetic rehearsal",release_seq=0,artifact=artifact)
    owner(path,409,data=dict(promote,artifact="0"*64))
    owner(path,303,data=promote)
    form = dict(source="research_export",example_id="hybrid",format="csv" if multi else "xml",
                sample_rate_hz=str(rate),input_mode="record" if multi else "presegmented_beat")
    if multi:
        form.update(unit="mV")
    result = researcher("/api/predict_ecg_"+dataset+query, data=form,
                        files={"waveform":("fixture",example(9701,dataset,rate))}).json()
    assert result["model"]["checkpoint_sha256"]==artifact and len(result["scores"])==5
    assert result["input"]["sample_count"]==(10*rate if multi else 200)
    with connection(url) as db:
        seq = db.execute("SELECT max(seq) AS seq FROM ecg_accounts.releases WHERE config=%s",
                         (job["config"],)).fetchone()["seq"]
    owner(path,303,data=dict(action="rollback",reason="synthetic rollback",release_seq=seq))
    inactive()


def rehearse(folder, url, base, compose, training_key):
    initialize(url)
    runtime = restricted(url,"ecg_runtime")
    worker_url = restricted(url,"ecg_worker")
    tls = certificate()
    pin = folder/"localhost.crt"
    pin.write_text(tls["cert"])
    config = dict(ECG_DB_SCHEMA="ecg_accounts",ECG_RECEIPT_SECRET=secrets.token_hex(32),
                  ECG_OWNER_TOTP_SECRET=base64.b32encode(secrets.token_bytes(20)).decode(),
                  ECG_SUPABASE_DB_URL=runtime.split("@")[0]+"@127.0.0.1:5432/ecg_test")
    compose("web",dict(config=config,tls=tls))
    os.environ.update(config,ECG_WORKER_DB_URL=worker_url,ECG_TRAINING_SECRET=training_key,
                      ECG_STUDY_DIR=str(retrain.ROOT.resolve()),ECG_CANDIDATE_DIR=str(folder/"candidates"))
    os.environ["ECG_SUPABASE_DB_URL"]=runtime
    app.config["ECG_SUPABASE_DB_URL"]=url
    owner = owner_client(app,url)
    reviewer = signed_in(app.test_client())
    app.config["ECG_SUPABASE_DB_URL"]=runtime
    review_http = https(reviewer,base,pin)
    admin_http = https(owner,base,pin)
    for _ in range(60):
        try:
            r = review_http("/api/workflow")
            assert len(r.json())==7
            break
        except (requests.ConnectionError,AssertionError):
            time.sleep(1)
    else:
        raise RuntimeError("Isolated Docker web startup failed")
    # Application forms use synthetic sessions. No hosted application or staging key is involved.
    counter = itertools.count()
    for dataset,rate in (("ptbxl",100),("ptbxl",500),("mitbih",360)):
        for part,count in retrain.MINIMUM.items():
            if dataset=="mitbih" and part=="decision":
                continue
            submit(reviewer,owner,dataset,part,count,counter,rate)
        print("Approved synthetic fixtures:",dataset,rate,flush=True)
    inventory = worker.inspect_queue()
    assert not inventory["jobs"] and all(not v["blocked"] for v in inventory["coverage"].values())
    jobs = {}
    for config_name in CONFIGS:
        print("Requesting",config_name,flush=True)
        path = admin_http("/admin/train",303,data={"config":config_name}).headers["Location"]
        job_id = path.split("/")[-1]
        # Use the normal CLI, keeping the web connection, receipt and owner secrets out.
        env = cuda_environment()
        env.update(ECG_DB_SCHEMA="ecg_accounts",ECG_WORKER_DB_URL=worker_url,
                   ECG_TRAINING_SECRET=training_key,ECG_CANDIDATE_DIR=str(folder/"candidates"))
        subprocess.run([sys.executable,"-m","api.worker","--device","cuda:0","--once"],
                       env=env,check=True,timeout=300)
        with connection(url) as db:
            job = db.execute("SELECT * FROM ecg_accounts.jobs WHERE id=%s",(job_id,)).fetchone()
        assert job["state"]=="ready",(config_name,job["failure"])
        assert job["config"]==config_name and job["attempts"]==1
        report = job["report"]
        runtime_info = report["runtime"]
        assert report["promotion"]=="requires_review" and report["protocol"]["patients"]["test"]==10
        assert runtime_info["device"]=="cuda:0" and runtime_info["training_batches"]==2
        assert runtime_info["peak_allocated_bytes"]>0 and runtime_info["deterministic"]
        verify_release(job,admin_http,review_http,url)
        jobs[config_name]=dict(runtime=runtime_info,snapshot=job["snapshot"],artifact=job["artifact"],
                               patients=report["protocol"]["patients"],seed=report["protocol"]["seed"],
                               baseline=job["baseline_hash"],selected_epoch=report["selected_epoch"],
                               promoted_in_fixture=True,rollback=True)
        print("GPU training, HTTPS prediction and rollback passed:",config_name,flush=True)
    assert worker.inspect_queue()["jobs"]=={"ready":7}
    return jobs


def main():
    if not __debug__ or ROOT.drive.upper()!="D:" or Path.cwd()!=ROOT:
        raise RuntimeError("Run from the project on D with assertions enabled")
    forbidden = {"ECG_WORKER_DB_URL","ECG_SUPABASE_DB_URL","ECG_TRAINING_SECRET","ECG_DB_SCHEMA",
                 "ECG_MIGRATION_DB_URL","ECG_WORKFLOW_DIR","ECG_RECEIPT_SECRET"}
    if forbidden.intersection(os.environ):
        raise RuntimeError("Use the isolated rehearsal launcher")
    check = subprocess.run([sys.executable,"-m","src.study.device","--device","cuda:0"],
                           env=cuda_environment(),check=True,stdout=subprocess.PIPE,timeout=90)
    gpu = json.loads(check.stdout.splitlines()[-1])
    assert gpu["device"]=="cuda:0" and gpu["backward"]
    print("GPU verified",gpu["devices"][0]["name"],gpu["torch"],flush=True)
    torch.set_num_threads(2)
    name = "gpu-"+secrets.token_hex(8)
    print("Synthetic only:",name,flush=True)
    with TemporaryDirectory(dir=ROOT/".runtime/tmp",prefix="hybrid-") as temp:
        folder = Path(temp)/name
        # Bind the fresh directory, never the private staging candidate store.
        (folder/"candidates").mkdir(parents=True)
        with patch.dict(os.environ,ECG_TEST_FOLDER=Path(temp).name):
            with isolated_stack(name,secrets.token_hex(24)) as args:
                jobs = rehearse(folder,*args,secrets.token_hex(32))
    reports = ROOT/".runtime/docker/reports"
    output = reports/(name+".json")
    result = dict(version=2,synthetic=True,gpu=gpu,jobs=jobs,worker="api.worker --device cuda:0 --once",
                  web_image=(reports/"verified-image.txt").read_text().strip(),
                  https_identity=digest_file(reports/"verified-https.txt"))
    with output.open("x") as out:
        json.dump(result,out,indent=2)
    print("Synthetic evidence only:",output,digest_file(output))


if __name__=="__main__":
    main()
