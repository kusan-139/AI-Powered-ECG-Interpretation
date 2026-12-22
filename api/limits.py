"""Atomic, shared fixed-window counters. Store digests rather than IP addresses or logins."""
import hashlib
from flask import current_app, request
from api import accounts

# Per minute per identity, address and site.
LIMITS = {"accounts.access":(8,20,200),"governance.application":(4,15,100),
          "admin.decide":(30,40,100),"admin.retry_notice":(5,10,30),
          "email_access.send_code":(2,8,40),"email_access.recovery":(6,15,80),
          "email_access.security":(5,12,80),
          "predict_ecg":(30,80,250),"research.feedback":(12,40,150),
          "research.explanation":(6,15,60),"help.chat":(6,20,80),
          "admin.train":(6,10,20),"admin.settings":(10,30,50),
          "admin.review":(30,60,120),"admin.job":(10,20,50),"queue.withdraw":(12,40,100)}


def exceeded(account):
    endpoint = request.endpoint
    if request.method!="POST" or not current_app.config.get("ECG_SHARED_LIMITS") or endpoint not in LIMITS:
        return 0
    user = str(account["id"]) if account else ""
    if endpoint=="accounts.access":
        field = "email" if request.path=="/register" else "username"
        user = request.form.get(field,"").strip().casefold()[:254]
        endpoint += request.path
    if endpoint in ("email_access.send_code","email_access.recovery") or (
            endpoint=="email_access.security" and request.form.get("action")=="send-link"):
        if endpoint=="email_access.security":
            endpoint = "email_access.send_code"
        user = request.form.get("email","").strip().casefold()[:254]
    scopes = [("global","site"),("address",request.remote_addr or "unknown"),("account",user)]
    account_max,ip_max,total = LIMITS.get(endpoint,LIMITS[request.endpoint])
    with accounts.database() as db:
        now = db.execute("SELECT floor(extract(epoch FROM now()))::bigint AS seconds").fetchone()["seconds"]
        db.execute("DELETE FROM ecg_accounts.quotas WHERE expires<=%s",(now,))
        daily = (500,80,10) if endpoint=="email_access.send_code" else (500,150,50)
        for window,thresholds in [(60,(total,ip_max,account_max)),(86400,daily)]:
            if window==86400 and endpoint not in ("help.chat","email_access.send_code"):
                continue
            expiry = (now//window+1)*window
            for (scope,value),limit in zip(scopes,thresholds):
                bucket = hashlib.sha256(f"{endpoint}/{window}/{scope}/{value}".encode()).hexdigest()
                row = db.execute("INSERT INTO ecg_accounts.quotas AS q VALUES (%s,%s,1) "
                                 "ON CONFLICT(bucket,expires) DO UPDATE SET requests=q.requests+1 RETURNING requests",
                                 (bucket,expiry)).fetchone()
                if row["requests"]>limit:
                    return expiry-now
    return 0
