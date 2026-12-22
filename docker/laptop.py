"""Provision only the disposable Docker database and test the actual HTTP service."""
import json
from pathlib import Path
import secrets
import subprocess
import sys
from time import monotonic, sleep

from psycopg import sql
import requests
from werkzeug.security import generate_password_hash

from api.account_db import connection, initialize


def provision():
    # No external DSN, .env, production credentials or public registration path.
    admin = sys.stdin.readline().strip()
    if len(admin) != 48 or not admin.isalnum():
        raise SystemExit("Missing ephemeral database password.")
    suffix = "@127.0.0.1:5432/ecg_laptop"
    url = "postgresql://postgres:" + admin + suffix
    initialize(url)
    password = secrets.token_urlsafe(18)
    runtime = secrets.token_hex(24)
    with connection(url) as db:
        db.execute(sql.SQL("CREATE ROLE laptop_web LOGIN PASSWORD {} IN ROLE ecg_runtime")
                   .format(sql.Literal(runtime)))
        db.execute("INSERT INTO ecg_accounts.users"
                   "(username,email,email_verified_at,password_hash,role,status) "
                   "VALUES ('demo','demo@example.invalid',now(),%s,'patient','active')",
                   (generate_password_hash(password),))
    config = dict(ECG_SUPABASE_DB_URL="postgresql://laptop_web:" + runtime + suffix,
                  ECG_DB_SCHEMA="ecg_accounts", ECG_RECEIPT_SECRET=secrets.token_hex(32),
                  ECG_OWNER_TOTP_SECRET=secrets.token_hex(20))
    subprocess.run([sys.executable, "-m", "api.container_web", "--provision"],
                   input=json.dumps(config).encode(), check=True)
    return password


def check(password):
    base = "http://127.0.0.1:8080"
    http = requests.Session()
    http.trust_env = False

    def send(path, expected=200, **kwargs):
        response = http.request("POST" if kwargs else "GET", base + path,
                                allow_redirects=False, timeout=60, **kwargs)
        if response.status_code != expected:
            raise SystemExit(f"Check failed for {path} (HTTP {response.status_code}).")
        return response

    deadline = monotonic() + 120
    while monotonic() < deadline:
        try:
            if http.get(base + "/api/ready", timeout=8).json()["status"] == "ready":
                break
        except requests.ConnectionError:
            pass
        sleep(2)
    else:
        raise SystemExit("Timed out waiting for both model families.")
    catalog = send("/api/workflow").json()
    if len(catalog) != 7 or sum(item["default"] for item in catalog) != 6 or not all(
            item["available"] for item in catalog):
        raise SystemExit("Check workflow-v1 against the original source and release hashes.")
    print("Both tasks ready. All seven PTB-XL configurations available.")
    send("/signin")
    http.headers["Origin"] = base
    send("/signin", 303, data=dict(username="demo", password=password,
                                   csrf=http.cookies["ecg_form_token"]))
    http.headers["X-CSRF-Token"] = http.cookies["ecg_form_token"]
    send("/admin", 403)
    for task, rate in (("ptbxl", 100), ("ptbxl", 500), ("mitbih", 360)):
        source = Path(f"/examples/synthetic-{task}-{rate}hz.csv")
        path = "/api/predict_ecg_" + task
        if task == "ptbxl":
            path += f"?architecture=transformer&rate={rate}"
        fields = dict(source="research_export", format="csv", unit="mV", example_id="demo",
                      sample_rate_hz=str(rate),
                      input_mode="record" if task == "ptbxl" else "presegmented_beat")
        result = send(path, data=fields, files={"waveform": (source.name, source.read_bytes())}).json()
        if "scores" in result or "receipt" in result or not result:
            raise SystemExit("Unexpected patient response.")
        print(f"Synthetic {task} {rate} Hz patient prediction passed.")


if __name__ == "__main__":
    temporary = provision()
    check(temporary)
    print("Open http://127.0.0.1:18092/signin in a separate browser profile.")
    print("Temporary patient username: demo")
    print("Temporary patient password:", temporary)
