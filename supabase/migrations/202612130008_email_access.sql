-- Keep the administratively assigned owner alias and legacy username logins.
ALTER TABLE ecg_accounts.users
 ADD COLUMN email text,
 ADD COLUMN email_verified_at timestamptz,
 ADD CONSTRAINT verified_contact CHECK (
   (email IS NULL AND email_verified_at IS NULL) OR
   (email IS NOT NULL AND email_verified_at IS NOT NULL AND role <> 'owner'
    AND email = lower(email) AND length(email) <= 254
    AND email ~ '^[^@[:space:]]+@[^@[:space:]]+[.][^@[:space:]]+$'));
CREATE UNIQUE INDEX unique_login_email ON ecg_accounts.users ((coalesce(owner_email,email)));
GRANT INSERT(email,email_verified_at), UPDATE(email,email_verified_at,password_hash)
 ON ecg_accounts.users TO ecg_runtime;

-- One outstanding challenge per normalized address and purpose. No plaintext codes.
CREATE TABLE ecg_accounts.email_challenges (
 address_digest text NOT NULL CHECK (address_digest ~ '^[a-f0-9]{64}$'),
 purpose text NOT NULL CHECK (purpose IN ('register','reset','link')),
 code_digest text NOT NULL CHECK (code_digest ~ '^[a-f0-9]{64}$'),
 user_id bigint REFERENCES ecg_accounts.users(id) ON DELETE CASCADE,
 expires timestamptz NOT NULL,
 PRIMARY KEY(address_digest,purpose),
 CHECK ((purpose='register') = (user_id IS NULL))
);
CREATE INDEX challenge_expiry ON ecg_accounts.email_challenges(expires);
ALTER TABLE ecg_accounts.email_challenges ENABLE ROW LEVEL SECURITY;
REVOKE ALL ON ecg_accounts.email_challenges FROM PUBLIC,ecg_worker;
CREATE POLICY runtime_email ON ecg_accounts.email_challenges TO ecg_runtime
 USING (true) WITH CHECK (true);
GRANT SELECT,INSERT,UPDATE,DELETE ON ecg_accounts.email_challenges TO ecg_runtime;
