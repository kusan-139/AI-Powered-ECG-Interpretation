"""Opt-in live staging acceptance check. Pinned synthetic CSVs, ordinary patient login only."""
from contextlib import contextmanager
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import re
import secrets
import sys
from time import perf_counter, sleep

import requests
from werkzeug.security import generate_password_hash

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from api.account_db import AccountStoreUnavailable, connection, configured_url

FIXTURES = {
    100: "ac484dfbfba2f2e3bbe6987465a7e86e05db243e16b3b0312cd8632ae043c750",
    500: "1c806ed401afddd93270ca5dbbe65fc8644b4ed660517f1165505beb1ea9abaf",
    360: "1183fef422a258062d1638ea388da95592769dba00923c4cb4318c82341a2b3f",
}


class CheckError(Exception):
    pass


def require(ok, message):
    if not ok:
        raise CheckError(message)


def fixture(rate):
    dataset = 'mitbih' if rate == 360 else 'ptbxl'
    data = (ROOT / f'examples/synthetic-ecg/synthetic-{dataset}-{rate}hz.csv').read_bytes()
    require(hashlib.sha256(data).hexdigest() == FIXTURES[rate], "Synthetic fixture hash mismatch")
    return data


def settings():
    keys = ("ECG_VERCEL_ORIGIN", "ECG_NGROK_HOST", "SUPABASE_PROJECT_REF")
    values = {}
    for line in (ROOT / ".env").read_text(encoding="utf-8-sig").splitlines():
        key, _, value = line.partition("=")
        if key in keys:
            require(key not in values, "Duplicate setting")
            values[key] = value.strip().strip("\"'")
    return values


@contextmanager
def patient(project):
    # Do not inherit a caller-selected DSN. Only touch the staging table on this project.
    os.environ.pop("ECG_SUPABASE_DB_URL", None)
    os.environ["ECG_DB_SCHEMA"] = "ecg_staging"
    url = configured_url()
    from urllib.parse import urlsplit
    target = urlsplit(url)
    require(re.fullmatch('[a-z0-9]{20}', project) and (
        target.hostname == f'db.{project}.supabase.co' or
        (target.hostname.endswith('.pooler.supabase.com') and target.username.endswith('.' + project))),
        "Unexpected Supabase project")
    username = "ecg_probe_" + secrets.token_hex(16)
    password = secrets.token_urlsafe(32)
    hashed = generate_password_hash(password)
    uid = None
    try:
        with connection(url, web=True) as db:
            uid = db.execute("INSERT INTO ecg_staging.users(username,password_hash,role,status) "
                             "VALUES (%s,%s,'patient','active') RETURNING id", (username, hashed)).fetchone()["id"]
        yield username, password
    finally:
        if uid is not None:
            for attempt in range(3):
                try:
                    with connection(url, web=True) as db:
                        db.execute("DELETE FROM ecg_staging.users WHERE id=%s AND username=%s AND "
                                   "password_hash=%s AND role='patient' AND email IS NULL", (uid, username, hashed))
                        require(not db.execute("SELECT 1 FROM ecg_staging.users WHERE id=%s "
                                               "UNION ALL SELECT 1 FROM ecg_staging.sessions WHERE user_id=%s",
                                               (uid, uid)).fetchone(), "Cleanup requires review")
                    print("Temporary Patient and sessions confirmed absent.", flush=True)
                    break
                except AccountStoreUnavailable:
                    if attempt == 2:
                        raise CheckError("Staging cleanup unconfirmed. Review the ecg_probe_ test account.")
                    sleep(2)


def request(http, url, status=200, **kwargs):
    reply = http.request("POST" if 'data' in kwargs else 'GET', url, timeout=(10, 45),
                         allow_redirects=False, **kwargs)
    if reply.status_code != status:
        code = ""
        try:
            code = reply.json()["error"]["code"]
        except (KeyError, TypeError, ValueError):
            pass
        if not isinstance(code, str) or not re.fullmatch('[a-z_]{1,48}', code):
            code = ""
        raise CheckError(f"{url.split('?')[0].split('/')[-1]} expected {status}, received {reply.status_code} {code}")
    return reply


def open_site(http, config, values):
    origin = values["ECG_VERCEL_ORIGIN"]
    host = config["host"]
    require(re.fullmatch(r"https://[a-z0-9-]{1,63}\.vercel\.app", origin) and
            re.fullmatch(r"[a-z0-9-]{1,63}\.ngrok-free\.(dev|app)", host) and
            host == values["ECG_NGROK_HOST"], "Origin mismatch")
    landing = request(http, origin + "/")
    expected = ROOT / ".runtime/docker/ngrok/vercel-site/index.html"
    require(landing.content == expected.read_bytes(), "Landing bytes differ")
    links = re.findall(rb'<a href="([^"]+)"', landing.content)
    base = "https://" + host
    require(links == [(base + "/open").encode()], "Unexpected Vercel destination")
    url = links[0].decode()
    challenge = request(http, url, 401)
    require(challenge.headers.get("X-ECG-Instance") == config["instance"], "Local agent identity mismatch")
    http.auth = ("guest", config["invite"])
    require('url=/signin' in request(http, url).text, "Missing handoff")
    request(http, base + "/signin")
    http.headers["Origin"] = base
    return base


def validate(reply, dataset, rate, candidate):
    data = reply.json()
    allowed = {"schema_version", "request_id", "dataset", "example_id", "status",
               "summary", "waveform", "input", "candidate"}
    require(set(data) <= allowed and "no-store" in reply.headers["Cache-Control"], "Patient data policy failed")
    require(data["dataset"] == dataset and data["status"] in ("classification", "abstention") and
            data["summary"] and data["request_id"] == reply.headers["X-Request-ID"], "Invalid prediction")
    require(not candidate or data["candidate"] == candidate, "Candidate mismatch")
    count = 200 if rate == 360 else rate * 10
    wave = data["waveform"]
    require(data["input"]["sample_rate_hz"] == rate and data["input"]["sample_count"] == count and
            len(wave["samples"]) == count and len(wave["channels"]) == (2 if rate == 360 else 12),
            "Waveform mismatch")
    return dict(request_id=data["request_id"], status=data["status"], summary=data["summary"],
                sample_count=count, rate=rate, dataset=dataset, candidate=candidate, input_sha256=FIXTURES[rate])


def verify(http, base, records):
    for dataset in ("ptbxl", "mitbih"):
        page = request(http, base + "/" + dataset + ".html")
        require('data-view="patient"' in page.text, "Expected patient view")
    request(http, base + "/admin", 403)
    request(http, base + "/reviews", 403)
    specs = request(http, base + "/api/workflow").json()
    locks = json.loads((ROOT / "runs/ptbxl/workflow-v1/lock-with-optional.json").read_text())
    results = []
    for spec in [*specs, None]:
        dataset, rate = ("ptbxl", spec["rate"]) if spec else ("mitbih", 360)
        form = dict(format="csv", unit="mV", example_id="public-synthetic", source="research_export",
                    input_mode="record" if spec else "presegmented_beat", sample_rate_hz=str(rate))
        url = base + "/api/predict_ecg_" + dataset
        name = checkpoint = None
        if spec:
            name = spec["name"]
            require(name in locks and re.fullmatch(r"[a-z0-9-]+", name), "Unexpected candidate")
            url += f"?architecture={spec['architecture']}&rate={rate}"
            if spec["fields"]:
                context = dict(age=55, sex=1, weight=68)
                if "height" in spec["fields"]:
                    context.update(height=None, weight=None)
                form["context"] = json.dumps(context)
            if not spec["default"]:
                denied = request(http, url + "&mode=" + spec["mode"], 403, data=form,
                                 files={"waveform": ("synthetic.csv", records[rate])})
                require(denied.json()["error"]["code"] == "researcher_required", "Wrong denial")
                print("Optional research variant correctly denied to Patient.", flush=True)
                continue
            checkpoint = request(http, base + "/api/workflow/" + name).json()["checkpoint"]
            require(checkpoint == locks[name], "Workflow evidence mismatch")
        print("Checking", name or dataset, flush=True)
        start = perf_counter()
        reply = request(http, url, data=form, files={"waveform": ("synthetic.csv", records[rate])})
        ms = round(1000 * (perf_counter() - start), 1)
        row = validate(reply, dataset, rate, name)
        row.update(round_trip_ms=ms, catalog_checkpoint_sha256=checkpoint)
        results.append(row)
        print(row["status"], ms, "ms", flush=True)
    require(len(results) == len({r["request_id"] for r in results}) == 7, "Incomplete prediction set")
    return results


def main():
    require(ROOT.drive.lower() == "d:" and sys.argv[1:] == ["--temporary-staging-patient"], "Explicit opt-in required")
    records = {r: fixture(r) for r in FIXTURES}
    values = settings()
    with requests.Session() as http:
        http.trust_env = False
        base = open_site(http, json.load(sys.stdin), values)
        with patient(values["SUPABASE_PROJECT_REF"]) as (username, password):
            login = request(http, base + "/signin", 303, data=dict(username=username, password=password,
                            csrf=http.cookies["ecg_form_token"]))
            try:
                require(login.headers["Location"] == "/dashboard", "Unexpected sign-in destination")
                http.headers["X-CSRF-Token"] = http.cookies["ecg_form_token"]
                rows = verify(http, base, records)
            finally:
                request(http, base + "/signout", 303, data={"csrf": http.cookies["ecg_form_token"]})
                request(http, base + "/ptbxl.html", 303)
    now = datetime.now(timezone.utc)
    path = ROOT / ".runtime/docker/reports" / now.strftime("public-predictions-%Y%m%d-%H%M%S.json")
    with path.open("x", encoding="utf-8") as out:
        json.dump(dict(verified_utc=now.isoformat(), origin=values["ECG_VERCEL_ORIGIN"], role="patient",
                       synthetic=True, account_removed=True, predictions=rows,
                       denied=["admin", "reviews", "bilstm-500-weight"]), out, indent=2)
    print("Verified", path.name)


if __name__ == "__main__":
    try:
        main()
    except CheckError as exc:
        raise SystemExit(str(exc)) from None
    except Exception as exc:
        raise SystemExit("Check failed: " + type(exc).__name__) from None
