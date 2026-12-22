-- Retain a digest for history. Clear source bytes when the final consent is withdrawn.
ALTER TABLE ecg_accounts.sources ALTER COLUMN raw DROP NOT NULL;
REVOKE INSERT ON ecg_accounts.sources FROM ecg_runtime;
CREATE FUNCTION ecg_accounts.retain_source(digest text, content bytea) RETURNS void
LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog AS $$
BEGIN
 IF digest IS DISTINCT FROM encode(sha256(content),'hex') OR octet_length(content)>3145728 THEN
  RAISE EXCEPTION 'Invalid source';
 END IF;
 INSERT INTO ecg_accounts.sources AS s(sha,raw) VALUES(digest,content)
 ON CONFLICT(sha) DO UPDATE SET raw=coalesce(s.raw,excluded.raw);
END $$;
REVOKE ALL ON FUNCTION ecg_accounts.retain_source(text,bytea) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION ecg_accounts.retain_source(text,bytea) TO ecg_runtime;
CREATE FUNCTION ecg_accounts.withdraw_source() RETURNS trigger
LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog AS $$
BEGIN
 PERFORM 1 FROM ecg_accounts.sources WHERE sha=NEW.sha FOR UPDATE;
 IF NOT EXISTS(SELECT FROM ecg_accounts.reviews WHERE sha=NEW.sha AND retention) THEN
  UPDATE ecg_accounts.sources SET raw=NULL WHERE sha=NEW.sha;
 END IF;
 RETURN NEW;
END $$;
REVOKE ALL ON FUNCTION ecg_accounts.withdraw_source() FROM PUBLIC;
CREATE TRIGGER withdraw_source AFTER UPDATE OF retention ON ecg_accounts.reviews
 FOR EACH ROW WHEN (OLD.retention AND NOT NEW.retention) EXECUTE FUNCTION ecg_accounts.withdraw_source();
