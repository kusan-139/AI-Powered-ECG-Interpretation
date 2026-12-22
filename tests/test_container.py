"""Launch guards for the private container and the native launcher."""
import json
from unittest.mock import patch

import pytest

from api.container_web import parse
from api.serve import build_server


def test_config_only_accepts_runtime_values():
    values=dict(ECG_DB_SCHEMA="ecg_staging",ECG_OWNER_TOTP_SECRET="A"*32,
                ECG_RECEIPT_SECRET="z"*64, ECG_SUPABASE_DB_URL="postgresql://local/db")
    assert parse(json.dumps(values))==values
    for extra in (dict(ECG_MIGRATION_DB_URL="forbidden"),dict(ECG_TRAINING_SECRET="forbidden"),
                  dict(ECG_WORKER_DB_URL="forbidden"),dict(ECG_DB_SCHEMA="unknown"),
                  dict(ECG_RECEIPT_SECRET="short"),dict(ECG_PUBLIC_ORIGIN="https://example.org")):
        with pytest.raises(SystemExit) as err:
            parse(json.dumps({**values,**extra}))
        assert values["ECG_RECEIPT_SECRET"] not in str(err.value)


def test_container_listener_rejects_host_and_public_proxy(monkeypatch):
    monkeypatch.delenv("ECG_PUBLIC_ORIGIN",raising=False)
    with patch("api.serve.Path.exists",return_value=False),pytest.raises(ValueError,match="private Docker"):
        build_server(8080,container=True)
    monkeypatch.setenv("ECG_PUBLIC_ORIGIN","https://example.org")
    monkeypatch.setenv("ECG_USERNAME","tester")
    monkeypatch.setenv("ECG_PASSWORD","testing-only-password")
    with patch("api.serve.Path.exists",return_value=True),pytest.raises(ValueError,match="private Docker"):
        build_server(8080,container=True)
