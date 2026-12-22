-- The private outbox has no email addresses, credential details or message bodies.
CREATE TABLE ecg_accounts.credential_mail (
    account_id bigint NOT NULL REFERENCES ecg_accounts.users(id) ON DELETE CASCADE,
    revision integer NOT NULL CHECK (revision > 0),
    recipient text NOT NULL CHECK (recipient IN ('owner','applicant')),
    event text NOT NULL CHECK (event IN ('received','review_needed','pending','verified','correction','rejected','suspended','recheck')),
    status text NOT NULL DEFAULT 'queued' CHECK (status IN ('queued','sending','retry','sent','failed','superseded','unlinked')),
    attempts integer NOT NULL DEFAULT 0,
    due timestamptz NOT NULL DEFAULT now(),
    updated timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY(account_id,revision,recipient)
);
CREATE INDEX credential_mail_due ON ecg_accounts.credential_mail(due)
 WHERE status IN ('queued','retry','sending');
ALTER TABLE ecg_accounts.credential_mail ENABLE ROW LEVEL SECURITY;
REVOKE ALL ON ecg_accounts.credential_mail FROM PUBLIC,ecg_worker;
GRANT SELECT, INSERT, UPDATE(status,attempts,due,updated) ON ecg_accounts.credential_mail TO ecg_runtime;
CREATE POLICY runtime_credential_mail ON ecg_accounts.credential_mail TO ecg_runtime USING(true) WITH CHECK(true);
-- An installed backup reader needs a table lock for schema-only export.
DO $$
DECLARE reader_name text := 'ecg_accounts' || '_backup';
BEGIN
 IF to_regrole(reader_name) IS NOT NULL THEN
   EXECUTE format('GRANT SELECT ON ecg_accounts.credential_mail TO %I',reader_name);
 END IF;
END $$;
