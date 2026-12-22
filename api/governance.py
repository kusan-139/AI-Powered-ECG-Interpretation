"""Manual registry and holder verification for private researcher accounts."""
from flask import Blueprint, abort, g, redirect, render_template, request
from psycopg.types.json import Jsonb
from api import accounts, credential_mail

routes = Blueprint("governance", __name__)
admin = Blueprint("admin", __name__)
FIELDS = ("full_name", "jurisdiction", "council", "registration_id")
LOOKUPS = ("active_match", "ambiguous", "unavailable", "missing", "confirmed_mismatch", "license_suspended")
IDENTITY = ("institutional_contact", "identity_proof")
SUSPEND = ("confirmed_mismatch","license_suspended")
LABELS = {
    "pending":"Submitted for review", "active_match":"Registry matched · holder confirmation pending",
    "ambiguous":"Registry details need further review", "unavailable":"Registry temporarily unavailable",
    "missing":"Record not located · review pending", "institutional_contact":"Approved by institutional contact",
    "identity_proof":"Approved by identity review", "confirmed_mismatch":"Confirmed mismatch",
    "license_suspended":"Official license suspension", "correction":"Correction requested",
    "rejected":"Declined · you may submit a corrected application",
    "recheck":"Re-verification required", "reopen":"Suspension lifted · new verification pending"
}
CORRECTIONS = dict(zip(FIELDS,("registered name","jurisdiction","issuing council","registration number")))
CLAIM = """d.account_id<>c.account_id AND
 lower(regexp_replace(c.jurisdiction,'[[:space:]]+','','g'))=lower(regexp_replace(d.jurisdiction,'[[:space:]]+','','g')) AND
 lower(regexp_replace(c.council,'[[:space:]]+','','g'))=lower(regexp_replace(d.council,'[[:space:]]+','','g')) AND
 lower(regexp_replace(c.registration_id,'[[:space:]]+','','g'))=lower(regexp_replace(d.registration_id,'[[:space:]]+','','g'))"""


def actions(outcome):
    if outcome in SUSPEND:
        return ("reopen",)
    if outcome in IDENTITY:
        return ("recheck",)+SUSPEND
    if outcome in ("rejected","correction"):
        return ("recheck",)+SUSPEND
    return (IDENTITY if outcome=="active_match" else ()) + LOOKUPS + ("correction","rejected")


def details(form):
    values = tuple(form.get(key, "").strip() for key in FIELDS)
    if any(not value or not value.isprintable() or len(value)>120 for value in values):
        raise ValueError("Provide the registered name, jurisdiction, council and registration number.")
    return values


def audit(db, actor, entity, identity, action, **data):
    db.execute("INSERT INTO ecg_accounts.audit(actor,entity,entity_id,action,details) VALUES(%s,%s,%s,%s,%s)",
               (actor,entity,str(identity),action,Jsonb(data)))


def application_write(db, uid, values):
    row = db.execute("INSERT INTO ecg_accounts.credentials(account_id,full_name,jurisdiction,council,registration_id) "
               "VALUES(%s,%s,%s,%s,%s) ON CONFLICT(account_id) DO UPDATE SET full_name=excluded.full_name,"
               "jurisdiction=excluded.jurisdiction,council=excluded.council,registration_id=excluded.registration_id,"
               "outcome='pending', revision=ecg_accounts.credentials.revision+1 RETURNING revision",(uid,*values)).fetchone()
    db.execute("UPDATE ecg_accounts.users SET status='pending_verification' WHERE id=%s",(uid,))
    db.execute("DELETE FROM ecg_accounts.sessions WHERE user_id=%s",(uid,))
    audit(db, uid, "credential", uid, "submitted", revision=row["revision"])
    credential_mail.queue(db,uid,row["revision"],"received")


def actor_lock(db, role, active=True):
    user = db.execute("SELECT role,status FROM ecg_accounts.users WHERE id=%s FOR UPDATE",(g.account["id"],)).fetchone()
    if not user or user["role"] != role or user["status"] == "suspended" or active and user["status"] != "active":
        abort(403)
    if not db.execute("SELECT 1 FROM ecg_accounts.sessions WHERE user_id=%s AND digest=%s AND expires>extract(epoch FROM now())",
                      (g.account["id"],accounts.digest(request.cookies.get(accounts.SESSION_COOKIE,"")))).fetchone():
        abort(403)


@routes.route("/application", methods=["GET","POST"])
def application():
    uid = g.account["id"]
    with accounts.database() as db:
        actor_lock(db,"researcher",active=False)
        row = db.execute("SELECT * FROM ecg_accounts.credentials WHERE account_id=%s",(uid,)).fetchone()
        if request.method == "POST":
            if request.form.get("revision",type=int)!=(row["revision"] if row else 0):
                abort(409,"Refresh the application before submitting.")
            try:
                values = details(request.form)
            except ValueError as exc:
                abort(400,str(exc))
            application_write(db,uid,values)
        field = db.execute("SELECT details->>'field' AS field FROM ecg_accounts.audit WHERE entity='credential' "
                           "AND entity_id=%s ORDER BY seq DESC LIMIT 1",(str(uid),)).fetchone()
    if request.method=="POST":
        credential_mail.wake.set()
        return redirect("/signin?notice=submitted",303)
    return render_template("application.html",credential=row or {},labels=LABELS,
                           correction=CORRECTIONS.get(field["field"]) if field else None)


@admin.get("/admin/credentials")
def credentials():
    page = max(0,min(100000,request.args.get("page",0,type=int)))
    status = request.args.get("status","")
    if status not in ("","pending_verification","active","suspended"):
        abort(400)
    with accounts.database() as db:
        counts = db.execute("SELECT status,count(*) AS n FROM ecg_accounts.users "
                            "WHERE role='researcher' GROUP BY status").fetchall()
        rows = db.execute("""SELECT c.*,u.username,u.status,u.email,
            EXISTS(SELECT 1 FROM ecg_accounts.credentials d WHERE """+CLAIM+""") AS duplicate,
            (SELECT json_agg(h) FROM (SELECT a.created,a.action,a.details,actor.username AS actor
             FROM ecg_accounts.audit a JOIN ecg_accounts.users actor ON actor.id=a.actor
             WHERE a.entity='credential' AND a.entity_id=c.account_id::text
             ORDER BY a.seq DESC LIMIT 10) h) AS history,
            (SELECT json_agg(json_build_object('recipient',m.recipient,'status',m.status,'attempts',m.attempts))
             FROM ecg_accounts.credential_mail m WHERE m.account_id=c.account_id AND m.revision=c.revision) AS deliveries
            FROM ecg_accounts.credentials c JOIN ecg_accounts.users u ON u.id=c.account_id
            WHERE u.role='researcher' AND (%s='' OR u.status=%s)
            ORDER BY (u.status='pending_verification') DESC,c.account_id LIMIT 26 OFFSET %s""",
            (status,status,25*page)).fetchall()
    return render_template("credentials.html",rows=rows[:25],more=len(rows)>25,page=page,status=status,
                           counts=counts,labels=LABELS,choices=actions,corrections=CORRECTIONS)


@admin.post("/admin/credentials/<int:uid>/retry")
def retry_notice(uid):
    with accounts.database() as db:
        actor_lock(db,"owner")
        recipient = request.form.get("recipient")
        if not db.execute("UPDATE ecg_accounts.credential_mail m SET attempts=0,status='queued',due=now(),"
                          "updated=now() FROM ecg_accounts.credentials c WHERE c.account_id=m.account_id "
                          "AND c.revision=m.revision AND m.revision=%s AND m.recipient=%s AND m.account_id=%s "
                          "AND m.status IN ('failed','unlinked')",
                          (request.form.get('revision',type=int),recipient,uid)).rowcount:
            abort(409)
        audit(db,g.account["id"],"credential_mail",uid,"retry",recipient=recipient)
    credential_mail.wake.set()
    return redirect("/admin/credentials",303)


@admin.post("/admin/credentials/<int:uid>")
def decide(uid):
    action = request.form.get("action")
    reason = request.form.get("reason","").strip()
    source = request.form.get("source","").strip()
    if (len(request.form.getlist("action"))!=1 or action not in LABELS or action=="pending"
            or not 1<=len(reason)<=280 or not 1<=len(source)<=240
            or not source.isprintable() or not reason.isprintable()):
        abort(400,"Choose an outcome and record its source and reason.")
    field = request.form.get("field") if action=="correction" else None
    if action=="correction" and field not in CORRECTIONS:
        abort(400,"Choose the field that needs correction.")
    with accounts.database() as db:
        actor_lock(db,"owner")
        target = db.execute("SELECT status FROM ecg_accounts.users WHERE id=%s AND role='researcher' FOR UPDATE",
                            (uid,)).fetchone()
        row = db.execute("SELECT revision,outcome FROM ecg_accounts.credentials WHERE account_id=%s FOR UPDATE",
                         (uid,)).fetchone()
        if not target or not row:
            abort(404)
        if row["revision"] != request.form.get("revision",type=int):
            abort(409,"Refresh the application before acting.")
        if action not in actions(row["outcome"]) or (target["status"]=="suspended" and action!="reopen"):
            abort(409,"This step is unavailable for the current application.")
        if action=="active_match" and request.form.get("registry_checked")!="yes":
            abort(400,"Confirm the registry comparison first.")
        duplicates = []
        if action in IDENTITY:
            if request.form.get("holder_checked")!="yes":
                abort(400,"Confirm the applicant independently first.")
            duplicates = db.execute("SELECT u.status FROM ecg_accounts.credentials c JOIN ecg_accounts.credentials d "
                                    "ON "+CLAIM+" JOIN ecg_accounts.users u ON d.account_id=u.id WHERE c.account_id=%s",
                                    (uid,)).fetchall()
            if any(d["status"]=="active" for d in duplicates):
                abort(409,"Another active account holds this registration. Resolve the conflict before approval.")
            if duplicates and request.form.get("duplicate_checked")!="yes":
                abort(409,"Review the duplicate claim before approval.")
        status = ("active" if action in IDENTITY else "suspended" if action in SUSPEND else "pending_verification")
        if action in SUSPEND and request.form.get("suspension_confirmed")!="yes":
            abort(400,"Confirm the official finding before suspension.")
        event = ("verified" if action in IDENTITY else "suspended" if action in SUSPEND else
                 "recheck" if action=="reopen" else action if action in ("correction","rejected","recheck") else "pending")
        revision = row["revision"]+1
        db.execute("UPDATE ecg_accounts.credentials SET revision=%s,outcome=%s WHERE account_id=%s",(revision,action,uid))
        db.execute("UPDATE ecg_accounts.users SET status=%s WHERE id=%s",(status,uid))
        db.execute("DELETE FROM ecg_accounts.sessions WHERE user_id=%s",(uid,))
        audit(db,g.account["id"],"credential",uid,action,reason=reason,source=source,status=status,
              previous=row["outcome"],revision=revision,field=field,duplicate_reviewed=bool(duplicates))
        credential_mail.queue(db,uid,revision,event)
    credential_mail.wake.set()
    return redirect("/admin/credentials",303)
