"""Research accounts in Supabase PostgreSQL with revocable, opaque browser sessions."""
from hashlib import sha256
import hmac
import re
import secrets
from time import time

from flask import Blueprint, current_app, g, make_response, redirect, render_template, request, url_for
from werkzeug.security import check_password_hash, generate_password_hash

from api.account_db import connection, user_by_name
from api import account_mail

routes = Blueprint("accounts", __name__)
SESSION_COOKIE = "ecg_session"
CSRF_COOKIE = "ecg_form_token"
SESSION_SECONDS = 12 * 3600
ROLES = {"patient": "Patient", "researcher": "Researcher / Doctor"}
LABEL_TEXT = {
    "ptbxl": {"CD":"a change in how electrical signals travel through the heart",
              "HYP":"a pattern associated with thickening of the heart muscle",
              "MI":"a pattern sometimes seen after heart muscle injury",
              "NORM":"a pattern commonly seen in normal recordings",
              "STTC":"a change in the electrical pattern as the heart resets between beats"},
    "mitbih": {"N":"the common beat group", "S":"the group for early beats from above the lower heart chambers",
               "V":"the group for early beats from the lower chambers", "F":"the mixed-origin beat group",
               "Q":"the group for beats the model cannot classify more specifically"}
}


def patient_summary(dataset, labels):
    if not labels:
        return "The model did not select a pattern for this recording. This result cannot tell you whether your ECG is normal."
    patterns = [LABEL_TEXT[dataset].get(label,"an unrecognized research pattern") for label in labels]
    if dataset == "mitbih":
        return "The model placed this single beat in " + patterns[0] + ". This describes only the uploaded beat."
    return "The model found a resemblance to " + " and ".join(patterns) + "."
PAGES = {"/dashboard", "/ptbxl.html", "/mitbih.html"}
# Use the same password-checking path for unknown usernames.
DUMMY_HASH = generate_password_hash(secrets.token_hex(24))


def database():
    return connection(current_app.config.get("ECG_SUPABASE_DB_URL"),web=True)


def digest(value):
    return sha256(value.encode()).hexdigest()


def identify():
    if "account" not in g:
        g.account = None
        token = request.cookies.get(SESSION_COOKIE, "")
        if re.fullmatch(r"[A-Za-z0-9_-]{43}", token):
            with database() as db:
                row = db.execute(
                    "SELECT u.id,u.username,u.role,CASE WHEN u.role='researcher' AND u.status='active' "
                    "AND NOT EXISTS(SELECT 1 FROM ecg_accounts.credentials c WHERE c.account_id=u.id "
                    "AND c.outcome IN ('institutional_contact','identity_proof')) THEN 'pending_verification' "
                    "ELSE u.status END AS status,s.authenticated_at,s.csrf_digest "
                    "FROM ecg_accounts.sessions s JOIN ecg_accounts.users u ON u.id=s.user_id "
                    "WHERE s.digest=%s AND s.expires>%s AND u.status <> 'suspended'", (digest(token), int(time()))
                ).fetchone()
                if row:
                    g.account = dict(row)
    return g.account


def destination():
    path = request.args.get("next", "")
    return path if path in PAGES else "/dashboard"


def cookie(response, name, value, seconds):
    response.set_cookie(name, value, max_age=seconds, httponly=True, samesite="Lax",
                        secure=bool(current_app.config.get("ECG_PUBLIC_HTTPS") or request.is_secure))


def valid_form(account=None):
    token = request.cookies.get(CSRF_COOKIE, "")
    supplied = request.headers.get("X-CSRF-Token") or request.form.get("csrf", "")
    if account and not hmac.compare_digest(account["csrf_digest"], digest(token)):
        return False
    return (re.fullmatch(r"[A-Za-z0-9_-]{43}", token) and supplied.isascii()
            and hmac.compare_digest(token, supplied))


def form_page(registering, error=None, status=200, *, recovery=False, sent=False):
    token = request.cookies.get(CSRF_COOKIE, "")
    if not re.fullmatch(r"[A-Za-z0-9_-]{43}", token):
        token = secrets.token_urlsafe(32)
    response = make_response(render_template("account.html", registering=registering, csrf=token,
                             recovery=recovery, sent=sent, roles=ROLES, next_page=destination(),
                             complete=sent or request.args.get("step")=="complete" or
                             ("password" in request.form and (registering or recovery)), error=error), status)
    cookie(response, CSRF_COOKIE, token, SESSION_SECONDS)
    return response


@routes.route("/register", methods=["GET","POST"])
@routes.route("/signin", methods=["GET","POST"])
def access():
    registering = request.path == "/register"
    if identify():
        return redirect(destination(), code=303)
    if request.method == "GET":
        return form_page(registering)
    if not valid_form():
        return form_page(registering, "This form expired. Submit the refreshed form.", 403)
    if registering:
        from api.email_access import register
        return register()
    username = request.form.get("username","").strip()
    password = request.form.get("password","")
    email_login = account_mail.normalize(username)
    if (not email_login and not re.fullmatch(r"[A-Za-z0-9_.-]{3,64}", username)) or not 1 <= len(password) <= 128:
        return form_page(False, "Check the email or username and password.", 400)
    with database() as db:
        user = user_by_name(db,username)
        matched = check_password_hash(user["password_hash"] if user else DUMMY_HASH, password)
        if not matched or not user:
            return form_page(False, "Email, username or password is incorrect.", 401)
        if user["status"] == "suspended":
            return form_page(False, "Access is suspended.", 403)
        if not fresh_owner_code(db, user):
            return form_page(False, "A fresh authenticator code is required.", 401)
        token = secrets.token_urlsafe(32)
        csrf = secrets.token_urlsafe(32)
        now = int(time())
        db.execute("DELETE FROM ecg_accounts.sessions WHERE expires<=%s", (now,))
        db.execute("INSERT INTO ecg_accounts.sessions(digest,user_id,expires,authenticated_at,csrf_digest) VALUES(%s,%s,%s,%s,%s)",
                   (digest(token),user["id"],now+SESSION_SECONDS,now,digest(csrf)))
    dest = "/admin" if user["role"] == "owner" else "/application" if user["status"] != "active" else destination()
    response = redirect(dest, code=303)
    cookie(response, SESSION_COOKIE, token, SESSION_SECONDS)
    cookie(response, CSRF_COOKIE, csrf, SESSION_SECONDS)
    return response


def fresh_owner_code(db, user):
    if user["role"] != "owner":
        return True
    from api.owner import otp_step
    step = otp_step(request.form.get("otp", ""))
    return step is not None and db.execute(
        "UPDATE ecg_accounts.users SET last_otp=%s WHERE id=%s AND last_otp<%s",
        (step,user["id"],step)).rowcount == 1


@routes.post("/signout")
def signout():
    if not valid_form(identify()):
        return "Refresh the page and try signing out again.", 403
    with database() as db:
        db.execute("DELETE FROM ecg_accounts.sessions WHERE digest=%s", (digest(request.cookies.get(SESSION_COOKIE,"")),))
    response = redirect("/signin", code=303)
    cookie(response, SESSION_COOKIE, "", 0)
    cookie(response, CSRF_COOKIE, "", 0)
    return response
