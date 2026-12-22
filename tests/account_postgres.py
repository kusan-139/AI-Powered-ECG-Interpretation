"""Isolated PostgreSQL instance for account integration tests and local HTTP benchmarks."""
from contextlib import contextmanager
import os
from pathlib import Path
import secrets
import socket
import subprocess
from tempfile import TemporaryDirectory

from api.account_db import PROJECT, initialize


def restricted(url,group):
    from psycopg import sql
    from api.account_db import connection
    from urllib.parse import urlsplit
    assert urlsplit(url).hostname=="127.0.0.1" and group in ("ecg_runtime","ecg_worker")
    user = "fixture_"+secrets.token_hex(5)
    password = secrets.token_hex(24)
    with connection(url) as db:
        db.execute(sql.SQL("CREATE ROLE {} LOGIN PASSWORD {} IN ROLE {}").format(
            sql.Identifier(user),sql.Literal(password),sql.Identifier(group)))
    return "postgresql://"+user+":"+password+"@"+url.split("@",1)[1]


@contextmanager
def temporary_accounts(*, private_root=None, empty=False):
    from postgresql_binaries import bin as pg_bin

    tmp = private_root or PROJECT / ".runtime" / "tmp"
    tmp.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(dir=tmp, prefix="account-pg-") as directory:
        folder = Path(directory)
        data = folder / "data"
        pwfile = folder / "init-password"
        password = secrets.token_urlsafe(30)
        pwfile.write_text(password + "\n", encoding="ascii")
        opts = dict(check=True, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                    creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        binaries = pg_bin()
        suffix = ".exe" if os.name == "nt" else ""
        subprocess.run([binaries/("initdb"+suffix), "-D", data, "-U", "postgres", "-A", "scram-sha-256",
                        "--encoding=UTF8", "--locale=C", "--no-sync", "--pwfile", pwfile], **opts)
        pwfile.unlink()
        with socket.socket() as sock:
            sock.bind(("127.0.0.1",0))
            port = sock.getsockname()[1]
        control = [binaries/("pg_ctl"+suffix), "-D", data, "-w"]
        subprocess.run([*control, "-l", folder/"server.log", "-o", f"-h 127.0.0.1 -p {port}", "start"], **opts)
        try:
            url = f"postgresql://postgres:{password}@127.0.0.1:{port}/postgres"
            if not empty:
                initialize(url)
            yield url
        finally:
            subprocess.run([*control, "-m", "fast", "stop"], **opts)
