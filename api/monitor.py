"""Private service check. Exits nonzero for a failed check, including missing telemetry."""
import argparse
from datetime import datetime, timezone
from hashlib import file_digest
import json
import os
from pathlib import Path
import re
import shutil
import sys
from time import time
from urllib.request import build_opener, ProxyHandler, HTTPRedirectHandler

from api.account_db import connection
from api.operations import summarize, check_role


class LocalOnly(HTTPRedirectHandler):
    def redirect_request(self, *args):
        return None


def backup_ok(folder, now):
    status = json.loads((folder/"last-verified.json").read_text())
    current = json.loads((folder/"status.json").read_text())
    if current["state"]=="failed" or status["state"]!="verified" or status["stage"]!="complete":
        return False
    # Compare both times at the monitor's one-second resolution.
    if not 0 <= int(now)-int(datetime.fromisoformat(status["completed"]).timestamp()) <= 36*3600:
        return False
    if not re.fullmatch(r"staging-\d+T\d+Z\.pg\.dpapi",status["file"]):
        return False
    archive = folder/status["file"]
    if archive.is_symlink() or not archive.stat().st_size:
        return False
    with archive.open("rb") as f:
        return file_digest(f,"sha256").hexdigest()==status["sha256"]


def database_checks():
    with connection(os.environ["ECG_SUPABASE_DB_URL"]) as db:
        db.execute("SET TRANSACTION READ ONLY")
        db.execute("SET LOCAL statement_timeout='8s'")
        check_role(db,"web")
        row = db.execute("""
            SELECT EXISTS(SELECT FROM ecg_accounts.worker_activity
                    WHERE seen>now()-CASE WHEN job IS NULL THEN interval '2 minutes'
                                          ELSE interval '6 hours' END) AS recent,
                   EXISTS(SELECT FROM ecg_accounts.jobs WHERE state='failed' AND NOT invalidated) AS failed,
                   EXISTS(SELECT FROM ecg_accounts.jobs WHERE state='queued'
                             AND created<now()-interval '6 hours') AS backlog,
                   EXISTS(SELECT FROM ecg_accounts.credential_mail WHERE status='failed') AS mail
        """).fetchone()
    flags=[] if row["recent"] else ["worker"]
    return flags+[key for key in ("failed","backlog","mail") if row[key]]


def check(folder, port, backups=None, *, probe_native=True):
    now=int(time())
    flags=[]
    counts={}
    try:
        if not probe_native:
            raise RuntimeError("No verified Windows listener")
        with build_opener(ProxyHandler({}),LocalOnly()).open(f"http://127.0.0.1:{port}/api/ready",timeout=10) as r:
            ready=json.loads(r.read(4096))
            if ready["status"]!="ready" or not all(ready["models"].get(k) for k in ("mitbih","ptbxl")):
                flags.append("models")
    except Exception:
        flags.append("web")
    try:
        counts,alerts=summarize(folder,now)
        flags.extend("http_"+a for a in alerts)
        if (folder/"requests.jsonl").stat().st_mtime < now-300:
            flags.append("stale_logs")
    except Exception:
        flags.append("logs")
    try:
        flags.extend(database_checks())
    except Exception:
        flags.append("database")
    if backups is not None:
        try:
            valid=backup_ok(backups,now)
        except Exception:
            valid=False
        if not valid:
            flags.append("backup")
    free=shutil.disk_usage(folder).free
    if free < 5*1024**3:
        flags.append("disk")
    if free < 1536*1024**2:
        flags.append("disk_reserve")
    if free < 1024**3:
        flags.append("disk_critical")
    return dict(at=now,utc=datetime.fromtimestamp(now,timezone.utc).isoformat(timespec="seconds"),free_bytes=free,
                alerts=flags,requests=counts,backup_checked=backups is not None)


def private_services(report, services, folder):
    """Only fixed states and aggregate counts may reach the owner dashboard."""
    from cryptography import x509

    flags=report["alerts"]
    native=services.get("native")
    if native not in ("present","started","absent","starting","conflict","failed"):
        native="failed"
    report["native"]=native
    report["recovery"]=services.get("recovery") is True
    if native not in ("present","started"):
        flags.append("native_"+native)
    data=services.get("https")
    if not isinstance(data,dict):
        data={}
    state=data.get("state")
    if state not in ("healthy","offline","stopped","partial","unverified","unhealthy","starting",
                     "unreachable","conflict","paused","probe_failed","failed"):
        state="failed"
    result=report["https"]=dict(state=state,restored=services.get("restored") is True,requests={})
    if state!="healthy":
        flags.append("https_"+state)
    else:
        keys={"denied","failed","limited","slow","total"}
        counts=data.get("requests")
        alerts=data.get("alerts")
        if (isinstance(counts,dict) and set(counts)==keys
                and type(counts["total"]) is int
                and all(type(v) is int and 0<=v<=counts["total"] for v in counts.values())
                and isinstance(alerts,list) and all(isinstance(a,str) and a in keys for a in alerts)):
            result["requests"]=counts
            flags.extend("https_http_"+a for a in sorted(set(alerts)))
        else:
            flags.append("https_logs")
        if data.get("fresh") is not True:
            flags.append("https_stale_logs")
    try:
        path=folder/"localhost.crt"
        if path.is_symlink():
            raise ValueError("Unexpected certificate path")
        cert=x509.load_pem_x509_certificate(path.read_bytes())
        now=datetime.fromtimestamp(report["at"],timezone.utc)
        result["certificate_days"]=(cert.not_valid_after_utc-now).days
        if not cert.not_valid_before_utc<=now<cert.not_valid_after_utc:
            flags.append("https_certificate_invalid")
        elif result["certificate_days"]<14:
            flags.append("https_certificate_expiring")
    except (OSError,ValueError):
        flags.append("https_certificate_invalid")


def summary():
    directory=os.getenv("ECG_EVENT_DIR")
    if not directory:
        return None
    try:
        report=json.loads((Path(directory)/"health.json").read_text())
        if 0<=time()-report["at"]<=420:
            return report
    except (OSError,KeyError,ValueError,TypeError):
        pass
    return {"alerts":["Monitoring data missing or stale"]}


if __name__=="__main__":
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--port",required=True,type=int)
    parser.add_argument("--backups",type=Path)
    parser.add_argument("--private-services",action="store_true")
    args=parser.parse_args()
    directory=Path(os.environ["ECG_EVENT_DIR"])
    services=json.loads(sys.stdin.readline(4096)) if args.private_services else None
    report=check(directory,args.port,args.backups,
                 probe_native=not args.private_services or services.get("native") in ("present","started"))
    if args.private_services:
        private_services(report,services,directory)
    temp=directory/("health-"+str(os.getpid())+".tmp")
    temp.write_text(json.dumps(report),encoding="ascii")
    temp.replace(directory/"health.json")
    print(json.dumps(report))
    raise SystemExit(1 if report["alerts"] else 0)
