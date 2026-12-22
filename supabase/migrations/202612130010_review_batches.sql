-- The web service can inspect eligibility without fetching source ECG bytes.
CREATE VIEW ecg_accounts.batch_inputs AS
 SELECT id,seq,subject,recording,labels,independent,action,
   jsonb_build_object('dataset',payload->'dataset','sha',payload->'sha','request_id',payload->'request_id',
     'physical_sha256',payload->'physical_sha256','quality',payload->'quality',
     'input',jsonb_build_object('sample_rate_hz',payload->'input'->'sample_rate_hz')) AS payload
 FROM ecg_accounts.approved;
REVOKE ALL ON ecg_accounts.batch_inputs FROM PUBLIC;
GRANT SELECT ON ecg_accounts.batch_inputs TO ecg_runtime,ecg_worker;
ALTER TABLE ecg_accounts.jobs ADD COLUMN baseline_hash text,
 ADD COLUMN checks jsonb;
GRANT INSERT(baseline_hash) ON ecg_accounts.jobs TO ecg_runtime,ecg_worker;
GRANT UPDATE(checks) ON ecg_accounts.jobs TO ecg_worker;
-- A new baseline may legitimately evaluate the same signed snapshot.
ALTER TABLE ecg_accounts.jobs DROP CONSTRAINT jobs_config_snapshot_key;
CREATE UNIQUE INDEX jobs_protocol_snapshot ON ecg_accounts.jobs(config,baseline_hash,snapshot);
CREATE INDEX review_source_match ON ecg_accounts.reviews(sha);
CREATE INDEX review_recording_match ON ecg_accounts.reviews(recording);
CREATE INDEX review_physical_match ON ecg_accounts.reviews((payload->>'physical_sha256'));
CREATE TABLE ecg_accounts.worker_activity (
 singleton boolean PRIMARY KEY DEFAULT true CHECK (singleton),
 seen timestamptz NOT NULL DEFAULT now(), device text NOT NULL,
 job text REFERENCES ecg_accounts.jobs(id)
);
ALTER TABLE ecg_accounts.worker_activity ENABLE ROW LEVEL SECURITY;
REVOKE ALL ON ecg_accounts.worker_activity FROM PUBLIC;
GRANT SELECT ON ecg_accounts.worker_activity TO ecg_runtime,ecg_worker;
GRANT INSERT,UPDATE ON ecg_accounts.worker_activity TO ecg_worker;
CREATE POLICY worker_read ON ecg_accounts.worker_activity FOR SELECT TO ecg_runtime USING(true);
CREATE POLICY worker_write ON ecg_accounts.worker_activity TO ecg_worker USING(true) WITH CHECK(true);
DO $$
DECLARE reader_name text := 'ecg_accounts' || '_backup';
BEGIN
 IF to_regrole(reader_name) IS NOT NULL THEN
   EXECUTE format('GRANT SELECT ON ecg_accounts.worker_activity,ecg_accounts.batch_inputs TO %I',reader_name);
 END IF;
END $$;
