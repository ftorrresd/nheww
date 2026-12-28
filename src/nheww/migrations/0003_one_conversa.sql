-- One conversa for the whole casa, in place of a private chat with each person (#6).

-- People, by name. How they log in and with which devices comes with #7. Whoever had started
-- to log in and never gave a name wrote nothing and owns nothing: they are left out.
DROP VIEW ledger;
CREATE TABLE new_users (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    name       TEXT NOT NULL,
    -- The name as it is compared: case-folded by the program. Names identify people to each
    -- other and to the model, so two people cannot share one, however it is capitalized.
    name_key   TEXT NOT NULL UNIQUE,
    created_at TIMESTAMP NOT NULL DEFAULT (strftime('%Y-%m-%d %H:%M:%f000', 'now'))
);
INSERT INTO new_users (id, name, name_key, created_at)
SELECT id, name, name_key, created_at FROM users WHERE status = 'active';
DROP TABLE users;
ALTER TABLE new_users RENAME TO users;

CREATE VIEW ledger AS
SELECT t.id,
       t.kind,
       t.amount_cents / 100.0 AS amount,
       t.currency,
       t.occurred_on,
       t.occurred_at,
       t.description,
       p.name AS counterparty,
       t.method,
       u.name AS person,
       c.name AS category,
       t.installments,
       t.notes,
       t.search,
       t.input_at
FROM transactions t
LEFT JOIN users u ON u.id = t.user_id
LEFT JOIN categories c ON c.id = t.category_id
LEFT JOIN counterparties p ON p.id = t.counterparty_id
WHERE t.status = 'confirmed';

-- Nothing is destroyed by typing a key any more (exclusion comes back in #11).
DROP TABLE authorizations;

-- A thread is still one subject with one person; it no longer belongs to a chat.
ALTER TABLE threads DROP COLUMN chat_id;

-- The conversa: everything people and nheww put in it, in one sequence that everyone sees.
--
-- `id` is the place of an item, and `changed` the number of its latest change. Both are drawn
-- from the same sequence: a new item, or a change to one, takes the number after the highest
-- `changed`. So "what happened after N" is every item with changed > N, new ones and changed
-- ones alike, and an item that changed keeps its place.
--
-- Kinds, and what each one uses:
--   text      something written, by a person or by nheww
--   media     a person's message with attachments
--   button    the option a person tapped
--   question  nheww asks something; the options and the answer are in `questions`. With a
--             transaction_id, that lançamento is shown with it.
--   entry     a lançamento, as a reference: transaction_id, and what user_id did to it (done)
--   file      a file sent before, shown again: attachment_id
--   notice    said by the program: a subject forgotten, what was changed, what a PDF gave
-- The model reads neither entries nor notices as part of what was said.
CREATE TABLE new_messages (
    id             INTEGER PRIMARY KEY AUTOINCREMENT,
    changed        INTEGER NOT NULL,
    -- Its order within its thread. What a person sends takes its place in the conversa at
    -- once, but may wait in the queue: in its subject it comes after what nheww said meanwhile.
    turn           INTEGER NOT NULL,
    thread_id      INTEGER REFERENCES threads (id),   -- NULL until routed, or about no subject
    direction      TEXT NOT NULL CHECK (direction IN ('in', 'out')),
    -- Who wrote it (in); whom it is for, or who did what it tells (out). NULL = everyone.
    user_id        INTEGER REFERENCES users (id),
    kind           TEXT NOT NULL CHECK (kind IN (
                       'text', 'media', 'button', 'question', 'entry', 'file', 'notice')),
    text           TEXT,      -- plain when a person wrote it, light HTML when nheww did
    standing       TEXT,      -- how the subject stands ("Assunto 3 resolvido."), shown under it
    reply_to       INTEGER REFERENCES messages (id),
    transaction_id INTEGER REFERENCES transactions (id),
    done           TEXT,
    attachment_id  INTEGER REFERENCES attachments (id),
    device_key     TEXT,      -- made on the device that sent it, so that sending again adds nothing
    created_at     TIMESTAMP NOT NULL DEFAULT (strftime('%Y-%m-%d %H:%M:%f000', 'now')),
    CHECK ((kind = 'entry') = (done IS NOT NULL)),
    CHECK (kind <> 'entry' OR transaction_id IS NOT NULL)
);
INSERT INTO new_messages (id, changed, turn, thread_id, direction, user_id, kind, text, created_at)
SELECT m.id, m.id, m.id, m.thread_id, m.direction, COALESCE(m.user_id, t.user_id),
       CASE m.kind WHEN 'system' THEN 'notice' WHEN 'chart' THEN 'notice' WHEN 'file' THEN 'text'
                   ELSE m.kind END,
       m.text, m.created_at
FROM messages m JOIN threads t ON t.id = m.thread_id;
DROP TABLE messages;
ALTER TABLE new_messages RENAME TO messages;

-- "What happened after N", and the next number of the sequence.
CREATE UNIQUE INDEX messages_changed_uidx ON messages (changed);
-- Rebuilding a thread's transcript for the agent.
CREATE INDEX messages_thread_idx ON messages (thread_id, turn, id);
-- The places where a lançamento appears, all of which change with it.
CREATE INDEX messages_transaction_idx ON messages (transaction_id)
    WHERE transaction_id IS NOT NULL;
-- A message sent twice is one message.
CREATE UNIQUE INDEX messages_device_uidx ON messages (user_id, device_key)
    WHERE device_key IS NOT NULL;

-- What was known of the entry a question holds up, so that it is shown with the question.
ALTER TABLE questions ADD COLUMN draft JSON;

-- The queue. A person's message is in the conversa from the moment it arrives, so its row here
-- points at it; the row of a tap has no message until the tap is worked on.
CREATE TABLE new_inbox (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id     INTEGER NOT NULL REFERENCES users (id),
    message_id  INTEGER REFERENCES messages (id),
    payload     JSON NOT NULL,         -- the event as received
    status      TEXT NOT NULL DEFAULT 'queued' CHECK (status IN ('queued', 'done', 'failed')),
    thread_id   INTEGER REFERENCES threads (id),
    route       TEXT CHECK (route IN ('new', 'continuation')),   -- the router's flag
    routed_by   TEXT,                  -- which rule decided, or 'model'
    received_at TIMESTAMP NOT NULL DEFAULT (strftime('%Y-%m-%d %H:%M:%f000', 'now')),
    finished_at TIMESTAMP
);
-- What was still waiting came from the private chats and could not be read or answered any more.
INSERT INTO new_inbox (id, user_id, message_id, payload, status, thread_id, route, routed_by,
                       received_at, finished_at)
SELECT id, user_id, message_id, payload, CASE status WHEN 'queued' THEN 'failed' ELSE status END,
       thread_id, route, routed_by, received_at, finished_at
FROM inbox;
DROP TABLE inbox;
ALTER TABLE new_inbox RENAME TO inbox;
CREATE INDEX inbox_queue_idx ON inbox (user_id, id) WHERE status = 'queued';

-- A file has one name, the same whenever its bytes are the same: it is what the file is read
-- by, and how one that was already sent is recognised. `extracted` is NULL until it is read.
DROP INDEX attachments_file_idx;
ALTER TABLE attachments DROP COLUMN file_id;
ALTER TABLE attachments RENAME COLUMN file_unique_id TO file;
CREATE INDEX attachments_file_idx ON attachments (file);
