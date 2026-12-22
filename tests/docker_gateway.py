"""Local-only integration over TLS, signed fixture Access tokens and synthetic records."""
import base64
import json
import os
from pathlib import Path
import secrets
import sys
import time
from unittest.mock import patch
import uuid

import requests
from cryptography.hazmat.primitives.asymmetric import rsa

sys.path.insert(0, "/app/pyjwt.whl")
import jwt
from api.account_db import initialize
from api.accounts import CSRF_COOKIE, SESSION_COOKIE
from api.app import app
from gateway import CONNECTOR, provision, routing
from tests.account_postgres import restricted
from tests.account_support import register, signed_in
from tests.docker_smoke import verify
from tests.owner_support import owner_client

HOST = "gateway.example.invalid"
BASE = "https://localhost:9443"
ORIGIN = "https://" + HOST
TEAM = "ecg-fixture"
AUD = secrets.token_hex(32)
KEY = rsa.generate_private_key(public_exponent=65537, key_size=2048)
TOKEN = "Cf-Access-Jwt-Assertion"


def sign(key=KEY, **changes):
    now = int(time.time())
    claims = dict(iss=f"https://{TEAM}.cloudflareaccess.com", aud=[AUD], iat=now - 60,
                  exp=now + 600, type="app", sub="synthetic-operator")
    return jwt.encode({**claims, **changes}, key, algorithm="RS256", headers={"kid": "active"})


def client(user=None):
    s = requests.Session()
    s.trust_env = False
    s.verify = str(CONNECTOR / "origin.crt")
    s.headers.update({"Host": HOST, "X-Forwarded-Proto": "https", "CF-Connecting-IP": "192.0.2.18",
                      TOKEN: sign(), "Origin": ORIGIN})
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
                    {"CF-Connecting-IP": None}, {"CF-Connecting-IP": "127.0.0.1"},
                    {"CF-Connecting-IP": "invalid"}, {"CF-Connecting-IP": "198.51.100.1,192.0.2.2"}):
        get(403, **headers)
    for invalid in (None, "bad", sign(exp=1), sign(iss="https://other.invalid"),
                    sign(aud=["other"]), sign(type="org"), sign(sub=""),
                    sign(rsa.generate_private_key(public_exponent=65537, key_size=2048))):
        get(403, **{TOKEN: invalid})
    page = get(200, **{"X-ECG-Proxy": "untrusted", "X-Forwarded-For": "127.0.0.1",
                       "Authorization": "Basic wrong", "CF-Connecting-IP": "2001:db8::3"})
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
    print("TLS, JWT, visitor IP, host, cookie, CSRF, direct access and request limit checks passed")
    time.sleep(1)
    browser = client()
    browser.cookies.set("CF_Authorization", "fixture", secure=True)
    page = browser.get(BASE + "/signin", timeout=10)
    assert page.status_code == 200
    response = browser.post(BASE + "/signin", data=dict(username="gateway-patient", password=password,
                            csrf=browser.cookies[CSRF_COOKIE]), timeout=12, allow_redirects=False)
    assert response.status_code == 303 and response.headers["Location"] == "/dashboard"
    assert browser.get(BASE + "/dashboard", timeout=10, allow_redirects=False).status_code == 200
    assert browser.get(BASE + "/admin", timeout=10, allow_redirects=False).status_code == 403
    browser.headers.pop(TOKEN)
    assert browser.get(BASE + "/dashboard", timeout=10, allow_redirects=False).status_code == 403
    print("HTTPS patient sign-in, protected dashboard and denial after Access token removal passed")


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
    credentials = dict(TunnelID=str(uuid.uuid4()), AccountTag=secrets.token_hex(16),
                       TunnelSecret=base64.b64encode(secrets.token_bytes(32)).decode())
    for host in ("*", "localhost", "test.invalid:443", "a.invalid;include bad", "foo.invalid/path"):
        try:
            routing(host, TEAM, AUD, credentials["TunnelID"])
        except ValueError:
            continue
        raise AssertionError("Unsafe hostname")
    settings = dict(ECG_DB_SCHEMA="ecg_accounts", ECG_SUPABASE_DB_URL=restricted(db, "ecg_runtime"),
                    ECG_RECEIPT_SECRET=secrets.token_hex(32), ECG_OWNER_TOTP_SECRET=otp)
    jwk = json.loads(jwt.algorithms.RSAAlgorithm.to_jwk(KEY.public_key()))
    provision(settings, HOST, TEAM, AUD, credentials, fixture=[dict(jwk, kid="active", alg="RS256")])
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
