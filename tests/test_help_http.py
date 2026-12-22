"""Loopback application integration. The provider is replaced before any request."""
from threading import Thread
from unittest.mock import patch

import requests
from waitress.server import create_server

from api.app import app
from api.accounts import CSRF_COOKIE, SESSION_COOKIE
from api.help import FALLBACK
from tests.account_postgres import restricted
from tests.account_support import signed_in, register, form_post
from tests.owner_support import owner_client


def test_loopback_help(account_url,monkeypatch):
    monkeypatch.setenv("ECG_OWNER_TOTP_SECRET","A"*32)
    monkeypatch.setenv("ECG_GEMINI_MODEL","gemini-test")
    monkeypatch.setenv("ECG_GEMINI_KEY","test-only-never-expose")
    monkeypatch.setenv("ECG_GEMINI_PROFESSIONAL_ONLY","1")
    monkeypatch.setitem(app.config,"ECG_SUPABASE_DB_URL",restricted(account_url,"ecg_runtime"))
    owner=owner_client(app,account_url)
    patient=signed_in(app.test_client(),"patient")
    researcher=signed_in(app.test_client())
    pending=app.test_client()
    creds=dict(username="pending-chat",password="synthetic-account-only")
    assert register(pending,dict(creds,role="researcher",full_name="Synthetic Applicant",
                                 jurisdiction="Test",council="Testing",registration_id="000102")).status_code==303
    assert form_post(pending,"/signin",creds).location=="/application"
    monkeypatch.setitem(app.config,"ECG_SHARED_LIMITS",True)
    server=create_server(app,host="127.0.0.1",port=0,threads=2)
    thread=Thread(target=server.run,daemon=True)
    thread.start()
    origin="http://127.0.0.1:"+str(server.effective_port)
    def send(c,path,**kwargs):
        with requests.Session() as s:
            s.trust_env=False
            cookies={k:c.get_cookie(k).value for k in (SESSION_COOKIE,CSRF_COOKIE)}
            headers={"Origin":origin,"X-CSRF-Token":cookies[CSRF_COOKIE]}
            return s.request("POST" if kwargs else "GET",origin+path,cookies=cookies,headers=headers,
                             timeout=20,allow_redirects=False,**kwargs)
    try:
        with patch("api.help.provider",return_value=["uploads"]) as remote:
            assert send(owner,"/admin/settings/gemini",data={"enable":"yes"}).status_code==303
            assert send(pending,"/help").status_code==403
            assert send(pending,"/api/chat",json={"question":"csv"}).status_code==403
            page=send(patient,"/help")
            assert page.status_code==200 and "Local project guide" in page.text
            assert "Submitting a review" not in page.text and "Gemini-assisted" not in page.text
            assert "no-store" in page.headers["Cache-Control"]
            assert "default-src 'self'" in page.headers["Content-Security-Policy"]
            assert send(patient,"/api/chat",json={"question":"csv"}).json()["mode"].startswith("Local")
            assert send(patient,"/api/chat",json={"question":"feedback"}).json()["answer"]==FALLBACK
            assert send(researcher,"/api/chat",json={"question":"diagnose my ECG"}).json()["answer"]==FALLBACK
            remote.assert_not_called()
            page=send(researcher,"/help")
            assert "Gemini-assisted" in page.text and "test-only-never-expose" not in page.text
            result=send(researcher,"/api/chat",json={"question":"Which CSV files can I upload?"})
            assert result.status_code==200 and result.json()["mode"].startswith("Gemini")
            assert result.json()["sources"][0]["url"]=="/help#uploads"
            assert "Which CSV" not in str(remote.call_args)
            assert send(owner,"/admin/settings/gemini",data={"enable":"no"}).status_code==303
            assert send(researcher,"/api/chat",json={"question":"csv"}).json()["mode"].startswith("Local")
            assert remote.call_count==1
    finally:
        server.close()
        thread.join(timeout=5)
