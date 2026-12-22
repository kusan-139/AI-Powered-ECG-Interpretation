"""Account-bound private reviews and original bytes commit in the same transaction."""
import hashlib
from flask import Blueprint, abort, g, jsonify, redirect, render_template, request
from psycopg.types.json import Jsonb
from api import accounts
from api.governance import actor_lock, audit
from api.waveform_upload import UploadError
from src.study.feedback import validate_labels
from src.utils.provenance import digest_json, is_digest

routes = Blueprint("queue", __name__)


def submit(raw,payload,review):
    if set(review) - {"retain","verdict","labels","subject"} or review.get("retain") is not True:
        raise ValueError("Permission to retain the source ECG is required.")
    subject = review.get("subject") or None
    labels = validate_labels(payload["dataset"],review.get("labels",{}))
    verdict = review.get("verdict")
    if subject is not None and not is_digest(subject):
        raise ValueError("Invalid de-identified subject key")
    if verdict not in ("correct","incorrect","unsure") or (verdict == "incorrect" and not labels):
        raise ValueError("Provide an explicit dataset-valid correction")
    uid = g.account["id"]
    if payload["author"] != uid or hashlib.sha256(raw).hexdigest() != payload["sha"]:
        abort(403)
    identity = digest_json([uid,payload["request_id"]])
    with accounts.database() as db:
        actor_lock(db,"researcher")
        original = db.execute("SELECT status,submission FROM ecg_accounts.reviews WHERE id=%s",(identity,)).fetchone()
        if original:
            if original["submission"] != review:
                raise UploadError("review_conflict","A different review already exists for this result.",http_status=409)
            return dict(review_id=identity,status=original["status"],saved=True)
        db.execute("SELECT ecg_accounts.retain_source(%s,%s)",(payload["sha"],raw))
        created = db.execute("INSERT INTO ecg_accounts.reviews(id,request_id,author,submitted_name,verified_at_submission,"
                   "sha,payload,submission,retention,labels,subject) SELECT %s,%s,%s,full_name,true,%s,%s,%s,true,%s,%s "
                   "FROM ecg_accounts.credentials WHERE account_id=%s",
                   (identity,payload["request_id"],uid,payload["sha"],Jsonb(payload),Jsonb(review),Jsonb(labels),subject,uid))
        if created.rowcount != 1:
            abort(403)
        audit(db,uid,"review",identity,"pending")
    return dict(review_id=identity,status="pending",saved=True)


@routes.get("/reviews")
def mine():
    page = max(0,min(request.args.get("page",0,type=int),100000))
    with accounts.database() as db:
        rows = db.execute("SELECT id,created,status,payload->>'dataset' AS dataset,payload->'model'->>'architecture' AS architecture,"
                          "payload->'input'->>'sample_rate_hz' AS rate,submission->>'verdict' AS verdict,labels,request_id "
                          "FROM ecg_accounts.reviews WHERE author=%s ORDER BY created DESC,id LIMIT 26 OFFSET %s",
                          (g.account["id"],page*25)).fetchall()
    return render_template("my_reviews.html",rows=rows[:25],more=len(rows)>25,page=page)


@routes.get("/api/reviews/<identity>")
def detail(identity):
    with accounts.database() as db:
        row = db.execute("SELECT id,status,created,payload,submission,labels,version FROM ecg_accounts.reviews "
                         "WHERE author=%s AND id=%s",(g.account["id"],identity)).fetchone()
    if not row:
        abort(404)
    return jsonify(row)


@routes.post("/reviews/<identity>/withdraw")
def withdraw(identity):
    with accounts.database() as db:
        actor_lock(db,"researcher")
        row = db.execute("SELECT status FROM ecg_accounts.reviews WHERE author=%s AND id=%s FOR UPDATE",
                         (g.account["id"],identity)).fetchone()
        if not row:
            abort(404)
        if row["status"] != "withdrawn":
            db.execute("UPDATE ecg_accounts.reviews SET status='withdrawn',retention=false,version=version+1 WHERE id=%s",(identity,))
            audit(db,g.account["id"],"review",identity,"withdrawn")
    return redirect("/reviews",303)
