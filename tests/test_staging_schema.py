import os
from unittest.mock import patch

import pytest
from flask import Flask
from waitress.adjustments import Adjustments

from api.account_db import connection, initialize
from tests.account_postgres import restricted


@pytest.mark.parametrize("public", [False, True])
def test_waitress_proxy_settings(account_url, monkeypatch, public):
    from api import serve

    monkeypatch.setenv("ECG_SUPABASE_DB_URL", restricted(account_url, "ecg_runtime"))
    monkeypatch.delenv("ECG_DB_SCHEMA", raising=False)
    monkeypatch.setenv("ECG_ALLOWED_ORIGINS", "")
    monkeypatch.setenv("ECG_PUBLIC_ORIGIN", "https://research.example" if public else "")
    monkeypatch.setenv("ECG_PROXY_SECRET", "a"*64 if public else "")
    monkeypatch.setenv("ECG_USERNAME", "fixture" if public else "")
    monkeypatch.setenv("ECG_PASSWORD", "fixture-password-long" if public else "")
    monkeypatch.setattr(serve, "app", Flask(__name__))
    monkeypatch.setattr(serve.torch, "set_num_threads", lambda _: None)
    monkeypatch.setattr(serve, "_configured_predictor", lambda _: object())
    monkeypatch.setattr(serve, "create_server", lambda app, **kwargs: Adjustments(**kwargs))
    config = serve.build_server(8091)
    serve.app.extensions["ecg_inference"].close()
    assert config.clear_untrusted_proxy_headers
    assert config.trusted_proxy == ("127.0.0.1" if public else None)
    assert config.trusted_proxy_headers == ({"x-forwarded-for","x-forwarded-proto"} if public else set())
    assert config.url_scheme == "http"


def test_staging_isolation(account_url):
    with connection(account_url) as db:
        before = db.execute("SELECT count(*) FROM ecg_accounts.users").fetchone()
    with patch.dict(os.environ, ECG_DB_SCHEMA="ecg_staging"):
        initialize(account_url)
        initialize(account_url)
        with connection(account_url) as db:
            db.execute("INSERT INTO ecg_accounts.users(username,password_hash,role,status) "
                       "VALUES(%s,'fixture','patient','active')", ("ecg_accounts",))
            assert db.execute("SELECT username FROM ecg_accounts.users").fetchone()["username"] == "ecg_accounts"
    with connection(account_url) as db:
        assert db.execute("SELECT count(*) FROM ecg_accounts.users").fetchone() == before
        assert db.execute("SELECT count(*) FROM ecg_staging.users").fetchone()["count"] == 1
        assert not db.execute("SELECT has_schema_privilege('ecg_staging_runtime','ecg_accounts','USAGE') AS exposed").fetchone()["exposed"]
        assert not db.execute("SELECT has_schema_privilege('ecg_runtime','ecg_staging','USAGE') AS exposed").fetchone()["exposed"]
