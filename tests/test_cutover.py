"""Rehearse the original two-table installation upgrade without any hosted writes."""
from api.account_db import MIGRATION, connection, initialize
from tests.account_postgres import temporary_accounts, restricted


def test_original_installation_upgrade(monkeypatch):
    monkeypatch.delenv("ECG_DB_SCHEMA", raising=False)
    with temporary_accounts(empty=True) as url:
        with connection(url) as db:
            db.execute(MIGRATION.read_text(encoding="utf-8"), prepare=False)
            db.execute("INSERT INTO ecg_accounts.users(username,role,password_hash) VALUES "
                       "('test-user','patient','fixture-a'),('test-doctor','researcher','fixture-b')")
            db.execute("INSERT INTO ecg_accounts.sessions SELECT repeat('a',64),id,4000000000 "
                       "FROM ecg_accounts.users WHERE role='researcher'")
        initialize(url)
        initialize(url)
        with connection(restricted(url,"ecg_runtime")) as db:
            people = db.execute("SELECT username,role,status,password_hash FROM ecg_accounts.users "
                                "ORDER BY id").fetchall()
            assert people == [
                dict(username="test-user", role="patient", status="active", password_hash="fixture-a"),
                dict(username="test-doctor", role="researcher", status="pending_verification", password_hash="fixture-b")
            ]
            assert not db.execute("SELECT 1 FROM ecg_accounts.sessions").fetchone()
            assert not db.execute("SELECT 1 FROM ecg_accounts.email_challenges").fetchone()
            assert not db.execute("SELECT has_column_privilege(current_user,'ecg_accounts.users',"
                                  "'role','UPDATE') AS allowed").fetchone()["allowed"]
        with connection(restricted(url,"ecg_worker")) as db:
            assert not db.execute("SELECT 1 FROM ecg_accounts.approved").fetchone()
            for table in ("users","credentials","sessions","email_challenges","sources"):
                assert not db.execute("SELECT has_table_privilege(current_user,%s,'SELECT') AS allowed",
                                      ("ecg_accounts."+table,)).fetchone()["allowed"]
