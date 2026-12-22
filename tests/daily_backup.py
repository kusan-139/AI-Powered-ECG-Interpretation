"""Daily staging backups. Run with the limited Windows task via scripts/backup/Invoke-EcgBackup.ps1."""
import argparse
from datetime import datetime, timedelta, timezone
from hashlib import sha256
import json
import os
import re
import secrets
import shutil
import sys
from urllib.parse import urlsplit

from psycopg import sql
from api.account_db import configured_url, connection
from tests.staging_restore import PRIVATE, REF, ROOT, backup, dpapi, drill, pg_bin

KEY = PRIVATE / "backup-url.dpapi"
LAST = ROOT / "last-verified.json"
STATUS = ROOT / "status.json"


def provision():
    """Create a reader only on this staging schema. Never take over an existing role."""
    if KEY.exists():
        raise RuntimeError("Already configured")
    url = configured_url()
    parts = urlsplit(url)
    if (not parts.hostname.endswith(".pooler.supabase.com") or parts.port != 5432
            or parts.username != "postgres."+REF or parts.path != "/postgres"):
        raise ValueError("Unexpected project or pooler")
    password = secrets.token_hex(32)
    login = parts._replace(netloc="ecg_staging_backup."+REF+":"+password+"@"+parts.hostname+":5432").geturl()
    encrypted = dpapi(login.encode())
    with connection(url) as db:
        db.execute("SET LOCAL lock_timeout='5s'")
        db.execute(sql.SQL("CREATE ROLE ecg_staging_backup LOGIN PASSWORD {} CONNECTION LIMIT 2 "
                           "NOSUPERUSER NOCREATEDB NOCREATEROLE NOBYPASSRLS").format(sql.Literal(password)))
        db.execute("ALTER ROLE ecg_staging_backup SET default_transaction_read_only=on")
        db.execute("GRANT USAGE ON SCHEMA ecg_staging TO ecg_staging_backup")
        db.execute("GRANT SELECT ON ALL TABLES IN SCHEMA ecg_staging TO ecg_staging_backup")
        db.execute("GRANT SELECT ON ALL SEQUENCES IN SCHEMA ecg_staging TO ecg_staging_backup")
        db.execute("CREATE POLICY backup_users ON ecg_staging.users FOR SELECT TO ecg_staging_backup USING (true)")
        if db.execute("SELECT has_schema_privilege('ecg_staging_backup','ecg_accounts','USAGE') AS exposed").fetchone()["exposed"]:
            raise RuntimeError("Unexpected schema permissions")
        with KEY.open("xb") as f:
            f.write(encrypted)
    print("Restricted staging backup credential provisioned")


def current():
    return datetime.now(timezone.utc).isoformat()


def write_status(path, data):
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(data,indent=2)+"\n", encoding="utf-8")
    tmp.replace(path)


def already_verified(now):
    try:
        data=json.loads(LAST.read_text(encoding="utf-8"))
        if not re.fullmatch(r"staging-\d{8}T\d{12}Z\.pg\.dpapi",data["file"]):
            return False
        path=ROOT/data["file"]
        finished=datetime.fromisoformat(data["completed"])
        # A catch-up in the afternoon must not suppress tomorrow's 02:00 run.
        def cycle(instant):
            return (instant.astimezone()-timedelta(hours=2)).date()
        return (data["state"]=="verified" and finished<=now and cycle(now)==cycle(finished)
                and path.is_file() and not path.is_symlink()
                and sha256(path.read_bytes()).hexdigest()==data["sha256"])
    except (OSError,ValueError,TypeError,KeyError):
        return False


def run(force=False):
    if not force and already_verified(datetime.now(timezone.utc)):
        print("Recent archive verified. No duplicate needed.")
        return
    state={"started":current(),"state":"running","stage":"preflight"}
    write_status(STATUS,state)
    try:
        if shutil.disk_usage(ROOT).free < 1024**3:
            raise RuntimeError("Low disk space")
        if not (pg_bin()/"postgres.exe").is_file() or "postgresql-17." not in str(pg_bin()):
            raise RuntimeError("Missing PostgreSQL 17")
        url = dpapi(KEY.read_bytes(),decrypt=True).decode()
        if urlsplit(url).username!="ecg_staging_backup."+REF:
            raise ValueError("Wrong login")
        state["stage"]="snapshot"
        write_status(STATUS,state)
        path=backup(url)
        state.update(stage="restore",file=path.name,sha256=sha256(path.read_bytes()).hexdigest())
        write_status(STATUS,state)
        drill(path)
        state.update(state="verified",stage="complete",completed=current())
        write_status(LAST,state)
        write_status(STATUS,state)
    except Exception as exc:
        state.update(state="failed",error=type(exc).__name__,completed=current())
        write_status(STATUS,state)
        raise
    finally:
        with (ROOT/"history.jsonl").open("a",encoding="utf-8") as history:
            history.write(json.dumps(state)+"\n")


if __name__=="__main__":
    parser=argparse.ArgumentParser(description=__doc__)
    commands=parser.add_mutually_exclusive_group()
    commands.add_argument("--provision",action="store_true")
    commands.add_argument("--force",action="store_true")
    args=parser.parse_args()
    if os.name!="nt" or not (PRIVATE/"web-url.dpapi").exists():
        raise SystemExit("Missing private Windows staging configuration")
    os.environ.pop("ECG_DB_SCHEMA",None)
    os.environ.pop("ECG_SUPABASE_DB_URL",None)
    ROOT.mkdir(exist_ok=True)
    if args.provision:
        provision()
    else:
        import msvcrt
        with (ROOT/"daily.lock").open("a+b") as lock:
            lock.seek(0)
            try:
                msvcrt.locking(lock.fileno(),msvcrt.LK_NBLCK,1)
            except OSError:
                sys.exit("Backup already running")
            run(args.force)
