"""Mailbox verification before signup, single-use recovery and session controls."""
import re
import secrets

from flask import Blueprint, g, make_response, redirect, render_template, request, url_for
from psycopg.errors import UniqueViolation
from werkzeug.security import check_password_hash, generate_password_hash

from api import account_mail, accounts
from api.governance import actor_lock, application_write, audit, details

routes = Blueprint("email_access", __name__)
INVALID = "This code is invalid or expired. Check your email or request a new code."
UNAVAILABLE = "Email delivery is temporarily unavailable. Please try again later."


def address():
    values = request.form.getlist("email")
    return account_mail.normalize(values[0]) if len(values) == 1 else None


def request_code(purpose, user=None):
    email = address()
    if not email:
        return "Enter a valid email address.", 400
    config = account_mail.settings()
    if not config:
        return UNAVAILABLE, 503
    code = secrets.token_hex(16)
    with accounts.database() as db:
        if user:
            actor_lock(db, user["role"], active=False)
        db.execute("DELETE FROM ecg_accounts.email_challenges WHERE expires <= now()")
        member = db.execute(
            "SELECT id,status FROM ecg_accounts.users WHERE coalesce(owner_email,email)=%s FOR UPDATE",
            (email,)).fetchone()
        eligible = (member is not None and member["status"] != "suspended"
                    if purpose == "reset" else member is None)
        if eligible:
            uid = member["id"] if member else user["id"] if user else None
            db.execute(
                "INSERT INTO ecg_accounts.email_challenges(address_digest,purpose,code_digest,user_id,expires) "
                "VALUES (%s,%s,%s,%s,now()+interval '15 minutes') ON CONFLICT(address_digest,purpose) "
                "DO UPDATE SET code_digest=excluded.code_digest,user_id=excluded.user_id,expires=excluded.expires",
                (accounts.digest(email),purpose,accounts.digest(code),uid))
    if not account_mail.enqueue(config, email if eligible else None, purpose, code):
        return UNAVAILABLE, 503
    return None, 200


def consume(db, email, purpose, uid=None):
    code = request.form.get("code", "").strip().lower()
    if not email or not re.fullmatch("[a-f0-9]{32}", code):
        return False
    return db.execute(
        "DELETE FROM ecg_accounts.email_challenges WHERE address_digest=%s AND purpose=%s "
        "AND code_digest=%s AND user_id IS NOT DISTINCT FROM %s::bigint AND expires>clock_timestamp()",
        (accounts.digest(email),purpose,accounts.digest(code),uid)).rowcount == 1


@routes.post("/email-code")
def send_code():
    purpose = request.form.get("purpose")
    if g.account or purpose not in ("register", "reset"):
        return "Use the sign-in page to request a code.", 400
    if not accounts.valid_form():
        return accounts.form_page(purpose=="register", "Refresh the page and try again.", 403,
                                  recovery=purpose=="reset")
    error, status = request_code(purpose)
    return accounts.form_page(purpose=="register", error, status, recovery=purpose=="reset", sent=not error)


def password_error(owner=False):
    password = request.form.get("password", "")
    if owner and len(password)<16:
        return "Owner passwords must contain at least 16 characters."
    if not 12 <= len(password) <= 128:
        return "Use a password of 12 to 128 characters."
    if password != request.form.get("confirm"):
        return "The passwords do not match."


def register():
    email = address()
    role = request.form.get("role")
    username = request.form.get("username","").strip() or "user-" + secrets.token_hex(8)
    if not email or not re.fullmatch(r"[A-Za-z0-9_.-]{3,64}", username):
        return accounts.form_page(True,"Check your email and username.",400)
    if len(request.form.getlist("role")) != 1 or role not in accounts.ROLES:
        return accounts.form_page(True,"Choose a listed role.",400)
    if error := password_error():
        return accounts.form_page(True,error,400)
    if role == "researcher":
        try:
            values = details(request.form)
        except ValueError as exc:
            return accounts.form_page(True,str(exc),400)
    with accounts.database() as db:
        if not consume(db,email,"register"):
            return accounts.form_page(True,INVALID,400)
        row = db.execute(
            "INSERT INTO ecg_accounts.users(username,email,email_verified_at,password_hash,role,status) "
            "VALUES(%s,%s,now(),%s,%s,%s) ON CONFLICT DO NOTHING RETURNING id",
            (username,email,generate_password_hash(request.form["password"]),role,
             "active" if role=="patient" else "pending_verification")).fetchone()
        if not row:
            db.rollback()
            return accounts.form_page(True,"Choose another username or sign in to your existing account.",409)
        if role == "researcher":
            application_write(db,row["id"],values)
        audit(db,row["id"],"account",row["id"],"email_verified")
    if role == "researcher":
        from api.credential_mail import wake
        wake.set()
    return redirect(url_for("accounts.access",registered="1",next=accounts.destination()),303)


def revoke(db, uid, action):
    db.execute("DELETE FROM ecg_accounts.sessions WHERE user_id=%s",(uid,))
    db.execute("DELETE FROM ecg_accounts.email_challenges WHERE user_id=%s",(uid,))
    audit(db,uid,"account",uid,action)


def signed_out(reason):
    response = redirect(url_for("accounts.access",notice=reason),303)
    for cookie in (accounts.SESSION_COOKIE, accounts.CSRF_COOKIE):
        accounts.cookie(response,cookie,"",0)
    return response


def replace_password(db, uid):
    db.execute("UPDATE ecg_accounts.users SET password_hash=%s WHERE id=%s",
               (generate_password_hash(request.form["password"]),uid))
    revoke(db,uid,"password_changed")


def notify(email):
    if email:
        account_mail.enqueue(account_mail.settings(),email,"changed")


@routes.route("/forgot-password",methods=["GET","POST"])
def recovery():
    if g.account:
        return redirect("/account",303)
    if request.method=="GET":
        return accounts.form_page(False,recovery=True)
    if not accounts.valid_form():
        return accounts.form_page(False,"Refresh the page and try again.",403,recovery=True)
    if error := password_error():
        return accounts.form_page(False,error,400,recovery=True)
    email = address()
    with accounts.database() as db:
        user = db.execute("SELECT id,status,role FROM ecg_accounts.users "
                          "WHERE coalesce(owner_email,email)=%s FOR UPDATE",(email,)).fetchone()
        if not user or user["status"]=="suspended" or not consume(db,email,"reset",user["id"]):
            return accounts.form_page(False,INVALID,400,recovery=True)
        if error := password_error(user["role"]=="owner"):
            db.rollback()
            return accounts.form_page(False,error,400,recovery=True)
        if not accounts.fresh_owner_code(db,user):
            db.rollback()
            return accounts.form_page(False,"Enter a fresh owner authenticator code.",401,recovery=True)
        replace_password(db,user["id"])
    notify(email)
    return signed_out("password")


@routes.route("/account",methods=["GET","POST"])
def security():
    user = g.account
    uid = user["id"]
    action = request.form.get("action")
    with accounts.database() as db:
        actor_lock(db,user["role"],active=False)
        row = db.execute("SELECT coalesce(owner_email,email) AS email,password_hash FROM ecg_accounts.users "
                         "WHERE id=%s",(uid,)).fetchone()
        email = row["email"]

        def page(error=None, status=200, sent=False):
            return make_response(render_template("security.html", email=email, error=error, sent=sent,
                                 csrf=request.cookies.get(accounts.CSRF_COOKIE,"")),status)

        if request.method=="GET":
            return page()
        if action=="signout-all":
            revoke(db,uid,"sessions_revoked")
            return signed_out("sessions")
        if action=="send-link" and not email and user["role"]!="owner":
            # Release the session lock before the code issuer rechecks it.
            db.commit()
        elif action in ("password","link"):
            if not check_password_hash(row["password_hash"],request.form.get("current_password","")):
                return page("Check your current password.",401)
            if action=="link":
                if email or user["role"]=="owner" or not consume(db,address(),"link",uid):
                    return page(INVALID,400)
                try:
                    db.execute("UPDATE ecg_accounts.users SET email=%s,email_verified_at=now() WHERE id=%s",
                               (address(),uid))
                except UniqueViolation:
                    db.rollback()
                    return page("This email is already linked. Use another address.",409)
                revoke(db,uid,"email_verified")
                return signed_out("linked")
            if error := password_error(user["role"]=="owner"):
                return page(error,400)
            if not accounts.fresh_owner_code(db,user):
                return page("Enter a fresh authenticator code.",401)
            replace_password(db,uid)
        else:
            return page("Choose an available account action.",400)
    if action=="send-link":
        error, status = request_code("link",user)
        return page(error,status,sent=not error)
    notify(email)
    return signed_out("password")
