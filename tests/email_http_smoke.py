"""Loopback Waitress, real HTML form actions and a test-only in-memory SMTP sink."""
from html.parser import HTMLParser
from queue import Queue
import re
import secrets
from threading import Thread
from unittest.mock import patch

import requests
from waitress.server import create_server
from api.app import app
from tests.account_postgres import temporary_accounts, restricted


class Forms(HTMLParser):
    def __init__(self, page):
        super().__init__()
        self.forms = []
        self.feed(page)

    def handle_starttag(self, tag, attrs):
        attributes = dict(attrs)
        if tag == "form":
            self.forms.append((attributes.get("action"), {}))
        if tag == "input" and attributes.get("type") == "hidden":
            self.forms[-1][1][attributes["name"]] = attributes.get("value","")


def run():
    mailbox = Queue()
    address = "research-test@example.org"
    config = dict(ECG_SMTP_HOST="smtp.invalid", ECG_SMTP_PORT="465", ECG_SMTP_FROM="mail@example.org",
                  ECG_SMTP_USER="fixture", ECG_SMTP_PASSWORD=secrets.token_hex(20))
    with temporary_accounts() as url, patch.dict(app.config, ECG_SHARED_LIMITS=True,
            ECG_SUPABASE_DB_URL=restricted(url,"ecg_runtime")), patch.dict("os.environ",config), \
            patch("api.account_mail.smtplib.SMTP_SSL") as fake:
        fake.return_value.send_message.side_effect = mailbox.put
        server = create_server(app, host="127.0.0.1", port=0, threads=2)
        thread = Thread(target=server.run,daemon=True)
        thread.start()
        base = "http://127.0.0.1:"+str(server.effective_port)
        def session():
            c = requests.Session()
            c.trust_env = False
            return c
        def post(c, page, **fields):
            action,hidden = Forms(page.text).forms[0]
            assert action.startswith("/") and "csrf" in hidden
            r = c.post(base+action, data={**hidden,**fields}, timeout=20, headers={"Origin":base})
            assert r.status_code == 200 and "no-store" in r.headers.get("Cache-Control","")
            return r
        def verify(c,path,**fields):
            step = post(c,c.get(base+path,timeout=10),email=address)
            message = mailbox.get(timeout=10)
            assert message["To"]==address and fake.return_value.login.called
            code = re.search(r"\b[a-f0-9]{32}\b",message.get_content()).group()
            assert code not in step.text and code not in step.url
            return post(c,step,email=address,code=code,confirm=fields["password"],**fields)
        try:
            a,b = session(),session()
            first,new = secrets.token_hex(18),secrets.token_hex(18)
            login = verify(a,"/register",password=first,role="patient")
            assert "Email verified" in login.text
            assert post(a,login,username=address,password=first).url.endswith("/dashboard")
            assert address in a.get(base+"/account",timeout=10).text
            login = verify(b,"/forgot-password",password=new)
            assert "Password updated" in login.text
            assert "password changed" in mailbox.get(timeout=10)["Subject"]
            assert a.get(base+"/account",timeout=10,allow_redirects=False).status_code==303
            assert post(b,login,username=address,password=new).url.endswith("/dashboard")
            print("Waitress email signup, sign-in, recovery, notification, session revocation and new login passed")
        finally:
            server.close()
            thread.join(timeout=5)


if __name__=="__main__":
    run()
