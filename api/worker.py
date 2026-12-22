"""Private GPU worker. Use a direct or session-pooled worker DSN for the singleton lock."""
import argparse
import json
import os
import shutil
import torch
from pathlib import Path
from time import sleep
from psycopg.types.json import Jsonb
from api.account_db import AccountStoreUnavailable, connection
from api.batches import CONFIGS, baseline_hash, current_inputs, enqueue, previews, readiness
from src.study import curate, retrain
from src.study.feedback import validate_labels


def pulse(db,device,job=None):
    db.execute("INSERT INTO ecg_accounts.worker_activity(device,job) VALUES(%s,%s) "
               "ON CONFLICT(singleton) DO UPDATE SET device=excluded.device,job=excluded.job,seen=now()",
               (device,job))


def process(db,job,device):
    identity,config = job["id"],job["config"]
    dataset,rate,arch = CONFIGS[config]
    key = os.environ["ECG_TRAINING_SECRET"].encode()
    if len(key)<32 or key.decode()==os.getenv("ECG_RECEIPT_SECRET"):
        raise RuntimeError("Configure independent signing secrets.")
    folder = Path(os.environ["ECG_CANDIDATE_DIR"])/identity/str(job["attempts"])
    def check(*,publishing=False):
        valid = db.execute("SELECT NOT invalidated AS valid FROM ecg_accounts.jobs WHERE id=%s FOR UPDATE",
                           (identity,)).fetchone()["valid"]
        if not valid or current_inputs(db,config)!=job["inputs"] or baseline_hash(config)!=job["baseline_hash"]:
            raise ValueError("Approval set changed")
        if not publishing:
            pulse(db,device,identity)
            db.commit()
    check()
    def record(summary):
        db.execute("UPDATE ecg_accounts.jobs SET checks=%s WHERE id=%s",(Jsonb(summary),identity))
        db.commit()
        if summary["blocked"]:
            raise ValueError(summary["blocked"])
    record(previews(db)[rate])
    size = db.execute("SELECT sum(octet_length(raw)) AS n FROM ecg_accounts.approved WHERE payload->>'dataset'=%s",
                      (dataset,)).fetchone()["n"]
    if size and size > 512*1024*1024:
        raise ValueError("Need a smaller approved batch. Source limit is 512 MiB.")
    items = db.execute("SELECT * FROM ecg_accounts.approved WHERE payload->>'dataset'=%s ORDER BY id LIMIT 2001",
                       (dataset,)).fetchall()
    db.commit()
    if {r["id"]:r["seq"] for r in items}!=job["inputs"]:
        raise ValueError("Approval set changed")
    for row in items:
        validate_labels(dataset,row["labels"])
        if not curate.targets(dataset,row["labels"]):
            raise ValueError("Missing independent target")
    check()
    manifest = curate.snapshot(None,folder/"snapshot",approved=items,signing_key=key)
    db.execute("UPDATE ecg_accounts.jobs SET snapshot=%s WHERE id=%s",(manifest["snapshot_id"],identity))
    db.commit()
    record(readiness(manifest["recipe"]["rows"],manifest["recipe"]["quarantine"],dataset,rate))
    retrain.run(folder/"snapshot",folder/"evaluation",dataset,rate,arch,device,key,check)
    report = json.loads((folder/"evaluation/report.json").read_bytes())
    if report["lock"]["reference"] != job["baseline_hash"]:
        raise ValueError("Baseline changed")
    check(publishing=True)
    db.execute("UPDATE ecg_accounts.jobs SET state='ready',report=%s,artifact=%s WHERE id=%s AND NOT invalidated",
               (Jsonb(report),report["lock"]["candidate"],identity))


def check_worker(db):
    from api.operations import check_role
    role = db.execute("SELECT pg_has_role(current_user,'ecg_worker','member') AS worker,"
                      "pg_has_role(current_user,'ecg_runtime','member') AS runtime,rolsuper,rolbypassrls "
                      "FROM pg_roles WHERE rolname=current_user").fetchone()
    if not role["worker"] or role["runtime"] or role["rolsuper"] or role["rolbypassrls"]:
        raise RuntimeError("Training requires a dedicated restricted worker login.")
    check_role(db,"worker")


def inspect_queue():
    """Readiness without claiming a job, changing a heartbeat or acquiring the worker lock."""
    with connection(os.environ["ECG_WORKER_DB_URL"]) as db:
        db.execute("SET TRANSACTION READ ONLY")
        db.execute("SET LOCAL statement_timeout='15s'")
        check_worker(db)
        states = db.execute("SELECT state,count(*) AS count FROM ecg_accounts.jobs "
                            "WHERE NOT invalidated GROUP BY state").fetchall()
        return dict(restricted_worker=True, jobs={r["state"]:r["count"] for r in states},
                    coverage=previews(db), baselines={c:baseline_hash(c) for c in CONFIGS})


def staging_space_available():
    """Defer staging batches without touching queued work or consuming an attempt."""
    if os.getenv("ECG_DB_SCHEMA") != "ecg_staging":
        return True
    try:
        path = Path(os.environ["ECG_CANDIDATE_DIR"])
        if not path.is_dir():
            path = path.parent
        return shutil.disk_usage(path).free >= 1536 * 1024**2
    except (KeyError, OSError):
        return False


def once(device="auto"):
    with connection(os.environ["ECG_WORKER_DB_URL"]) as db:
        check_worker(db)
        # Staging and live queues can share a PostgreSQL database. Each needs
        # a separate lock so an idle staging worker cannot block live jobs.
        lock_id = 854009323 if os.getenv("ECG_DB_SCHEMA") == "ecg_staging" else 854009322
        if not db.execute("SELECT pg_try_advisory_lock(%s) AS acquired", (lock_id,)).fetchone()["acquired"]:
            return False
        if not staging_space_available():
            pulse(db,device)
            db.commit()
            return False
        # A previous process with this lock exited without publishing.
        db.execute("UPDATE ecg_accounts.jobs SET state='failed',failure='Worker interrupted. Retry from dashboard.' "
                   "WHERE state='running'")
        if db.execute("SELECT enabled FROM ecg_accounts.settings WHERE name='automatic'").fetchone()["enabled"]:
            coverage = previews(db)
            for config,(_,rate,_) in CONFIGS.items():
                try:
                    if not coverage[rate]["blocked"]:
                        enqueue(db,config)
                except ValueError:
                    print("Automatic batch exceeds review limit",config)
        job = db.execute("UPDATE ecg_accounts.jobs SET state='running',attempts=attempts+1,checks=NULL,snapshot=NULL WHERE id=("
                         "SELECT id FROM ecg_accounts.jobs WHERE state='queued' AND NOT invalidated "
                         "ORDER BY created LIMIT 1 FOR UPDATE SKIP LOCKED) RETURNING *").fetchone()
        pulse(db,device,job["id"] if job else None)
        db.commit()
        if not job:
            return False
        try:
            process(db,job,device)
        except torch.cuda.OutOfMemoryError:
            db.rollback()
            db.execute("UPDATE ecg_accounts.jobs SET state='failed',failure=%s WHERE id=%s",
                       ("CUDA out of memory. Free GPU memory and retry from the dashboard.",job["id"]))
        except Exception as exc:
            db.rollback()
            blocked = isinstance(exc,ValueError) and str(exc).startswith(("Need ","Insufficient approved","Approval set"))
            db.execute("UPDATE ecg_accounts.jobs SET state=%s,failure=%s WHERE id=%s",
                       ("blocked" if blocked else "failed",str(exc) if blocked else type(exc).__name__,job["id"]))
        pulse(db,device)
        return True


if __name__=="__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--device",default="auto")
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--once",action="store_true")
    mode.add_argument("--check",action="store_true",help="Test the device and read queue readiness without taking work.")
    args = parser.parse_args()
    from src.study.device import preflight
    device, _ = preflight(args.device)
    if args.check:
        status = inspect_queue()
        for config, (dataset,rate,arch) in CONFIGS.items():
            if retrain.baseline(dataset,rate,arch)[1] != status["baselines"][config]:
                raise RuntimeError("Feedback baseline mismatch: "+config)
        print(json.dumps(status),flush=True)
        raise SystemExit(0)
    while True:
        try:
            worked = once(str(device))
        except AccountStoreUnavailable:
            if args.once:
                raise
            print("Private queue unavailable. Retrying in 30 seconds.",flush=True)
            worked = False
        if args.once:
            break
        if not worked:
            sleep(30)
