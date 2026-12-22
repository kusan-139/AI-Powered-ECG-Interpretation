CREATE SCHEMA IF NOT EXISTS ecg_accounts;
REVOKE ALL ON SCHEMA ecg_accounts FROM PUBLIC;

CREATE TABLE IF NOT EXISTS ecg_accounts.users (
    id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    username text NOT NULL CHECK (username ~ '^[a-zA-Z0-9_.-]{3,64}$'),
    password_hash text NOT NULL,
    role text NOT NULL CHECK (role IN ('patient', 'researcher'))
);
CREATE UNIQUE INDEX IF NOT EXISTS users_username_ci ON ecg_accounts.users (lower(username COLLATE "C"));

CREATE TABLE IF NOT EXISTS ecg_accounts.sessions (
    digest text PRIMARY KEY CHECK (digest ~ '^[0-9a-f]{64}$'),
    user_id bigint NOT NULL REFERENCES ecg_accounts.users(id) ON DELETE CASCADE,
    expires bigint NOT NULL
);
CREATE INDEX IF NOT EXISTS session_expiry ON ecg_accounts.sessions (expires);
ALTER TABLE ecg_accounts.users ENABLE ROW LEVEL SECURITY;
ALTER TABLE ecg_accounts.sessions ENABLE ROW LEVEL SECURITY;
REVOKE ALL ON ALL TABLES IN SCHEMA ecg_accounts FROM PUBLIC;
REVOKE ALL ON ALL SEQUENCES IN SCHEMA ecg_accounts FROM PUBLIC;
DO $$
DECLARE api_role text;
BEGIN
    FOR api_role IN SELECT rolname FROM pg_roles WHERE rolname IN ('anon','authenticated') LOOP
        EXECUTE format('REVOKE ALL ON SCHEMA ecg_accounts FROM %I', api_role);
        EXECUTE format('REVOKE ALL ON ALL TABLES IN SCHEMA ecg_accounts FROM %I', api_role);
        EXECUTE format('REVOKE ALL ON ALL SEQUENCES IN SCHEMA ecg_accounts FROM %I', api_role);
    END LOOP;
END $$;
