"""Synthetic accounts and an in-memory mailbox. No hosted credentials needed."""
from concurrent.futures import ThreadPoolExecutor
import secrets
from unittest.mock import patch

import pytest
from werkzeug.security import generate_password_hash

from api.app import app
from api import account_mail
from api.accounts import CSRF_COOKIE, SESSION_COOKIE, digest
from api.account_db import connection
from tests.account_postgres import restricted
from tests.account_support import form_post, register

PASSWORD = "long-test-passphrase-1"
NEW = "long-test-passphrase-2"


@pytest.fixture
def inbox(monkeypatch,account_url):
    monkeypatch.setitem(app.config,"ECG_SUPABASE_DB_URL",restricted(account_url,"ecg_runtime"))
    messages = []
    monkeypatch.setattr(account_mail,"settings",lambda: True)
    def enqueue(config,addr,purpose,code=None):
        if addr:
            messages.append((addr,purpose,code))
        return True
    monkeypatch.setattr(account_mail,"enqueue",enqueue)
    return messages


def send(client,email,purpose="register"):
    path = "/register" if purpose=="register" else "/forgot-password"
    assert client.get(path).status_code == 200
    return client.post("/email-code", data=dict(purpose=purpose,email=email,
                       csrf=client.get_cookie(CSRF_COOKIE).value))


def signup(inbox, role="patient"):
    client = app.test_client()
    email = secrets.token_hex(6)+"@example.org"
    data = dict(email=email,role=role,password=PASSWORD)
    if role == "researcher":
        data.update(full_name="Fixture Doctor",jurisdiction="India",council="Fixture",registration_id="00123")
    assert register(client,data).status_code==303
    return email


def reset(client,email,code,**extra):
    data = dict(email=email,code=code,password=NEW,confirm=NEW)
    return form_post(client,"/forgot-password",dict(data,**extra))


def login(email,password=PASSWORD,**kwargs):
    client = app.test_client()
    response = form_post(client,"/signin",dict(username=email,password=password,**kwargs))
    return client,response


def test_verification_required_and_scoped(inbox,account_url):
    client = app.test_client()
    email = "User+news@Example.org"
    data = dict(email=email,password=PASSWORD,confirm=PASSWORD,role="patient")
    assert client.post("/email-code",data=dict(data,purpose="register")).status_code==403
    assert form_post(client,"/register",data).status_code==400
    assert send(client,"foo@bar.example\r\nBcc: test@example.org").status_code==400
    assert not inbox
    page = send(client,email)
    assert page.status_code==200 and 'name="role"' in page.text
    code = inbox[-1][2]
    assert code not in page.text and code not in str(page.headers)
    with connection(account_url) as db:
        entry = db.execute("SELECT * FROM ecg_accounts.email_challenges WHERE address_digest=%s",
                           (digest(email.lower()),)).fetchone()
        assert entry["code_digest"]==digest(code) and code not in str(entry)
        assert not db.execute("SELECT 1 FROM ecg_accounts.users WHERE email=%s",(email.lower(),)).fetchone()
    data["code"] = code
    assert form_post(client,"/register",dict(data,email="other@example.org")).status_code==400
    assert form_post(client,"/register",dict(data,role="owner")).status_code==400
    assert form_post(client,"/register",dict(data,confirm="different")).status_code==400
    assert form_post(client,"/register",data).status_code==303
    assert form_post(client,"/register",data).status_code==400
    assert send(client,email.lower()).status_code==200 and len(inbox)==1
    account,response = login(email.upper(),role="researcher")
    assert response.location=="/dashboard"
    assert "Patient" in account.get("/account").text
    assert account.post("/api/feedback").status_code==403


def test_recovery_expiry_resend_and_revocation(inbox,account_url):
    email = signup(inbox)
    clients = [login(email)[0] for _ in range(2)]
    client = app.test_client()
    assert send(client,"unknown@example.org","reset").status_code==200 and not inbox
    assert send(client,email,"reset").status_code==200
    old = inbox[-1][2]
    with connection(account_url) as db:
        db.execute("UPDATE ecg_accounts.email_challenges SET expires=now() WHERE code_digest=%s",(digest(old),))
    assert reset(client,email,old).status_code==400
    send(client,email,"reset")
    old = inbox[-1][2]
    send(client,email,"reset")
    code = inbox[-1][2]
    assert reset(client,email,old).status_code==400
    assert reset(client,email,code,confirm="different").status_code==400
    assert reset(client,"other@example.org",code).status_code==400
    assert all(c.get("/dashboard").status_code==200 for c in clients)
    assert reset(client,email,code).status_code==303
    assert inbox[-1]==(email,"changed",None)
    assert client.get_cookie(SESSION_COOKIE) is None
    assert reset(client,email,code).status_code==400
    assert all(c.get("/dashboard").status_code==303 for c in clients)
    assert login(email)[1].status_code==401
    assert login(email,NEW)[1].location=="/dashboard"


def test_pending_suspended_and_concurrent_reset(inbox,account_url):
    email = signup(inbox,"researcher")
    send(app.test_client(),email,"reset")
    code = inbox[-1][2]
    with ThreadPoolExecutor(2) as pool:
        statuses = list(pool.map(lambda _:reset(app.test_client(),email,code).status_code,range(2)))
    assert sorted(statuses)==[303,400]
    pending,response = login(email,NEW)
    assert response.location=="/application"
    assert pending.get("/account").status_code==200
    assert pending.get("/dashboard").location=="/application"
    send(app.test_client(),email,"reset")
    code = inbox[-1][2]
    with connection(account_url) as db:
        db.execute("UPDATE ecg_accounts.users SET status='suspended' WHERE email=%s",(email,))
    assert reset(app.test_client(),email,code).status_code==400
    count=len(inbox)
    assert send(app.test_client(),email,"reset").status_code==200 and len(inbox)==count
    assert pending.get("/account").status_code==303


def test_change_password_and_every_session(inbox):
    email = signup(inbox)
    one,two = login(email)[0],login(email)[0]
    assert one.post("/account",data=dict(action="signout-all")).status_code==403
    assert form_post(one,"/account",dict(action="signout-all")).status_code==303
    assert two.get("/dashboard").status_code==303
    client = login(email)[0]
    data = dict(action="password",password=NEW,confirm=NEW)
    assert form_post(client,"/account",dict(data,current_password="bad")).status_code==401
    send(app.test_client(),email,"reset")
    code = inbox[-1][2]
    assert form_post(client,"/account",dict(data,current_password=PASSWORD)).status_code==303
    assert reset(app.test_client(),email,code).status_code==400
    assert login(email,NEW)[1].status_code==303


def test_legacy_link_only_with_proof(inbox,account_url):
    email = "legacy-test@example.org"
    with connection(account_url) as db:
        db.execute("INSERT INTO ecg_accounts.users(username,password_hash,role,status) "
                   "VALUES ('legacy-link',%s,'patient','active')",(generate_password_hash(PASSWORD),))
    client = login("legacy-link")[0]
    assert form_post(client,"/account",dict(action="send-link",email=email)).status_code==200
    data = dict(email=email,action="link",code=inbox[-1][2],current_password=PASSWORD)
    assert form_post(client,"/account",dict(data,current_password="wrong")).status_code==401
    assert form_post(client,"/account",data).status_code==303
    assert login(email)[1].location=="/dashboard"


def test_owner_recovery_keeps_mfa(inbox,account_url,monkeypatch):
    email = "owner-reset@example.org"
    monkeypatch.setenv("ECG_OWNER_TOTP_SECRET","GEZDGNBVGY3TQOJQGEZDGNBVGY3TQOJQ")
    with connection(account_url) as db:
        db.execute("INSERT INTO ecg_accounts.users(username,owner_email,password_hash,role,status) "
                   "VALUES ('fixture-owner',%s,%s,'owner','active') ON CONFLICT(role) WHERE role='owner' "
                   "DO UPDATE SET owner_email=excluded.owner_email,last_otp=-1",(email,generate_password_hash(PASSWORD)))
    c=app.test_client()
    send(c,email,"reset")
    code=inbox[-1][2]
    assert reset(c,email,code).status_code==401
    with patch("api.owner.time", return_value=59):
        assert reset(c,email,code,otp="287082").status_code==303
        assert login(email,NEW,otp="287082")[1].status_code==401
    assert login(email,NEW)[1].status_code==401
    with patch("api.owner.time", return_value=1111111109):
        assert login(email,NEW,otp="081804")[1].location=="/admin"


def test_limits_and_unavailable(inbox,monkeypatch,account_url):
    monkeypatch.setitem(app.config,"ECG_SHARED_LIMITS",True)
    c=app.test_client()
    addr="limits@example.org"
    with patch("api.account_mail.settings",return_value=None):
        assert send(c,addr).status_code==503
    assert send(c,addr).status_code==200
    denied=send(app.test_client(),addr.upper(),"reset")
    assert denied.status_code==429 and int(denied.headers["Retry-After"])>=1
    assert len(inbox)==1
    with connection(restricted(account_url,"ecg_worker")) as db:
        assert not db.execute("SELECT has_table_privilege(current_user,'ecg_accounts.email_challenges',"
                              "'SELECT') AS ok").fetchone()["ok"]


@pytest.mark.parametrize("port",[465,587])
def test_smtp_transport(port):
    with patch("api.account_mail.smtplib.SMTP_SSL") as secure, patch("api.account_mail.smtplib.SMTP") as plain:
        account_mail.deliver(("mail.example.org",port,"user","password","sender@example.org"),
                             "recipient@example.org","reset","a"*32)
        smtp = (secure if port==465 else plain).return_value
        if port==587:
            smtp.starttls.assert_called_once()
        else:
            assert secure.call_args.kwargs["context"].check_hostname
        message=smtp.send_message.call_args.args[0]
        assert message["To"]=="recipient@example.org" and "a"*32 in message.get_content()
        assert "password" not in message.get_content().replace("Reset your password","")
