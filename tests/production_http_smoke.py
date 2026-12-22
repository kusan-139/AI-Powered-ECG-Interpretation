"""Launch the real WSGI server and exercise private-mode HTTP controls."""

import argparse
import os
import secrets
import socket
import subprocess
import sys
from base64 import b64encode
from pathlib import Path
from time import monotonic, sleep
from urllib.error import URLError

from api.benchmark import benchmark_account, http, multipart
from src.utils.provenance import canonical_json


def run(checkpoint, fixture, output):
    with benchmark_account() as (database_url,cookie):
        return verify(checkpoint,fixture,output,database_url,cookie)


def verify(checkpoint, fixture, output, database_url, cookie):
    origin = "https://research.invalid"
    secret = secrets.token_hex(24)
    env = {key: value for key, value in os.environ.items() if not key.startswith("ECG_")}
    env.update(ECG_PUBLIC_ORIGIN=origin, ECG_USERNAME="regression", ECG_PASSWORD=secret,
               ECG_ALLOWED_ORIGINS="https://portal.invalid", ECG_PTBXL_CHECKPOINT=str(checkpoint.resolve()))
    env["ECG_SUPABASE_DB_URL"] = database_url
    env["ECG_PROXY_SECRET"] = secrets.token_hex(32)
    env["ECG_EVENT_DIR"] = str(output.resolve().parent)
    edge = {"Host":"research.invalid","X-Forwarded-Proto":"https","X-Forwarded-For":"192.0.2.1",
            "X-ECG-Proxy":env["ECG_PROXY_SECRET"]}
    authorization = {**edge,"Authorization": "Basic " + b64encode(f"regression:{secret}".encode()).decode(),"Cookie":cookie}
    authorization["X-CSRF-Token"] = cookie.rsplit("=",1)[1]
    env["ECG_RECEIPT_SECRET"] = secrets.token_hex(32)
    evidence = {}
    for required in ("ptbxl,mitbih", "ptbxl"):
        with socket.socket() as reservation:
            reservation.bind(("127.0.0.1", 0))
            port = reservation.getsockname()[1]
        root = f"http://127.0.0.1:{port}"
        env["ECG_REQUIRED_MODELS"] = required
        process = subprocess.Popen([sys.executable, "-m", "api.serve", "--port", str(port)], env=env,
                                   creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        try:
            deadline = monotonic() + 90
            while monotonic() < deadline and process.poll() is None:
                try:
                    if http(root + "/api/live")[0] == 200:
                        break
                except (URLError, OSError):
                    sleep(0.05)
            else:
                raise RuntimeError("Waitress did not start.")
            status, body, _ = http(root + "/api/ready")
            assert status == (503 if "," in required else 200)
            assert body["status"] == "partial" and body["models"] == {"ptbxl": True, "mitbih": False}
            assert http(root + "/ptbxl.html")[0] == 403
            assert http(root + "/ptbxl.html", headers=edge)[0] == 401
            assert http(root + "/ptbxl.html", headers={**authorization, "Host": "research.invalid"})[0] == 200
            assert http(root + "/api/models/mitbih", headers=authorization)[0] == 503
            payload, headers = multipart("ptbxl", fixture)
            endpoint = root + "/api/predict_ecg_ptbxl"
            status2, result, _ = http(endpoint, payload=payload,
                                      headers={**headers, **authorization, "Origin": "https://portal.invalid"})
            assert status2 == 200 and result["scores"]
            assert http(endpoint, payload=payload,
                        headers={**headers, **authorization, "Origin": "https://unexpected.invalid"})[0] == 403
            # Verify the server ceiling with a header-only probe to avoid sending data after its early rejection.
            with socket.create_connection(("127.0.0.1", port), timeout=3) as connection:
                connection.sendall(b"POST /api/predict_ecg_ptbxl HTTP/1.1\r\nHost: localhost\r\n"
                                   b"Content-Length: 4194305\r\nConnection: close\r\n\r\n")
                with connection.makefile("rb") as stream:
                    line = stream.readline(1024)
            assert b" 413 " in line
            evidence[required] = {"readiness_http": status, "readiness": body, "authenticated_prediction_http": status2,
                                  "wsgi_header_only_safety_ceiling": 413}
        finally:
            if process.poll() is None:
                process.terminate()
                process.wait(timeout=10)
    with output.open("xb") as stream:
        stream.write(canonical_json(evidence))
    print("Production HTTP access, partial readiness and request-ceiling smoke passed.")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("checkpoint", "fixture", "out"):
        parser.add_argument(f"--{name}", type=Path, required=True)
    args = parser.parse_args()
    run(args.checkpoint, args.fixture, args.out)


if __name__ == "__main__":
    main()
