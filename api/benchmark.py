"""Measure production HTTP latency and process memory using development waveform fixtures."""

import argparse
import json
import os
import platform
import socket
import subprocess
import sys
from collections import Counter
from contextlib import contextmanager
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from threading import Event, Thread
import secrets
from time import monotonic
from urllib.error import HTTPError, URLError
from urllib.request import ProxyHandler, Request, build_opener

import numpy as np
import psutil

from src.utils.provenance import canonical_json, dependency_versions, digest_file


REQUEST_TIMEOUT = 10


def http(url, *, payload=None, headers=None):
    start = monotonic()
    request = Request(url, data=payload, headers=headers or {})
    try:
        response = build_opener(ProxyHandler({})).open(request, timeout=REQUEST_TIMEOUT)
    except HTTPError as exc:
        response = exc
    with response:
        content = response.read()
        body = json.loads(content) if response.headers.get_content_type() == "application/json" else None
        return response.status, body, (monotonic() - start) * 1000


def multipart(dataset, path):
    fmt, rate, mode = ("csv", "100", "record") if dataset == "ptbxl" else ("xml", "360", "presegmented_beat")
    fields = {"source": "research_export", "format": fmt, "sample_rate_hz": rate, "input_mode": mode,
              "example_id": "deployment-development-smoke"}
    if fmt == "csv":
        fields["unit"] = "mV"
    boundary = "ecg-deployment-benchmark"
    parts = [f'--{boundary}\r\nContent-Disposition: form-data; name="{name}"\r\n\r\n{value}\r\n'.encode()
             for name, value in fields.items()]
    parts.append(f'--{boundary}\r\nContent-Disposition: form-data; name="waveform"; filename="fixture.{fmt}"\r\n'
                 "Content-Type: application/octet-stream\r\n\r\n".encode())
    parts.extend((path.read_bytes(), f"\r\n--{boundary}--\r\n".encode()))
    return b"".join(parts), {"Content-Type": f"multipart/form-data; boundary={boundary}"}


@contextmanager
def benchmark_account():
    """Issue a real clinical session in a disposable account store for the child server."""
    from api.accounts import CSRF_COOKIE, SESSION_COOKIE
    from api.app import app
    from unittest.mock import patch
    from tests.account_postgres import temporary_accounts
    with temporary_accounts() as database_url:
        with patch.dict(app.config, ECG_SUPABASE_DB_URL=database_url):
            client = app.test_client()
            from tests.account_support import signed_in
            from tests.account_postgres import restricted
            signed_in(client)
            cookie = "; ".join(name+"="+client.get_cookie(name).value for name in (SESSION_COOKIE,CSRF_COOKIE))
        yield restricted(database_url,"ecg_runtime"), cookie


def cold_and_warm(checkpoints, fixtures, *, repeats, cold_starts, port):
    with benchmark_account() as (database_url, cookie):
        return _measure(checkpoints, fixtures, repeats, cold_starts, port, database_url, cookie)


def _measure(checkpoints, fixtures, repeats, cold_starts, port, database_url, cookie):
    base = f"http://127.0.0.1:{port}"
    environment = {key: value for key, value in os.environ.items() if not key.startswith("ECG_")}
    environment.update(OMP_NUM_THREADS="1", MKL_NUM_THREADS="1", PYTHONDONTWRITEBYTECODE="1")
    environment["ECG_SUPABASE_DB_URL"] = database_url
    environment["ECG_RECEIPT_SECRET"] = secrets.token_hex(32)
    for dataset, path in checkpoints.items():
        environment[f"ECG_{dataset.upper()}_CHECKPOINT"] = str(path.resolve(strict=True))
    cold = []
    cases = {}
    identities = {}
    probes = {}
    inputs = {dataset: multipart(dataset, path) for dataset, path in fixtures.items()}
    for _, headers in inputs.values():
        headers["Cookie"] = cookie
        headers["X-CSRF-Token"] = cookie.rsplit("=",1)[1]
    for start_index in range(cold_starts):
        start = monotonic()
        process = subprocess.Popen([sys.executable, "-m", "api.serve", "--port", str(port)], env=environment,
                                   creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        watched = psutil.Process(process.pid)
        stop = Event()
        rss = []

        def sample_memory():
            while not stop.is_set():
                try:
                    rss.append(watched.memory_info().rss)
                except psutil.NoSuchProcess:
                    break
                stop.wait(0.02)

        observer = Thread(target=sample_memory, daemon=True)
        observer.start()
        try:
            ready = None
            while monotonic() - start < 45:
                if process.poll() is not None:
                    raise RuntimeError("Production service exited before readiness.")
                try:
                    status, ready, _ = http(base + "/api/ready")
                    if status == 200 and ready["status"] == "ready":
                        break
                except (URLError, TimeoutError, ConnectionError):
                    stop.wait(0.05)
            else:
                raise RuntimeError(f"Production service did not reach readiness: {ready}")
            startup_ms = (monotonic() - start) * 1000
            ready_rss = watched.memory_info().rss
            first = {}
            for dataset, (payload, headers) in inputs.items():
                status, body, ms = http(base + f"/api/predict_ecg_{dataset}", payload=payload, headers=headers)
                if status != 200 or body["status"] not in ("classification", "abstention"):
                    raise RuntimeError(f"{dataset} first request failed: HTTP {status}.")
                first[dataset] = ms
                if body["model"]["checkpoint_sha256"] != digest_file(checkpoints[dataset]):
                    raise RuntimeError("Production served an unexpected checkpoint.")
                identities[dataset] = body["model"]
            cold.append({"startup_to_both_ready_ms": startup_ms, "first_prediction_ms": first,
                         "ready_rss_bytes": ready_rss, "rss_after_first_requests_bytes": watched.memory_info().rss})
            if start_index != cold_starts - 1:
                continue
            probes["liveness"] = http(base + "/api/live")[:2]
            probes["readiness"] = http(base + "/api/ready")[:2]
            probes["oversized_request"] = http(base + "/api/predict_ecg_ptbxl", payload=b" " * (1024 * 1024 + 1),
                                               headers={"Content-Type":"application/json","Cookie":cookie,"X-CSRF-Token":cookie.rsplit("=",1)[1]})[:2]
            probes["unapproved_origin"] = http(base + "/api/predict_ecg_ptbxl", payload=b"",
                                               headers={"Origin": "https://unapproved.example"})[:2]
            if [probes[key][0] for key in probes] != [200, 200, 413, 403]:
                raise RuntimeError("Live production probe responses did not match the documented policy.")
            for dataset, (payload, headers) in inputs.items():
                for concurrency in (1, 2, 4):
                    url = base + f"/api/predict_ecg_{dataset}"
                    rss_start_index = len(rss)
                    before = watched.memory_info().rss
                    begin = monotonic()
                    with ThreadPoolExecutor(max_workers=concurrency) as clients:
                        outcomes = list(clients.map(lambda _: http(url, payload=payload, headers=headers), range(repeats)))
                    elapsed = monotonic() - begin
                    latency = [ms for status, _, ms in outcomes if status == 200]
                    statuses = Counter(f"{status}:{body.get('status') if body else 'transport'}" for status, body, _ in outcomes)
                    if not latency or any(status not in (200, 503) for status, _, _ in outcomes):
                        raise RuntimeError(f"Unexpected benchmark case results: {statuses}.")
                    cases[f"{dataset}_concurrency_{concurrency}"] = {
                        "requests": repeats, "response_counts": dict(statuses),
                        "successful_latency_ms": dict(zip(("min", "p50", "p95", "p99", "max"),
                                                         np.percentile(latency, [0, 50, 95, 99, 100]).tolist())),
                        "successful_requests_per_second": len(latency) / elapsed,
                        "rss_before_bytes": before, "rss_peak_sampled_bytes": max([before, *rss[rss_start_index:]]),
                        "successful_samples_ms": latency,
                    }
            cold[-1]["peak_rss_sampled_bytes"] = max(rss)
        finally:
            stop.set()
            observer.join()
            if process.poll() is None:
                process.terminate()
                process.wait(timeout=10)
    return {"cold_process_trials": cold, "warm_http_cases": cases, "models": identities, "probes": probes}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("ptbxl-checkpoint", "mitbih-checkpoint", "ptbxl-csv", "mitbih-xml", "out"):
        parser.add_argument(f"--{name}", required=True, type=Path)
    parser.add_argument("--requests", type=int, default=40)
    parser.add_argument("--cold-starts", type=int, default=3)
    args = parser.parse_args()
    if not 4 <= args.requests <= 500 or not 1 <= args.cold_starts <= 10:
        parser.error("--requests must be 4–500 and --cold-starts 1–10")
    if args.out.exists():
        raise FileExistsError(args.out)
    with socket.socket() as reservation:
        reservation.bind(("127.0.0.1", 0))
        port = reservation.getsockname()[1]
    checkpoints = {"ptbxl": args.ptbxl_checkpoint, "mitbih": args.mitbih_checkpoint}
    fixtures = {"ptbxl": args.ptbxl_csv, "mitbih": args.mitbih_xml}
    processor = os.environ.get("PROCESSOR_IDENTIFIER", platform.processor())
    if sys.platform == "win32":
        import winreg
        with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, r"HARDWARE\DESCRIPTION\System\CentralProcessor\0") as key:
            processor = winreg.QueryValueEx(key, "ProcessorNameString")[0]
    report = {
        "scope": "local production HTTP transport benchmark; development waveform fixtures; no scientific performance metrics",
        "hardware": {"platform": platform.platform(), "processor": processor,
                     "logical_cpus": psutil.cpu_count(), "physical_cores": psutil.cpu_count(logical=False),
                     "ram_bytes": psutil.virtual_memory().total},
        "software": {"python": platform.python_version(), **dependency_versions("torch", "numpy", "flask", "waitress", "psutil")},
        "settings": {"transport": "loopback HTTP", "model_workers": 2, "wsgi_threads": 4, "torch_threads": 1,
                     "client_concurrency": [1, 2, 4], "memory_sample_interval_ms": 20,
                     "cold_order": list(checkpoints), "connection_reuse": False},
        "fixture_sha256": {dataset: digest_file(path) for dataset, path in fixtures.items()},
        **cold_and_warm(checkpoints, fixtures, repeats=args.requests, cold_starts=args.cold_starts, port=port),
    }
    args.out.parent.mkdir(parents=True, exist_ok=True)
    with args.out.open("xb") as stream:
        stream.write(canonical_json(report))
    print(f"Saved HTTP benchmark to {args.out}")


if __name__ == "__main__":
    main()
