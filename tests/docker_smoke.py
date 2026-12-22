"""Disposable Compose-only checks, isolated from the live app and all hosted databases."""
import base64
import json
import os
from pathlib import Path
import secrets
import subprocess
import sys
import time
from unittest.mock import patch

import requests

from api.account_db import initialize
from api.accounts import CSRF_COOKIE, SESSION_COOKIE
from api.app import app
from tests.account_postgres import restricted
from tests.account_support import signed_in
from tests.owner_support import owner_client


def session(client=None):
    http = requests.Session()
    http.trust_env = False
    if client:
        for name in (SESSION_COOKIE, CSRF_COOKIE):
            http.cookies.set(name, client.get_cookie(name).value)
        http.headers.update({"X-CSRF-Token":http.cookies[CSRF_COOKIE],"Origin":"http://127.0.0.1:8080"})
    def send(path, status=200, **kwargs):
        r=http.request("POST" if kwargs else "GET","http://127.0.0.1:8080"+path,
                       timeout=35,allow_redirects=False,**kwargs)
        assert r.status_code==status,(path,r.status_code)
        return r
    return send


def verify(public, owner, researcher, patient):
    assert public("/signin").headers["Referrer-Policy"]=="same-origin"
    public("/admin",303)
    public("/api/chat",401,json={"question":"csv"})
    patient("/admin",403)
    researcher("/admin",403)
    assert "Owner dashboard" in owner("/admin").text
    assert "no-store" in researcher("/ptbxl.html").headers["Cache-Control"]
    assert "Local" in patient("/api/chat",json={"question":"upload CSV"}).json()["mode"]
    assert "Submitting a review" not in patient("/help").text
    assert "Submitting a review" in researcher("/help").text
    print("Anonymous, owner MFA, researcher, patient and private help checks passed")
    catalog=public("/api/workflow").json()
    assert len(catalog)==7 and sum(c["default"] for c in catalog)==6
    explained=False
    for spec in catalog:
        assert spec["available"],spec["name"]
        rate=spec["rate"]
        path="/api/predict_ecg_ptbxl?architecture="+spec["architecture"]+"&rate="+str(rate)
        if not spec["default"]:
            path+="&mode="+spec["mode"]
        raw=Path("/fixtures/ptbxl.csv" if rate==100 else "/fixtures/ptbxl-500.csv").read_bytes()
        fields=dict(source="research_export",format="csv",unit="mV",input_mode="record",
                    sample_rate_hz=str(rate),example_id="container")
        if spec["fields"]:
            context=dict(age=55,sex=1,weight=68)
            if "height" in spec["fields"]:
                context.update(height=None,weight=None)
            fields["context"]=json.dumps(context)
        files={"waveform":("test.csv",raw)}
        result=researcher(path+"&compare=1",files=files,data=fields).json()
        report=public("/api/workflow/"+spec["name"]).json()
        assert result["model"]["checkpoint_sha256"]==report["checkpoint"]
        assert result["model"]["candidate"]==spec["name"]
        assert result["input"]["sample_count"]==10*rate and len(result["scores"])==5
        assert len(result["comparisons"])>=2
        assert all(c["lineage"]["raw_input_sha256"]==result["lineage"]["raw_input_sha256"]
                   for c in result["comparisons"])
        if not explained and "ig" in result["model"]["methods"]:
            explanation=researcher("/api/explain",files=files,
                          data=dict(method="ig",label="NORM",receipt=result["receipt"])).json()
            assert explanation["request_id"]==result["request_id"]
            assert explanation["checkpoint"]==report["checkpoint"]
            explained=True
        print("Passed",spec["name"],report["checkpoint"])
    assert explained
    files={"waveform":("beat.xml",Path("/fixtures/mitbih.xml").read_bytes())}
    form=dict(source="research_export",format="xml",sample_rate_hz="360",example_id="beat",
              input_mode="presegmented_beat")
    path="/api/predict_ecg_mitbih"
    beat=researcher(path,files=files,data=form).json()
    assert beat["input"]["sample_count"]==200 and beat["scores"]
    simple=patient(path,files=files,data=form).json()
    assert "scores" not in simple and "receipt" not in simple
    data=dict(receipt=beat["receipt"],review=json.dumps(dict(retain=True,verdict="incorrect",labels={"beat":"N"})))
    patient("/api/feedback",403,data=data,files=files)
    result=researcher("/api/feedback",data=data,files=files).json()
    assert result["status"]=="pending" and researcher("/api/feedback",data=data,files=files).json()==result
    assert researcher("/api/reviews/"+result["review_id"]).json()["payload"]["request_id"]==beat["request_id"]
    print("Attribution, XML, patient filtering, signed feedback and idempotency passed")


def main():
    if not __debug__ or not Path("/.dockerenv").exists() or os.getuid()!=10001:
        raise RuntimeError("Run with the private test Compose override")
    assert all(not Path(p).exists() for p in (".env",".runtime","data","prepared","/run/secrets/web.json"))
    assert os.statvfs("/app").f_flag & os.ST_RDONLY
    assert os.statvfs("/app/runs/ptbxl/workflow-v1").f_flag & os.ST_RDONLY
    pwd=os.environ.pop("ECG_CHECK_PASSWORD")
    assert len(pwd)==48 and all(c in "0123456789abcdef" for c in pwd)
    url=f"postgresql://postgres:{pwd}@127.0.0.1:5432/ecg_test"
    initialize(url)
    otp=base64.b32encode(secrets.token_bytes(20)).decode()
    with patch.dict(app.config,ECG_SUPABASE_DB_URL=url),patch.dict(os.environ,ECG_OWNER_TOTP_SECRET=otp):
        researcher=session(signed_in(app.test_client()))
        patient=session(signed_in(app.test_client(),"patient"))
        owner=session(owner_client(app,url))
    config=dict(ECG_DB_SCHEMA="ecg_accounts",ECG_SUPABASE_DB_URL=restricted(url,"ecg_runtime"),
                ECG_RECEIPT_SECRET=secrets.token_hex(32),ECG_OWNER_TOTP_SECRET=otp)
    launch=[sys.executable,"-m","api.container_web"]
    subprocess.run(launch+["--provision"],input=json.dumps(config).encode(),check=True)
    web=subprocess.Popen(launch)
    try:
        public=session()
        for _ in range(180):
            if web.poll() is not None:
                raise RuntimeError("Container web server exited")
            try:
                assert public("/api/ready").json()["status"]=="ready"
                break
            except requests.ConnectionError:
                time.sleep(.5)
        else:
            raise RuntimeError("No ready model server")
        assert not Path("/run/ecg/web.json").exists()
        verify(public,owner,researcher,patient)
    finally:
        web.terminate()
        web.wait(timeout=15)


if __name__=="__main__":
    main()
