"""Run a simulated Vercel handoff and real ECG requests on an internal network."""
import base64
from http.server import BaseHTTPRequestHandler, HTTPServer
import os
from pathlib import Path
import secrets
from threading import Thread
import time
from unittest.mock import patch

import requests

from api.account_db import initialize
from api.accounts import CSRF_COOKIE, SESSION_COOKIE
from api.app import app
from ngrokbridge import DEMO as HOST, LOCAL as BASE, PIN, landing, origin, provision
from tests.account_postgres import restricted
from tests.account_support import register, signed_in
from tests.docker_smoke import verify
from tests.owner_support import owner_client

ORIGIN = origin(HOST)
GUEST = secrets.token_hex(32)
INVITE = "Basic " + base64.b64encode(("guest:" + GUEST).encode()).decode()


def handoff():
    template = Path("/app/landing.html").read_text()
    for bad in ("example.org", "x.ngrok-free.app.untrusted.com", "x.ngrok-free.app:80",
                "x.ngrok-free.app/signin", "x@host.ngrok-free.dev", "https://a.ngrok-free.app"):
        try:
            landing(template, bad)
        except ValueError:
            continue
        raise AssertionError("Unexpected landing destination")

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):
            self.send_response(200)
            self.send_header("Content-Type", "text/html")
            self.end_headers()
            self.wfile.write(landing(template, HOST).encode())

        def log_message(self, *args):
            pass

    with HTTPServer(("127.0.0.1", 0), Handler) as server:
        t = Thread(target=server.handle_request, daemon=True)
        t.start()
        html = requests.get(f"http://127.0.0.1:{server.server_port}/", timeout=4).text
        t.join(5)
    assert html.count('href="') == 1 and f'href="{ORIGIN}/open"' in html
    assert not any(x in html for x in (GUEST, INVITE, "example.org", "<script", "<form", "localhost", "127.0.0.1"))
    # Simulate the external host on the internal TLS listener. No DNS or public deployment.
    browser = client()
    headers = {"Sec-Fetch-Site": "cross-site", "Origin": None, "Authorization": None}
    r = browser.get(BASE + "/open", headers=headers, timeout=8)
    assert r.status_code == 401 and r.headers["WWW-Authenticate"].startswith("Basic")
    assert "no-store" in r.headers["Cache-Control"]
    del headers["Authorization"]
    r = browser.get(BASE + "/open", headers=headers, timeout=8)
    assert r.status_code == 200 and "url=/signin" in r.text
    print("Local Vercel page, external navigation, invitation and same-origin handoff passed")


def client(user=None):
    s = requests.Session()
    s.trust_env = False
    s.verify = PIN
    s.headers.update({"Host": HOST, "X-Forwarded-Proto": "https", "X-Forwarded-For": "192.0.2.18",
                      "Authorization": INVITE, "Origin": ORIGIN})
    if user:
        for k in (CSRF_COOKIE, SESSION_COOKIE):
            s.cookies.set(k, user.get_cookie(k).value, secure=True)
        s.headers.update({"X-CSRF-Token": s.cookies[CSRF_COOKIE]})
    return s


def adapter(s):
    def send(path, status=200, **kwargs):
        time.sleep(.12)
        r = s.request("POST" if kwargs else "GET", BASE + path, timeout=48, allow_redirects=False, **kwargs)
        assert r.status_code == status, (path, r.status_code)
        return r
    return send


def boundary(password):
    for _ in range(100):
        try:
            if requests.get("http://127.0.0.1:8080/api/ready", timeout=5).status_code == 200:
                break
        except requests.ConnectionError:
            pass
        time.sleep(1)
    else:
        raise TimeoutError("Waitress readiness")
    assert requests.get("http://127.0.0.1:8080/signin", timeout=5).status_code == 403
    s = client()
    try:
        s.get(BASE + "/signin", verify=True, timeout=5)
    except requests.exceptions.SSLError:
        pass
    else:
        raise AssertionError("Origin must require the pinned root")
    def get(status, path="/signin", **headers):
        response = s.get(BASE + path, headers=headers, timeout=10, allow_redirects=False)
        assert response.status_code == status, (path, status, response.status_code)
        return response
    for headers in ({"Host": "other.invalid"}, {"X-Forwarded-Proto": "http"},
                    {"X-Forwarded-For": None}, {"X-Forwarded-For": "127.0.0.1"},
                    {"X-Forwarded-For": "invalid"}, {"X-Forwarded-For": "198.51.100.1,127.0.0.1"}):
        get(403, **headers)
    get(401, **{"Authorization": None, "X-ECG-Invitation": INVITE})
    get(401, Authorization="Basic incorrect")
    page = get(200, **{"X-ECG-Proxy": "wrong", "X-Forwarded-For": "127.0.0.1, 2001:db8::3"})
    assert all(s in page.headers["Set-Cookie"] for s in ("Secure", "HttpOnly", "SameSite=Lax"))
    assert "no-store" in page.headers["Cache-Control"] and "max-age=" in page.headers["Strict-Transport-Security"]
    assert "frame-ancestors 'none'" in page.headers["Content-Security-Policy"]
    for name in ("live", "ready", "health"):
        get(404, "/api/" + name)
    for origin in (None, "https://other.invalid", ORIGIN):
        assert s.post(BASE + "/signin", headers={"Origin": origin}, data={"csrf": "bad"}, timeout=8).status_code == 403
    assert s.put(BASE + "/signin", timeout=8).status_code == 405
    assert s.post(BASE + "/signin", headers={"Content-Encoding": "gzip"}, timeout=8).status_code == 415
    assert s.post(BASE + "/signin", data=b"a" * (4194304 + 1), timeout=8).status_code == 413
    print("TLS, invitation, visitor IP, host, cookie, CSRF, direct access and request limit checks passed")
    time.sleep(1)
    browser = client()
    handoff()
    page = browser.get(BASE + "/signin", timeout=10)
    assert page.status_code == 200
    response = browser.post(BASE + "/signin", data=dict(username="gateway-patient", password=password,
                            csrf=browser.cookies[CSRF_COOKIE]), timeout=12, allow_redirects=False)
    assert response.status_code == 303 and response.headers["Location"] == "/dashboard"
    assert browser.get(BASE + "/dashboard", timeout=10, allow_redirects=False).status_code == 200
    assert browser.get(BASE + "/admin", timeout=10, allow_redirects=False).status_code == 403
    browser.headers.pop('Authorization')
    assert browser.get(BASE + "/dashboard", timeout=10, allow_redirects=False).status_code == 401
    print("HTTPS patient sign-in, protected dashboard and denial after invitation removal passed")


def main():
    assert __debug__ and Path("/.dockerenv").exists() and os.getuid() == 10001
    pwd = os.environ.pop("ECG_CHECK_PASSWORD")
    db = f"postgresql://postgres:{pwd}@127.0.0.1:5432/ecg_test"
    initialize(db)
    otp = base64.b32encode(secrets.token_bytes(20)).decode()
    with patch.dict(app.config, ECG_SUPABASE_DB_URL=db), patch.dict(os.environ, ECG_OWNER_TOTP_SECRET=otp):
        researcher = signed_in(app.test_client())
        patient = signed_in(app.test_client(), "patient")
        owner = owner_client(app, db)
        password = secrets.token_urlsafe(22)
        assert register(app.test_client(), dict(username="gateway-patient", password=password,
                                                role="patient")).status_code == 303
    settings = dict(ECG_DB_SCHEMA="ecg_accounts", ECG_SUPABASE_DB_URL=restricted(db, "ecg_runtime"),
                    ECG_RECEIPT_SECRET=secrets.token_hex(32), ECG_OWNER_TOTP_SECRET=otp)
    provision(settings, HOST, secrets.token_hex(28), GUEST, offline=True)
    boundary(password)
    time.sleep(2)
    verify(*[adapter(client(user)) for user in (None, owner, researcher, patient)])
    http = client()
    for _ in range(100):
        r = http.get(BASE + "/favicon.ico", timeout=10)
        if r.status_code == 429:
            assert r.headers["Retry-After"] == "5"
            break
    else:
        raise AssertionError("Missing throttle")
    time.sleep(4)
    assert http.get(BASE + "/signin", timeout=8).status_code == 200
    print("Gateway 429 and recovery passed")


if __name__ == "__main__":
    main()
