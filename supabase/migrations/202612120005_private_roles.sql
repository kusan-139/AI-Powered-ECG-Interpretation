CREATE TABLE ecg_accounts.quotas (
 bucket text NOT NULL, expires bigint NOT NULL, requests integer NOT NULL,
 PRIMARY KEY(bucket,expires)
);
CREATE INDEX quota_expiry ON ecg_accounts.quotas(expires);
DO $$
BEGIN
 IF NOT EXISTS(SELECT FROM pg_roles WHERE rolname='ecg_runtime') THEN
   CREATE ROLE ecg_runtime NOLOGIN NOSUPERUSER NOBYPASSRLS;
 END IF;
 IF NOT EXISTS(SELECT FROM pg_roles WHERE rolname='ecg_worker') THEN
   CREATE ROLE ecg_worker NOLOGIN NOSUPERUSER NOBYPASSRLS;
 END IF;
END $$;
REVOKE ALL ON ALL TABLES IN SCHEMA ecg_accounts FROM PUBLIC;
REVOKE ALL ON ALL FUNCTIONS IN SCHEMA ecg_accounts FROM PUBLIC;
GRANT USAGE ON SCHEMA ecg_accounts TO ecg_runtime,ecg_worker;
GRANT SELECT, INSERT(username,password_hash,role,status), UPDATE(status,last_otp) ON ecg_accounts.users TO ecg_runtime;
CREATE POLICY runtime_user_read ON ecg_accounts.users FOR SELECT TO ecg_runtime USING (true);
CREATE POLICY runtime_signup ON ecg_accounts.users FOR INSERT TO ecg_runtime
 WITH CHECK ((role='patient' AND status='active') OR (role='researcher' AND status='pending_verification'));
CREATE POLICY runtime_user_update ON ecg_accounts.users FOR UPDATE TO ecg_runtime USING (true);
GRANT SELECT,INSERT,DELETE ON ecg_accounts.sessions TO ecg_runtime;
CREATE POLICY runtime_session ON ecg_accounts.sessions TO ecg_runtime USING (true) WITH CHECK (true);
GRANT SELECT,INSERT,UPDATE ON ecg_accounts.credentials,ecg_accounts.reviews TO ecg_runtime;
GRANT SELECT,INSERT ON ecg_accounts.audit,ecg_accounts.releases TO ecg_runtime;
GRANT INSERT ON ecg_accounts.sources TO ecg_runtime;
GRANT SELECT,INSERT,UPDATE,DELETE ON ecg_accounts.quotas TO ecg_runtime;
GRANT SELECT,UPDATE ON ecg_accounts.settings TO ecg_runtime;
GRANT SELECT ON ecg_accounts.settings TO ecg_worker;
GRANT SELECT(id,seq,payload) ON ecg_accounts.approved TO ecg_runtime;
GRANT SELECT ON ecg_accounts.approved TO ecg_worker;
GRANT SELECT,INSERT(id,config,inputs),UPDATE(state,failure) ON ecg_accounts.jobs TO ecg_runtime;
GRANT UPDATE(invalidated) ON ecg_accounts.jobs TO ecg_runtime;
GRANT SELECT,INSERT(id,config,inputs),UPDATE(state,attempts,snapshot,report,artifact,failure) ON ecg_accounts.jobs TO ecg_worker;
GRANT USAGE ON SEQUENCE ecg_accounts.audit_seq_seq,ecg_accounts.releases_seq_seq TO ecg_runtime;
DO $$
DECLARE r text;
BEGIN
 FOR r IN SELECT rolname FROM pg_roles WHERE rolname IN ('anon','authenticated','service_role') LOOP
  EXECUTE format('REVOKE ALL ON SCHEMA ecg_accounts FROM %I',r);
  EXECUTE format('REVOKE ALL ON ALL TABLES IN SCHEMA ecg_accounts FROM %I',r);
  EXECUTE format('REVOKE ALL ON ALL SEQUENCES IN SCHEMA ecg_accounts FROM %I',r);
 END LOOP;
END $$;
