"""No real files, queues or disk pressure are needed to test the safety boundaries."""
from copy import deepcopy
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

import pytest

from api import monitor, worker
from tests.check_rollback import verify


@pytest.mark.parametrize("mb,flags", [(5120, []), (5119, ["disk"]), (1536, ["disk"]),
    (1535, ["disk", "disk_reserve"]), (1024, ["disk","disk_reserve"]),
    (1023, ["disk","disk_reserve","disk_critical"])])
def test_host_thresholds_and_staging_queue(monkeypatch, tmp_path, mb, flags):
    monkeypatch.setenv("ECG_DB_SCHEMA", "ecg_staging")
    monkeypatch.setenv("ECG_CANDIDATE_DIR", str(tmp_path))
    free = mb * 1024**2
    monkeypatch.setattr(worker.shutil, "disk_usage", lambda p: SimpleNamespace(free=free))
    assert worker.staging_space_available() == (mb >= 1536)
    with patch.object(monitor, "database_checks", return_value=[]):
        data = monitor.check(tmp_path, 8091, probe_native=False)
    assert data["free_bytes"] == free
    assert [v for v in data["alerts"] if v.startswith("disk")] == flags


def test_low_space_keeps_worker_alive_without_claiming_work(monkeypatch):
    monkeypatch.setenv("ECG_WORKER_DB_URL","fixture")
    db = MagicMock()
    db.execute.return_value.fetchone.return_value = {"acquired": True}
    with patch.object(worker, "connection") as conn, patch.object(worker, "check_worker"), \
         patch.object(worker, "staging_space_available", return_value=False), \
         patch.object(worker, "pulse") as pulse, patch.object(worker, "process") as train:
        conn.return_value.__enter__.return_value = db
        assert not worker.once("cuda:0")
        pulse.assert_called_once_with(db, "cuda:0")
        train.assert_not_called()
        db.commit.assert_called_once()
        assert db.execute.call_count == 1
        assert "pg_try_advisory_lock" in db.execute.call_args.args[0]


def test_staging_missing_disk_cannot_start(monkeypatch):
    monkeypatch.setenv("ECG_DB_SCHEMA", "ecg_staging")
    monkeypatch.delenv("ECG_CANDIDATE_DIR", raising=False)
    assert not worker.staging_space_available()
    monkeypatch.setenv("ECG_DB_SCHEMA", "ecg_accounts")
    assert worker.staging_space_available()


def test_reject_partial_or_inconsistent_image_switch():
    locks = {str(i): str(i) for i in range(8)}
    rows = [dict(step=s, synthetic=True, checkpoints=locks, pending_sha256="a"*64,
                 referrer_policy="no-referrer" if i==1 else "same-origin", opaque_origin_status=403)
            for i,s in enumerate(("current", "previous", "restored"))]
    images = ["new","old","new"]
    verify(rows, images, "new", "old", locks)
    for key, val in (("pending_sha256","b"*64), ("synthetic",False), ("step","current"),
                     ("checkpoints",{}), ("referrer_policy","no-referrer"), ("opaque_origin_status",200)):
        changed = deepcopy(rows)
        changed[-1][key] = val
        with pytest.raises(ValueError):
            verify(changed, images, "new", "old", locks)
    with pytest.raises(ValueError):
        verify(rows, images[:2], "new", "old", locks)
    with pytest.raises(ValueError):
        verify(rows[:2], images, "new", "old", locks)
