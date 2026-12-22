"""PostgreSQL account storage and one-time import of previous local registrations."""
import argparse
from contextlib import contextmanager
import os
from pathlib import Path
import re
import sqlite3
from threading import BoundedSemaphore

SLOTS = BoundedSemaphore(10)
from urllib.parse import urlsplit

import psycopg
from psycopg.conninfo import conninfo_to_dict
from psycopg.rows import dict_row

PROJECT = Path(__file__).resolve().parents[1]
PRIVATE = PROJECT / ".runtime" / "accounts"
DSN_FILE = PRIVATE / "supabase-dsn.txt"
ENV_FILE = PROJECT / ".env"
MIGRATION = PROJECT / "supabase/migrations/202612120001_ecg_accounts.sql"


class AccountStoreUnavailable(RuntimeError):
    pass


# Only static SQL identifiers are mapped. Bound parameter values never pass
# through this mapping. Stage roles cannot read the live account schema.
STAGING_NAMES = {
    "ecg_accounts": "ecg_staging",
    "ecg_runtime": "ecg_staging_runtime",
    "ecg_worker": "ecg_staging_worker",
}
STAGING_IDENTIFIER = re.compile(r"\b(?:ecg_accounts|ecg_runtime|ecg_worker)\b")


class StagingConnection(psycopg.Connection):
    def execute(self, query, params=None, **kwargs):
        if not isinstance(query, str):
            raise TypeError("Only static SQL statements are supported in staging.")
        query = STAGING_IDENTIFIER.sub(lambda match: STAGING_NAMES[match.group()], query)
        return super().execute(query, params, **kwargs)


def configured_url():
    value = os.environ.get("ECG_SUPABASE_DB_URL")
    if value:
        return value
    if ENV_FILE.is_file():
        for line in ENV_FILE.read_text(encoding="utf-8-sig").splitlines():
            key, separator, value = line.partition("=")
            if separator and key.strip() == "ECG_SUPABASE_DB_URL":
                value = value.strip()
                if value[:1] in ("'", '"') and value.endswith(value[0]):
                    value = value[1:-1]
                if value:
                    return value
    return DSN_FILE.read_text(encoding="utf-8-sig").strip()


@contextmanager
def connection(url=None, *, web=False):
    if not SLOTS.acquire(timeout=2):
        raise AccountStoreUnavailable("Account service is busy.")
    try:
        with _connection(url) as db:
            if web:
                db.execute("SET LOCAL statement_timeout='8s'; SET LOCAL lock_timeout='2s'; "
                           "SET LOCAL idle_in_transaction_session_timeout='20s'",prepare=False)
            yield db
    finally:
        SLOTS.release()


@contextmanager
def _connection(url):
    try:
        url = url or configured_url()
        parsed = urlsplit(url)
        if parsed.scheme not in ("postgres", "postgresql") or not parsed.hostname:
            raise ValueError("Expected PostgreSQL URI")
        options = conninfo_to_dict(url)
        local = parsed.hostname in ("127.0.0.1", "::1", "localhost")
        if not local:
            options["sslmode"] = "verify-full"
            options.setdefault("sslrootcert", "system")
        schema = os.environ.get("ECG_DB_SCHEMA", "ecg_accounts")
        if schema not in ("ecg_accounts", "ecg_staging"):
            raise ValueError("Invalid database schema")
        connect = StagingConnection.connect if schema == "ecg_staging" else psycopg.connect
        # Disposable Windows PostgreSQL clusters spawn a process for each connection.
        # Allow extra startup time only on loopback. Hosted requests retain their bound.
        db = connect(**dict(options, connect_timeout=20 if local else 5), row_factory=dict_row, prepare_threshold=None)
    except (OSError, ValueError, psycopg.Error):
        # Connection errors can contain sensitive connection details.
        raise AccountStoreUnavailable("Account storage is unavailable. Check the Supabase database connection and schema.") from None
    try:
        with db:
            yield db
    except psycopg.Error:
        raise AccountStoreUnavailable("Account database operation failed. Verify the Supabase schema and permissions.") from None


def initialize(url=None, legacy=None):
    imported = 0
    with connection(url) as db:
        db.execute("SELECT pg_advisory_xact_lock(854009321)")
        db.execute(MIGRATION.read_text(encoding="utf-8"), prepare=False)
        db.execute("CREATE TABLE IF NOT EXISTS ecg_accounts.migrations (name text PRIMARY KEY)")
        for migration in sorted(MIGRATION.parent.glob("*.sql")):
            if migration == MIGRATION:
                continue
            if db.execute("INSERT INTO ecg_accounts.migrations VALUES (%s) ON CONFLICT DO NOTHING RETURNING name",
                          (migration.name,)).fetchone():
                db.execute(migration.read_text(encoding="utf-8"), prepare=False)
        if legacy is not None:
            path = Path(legacy).resolve(strict=True)
            source = sqlite3.connect(path.as_uri() + "?mode=ro", uri=True)
            try:
                for name, hashed, role in source.execute("SELECT username,password_hash,role FROM users ORDER BY id"):
                    if role not in ("patient","researcher"):
                        raise ValueError("Unknown legacy account role")
                    created = db.execute(
                        "INSERT INTO ecg_accounts.users(username,password_hash,role,status) VALUES (%s,%s,%s,%s) "
                        "ON CONFLICT DO NOTHING RETURNING id", (name, hashed, role, "active" if role == "patient" else "pending_verification")
                    ).fetchone()
                    if created:
                        imported += 1
                    else:
                        existing = user_by_name(db,name)
                        if not existing or existing["password_hash"] != hashed or existing["role"] != role:
                            raise ValueError("Conflicting account in destination. Import rolled back.")
            finally:
                source.close()
    return imported


def user_by_name(db, name):
    if "@" in name:
        return db.execute(
            "SELECT id,password_hash,role,status FROM ecg_accounts.users "
            "WHERE coalesce(owner_email,email)=%s FOR UPDATE", (name.lower(),)
        ).fetchone()
    return db.execute(
        'SELECT id,password_hash,role,status FROM ecg_accounts.users WHERE lower(username COLLATE "C")=%s FOR UPDATE',
        (name.lower(),)
    ).fetchone()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--import-sqlite", type=Path, help="Optional read-only source. Users sign in again after the switch.")
    args = parser.parse_args()
    try:
        if not os.environ.get("ECG_MIGRATION_DB_URL"):
            parser.error("Set ECG_MIGRATION_DB_URL for the approved target.")
        count = initialize(os.environ["ECG_MIGRATION_DB_URL"],legacy=args.import_sqlite)
    except (AccountStoreUnavailable, OSError, sqlite3.Error, ValueError) as exc:
        raise SystemExit(str(exc)) from None
    print(f"PostgreSQL account tables ready. Imported {count} registrations.")
