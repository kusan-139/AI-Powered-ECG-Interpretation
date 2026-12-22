"""Loopback-only TLS bootstrap for the private rehearsal and staging stacks."""
import base64
from datetime import datetime, timedelta, timezone
import json
import os
from pathlib import Path
import secrets
import sys
import time

ORIGIN = "https://localhost:8443"
WEB = Path("/run/webconf")
EDGE = Path("/run/edgeconf")


def certificate():
    from cryptography import x509
    from cryptography.hazmat.primitives import hashes, serialization
    from cryptography.hazmat.primitives.asymmetric import ec
    from cryptography.x509.oid import ExtendedKeyUsageOID, NameOID
    key = ec.generate_private_key(ec.SECP256R1())
    name = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "localhost")])
    now = datetime.now(timezone.utc)
    cert = (x509.CertificateBuilder().subject_name(name).issuer_name(name)
            .public_key(key.public_key()).serial_number(x509.random_serial_number())
            .not_valid_before(now-timedelta(minutes=5)).not_valid_after(now+timedelta(days=90))
            .add_extension(x509.BasicConstraints(ca=False,path_length=None),critical=True)
            .add_extension(x509.SubjectAlternativeName([x509.DNSName("localhost")]),critical=False)
            .add_extension(x509.ExtendedKeyUsage([ExtendedKeyUsageOID.SERVER_AUTH]),critical=False)
            .sign(key,hashes.SHA256()))
    return dict(cert=cert.public_bytes(serialization.Encoding.PEM).decode(),
                key=key.private_bytes(serialization.Encoding.PEM,serialization.PrivateFormat.PKCS8,
                                      serialization.NoEncryption()).decode())


def write_config(config, tls, *, rehearsal=False):
    from api.container_web import parse
    from urllib.parse import urlsplit
    config = parse(json.dumps(config))
    db = urlsplit(config["ECG_SUPABASE_DB_URL"])
    if rehearsal:
        if db.hostname != "127.0.0.1" or db.path != "/ecg_test" or config["ECG_DB_SCHEMA"] != "ecg_accounts":
            raise ValueError("Expected the disposable database")
    elif config["ECG_DB_SCHEMA"] != "ecg_staging" or not db.hostname or not db.hostname.endswith(".pooler.supabase.com"):
        raise ValueError("Expected the restricted Supabase staging connection")
    if not all(os.path.ismount(p) for p in (WEB,EDGE)):
        raise ValueError("Private memory mounts required")
    os.umask(0o077)
    proxy = secrets.token_hex(32)
    password = secrets.token_hex(32)
    authorization = base64.b64encode(("gateway:"+password).encode()).decode()
    for name in ("crt","key"):
        (EDGE/("origin."+name)).write_text(tls["cert" if name=="crt" else "key"])
    (EDGE/"headers.conf").write_text(
        f'proxy_set_header X-ECG-Proxy "{proxy}";\nproxy_set_header Authorization "Basic {authorization}";\n')
    with (WEB/"settings.tmp").open("x") as stream:
        json.dump([config, proxy, password],stream)
    (WEB/"settings.tmp").rename(WEB/"settings.json")
    (EDGE/"ready").touch()


def serve():
    from api.container_web import parse
    path = WEB/"settings.json"
    for _ in range(180):
        if path.exists():
            break
        time.sleep(.5)
    config, proxy, password = json.loads(path.read_bytes())
    path.unlink()
    os.environ.update(parse(json.dumps(config)))
    os.environ.update(ECG_PUBLIC_ORIGIN=ORIGIN, ECG_USERNAME="gateway", ECG_PASSWORD=password,
                      ECG_PROXY_SECRET=proxy, ECG_EVENT_DIR="/run/ecg")
    from api.serve import main
    # Native Waitress loopback binding. Only the TLS proxy publishes a port.
    main()


def probe():
    import hashlib
    import requests
    import ssl
    path = Path(__file__).resolve().parents[1]/".runtime/staging/localhost.crt"
    cert = ssl.PEM_cert_to_DER_cert(path.read_text())
    with requests.Session() as client:
        client.trust_env = False
        client.verify = str(path)
        def get(route, status):
            r = client.get(ORIGIN+route,timeout=20,allow_redirects=False)
            if r.status_code != status or "no-store" not in r.headers.get("Cache-Control",""):
                raise RuntimeError(f"Unexpected HTTPS response for {route} ({r.status_code})")
            return r
        page = get("/signin",200)
        if not all(x in page.headers.get("Set-Cookie","") for x in ("Secure","HttpOnly","SameSite=Lax")):
            raise RuntimeError("Sign-in cookie flags missing")
        get("/admin",303)
        get("/api/ready",404)
        rows = get("/api/workflow",200).json()
        if len(rows)!=7 or not all(r["available"] for r in rows):
            raise RuntimeError("Missing model configurations")
    print("Verified",ORIGIN+"/signin","with seven PTB-XL configurations. Certificate SHA256",hashlib.sha256(cert).hexdigest())


def check_mail():
    import smtplib
    import ssl
    settings = json.load(sys.stdin)
    if settings["HOST"] != "smtp.gmail.com" or str(settings["PORT"]) not in ("465","587"):
        raise ValueError("Expected the configured Gmail endpoint")
    port = int(settings["PORT"])
    context = ssl.create_default_context()
    with (smtplib.SMTP_SSL("smtp.gmail.com",port,timeout=12,context=context) if port==465
          else smtplib.SMTP("smtp.gmail.com",port,timeout=12)) as smtp:
        if port == 587:
            smtp.starttls(context=context)
        smtp.login(settings["USER"],settings["PASSWORD"])
        if smtp.noop()[0] != 250:
            raise RuntimeError()
        print("Gmail", smtp.sock.version(), "authenticated, NOOP accepted. No message sent.")


if __name__ == "__main__":
    if sys.argv[1:] == ["certificate"]:
        print(json.dumps(certificate()))
    elif sys.argv[1:] == ["probe"]:
        probe()
    elif sys.argv[1:] == ["provision"]:
        try:
            data = json.load(sys.stdin)
            write_config(data["settings"], data["tls"])
        except Exception as exc:
            raise SystemExit("HTTPS configuration failed: "+type(exc).__name__) from None
    elif sys.argv[1:] == ["mail"]:
        try:
            check_mail()
        except Exception as exc:
            raise SystemExit("Gmail transport failed: "+type(exc).__name__) from None
    elif len(sys.argv) == 1:
        serve()
    else:
        raise SystemExit(2)
