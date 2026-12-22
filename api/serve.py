"""Serve the ECG research app on loopback behind a trusted HTTPS edge or locally."""

import argparse
import logging
import os
import re
from pathlib import Path
from urllib.parse import urlsplit

import torch
from waitress.server import create_server

from api.app import DATASETS, _configured_predictor, _load_predictor, app
from api.policy import BoundedInference, MAX_REQUEST_BYTES, origin_allowlist


def integer_setting(environ, key, default, upper):
    value = int(environ.get(key, default))
    if not 1 <= value <= upper:
        raise ValueError(f"{key} must be in the range 1–{upper}.")
    return value


def settings(environ):
    origins = origin_allowlist(environ.get("ECG_ALLOWED_ORIGINS", ""))
    required = tuple(value.strip() for value in environ.get("ECG_REQUIRED_MODELS", "ptbxl,mitbih").split(","))
    if not set(required) <= DATASETS.keys() or len(set(required)) != len(required):
        raise ValueError("ECG_REQUIRED_MODELS must list one or both supported models once.")
    public = environ.get("ECG_PUBLIC_ORIGIN", "")
    username = environ.get("ECG_USERNAME", "")
    password = environ.get("ECG_PASSWORD", "")
    credentials = None
    if bool(username) != bool(password) or (username and (":" in username or not username.isprintable())):
        raise ValueError("Supply a valid ECG_USERNAME and ECG_PASSWORD together.")
    if password and (len(password) < 16 or not password.isprintable()):
        raise ValueError("ECG_PASSWORD must contain at least 16 printable characters.")
    if username:
        credentials = (username.encode(), password.encode())
    if public and (origin_allowlist(public) != {public} or not public.startswith("https://") or not credentials):
        raise ValueError("ECG_PUBLIC_ORIGIN requires one exact HTTPS origin and configured credentials.")
    if public and any(not origin.startswith("https://") for origin in origins):
        raise ValueError("Allowed origins for HTTPS hosting must use HTTPS.")
    if origins and credentials is None:
        raise ValueError("Cross-origin access requires configured credentials.")
    origin_hosts = {urlsplit(public).hostname} if public else set()
    workers = integer_setting(environ, "ECG_INFERENCE_WORKERS", 2, 8)
    return {
        "DEBUG": False, "TESTING": False, "PROPAGATE_EXCEPTIONS": False,
        "TRUSTED_HOSTS": ["127.0.0.1", "localhost", *sorted(origin_hosts)],
        "ECG_ALLOWED_ORIGINS": origins | ({public} if public else set()),
        "ECG_REQUIRED_MODELS": required, "ECG_BASIC_CREDENTIALS": credentials,
        "ECG_PUBLIC_HTTPS": bool(public),
        "ECG_PROCESSING_TIMEOUT": integer_setting(environ, "ECG_PROCESSING_TIMEOUT_SECONDS", 5, 60),
        "ECG_INFERENCE_WORKERS": workers,
        "ECG_TORCH_THREADS": integer_setting(environ, "ECG_TORCH_THREADS", 1, 8),
    }


def hosted_boundary(environ):
    """Only the HTTPS terminator can deliver non-probe requests to hosted Waitress."""
    if not environ.get("ECG_PUBLIC_ORIGIN"):
        if environ.get("ECG_PROXY_SECRET"):
            raise ValueError("Proxy configuration requires ECG_PUBLIC_ORIGIN.")
        return {}
    token = environ.get("ECG_PROXY_SECRET", "")
    if (not re.fullmatch("[a-f0-9]{64}",token) or token in
            (environ.get("ECG_RECEIPT_SECRET"),environ.get("ECG_PASSWORD"))):
        raise ValueError("Configure an independent 32-byte hexadecimal ECG_PROXY_SECRET.")
    return {"ECG_PROXY_DIGEST":token.encode("ascii"), "ECG_EDGE_ORIGIN":environ["ECG_PUBLIC_ORIGIN"]}


def build_server(port, *, container=False):
    config = settings(os.environ)
    if container and (not Path("/.dockerenv").exists() or config["ECG_PUBLIC_HTTPS"]):
        raise ValueError("Container mode requires private Docker networking, without the host gateway.")
    config.update(hosted_boundary(os.environ))
    if any(os.getenv(key) for key in ("ECG_WORKER_DB_URL","ECG_MIGRATION_DB_URL","ECG_TRAINING_SECRET",
                                      "SUPABASE_SERVICE_ROLE_KEY","SUPABASE_SECRET_KEY","SUPABASE_DB_PASSWORD")):
        raise ValueError("Remove worker and administrative credentials from the web process.")
    app.config.update(config,ECG_SHARED_LIMITS=True)
    if len(os.getenv("ECG_RECEIPT_SECRET",""))<32 or not os.getenv("ECG_SUPABASE_DB_URL"):
        raise ValueError("Configure runtime database and managed receipt signing key.")
    from api.account_db import connection
    with connection() as db:
        role = db.execute("SELECT pg_has_role(current_user,'ecg_runtime','member') AS runtime,"
                          "pg_has_role(current_user,'ecg_worker','member') AS worker,"
                          "rolsuper,rolbypassrls FROM pg_roles WHERE rolname=current_user").fetchone()
        if not role["runtime"] or role["worker"] or role["rolsuper"] or role["rolbypassrls"]:
            raise ValueError("Serving requires a restricted runtime login.")
        from api.operations import check_role
        check_role(db, "web")
    torch.set_num_threads(config["ECG_TORCH_THREADS"])
    for dataset in DATASETS:
        value = os.environ.get(f"ECG_{dataset.upper()}_CHECKPOINT")
        if value and not Path(value).is_absolute():
            raise ValueError(f"ECG_{dataset.upper()}_CHECKPOINT must be an absolute path.")
    app.extensions.pop("ecg_predictors", None)
    _load_predictor.cache_clear()
    app.extensions["ecg_predictors"] = {dataset: _configured_predictor(dataset) for dataset in DATASETS}
    workers = config["ECG_INFERENCE_WORKERS"]
    app.extensions["ecg_inference"] = BoundedInference(workers)
    # Waitress expects an iterable if trusted_proxy_headers is supplied.
    # Local HTTP has no trusted proxy, so omit the proxy settings entirely.
    proxy_options = {}
    if config["ECG_PUBLIC_HTTPS"]:
        proxy_options = dict(trusted_proxy="127.0.0.1", trusted_proxy_headers={"x-forwarded-for","x-forwarded-proto"},
                             trusted_proxy_count=1)
    return create_server(
        app, host="0.0.0.0" if container else "127.0.0.1", port=port, threads=workers + 2, connection_limit=32, backlog=32,
        channel_timeout=10, cleanup_interval=2, max_request_header_size=16 * 1024,
        # Leave room for a structured rejection of 3 MiB native-rate envelopes.
        max_request_body_size=4 * MAX_REQUEST_BYTES, inbuf_overflow=4 * MAX_REQUEST_BYTES + 1,
        outbuf_overflow=4 * MAX_REQUEST_BYTES + 1, log_socket_errors=False, expose_tracebacks=False,
        ident="ecg-research",
        url_scheme="http", clear_untrusted_proxy_headers=True,
        **proxy_options,
    )


def main(*, container=False):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--port", type=int, default=8080)
    args = parser.parse_args()
    if not 1 <= args.port <= 65535:
        parser.error("--port must be in the range 1–65535")
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")
    from api.operations import configure
    configure()
    server = build_server(args.port, container=container)
    from api import credential_mail
    shutdown_mail = credential_mail.start(app)
    logging.info("ECG WSGI server listening on %s port=%d", "container" if container else "loopback", args.port)
    try:
        server.run()
    finally:
        shutdown_mail()
        server.close()
        app.extensions["ecg_inference"].close()


if __name__ == "__main__":
    main()
