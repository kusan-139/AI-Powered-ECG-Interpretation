"""Transactional credential notices dispatched by the web service only."""
import logging
from threading import Event, Thread
from api import account_mail, accounts

log = logging.getLogger(__name__)
wake = Event()


def queue(db, uid, revision, event):
    db.execute("UPDATE ecg_accounts.credential_mail SET status='superseded',updated=now() "
               "WHERE account_id=%s AND revision<%s AND status IN ('queued','retry','failed','unlinked')",
               (uid, revision))
    targets = [('applicant',event)]
    if event == 'received':
        targets.append(('owner','review_needed'))
    for recipient, kind in targets:
        db.execute("INSERT INTO ecg_accounts.credential_mail(account_id,revision,recipient,event) "
                   "VALUES(%s,%s,%s,%s) ON CONFLICT DO NOTHING",(uid,revision,recipient,kind))


def dispatch():
    config = account_mail.settings()
    if not config:
        return False
    with accounts.database() as db:
        row = db.execute(
            "SELECT m.*, c.revision AS latest, CASE WHEN m.recipient='owner' THEN "
            "(SELECT owner_email FROM ecg_accounts.users WHERE role='owner' AND status='active') "
            "ELSE u.email END AS address FROM ecg_accounts.credential_mail m "
            "JOIN ecg_accounts.credentials c ON c.account_id=m.account_id "
            "JOIN ecg_accounts.users u ON u.id=m.account_id "
            "WHERE m.status IN ('queued','retry','sending') AND m.due<=now() "
            "ORDER BY m.due,m.account_id LIMIT 1 FOR UPDATE OF m SKIP LOCKED").fetchone()
        if not row:
            return False
        key = (row['account_id'],row['revision'],row['recipient'])
        status = ('superseded' if row['revision'] != row['latest'] else
                  'unlinked' if not row['address'] else 'failed' if row['attempts']>=3 else 'sending')
        db.execute("UPDATE ecg_accounts.credential_mail SET status=%s,attempts=attempts+1,"
                   "updated=now(),due=now()+interval '5 minutes' WHERE account_id=%s AND revision=%s "
                   "AND recipient=%s",(status,*key))
    if status != 'sending':
        return True
    try:
        account_mail.deliver(config,row['address'],row['event'],None)
        status = 'sent'
    except Exception:
        status = 'failed' if row['attempts']>=2 else 'retry'
        log.warning("Credential notification delivery %s",status)
    with accounts.database() as db:
        db.execute("UPDATE ecg_accounts.credential_mail SET status=%s,updated=now(),"
                   "due=now()+interval '1 minute'*attempts WHERE account_id=%s AND revision=%s "
                   "AND recipient=%s AND attempts=%s AND status='sending'",
                   (status,*key,row['attempts']+1))
    return True


def start(app):
    stop = Event()
    def worker():
        with app.app_context():
            while not stop.is_set():
                wake.clear()
                try:
                    if dispatch():
                        continue
                except Exception:
                    log.warning("Credential notification queue temporarily unavailable")
                wake.wait(60)
    thread = Thread(target=worker, daemon=True, name="credential-mail")
    thread.start()
    def shutdown():
        stop.set()
        wake.set()
        thread.join(timeout=10)
    return shutdown
