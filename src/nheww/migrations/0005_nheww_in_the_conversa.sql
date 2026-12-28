-- nheww reads the conversa and stays out of what is not for it (#9).

-- Every message is in the queue now, also those nheww stays out of: route 'quiet', without a
-- thread. The tokens are the ones of the first step, which is no run and is in none (runs).
CREATE TABLE new_inbox (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id     INTEGER NOT NULL REFERENCES users (id),
    message_id  INTEGER REFERENCES messages (id),
    payload     JSON NOT NULL,         -- the event as received
    status      TEXT NOT NULL DEFAULT 'queued' CHECK (status IN ('queued', 'done', 'failed')),
    thread_id   INTEGER REFERENCES threads (id),
    route       TEXT CHECK (route IN ('new', 'continuation', 'quiet')),
    routed_by   TEXT,                  -- which rule decided, 'model', or 'run' (it left by itself)
    prompt_tokens     INTEGER NOT NULL DEFAULT 0,
    completion_tokens INTEGER NOT NULL DEFAULT 0,
    received_at TIMESTAMP NOT NULL DEFAULT (strftime('%Y-%m-%d %H:%M:%f000', 'now')),
    finished_at TIMESTAMP
);
INSERT INTO new_inbox (id, user_id, message_id, payload, status, thread_id, route, routed_by,
                       received_at, finished_at)
SELECT id, user_id, message_id, payload, status, thread_id, route, routed_by, received_at, finished_at
FROM inbox;
DROP TABLE inbox;
ALTER TABLE new_inbox RENAME TO inbox;
CREATE INDEX inbox_queue_idx ON inbox (user_id, id) WHERE status = 'queued';
CREATE INDEX inbox_message_idx ON inbox (message_id);
CREATE INDEX inbox_thread_idx ON inbox (thread_id) WHERE thread_id IS NOT NULL;

-- The numbered lines about subjects ("Assunto 3 resolvido.") are gone.
ALTER TABLE messages DROP COLUMN standing;
