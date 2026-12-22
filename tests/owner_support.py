import base64
import hashlib
import hmac
import os
import secrets
from time import time
from urllib.parse import urlsplit
from werkzeug.security import generate_password_hash
from api.accounts import CSRF_COOKIE
from api.account_db import connection
from tests.account_support import form_post


def owner_client(app, url):
    assert urlsplit(url).hostname == "127.0.0.1"
    secret = base64.b32decode(os.environ["ECG_OWNER_TOTP_SECRET"])
    step = int(time())//30
    mac = hmac.digest(secret,step.to_bytes(8,"big"),hashlib.sha1)
    offset = mac[-1]&15
    code = f"{(int.from_bytes(mac[offset:offset+4],'big')&0x7fffffff)%1000000:06d}"
    password = secrets.token_hex(20)
    with connection(url) as db:
        db.execute("INSERT INTO ecg_accounts.users(username,password_hash,role,status) VALUES('fixture-owner',%s,'owner','active') "
                   "ON CONFLICT(role) WHERE role='owner' DO UPDATE SET last_otp=-1,password_hash=excluded.password_hash",
                   (generate_password_hash(password),))
    client = app.test_client()
    creds = dict(username="fixture-owner",password=password)
    assert form_post(client,"/signin",creds).status_code == 401
    assert form_post(client,"/signin",dict(creds,otp=code)).location == "/admin"
    client.environ_base["HTTP_X_CSRF_TOKEN"] = client.get_cookie(CSRF_COOKIE).value
    return client
