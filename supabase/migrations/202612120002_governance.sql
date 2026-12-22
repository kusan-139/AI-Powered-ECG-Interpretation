ALTER TABLE ecg_accounts.users DROP CONSTRAINT users_role_check;
ALTER TABLE ecg_accounts.users ADD CHECK (role IN ('patient','researcher','owner')),
 ADD COLUMN status text NOT NULL DEFAULT 'pending_verification'
 CHECK (status IN ('pending_verification','active','suspended')),
 ADD COLUMN last_otp bigint NOT NULL DEFAULT -1;
UPDATE ecg_accounts.users SET status='active' WHERE role='patient';
DELETE FROM ecg_accounts.sessions;
ALTER TABLE ecg_accounts.sessions ADD COLUMN authenticated_at bigint NOT NULL,
 ADD COLUMN csrf_digest text NOT NULL;
CREATE UNIQUE INDEX single_owner ON ecg_accounts.users(role) WHERE role='owner';
CREATE TABLE ecg_accounts.credentials (
 account_id bigint PRIMARY KEY REFERENCES ecg_accounts.users,
 full_name text NOT NULL, jurisdiction text NOT NULL, council text NOT NULL,
 registration_id text NOT NULL, outcome text NOT NULL DEFAULT 'pending',
 revision integer NOT NULL DEFAULT 1
);
CREATE INDEX credential_claim ON ecg_accounts.credentials (lower(jurisdiction), lower(council), lower(registration_id));
CREATE TABLE ecg_accounts.audit (
 seq bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
 created timestamptz NOT NULL DEFAULT now(), actor bigint NOT NULL REFERENCES ecg_accounts.users,
 entity text NOT NULL, entity_id text NOT NULL, action text NOT NULL, details jsonb NOT NULL
);
CREATE INDEX audit_target ON ecg_accounts.audit(entity,entity_id,seq);
REVOKE ALL ON ALL TABLES IN SCHEMA ecg_accounts FROM PUBLIC;
