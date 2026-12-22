"""Synthetic end-to-end checks for credential review, revocation and durable mail."""
from concurrent.futures import ThreadPoolExecutor
from unittest.mock import patch

import pytest
from api import account_mail, credential_mail
from api.account_db import connection
from api.accounts import CSRF_COOKIE, SESSION_COOKIE
from api.app import app
from tests.account_postgres import restricted, temporary_accounts
from tests.account_support import form_post, register
from tests.owner_support import owner_client

SYNTHETIC = dict(full_name="Synthetic Medical Applicant",jurisdiction="India",council="Fixture Council",
                 registration_id="00093481")
PW="sample-password-for-fixture"
OWNER="test-owner@example.org"


@pytest.fixture(scope="module")
def private_db():
    with temporary_accounts() as url:
        yield url


@pytest.fixture
def review(private_db,monkeypatch):
    monkeypatch.setitem(app.config,"ECG_SUPABASE_DB_URL",restricted(private_db,"ecg_runtime"))
    monkeypatch.setenv("ECG_OWNER_TOTP_SECRET","A"*32)
    owner = owner_client(app,private_db)
    with connection(private_db) as db:
        db.execute("UPDATE ecg_accounts.users SET owner_email=%s WHERE role='owner'",(OWNER,))
        db.execute("UPDATE ecg_accounts.credential_mail SET status='superseded' WHERE status<>'sent'")
    out=[]
    monkeypatch.setattr(account_mail,"settings",lambda:True)
    monkeypatch.setattr(account_mail,"deliver",lambda _,address,purpose,code: out.append((address,purpose)))
    yield owner,out


def applicant(dburl,handle,number):
    address=handle+"@example.org"
    c=app.test_client()
    fields=dict(SYNTHETIC,registration_id=number)
    assert register(c,dict(fields,username=handle,email=address,role="researcher",password=PW)).status_code==303
    assert form_post(c,"/signin",dict(username=address,password=PW)).location=="/application"
    with connection(dburl) as db:
        uid=db.execute("SELECT id FROM ecg_accounts.users WHERE username=%s",(handle,)).fetchone()["id"]
    return c,f"/admin/credentials/{uid}",address


def act(client,path,revision,action,**kw):
    return client.post(path,data=dict(revision=revision,action=action,source="Synthetic register",
                       reason="Restricted owner finding",**kw)).status_code


def drain():
    with app.app_context():
        for _ in range(20):
            if not credential_mail.dispatch():
                return
    raise AssertionError("queue failed to drain")


def test_round_trip(review,private_db):
    owner,out=review
    c,path,address=applicant(private_db,"doctor-mail","00093481")
    drain()
    assert set(out)=={(OWNER,"review_needed"),(address,"received")}
    assert c.get("/admin/credentials").status_code==403
    assert owner.get("/admin/credentials?status=not-valid").status_code==400
    assert act(owner,path,1,"correction")==400
    assert act(owner,path,1,"correction",field="registration_id")==303
    assert act(owner,path,1,"correction",field="full_name")==409
    drain()
    assert out[-1]==(address,"correction")
    assert c.get("/application").status_code==303
    assert form_post(c,"/signin",dict(username=address,password=PW)).location=="/application"
    page=c.get("/application").text
    assert "correct your registration number" in page and "Restricted owner finding" not in page
    assert "Restricted owner finding" in owner.get("/admin/credentials").text
    assert form_post(c,"/application",dict(SYNTHETIC,revision=1)).status_code==409
    assert form_post(c,"/application",dict(SYNTHETIC,revision=2)).status_code==303
    assert act(owner,path,3,"rejected")==303
    drain()
    assert out[-1]==(address,"rejected") and out.count((address,"received"))==1
    assert act(owner,path,4,"identity_proof",holder_checked="yes")==409
    assert form_post(c,"/signin",dict(username=address,password=PW)).location=="/application"
    assert form_post(c,"/application",dict(SYNTHETIC,revision=4)).status_code==303
    assert act(owner,path,5,"active_match",registry_checked="yes")==303
    assert form_post(c,"/signin",dict(username=address,password=PW)).location=="/application"
    assert act(owner,path,6,"institutional_contact",holder_checked="yes")==303
    drain()
    assert out[-1]==(address,"verified")
    assert form_post(c,"/signin",dict(username=address,password=PW)).location=="/dashboard"
    assert form_post(c,"/application",dict(SYNTHETIC,revision=7)).status_code==303
    assert c.get("/dashboard").status_code==303
    assert form_post(c,"/signin",dict(username=address,password=PW)).location=="/application"
    assert act(owner,path,8,"license_suspended",suspension_confirmed="yes")==303
    drain()
    assert out[-1]==(address,"suspended")
    assert act(owner,path,9,"active_match",registry_checked="yes")==409
    assert act(owner,path,9,"reopen")==303
    assert form_post(c,"/signin",dict(username=address,password=PW)).location=="/application"
    assert act(owner,path,10,"identity_proof",holder_checked="yes")==409


def test_conflicting_approval_race(review,private_db):
    owner,out=review
    _,p,_=applicant(private_db,"duplicate-one","0007005")
    _,q,_=applicant(private_db,"duplicate-two","0007 005")
    for path in (p,q):
        assert act(owner,path,1,"active_match",registry_checked="yes")==303
    def approve(path):
        c=app.test_client()
        for key in (CSRF_COOKIE,SESSION_COOKIE):
            c.set_cookie(key,owner.get_cookie(key).value)
        c.environ_base["HTTP_X_CSRF_TOKEN"]=c.get_cookie(CSRF_COOKIE).value
        return act(c,path,2,"identity_proof",holder_checked="yes",duplicate_checked="yes")
    with ThreadPoolExecutor(2) as pool:
        assert sorted(pool.map(approve,(p,q)))==[303,409]
    drain()
    assert sorted(event for _,event in out)==["pending","verified"]


def test_delivery_failure_retry_and_redaction(review,private_db,caplog):
    owner,out=review
    c,path,address=applicant(private_db,"retry-doctor","0008899")
    assert act(owner,path,1,"unavailable")==303
    with app.app_context(), patch.object(account_mail,"deliver",side_effect=TimeoutError("PRIVATE FAILURE")):
        for i in range(3):
            with connection(private_db) as db:
                db.execute("UPDATE ecg_accounts.credential_mail SET due=now() WHERE status='retry'")
            assert credential_mail.dispatch()
    assert "PRIVATE FAILURE" not in caplog.text and address not in caplog.text
    assert "Retry applicant notification" in owner.get("/admin/credentials").text
    data=dict(revision=2,recipient="applicant")
    assert c.post(path+"/retry",data=data).status_code==303
    assert owner.post(path+"/retry",data=data).status_code==303
    assert owner.post(path+"/retry",data=data).status_code==409
    drain()
    assert out==[(address,"pending")]
    with connection(restricted(private_db,"ecg_worker")) as db:
        assert not db.execute("SELECT has_table_privilege(current_user,'ecg_accounts.credential_mail',"
                              "'SELECT') AS allowed").fetchone()["allowed"]


def test_notice_contains_no_personal_evidence():
    with patch("api.account_mail.smtplib.SMTP_SSL") as smtp:
        for event in account_mail.NOTICES:
            account_mail.deliver(("mail.invalid",465,"user","secret","sender@example.org"),
                                 "mock@example.org",event,None)
            message=smtp.return_value.send_message.call_args.args[0]
            assert account_mail.NOTICES[event] in message.get_content()
            assert all(x not in str(message) for x in (*SYNTHETIC.values(),"Restricted owner finding","None"))
