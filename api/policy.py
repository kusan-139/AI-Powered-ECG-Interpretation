"""Production access controls and bounded inference admission."""

from concurrent.futures import ThreadPoolExecutor, TimeoutError
from hmac import compare_digest
from ipaddress import ip_address
import re
from threading import BoundedSemaphore
from time import monotonic
from urllib.parse import urlsplit

from flask import current_app, g, request

from api.waveform_upload import UploadError


MAX_REQUEST_BYTES = 1024 * 1024
PROBE_ENDPOINTS = frozenset({"liveness", "readiness", "health"})


def origin_allowlist(values):
    origins = set()
    for value in values.split(","):
        value = value.strip()
        if not value:
            continue
        parsed = urlsplit(value)
        if (parsed.scheme not in ("http", "https") or not parsed.hostname or parsed.username is not None
                or parsed.password is not None or parsed.path or parsed.query or parsed.fragment
                or not re.fullmatch(r"[a-z0-9.-]+(?::[0-9]+)?|\[[a-f0-9:]+\](?::[0-9]+)?",parsed.netloc)
                or "*" in value or any(c.isspace() for c in value)
                or value != f"{parsed.scheme}://{parsed.netloc.lower()}"):
            raise ValueError("Allowed origins must be exact HTTP(S) origins without a trailing slash.")
        # Accessing port validates malformed or out-of-range ports.
        if parsed.port == 0:
            raise ValueError("An allowed origin must have a valid port.")
        origins.add(value)
    return frozenset(origins)


def authorize_request():
    edge = current_app.config.get("ECG_EDGE_ORIGIN")
    if edge:
        token = request.headers.get("X-ECG-Proxy","").encode("utf-8")
        if request.endpoint in PROBE_ENDPOINTS and not token and request.host.split(":")[0]=="127.0.0.1":
            return
        try:
            client = ip_address(request.remote_addr)
        except ValueError:
            client = None
        if (not compare_digest(token,current_app.config["ECG_PROXY_DIGEST"]) or not request.is_secure
                or request.host_url.rstrip("/")!=edge or client is None or client.is_loopback):
            raise UploadError("edge_required","Use the configured HTTPS gateway.","access_denied",403)
    if request.headers.get("Content-Encoding","").lower() not in ("","identity"):
        raise UploadError("unsupported_encoding","Submit uncompressed data.","unsupported_input",415)
    if request.endpoint in PROBE_ENDPOINTS:
        return
    origin = request.headers.get("Origin")
    allowed = current_app.config["ECG_ALLOWED_ORIGINS"]
    if origin is not None and origin not in allowed and origin != request.host_url.rstrip("/"):
        raise UploadError("origin_not_allowed", "This origin is outside the configured allowlist.",
                          "access_denied", 403)
    if origin in allowed:
        g.ecg_cors_origin = origin
    if request.method == "OPTIONS" and request.headers.get("Access-Control-Request-Method"):
        method = request.headers["Access-Control-Request-Method"]
        headers = {entry.strip().lower() for entry in request.headers.get(
            "Access-Control-Request-Headers", "",
        ).split(",") if entry.strip()}
        if origin is None or method not in (request.url_rule.methods if request.url_rule else ()) or method not in (
            "GET", "HEAD", "POST",
        ) or headers - {"authorization", "content-type", "x-csrf-token"}:
            raise UploadError("preflight_not_allowed", "The requested API method or headers are unsupported.",
                              "access_denied", 403)
        return "", 204

    if (current_app.config.get("ECG_PUBLIC_HTTPS") and request.method == "POST"
            and origin is None and not request.headers.get("Authorization")):
        raise UploadError("origin_required", "Submit the request from an approved browser origin or authenticate explicitly.",
                          "access_denied", 403)
    if origin is None and request.headers.get("Sec-Fetch-Site") == "cross-site":
        raise UploadError("origin_not_allowed", "Supply an approved origin for cross-site browser requests.",
                          "access_denied", 403)
    credentials = current_app.config.get("ECG_BASIC_CREDENTIALS")
    if credentials is not None:
        supplied = request.authorization
        if supplied is not None and supplied.type == "basic":
            username = supplied.username or ""
            password = supplied.password or ""
            accepted_user = compare_digest(username.encode("utf-8"), credentials[0])
            accepted_password = compare_digest(password.encode("utf-8"), credentials[1])
            if accepted_user and accepted_password:
                return
        raise UploadError("authentication_required", "Supply the configured research application credentials.",
                          "access_denied", 401)


def response_headers(response):
    from api.operations import record
    record(response.status_code)
    if response.status_code in (401,403,429,503):
        current_app.logger.warning("request denied endpoint=%s status=%s",request.endpoint,response.status_code)
    if g.get("account"):
        response.headers["Cache-Control"]="private, no-store"
    if request.path.startswith("/api/") or response.status_code >= 400 or response.mimetype == "text/html":
        response.headers["Cache-Control"] = "no-store"
    response.headers["X-Content-Type-Options"] = "nosniff"
    # HTML form POSTs need their local Origin for the exact-origin check above.
    response.headers["Referrer-Policy"] = "same-origin" if response.mimetype == "text/html" else "no-referrer"
    response.headers["X-Frame-Options"] = "DENY"
    response.headers["Permissions-Policy"] = "camera=(), microphone=(), geolocation=(), payment=(), usb=()"
    response.headers["Cross-Origin-Opener-Policy"] = "same-origin"
    if response.status_code in (429,503):
        response.headers.setdefault("Retry-After","5")
    response.headers["Content-Security-Policy"] = (
        "default-src 'self'; img-src 'self' data:; base-uri 'none'; object-src 'none'; "
        "frame-ancestors 'none'; form-action 'self'"
    )
    if current_app.config.get("ECG_PUBLIC_HTTPS"):
        response.headers["Strict-Transport-Security"] = "max-age=31536000"
    if current_app.config["ECG_ALLOWED_ORIGINS"]:
        response.vary.add("Origin")
    origin = g.get("ecg_cors_origin")
    if origin:
        response.headers["Access-Control-Allow-Origin"] = origin
        response.headers["Access-Control-Expose-Headers"] = "X-Request-ID, Retry-After"
        if request.method == "OPTIONS" and response.status_code == 204:
            response.headers["Access-Control-Allow-Methods"] = request.headers["Access-Control-Request-Method"]
            response.headers["Access-Control-Allow-Headers"] = "Authorization, Content-Type, X-CSRF-Token"
    return response


def check_deadline(deadline):
    if deadline is not None and monotonic() >= deadline:
        raise UploadError("processing_timeout", "The waveform processing deadline elapsed.",
                          "processing_timeout", 504)


class BoundedInference:
    def __init__(self, workers):
        self.slots = BoundedSemaphore(workers)
        self.executor = ThreadPoolExecutor(max_workers=workers, thread_name_prefix="ecg-model")

    def predict(self, callback, deadline):
        check_deadline(deadline)
        if not self.slots.acquire(blocking=False):
            raise UploadError("processing_busy", "Inference capacity is busy. Retry shortly.", "resource_limit", 503)
        try:
            future = self.executor.submit(callback)
        except BaseException:
            self.slots.release()
            raise
        # A running native model call retains its slot even after the client receives a timeout.
        future.add_done_callback(lambda _: self.slots.release())
        try:
            result = future.result(timeout=max(0, deadline - monotonic()))
        except TimeoutError as exc:
            raise UploadError("processing_timeout", "The waveform processing deadline elapsed.",
                              "processing_timeout", 504) from exc
        check_deadline(deadline)
        return result

    def close(self):
        self.executor.shutdown(wait=True, cancel_futures=True)
