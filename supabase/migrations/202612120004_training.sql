CREATE TABLE ecg_accounts.settings (
 name text PRIMARY KEY, enabled boolean NOT NULL DEFAULT false
);
INSERT INTO ecg_accounts.settings(name) VALUES ('automatic'),('gemini');
CREATE TABLE ecg_accounts.jobs (
 id text PRIMARY KEY, config text NOT NULL, created timestamptz DEFAULT now(),
 state text NOT NULL DEFAULT 'queued', inputs jsonb NOT NULL, snapshot text, report jsonb,
 failure text, artifact text, invalidated boolean NOT NULL DEFAULT false,
 attempts integer NOT NULL DEFAULT 0, UNIQUE(config,snapshot)
);
CREATE TABLE ecg_accounts.releases (
 seq bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY, config text NOT NULL,
 job text REFERENCES ecg_accounts.jobs, actor bigint REFERENCES ecg_accounts.users,
 created timestamptz NOT NULL DEFAULT now(), reason text NOT NULL
);
CREATE VIEW ecg_accounts.approved AS
 SELECT r.id,r.version AS seq,r.subject,r.recording,r.labels,r.independent,r.payload,s.raw,'approve' AS action
 FROM ecg_accounts.reviews r JOIN ecg_accounts.sources s USING(sha)
 JOIN ecg_accounts.users u ON u.id=r.author
 WHERE r.status='approved' AND r.retention AND NOT r.flagged AND r.independent
 AND r.verified_at_submission AND u.status='active' AND u.role='researcher'
 AND EXISTS (SELECT FROM ecg_accounts.credentials c WHERE c.account_id=r.author
             AND c.outcome IN ('institutional_contact','identity_proof'))
 AND r.subject ~ '^[0-9a-f]{64}$' AND r.recording ~ '^[0-9a-f]{64}$'
 AND r.payload->'quality'->>'status'='passed'
 AND EXISTS(SELECT 1 FROM ecg_accounts.audit a JOIN ecg_accounts.users o ON a.actor=o.id
 WHERE a.entity='review' AND a.entity_id=r.id AND a.action='approved' AND o.role='owner' AND o.status='active'
 AND a.details->>'version'=r.version::text AND a.details->'labels'=r.labels)
 AND NOT EXISTS (SELECT 1 FROM ecg_accounts.reviews x WHERE x.id<>r.id AND
 (x.status IN ('pending','uncertain','corrected') OR (x.flagged AND x.status='approved'))
 AND (x.sha=r.sha OR x.recording=r.recording OR x.payload->>'physical_sha256'=r.payload->>'physical_sha256'));
CREATE FUNCTION ecg_accounts.invalidate_jobs() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
 UPDATE ecg_accounts.jobs SET invalidated=true WHERE inputs ? NEW.id AND NOT invalidated;
 RETURN NEW;
END $$;
CREATE TRIGGER invalidate_jobs AFTER UPDATE OF version ON ecg_accounts.reviews
 FOR EACH ROW EXECUTE FUNCTION ecg_accounts.invalidate_jobs();
