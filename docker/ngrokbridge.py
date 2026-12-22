"""Dedicated HTTPS demonstration gateway. Local checks never run an online agent."""
import base64
import hashlib
import hmac
import ipaddress
import json
import os
from pathlib import Path
import re
import secrets
import subprocess
import sys
import time

AGENT = Path("/run/agent")
WEB = Path("/run/webconf")
CONFIG = str(AGENT / "agent.yml")
PIN = str(AGENT / "origin.crt")
LOCAL = "https://localhost:9443"
DEMO = "ecg-offline-test.ngrok-free.app"


def require(ok):
    if not ok:
        raise ValueError("Invalid ngrok bridge settings")


def origin(host):
    require(isinstance(host, str) and re.fullmatch(
        r"[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\.ngrok-free\.(?:app|dev)", host))
    return "https://" + host


def landing(template, host):
    old = "https://research.example.org/signin"
    require(template.count(old) == 1)
    return template.replace(old, origin(host) + "/open").replace(
        "Use the workspace only with authorized data.", "Invite-only demo. Use synthetic ECGs only.")


def auth_digest(password):
    value = b"Basic " + base64.b64encode(("guest:" + password).encode("ascii"))
    return hashlib.sha256(value).hexdigest()


def provision(settings, host, token, invite, *, offline=False):
    from https_local import EDGE, certificate, write_config
    origin(host)
    require((host == DEMO) == offline and os.path.ismount(AGENT))
    require(re.fullmatch("[a-f0-9]{64}", invite))
    require(re.fullmatch(r"[A-Za-z0-9_.-]{20,256}", token))
    os.umask(0o077)
    tls = certificate()
    instance = secrets.token_hex(16)
    (WEB / "bridge.json").write_text(json.dumps([host, auth_digest(invite), instance]))
    # Keep the secret out of the process arguments, environment and logs.
    Path(CONFIG).write_text(json.dumps({"version": "3", "agent": {
        "authtoken": token, "update_check": False, "web_addr": False, "console_ui": False}}))
    Path(PIN).write_text(tls["cert"])
    # write_config signals NGINX to start, so install its validated host first.
    require(os.path.ismount(EDGE))
    (EDGE / "host.conf").write_text(f"server_name {host};\n")
    write_config(settings, tls, rehearsal=offline)
    (AGENT / "route.tmp").write_text(json.dumps([host, instance]))
    (AGENT / "route.tmp").rename(AGENT / ("offline" if offline else "connect"))


class Invitation:
    """The ngrok invitation is independent of application sessions and account roles."""
    def __init__(self, app, host, digest, instance):
        self.app = app
        self.host = host
        self.origin = origin(host)
        self.digest = digest
        self.instance = instance

    def __call__(self, env, start):
        presented = env.pop("HTTP_X_ECG_INVITATION", "")
        method, path = env["REQUEST_METHOD"], env["PATH_INFO"]
        if (method == "GET" and path == "/api/ready" and env.get("HTTP_HOST") == "127.0.0.1:8080"
                and env.get("REMOTE_ADDR") == "127.0.0.1"):
            return self.app(env, start)
        headers = [("Content-Type", "text/html; charset=utf-8"),
                   ("Content-Security-Policy", "default-src 'none'; base-uri 'none'; frame-ancestors 'none'")]
        try:
            ip = ipaddress.ip_address(env.get("REMOTE_ADDR", ""))
            ip = getattr(ip, "ipv4_mapped", None) or ip
            require(not (ip.is_unspecified or ip.is_loopback or ip.is_multicast or ip.is_link_local))
            require(env.get("wsgi.url_scheme") == "https" and env.get("HTTP_HOST") == self.host)
            require(method != "POST" or env.get("HTTP_ORIGIN") == self.origin)
        except ValueError:
            start("403 Forbidden", headers)
            return [b"Invalid gateway request"]
        if not hmac.compare_digest(hashlib.sha256(presented.encode()).hexdigest(), self.digest):
            start("401 Unauthorized", headers + [("WWW-Authenticate", 'Basic realm="ECG demo"'),
                                                 ("X-ECG-Instance", self.instance)])
            return [b"Invitation required"]
        if method == "GET" and path == "/open":
            # Vercel hands off only navigation. A new same-origin document preserves
            # the application's strict cross-site request and sign-in form checks.
            start("200 OK", headers)
            return [b'<!doctype html><meta name="referrer" content="no-referrer">'
                    b'<meta http-equiv="refresh" content="0;url=/signin"><title>ECG Research</title>'
                    b'<a href="/signin">Continue to ECG Research sign-in</a>']
        return self.app(env, start)


def read_when_ready(path):
    for _ in range(240):
        if path.is_file():
            return json.loads(path.read_bytes())
        time.sleep(.5)
    raise TimeoutError("Provisioning timed out")


def web():
    from api.container_web import parse
    path = WEB / "settings.json"
    settings, proxy, password = read_when_ready(path)
    host, digest, instance = json.loads((WEB / "bridge.json").read_bytes())
    path.unlink()
    (WEB / "bridge.json").unlink()
    os.environ.update(parse(json.dumps(settings)))
    os.environ.update(ECG_PUBLIC_ORIGIN=origin(host), ECG_USERNAME="gateway", ECG_PASSWORD=password,
                      ECG_PROXY_SECRET=proxy, ECG_EVENT_DIR="/run/events")
    from api.serve import app, main
    app.wsgi_app = Invitation(app.wsgi_app, host, digest, instance)
    del sys.argv[1:]
    main()


def command(host):
    return ["ngrok", "http", LOCAL, "--url=" + origin(host), "--config=" + CONFIG,
            "--inspect=false", "--upstream-tls-verify", "--upstream-tls-verify-cas=" + PIN,
            "--log=false"]


def challenge(host, instance, *, external=False):
    import requests
    with requests.Session() as client:
        client.trust_env = False
        if external:
            url = origin(host)
        else:
            client.verify = PIN
            client.headers.update({"Host": host, "X-Forwarded-For": "192.0.2.31",
                                   "X-Forwarded-Proto": "https"})
            url = LOCAL
        try:
            r = client.get(url + "/open", allow_redirects=False, timeout=5, stream=True)
            return r.status_code == 401 and r.headers.get("X-ECG-Instance") == instance
        except requests.RequestException:
            return False


def agent(mode):
    host, instance = read_when_ready(AGENT / mode)
    require((host == DEMO) == (mode == "offline"))
    cmd = command(host)
    for args in (["ngrok", "config", "check", "--config", CONFIG], cmd + ["--help"]):
        result = subprocess.run(args, capture_output=True, timeout=20)
        if result.returncode:
            raise RuntimeError("Agent rejected configuration or CLI switches")
    for _ in range(100):
        if challenge(host, instance):
            break
        time.sleep(1)
    else:
        raise RuntimeError("Local origin TLS or invitation check failed")
    Path("/tmp/instance").write_text(json.dumps([host, instance]))
    if mode == "offline":
        print("ngrok config, CLI, origin certificate and invitation verified offline.", flush=True)
        time.sleep(900)
        return
    # This is the only path that starts a real tunnel.
    os.execvp(cmd[0], cmd)


def health():
    host, instance = json.loads(Path("/tmp/instance").read_bytes())
    require(challenge(host, instance))
    if host != DEMO and not Path("/tmp/confirmed").exists():
        require(challenge(host, instance, external=True))
        Path("/tmp/confirmed").touch()


def main():
    mode = sys.argv[1]
    if mode == "setup":
        data = json.loads(sys.stdin.buffer.read(32769))
        provision(data["settings"], data["host"], data["token"], data["invite"])
    elif mode == "web":
        web()
    elif mode in ("offline", "connect"):
        agent(mode)
    elif mode == "health":
        health()
    elif mode == "export":
        root = Path(__file__).resolve().parents[1]
        host = sys.argv[2]
        require(host != DEMO)
        site = root / ".runtime/docker/ngrok/vercel-site"
        output = landing((root / "vercel-link/index.html").read_text(encoding="utf-8"), host)
        site.mkdir(exist_ok=True)
        require(all(p.name == "index.html" and p.is_file() and not p.is_symlink() for p in site.iterdir()))
        (site / "index.html").write_text(output, encoding="utf-8")
        print("Static Vercel site:", site)
    else:
        raise ValueError("Unknown bridge action")


if __name__ == "__main__":
    try:
        main()
    except Exception as error:
        raise SystemExit("ngrok bridge failed: " + type(error).__name__) from None
