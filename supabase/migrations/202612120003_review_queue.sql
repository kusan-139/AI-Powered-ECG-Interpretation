CREATE TABLE ecg_accounts.sources (
 sha text PRIMARY KEY CHECK (sha ~ '^[a-f0-9]{64}$'), raw bytea NOT NULL
);
CREATE TABLE ecg_accounts.reviews (
 id text PRIMARY KEY, request_id text UNIQUE NOT NULL, author bigint NOT NULL REFERENCES ecg_accounts.users,
 submitted_name text NOT NULL, verified_at_submission boolean NOT NULL CHECK (verified_at_submission),
 created timestamptz NOT NULL DEFAULT now(), sha text NOT NULL REFERENCES ecg_accounts.sources,
 payload jsonb NOT NULL, submission jsonb NOT NULL, retention boolean NOT NULL,
 status text NOT NULL DEFAULT 'pending' CHECK (status IN ('pending','corrected','approved','rejected','uncertain','withdrawn')),
 labels jsonb NOT NULL, subject text, recording text, independent boolean NOT NULL DEFAULT false,
 flagged boolean NOT NULL DEFAULT false, version integer NOT NULL DEFAULT 1
);
CREATE INDEX reviews_author ON ecg_accounts.reviews(author,created);
CREATE INDEX reviews_status ON ecg_accounts.reviews(status,created);
CREATE FUNCTION ecg_accounts.invalidate_contributor() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
 IF NEW.status <> 'active' AND OLD.status='active' THEN
   UPDATE ecg_accounts.reviews SET flagged=true,version=version+1 WHERE author=NEW.id AND NOT flagged;
 END IF;
 RETURN NEW;
END $$;
CREATE TRIGGER invalidate_contributor AFTER UPDATE OF status ON ecg_accounts.users
 FOR EACH ROW EXECUTE FUNCTION ecg_accounts.invalidate_contributor();
