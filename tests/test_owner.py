import os
import sys
from unittest.mock import patch

from api.app import app
from api.account_db import connection
from api.owner import main
from tests.account_postgres import temporary_accounts, restricted
from tests.account_support import form_post


def test_provision_replay_and_expiry(monkeypatch):
    with temporary_accounts() as url:
        monkeypatch.setenv("ECG_OWNER_TOTP_SECRET","GEZDGNBVGY3TQOJQGEZDGNBVGY3TQOJQ")
        monkeypatch.setenv("ECG_MIGRATION_DB_URL",url)
        password = os.urandom(20).hex()
        with patch.object(sys,"argv",["api.owner","owner-test"]),patch("api.owner.time",return_value=59), \
                patch("api.owner.getpass",side_effect=[password,password,"287082"]):
            main()
        monkeypatch.setitem(app.config,"ECG_SUPABASE_DB_URL",restricted(url,"ecg_runtime"))
        credentials = dict(username="owner-test",password=password,otp="287082")
        with connection(url) as db:
            db.execute("UPDATE ecg_accounts.users SET owner_email='owner@example.org' WHERE role='owner'")
        with patch("api.owner.time",return_value=59):
            assert form_post(app.test_client(),"/signin",credentials).status_code==401
        client = app.test_client()
        credentials["username"] = "Owner@example.org"
        assert form_post(client,"/signin",dict(credentials,otp="")).status_code==401
        with patch("api.owner.time",return_value=1111111109):
            assert form_post(client,"/signin",dict(credentials,otp="081804")).location=="/admin"
        assert client.get("/admin/credentials").status_code==200
        with connection(url) as db:
            db.execute("UPDATE ecg_accounts.sessions SET authenticated_at=authenticated_at-700")
        assert client.get("/admin/credentials").status_code==403
        assert client.post("/admin/train").json["error"]["code"]=="reauth_required"
