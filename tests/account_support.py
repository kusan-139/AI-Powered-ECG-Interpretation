"""Exercise normal account forms with disposable test credentials."""
import secrets
from urllib.parse import urlsplit
from unittest.mock import patch
from api.account_db import connection

from api.accounts import CSRF_COOKIE


def form_post(client, path, data):
    response = client.get(path)
    assert response.status_code == 200
    csrf = client.get_cookie(CSRF_COOKIE).value
    return client.post(path, data={**data,"csrf":csrf})


def register(client, data):
    """Exercise the two signup forms with a private in-memory test mailbox."""
    assert urlsplit(client.application.config["ECG_SUPABASE_DB_URL"]).hostname == "127.0.0.1"
    email = data.get("email") or (secrets.token_hex(10)+"@example.org")
    with patch("api.account_mail.settings", return_value=True), patch("api.account_mail.enqueue") as mailbox:
        page = client.get("/register")
        assert page.status_code == 200
        sent = client.post("/email-code", data=dict(csrf=client.get_cookie(CSRF_COOKIE).value,
                                                    email=email, purpose="register"))
        assert sent.status_code == 200
        _, target, purpose, code = mailbox.call_args.args
        assert target == email.lower() and purpose == "register"
    return form_post(client,"/register",dict(data,email=email,code=code,confirm=data["password"]))


def signed_in(client, role="researcher"):
    name = "test-" + secrets.token_hex(6)
    credentials = {"username":name,"password":secrets.token_urlsafe(20)}
    assert register(client,dict(credentials,role=role,full_name="Fixture Doctor",jurisdiction="India",
                     council="Staging Council",registration_id=name)).status_code == 303
    if role == "researcher":
        url = client.application.config["ECG_SUPABASE_DB_URL"]
        assert urlsplit(url).hostname == "127.0.0.1"
        with connection(url) as db:
            db.execute("UPDATE ecg_accounts.credentials SET outcome='identity_proof' WHERE registration_id=%s",(name,))
            db.execute("UPDATE ecg_accounts.users SET status='active' WHERE username=%s",(name,))
    assert form_post(client,"/signin",credentials).status_code == 303
    client.environ_base["HTTP_X_CSRF_TOKEN"] = client.get_cookie(CSRF_COOKIE).value
    return client
