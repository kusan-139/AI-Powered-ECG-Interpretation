from api.app import app
from api.account_db import connection
from tests.account_postgres import restricted
from tests.account_support import signed_in


def test_scoped_logins_and_quota(account_url,monkeypatch):
    runtime = restricted(account_url,"ecg_runtime")
    worker = restricted(account_url,"ecg_worker")
    with connection(worker) as db:
        assert not db.execute("SELECT has_table_privilege(current_user,'ecg_accounts.users','SELECT') AS ok").fetchone()["ok"]
        assert not db.execute("SELECT has_table_privilege(current_user,'ecg_accounts.releases','INSERT') AS ok").fetchone()["ok"]
        db.execute("SELECT * FROM ecg_accounts.approved LIMIT 1")
    monkeypatch.setitem(app.config,"ECG_SUPABASE_DB_URL",runtime)
    monkeypatch.setitem(app.config,"ECG_SHARED_LIMITS",True)
    client = signed_in(app.test_client(),"patient")
    assert client.get("/dashboard").status_code==200
    assert client.post("/api/chat",json={"question":"csv"},headers={"X-CSRF-Token":"wrong"}).status_code==403
    for _ in range(13):
        reply = client.post("/api/chat",json={"question":"csv"})
        if reply.status_code==429:
            break
    assert reply.status_code==429 and int(reply.headers["Retry-After"])>=1
