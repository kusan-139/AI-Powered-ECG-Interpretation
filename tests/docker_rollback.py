"""Exercise each actual web image against one disposable, unpublished PostgreSQL instance."""
import base64
import hashlib
import hmac
import json
import os
from pathlib import Path
import secrets
import sys
from unittest.mock import patch

from api.account_db import initialize, connection
from api.accounts import CSRF_COOKIE
from api.app import app
from https_local import ORIGIN, certificate, write_config
from tests.account_postgres import restricted
from tests.account_support import register
from tests.docker_benchmark import cases
from tests.docker_https import PIN, adapter, boundary, session


def main(step):
    if not __debug__ or not Path("/.dockerenv").is_file() or os.getuid() != 10001:
        raise RuntimeError("Use the isolated rollback launcher")
    assert step in ("current", "previous", "restored")
    pwd = os.environ.pop("ECG_CHECK_PASSWORD")
    assert len(pwd) == 48 and all(c in "0123456789abcdef" for c in pwd)
    url = f"postgresql://postgres:{pwd}@127.0.0.1:5432/ecg_test"
    credentials = dict(username="rollback-fixture",
                       password=hmac.digest(pwd.encode(), b"fixture sign in", "sha256").hex())
    if step == "current":
        initialize(url)
        with patch.dict(app.config, ECG_SUPABASE_DB_URL=url):
            result = register(app.test_client(), dict(**credentials, role="researcher",
                              full_name="Fixture Doctor", jurisdiction="India",
                              council="Test Council", registration_id="000fixture"))
            assert result.status_code == 303
        with connection(url) as db:
            db.execute("UPDATE ecg_accounts.credentials SET outcome='identity_proof' WHERE registration_id='000fixture'")
            db.execute("UPDATE ecg_accounts.users SET status='active' WHERE username=%s", (credentials["username"],))
    tls = certificate()
    Path(PIN).write_text(tls["cert"])
    config = dict(ECG_DB_SCHEMA="ecg_accounts", ECG_SUPABASE_DB_URL=restricted(url,"ecg_runtime"),
                  ECG_OWNER_TOTP_SECRET=base64.b32encode(secrets.token_bytes(20)).decode(),
                  ECG_RECEIPT_SECRET=secrets.token_hex(32))
    write_config(config, tls, rehearsal=True)
    boundary()
    client = session()
    send = adapter(client)
    send("/admin", 303)
    page = send("/signin")
    policy = page.headers["Referrer-Policy"]
    assert policy == ("no-referrer" if step == "previous" else "same-origin")
    form = dict(**credentials, csrf=client.cookies[CSRF_COOKIE])
    send("/signin", 403, data=form, headers={"Origin": "null"})
    # Explicit same-origin HTTP tests API compatibility separately from form behavior.
    send("/signin", 303, data=form, headers={"Origin": ORIGIN})
    client.headers.update({"Origin": ORIGIN, "X-CSRF-Token": client.cookies[CSRF_COOKIE]})
    send("/admin", 403)
    checks = {}
    records = cases(client, ORIGIN)
    assert len(records) == 8
    for name, (path, files, fields, expected) in records.items():
        data = send(path, files=files, data=fields).json()
        assert data["model"]["checkpoint_sha256"] == expected
        assert data["input"]["sample_count"] == (200 if name=="mitbih" else int(fields["sample_rate_hz"])*10)
        assert data["scores"]
        checks[name] = expected
        if step == "current" and name == "mitbih":
            form = dict(receipt=data["receipt"], review=json.dumps(dict(retain=True,verdict="unsure",labels={})))
            saved = send("/api/feedback",data=form,files=files).json()
            assert saved["status"] == "pending"
    with connection(url) as db:
        rows = db.execute("SELECT id,request_id,status FROM ecg_accounts.reviews").fetchall()
        assert len(rows) == 1 and rows[0]["status"] == "pending"
        row = rows[0]
    review = send("/api/reviews/"+str(row["id"])).json()
    assert review["status"] == "pending" and str(row["request_id"]) == review["payload"]["request_id"]
    assert review["payload"]["model"]["checkpoint_sha256"] == checks["mitbih"]
    fingerprint = hashlib.sha256(json.dumps(review, sort_keys=True).encode()).hexdigest()
    print("RESULT "+json.dumps(dict(step=step, checkpoints=checks, pending_sha256=fingerprint,
          referrer_policy=policy, opaque_origin_status=403, synthetic=True)), flush=True)


if __name__ == "__main__":
    main(sys.argv[1])
