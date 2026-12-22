import io
from pathlib import Path
import sqlite3

import pytest

from api.app import app
from api.accounts import CSRF_COOKIE, SESSION_COOKIE, digest
from api.account_db import configured_url, connection, initialize, user_by_name
from tests.account_support import form_post, signed_in, register


@pytest.fixture
def client(monkeypatch,account_url):
    monkeypatch.setitem(app.config,"ECG_SUPABASE_DB_URL",account_url)
    monkeypatch.setenv("ECG_WORKFLOW_DIR",str(Path("runs/ptbxl/workflow-v1").resolve()))
    monkeypatch.setenv("ECG_MITBIH_CHECKPOINT",str(Path("runs/mitbih/benchmark-v1/fitted/seed-42/checkpoint.pth").resolve()))
    return app.test_client()


def test_account_lifecycle(client,account_url):
    assert client.get("/ptbxl.html").location.endswith("/signin?next=/ptbxl.html")
    assert client.post("/api/predict_ecg_ptbxl").status_code == 401
    assert client.post("/register",data={"role":"researcher"}).status_code == 403
    creds = {"username":"example","password":"long-passphrase-01"}
    assert register(client,dict(creds,role="admin")).status_code == 400
    assert register(client,dict(creds,role="patient")).status_code == 303
    assert register(client,dict(creds,username="EXAMPLE",role="patient")).status_code == 409
    assert form_post(client,"/signin",dict(creds,password="incorrect")).status_code == 401
    signin = form_post(client,"/signin?next=/mitbih.html",dict(creds,role="researcher"))
    assert signin.location == "/mitbih.html"
    token = client.get_cookie(SESSION_COOKIE).value
    with connection(account_url) as db:
        user = user_by_name(db,creds["username"])
        assert user["role"] == "patient" and user["password_hash"] != creds["password"]
        session = db.execute("SELECT digest FROM ecg_accounts.sessions WHERE user_id=%s",(user["id"],)).fetchone()
        assert session["digest"] == digest(token)
    assert "Patient summary" in client.get("/ptbxl.html?role=researcher").text
    assert client.post("/api/feedback").status_code == 403
    assert client.post("/api/explain").status_code == 403
    assert client.post("/signout").status_code == 403
    assert client.post("/signout",data={"csrf":client.get_cookie(CSRF_COOKIE).value}).status_code == 303
    client.set_cookie(SESSION_COOKIE,token)
    assert client.post("/api/predict_ecg_ptbxl").status_code == 401


def test_migration_and_retry(client, account_url, tmp_path):
    from werkzeug.security import generate_password_hash
    source = tmp_path/"legacy.sqlite3"
    creds = {"username":"Legacy.User","password":"registered-before-cutover"}
    with sqlite3.connect(source) as old:
        old.execute("CREATE TABLE users(id INTEGER PRIMARY KEY, username TEXT, password_hash TEXT, role TEXT)")
        old.execute("INSERT INTO users VALUES (1,?,?,?)",
                    (creds["username"],generate_password_hash(creds["password"]),"researcher"))
    assert initialize(account_url,source) == 1
    assert initialize(account_url,source) == 0
    assert form_post(client,"/signin",creds).status_code == 303
    with sqlite3.connect(source) as old:
        old.execute("UPDATE users SET role='patient'")
        old.execute("INSERT INTO users SELECT 0,'earlier-in-import',password_hash,role FROM users WHERE id=1")
    with pytest.raises(ValueError,match="Conflicting"):
        initialize(account_url,source)
    with connection(account_url) as db:
        assert user_by_name(db,"legacy.user")["role"] == "researcher"
        assert user_by_name(db,"earlier-in-import") is None


def test_private_schema_isolated_from_data_api_roles(account_url):
    with connection(account_url) as db:
        db.execute("CREATE ROLE anon")
        db.execute("CREATE ROLE authenticated")
        db.execute("GRANT USAGE ON SCHEMA ecg_accounts TO authenticated")
        db.execute("GRANT SELECT ON ecg_accounts.users TO anon,authenticated")
    initialize(account_url)
    with connection(account_url) as db:
        for role in ("anon","authenticated"):
            privileges = db.execute(
                "SELECT has_schema_privilege(%s,'ecg_accounts','USAGE') AS usage, "
                "has_table_privilege(%s,'ecg_accounts.users','SELECT') AS users, "
                "has_table_privilege(%s,'ecg_accounts.sessions','SELECT') AS sessions",
                (role,role,role)).fetchone()
            assert not any(privileges.values())


def test_environment_file_and_service_override(monkeypatch,tmp_path):
    file = tmp_path/".env"
    file.write_text('SUPABASE_PROJECT_NAME=test\nECG_SUPABASE_DB_URL="postgresql://localhost/test?a=b"\n')
    monkeypatch.setattr("api.account_db.ENV_FILE",file)
    monkeypatch.delenv("ECG_SUPABASE_DB_URL",raising=False)
    assert configured_url() == "postgresql://localhost/test?a=b"
    monkeypatch.setenv("ECG_SUPABASE_DB_URL","postgresql://localhost/override")
    assert configured_url() == "postgresql://localhost/override"


def test_backend_unavailable(client,monkeypatch,tmp_path):
    monkeypatch.delenv("ECG_SUPABASE_DB_URL",raising=False)
    monkeypatch.delitem(app.config,"ECG_SUPABASE_DB_URL")
    monkeypatch.setattr("api.account_db.DSN_FILE",tmp_path/"missing")
    monkeypatch.setattr("api.account_db.ENV_FILE",tmp_path/".env")
    response = form_post(client,"/register",{"username":"new-user","email":"fixture@example.org",
                         "password":"long-passphrase","confirm":"long-passphrase","code":"0"*32,"role":"patient"})
    assert response.status_code == 503 and not list(tmp_path.iterdir())


@pytest.mark.parametrize("dataset,rate", [("ptbxl",100),("mitbih",360)])
def test_role_specific_prediction(client,dataset,rate):
    signed_in(client,"patient")
    researcher = signed_in(app.test_client())
    page = f"/{dataset}.html"
    assert 'id="review-choice"' not in client.get(page).text
    assert 'id="scores-list"' not in client.get(page).text
    assert 'id="review-choice"' in researcher.get(page).text
    assert 'id="scores-list"' in researcher.get(page).text
    source = Path(f"examples/synthetic-ecg/synthetic-{dataset}-{rate}hz.csv")
    query = "?workflow=1&rate=100&compare=1" if dataset == "ptbxl" else ""
    def run(session):
        return session.post("/api/predict_ecg_"+dataset+query,data=dict(
            source="research_export",format="csv",unit="mV",sample_rate_hz=str(rate),example_id="role-test",
            input_mode="record" if dataset=="ptbxl" else "presegmented_beat",
            waveform=(io.BytesIO(source.read_bytes()),"test.csv")))
    patient,clinical = run(client),run(researcher)
    assert patient.status_code == clinical.status_code == 200
    assert patient.json["status"] == clinical.json["status"]
    assert patient.json["waveform"] == clinical.json["waveform"]
    from api.accounts import patient_summary
    assert patient.json["summary"] == patient_summary(dataset,clinical.json["decision"]["labels"])
    assert not set(patient.json).intersection({"model","scores","receipt","comparisons","lineage","decision"})
    assert clinical.json["model"]["checkpoint_sha256"] and clinical.json["scores"]
