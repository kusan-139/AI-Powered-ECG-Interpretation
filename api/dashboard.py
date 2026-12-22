"""Owner decisions use locked versions and a single transaction with the audit record."""
import json
from flask import abort, g, redirect, render_template, request
from psycopg.types.json import Jsonb
from api import accounts
from api.monitor import summary
from api import help as project_help
from api.governance import admin, actor_lock, audit
from api.batches import CONFIGS, enqueue, current_inputs, previews
from src.data.signal_contract import LABELS
from src.study.feedback import validate_labels
from src.study.curate import targets
from src.utils.provenance import is_digest

ACTIONS = {"correct":"corrected","approve":"approved","reject":"rejected","uncertain":"uncertain","withdraw":"withdrawn"}


@admin.get("/admin")
def dashboard():
    page = max(0,min(100000,request.args.get("page",0,type=int)))
    status = request.args.get("status","")
    if status not in ("","pending","flagged",*ACTIONS.values()):
        abort(400)
    with accounts.database() as db:
        totals = db.execute("SELECT status,count(*) AS n FROM ecg_accounts.reviews GROUP BY status UNION ALL "
                            "SELECT 'flagged',count(*) FROM ecg_accounts.reviews WHERE flagged AND retention").fetchall()
        counts = dict.fromkeys(("pending",*ACTIONS.values(),"flagged"),0)
        counts.update({r["status"]:r["n"] for r in totals})
        rows = db.execute("SELECT id,submitted_name,created,status,flagged,payload->>'dataset' AS dataset,"
                          "payload->'input'->>'sample_rate_hz' AS rate,submission->>'verdict' AS verdict "
                          "FROM ecg_accounts.reviews WHERE (%s='' OR status=%s OR (%s='flagged' AND flagged AND retention)) "
                          "ORDER BY created DESC,id LIMIT 26 OFFSET %s",(status,status,status,page*25)).fetchall()
        pending = db.execute("SELECT count(*) AS n FROM ecg_accounts.users WHERE status='pending_verification'").fetchone()["n"]
        jobs = db.execute("SELECT id,config,state,invalidated,failure FROM ecg_accounts.jobs ORDER BY created DESC LIMIT 50").fetchall()
        settings = db.execute("SELECT * FROM ecg_accounts.settings ORDER BY name").fetchall()
        releases = db.execute("SELECT * FROM ecg_accounts.releases ORDER BY seq DESC LIMIT 25").fetchall()
        activity = db.execute("SELECT *,seen>now()-interval '2 minutes' AS recent FROM ecg_accounts.worker_activity").fetchone()
        coverage = previews(db)
    return render_template("admin.html",rows=rows[:25],more=len(rows)>25,counts=counts,page=page,status=status,
                           pending=pending,jobs=jobs,activity=activity,coverage=coverage,health=summary(),
                           settings=settings,releases=releases,configs=CONFIGS,gemini_issue=project_help.configuration())


def reason():
    value = request.form.get("reason","").strip()
    if not 1 <= len(value) <= 280:
        abort(400,"A private reason is required.")
    return value


@admin.route("/admin/reviews/<identity>",methods=["GET","POST"])
def review(identity):
    with accounts.database() as db:
        if request.method=="POST":
            actor_lock(db,"owner")
        row = db.execute("SELECT r.*,u.username,u.status AS current_status,"
                         "EXISTS(SELECT FROM ecg_accounts.credentials c WHERE c.account_id=u.id AND "
                         "c.outcome IN ('institutional_contact','identity_proof') AND u.role='researcher' AND u.status='active') AS verified "
                         "FROM ecg_accounts.reviews r "
                         "JOIN ecg_accounts.users u ON r.author=u.id WHERE r.id=%s FOR UPDATE OF r,u",(identity,)).fetchone()
        if not row:
            abort(404)
        if request.method=="GET":
            history = db.execute("SELECT * FROM ecg_accounts.audit WHERE entity='review' AND entity_id=%s ORDER BY seq",
                                 (identity,)).fetchall()
            dataset = row["payload"]["dataset"]
            options = (dict.fromkeys(LABELS[dataset],("present","absent","uncertain")) if dataset=="ptbxl"
                       else {"beat":(*LABELS[dataset],"uncertain")})
            issues = []
            if not row["verified"]: issues.append("Contributor verification is inactive.")
            if row["flagged"]: issues.append("Independent revalidation required.")
            if not row["retention"]: issues.append("Retention permission withdrawn.")
            if row["payload"]["quality"]["status"]!="passed": issues.append("Waveform quality check failed.")
            if not targets(dataset,row["labels"]): issues.append("No definite target. Save a correction before approval.")
            if row["status"]=="rejected": issues.append("Rejected. Correct the review before reconsidering it.")
            if row["status"]=="approved" and not db.execute("SELECT id FROM ecg_accounts.approved WHERE id=%s",
                                                           (identity,)).fetchone():
                issues.append("Approval excluded. Check for competing reviews or invalidated verification.")
            related = db.execute("SELECT id,status FROM ecg_accounts.reviews WHERE id<>%s AND "
                                 "(sha=%s OR recording=%s OR payload->>'physical_sha256'=%s) ORDER BY created DESC LIMIT 20",
                                 (identity,row["sha"],row["recording"],row["payload"]["physical_sha256"])).fetchall()
            return render_template("adjudicate.html",r=row,history=history,issues=issues,options=options,related=related)
        action = request.form.get("action")
        if len(request.form.getlist("action"))!=1 or action not in ACTIONS:
            abort(400)
        if row["version"]!=request.form.get("version",type=int) or row["status"]=="withdrawn":
            abort(409,"Refresh the review before acting.")
        labels = row["labels"]
        dataset = row["payload"]["dataset"]
        subject,recording = row["subject"],row["recording"]
        flagged = row["flagged"]
        if action=="correct":
            try:
                proposed = {k[7:]:v for k,v in request.form.items() if k.startswith("target_") and v}
                if "correction" in request.form:
                    if proposed:
                        abort(400)
                    proposed = json.loads(request.form["correction"])
                labels = validate_labels(dataset,proposed)
            except (ValueError,TypeError,RecursionError):
                abort(400,"Enter a valid label object.")
            if not labels:
                abort(400)
        if action=="approve":
            if (not row["verified"] or flagged and request.form.get("revalidate")!="yes"
                    or row["status"]=="approved" and not flagged):
                abort(409,"Active contributor and explicit revalidation required.")
            if row["status"]=="rejected" or row["payload"]["quality"]["status"]!="passed" or not row["retention"]:
                abort(409,"Review is ineligible.")
            subject,recording = request.form.get("subject",""),request.form.get("recording","")
            if (not is_digest(subject) or not is_digest(recording) or request.form.get("independent")!="yes"
                    or targets(dataset,labels) is None):
                abort(400,"Verify subject, recording and independent labels before approval.")
            flagged = False
        db.execute("UPDATE ecg_accounts.reviews SET status=%s,labels=%s,subject=%s,recording=%s,independent=%s,"
                   "flagged=%s,version=version+1,retention=%s WHERE id=%s",
                   (ACTIONS[action],Jsonb(labels),subject,recording,action=="approve",flagged,action!="withdraw",identity))
        audit(db,g.account["id"],"review",identity,ACTIONS[action],reason=reason(),labels=labels,
              previous=row["status"],version=row["version"]+1,subject=subject,recording=recording,revalidated=row["flagged"] and not flagged)
    return redirect(request.path,303)


@admin.post("/admin/settings/<name>")
def settings(name):
    if name not in ("automatic","gemini"):
        abort(404)
    if request.form.getlist("enable") not in (["yes"],["no"]):
        abort(400)
    enabled = request.form.get("enable")=="yes"
    with accounts.database() as db:
        actor_lock(db,"owner")
        if enabled and name=="gemini" and project_help.configuration():
            abort(409,"Complete the server-side Gemini setup before enabling this service.")
        db.execute("UPDATE ecg_accounts.settings SET enabled=%s WHERE name=%s",(enabled,name))
        audit(db,g.account["id"],"settings",name,"change",enabled=enabled)
    return redirect("/admin",303)


@admin.post("/admin/train")
def train():
    config = request.form.get("config")
    if config not in CONFIGS:
        abort(400)
    with accounts.database() as db:
        actor_lock(db,"owner")
        try:
            identity = enqueue(db,config,retry=True)
        except ValueError as exc:
            abort(409,str(exc))
        audit(db,g.account["id"],"job",identity,"requested")
    return redirect("/admin/jobs/"+identity,303)


@admin.route("/admin/jobs/<identity>",methods=["GET","POST"])
def job(identity):
    with accounts.database() as db:
        if request.method=="POST":
            actor_lock(db,"owner")
        row = db.execute("SELECT * FROM ecg_accounts.jobs WHERE id=%s FOR UPDATE",(identity,)).fetchone()
        if not row:
            abort(404)
        latest = db.execute("SELECT seq,job FROM ecg_accounts.releases WHERE config=%s ORDER BY seq DESC LIMIT 1",
                            (row["config"],)).fetchone() or dict(seq=0,job=None)
        if request.method=="GET":
            return render_template("job.html",run=row,latest=latest,config=CONFIGS[row["config"]])
        action = request.form.get("action")
        if action not in ("promote","rollback") or len(request.form.getlist("action"))!=1:
            abort(400)
        if (request.form.get("release_seq",type=int)!=latest["seq"] or
                (action=="rollback")!=(latest["job"]==identity)):
            abort(409,"Release changed. Refresh this run before deciding.")
        if action=="promote":
            if (row["state"]!="ready" or row["invalidated"] or row["artifact"]!=request.form.get("artifact")
                    or current_inputs(db,row["config"])!=row["inputs"]):
                abort(409,"A current, completed evaluation is required.")
            from api.deployment import verified_artifact
            try:
                verified_artifact(row)
            except (KeyError,OSError,RuntimeError,ValueError,TypeError):
                abort(409,"Candidate artifact or protocol unavailable.")
        target = identity if action=="promote" else None
        db.execute("INSERT INTO ecg_accounts.releases(config,job,actor,reason) VALUES(%s,%s,%s,%s)",
                   (row["config"],target,g.account["id"],reason()))
        audit(db,g.account["id"],"job",identity,action,reason=reason())
    return redirect("/admin",303)
