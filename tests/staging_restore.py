"""Windows staging backup and local-only recovery drill. Never restore into a hosted DB."""
import argparse
import ctypes as ct
from datetime import datetime, timezone
from hashlib import sha256
import json
import os
import re
from pathlib import Path
import subprocess
from urllib.parse import urlsplit

from postgresql_binaries import bin as pg_bin
from psycopg.conninfo import conninfo_to_dict
from api.account_db import PROJECT, configured_url, connection
from tests.account_postgres import temporary_accounts

PRIVATE = PROJECT / ".runtime" / "staging"
ROOT = PRIVATE / "backups"
SKIP = {"sessions", "email_challenges", "quotas", "credential_mail", "worker_activity"}
def project_ref():
    value = os.environ.get("SUPABASE_PROJECT_REF", "")
    if not value and (PROJECT / ".env").is_file():
        for line in (PROJECT / ".env").read_text(encoding="utf-8-sig").splitlines():
            if line.startswith("SUPABASE_PROJECT_REF="):
                value = line.partition("=")[2].strip().strip(chr(34) + chr(39))
                break
    if not re.fullmatch("[a-z0-9]{20}", value):
        raise ValueError("Set SUPABASE_PROJECT_REF before backing up staging")
    return value

LIMIT = 64 * 1024 * 1024


class Blob(ct.Structure):
    _fields_ = [("size",ct.c_uint32), ("ptr",ct.c_void_p)]


def dpapi(data, decrypt=False):
    # CurrentUser, UI forbidden. No plaintext archive on disk.
    buf = ct.create_string_buffer(data)
    source, result = Blob(len(data),ct.addressof(buf)), Blob()
    crypt = ct.windll.crypt32
    fn = crypt.CryptUnprotectData if decrypt else crypt.CryptProtectData
    if not fn(ct.byref(source),None,None,None,None,1,ct.byref(result)):
        raise RuntimeError("Windows account encryption failed")
    try:
        return ct.string_at(result.ptr,result.size)
    finally:
        ct.windll.kernel32.LocalFree(ct.c_void_p(result.ptr))


def pg(url, name, *args, archive=None):
    options = conninfo_to_dict(url)
    env = {k:v for k,v in os.environ.items() if not k.startswith(("PG","ECG_","SUPABASE_"))}
    for key in ("host","port","dbname","user","password","sslrootcert"):
        if key in options:
            env["PG"+("DATABASE" if key=="dbname" else key.upper())] = options[key]
    if name in ("pg_restore","psql"):
        if options["host"]!="127.0.0.1":
            raise ValueError("Restore must use the disposable cluster")
    else:
        env["PGSSLMODE"]="verify-full"
        env.setdefault("PGSSLROOTCERT","system")
        env["PGOPTIONS"]="-c default_transaction_read_only=on"
    proc = subprocess.run([pg_bin()/(name+".exe"),"--no-password",*args],env=env,
                          input=archive,capture_output=True,timeout=180)
    if proc.returncode:
        # Do not forward database errors, which may contain row values or connection information.
        option = re.search(rb'unrecognized parameter "([a-z_0-9]+)"',proc.stderr)
        if option:
            raise RuntimeError("Unsupported option: "+option[1].decode())
        category = next((key for key in (b"certificate",b"permission denied",b"does not exist",
                         b"snapshot",b"connection",b"version",b"timeout") if key in proc.stderr),b"database error")
        raise RuntimeError(name+" failed: "+category.decode())
    return proc.stdout


def fingerprint(db):
    db.execute("SET LOCAL TIME ZONE 'UTC'")
    tables = db.execute("SELECT tablename AS name FROM pg_tables WHERE schemaname='ecg_staging' "
                        "ORDER BY tablename").fetchall()
    if not {"users","reviews","sources","migrations","sessions","email_challenges","quotas"}.issubset({t["name"] for t in tables}):
        raise RuntimeError("Staging schema is incomplete")
    from psycopg import sql
    state = {}
    for item in tables:
        name = item["name"]
        if name in SKIP:
            continue
        rows = db.execute(sql.SQL("SELECT sha256(convert_to(to_jsonb(t)::text,'UTF8')) AS h FROM "
                                  "ecg_staging.{} t ORDER BY 1").format(sql.Identifier(name)))
        h = sha256()
        for row in rows:
            h.update(row["h"])
        state[name] = [rows.rowcount,h.hexdigest()]
    return state


def backup(url=None):
    url = url or configured_url()
    target = urlsplit(url)
    ref = project_ref()
    direct = target.hostname == f"db.{ref}.supabase.co"
    pool = (target.hostname or "").endswith(".pooler.supabase.com") and (target.username or "").endswith("." + ref)
    if not (direct or pool) or target.path != "/postgres":
        raise ValueError("Wrong source project")
    with connection(url) as db:
        db.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY")
        if db.execute("SELECT current_user AS name").fetchone()["name"]=="ecg_staging_backup":
            # Never silently accept a backup filtered by a missing RLS policy.
            if not db.execute("SELECT EXISTS(SELECT FROM ecg_staging.users WHERE role='owner') AND "
                              "NOT has_table_privilege(current_user,'ecg_staging.users','DELETE') AND "
                              "NOT has_schema_privilege(current_user,'ecg_accounts','USAGE') AS ok").fetchone()["ok"]:
                raise RuntimeError("Unexpected backup role access")
            protected = db.execute("SELECT relname FROM pg_class WHERE relnamespace='ecg_staging'::regnamespace "
                                   "AND relrowsecurity").fetchall()
            expected_rls = {"users","sessions","email_challenges"}
            if db.execute("SELECT to_regclass('ecg_staging.credential_mail') AS t").fetchone()["t"]:
                expected_rls.add("credential_mail")
            if db.execute("SELECT to_regclass('ecg_staging.worker_activity') AS t").fetchone()["t"]:
                expected_rls.add("worker_activity")
            if {r["relname"] for r in protected} != expected_rls:
                raise RuntimeError("Review new RLS policies before continuing")
        size = db.execute("SELECT sum(pg_total_relation_size(c.oid)) AS n FROM pg_class c "
                          "JOIN pg_namespace n ON n.oid=c.relnamespace WHERE n.nspname='ecg_staging' "
                          "AND c.relkind='r'").fetchone()["n"]
        if not size or size > LIMIT:
            raise RuntimeError("Requires streaming backup for larger databases")
        snapshot = db.execute("SELECT pg_export_snapshot() AS token").fetchone()["token"]
        expected = fingerprint(db)
        archive = pg(url,"pg_dump","--format=custom","--enable-row-security","--schema=ecg_staging","--snapshot="+snapshot,
                     "--lock-wait-timeout=10s",*["--exclude-table-data=ecg_staging."+t for t in sorted(SKIP)])
    if not archive.startswith(b"PGDMP") or len(archive)>LIMIT:
        raise RuntimeError("Invalid or oversized archive")
    sealed = dpapi(json.dumps(expected,sort_keys=True).encode()+b"\n"+archive)
    path = ROOT / datetime.now(timezone.utc).strftime("staging-%Y%m%dT%H%M%S%fZ.pg.dpapi")
    partial = path.with_suffix(".partial")
    with partial.open("xb") as out:
        out.write(sealed)
        out.flush()
        os.fsync(out.fileno())
    partial.rename(path)
    return path


def drill(path):
    if path.resolve().parent != ROOT.resolve() or not path.name.endswith(".pg.dpapi"):
        raise ValueError("Use a private staging archive name")
    sealed = path.read_bytes()
    expected,archive = dpapi(sealed,decrypt=True).split(b"\n",1)
    with temporary_accounts(private_root=PRIVATE, empty=True) as url:
        with connection(url) as db:
            db.execute("CREATE ROLE ecg_staging_runtime NOLOGIN")
            db.execute("CREATE ROLE ecg_staging_worker NOLOGIN")
            db.execute("CREATE ROLE ecg_staging_backup NOLOGIN")
        # Hosted column version metadata is unknown to stock PostgreSQL.
        # Normalize only matching DDL in the local drill. Leave data and the archive intact.
        ddl = pg(url,"pg_restore","--no-owner","--section=pre-data","--file=-",archive=archive)
        ddl, count = re.subn(rb"(?m)^ALTER TABLE ONLY ecg_staging\.[a-z_]+ ALTER COLUMN [a-z_]+ "
                             rb"SET \(pg_attver=[0-9]+\);\r?$", b"", ddl)
        print("Local-only pg_attver statements omitted",count)
        pg(url,"psql","-X","-q","--set=ON_ERROR_STOP=1","-1","-f","-",archive=ddl)
        pg(url,"pg_restore","--exit-on-error","--single-transaction","--no-owner",
           "--section=data","--section=post-data","--dbname=postgres",archive=archive)
        with connection(url) as db:
            if db.execute("SELECT to_regclass('ecg_staging.worker_activity') AS t").fetchone()["t"]:
                if db.execute("SELECT 1 FROM ecg_staging.worker_activity LIMIT 1").fetchone():
                    raise RuntimeError("Worker pulse must not be replayed")
            if fingerprint(db)!=json.loads(expected):
                raise RuntimeError("Restored contents differ")
            if db.execute("SELECT to_regclass('ecg_staging.credential_mail') AS t").fetchone()["t"]:
                if db.execute("SELECT 1 FROM ecg_staging.credential_mail LIMIT 1").fetchone():
                    raise RuntimeError("Notification outbox must be empty after restore")
            flags = db.execute("SELECT NOT EXISTS(SELECT FROM ecg_staging.sessions) "
                "AND NOT EXISTS(SELECT FROM ecg_staging.email_challenges) "
                "AND NOT EXISTS(SELECT FROM ecg_staging.quotas) AS clean, "
                "NOT has_table_privilege('ecg_staging_worker','ecg_staging.users','SELECT') "
                "AND has_table_privilege('ecg_staging_worker','ecg_staging.approved','SELECT') "
                "AND has_table_privilege('ecg_staging_runtime','ecg_staging.users','SELECT') AS roles, "
                "(SELECT relrowsecurity FROM pg_class WHERE oid='ecg_staging.users'::regclass) AS rls, "
                "NOT EXISTS (SELECT FROM ecg_staging.sources WHERE raw IS NOT NULL "
                "AND sha<>encode(sha256(raw),'hex')) AS integrity").fetchone()
            if not all(flags.values()):
                raise RuntimeError("Restored security or integrity checks failed")
    print("Local restore passed",len(json.loads(expected)),"persistent tables, empty temporary tables, grants, RLS and source integrity")
    print("Encrypted archive",path.name,"SHA256",sha256(sealed).hexdigest())


if __name__=="__main__":
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--verify",metavar="ARCHIVE_NAME",help="Repeat local restore without contacting Supabase")
    args=parser.parse_args()
    if os.name!="nt" or not (PRIVATE/"web-url.dpapi").exists():
        raise SystemExit("Use the provisioned private Windows installation")
    os.environ.pop("ECG_DB_SCHEMA",None)
    ROOT.mkdir(exist_ok=True)
    drill(ROOT/args.verify if args.verify else backup())
