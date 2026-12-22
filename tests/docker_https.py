"""Disposable accounts and strict TLS client for the private Docker gateway."""
import base64
import json
import os
from pathlib import Path
import secrets
import time
from unittest.mock import patch

import requests

from api.account_db import initialize
from api.accounts import CSRF_COOKIE, SESSION_COOKIE
from api.app import app
from https_local import ORIGIN, certificate, write_config
from tests.account_postgres import restricted
from tests.account_support import signed_in
from tests.capacity_report import latency
from tests.docker_benchmark import cases
from tests.docker_smoke import verify
from tests.owner_support import owner_client

PIN = "/tmp/localhost.crt"


def session(user=None):
    s = requests.Session()
    s.trust_env = False
    s.verify = PIN
    if user:
        for key in (CSRF_COOKIE, SESSION_COOKIE):
            s.cookies.set(key, user.get_cookie(key).value, secure=True)
        s.headers.update({"X-CSRF-Token":s.cookies[CSRF_COOKIE], "Origin":ORIGIN})
    return s


def adapter(s):
    def send(path, status=200, **kwargs):
        time.sleep(.12)
        r = s.request("POST" if kwargs else "GET", ORIGIN+path, timeout=35, allow_redirects=False, **kwargs)
        assert r.status_code == status, (path, r.status_code)
        return r
    return send


def boundary():
    raw = requests.Session()
    raw.trust_env = False
    for _ in range(90):
        try:
            if raw.get("http://127.0.0.1:8080/api/ready", timeout=3).json()["status"] == "ready":
                break
        except requests.ConnectionError:
            pass
        time.sleep(1)
    else:
        raise TimeoutError("Waiting for web")
    assert raw.get("http://127.0.0.1:8080/signin", timeout=5).status_code == 403
    try:
        raw.get(ORIGIN+"/signin", timeout=5)
    except requests.exceptions.SSLError:
        pass
    else:
        raise AssertionError("Unpinned rehearsal certificate should not be trusted")
    http = session()
    def send(path, code, method="GET", **kwargs):
        r = http.request(method, ORIGIN+path, timeout=10, allow_redirects=False, **kwargs)
        assert r.status_code == code, (path, r.status_code)
        return r
    send("/signin",403,headers={"Host":"other.invalid"})
    send("/signin",405,"PUT")
    send("/signin",415,"POST",headers={"Content-Encoding":"gzip"})
    send("/signin",413,"POST",data=b"x"*(4*1024*1024+1))
    for probe in ("health","live","ready"):
        send("/api/"+probe,404)
    page = send("/signin",200,headers={"X-ECG-Proxy":"wrong","X-Forwarded-Proto":"http",
                                      "X-Forwarded-For":"127.0.0.1"})
    assert all(s in page.headers["Set-Cookie"] for s in ("Secure","HttpOnly","SameSite=Lax"))
    assert "no-store" in page.headers["Cache-Control"] and "max-age=" in page.headers["Strict-Transport-Security"]
    assert "frame-ancestors 'none'" in page.headers["Content-Security-Policy"]
    send("/signin",403,"POST",data={"csrf":"wrong"})
    send("/signin",403,"POST",headers={"Origin":"https://other.invalid"})
    print("TLS, host, cookies, CSRF, hidden probes, direct denial, 413 and 415 passed", flush=True)


def sustained(clients):
    # One start per second, spread across four real sessions. Stay below normal per-minute quotas.
    records = cases(clients[0], ORIGIN)
    assert len(records) == 8
    timings = []
    start = time.monotonic()
    for i in range(120):
        time.sleep(max(0, start+i-time.monotonic()))
        name = list(records)[i%8]
        path, files, form, expected = records[name]
        before = time.monotonic()
        r = clients[(i+i//8)%4].post(ORIGIN+path,files=files,data=form,timeout=35,allow_redirects=False)
        timings.append(round((time.monotonic()-before)*1000,2))
        assert r.status_code == 200, (i, name, r.status_code)
        data = r.json()
        assert data["model"]["checkpoint_sha256"] == expected and data["scores"]
        assert data["input"]["sample_count"] == (200 if name=="mitbih" else int(form["sample_rate_hz"])*10)
        if (i+1)%30 == 0:
            print("Completed",i+1,"TLS requests",flush=True)
    seconds = time.monotonic()-start
    assert 119 <= seconds <= 130, "Sustained traffic fell behind schedule"
    return dict(seconds=round(seconds,2),requests=len(timings),**latency(timings),
                checkpoints={k:v[3] for k,v in records.items()},elapsed_ms=timings)


def main():
    if not __debug__ or os.getuid()!=10001 or not Path("/.dockerenv").exists():
        raise RuntimeError("Use the HTTPS Compose test")
    pwd = os.environ.pop("ECG_CHECK_PASSWORD")
    assert len(pwd)==48 and all(c in "0123456789abcdef" for c in pwd)
    url = f"postgresql://postgres:{pwd}@127.0.0.1:5432/ecg_test"
    initialize(url)
    otp = base64.b32encode(secrets.token_bytes(20)).decode()
    with patch.dict(app.config,ECG_SUPABASE_DB_URL=url),patch.dict(os.environ,ECG_OWNER_TOTP_SECRET=otp):
        researchers = [session(signed_in(app.test_client())) for _ in range(4)]
        patient = session(signed_in(app.test_client(),"patient"))
        owner = session(owner_client(app,url))
    tls = certificate()
    Path(PIN).write_text(tls["cert"])
    config = dict(ECG_DB_SCHEMA="ecg_accounts",ECG_SUPABASE_DB_URL=restricted(url,"ecg_runtime"),
                  ECG_OWNER_TOTP_SECRET=otp,ECG_RECEIPT_SECRET=secrets.token_hex(32))
    write_config(config,tls,rehearsal=True)
    boundary()
    verify(*map(adapter, (session(),owner,researchers[0],patient)))
    report = sustained(researchers)
    for _ in range(13):
        r = researchers[0].post(ORIGIN+"/api/chat",json={"question":"upload CSV"},timeout=10)
        if r.status_code == 429:
            assert r.json()["error"]["code"] == "rate_limit" and int(r.headers["Retry-After"])>0
            break
        assert r.status_code==200
    else:
        raise AssertionError("Application quota")
    client = session()
    for _ in range(55):
        r = client.get(ORIGIN+"/favicon.ico",timeout=10)
        if r.status_code==429:
            assert r.headers["Retry-After"]=="5"
            break
    else:
        raise AssertionError("Gateway quota")
    time.sleep(3)
    assert client.get(ORIGIN+"/signin",timeout=8).status_code==200
    print("RESULT", json.dumps(report,separators=(",",":")))


if __name__ == "__main__":
    main()
