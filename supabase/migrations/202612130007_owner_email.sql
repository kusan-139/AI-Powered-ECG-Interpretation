ALTER TABLE ecg_accounts.users ADD COLUMN owner_email text
    CHECK (owner_email IS NULL OR (role = 'owner' AND length(owner_email) <= 254
        AND owner_email = lower(owner_email) AND owner_email ~ '^[^@[:space:]]+@[^@[:space:]]+[.][^@[:space:]]+$'));
