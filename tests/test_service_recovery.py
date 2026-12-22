"""Private health reporting, without live credentials or Windows processes."""
import json
from time import time
from unittest.mock import patch

import pytest

from api import monitor
from tests.test_private_https import local


@pytest.fixture
def services(tmp_path):
    (tmp_path / "localhost.crt").write_text(local.certificate()["cert"], encoding="ascii")
    return dict(native="started", recovery=True, restored=True,
                https=dict(state="healthy", fresh=True, alerts=["limited"],
                           requests=dict(total=20, failed=0, denied=1, limited=12, slow=0)))


def test_dashboard_counts_and_alerts_are_separate(tmp_path, services):
    report = dict(alerts=["disk"], requests={"total": 1}, at=int(time()))
    monitor.private_services(report, services, tmp_path)
    assert report["alerts"] == ["disk", "https_http_limited"]
    assert report["requests"]["total"] == 1
    assert report["https"]["requests"]["total"] == 20
    assert report["https"]["restored"] and report["recovery"]
    assert 88 <= report["https"]["certificate_days"] <= 90


@pytest.mark.parametrize("days,reason", [(80, "expiring"), (91, "invalid"), (-2, "invalid")])
def test_check_cert(tmp_path, services, days, reason):
    report = dict(alerts=[], at=int(time()) + days*86400)
    monitor.private_services(report, services, tmp_path)
    assert "https_certificate_" + reason in report["alerts"]


@pytest.mark.parametrize("state", ["offline", "unhealthy", "unverified", "conflict", "paused",
                                   "partial", "unreachable", "probe_failed", "starting", "stopped"])
def test_unavailable_never_reports_live_counts(tmp_path, services, state):
    services["https"]["state"] = state
    report = dict(alerts=[], at=int(time()))
    monitor.private_services(report, services, tmp_path)
    assert report["alerts"] == ["https_" + state]
    assert report["https"]["requests"] == {}


@pytest.mark.parametrize("field,value", [("alerts", ["secret"]), ("fresh", False),
                                         ("requests", {"secret": "secret"}), ("state", "secret")])
def test_no_arbitrary_fields(tmp_path, services, field, value):
    services["native"] = "secret"
    services["https"][field] = value
    report = dict(alerts=[], at=int(time()))
    monitor.private_services(report, services, tmp_path)
    assert "native_failed" in report["alerts"]
    assert any(alert.startswith("https_") for alert in report["alerts"])
    assert "secret" not in json.dumps(report)


def test_skip_conflicting_listener(tmp_path):
    with patch.object(monitor, "database_checks", return_value=[]), patch.object(monitor, "build_opener") as opener:
        report = monitor.check(tmp_path, 8091, probe_native=False)
    opener.assert_not_called()
    assert "web" in report["alerts"]
