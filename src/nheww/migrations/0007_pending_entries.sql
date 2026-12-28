-- What somebody told and nheww cannot record yet, because a detail is missing (#10).

-- It is no lançamento: it is in no total and in nothing that reads `transactions`. It waits for as
-- long as it takes, and ends as a lançamento or discarded.
CREATE TABLE pending_entries (
    id             INTEGER PRIMARY KEY AUTOINCREMENT,
    -- Its line: an item of the conversa, which stays where it is and shows what became of it.
    message_id     INTEGER NOT NULL UNIQUE REFERENCES messages (id),
    thread_id      INTEGER NOT NULL REFERENCES threads (id),
    draft          JSON NOT NULL,       -- what is known of it, and always its day
    told_by        INTEGER REFERENCES users (id),
    told_at        TIMESTAMP NOT NULL,  -- when the message that told it was sent
    status         TEXT NOT NULL DEFAULT 'open' CHECK (status IN ('open', 'recorded', 'discarded')),
    transaction_id INTEGER REFERENCES transactions (id) ON DELETE SET NULL,
    settled_by     INTEGER REFERENCES users (id),
    settled_from   INTEGER REFERENCES messages (id),  -- the message that settled it, if one did
    -- The number the conversa's sequence was at. A message placed before it was sent by someone
    -- who still saw it waiting.
    settled        INTEGER,
    CHECK ((status = 'open') = (settled IS NULL))
);
CREATE INDEX pending_open_idx ON pending_entries (thread_id) WHERE status = 'open';
CREATE INDEX pending_transaction_idx ON pending_entries (transaction_id) WHERE transaction_id IS NOT NULL;
CREATE INDEX pending_settled_from_idx ON pending_entries (settled_from) WHERE settled_from IS NOT NULL;

-- Its questions: only the last one can wait. A question about anything else has no pending_id, and
-- expires.
ALTER TABLE questions ADD COLUMN pending_id INTEGER REFERENCES pending_entries (id);
ALTER TABLE questions ADD COLUMN answered_in INTEGER REFERENCES messages (id);
CREATE INDEX questions_pending_idx ON questions (pending_id) WHERE pending_id IS NOT NULL;

-- What was waiting for an answer goes on waiting, now without a time limit.
INSERT INTO pending_entries (message_id, thread_id, draft, told_by, told_at)
SELECT q.message_id, q.thread_id, q.draft, t.user_id, q.asked_at
FROM questions q JOIN threads t ON t.id = q.thread_id
WHERE q.status = 'open' AND t.status = 'open' AND q.draft IS NOT NULL AND q.message_id IS NOT NULL;
UPDATE questions SET pending_id = (SELECT p.id FROM pending_entries p WHERE p.message_id = questions.message_id)
WHERE status = 'open';
UPDATE threads SET waiting_until = NULL WHERE id IN (SELECT thread_id FROM pending_entries);
ALTER TABLE questions DROP COLUMN draft;
