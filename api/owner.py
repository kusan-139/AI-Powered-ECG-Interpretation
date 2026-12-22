"""Provision the single owner locally using a separately managed authenticator secret."""
import argparse
import base64
import hashlib
import hmac
import os
import re
from getpass import getpass
from time import time
from werkzeug.security import generate_password_hash
from api.account_db import connection
from api.account_mail import normalize


def otp_step(code):
    secret = os.environ.get("ECG_OWNER_TOTP_SECRET", "").strip().upper()
    if not re.fullmatch(r"[A-Z2-7]{32}", secret) or not re.fullmatch(r"[0-9]{6}", code):
        return None
    key = base64.b32decode(secret)
    step = int(time()) // 30
    for counter in (step, step-1, step+1):
        mac = hmac.digest(key, counter.to_bytes(8, "big"), hashlib.sha1)
        offset = mac[-1] & 15
        number = int.from_bytes(mac[offset:offset+4], "big") & 0x7fffffff
        if hmac.compare_digest(code, f"{number%1000000:06d}"):
            return counter
    return None


def provision(username, password, code, email=None):
    """Administrative entry point shared by interactive and managed enrollment."""
    if not re.fullmatch(r"[A-Za-z0-9_.-]{3,64}", username):
        raise ValueError("Invalid username")
    if not 16 <= len(password) <= 128:
        raise ValueError("Owner passwords must contain 16 to 128 characters")
    if email is not None:
        email = normalize(email)
        if not email:
            raise ValueError("Invalid owner email")
    step = otp_step(code)
    if step is None:
        raise ValueError("Check the managed TOTP secret and authenticator code")
    with connection(os.environ["ECG_MIGRATION_DB_URL"]) as db:
        db.execute("INSERT INTO ecg_accounts.users(username,password_hash,role,status,last_otp,owner_email) "
                   "VALUES(%s,%s,'owner','active',%s,%s)",(username,generate_password_hash(password),step,email))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("username")
    parser.add_argument("--email", help="Independently confirmed owner address for sign-in and recovery")
    args = parser.parse_args()
    password = getpass("Owner password (at least 16 characters): ")
    if password != getpass("Confirm password: "):
        parser.error("Passwords must match")
    try:
        provision(args.username, password, getpass("Authenticator code: "), args.email)
    except ValueError as exc:
        parser.error(str(exc))
    print("Owner provisioned. Use the next authenticator code to sign in.")


if __name__ == "__main__":
    main()
