-- The atalho of a person: by which the iPhone sends files in their name (#70).

-- At most one for each person. The code is only in the shortcut on the iPhone; here is its hash. One that was
-- cancelled, or replaced, has no row any more.
CREATE TABLE atalhos (
    id           INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id      INTEGER NOT NULL UNIQUE REFERENCES users (id),
    code         TEXT NOT NULL UNIQUE,
    made_at      TIMESTAMP NOT NULL,
    last_used_at TIMESTAMP              -- NULL: not yet
);

-- The atalho a message came through, by its id, which is never given again. NULL: from the app. It is no
-- reference, because the message stays when the atalho goes.
ALTER TABLE messages ADD COLUMN atalho INTEGER;
CREATE INDEX messages_atalho_idx ON messages (atalho) WHERE atalho IS NOT NULL;
