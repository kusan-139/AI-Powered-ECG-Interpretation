"""Exercise real permission and eligibility queries without launching another GPU fit."""
from hashlib import sha256
from itertools import count
from unittest.mock import patch

from psycopg.types.json import Jsonb

from api import worker
from api.account_db import connection
from api.batches import current_inputs
from api.deployment import LIVE_INPUTS
from src.study.curate import partition
from src.utils.provenance import digest_json
from tests.account_postgres import restricted, temporary_accounts


def test_only_eligible_batches_are_claimed(monkeypatch):
    with temporary_accounts() as url:
        monkeypatch.setenv("ECG_WORKER_DB_URL",restricted(url,"ecg_worker"))
        web=restricted(url,"ecg_runtime")
        with connection(url) as db:
            owner=db.execute("INSERT INTO ecg_accounts.users(username,password_hash,role,status) "
                             "VALUES ('test-owner','fixture','owner','active') RETURNING id").fetchone()["id"]
            author=db.execute("INSERT INTO ecg_accounts.users(username,password_hash,role,status) "
                              "VALUES ('test-doctor','fixture','researcher','active') RETURNING id").fetchone()["id"]
            db.execute("INSERT INTO ecg_accounts.credentials(account_id,full_name,jurisdiction,council,registration_id,outcome) "
                       "VALUES (%s,'Synthetic','Test','Fixture','0004','identity_proof')",(author,))
            db.execute("UPDATE ecg_accounts.settings SET enabled=true WHERE name='automatic'")
            subjects=count()
            for part,n in (("train",10),("selection",5),("calibration",5),("test",10)):
                for index in range(n):
                    subject=next(key for key in map(digest_json,subjects) if partition(key)==part)
                    identity=digest_json(["review",subject])
                    raw=identity.encode()
                    sha=sha256(raw).hexdigest()
                    payload=dict(dataset="mitbih",request_id=identity,input={"sample_rate_hz":360},
                                 quality={"status":"passed"},sha=sha,physical_sha256=sha)
                    labels={"beat":"NSVFQ"[index%5]}
                    db.execute("INSERT INTO ecg_accounts.sources(sha,raw) VALUES (%s,%s)",(sha,raw))
                    db.execute("INSERT INTO ecg_accounts.reviews(id,request_id,author,submitted_name,verified_at_submission,"
                               "sha,payload,submission,retention,status,labels,subject,recording,independent) "
                               "VALUES(%s,%s,%s,'Synthetic',true,%s,%s,'{}',true,'approved',%s,%s,%s,true)",
                               (identity,identity,author,sha,Jsonb(payload),Jsonb(labels),subject,sha))
                    db.execute("INSERT INTO ecg_accounts.audit(actor,entity,entity_id,action,details) "
                               "VALUES (%s,'review',%s,'approved',%s)",(owner,identity,Jsonb(dict(labels=labels,version=1))))
            # One unresolved duplicate blocks that recording even after owner approval.
            duplicate=digest_json(["unresolved",identity])
            db.execute("INSERT INTO ecg_accounts.reviews(id,request_id,author,submitted_name,verified_at_submission,"
                       "sha,payload,submission,retention,status,labels) "
                       "VALUES(%s,%s,%s,'Synthetic',true,%s,%s,'{}',true,'pending','{}')",
                       (duplicate,duplicate,author,sha,Jsonb(dict(payload,request_id=duplicate))))
        assert not worker.once()
        with connection(web) as db:
            assert len(current_inputs(db,"mitbih-360"))==29
            db.execute("UPDATE ecg_accounts.reviews SET status='rejected',version=version+1 WHERE id=%s",(duplicate,))
        # Stop at the claim boundary. The separate GPU smoke uses real signed files.
        with patch.object(worker,"process") as fit:
            assert worker.once()
            fit.assert_called_once()
            job=fit.call_args.args[1]
            assert job["config"]=="mitbih-360" and len(job["inputs"])==30
        with connection(web) as db:
            assert db.execute("SELECT count(*) AS n FROM ecg_accounts.jobs").fetchone()["n"]==1
            def allowed():
                return db.execute("SELECT id FROM ecg_accounts.jobs j WHERE j.id=%s"+LIVE_INPUTS,(job["id"],)).fetchone()
            assert allowed()
            db.execute("UPDATE ecg_accounts.reviews SET status='uncertain',version=version+1 WHERE id=%s",(duplicate,))
            assert not allowed()
            db.execute("UPDATE ecg_accounts.reviews SET status='withdrawn',retention=false,version=version+1 WHERE id=%s",
                       (identity,))
            assert db.execute("SELECT invalidated FROM ecg_accounts.jobs WHERE id=%s",(job["id"],)).fetchone()["invalidated"]
        assert not worker.once()
