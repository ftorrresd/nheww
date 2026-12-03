-- nheww schema, for SQLite. The whole of it: this file is applied once, to an empty database
-- file, and there are no migrations. A change here means a new database (README, "Starting from
-- scratch").
--
-- Conventions, because SQLite has few types of its own:
--   ids        INTEGER PRIMARY KEY AUTOINCREMENT: never reused, even after a delete.
--   money      integer cents (amount_cents). Never a floating-point number in a table.
--   TIMESTAMP  a moment, in UTC: 'YYYY-MM-DD HH:MM:SS.ffffff'. The program reads it back as an
--              aware datetime. Text in this one fixed form sorts in time order. (SQLite's own
--              clock gives milliseconds; the defaults below pad them to six digits.)
--   local time occurred_at and input_at of an entry are the household's wall clock,
--              'YYYY-MM-DD HH:MM:SS', and occurred_on its calendar day, 'YYYY-MM-DD'. They are
--              what the model queries, and "the day" of an entry needs no time-zone arithmetic.
--   JSON       a JSON document as text; the program reads it back as a dict or a list.
--   booleans   0 or 1.
--
-- Scale note: a household produces a few thousand rows a year; every table fits in memory.
-- Indexes are chosen for the queries the bot actually runs, and each one says which.

-- Which schema this database holds: the fingerprint of the file that created it. nheww reads
-- it on every start and does not run on a database made from another version of this file.
CREATE TABLE schema_info (
    fingerprint TEXT NOT NULL,
    created_at  TIMESTAMP NOT NULL DEFAULT (strftime('%Y-%m-%d %H:%M:%f000', 'now'))
);

-- People who may use nheww. A row appears the first time someone writes to the bot; the person
-- is let in only after giving the access key (status awaiting_name) and then a name (active).
CREATE TABLE users (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    telegram_id   INTEGER NOT NULL UNIQUE,
    chat_id       INTEGER NOT NULL,         -- the private chat between this person and the bot
    username      TEXT,                     -- Telegram @username, if any
    telegram_name TEXT,                     -- the name shown on Telegram
    name          TEXT,                     -- the name the person gave after the key was accepted
    -- The name as it is compared: case-folded by the program. Names identify people to each
    -- other and to the model, so two people cannot share one, however it is capitalized.
    name_key      TEXT UNIQUE,
    status        TEXT NOT NULL DEFAULT 'awaiting_key'
                  CHECK (status IN ('awaiting_key', 'awaiting_name', 'active')),
    failed_keys   INTEGER NOT NULL DEFAULT 0,
    blocked_until TIMESTAMP,                -- too many wrong keys: silence until then
    created_at    TIMESTAMP NOT NULL DEFAULT (strftime('%Y-%m-%d %H:%M:%f000', 'now')),
    allowed_at    TIMESTAMP,                -- when the key was accepted
    CHECK (status <> 'active' OR (name IS NOT NULL AND name_key IS NOT NULL))
);

-- Categories are discovered by the agent and created on first use.
-- slug = lowercase, accent-free name; it is what makes "Alimentação" and "alimentacao" one row.
CREATE TABLE categories (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    name        TEXT NOT NULL,
    slug        TEXT NOT NULL UNIQUE,
    description TEXT,
    created_at  TIMESTAMP NOT NULL DEFAULT (strftime('%Y-%m-%d %H:%M:%f000', 'now'))
);

-- The other side of an entry: the shop, company or person that was paid, or that paid. Like a
-- category, it is created the first time it is named and found by a lower-case, accent-free
-- slug, so that "ifood" and "iFood" are the same one and its entries add up to a history: what
-- the earlier entries with a counterparty were is the hint for filing the next one.
CREATE TABLE counterparties (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    name       TEXT NOT NULL,   -- as first written: "iFood", "Ronalda"
    slug       TEXT NOT NULL UNIQUE,
    created_at TIMESTAMP NOT NULL DEFAULT (strftime('%Y-%m-%d %H:%M:%f000', 'now'))
);

-- A thread is one subject with one person: the message that started it, nheww's replies and
-- question, and whatever continues it. The model's context is one thread, never more.
--   open     being worked on, or waiting for the person until waiting_until
--   cleared  finished: the entry was recorded or the request answered
--   expired  the person did not come back within the waiting time
-- Only an open thread that is still waiting can be continued; the rest are never read again.
CREATE TABLE threads (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id       INTEGER REFERENCES users (id),   -- NULL for a scheduled task
    chat_id       INTEGER,
    status        TEXT NOT NULL DEFAULT 'open' CHECK (status IN ('open', 'cleared', 'expired')),
    waiting_until TIMESTAMP,         -- set while nheww waits for the person; NULL while it works
    created_at    TIMESTAMP NOT NULL DEFAULT (strftime('%Y-%m-%d %H:%M:%f000', 'now')),
    closed_at     TIMESTAMP
);

-- The router's question ("which threads is this person still in?") and the expiry sweep.
CREATE INDEX threads_waiting_idx ON threads (user_id, waiting_until) WHERE status = 'open';

-- The message that tells a person a subject was forgotten ("⚠️ Assunto 12: não recebi
-- resposta até 21:40...") is kept with its thread, so a reply to it finds the thread, but it is
-- a kind of its own ('notice'): it is never part of what the model reads.
CREATE TABLE messages (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    thread_id     INTEGER NOT NULL REFERENCES threads (id),
    chat_id       INTEGER,   -- NULL for the instruction of a scheduled task
    tg_message_id INTEGER,   -- NULL for button taps and scheduled tasks
    direction     TEXT NOT NULL CHECK (direction IN ('in', 'out')),
    user_id       INTEGER REFERENCES users (id),
    kind          TEXT NOT NULL CHECK (kind IN (
                      'text', 'media', 'button', 'system', 'question', 'chart', 'file', 'notice')),
    text          TEXT,
    quoted        TEXT,      -- text of the message the person replied to, when that thread is closed
    created_at    TIMESTAMP NOT NULL DEFAULT (strftime('%Y-%m-%d %H:%M:%f000', 'now'))
);

-- Reply -> thread lookup.
CREATE UNIQUE INDEX messages_tg_uidx ON messages (chat_id, tg_message_id)
    WHERE tg_message_id IS NOT NULL;
-- Rebuilding a thread's transcript for the agent.
CREATE INDEX messages_thread_idx ON messages (thread_id, id);

-- The queue. Everything a logged-in person sends lands here first and is worked on one at a
-- time, oldest first: routed to a thread, read, answered. A row stays queued while the model
-- has no credits, so nothing is lost and the order is kept across a restart.
-- The access key never reaches this table: the gate consumes those messages before the queue.
CREATE TABLE inbox (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id       INTEGER NOT NULL REFERENCES users (id),
    chat_id       INTEGER NOT NULL,
    tg_message_id INTEGER,               -- NULL for button taps
    payload       JSON NOT NULL,         -- the event as received
    status        TEXT NOT NULL DEFAULT 'queued' CHECK (status IN ('queued', 'done', 'failed')),
    thread_id     INTEGER REFERENCES threads (id),
    route         TEXT CHECK (route IN ('new', 'continuation')),   -- the router's flag
    routed_by     TEXT,                  -- which rule decided, or 'model'
    message_id    INTEGER REFERENCES messages (id),   -- set once the message is in its thread
    received_at   TIMESTAMP NOT NULL DEFAULT (strftime('%Y-%m-%d %H:%M:%f000', 'now')),
    finished_at   TIMESTAMP
);

-- Idempotency: Telegram may deliver an update twice.
CREATE UNIQUE INDEX inbox_tg_uidx ON inbox (chat_id, tg_message_id)
    WHERE tg_message_id IS NOT NULL;
-- "What is next?" A handful of rows at most.
CREATE INDEX inbox_queue_idx ON inbox (user_id, id) WHERE status = 'queued';

-- Receipts and voice notes. The file itself stays on Telegram; file_id lets nheww fetch or
-- re-send it.
CREATE TABLE attachments (
    id             INTEGER PRIMARY KEY AUTOINCREMENT,
    message_id     INTEGER NOT NULL REFERENCES messages (id) ON DELETE CASCADE,
    kind           TEXT NOT NULL CHECK (kind IN ('image', 'voice', 'pdf')),
    file_id        TEXT NOT NULL,
    file_unique_id TEXT NOT NULL,
    extracted      TEXT      -- receipt reading or voice transcript, kept for audit
);

CREATE INDEX attachments_message_idx ON attachments (message_id);
-- "This exact file was already sent" detection.
CREATE INDEX attachments_file_idx ON attachments (file_unique_id);

-- Each entry keeps two moments: when it happened and when it was reported. Whatever part of
-- the first nobody stated (the day, the hour, or both) is copied from the second.
--
-- Every entry has a counterparty: without one there is no entry, and nheww asks for it before
-- recording.
CREATE TABLE transactions (
    id              INTEGER PRIMARY KEY AUTOINCREMENT,
    kind            TEXT NOT NULL CHECK (kind IN ('expense', 'income', 'transfer')),
    amount_cents    INTEGER NOT NULL CHECK (typeof(amount_cents) = 'integer' AND amount_cents > 0),
    currency        TEXT NOT NULL DEFAULT 'BRL'
                    CHECK (length(currency) = 3 AND currency = upper(currency)),
    occurred_at     TEXT NOT NULL,   -- when it happened, household time: 'YYYY-MM-DD HH:MM:SS'
    occurred_on     DATE NOT NULL,   -- its calendar day, 'YYYY-MM-DD'
    input_at        TEXT NOT NULL,   -- when the message reporting it was sent, household time
    description     TEXT NOT NULL,
    counterparty_id INTEGER NOT NULL REFERENCES counterparties (id),   -- who was paid, or who paid
    method          TEXT NOT NULL DEFAULT 'unknown' CHECK (method IN (
                        'pix', 'ted', 'bank_transfer', 'credit_card', 'debit_card', 'cash',
                        'boleto', 'direct_debit', 'voucher', 'other', 'unknown')),
    user_id         INTEGER REFERENCES users (id),   -- who paid (expense) or received (income)
    category_id     INTEGER REFERENCES categories (id),
    installments    INTEGER CHECK (installments IS NULL OR installments >= 1),
    notes           TEXT,
    status          TEXT NOT NULL DEFAULT 'confirmed' CHECK (status IN ('confirmed', 'void')),
    search          TEXT NOT NULL,   -- lowercase, accent-free description + counterparty + notes
    thread_id       INTEGER REFERENCES threads (id),
    attachment_id   INTEGER REFERENCES attachments (id) ON DELETE SET NULL,
    created_by      INTEGER REFERENCES users (id),   -- who reported it
    updated_at      TIMESTAMP NOT NULL DEFAULT (strftime('%Y-%m-%d %H:%M:%f000', 'now')),
    -- The day is the day of the moment, in the same household time.
    CHECK (occurred_on = substr(occurred_at, 1, 10))
);

-- Reports: every one filters a date range and aggregates amounts by kind, category, person or
-- method. Partial, because voided rows are never reported.
CREATE INDEX transactions_report_idx ON transactions (occurred_on, kind) WHERE status = 'confirmed';
-- Category drill-down: "quanto foi de mercado este ano?"
CREATE INDEX transactions_category_idx ON transactions (category_id, occurred_on)
    WHERE status = 'confirmed';
-- Duplicate check before each insert: same amount around the same day.
CREATE INDEX transactions_dedupe_idx ON transactions (amount_cents, occurred_on)
    WHERE status = 'confirmed';
-- Transactions created in a thread (context for the answer to a question).
CREATE INDEX transactions_thread_idx ON transactions (thread_id);
-- The entries of one counterparty ("quanto já pagamos à Ronalda?").
CREATE INDEX transactions_counterparty_idx ON transactions (counterparty_id, kind, category_id)
    WHERE status = 'confirmed';
-- No index for text search: search LIKE '%padaria%' reads every entry, which for a household
-- (a few thousand a year) takes a few milliseconds.

-- The only relation the agent's report queries are told about: confirmed rows, names resolved,
-- the amount in reais. LEFT joins, so that an entry with no person or category still shows.
-- Each join is a lookup by primary key; at a household's size they cost next to nothing.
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

-- The question a thread is waiting on. It dies with its thread.
CREATE TABLE questions (
    id             INTEGER PRIMARY KEY AUTOINCREMENT,
    thread_id      INTEGER NOT NULL REFERENCES threads (id),
    message_id     INTEGER REFERENCES messages (id),
    transaction_id INTEGER REFERENCES transactions (id),
    text           TEXT NOT NULL,
    options        JSON NOT NULL DEFAULT '[]',
    status         TEXT NOT NULL DEFAULT 'open' CHECK (status IN ('open', 'answered', 'expired')),
    answer         TEXT,
    asked_at       TIMESTAMP NOT NULL DEFAULT (strftime('%Y-%m-%d %H:%M:%f000', 'now')),
    answered_at    TIMESTAMP
);

CREATE INDEX questions_thread_idx ON questions (thread_id) WHERE status = 'open';
CREATE INDEX questions_message_idx ON questions (message_id);

-- Destructive operations the model asked for. Nothing here is executed until the person has
-- typed the access key (awaiting_key -> awaiting_confirmation) and then "sim" (-> executed).
-- Any other answer cancels. The program enforces this; the model cannot bypass it.
CREATE TABLE authorizations (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    thread_id  INTEGER NOT NULL REFERENCES threads (id),
    user_id    INTEGER NOT NULL REFERENCES users (id),
    operations JSON NOT NULL,   -- [{"tool": ..., "args": {...}, "summary": "..."}]
    status     TEXT NOT NULL DEFAULT 'awaiting_key' CHECK (status IN (
                   'awaiting_key', 'awaiting_confirmation', 'executed', 'cancelled', 'expired')),
    created_at TIMESTAMP NOT NULL DEFAULT (strftime('%Y-%m-%d %H:%M:%f000', 'now')),
    expires_at TIMESTAMP NOT NULL,
    decided_at TIMESTAMP
);

-- One pending request per person: their next typed message is unambiguously its answer.
CREATE UNIQUE INDEX authorizations_pending_uidx ON authorizations (user_id)
    WHERE status IN ('awaiting_key', 'awaiting_confirmation');

-- Things the household asked nheww to remember ("mercado é sempre no crédito").
CREATE TABLE notes (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    text       TEXT NOT NULL,
    created_by INTEGER REFERENCES users (id),
    created_at TIMESTAMP NOT NULL DEFAULT (strftime('%Y-%m-%d %H:%M:%f000', 'now'))
);

-- Every tool call the agent made, and every authorized operation: who changed what, and why.
CREATE TABLE audit_log (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    thread_id  INTEGER REFERENCES threads (id),
    user_id    INTEGER REFERENCES users (id),
    tool       TEXT NOT NULL,
    args       JSON NOT NULL,
    ok         INTEGER NOT NULL CHECK (ok IN (0, 1)),
    result     TEXT,
    created_at TIMESTAMP NOT NULL DEFAULT (strftime('%Y-%m-%d %H:%M:%f000', 'now'))
);

CREATE INDEX audit_log_thread_idx ON audit_log (thread_id);

-- One row per agent run: token usage for cost tracking, and the daily run limit.
CREATE TABLE runs (
    id                INTEGER PRIMARY KEY AUTOINCREMENT,
    thread_id         INTEGER REFERENCES threads (id),
    started_at        TIMESTAMP NOT NULL DEFAULT (strftime('%Y-%m-%d %H:%M:%f000', 'now')),
    steps             INTEGER NOT NULL DEFAULT 0,
    tool_calls        INTEGER NOT NULL DEFAULT 0,
    prompt_tokens     INTEGER NOT NULL DEFAULT 0,
    completion_tokens INTEGER NOT NULL DEFAULT 0,
    error             TEXT
);

CREATE INDEX runs_started_idx ON runs (started_at);

-- Small named states that must survive a restart: the last period each scheduled summary ran
-- for, the day of the last backup, and whether the users were already told that the model is
-- out of credits.
CREATE TABLE jobs (
    name     TEXT PRIMARY KEY,
    last_key TEXT NOT NULL,
    ran_at   TIMESTAMP NOT NULL DEFAULT (strftime('%Y-%m-%d %H:%M:%f000', 'now'))
);
