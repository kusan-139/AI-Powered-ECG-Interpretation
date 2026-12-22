"""Exercise the real Waitress UI with disposable PostgreSQL and synthetic accounts."""
import base64
from contextlib import closing
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import secrets
import subprocess
from tempfile import TemporaryDirectory
from threading import Thread
from urllib.parse import urlsplit
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
LOCAL = ROOT / ".runtime"


def seed(app, url, password):
    from api.account_db import connection
    from tests.account_support import register
    from werkzeug.security import generate_password_hash
    if urlsplit(url).hostname != "127.0.0.1":
        raise RuntimeError("Only a disposable local database is permitted")
    with patch.dict(app.config, ECG_SUPABASE_DB_URL=url):
        for role in ("patient", "researcher", "pending"):
            form = dict(username="fixture-" + role, password=password, full_name="Fixture Doctor",
                        jurisdiction="India", council="Fixture Council", registration_id="000" + role,
                        role="patient" if role == "patient" else "researcher")
            if register(app.test_client(), form).status_code != 303:
                raise RuntimeError("Disposable registration failed")
    with connection(url) as db:
        db.execute("UPDATE ecg_accounts.credentials SET outcome='identity_proof' WHERE registration_id='000researcher'")
        db.execute("UPDATE ecg_accounts.users SET status='active' WHERE username='fixture-researcher'")
        db.execute("INSERT INTO ecg_accounts.users(username,password_hash,role,status) "
                   "VALUES('fixture-owner',%s,'owner','active')", (generate_password_hash(password),))


def main():
    if not __debug__ or ROOT.drive.lower() != "d:" or Path.cwd() != ROOT:
        raise RuntimeError("Use the D-drive project root")
    for key in list(os.environ):
        if key.startswith(("ECG_", "SUPABASE_", "GEMINI_", "GOOGLE_", "PG")):
            del os.environ[key]
    from tests.account_postgres import restricted, temporary_accounts
    with temporary_accounts() as url, TemporaryDirectory(dir=LOCAL/"tmp", prefix="edge-fixture-") as tmp:
        password, otp = secrets.token_hex(20), secrets.token_bytes(20)
        os.environ.update(ECG_SUPABASE_DB_URL=restricted(url,"ecg_runtime"),
                          ECG_RECEIPT_SECRET=secrets.token_hex(32),
                          ECG_OWNER_TOTP_SECRET=base64.b32encode(otp).decode(),
                          ECG_PROCESSING_TIMEOUT_SECONDS="25", ECG_EVENT_DIR=tmp,
                          ECG_CANDIDATE_DIR=tmp)
        for dataset in ("ptbxl","mitbih"):
            os.environ["ECG_" + dataset.upper() + "_CHECKPOINT"] = str(
                ROOT / "runs" / dataset / "benchmark-v1/fitted/seed-42/checkpoint.pth")
        from api.serve import app, build_server
        seed(app, url, password)
        env = {k:v for k,v in os.environ.items() if not k.startswith(("ECG_", "NODE_", "DEBUG", "PWDEBUG"))}
        env.update(TEMP=tmp, TMP=tmp, TMPDIR=tmp, PLAYWRIGHT_BROWSERS_PATH=str(LOCAL/"browser-test/browsers"))
        with closing(build_server(0)) as server:
            Thread(target=server.run, daemon=True).start()
            payload = dict(port=int(server.effective_port), password=password, key=otp.hex(), tmp=tmp)
            result = subprocess.run([LOCAL/"node/node.exe","tests/browser/check.cjs"], env=env,
                                    input=json.dumps(payload), text=True, stdout=subprocess.PIPE, timeout=240)
            if result.returncode:
                raise RuntimeError("Browser checks failed")
            evidence = json.loads(result.stdout)
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S%fZ")
    path = LOCAL / "docker/reports" / ("browser-" + stamp + ".json")
    from src.utils.provenance import digest_file
    sources = {name: digest_file(ROOT / name) for name in
               ("api/policy.py", "tests/browser/check.cjs", "tests/private_browser.py",
                "tests/browser/package-lock.json")}
    with path.open("x", encoding="ascii") as out:
        json.dump(dict(synthetic=True, checked_utc=stamp, sources=sources, **evidence), out, indent=2)
    print(path)


if __name__ == "__main__":
    main()
