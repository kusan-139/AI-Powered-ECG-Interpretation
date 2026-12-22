"""Isolated named-tunnel gateway. No secrets in argv, bind mounts or Compose variables."""
import base64
import ipaddress
import json
import os
from pathlib import Path
import re
import secrets
import subprocess
import sys
import threading
import time
from urllib.parse import urlsplit
import uuid

import requests

WEB = Path("/run/webconf")
EDGE = Path("/run/edgeconf")
CONNECTOR = Path("/run/connector")
CONFIG = str(CONNECTOR / "config.yml")
LABEL = r"[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?"
ORIGIN = "https://127.0.0.1:9443"


def require(ok):
    if not ok:
        raise ValueError("Invalid gateway configuration")


def routing(host, team, audience, tunnel):
    require(len(host) <= 253 and re.fullmatch(rf"(?:{LABEL}\.)+[a-z]{{2,63}}", host))
    require(re.fullmatch(LABEL, team) and re.fullmatch("[0-9a-f]{64}", audience))
    require(str(uuid.UUID(tunnel)) == tunnel)
    return {
        "tunnel": tunnel, "credentials-file": str(CONNECTOR / "credentials.json"),
        "ingress": [
            {"hostname": host, "service": ORIGIN, "originRequest": {
                "originServerName": "localhost", "caPool": str(CONNECTOR / "origin.crt"),
                "noTLSVerify": False,
                "access": {"required": True, "teamName": team, "audTag": [audience]}}},
            {"service": "http_status:404"}]}


def provision(settings, host, team, audience, credentials, *, fixture=None):
    from api.container_web import parse
    from https_local import certificate
    settings = parse(json.dumps(settings))
    db = urlsplit(settings["ECG_SUPABASE_DB_URL"])
    route = routing(host, team, audience, credentials["TunnelID"])
    if fixture is not None:
        require(host == "gateway.example.invalid" and db.hostname == "127.0.0.1"
                and db.path == "/ecg_test" and settings["ECG_DB_SCHEMA"] == "ecg_accounts")
    else:
        require(settings["ECG_DB_SCHEMA"] == "ecg_staging" and db.hostname
                and db.hostname.endswith(".pooler.supabase.com"))
        require(not host.endswith((".invalid", ".localhost", ".example", ".test", ".local",
                                   ".example.com", ".example.org", ".example.net")))
        require(re.fullmatch("[0-9a-f]{32}", credentials["AccountTag"]))
        require(len(base64.b64decode(credentials["TunnelSecret"], validate=True)) >= 32)
    require(all(os.path.ismount(p) for p in (WEB, EDGE, CONNECTOR)))
    os.umask(0o077)
    tls = certificate()
    proxy, password = secrets.token_hex(32), secrets.token_hex(32)
    auth = base64.b64encode(("gateway:" + password).encode()).decode()
    (EDGE / "origin.crt").write_text(tls["cert"])
    (EDGE / "origin.key").write_text(tls["key"])
    (EDGE / "host.conf").write_text(f"server_name {host};\n")
    (EDGE / "headers.conf").write_text(
        f'proxy_set_header X-ECG-Proxy "{proxy}";\nproxy_set_header Authorization "Basic {auth}";\n')
    (CONNECTOR / "origin.crt").write_text(tls["cert"])
    (CONNECTOR / "credentials.json").write_text(json.dumps({
        name: credentials[name] for name in ("AccountTag", "TunnelSecret", "TunnelID")}))
    Path(CONFIG).write_text(json.dumps(route))
    (WEB / "settings.tmp").write_text(json.dumps(dict(
        settings=settings, proxy=proxy, password=password, host=host, team=team,
        audience=audience, fixture=fixture)))
    (WEB / "settings.tmp").rename(WEB / "settings.json")
    (EDGE / "ready").touch()
    (CONNECTOR / ("offline" if fixture else "connect")).touch()


class Access:
    """Check Cloudflare application tokens independently before Flask handles a request."""
    def __init__(self, app, team, audience, host, fixture=None):
        import jwt
        self.jwt = jwt
        self.app = app
        self.issuer = f"https://{team}.cloudflareaccess.com"
        self.audience = audience
        self.origin = "https://" + host
        self.lock = threading.Lock()
        self.fixture = fixture
        self.keys = {}
        self.expires = self.refresh = 0

    def key(self, kid):
        with self.lock:
            now = time.monotonic()
            if now >= self.expires or kid not in self.keys:
                if now < self.refresh:
                    return None
                self.refresh = now + 30
                if self.fixture is not None:
                    keys = self.fixture
                else:
                    with requests.get(self.issuer + "/cdn-cgi/access/certs", stream=True,
                                      allow_redirects=False, timeout=(3, 4)) as res:
                        require(res.status_code == 200)
                        raw = res.raw.read(65537, decode_content=True)
                        require(len(raw) <= 65536)
                        keys = json.loads(raw)["keys"]
                self.keys = {k["kid"]: self.jwt.PyJWK.from_dict(k, algorithm="RS256").key
                             for k in keys if k["kty"] == "RSA" and k.get("alg", "RS256") == "RS256"}
                self.expires = now + 600
            return self.keys.get(kid)

    def __call__(self, env, start):
        token = env.pop("HTTP_CF_ACCESS_JWT_ASSERTION", "")
        if (env.get("HTTP_HOST") == "127.0.0.1:8080" and env["PATH_INFO"] == "/api/ready"
                and env["REQUEST_METHOD"] == "GET" and env.get("REMOTE_ADDR") == "127.0.0.1"):
            return self.app(env, start)
        try:
            require(env.get("wsgi.url_scheme") == "https" and len(token) <= 8192)
            client = ipaddress.ip_address(env["REMOTE_ADDR"])
            client = getattr(client, "ipv4_mapped", None) or client
            require(not (client.is_loopback or client.is_unspecified or client.is_multicast or client.is_link_local))
            if env["REQUEST_METHOD"] == "POST":
                require(env.get("HTTP_ORIGIN") == self.origin)
            header = self.jwt.get_unverified_header(token)
            require(header["alg"] == "RS256" and isinstance(header["kid"], str) and header["kid"])
            key = self.key(header["kid"])
            require(key is not None)
            claims = self.jwt.decode(token, key, algorithms=["RS256"], audience=self.audience,
                                     issuer=self.issuer, options={"require": ["exp", "iat", "sub", "iss", "aud"]})
            require(claims.get("type") == "app" and claims["sub"])
        except Exception:
            # Key retrieval failure, malformed token and an invalid signature all fail closed.
            start("403 Forbidden", [("Content-Type", "text/plain"), ("Cache-Control", "no-store")])
            return [b"Cloudflare Access required"]
        return self.app(env, start)


def wait_file(path):
    for _ in range(240):
        if path.is_file():
            return
        time.sleep(.5)
    raise TimeoutError()


def web():
    path = WEB / "settings.json"
    wait_file(path)
    data = json.loads(path.read_bytes())
    path.unlink()
    os.environ.update(data["settings"])
    os.environ.update(ECG_PUBLIC_ORIGIN="https://" + data["host"], ECG_USERNAME="gateway",
                      ECG_PASSWORD=data["password"], ECG_PROXY_SECRET=data["proxy"],
                      ECG_EVENT_DIR="/run/events")
    sys.path.insert(0, "/app/pyjwt.whl")
    from api.serve import app, main
    app.wsgi_app = Access(app.wsgi_app, data["team"], data["audience"], data["host"], data["fixture"])
    del sys.argv[1:]
    main()


def connector(mode):
    wait_file(CONNECTOR / mode)
    command = ["cloudflared", "tunnel", "--config", CONFIG]
    route = json.loads(Path(CONFIG).read_bytes())
    host = route["ingress"][0]["hostname"]
    for args, expected in [(["validate"], None), (["rule", f"https://{host}/signin"], b"rule #0"),
                           (["rule", "https://not-approved.invalid/"], b"rule #1")]:
        result = subprocess.run(command + ["ingress"] + args, capture_output=True, timeout=25)
        if result.returncode or (expected and expected not in result.stdout + result.stderr):
            raise RuntimeError("Invalid connector routing: " + args[0])
    print("Offline ingress validation, hostname match and default denial passed.", flush=True)
    run = command + ["--no-autoupdate", "--metrics", "127.0.0.1:2041", "--loglevel", "error", "run"]
    # Validate flag placement without opening a tunnel.
    subprocess.run(run + ["--help"], capture_output=True, timeout=15, check=True)
    # Only after local server readiness, pinned origin TLS and gateway denial.
    for _ in range(90):
        try:
            ready = requests.get("http://127.0.0.1:8080/api/ready", timeout=4)
            if ready.status_code == 200:
                break
        except requests.ConnectionError:
            pass
        time.sleep(1)
    else:
        raise TimeoutError()
    # localhost is the certificate name. The connector dials IPv4 with this SNI.
    r = requests.get("https://localhost:9443/signin", headers={"Host": host, "X-Forwarded-Proto": "https",
                     "CF-Connecting-IP": "192.0.2.1"}, verify=str(CONNECTOR / "origin.crt"),
                     timeout=8, allow_redirects=False)
    require(r.status_code == 403)
    if mode == "offline":
        print("Connector CLI syntax, origin pin and unauthenticated denial passed.", flush=True)
        Path("/tmp/validated").touch()
        time.sleep(900)
        return
    os.execvp("cloudflared", run)


if __name__ == "__main__":
    mode = sys.argv[1]
    if mode == "setup":
        try:
            data = json.loads(sys.stdin.buffer.read(32769))
            provision(data["settings"], data["host"], data["team"], data["audience"], data["credentials"])
        except Exception as error:
            raise SystemExit("Setup refused: " + type(error).__name__) from None
    elif mode == "web":
        web()
    elif mode in ("offline", "connect"):
        connector(mode)
    else:
        raise SystemExit(2)
