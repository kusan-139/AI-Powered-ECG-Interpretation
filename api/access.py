"""Route capabilities. Unclassified application endpoints are closed by default."""
from time import time
from flask import redirect, request, url_for
from api import accounts
from api.waveform_upload import UploadError

PUBLIC = {"serve_landing", "serve_features", "accounts.access", "research.workflow_catalog",
          "email_access.send_code", "email_access.recovery",
          "research.listing", "research.workflow_evidence", "research.report"}
PREDICTION = {"serve_index", "serve_ptbxl_stacked", "serve_mitbih", "predict_ecg", "model_contract"}
RESEARCH = {"research.feedback", "research.explanation", "queue.mine", "queue.detail", "queue.withdraw"}


def deny(code, message, status=403):
    raise UploadError(code, message, "access_denied", status)


def enforce(account):
    endpoint = request.endpoint
    if endpoint is None or endpoint in PUBLIC:
        return
    if not account:
        if request.path.startswith("/api/"):
            deny("signin_required", "Sign in to continue.", 401)
        return redirect(url_for("accounts.access", next=request.path), code=303)
    role, status = account["role"], account["status"]
    if status == "suspended":
        deny("suspended", "Access is suspended.")
    if endpoint == "accounts.signout":
        return
    if endpoint == "email_access.security":
        pass
    elif endpoint == "governance.application" and role == "researcher":
        pass
    elif status != "active":
        if request.method == "GET" and request.path in accounts.PAGES:
            return redirect("/application", code=303)
        deny("verification_required", "Credential verification is pending.")
    elif endpoint.startswith("admin.") and role == "owner":
        if time() - account["authenticated_at"] > 600 and (request.method == "POST" or endpoint in {"admin.credentials","admin.review","admin.job"}):
            deny("reauth_required", "Sign out and sign in with your authenticator to continue.")
    elif endpoint in RESEARCH and role == "researcher":
        pass
    elif endpoint in PREDICTION and role in ("patient", "researcher"):
        pass
    elif endpoint in {"help.project", "help.chat"} and role in ("patient","researcher","owner"):
        pass
    else:
        deny("access_denied", "Your account cannot access this resource.")
    if request.method not in ("GET","HEAD","OPTIONS") and not accounts.valid_form(account):
        deny("csrf_required", "Refresh the page and submit the form again.")
