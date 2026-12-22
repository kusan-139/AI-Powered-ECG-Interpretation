"""Private Compose driver. The first stdout line is piped directly to the settings loader."""
import base64
from concurrent.futures import ThreadPoolExecutor
import hashlib
import json
import os
from pathlib import Path
import secrets
from threading import Barrier
import time
from unittest.mock import patch

import requests

from api.account_db import initialize
from api.accounts import CSRF_COOKIE, SESSION_COOKIE
from api.app import app
from tests.account_postgres import restricted
from tests.account_support import signed_in

BASE = "http://127.0.0.1:8080"


def elapsed(start):
    return round((time.monotonic() - start) * 1000, 2)


def emit(phase, **fields):
    print(json.dumps(dict(phase=phase, **fields)), flush=True)


def provision():
    assert os.getuid() == 10001 and Path("/.dockerenv").exists()
    pwd = os.environ.pop("ECG_CHECK_PASSWORD")
    assert len(pwd) == 48 and all(c in "0123456789abcdef" for c in pwd)
    url = f"postgresql://postgres:{pwd}@127.0.0.1:5432/ecg_test"
    initialize(url)
    clients = []
    with patch.dict(app.config, ECG_SUPABASE_DB_URL=url):
        for _ in range(4):
            user = signed_in(app.test_client())
            http = requests.Session()
            http.trust_env = False
            for name in (SESSION_COOKIE, CSRF_COOKIE):
                http.cookies.set(name, user.get_cookie(name).value)
            http.headers.update({"X-CSRF-Token": http.cookies[CSRF_COOKIE], "Origin": BASE})
            clients.append(http)
    config = dict(ECG_DB_SCHEMA="ecg_accounts", ECG_SUPABASE_DB_URL=restricted(url, "ecg_runtime"),
                  ECG_RECEIPT_SECRET=secrets.token_hex(32),
                  ECG_OWNER_TOTP_SECRET=base64.b32encode(secrets.token_bytes(20)).decode())
    start = time.monotonic()
    print(json.dumps(config), flush=True)
    while elapsed(start) < 240000:
        try:
            r = clients[0].get(BASE+"/api/ready", timeout=3, allow_redirects=False)
            if r.status_code == 200 and r.json()["status"] == "ready":
                emit("ready", ms=elapsed(start))
                return clients
        except requests.ConnectionError:
            pass
        time.sleep(.1)
    raise TimeoutError("Startup deadline exceeded")


def cases(http, base=BASE, *, windows_root=None):
    def get(path):
        response = http.get(base+path, timeout=35, allow_redirects=False)
        assert response.status_code == 200
        return response.json()

    specs = get("/api/workflow")
    assert len(specs) == 7 and all(s["available"] for s in specs)
    records = {}
    for s in specs:
        name, rate = s["name"], s["rate"]
        path = f"/api/predict_ecg_ptbxl?architecture={s['architecture']}&rate={rate}"
        if not s["default"]:
            path += "&mode="+s["mode"]
        if windows_root:
            raw = (windows_root / ("runs/phase6-smoke/ptbxl.csv" if rate == 100 else ".runtime/ptbxl-500.csv")).read_bytes()
        else:
            raw = Path("/fixtures/ptbxl.csv" if rate == 100 else "/fixtures/ptbxl-500.csv").read_bytes()
        form = dict(source="research_export", format="csv", unit="mV", input_mode="record",
                    sample_rate_hz=str(rate), example_id="capacity")
        if s["fields"]:
            context = dict(age=55, sex=1, weight=68)
            if "height" in s["fields"]:
                context.update(height=None, weight=None)
            form["context"] = json.dumps(context)
        records[name] = (path, {"waveform": ("ecg.csv", raw)}, form, get("/api/workflow/"+name)["checkpoint"])
    beat = (windows_root/"runs/phase6-smoke/mitbih.xml" if windows_root else Path("/fixtures/mitbih.xml")).read_bytes()
    form = dict(source="research_export", format="xml", sample_rate_hz="360", example_id="capacity",
                input_mode="presegmented_beat")
    checkpoint = (windows_root/"runs/mitbih/benchmark-v1/fitted/seed-42/checkpoint.pth"
                  if windows_root else os.environ["ECG_MITBIH_CHECKPOINT"])
    with open(checkpoint, "rb") as stream:
        digest = hashlib.file_digest(stream, "sha256").hexdigest()
    records["mitbih"] = ("/api/predict_ecg_mitbih", {"waveform": ("beat.xml", beat)}, form,
                         digest)
    return records


def run():
    clients = provision()
    records = cases(clients[0])
    emit("inputs", checkpoints={k: v[-1] for k, v in records.items()},
         files={k: hashlib.sha256(v[1]["waveform"][1]).hexdigest() for k, v in records.items()})

    def post(i, name, phase, gate=None, receipt=None):
        path, files, form, expected = records[name]
        if phase == "compare":
            path += "&compare=1"
        if receipt:
            path = "/api/explain"
            form = dict(receipt=receipt, method="ig", label="NORM")
        if gate:
            gate.wait(timeout=10)
        start = time.monotonic()
        r = clients[i].post(BASE+path, files=files, data=form, timeout=40, allow_redirects=False)
        ms = elapsed(start)
        data = r.json()
        if r.status_code != 200:
            code = data["error"]["code"]
            assert code in ("processing_busy", "processing_timeout", "rate_limit")
            if code != "processing_timeout":
                assert int(r.headers["Retry-After"]) > 0
            emit(phase, name=name, ms=ms, status=r.status_code, error=code)
            return None
        if receipt:
            assert data["checkpoint"] == expected
        else:
            assert data["model"]["checkpoint_sha256"] == expected and data["scores"]
            assert data["input"]["sample_count"] == (200 if name == "mitbih" else int(form["sample_rate_hz"])*10)
            if name != "mitbih":
                assert data["model"]["candidate"] == name
            if phase == "compare":
                assert len(data["comparisons"]) >= 2
                assert all(c["lineage"]["raw_input_sha256"] == data["lineage"]["raw_input_sha256"]
                           for c in data["comparisons"])
        emit(phase, name=name, ms=ms, status=200)
        return data

    explain = None
    for j in range(5):
        for i, name in enumerate(records):
            data = post(i % 4, name, "first" if j == 0 else "warm")
            if data and name != "mitbih" and "ig" in data["model"]["methods"]:
                explain = (i % 4, name, data["receipt"])
    if explain:
        post(explain[0], explain[1], "ig", receipt=explain[2])
    for rate in (100, 500):
        post(0, next(k for k in records if k.startswith(f"transformer-{rate}-")), "compare")
    heavy = next(k for k in records if k.startswith("bilstm-500-waveform"))
    with ThreadPoolExecutor(4) as pool:
        for size in (2, 4):
            for _ in range(3):
                gate = Barrier(size)
                batch = [pool.submit(post, i, heavy, f"parallel{size}", gate) for i in range(size)]
                for task in batch:
                    task.result()
    assert clients[0].get(BASE+"/api/ready", timeout=10).json()["status"] == "ready"
    assert post(1, "mitbih", "recovery")
    # Exercise real shared quotas separately, allowing a fixed-minute rollover.
    for _ in range(13):
        r = clients[0].post(BASE+"/api/chat", json={"question":"upload CSV"}, timeout=10)
        if r.status_code == 429:
            assert int(r.headers["Retry-After"]) > 0
            emit("complete", quota=r.status_code, retry=True)
            return
        assert r.status_code == 200
    raise AssertionError("Quota check did not trigger")


if __name__ == "__main__":
    if not __debug__:
        raise RuntimeError("Assertions are required")
    run()
