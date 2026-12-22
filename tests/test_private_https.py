"""Check local TLS, role separation and login-only mail transport without network calls."""
import importlib.util
import io
import json
from pathlib import Path
import ssl
from unittest.mock import patch

from cryptography import x509
from cryptography.hazmat.primitives import serialization
import pytest

spec = importlib.util.spec_from_file_location(
    "https_local", Path(__file__).resolve().parents[1]/"docker/https_local.py")
local = importlib.util.module_from_spec(spec)
spec.loader.exec_module(local)


def test_local_leaf_only():
    pair = local.certificate()
    cert = x509.load_pem_x509_certificate(pair["cert"].encode())
    key = serialization.load_pem_private_key(pair["key"].encode(),password=None)
    assert cert.public_key().public_numbers() == key.public_key().public_numbers()
    assert not cert.extensions.get_extension_for_class(x509.BasicConstraints).value.ca
    names = cert.extensions.get_extension_for_class(x509.SubjectAlternativeName).value
    assert names.get_values_for_type(x509.DNSName) == ["localhost"]
    assert (cert.not_valid_after_utc-cert.not_valid_before_utc).days == 90


@pytest.mark.parametrize("rehearsal,host,schema", [
    (False,"fixture.pooler.supabase.com","ecg_accounts"),
    (False,"fixture.pooler.supabase.com.invalid","ecg_staging"),
    (False,"127.0.0.1","ecg_staging"),
    (True,"fixture.pooler.supabase.com","ecg_accounts"),
    (True,"127.0.0.1","ecg_staging"),
])
def test_reject_wrong_database(rehearsal,host,schema):
    config = dict(ECG_DB_SCHEMA=schema,ECG_SUPABASE_DB_URL="postgresql://"+host+"/ecg_test",
                  ECG_OWNER_TOTP_SECRET="A"*32,ECG_RECEIPT_SECRET="x"*64)
    with pytest.raises(ValueError):
        local.write_config(config,{},rehearsal=rehearsal)


@pytest.mark.parametrize("port", [465,587])
def test_mail_check_never_sends(port,monkeypatch):
    data = dict(HOST="smtp.gmail.com",PORT=port,USER="user",PASSWORD="testing")
    monkeypatch.setattr("sys.stdin",io.StringIO(json.dumps(data)))
    with patch("smtplib.SMTP_SSL" if port==465 else "smtplib.SMTP") as connect:
        smtp = connect.return_value.__enter__.return_value
        smtp.noop.return_value = (250,b"OK")
        local.check_mail()
        smtp.login.assert_called_once_with("user","testing")
        smtp.send_message.assert_not_called()
        smtp.sendmail.assert_not_called()
        if port == 587:
            smtp.starttls.assert_called_once()
            context = smtp.starttls.call_args.kwargs["context"]
        else:
            context = connect.call_args.kwargs["context"]
        assert context.check_hostname and context.verify_mode == ssl.CERT_REQUIRED


def test_no_arbitrary_mail_target(monkeypatch):
    monkeypatch.setattr("sys.stdin",io.StringIO('{"HOST":"untrusted.invalid"}'))
    with pytest.raises(ValueError):
        local.check_mail()
