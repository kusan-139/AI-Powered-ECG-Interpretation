"""Restricted DB and redacted web monitoring checks. No payloads or identifiers."""
import json
import logging
from logging.handlers import RotatingFileHandler
import os
from pathlib import Path
import time

from flask import g, request

events = logging.getLogger("ecg.requests")
events.propagate = False
events.addHandler(logging.NullHandler())


def check_role(db, service):
    # Private schema only. Never substitute a user-supplied role or schema name.
    flags = db.execute("""
        SELECT rolcreaterole OR rolcreatedb OR rolreplication OR rolsuper OR rolbypassrls
          OR has_schema_privilege(current_user,'ecg_accounts','CREATE')
          OR has_table_privilege(current_user,'ecg_accounts.audit','DELETE,UPDATE')
          OR has_table_privilege(current_user,'ecg_accounts.sources','SELECT,INSERT,UPDATE,DELETE')
          OR EXISTS(SELECT 1 FROM pg_roles WHERE rolname IN ('anon','authenticated','service_role')
                    AND has_schema_privilege(oid,'ecg_accounts','USAGE'))
          OR EXISTS(SELECT 1 FROM pg_class WHERE relnamespace='ecg_accounts'::regnamespace
                    AND relname IN ('users','sessions','email_challenges','worker_activity','credential_mail')
                    AND NOT relrowsecurity)
          AS unsafe,
          has_table_privilege(current_user,'ecg_accounts.users','SELECT') AS users,
          has_table_privilege(current_user,'ecg_accounts.releases','INSERT') AS release,
          has_column_privilege(current_user,'ecg_accounts.jobs','artifact','UPDATE') AS artifact
        FROM pg_roles WHERE rolname=current_user
    """).fetchone()
    if (service not in ("worker","web") or not flags or flags["unsafe"] or
            (flags["users"],flags["release"],flags["artifact"]) !=
            ((True,True,False) if service=="web" else (False,False,True))):
        raise RuntimeError("Private schema or service grant checks failed.")


def configure():
    # Library exception logs can contain URLs or submitted header values.
    for name in ("waitress","werkzeug","httpx","httpx2","google.genai"):
        logging.getLogger(name).setLevel(logging.CRITICAL + 1)
    logging.raiseExceptions = False
    directory = os.environ.get("ECG_EVENT_DIR")
    if not directory and not os.environ.get("ECG_PUBLIC_ORIGIN"):
        return
    if not directory or not Path(directory).is_absolute() or not Path(directory).is_dir():
        raise ValueError("Set ECG_EVENT_DIR to an existing private absolute directory.")
    path = Path(directory).resolve()
    if path.is_relative_to(Path(__file__).resolve().parents[1]/"frontend"):
        raise ValueError("Event files must be private.")
    handler = RotatingFileHandler(path/"requests.jsonl",maxBytes=2_000_000,backupCount=4,encoding="ascii")
    events.addHandler(handler)
    events.setLevel(logging.INFO)


def record(status):
    if not events.isEnabledFor(logging.INFO):
        return
    duration = max(0, int((time.perf_counter()-g.get("started_at",time.perf_counter()))*1000))
    # Endpoint names come from Flask's route registry. Never log paths, IPs or query strings.
    events.info(json.dumps({"at":int(time.time()),"endpoint":request.endpoint or "unknown",
                            "status":status,"ms":duration},separators=(",",":")))


def summarize(folder, now):
    counts = dict(denied=0,limited=0,failed=0,slow=0,total=0)
    for name in ("requests.jsonl.1","requests.jsonl"):
        path = folder/name
        if name.endswith(".1") and not path.exists():
            continue
        with path.open(encoding="ascii") as stream:
            for line in stream:
                if not line.endswith("\n"):
                    continue
                event = json.loads(line)
                if not now-300 <= event["at"] <= now:
                    continue
                status = event["status"]
                counts["total"] += 1
                counts["denied"] += status in (401,403)
                counts["limited"] += status==429
                counts["failed"] += status>=500
                counts["slow"] += event["ms"]>=10000
    thresholds = dict(denied=15, limited=10, failed=5, slow=5, total=3000)
    return counts,[key for key,value in counts.items() if value>=thresholds[key]]
