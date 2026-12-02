-- nheww schema, v1.
--
-- Scale note: a household produces a few thousand rows a year, so every table here fits in
-- memory and no partitioning is used (see docs/DESIGN.md, "Indexing and partitioning").
-- Indexes are chosen for the queries the bot actually runs, and each one says which.

CREATE EXTENSION IF NOT EXISTS pg_trgm;

-- People of the household (the Telegram users allowed to talk to nheww).
CREATE TABLE members (
    id          smallint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    telegram_id bigint NOT NULL UNIQUE,
    username    text,
    name        text NOT NULL,
    created_at  timestamptz NOT NULL DEFAULT now()
);

-- Categories are discovered by the agent and created on first use.
-- slug = lowercase, accent-free name; it is what makes "Alimentação" and "alimentacao" one row.
CREATE TABLE categories (
    id          integer GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    name        text NOT NULL,
    slug        text NOT NULL UNIQUE,
    description text,
    created_at  timestamptz NOT NULL DEFAULT now()
);

-- A thread is one conversation: the message that started it, nheww's replies and questions,
-- and every reply or button tap that follows. All agent state lives here, never in memory.
CREATE TABLE threads (
    id         bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    chat_id    bigint NOT NULL,
    created_at timestamptz NOT NULL DEFAULT now()
);

CREATE TABLE messages (
    id            bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    thread_id     bigint NOT NULL REFERENCES threads (id),
    chat_id       bigint NOT NULL,
    tg_message_id bigint,   -- NULL for button taps and scheduled tasks
    direction     text NOT NULL CHECK (direction IN ('in', 'out')),
    member_id     smallint REFERENCES members (id),
    kind          text NOT NULL CHECK (kind IN ('text', 'media', 'button', 'system', 'question', 'chart', 'file')),
    text          text,
    quoted        text,     -- text of the message the user replied to, when it was not nheww's
    created_at    timestamptz NOT NULL DEFAULT now()
);

-- Idempotency (Telegram may redeliver an update) and reply -> thread lookup.
CREATE UNIQUE INDEX messages_tg_uidx ON messages (chat_id, tg_message_id)
    WHERE tg_message_id IS NOT NULL;
-- Rebuilding a thread's transcript for the agent.
CREATE INDEX messages_thread_idx ON messages (thread_id, id);

-- Receipts and voice notes. The file itself stays on Telegram; file_id lets nheww fetch or
-- re-send it, so the bot container holds no state.
CREATE TABLE attachments (
    id             bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    message_id     bigint NOT NULL REFERENCES messages (id) ON DELETE CASCADE,
    kind           text NOT NULL CHECK (kind IN ('image', 'voice', 'pdf')),
    file_id        text NOT NULL,
    file_unique_id text NOT NULL,
    extracted      text      -- receipt reading or voice transcript, kept for audit
);

CREATE INDEX attachments_message_idx ON attachments (message_id);
-- "This exact file was already sent" detection.
CREATE INDEX attachments_file_idx ON attachments (file_unique_id);

CREATE TABLE transactions (
    id            bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    kind          text NOT NULL CHECK (kind IN ('expense', 'income', 'transfer')),
    amount        numeric(14, 2) NOT NULL CHECK (amount > 0),
    currency      text NOT NULL DEFAULT 'BRL' CHECK (currency ~ '^[A-Z]{3}$'),
    occurred_on   date NOT NULL,
    description   text NOT NULL,
    counterparty  text,      -- the other side: shop, employer, person
    method        text NOT NULL DEFAULT 'unknown' CHECK (method IN (
                      'pix', 'ted', 'bank_transfer', 'credit_card', 'debit_card', 'cash',
                      'boleto', 'direct_debit', 'voucher', 'other', 'unknown')),
    member_id     smallint REFERENCES members (id),   -- who paid (expense) or received (income)
    category_id   integer REFERENCES categories (id),
    installments  smallint CHECK (installments IS NULL OR installments >= 1),
    notes         text,
    status        text NOT NULL DEFAULT 'confirmed' CHECK (status IN ('confirmed', 'void')),
    search        text NOT NULL,   -- lowercase, accent-free description + counterparty
    thread_id     bigint REFERENCES threads (id),
    attachment_id bigint REFERENCES attachments (id) ON DELETE SET NULL,
    created_by    smallint REFERENCES members (id),
    created_at    timestamptz NOT NULL DEFAULT now(),
    updated_at    timestamptz NOT NULL DEFAULT now()
);

-- Reports: every one filters a date range and aggregates amounts by kind, category, member or
-- method. The INCLUDE columns make those index-only scans. Partial, because voided rows are
-- never reported.
CREATE INDEX transactions_report_idx ON transactions (occurred_on, kind)
    INCLUDE (amount, category_id, member_id, method)
    WHERE status = 'confirmed';
-- Category drill-down: "quanto foi de mercado este ano?"
CREATE INDEX transactions_category_idx ON transactions (category_id, occurred_on)
    WHERE status = 'confirmed';
-- Duplicate check before each insert: same amount around the same day.
CREATE INDEX transactions_dedupe_idx ON transactions (amount, occurred_on)
    WHERE status = 'confirmed';
-- Text search: search ILIKE '%padaria%' stays indexed however the table grows.
CREATE INDEX transactions_search_idx ON transactions USING gin (search gin_trgm_ops);
-- Transactions created in a conversation (context for replies and corrections).
CREATE INDEX transactions_thread_idx ON transactions (thread_id);

-- The only relation the agent's report queries are told about: confirmed rows, names resolved.
-- Its WHERE matches the partial indexes above, so they stay usable through the view.
CREATE VIEW ledger AS
SELECT t.id,
       t.kind,
       t.amount,
       t.currency,
       t.occurred_on,
       t.description,
       t.counterparty,
       t.method,
       m.name AS member,
       c.name AS category,
       t.installments,
       t.notes,
       t.search,
       t.created_at
FROM transactions t
LEFT JOIN members m ON m.id = t.member_id
LEFT JOIN categories c ON c.id = t.category_id
WHERE t.status = 'confirmed';

-- Questions nheww asked and is waiting on.
CREATE TABLE questions (
    id             bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    thread_id      bigint NOT NULL REFERENCES threads (id),
    message_id     bigint REFERENCES messages (id),
    to_member_id   smallint REFERENCES members (id),   -- NULL = whoever answers first
    transaction_id bigint REFERENCES transactions (id),
    text           text NOT NULL,
    options        jsonb NOT NULL DEFAULT '[]',
    status         text NOT NULL DEFAULT 'open' CHECK (status IN ('open', 'answered', 'expired')),
    answer         text,
    answered_by    smallint REFERENCES members (id),
    asked_at       timestamptz NOT NULL DEFAULT now(),
    answered_at    timestamptz,
    reminded_at    timestamptz
);

-- Both are tiny partial indexes: open questions are a handful at any time.
CREATE INDEX questions_open_idx ON questions (asked_at) WHERE status = 'open';
CREATE INDEX questions_thread_idx ON questions (thread_id) WHERE status = 'open';

-- Things the household asked nheww to remember ("mercado é sempre no crédito").
CREATE TABLE notes (
    id         bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    text       text NOT NULL,
    created_by smallint REFERENCES members (id),
    created_at timestamptz NOT NULL DEFAULT now()
);

-- Every tool call the agent made, with its arguments: who changed what, and why.
CREATE TABLE audit_log (
    id         bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    thread_id  bigint REFERENCES threads (id),
    member_id  smallint REFERENCES members (id),
    tool       text NOT NULL,
    args       jsonb NOT NULL,
    ok         boolean NOT NULL,
    result     text,
    created_at timestamptz NOT NULL DEFAULT now()
);

CREATE INDEX audit_log_thread_idx ON audit_log (thread_id);

-- One row per agent run: token usage for cost tracking, and the daily run limit.
CREATE TABLE runs (
    id                bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    thread_id         bigint REFERENCES threads (id),
    started_at        timestamptz NOT NULL DEFAULT now(),
    steps             integer NOT NULL DEFAULT 0,
    tool_calls        integer NOT NULL DEFAULT 0,
    prompt_tokens     integer NOT NULL DEFAULT 0,
    completion_tokens integer NOT NULL DEFAULT 0,
    error             text
);

CREATE INDEX runs_started_idx ON runs (started_at);

-- Last period each scheduled summary ran for, so a restart never sends one twice.
CREATE TABLE jobs (
    name     text PRIMARY KEY,
    last_key text NOT NULL,
    ran_at   timestamptz NOT NULL DEFAULT now()
);
