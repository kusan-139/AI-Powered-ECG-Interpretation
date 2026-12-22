"""Private loopback TLS rehearsal. Disposable accounts, test certificates and temporary logs."""
import argparse
from datetime import datetime, timedelta, timezone
import ipaddress
import json
import os
from pathlib import Path
import secrets
import socket
import subprocess
import sys
from tempfile import TemporaryDirectory
from time import monotonic, sleep

from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.x509.oid import ExtendedKeyUsageOID, NameOID
import requests

from api.benchmark import benchmark_account, multipart

ROOT = Path(__file__).resolve().parents[1]


def certificates(folder):
    now = datetime.now(timezone.utc)
    for purpose in ("origin","edge"):
        issuer = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME,"Temporary "+purpose+" CA")])
        ca_key = ec.generate_private_key(ec.SECP256R1())
        def builder(public):
            return (x509.CertificateBuilder().issuer_name(issuer).serial_number(x509.random_serial_number())
                    .add_extension(x509.SubjectKeyIdentifier.from_public_key(public),False)
                    .add_extension(x509.AuthorityKeyIdentifier.from_issuer_public_key(ca_key.public_key()),False)
                    .public_key(public).not_valid_before(now-timedelta(minutes=5))
                    .not_valid_after(now+timedelta(hours=1)))
        ca = builder(ca_key.public_key()).subject_name(issuer).add_extension(
            x509.KeyUsage(False,False,False,False,False,True,True,False,False),True).add_extension(
            x509.BasicConstraints(ca=True,path_length=0),True).sign(ca_key,hashes.SHA256())
        (folder/(purpose+"-client-ca.crt")).write_bytes(ca.public_bytes(serialization.Encoding.PEM))
        key = ec.generate_private_key(ec.SECP256R1())
        cert = builder(key.public_key()).subject_name(x509.Name([x509.NameAttribute(NameOID.COMMON_NAME,purpose)]))
        kind = ExtendedKeyUsageOID.CLIENT_AUTH
        if purpose=="origin":
            kind = ExtendedKeyUsageOID.SERVER_AUTH
            cert = cert.add_extension(x509.SubjectAlternativeName([x509.IPAddress(ipaddress.ip_address("127.0.0.1"))]),False)
        cert = cert.add_extension(x509.ExtendedKeyUsage([kind]),False).sign(ca_key,hashes.SHA256())
        (folder/(purpose+".crt")).write_bytes(cert.public_bytes(serialization.Encoding.PEM))
        (folder/(purpose+".key")).write_bytes(key.private_bytes(serialization.Encoding.PEM,
            serialization.PrivateFormat.PKCS8,serialization.NoEncryption()))


def port():
    with socket.socket() as s:
        s.bind(("127.0.0.1",0))
        return s.getsockname()[1]


def verify(folder, nginx, url, cookie):
    backend, edge = port(), port()
    origin = "https://research.example.org"
    first = f"http://127.0.0.1:{backend}"
    tls = f"https://127.0.0.1:{edge}"
    certificates(folder)
    (folder/"logs").mkdir()
    (folder/"temp").mkdir()
    (folder/"conf").mkdir()
    env = {k:v for k,v in os.environ.items() if not k.startswith(("ECG_","SUPABASE_","GEMINI_","GOOGLE_"))}
    env.update(ECG_SUPABASE_DB_URL=url, ECG_EVENT_DIR=str(folder), ECG_PUBLIC_ORIGIN=origin,
               ECG_PROXY_SECRET=secrets.token_hex(32), ECG_RECEIPT_SECRET=secrets.token_hex(32),
               ECG_USERNAME="gateway", ECG_PASSWORD=secrets.token_hex(24),
               ECG_WORKFLOW_DIR=str(ROOT/"runs/ptbxl/workflow-v1"),ECG_PROCESSING_TIMEOUT_SECONDS="15")
    for dataset in ("ptbxl","mitbih"):
        env["ECG_"+dataset.upper()+"_CHECKPOINT"]=str(ROOT/f"runs/{dataset}/benchmark-v1/fitted/seed-42/checkpoint.pth")
    (folder/"proxy-secret.conf").write_text('proxy_set_header X-ECG-Proxy "'+env["ECG_PROXY_SECRET"]+'";')
    template = (ROOT/"docs/edge.nginx.example").read_text()
    assert template.count("listen ")==1 and "listen 443 ssl default_server;" in template
    config = template.replace("listen 443 ","listen 127.0.0.1:"+str(edge)+" ").replace(
        "192.0.2.0/24","127.0.0.1").replace("/etc/ecg/",folder.as_posix()+"/").replace(
        "127.0.0.1:8080","127.0.0.1:"+str(backend))
    (folder/"conf/nginx.conf").write_text("events { worker_connections 128; }\nhttp {\n"+config+"\n}\n")
    command = [str(nginx),"-p",folder.as_posix()+"/","-c","conf/nginx.conf"]
    opts = dict(cwd=folder,creationflags=getattr(subprocess,"CREATE_NO_WINDOW",0))
    checked = subprocess.run(command+["-t"],capture_output=True,**opts)
    if checked.returncode:
        print(checked.stderr.decode(errors="replace")[:600])
        log=folder/"logs/error.log"
        if log.exists():
            print(log.read_text(errors="replace")[:450])
        raise RuntimeError("NGINX configuration check failed")
    web = subprocess.Popen([sys.executable,"-m","api.serve","--port",str(backend)],env=env,
                           cwd=ROOT,creationflags=opts["creationflags"])
    proxy = None
    try:
        client = requests.Session()
        client.trust_env = False
        until = monotonic()+120
        while web.poll() is None and monotonic()<until:
            try:
                ready = client.get(first+"/api/ready",timeout=3)
                assert ready.status_code==200 and all(ready.json()["models"].values())
                break
            except requests.ConnectionError:
                sleep(.35)
        else:
            raise RuntimeError("No ready model service")
        assert client.get(first+"/signin",timeout=4).status_code==403
        proxy = subprocess.Popen(command,**opts)
        for _ in range(100):
            try:
                with socket.create_connection(("127.0.0.1",edge),timeout=.3):
                    break
            except OSError:
                sleep(.1)
        client.verify = str(folder/"origin-client-ca.crt")
        client.headers.update({"Host":"research.example.org","X-ECG-Client-IP":"198.51.100.4"})
        denied=client.get(tls+"/signin",timeout=10)
        assert denied.status_code in (400,403)
        client.close()
        client.cert = (str(folder/"edge.crt"),str(folder/"edge.key"))
        def send(path,method="GET",**kwargs):
            return client.request(method,tls+path,timeout=35,allow_redirects=False,**kwargs)
        assert send("/signin").status_code==401
        client.auth=(env["ECG_USERNAME"],env["ECG_PASSWORD"])
        assert send("/signin",headers={"Host":"other.invalid"}).status_code==403
        assert send("/signin",headers={"X-ECG-Client-IP":None}).status_code==403
        assert send("/api/ready").status_code==404
        assert send("/signin","PUT").status_code==405
        assert send("/signin","POST",headers={"Content-Encoding":"gzip"}).status_code==415
        page = send("/signin",headers={"X-ECG-Proxy":"untrusted","X-Forwarded-Proto":"http"})
        assert page.status_code==200 and "no-store" in page.headers["Cache-Control"]
        assert "max-age=" in page.headers["Strict-Transport-Security"]
        assert all(x in page.headers["Set-Cookie"] for x in ("Secure","HttpOnly","SameSite=Lax"))
        assert "frame-ancestors 'none'" in page.headers["Content-Security-Policy"]
        print("Origin isolation, client certificate, host, headers, cookies and request filters passed",flush=True)
        client.headers.update({"Cookie":cookie,"Origin":origin})
        assert send("/api/chat","POST",json={"question":"CSV"}).status_code==403
        client.headers["X-CSRF-Token"]=cookie.rsplit("=",1)[1]
        assert send("/api/chat","POST",headers={"Origin":"https://other.invalid"},json={"question":"CSV"}).status_code==403
        for dataset,rate,fixture,query in (
            ("ptbxl",100,"runs/phase6-smoke/ptbxl.csv","?architecture=bilstm&rate=100"),
            ("ptbxl",500,".runtime/ptbxl-500.csv","?architecture=transformer&rate=500"),
            ("mitbih",360,"runs/phase6-smoke/mitbih.xml","")):
            body,headers=multipart(dataset,ROOT/fixture)
            if rate==500:
                body=body.replace(b'name="sample_rate_hz"\r\n\r\n100\r\n',b'name="sample_rate_hz"\r\n\r\n500\r\n')
            response=send("/api/predict_ecg_"+dataset+query,"POST",data=body,headers=headers)
            print(dataset,rate,response.status_code,response.json().get("error",{}).get("code",""),flush=True)
            assert response.status_code==200 and response.json()["scores"]
            assert response.json()["input"]["sample_rate_hz"]==rate
        for i in range(7):
            r=send("/api/chat","POST",json={"question":"CSV"},headers={"X-Forwarded-For":"203.0.113."+str(i+1)})
            assert r.status_code==(200 if i<6 else 429)
        assert int(r.headers["Retry-After"])>0 and r.json()["error"]["code"]=="rate_limit"
        # Exercise the edge limiter separately from the shared application counter.
        for i in range(35):
            r=send("/",headers={"X-ECG-Client-IP":"198.51.100.5","Cookie":None,
                                "X-Forwarded-For":"203.0.113."+str(i+1)})
            if r.status_code==429:
                break
        assert r.status_code==429 and int(r.headers["Retry-After"])>0
        events=(folder/"requests.jsonl").read_text()
        assert all(value not in events for value in (cookie,env["ECG_PROXY_SECRET"],env["ECG_PASSWORD"],
                                                     "198.51.100.","sample_rate_hz","CSV"))
        assert all(set(json.loads(row))=={"at","endpoint","status","ms"} for row in events.splitlines())
        print("Shared and edge 429, retry guidance, CSRF and log redaction passed")
    finally:
        if proxy is not None and proxy.poll() is None:
            try:
                subprocess.run(command+["-s","stop"],timeout=10,**opts)
                proxy.wait(timeout=15)
            except subprocess.TimeoutExpired:
                proxy.terminate()
                proxy.wait(timeout=10)
        if web.poll() is None:
            web.terminate()
            web.wait(timeout=20)


if __name__=="__main__":
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--nginx",required=True,type=Path)
    args=parser.parse_args()
    if not __debug__:
        raise SystemExit("Assertions must be enabled")
    with TemporaryDirectory(dir=ROOT/".runtime/tmp",prefix="ecg-tls-") as tmp, benchmark_account() as (url,cookie):
        verify(Path(tmp),args.nginx.resolve(strict=True),url,cookie)
