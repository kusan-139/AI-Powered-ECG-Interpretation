"""Exercise scheduled task decisions without connecting to the hosted DB."""
from datetime import datetime,timedelta,timezone
from hashlib import sha256
import json
from unittest.mock import patch
import pytest

from tests import daily_backup as daily


@pytest.fixture
def archive(tmp_path,monkeypatch):
    for name,path in [("ROOT",tmp_path),("LAST",tmp_path/"last.json"),("STATUS",tmp_path/"status.json")]:
        monkeypatch.setattr(daily,name,path)
    path = tmp_path/"staging-20261213T095342620109Z.pg.dpapi"
    path.write_bytes(b"synthetic archive")
    now = datetime(2026,12,13,15,30).astimezone()
    daily.write_status(daily.LAST,dict(state="verified",file=path.name,
                       sha256=sha256(path.read_bytes()).hexdigest(),completed=now.astimezone(timezone.utc).isoformat()))
    return now,path


def test_daily_and_logon_cycle(archive):
    now,path=archive
    assert daily.already_verified(now+timedelta(minutes=3))
    assert daily.already_verified(now.replace(hour=1,minute=59)+timedelta(days=1))
    assert not daily.already_verified(now.replace(hour=2,minute=0)+timedelta(days=1))
    assert not daily.already_verified(now-timedelta(minutes=1))
    path.write_bytes(b"tampered")
    assert not daily.already_verified(now)


def test_errors_keep_last_good_backup(archive):
    _,path=archive
    before=daily.LAST.read_bytes()
    with patch.object(daily.shutil,"disk_usage") as usage:
        usage.return_value.free=0
        with pytest.raises(RuntimeError,match="Low disk"):
            daily.run(force=True)
    assert json.loads(daily.STATUS.read_text())["state"]=="failed"
    assert daily.LAST.read_bytes()==before and path.exists()


def test_failed_restore_cannot_be_marked_successful(archive):
    _,path=archive
    before=daily.LAST.read_bytes()
    with patch.object(daily,"pg_bin",return_value=path.parent/"postgresql-17.11"), \
         patch.object(daily,"KEY",path),patch.object(daily,"dpapi",return_value=(
            "postgresql://ecg_staging_backup."+daily.REF+"@localhost/postgres").encode()), \
         patch.object(daily,"backup",return_value=path),patch.object(daily,"drill",side_effect=ValueError("private fixture")):
        (path.parent/"postgresql-17.11").mkdir()
        (path.parent/"postgresql-17.11"/"postgres.exe").touch()
        with pytest.raises(ValueError):
            daily.run(force=True)
    assert daily.LAST.read_bytes()==before
    assert json.loads(daily.STATUS.read_text())["stage"]=="restore"
    assert "private fixture" not in daily.STATUS.read_text()
