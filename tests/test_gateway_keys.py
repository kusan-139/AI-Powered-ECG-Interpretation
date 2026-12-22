"""Exercise Cloudflare signing-key refresh and fail-closed behavior without network access."""
import json
from pathlib import Path
from unittest.mock import MagicMock

import pytest


def test_access_key_rotation_and_outage(monkeypatch):
    root = Path(__file__).resolve().parents[1]
    wheel = root / ".runtime/docker/cloudflared/pyjwt.whl"
    if not wheel.is_file():
        pytest.skip("Use scripts/deployment/Invoke-EcgGateway.ps1 -Action Prepare to stage PyJWT")
    from hashlib import sha256
    assert sha256(wheel.read_bytes()).hexdigest() == "42d59d631f7768a1028a64c7ff581a9bf7519804daf91fc5b6c56e30eec5e193"
    monkeypatch.syspath_prepend(str(wheel))
    monkeypatch.syspath_prepend(str(root / "docker"))
    import gateway
    from cryptography.hazmat.primitives.asymmetric import rsa
    from types import SimpleNamespace

    access = gateway.Access(None, "fixture", "a" * 64, "gateway.example.invalid")
    now = [1000]
    monkeypatch.setattr(gateway, "time", SimpleNamespace(monotonic=lambda: now[0]))
    fetch = MagicMock()
    monkeypatch.setattr(gateway.requests, "get", fetch)
    response = fetch.return_value.__enter__.return_value
    response.status_code = 200

    def public(kid):
        pub = rsa.generate_private_key(public_exponent=65537, key_size=2048).public_key()
        return dict(json.loads(access.jwt.algorithms.RSAAlgorithm.to_jwk(pub)), kid=kid, alg="RS256")

    first, second = public("first"), public("next")
    response.raw.read.return_value = json.dumps({"keys": [first]}).encode()
    current = access.key("first")
    assert current is not None and access.key("first") is current
    assert access.key("unknown") is None
    fetch.assert_called_once_with("https://fixture.cloudflareaccess.com/cdn-cgi/access/certs",
                                  stream=True, allow_redirects=False, timeout=(3, 4))
    now[0] += 31
    response.raw.read.return_value = json.dumps({"keys": [second]}).encode()
    assert access.key("next") is not None and access.key("first") is None
    now[0] += 601
    fetch.side_effect = gateway.requests.Timeout
    with pytest.raises(gateway.requests.Timeout):
        access.key("next")
    assert access.key("next") is None and fetch.call_count == 3
    now[0] += 31
    fetch.side_effect = None
    response.status_code = 302
    with pytest.raises(ValueError):
        access.key("next")
    now[0] += 31
    response.status_code = 200
    response.raw.read.return_value = b"x" * 65537
    with pytest.raises(ValueError):
        access.key("next")
    assert access.key("next") is None
