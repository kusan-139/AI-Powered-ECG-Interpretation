from copy import deepcopy

import pytest

from tests.private_release import check_history, health, validate_browser


def test_release_waits_for_complete_poll(monkeypatch):
    from tests import private_release as release
    sample = dict(at=100, native="present", https={"state": "healthy"}, backup_checked=True, alerts=[])
    pending = dict(at=100, pending=True, active=[])
    ready = dict(at=100, pending=False, active=[])
    responses = iter([sample, dict(ready, at=99), sample, pending, sample, ready])
    waits = []
    monkeypatch.setattr(release, "time", lambda: 110)
    monkeypatch.setattr(release, "read", lambda path: next(responses))
    monkeypatch.setattr(release, "sleep", waits.append)
    assert release.current_health()["at"] == 100 and waits == [1, 1]
    monkeypatch.setattr(release, "read", lambda path: sample if path.name == "health.json" else pending)
    with pytest.raises(ValueError):
        release.current_health()
    assert len(waits) == 32


def test_browser_must_match_current_artifacts_and_coverage():
    lock = {str(i): str(i) for i in range(7)}
    sources = {"code": "current"}
    evidence = dict(synthetic=True, page_errors=0, checkpoints=lock, models=list(lock), sources=sources,
                    steps=["signin pending", "signin patient", "patient help", "signin researcher",
                           "signin owner", "waveform attribution", "save comparison review",
                           "mitbih 360 beat", "adjudication reflected in researcher history"])
    validate_browser(evidence, lock, sources)
    for key, value in (("steps", []), ("page_errors", 1), ("synthetic", False),
                       ("sources", {}), ("checkpoints", {"0": "other"}), ("models", list(lock)[:6])):
        with pytest.raises(ValueError):
            validate_browser({**evidence, key: value}, lock, sources)


def test_history_pins_image_and_every_rollback():
    baselines = {str(i): str(i) for i in range(7)}
    jobs = {k: dict(baseline=k, promoted_in_fixture=True, rollback=True, artifact=k) for k in baselines}
    original = dict(version=2, synthetic=True, web_image="image", https_identity="https", jobs=jobs)
    check_history(original, "image", "https", baselines)
    for key in ("web_image", "https_identity", "synthetic"):
        with pytest.raises(ValueError):
            check_history({**original, key: None}, "image", "https", baselines)
    for key in ("rollback", "baseline", "promoted_in_fixture", "artifact"):
        data = deepcopy(original)
        data["jobs"]["0"][key] = "1"
        with pytest.raises(ValueError):
            check_history(data, "image", "https", baselines)
    del jobs["1"]
    with pytest.raises(ValueError):
        check_history(original, "image", "https", baselines)


def test_stale_missing_and_failed_monitor_block_verification():
    data = dict(at=100, backup_checked=True, native="present", https={"state": "healthy"}, alerts=["disk"])
    alerts = dict(active=["disk"], pending=False, at=100)
    assert health(data, 110, alerts)["disk_warning"]
    for mismatch in (dict(at=99), dict(pending=True), dict(active=["disk", "dashboard"])):
        with pytest.raises(ValueError):
            health(data, 110, {**alerts, **mismatch})
    for overrides in (dict(at=111), dict(at=-400), dict(backup_checked=False),
                      dict(alerts=["disk", "worker"]), dict(native="conflict"), dict(https={"state":"paused"})):
        with pytest.raises(ValueError):
            health({**data, **overrides}, 110, alerts)
