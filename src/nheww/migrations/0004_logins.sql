-- Logins and the devices they are used on (#7).

-- The password of a person, only as a slow hash (identity.py says how it is written). The login
-- is the name. NULL = cannot log in until the command on the server gives them a password.
ALTER TABLE users ADD COLUMN password TEXT;

-- A browser someone logged in with. Its token is only on the device; here is the token's hash.
-- A device that is disconnected, or unused for too long, has no row any more.
CREATE TABLE devices (
    id           INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id      INTEGER NOT NULL REFERENCES users (id),
    token        TEXT NOT NULL UNIQUE,
    name         TEXT NOT NULL,        -- what a person knows it by: "Chrome no Android"
    logged_in_at TIMESTAMP NOT NULL,
    last_used_at TIMESTAMP NOT NULL    -- to within an hour
);
CREATE INDEX devices_user_idx ON devices (user_id);
