"""Use disposable identities and test missing, stale and contradictory restart evidence."""
import json
import secrets
from copy import deepcopy
from urllib.parse import urlsplit
from unittest.mock import patch

import pytest

from api import account_db
from api.accounts import CSRF_COOKIE, SESSION_COOKIE
from api.app import app
from tests.account_support import form_post, register
from tests.private_release import completed_timings, continuity, stable_polls


def test_release_requires_finished_timings_from_both_scheduled_runs(tmp_path):
    path = tmp_path / "monitor-timing.json"
    samples = [dict(started=t, at=t+5, diskWarning=False) for t in (110, 410)]
    stages = dict.fromkeys(("startup", "launch", "native", "inspect", "tls", "monitor",
                            "dashboard", "alerts", "journal"), 1000)
    runs = [dict(at=t+1, scheduled=True, result="healthy", stage="journal", timeout=None,
                 elapsedMs=9000, durationsMs=stages) for t in (110, 410)]
    path.write_text(json.dumps(dict(version=1, runs=runs)))
    assert [r["elapsed_ms"] for r in completed_timings(path, samples)] == [9000, 9000]
    for change in (dict(result="interrupted"), dict(timeout="dashboard"), dict(result="running"),
                   dict(at=220), dict(scheduled=False), dict(elapsedMs=1), dict(result="alert"),
                   dict(elapsedMs=120000, durationsMs={**stages, "inspect": 112000})):
        path.write_text(json.dumps(dict(version=1, runs=[{**runs[0], **change}, runs[1]])))
        with pytest.raises(ValueError):
            completed_timings(path, samples)


def test_wait_for_journal_commit(tmp_path, monkeypatch):
    from tests import private_release as release
    path = tmp_path / "journal.json"
    path.write_text('{"samples":[{"at":100}]}')
    waits = []
    monkeypatch.setattr(release, "sleep", waits.append)
    with pytest.raises(ValueError, match="scheduled journal"):
        release.completed_journal(path, 400)
    assert len(waits) == 15
    monkeypatch.setattr(release, "sleep", lambda _: path.write_text('{"samples":[{"at":400}]}'))
    assert release.completed_journal(path, 400)["samples"][-1]["at"] == 400


def test_two_good_observations_required():
    restart = dict(mode="afterboot", boot=50, bootRecord=23, resume=0, at=460, serviceChecksPassed=True, ready=True,
                   reserveBlocked=False, health=dict(at=440), tasks=dict(health=dict(started=410)))
    a = dict(started=110, at=140, ok=True, nativeStarted=True, httpsRestored=True)
    b = dict(started=410, at=440, ok=True, nativeStarted=False, httpsRestored=False)
    journal = dict(version=2, boot=50, record=23, resume=0, samples=[a,b], first=a, firstStableAt=440,
                   gapCount=0, lastGap=None, stableSince=110)
    assert stable_polls(restart, journal, 490, 440)["starts"] == [110,410]
    for changes in (dict(boot=51),dict(samples=[b]),dict(samples=[a,a]),dict(version=1),dict(firstStableAt=None),
                    dict(record=24),dict(resume=85),dict(stableSince=None),dict(gapCount=1)):
        with pytest.raises(ValueError):
            stable_polls(restart, {**journal, **changes}, 490, 440)
    for index, changes in [(0,dict(ok=False)), (1,dict(ok=False)), (0,dict(started=49)),
                           (1,dict(httpsRestored=True)), (1,dict(nativeStarted=True)), (1,dict(started=330))]:
        modified = deepcopy(journal)
        modified["samples"][index].update(changes)
        with pytest.raises(ValueError):
            stable_polls(restart, modified, 490, 440)
    for now, latest in [(901,440), (459,440), (490,439)]:
        with pytest.raises(ValueError):
            stable_polls(restart, journal, now, latest)
    for changes in (dict(ready=False),dict(mode="exercise"),dict(health=dict(at=140)),dict(reserveBlocked=True)):
        with pytest.raises(ValueError):
            stable_polls({**restart, **changes}, journal, 490, 440)
    with pytest.raises(ValueError):
        continuity("../afterboot-20261220T084809896Z.json", 440)


def test_sleep_requires_fresh_pair_even_with_regular_poll_interval():
    gap = dict(previous=100, next=14500, seconds=14400)
    a = dict(started=14500, at=14510, ok=True, nativeStarted=False, httpsRestored=False)
    b = dict(a, started=14800, at=14810)
    restart = dict(mode="afterboot", boot=50, bootRecord=23, resume=14499, at=14811,
                   serviceChecksPassed=True, ready=True, reserveBlocked=False,
                   health=dict(at=14810), tasks=dict(health=dict(started=14800)))
    journal = dict(version=2, boot=50, record=23, resume=14499, samples=[a,b],
                   first=dict(started=100), firstStableAt=14810, gapCount=1, lastGap=gap, stableSince=14500)
    assert stable_polls(restart, journal, 14812, 14810)["last_gap"] == gap
    for invalid in (dict(gap, seconds=5),dict(gap,next=14501),dict(gap,previous=30)):
        with pytest.raises(ValueError):
            stable_polls(restart, dict(journal,lastGap=invalid), 14812, 14810)
    with pytest.raises(ValueError):
        stable_polls(dict(restart,resume=14700), dict(journal,resume=14700), 14812, 14810)


def test_signin_recovery_on_disposable_database(account_url, monkeypatch, caplog):
    assert urlsplit(account_url).hostname == "127.0.0.1"
    monkeypatch.setitem(app.config, "ECG_SUPABASE_DB_URL", account_url)
    creds = dict(username="check-"+secrets.token_hex(5), password=secrets.token_urlsafe(24))
    client = app.test_client()
    assert register(client, dict(**creds, role="researcher", full_name="Test Researcher",
                                council="Test Council", registration_id=creds["username"],
                                jurisdiction="India")).status_code == 303
    with account_db.connection(account_url) as db:
        db.execute("UPDATE ecg_accounts.credentials SET outcome='identity_proof' WHERE registration_id=%s",
                   (creds["username"],))
        db.execute("UPDATE ecg_accounts.users SET status='active' WHERE username=%s", (creds["username"],))
    with patch.object(account_db, "SLOTS") as slots:
        slots.acquire.return_value = False
        assert form_post(client, "/signin", creds).status_code == 503
        assert client.get_cookie(SESSION_COOKIE) is None
        slots.release.assert_not_called()
    with patch.object(account_db.psycopg, "connect", side_effect=OSError("private-diagnostic-fixture")):
        failure = form_post(client, "/signin", creds)
        assert failure.status_code == 503 and client.get_cookie(SESSION_COOKIE) is None
        for text in ("private-diagnostic-fixture", creds["password"], account_url):
            assert text not in failure.text and text not in caplog.text
    tokens = set()
    for _ in range(10):
        assert form_post(client, "/signin", creds).status_code == 303
        token = client.get_cookie(SESSION_COOKIE).value
        assert token not in tokens
        tokens.add(token)
        assert client.get("/ptbxl.html").status_code == 200
        csrf = client.get_cookie(CSRF_COOKIE).value
        assert client.post("/signout",data=dict(csrf=csrf)).status_code == 303
        assert client.get_cookie(SESSION_COOKIE) is None
