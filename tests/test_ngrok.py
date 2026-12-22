"""No network, no real account, no ngrok login during these checks."""
import io
from pathlib import Path
from unittest.mock import MagicMock

import pytest
import requests

from docker import ngrokbridge as bridge

ROOT = Path(__file__).resolve().parents[1]
DOMAIN = "fixture-name.ngrok-free.dev"


@pytest.mark.parametrize("host", ["example.org", "user@foo.ngrok-free.app", "a.ngrok-free.app.invalid",
                                  "a.ngrok-free.app:8443", "a.ngrok-free.dev#abc",
                                  "x.ngrok-free.app\n", "http://example.ngrok-free.dev"])
def test_free_origin_allowlist(host):
    with pytest.raises(ValueError):
        bridge.origin(host)


def test_vercel_export_uses_only_the_template(monkeypatch, tmp_path):
    (tmp_path / "vercel-link").mkdir()
    template = (ROOT / "vercel-link/index.html").read_text(encoding="utf-8")
    (tmp_path / "vercel-link/index.html").write_text(template, encoding="utf-8")
    base = tmp_path / ".runtime/docker/ngrok"
    base.mkdir(parents=True)
    monkeypatch.setattr(bridge, "__file__", str(tmp_path / "docker/ngrokbridge.py"))
    monkeypatch.setattr(bridge.sys, "argv", ["bridge", "export", DOMAIN])
    bridge.main()
    site = base / "vercel-site"
    assert list(site.iterdir()) == [site / "index.html"]
    page = (site / "index.html").read_text(encoding="utf-8")
    assert page.count("https://" + DOMAIN + "/open") == 1
    assert "example.org" not in page
    (site / ".env").write_text("dummy")
    with pytest.raises(ValueError):
        bridge.main()


def test_agent_has_fixed_tls_origin_and_no_token_in_arguments():
    command = bridge.command(DOMAIN)
    assert command[2] == "https://localhost:9443"
    assert "--url=https://" + DOMAIN in command
    assert "--inspect=false" in command and "--upstream-tls-verify" in command
    assert "--upstream-tls-verify-cas=" + bridge.PIN in command
    assert not any("authtoken" in item for item in command)


def test_external_probe_requires_this_instance(monkeypatch):
    factory = MagicMock()
    client = factory.return_value.__enter__.return_value
    monkeypatch.setattr(requests, "Session", factory)
    reply = client.get.return_value
    reply.status_code = 401
    reply.headers = {"X-ECG-Instance": "first"}
    assert bridge.challenge(DOMAIN, "first", external=True)
    client.get.assert_called_once_with("https://" + DOMAIN + "/open", allow_redirects=False,
                                       timeout=5, stream=True)
    assert client.trust_env is False
    assert not bridge.challenge(DOMAIN, "second", external=True)
    for status in (200, 302, 403, 429, 502):
        reply.status_code = status
        assert not bridge.challenge(DOMAIN, "first", external=True)
    client.get.side_effect = requests.Timeout
    assert not bridge.challenge(DOMAIN, "first", external=True)


def test_invitation_boundary_removes_secret_and_requires_session():
    app = MagicMock(return_value=[b"app"])
    middleware = bridge.Invitation(app, DOMAIN, bridge.auth_digest("fixture"), "unique")
    env = {"REQUEST_METHOD": "POST", "PATH_INFO": "/signin", "wsgi.url_scheme": "https",
           "REMOTE_ADDR": "192.0.2.2", "HTTP_HOST": DOMAIN, "wsgi.input": io.BytesIO()}
    start = MagicMock()
    middleware(dict(env), start)
    assert start.call_args.args[0].startswith("403")
    env["HTTP_ORIGIN"] = bridge.origin(DOMAIN)
    middleware(dict(env), start)
    assert start.call_args.args[0].startswith("401")
    app.assert_not_called()
    env["HTTP_X_ECG_INVITATION"] = "Basic Z3Vlc3Q6Zml4dHVyZQ=="
    assert middleware(env, start) == [b"app"]
    assert "HTTP_X_ECG_INVITATION" not in app.call_args.args[0]
    assert "HTTP_COOKIE" not in app.call_args.args[0]
