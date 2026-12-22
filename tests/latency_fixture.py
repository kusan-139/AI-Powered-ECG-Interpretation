"""Provision temporary researcher accounts in the isolated test cluster only."""
import base64
import os
from pathlib import Path
import secrets
from unittest.mock import patch

from api.account_db import connection, initialize
from api.app import app
from https_local import certificate, write_config
from tests.account_postgres import restricted
from tests.account_support import register
from tests.docker_https import PIN, boundary


if __name__ == "__main__":
    if not __debug__ or not Path("/.dockerenv").is_file() or os.getuid() != 10001:
        raise RuntimeError("Run only in the timing fixture")
    url = "postgresql://postgres:" + os.environ.pop("ECG_CHECK_PASSWORD") + "@127.0.0.1:5432/ecg_test"
    password = input()
    assert len(password) == 48
    initialize(url)
    with patch.dict(app.config, ECG_SUPABASE_DB_URL=url):
        for i in range(4):
            form = dict(username=f"timing-{i}", password=password, role="researcher", full_name="Test Doctor",
                        council="Test Council", jurisdiction="India", registration_id=f"000timing{i}")
            assert register(app.test_client(), form).status_code == 303
            with connection(url) as db:
                db.execute("UPDATE ecg_accounts.credentials SET outcome='identity_proof' WHERE registration_id=%s",
                           (form["registration_id"],))
                db.execute("UPDATE ecg_accounts.users SET status='active' WHERE username=%s", (form["username"],))
    tls = certificate()
    Path(PIN).write_text(tls["cert"])
    config = dict(ECG_DB_SCHEMA="ecg_accounts", ECG_SUPABASE_DB_URL=restricted(url,"ecg_runtime"),
                  ECG_OWNER_TOTP_SECRET=base64.b32encode(secrets.token_bytes(20)).decode(),
                  ECG_RECEIPT_SECRET=secrets.token_hex(32))
    write_config(config, tls, rehearsal=True)
    boundary()
    print("PIN", base64.b64encode(tls["cert"].encode()).decode(), flush=True)
