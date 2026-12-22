"""Private deployment controls that must hold even without a live proxy."""
from datetime import datetime, timezone
from hashlib import sha256
import json
import time

import pytest

from api.account_db import connection
from api.app import app
from api.monitor import backup_ok, summary
from api.operations import check_role, summarize
from api.serve import hosted_boundary
from tests.account_postgres import restricted


def test_hosted_secret_and_origin(monkeypatch):
    origin="https://research.example.org"
    secret="c"*64
    with pytest.raises(ValueError):
        hosted_boundary({"ECG_PROXY_SECRET":secret})
    for token in ("", "x"*64, "a"*63, "d"*64):
        with pytest.raises(ValueError):
            hosted_boundary(dict(ECG_PUBLIC_ORIGIN=origin,ECG_PROXY_SECRET=token,ECG_RECEIPT_SECRET="d"*64))
    for k,v in hosted_boundary(dict(ECG_PUBLIC_ORIGIN=origin,ECG_PROXY_SECRET=secret)).items():
        monkeypatch.setitem(app.config,k,v)
    c=app.test_client()
    def read(base=origin,key=secret,addr="198.51.100.1"):
        return c.get("/signin",base_url=base,headers={"X-ECG-Proxy":key},environ_overrides={"REMOTE_ADDR":addr})
    for invalid in (read(key="wrong"), read(base="http://research.example.org"), read(addr="127.0.0.1"),
                    read(base="https://other.invalid"), read(addr="not-an-ip")):
        assert invalid.status_code==403
        assert secret not in invalid.text
    assert read().status_code==200


def test_html_forms_send_local_origin_and_reject_opaque_origins():
    client = app.test_client()
    assert client.get("/signin").headers["Referrer-Policy"] == "same-origin"
    for origin in ("null", "https://other.invalid"):
        reply = client.post("/signin", headers={"Origin": origin})
        assert reply.status_code == 403
        assert reply.json["error"]["code"] == "origin_not_allowed"
        assert reply.headers["Referrer-Policy"] == "no-referrer"


def test_uncompressed_requests_only():
    reply=app.test_client().post("/signin",headers={"Content-Encoding":"gzip"},data=b"opaque")
    assert reply.status_code==415 and reply.json["error"]["code"]=="unsupported_encoding"
    assert "no-store" in reply.headers["Cache-Control"]
    assert reply.headers["X-Frame-Options"]=="DENY"


def test_role_guards_and_query_limits(account_url):
    for name,group in (("web","ecg_runtime"),("worker","ecg_worker")):
        with connection(restricted(account_url,group),web=name=="web") as db:
            check_role(db,name)
            with pytest.raises(RuntimeError):
                check_role(db,"worker" if name=="web" else "web")
            if name=="web":
                assert db.execute("SHOW lock_timeout").fetchone()["lock_timeout"]=="2s"
                assert db.execute("SHOW statement_timeout").fetchone()["statement_timeout"]=="8s"
    with connection(account_url) as db:
        with pytest.raises(RuntimeError):
            check_role(db,"web")


def test_alerts_across_rotation_and_stale_status(tmp_path,monkeypatch):
    now=int(time.time())
    monkeypatch.setenv("ECG_EVENT_DIR",str(tmp_path))
    assert summary()["alerts"]
    def event(code,age=0):
        return json.dumps(dict(at=now-age,status=code,ms=12000 if code==503 else 100))+"\n"
    (tmp_path/"requests.jsonl.1").write_text(event(401)*8+event(503,360)*10)
    (tmp_path/"requests.jsonl").write_text(event(403)*7+event(503)*5+event(429)*10)
    counts,alerts=summarize(tmp_path,now)
    assert counts["total"]==30 and set(alerts)=={"denied","limited","failed","slow"}
    file=tmp_path/"health.json"
    file.write_text(json.dumps(dict(at=now-450,alerts=[])))
    assert summary()["alerts"]
    file.write_text(json.dumps(dict(at=now,alerts=[])))
    assert not summary()["alerts"]


def test_backup_integrity_age_failure_and_traversal(tmp_path):
    archive=tmp_path/"staging-20261217T120000Z.pg.dpapi"
    archive.write_bytes(b"synthetic")
    now=1797485029.6256106  # Rounds up when converted to a microsecond ISO timestamp.
    state=dict(state="verified",stage="complete",file=archive.name,
               completed=datetime.fromtimestamp(now,timezone.utc).isoformat(),
               sha256=sha256(archive.read_bytes()).hexdigest())
    last=tmp_path/"last-verified.json"
    current=tmp_path/"status.json"
    last.write_text(json.dumps(state))
    current.write_text(json.dumps(state))
    assert backup_ok(tmp_path,now)
    assert not backup_ok(tmp_path,now+37*3600)
    current.write_text(json.dumps(dict(state,state="failed")))
    assert not backup_ok(tmp_path,now)
    current.write_text(json.dumps(state))
    archive.write_bytes(b"changed")
    assert not backup_ok(tmp_path,now)
    last.write_text(json.dumps(dict(state,file="../"+archive.name)))
    assert not backup_ok(tmp_path,now)
