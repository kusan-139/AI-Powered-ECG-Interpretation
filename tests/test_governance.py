import secrets
from api.app import app
from api.account_db import connection
from tests.account_support import form_post, signed_in, register


def test_access_matrix(account_url,monkeypatch):
    monkeypatch.setitem(app.config,"ECG_SUPABASE_DB_URL",account_url)
    client = app.test_client()
    assert client.post("/api/explain").status_code == 401
    patient = signed_in(client,"patient")
    assert patient.post("/api/explain?role=owner",json={"role":"researcher"}).status_code == 403
    assert patient.get("/dashboard").status_code == 200
    researcher = signed_in(app.test_client())
    assert researcher.get("/dashboard").status_code == 200
    assert researcher.post("/api/explain").status_code == 400
    creds = dict(username="matrix-"+secrets.token_hex(5),password=secrets.token_hex(15))
    assert register(client:=app.test_client(),dict(creds,role="researcher",full_name="Fixture Doctor",
                     jurisdiction="India",council="Fixture Council",registration_id="0001")).status_code == 303
    assert form_post(client,"/signin",creds).location == "/application"
    assert client.get("/dashboard").location == "/application"
    assert client.post("/api/predict_ecg_ptbxl").status_code == 403
    with connection(account_url) as db:
        db.execute("UPDATE ecg_accounts.users SET status='suspended' WHERE username=%s",(creds["username"],))
    assert client.post("/api/predict_ecg_ptbxl").status_code == 401


def test_credential_verification(account_url,monkeypatch):
    from tests.owner_support import owner_client
    monkeypatch.setitem(app.config,"ECG_SUPABASE_DB_URL",account_url)
    monkeypatch.setenv("ECG_OWNER_TOTP_SECRET","A"*32)
    owner = owner_client(app,account_url)
    client = app.test_client()
    creds = dict(username="credential-doctor",password=secrets.token_hex(16))
    fields = dict(full_name="Synthetic Doctor",council="Test Council",jurisdiction="India",registration_id="000198")
    assert register(client,dict(creds,role="researcher")).status_code == 400
    assert register(client,dict(creds,role="researcher",**fields)).status_code == 303
    assert register(client,dict(creds,username="other-doctor",role="researcher",**fields)).status_code == 303
    assert form_post(client,"/signin",creds).location == "/application"
    assert "000198" in client.get("/application").text
    assert client.get("/admin/credentials").status_code == 403
    page = owner.get("/admin/credentials")
    assert "Duplicate claim" in page.text
    with connection(account_url) as db:
        uid = db.execute("SELECT id FROM ecg_accounts.users WHERE username=%s",(creds["username"],)).fetchone()["id"]
    url = f"/admin/credentials/{uid}"
    rev = 1
    def act(action, **confirmation):
        nonlocal rev
        response = owner.post(url,data=dict(revision=rev,action=action,source="fixture register",reason="fixture check",**confirmation))
        if response.status_code == 303:
            rev += 1
        return response.status_code
    assert act("institutional_contact")==409
    for outcome in ("ambiguous","unavailable","missing"):
        assert act(outcome)==303
        client = app.test_client()
        assert form_post(client,"/signin",creds).location == "/application"
    assert act("active_match")==400
    assert act("active_match",registry_checked="yes")==303
    assert act("identity_proof")==400
    assert act("identity_proof",holder_checked="yes")==409
    assert act("identity_proof",holder_checked="yes",duplicate_checked="yes")==303
    assert client.post("/api/explain").status_code==401
    assert form_post(client,"/signin",creds).location == "/dashboard"
    assert client.get("/dashboard").status_code==200
    assert act("confirmed_mismatch")==400
    assert act("confirmed_mismatch",suspension_confirmed="yes")==303
    assert client.post("/api/explain").status_code==401
    assert form_post(client,"/signin",creds).status_code==403
