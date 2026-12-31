-- The schema of nheww, whole. Upgrades start from here: __init__.py says how to write one.
--
-- Nothing real is kept in it before the conferência (#72) is deployed: until then a change is made in
-- this file, and whoever has a database of dev mode clears it (make dev-clear). From that deploy on this
-- file is released and never changes.
--
--   People           users, devices, atalhos, push_key, push_subscriptions
--   The conversa     messages, reactions, attachments, files
--   nheww's work     threads, inbox, questions, runs, audit_log, notes, jobs
--   Long documents   documents, pages_read, document_lines
--   Names            categories, former_categories, merge_offers, counterparties
--   Contas           contas, conta_owners, conta_holders
--   Cartões          cartoes, cartao_digits, cartao_terms, fatura_notices
--   The ledger       purchases, transactions, entry_changes, pending_entries, and the view ledger
--   Fixos            fixos, fixo_terms, previstos, fixo_offers
--   Cotas            cotas, cota_terms, cota_categories, cota_alerts
--   Metas            metas, savings, saving_changes
--   Conferências     conferencias, extratos, movimentos, conciliacoes, not_come, absent, stayed, readings, reading_lines
--
-- Conventions, because SQLite has few types of its own:
--   ids        INTEGER PRIMARY KEY AUTOINCREMENT: never given again, even after a delete.
--   money      integer cents (amount_cents). Never a floating-point number in a table.
--   TIMESTAMP  a moment, in UTC: 'YYYY-MM-DD HH:MM:SS.ffffff'. The program reads it back as an
--              aware datetime. Text in this one fixed form sorts in time order. (SQLite's own
--              clock gives milliseconds; the defaults below pad them to six digits.)
--   local time occurred_at is on the casa's clock, 'YYYY-MM-DD HH:MM:SS', and occurred_on its day,
--              'YYYY-MM-DD'. They are what the model queries, and "the day" of a lançamento needs no
--              time-zone arithmetic.
--   month      text, '2026-12', which compares as months follow each other.
--   JSON       a JSON document as text; the program reads it back as a dict or a list.
--   booleans   0 or 1.
--   slug       a name in lower case and without accents: two that differ only in that are the same one.
--   revision   higher after every change to the row: what a form was opened on.
--
-- A household produces a few thousand rows a year, and every table fits in memory. Each index is there
-- for a query that nheww runs. None is for the search of text, which reads every row in a few milliseconds.


-- ===== People ======================================================================================

-- Whoever has a login, by name.
CREATE TABLE users (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    name       TEXT NOT NULL,
    -- The name as it is compared: case-folded by the program. Names identify people to each
    -- other and to the model, so two people cannot share one, however it is capitalized.
    name_key   TEXT NOT NULL UNIQUE,
    password   TEXT,   -- only as a slow hash (identity.py); NULL: cannot log in
    created_at TIMESTAMP NOT NULL DEFAULT (strftime('%Y-%m-%d %H:%M:%f000', 'now')),
    -- How far they have the conversa: the place of the last item that reached one of their devices, and
    -- of the last one that was on the screen of one. They only go forward. 0: none yet.
    delivered  INTEGER NOT NULL DEFAULT 0,
    read       INTEGER NOT NULL DEFAULT 0
);

-- A browser someone logged in with. A device that is disconnected, or unused for too long, has no row
-- any more.
CREATE TABLE devices (
    id           INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id      INTEGER NOT NULL REFERENCES users (id),
    token        TEXT NOT NULL UNIQUE,   -- its hash: the token itself is only on the device
    name         TEXT NOT NULL,          -- what a person knows it by: "Chrome no Android"
    logged_in_at TIMESTAMP NOT NULL,
    last_used_at TIMESTAMP NOT NULL      -- to within an hour
);
CREATE INDEX devices_user_idx ON devices (user_id);

-- By which the iPhone sends files in a person's name. One that was cancelled, or replaced, has no row
-- any more.
CREATE TABLE atalhos (
    id           INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id      INTEGER NOT NULL UNIQUE REFERENCES users (id),
    code         TEXT NOT NULL UNIQUE,   -- its hash: the code itself is only in the shortcut on the iPhone
    made_at      TIMESTAMP NOT NULL,
    last_used_at TIMESTAMP               -- NULL: not yet
);

-- The key push services know nheww by. A browser takes notifications only from the key it was given
-- when they were turned on, so it lives as long as the database, and is in its copies.
CREATE TABLE push_key (
    id      INTEGER PRIMARY KEY CHECK (id = 1),
    private TEXT NOT NULL
);

-- Where the notifications of a device go, which is a secret of that browser, and what they are
-- encrypted with. One browser has one address, whoever is logged in. Nothing that a notification says
-- is kept.
CREATE TABLE push_subscriptions (
    device_id INTEGER PRIMARY KEY REFERENCES devices (id) ON DELETE CASCADE,
    address   TEXT NOT NULL UNIQUE,
    p256dh    TEXT NOT NULL,
    auth      TEXT NOT NULL
);


-- ===== The conversa ================================================================================

-- Everything people and nheww put in the conversa, in one sequence that everyone sees.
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
--   notice    said by the program: what was changed, what a document gave
-- The model reads neither entries nor notices as part of what was said.
CREATE TABLE messages (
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
    reply_to       INTEGER REFERENCES messages (id),
    transaction_id INTEGER REFERENCES transactions (id),
    -- Of one in parcelas: the whole purchase is shown, or that parcela alone.
    whole          INTEGER NOT NULL DEFAULT 1 CHECK (whole IN (0, 1)),
    done           TEXT,
    attachment_id  INTEGER REFERENCES attachments (id),
    device_key     TEXT,      -- made on the device that sent it, so that sending again adds nothing
    -- The atalho it came through; NULL: the app. It is no reference, because the message stays when the
    -- atalho goes.
    atalho         INTEGER,
    created_at     TIMESTAMP NOT NULL DEFAULT (strftime('%Y-%m-%d %H:%M:%f000', 'now')),
    -- When the person who wrote it deleted it. Its row stays: it keeps the place, by which it is known
    -- how far people have read, and the device's key, so that it cannot be sent again. Nothing of what
    -- it said is in any table (deletion.py).
    deleted_at     TIMESTAMP,
    CHECK ((kind = 'entry') = (done IS NOT NULL)),
    CHECK (kind <> 'entry' OR transaction_id IS NOT NULL)
);
-- "What happened after N", and the next number of the sequence.
CREATE UNIQUE INDEX messages_changed_uidx ON messages (changed);
-- What was said in a thread, for the model.
CREATE INDEX messages_thread_idx ON messages (thread_id, turn, id);
-- The places where a lançamento or a file appears, all of which change with it.
CREATE INDEX messages_transaction_idx ON messages (transaction_id) WHERE transaction_id IS NOT NULL;
CREATE INDEX messages_attachment_idx ON messages (attachment_id) WHERE attachment_id IS NOT NULL;
-- A message sent twice is one message.
CREATE UNIQUE INDEX messages_device_uidx ON messages (user_id, device_key) WHERE device_key IS NOT NULL;
CREATE INDEX messages_reply_idx ON messages (reply_to) WHERE reply_to IS NOT NULL;
CREATE INDEX messages_atalho_idx ON messages (atalho) WHERE atalho IS NOT NULL;

-- One for each person and item. `emoji` is NULL once it was taken back: the row stays, because it
-- says whether the writer of the message was told (`notified`), who is told once.
CREATE TABLE reactions (
    id         INTEGER PRIMARY KEY,   -- in the order people first reacted
    message_id INTEGER NOT NULL REFERENCES messages (id) ON DELETE CASCADE,
    user_id    INTEGER NOT NULL REFERENCES users (id),
    emoji      TEXT,
    at         TIMESTAMP NOT NULL,    -- when it last changed
    notified   INTEGER NOT NULL DEFAULT 0,
    UNIQUE (message_id, user_id)
);
CREATE INDEX reactions_notified_idx ON reactions (id) WHERE notified = 0;

-- The files of a message. The file itself has a row in `files` while nheww has it. An attachment whose
-- file is not there without `erased_at` or `expired_at` was lost: it did not come back in a restore.
CREATE TABLE attachments (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    message_id INTEGER NOT NULL REFERENCES messages (id) ON DELETE CASCADE,
    kind       TEXT NOT NULL CHECK (kind IN ('image', 'voice', 'document')),
    -- One of FORMATS in formats.py, which this does not list: a new one needs no upgrade.
    format     TEXT CHECK ((format IS NOT NULL) = (kind = 'document')),
    file       TEXT NOT NULL,        -- its name, made of its content (files.py)
    -- The hash of what the device made it from. Two devices reduce the same picture to different bytes,
    -- and this is how it is recognised then.
    original   TEXT,
    name       TEXT,                 -- what its sender called it, made harmless; only to be shown
    -- It is no extrato (recognising.py), or somebody only asks about the one it is: it is read as any other file, and
    -- not asked about again after a stop. NULL: nobody looked yet, or it is one.
    taken_for  TEXT CHECK (taken_for IN ('other', 'question')),
    -- What was read of it; NULL until then. Of an audio always: its words are the text of its message.
    extracted  TEXT,
    seconds    INTEGER,              -- of an audio, how long it is
    -- What became of an audio: NULL while it was not listened to, 'later' when that did not work and is
    -- going to be tried again, then 'heard', 'nothing' (there were no words) or 'failed'. With any of
    -- the last three the audio itself is not kept (erased_at).
    heard      TEXT,
    -- When it was sent, by which its 6 months are counted (keeping.py). It is never before what was sent
    -- earlier, which a clock that was behind for a while would say.
    sent_at    TIMESTAMP NOT NULL,
    -- Its 6 months were over, and it was erased. What was read of it stays. NULL again when the same file
    -- is sent once more.
    expired_at TIMESTAMP,
    -- When it was erased with the last lançamento it documented, and what was read of it too. The row
    -- stays: its message is still there, and the same file sent again is recognised.
    erased_at  TIMESTAMP
);
CREATE INDEX attachments_message_idx ON attachments (message_id);
CREATE INDEX attachments_file_idx ON attachments (file);
CREATE INDEX attachments_original_idx ON attachments (original) WHERE original IS NOT NULL;

-- One row for each file nheww has. The file itself is in a folder next to the database (files.py).
CREATE TABLE files (
    file    TEXT PRIMARY KEY,    -- its name, as in attachments
    kind    TEXT NOT NULL,       -- these two as well
    format  TEXT,
    size    INTEGER NOT NULL,    -- bytes
    width   INTEGER,             -- of a picture
    height  INTEGER,
    seconds INTEGER,             -- of an audio
    kept_at TIMESTAMP NOT NULL   -- when it last arrived
);


-- ===== nheww's work ================================================================================

-- A thread is one subject with one person: the message that started it, nheww's replies and
-- question, and whatever continues it. The model's context is one thread, never more.
--   open     being worked on, or waiting for the person until waiting_until
--   cleared  finished: the entry was recorded or the request answered
--   expired  the person did not come back within the waiting time
CREATE TABLE threads (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id       INTEGER NOT NULL REFERENCES users (id),
    status        TEXT NOT NULL DEFAULT 'open' CHECK (status IN ('open', 'cleared', 'expired')),
    waiting_until TIMESTAMP,         -- set while nheww waits for the person; NULL while it works
    created_at    TIMESTAMP NOT NULL DEFAULT (strftime('%Y-%m-%d %H:%M:%f000', 'now')),
    closed_at     TIMESTAMP
);
-- "Which threads is this person still in?", and those whose time is over.
CREATE INDEX threads_waiting_idx ON threads (user_id, waiting_until) WHERE status = 'open';

-- The queue. Every message and every tap is here, also those nheww stays out of: route 'quiet', without
-- a thread. A row stays queued while the model has no credits, so nothing is lost and the order is kept
-- across a restart.
CREATE TABLE inbox (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id     INTEGER NOT NULL REFERENCES users (id),
    message_id  INTEGER REFERENCES messages (id),   -- of a tap, NULL until it is worked on
    payload     JSON NOT NULL,         -- the event as received (models.Inbound)
    status      TEXT NOT NULL DEFAULT 'queued' CHECK (status IN ('queued', 'done', 'failed')),
    thread_id   INTEGER REFERENCES threads (id),
    route       TEXT CHECK (route IN ('new', 'continuation', 'quiet')),
    routed_by   TEXT,                  -- which rule decided, 'model', or 'run' (it left by itself)
    -- Of the first step (router.py), which is no run and is not in `runs`.
    prompt_tokens     INTEGER NOT NULL DEFAULT 0,
    completion_tokens INTEGER NOT NULL DEFAULT 0,
    -- One that has to wait before it is tried again: not before this moment, for the time after this
    -- many. The person's other events go on meanwhile.
    not_before  TIMESTAMP,
    tries       INTEGER NOT NULL DEFAULT 0,
    -- How many times nheww began to work on it and was ended in the middle, by the event itself or by
    -- anything else (Engine._work). One that did not end nheww takes its own time back.
    begun       INTEGER NOT NULL DEFAULT 0,
    -- What the others were told of: 0, nothing yet; 1, all of it; 2, the message by itself, because nheww
    -- was taking long over it: what it comes to is still to be told. It is marked before anything is
    -- sent, here and wherever a table has it, so that a stop in between loses a notification and never
    -- repeats one.
    notified    INTEGER NOT NULL DEFAULT 0,
    -- They were told of a message that was then deleted, and the notification may still be on a screen:
    -- it is to be replaced by one without the words.
    recall      INTEGER NOT NULL DEFAULT 0,
    received_at TIMESTAMP NOT NULL DEFAULT (strftime('%Y-%m-%d %H:%M:%f000', 'now')),
    finished_at TIMESTAMP
);
-- "What is next?" A handful of rows at most.
CREATE INDEX inbox_queue_idx ON inbox (user_id, id) WHERE status = 'queued';
CREATE INDEX inbox_message_idx ON inbox (message_id);
CREATE INDEX inbox_thread_idx ON inbox (thread_id) WHERE thread_id IS NOT NULL;
CREATE INDEX inbox_notified_idx ON inbox (id) WHERE notified <> 1;
CREATE INDEX inbox_recall_idx ON inbox (id) WHERE recall = 1;

-- What nheww asked in a thread. One about a pending entry waits as long as that does, and only the last
-- of them can be answered; any other expires with its thread.
CREATE TABLE questions (
    id             INTEGER PRIMARY KEY AUTOINCREMENT,
    thread_id      INTEGER NOT NULL REFERENCES threads (id),
    message_id     INTEGER REFERENCES messages (id),        -- its item in the conversa
    transaction_id INTEGER REFERENCES transactions (id),    -- the lançamento it is about
    pending_id     INTEGER REFERENCES pending_entries (id), -- or the pending entry
    text           TEXT NOT NULL,
    options        JSON NOT NULL DEFAULT '[]',
    new_category   TEXT,   -- the name of a categoria that is not on the list and that an option creates
    status         TEXT NOT NULL DEFAULT 'open' CHECK (status IN ('open', 'answered', 'expired')),
    answer         TEXT,
    answered_in    INTEGER REFERENCES messages (id),
    asked_at       TIMESTAMP NOT NULL DEFAULT (strftime('%Y-%m-%d %H:%M:%f000', 'now')),
    answered_at    TIMESTAMP,
    reminded       INTEGER NOT NULL DEFAULT 0   -- the one reminder of a question nobody answered
);
CREATE INDEX questions_thread_idx ON questions (thread_id) WHERE status = 'open';
CREATE INDEX questions_message_idx ON questions (message_id);
CREATE INDEX questions_pending_idx ON questions (pending_id) WHERE pending_id IS NOT NULL;

-- One row per run of the model: the tokens, for what it costs, and the daily limit of runs.
CREATE TABLE runs (
    id                INTEGER PRIMARY KEY AUTOINCREMENT,
    thread_id         INTEGER REFERENCES threads (id),   -- NULL: of a conferência, which the daily limit does not count
    started_at        TIMESTAMP NOT NULL DEFAULT (strftime('%Y-%m-%d %H:%M:%f000', 'now')),
    steps             INTEGER NOT NULL DEFAULT 0,
    tool_calls        INTEGER NOT NULL DEFAULT 0,
    prompt_tokens     INTEGER NOT NULL DEFAULT 0,
    completion_tokens INTEGER NOT NULL DEFAULT 0,
    error             TEXT
);
CREATE INDEX runs_started_idx ON runs (started_at);

-- Every tool call the model made: who changed what, and why.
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

-- What the casa asked nheww to remember ("mercado é sempre no crédito").
CREATE TABLE notes (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    text       TEXT NOT NULL,
    created_by INTEGER REFERENCES users (id),
    created_at TIMESTAMP NOT NULL DEFAULT (strftime('%Y-%m-%d %H:%M:%f000', 'now'))
);

-- Small named states that must survive a restart: the day of the last copy, and whether people were
-- already told that the model is out of credits, for instance.
CREATE TABLE jobs (
    name     TEXT PRIMARY KEY,
    last_key TEXT NOT NULL,
    ran_at   TIMESTAMP NOT NULL DEFAULT (strftime('%Y-%m-%d %H:%M:%f000', 'now'))
);


-- ===== Long documents ==============================================================================

-- What was read of each document and what was not, which its sender is told. Lists of pages (from 1),
-- but for `stopped` and `unsolved`, which have places: what places.py keeps of one, {"page": 3}, {"row": 12}.
CREATE TABLE documents (
    attachment_id INTEGER PRIMARY KEY REFERENCES attachments (id) ON DELETE CASCADE,
    pages         INTEGER,                      -- NULL: it is of a format without pages
    beyond        JSON NOT NULL DEFAULT '[]',   -- past the limits of one file
    blank         JSON NOT NULL DEFAULT '[]',   -- with nothing on them
    unread        JSON NOT NULL DEFAULT '[]',   -- scanned, and could not be read
    skipped       JSON NOT NULL DEFAULT '[]',   -- scanned, past the most that are read of one file
    stopped       JSON,                         -- from where on nothing was read, when it has no pages
    pictures      INTEGER NOT NULL DEFAULT 0,   -- how many are in a Word document: they are not read
    hidden        JSON NOT NULL DEFAULT '[]',   -- the names of a spreadsheet's hidden sheets: neither are they
    unsolved      JSON NOT NULL DEFAULT '[]'    -- its rows with a formula that was saved without its result
);

-- What the model read so far of the scanned pages of a PDF, until all of the message's files are read
-- (attachments.extracted): a message that waits for credits, or a restart, does not have a page paid for
-- twice.
CREATE TABLE pages_read (
    attachment_id INTEGER NOT NULL REFERENCES attachments (id) ON DELETE CASCADE,
    page          INTEGER NOT NULL,   -- from 1
    text          TEXT,               -- NULL: the model could not read it. Empty: nothing is written on it
    PRIMARY KEY (attachment_id, page)
);

-- The lines of a document too long for one run, and what became of each. nheww works through them
-- a part at a time; a line without an outcome is still to be handled, so work that was stopped
-- goes on from there. A lançamento and the outcome of its lines are saved together: a line is
-- never recorded twice.
--   recorded  the lançamento transaction_id was made from it (one may take several lines)
--   existing  it is the lançamento transaction_id, which the ledger already had
--   nothing   no lançamento in it: a heading, a total, a balance
--   pending   something only the person knows is missing; note says what (pt-BR)
--   failed    the model did not deal with it
--   erased    what it said went for good with its lançamento; the document stays, because it documents others
CREATE TABLE document_lines (
    attachment_id  INTEGER NOT NULL REFERENCES documents (attachment_id) ON DELETE CASCADE,
    line           INTEGER NOT NULL,   -- from 1, through the whole document, of those with something in them
    place          JSON NOT NULL,      -- where a person finds it (places.py)
    text           TEXT NOT NULL,
    outcome        TEXT CHECK (outcome IN ('recorded', 'existing', 'nothing', 'pending', 'failed', 'erased')),
    transaction_id INTEGER REFERENCES transactions (id),
    note           TEXT,
    PRIMARY KEY (attachment_id, line),
    CHECK ((outcome IS NOT NULL AND outcome IN ('recorded', 'existing')) = (transaction_id IS NOT NULL))
);


-- ===== Names =======================================================================================

-- The categorias: a list that the casa keeps, and nheww uses no other.
CREATE TABLE categories (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    name        TEXT NOT NULL,
    slug        TEXT NOT NULL UNIQUE,
    description TEXT,
    created_at  TIMESTAMP NOT NULL DEFAULT (strftime('%Y-%m-%d %H:%M:%f000', 'now'))
);

-- What a categoria was called before it was renamed or merged. A memory note or an old message still
-- says that name, and it leads to where the lançamentos are now.
CREATE TABLE former_categories (
    slug        TEXT PRIMARY KEY,
    category_id INTEGER NOT NULL REFERENCES categories (id) ON DELETE CASCADE
);
CREATE INDEX former_categories_idx ON former_categories (category_id);

-- nheww was asked to merge two categorias, and put the button for it in the conversa: an item with a
-- text, like any other. The row is there for as long as the button is.
CREATE TABLE merge_offers (
    message_id INTEGER PRIMARY KEY REFERENCES messages (id),
    source_id  INTEGER NOT NULL REFERENCES categories (id) ON DELETE CASCADE,
    target_id  INTEGER NOT NULL REFERENCES categories (id) ON DELETE CASCADE
);

-- The contrapartes: the shop, company or person that was paid, or that paid. One is created the first
-- time it is named, and its lançamentos add up to a history: what the earlier ones were is the hint for
-- filing the next.
CREATE TABLE counterparties (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    name       TEXT NOT NULL,   -- as first written: "iFood", "Ronalda"
    slug       TEXT NOT NULL UNIQUE,
    created_at TIMESTAMP NOT NULL DEFAULT (strftime('%Y-%m-%d %H:%M:%f000', 'now'))
);


-- ===== Contas ======================================================================================

-- The accounts the casa has at banks. The agência and the number are as people wrote them, and '' until
-- somebody does; contas.py says when two are the same. nheww's model is never shown either of them, only the
-- last four digits of the number.
CREATE TABLE contas (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    name       TEXT NOT NULL,
    slug       TEXT NOT NULL,
    bank       TEXT NOT NULL,
    agency     TEXT NOT NULL DEFAULT '',
    number     TEXT NOT NULL DEFAULT '',
    kind       TEXT NOT NULL CHECK (kind IN ('checking', 'savings', 'investment')),
    revision   INTEGER NOT NULL DEFAULT 1,
    changed_by INTEGER REFERENCES users (id),
    -- When a person removed it. The row stays, for whatever names it.
    removed_at TIMESTAMP
);
CREATE UNIQUE INDEX contas_slug_idx ON contas (slug) WHERE removed_at IS NULL;

-- Whose it is, among the people with a login: one of them at least.
CREATE TABLE conta_owners (
    conta_id INTEGER NOT NULL REFERENCES contas (id) ON DELETE CASCADE,
    user_id  INTEGER NOT NULL REFERENCES users (id),
    -- Is it the principal one of this person, which counts when nobody says which? One of theirs at most is.
    principal INTEGER NOT NULL DEFAULT 0 CHECK (principal IN (0, 1)),
    PRIMARY KEY (conta_id, user_id)
);
CREATE UNIQUE INDEX conta_owners_principal_idx ON conta_owners (user_id) WHERE principal;

-- In whose name it is, as the bank writes it. Who that is may have no login, as a child.
CREATE TABLE conta_holders (
    conta_id INTEGER NOT NULL REFERENCES contas (id) ON DELETE CASCADE,
    place    INTEGER NOT NULL,   -- in the order they were written, from 1
    name     TEXT NOT NULL,
    PRIMARY KEY (conta_id, place)
);


-- ===== Cartões =====================================================================================

-- The credit cards of the casa.
CREATE TABLE cartoes (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    name       TEXT NOT NULL,
    slug       TEXT NOT NULL,
    -- The one that pays its fatura. While the cartão is there, it is not removed.
    conta_id   INTEGER NOT NULL REFERENCES contas (id),
    revision   INTEGER NOT NULL DEFAULT 1,
    changed_by INTEGER REFERENCES users (id),
    -- When a person removed it. The row stays, because its lançamentos go on saying which cartão it was.
    removed_at TIMESTAMP
);
CREATE UNIQUE INDEX cartoes_slug_idx ON cartoes (slug) WHERE removed_at IS NULL;

-- The last digits by which a fatura tells who bought something. An additional and a virtual card have their
-- own. No two cartões that are there have the same: cartoes.py sees to it.
CREATE TABLE cartao_digits (
    cartao_id INTEGER NOT NULL REFERENCES cartoes (id) ON DELETE CASCADE,
    place     INTEGER NOT NULL,   -- in the order they were written, from 1
    digits    TEXT NOT NULL CHECK (digits GLOB '[0-9][0-9][0-9][0-9]'),
    use       TEXT NOT NULL CHECK (use IN ('holder', 'additional', 'virtual')),
    user_id   INTEGER REFERENCES users (id),   -- who uses it; NULL: somebody without a login
    PRIMARY KEY (cartao_id, place)
);

-- The two days of a cartão, from the fatura that closes in a month on, until the next of these rows. The
-- first one stands for the months before it too. As they were said: a month without a day has it on its
-- last one.
CREATE TABLE cartao_terms (
    cartao_id INTEGER NOT NULL REFERENCES cartoes (id) ON DELETE CASCADE,
    month     TEXT NOT NULL CHECK (month LIKE '____-__'),
    closes    INTEGER NOT NULL CHECK (closes BETWEEN 1 AND 31),
    due       INTEGER NOT NULL CHECK (due BETWEEN 1 AND 31),
    PRIMARY KEY (cartao_id, month)
);

-- The faturas, by the month they close in, that people were told are due. What is on one that nobody sent
-- is worked out (cartoes.py), and one that was sent is in `extratos`.
CREATE TABLE fatura_notices (
    cartao_id INTEGER NOT NULL REFERENCES cartoes (id) ON DELETE CASCADE,
    month     TEXT NOT NULL CHECK (month LIKE '____-__'),
    PRIMARY KEY (cartao_id, month)
);


-- ===== The ledger ==================================================================================

-- What the parcelas of a purchase have in common. Each parcela is a lançamento of its own, on its own
-- day, so that whatever reads `transactions` by day (figures, faturas, coming months) counts it where it
-- falls.
CREATE TABLE purchases (
    id           INTEGER PRIMARY KEY AUTOINCREMENT,
    -- How many it was divided into, whichever of them are recorded: the 10 of "2 de 10". One, when it
    -- turned out not to be in parcelas after all.
    parcelas     INTEGER NOT NULL CHECK (parcelas BETWEEN 1 AND 120),
    -- When it was made: the month and the day of the first parcela. A month without that day has the
    -- parcela on its last one, and the next go back to it: so it is kept, and not worked out.
    month        TEXT NOT NULL CHECK (month LIKE '____-__'),
    day_of_month INTEGER NOT NULL CHECK (day_of_month BETWEEN 1 AND 31),
    -- Numbers of lançamentos that were parcelas of it and are gone (it has fewer now, or one was erased
    -- for good), for what still names them to be erased with the purchase.
    former       JSON NOT NULL DEFAULT '[]'
);

-- The lançamentos. Every one has a contraparte: without it nheww asks before recording.
--
-- `kind`: a 'refund' is an estorno, money that was given back for a purchase. The amount is positive in
-- all of them, and what each does to a figure is said once, in db.py (COUNTS, SPENT, RECEIVED).
--
-- `status`: 'void' is one that a person excluded, at `excluded_at`. It can be brought back for 30 days, or
-- for as long as the conferência that asked about it can be undone, and then its row goes for good
-- (exclusion.py).
CREATE TABLE transactions (
    id              INTEGER PRIMARY KEY AUTOINCREMENT,
    kind            TEXT NOT NULL CHECK (kind IN ('expense', 'income', 'transfer', 'refund')),
    amount_cents    INTEGER NOT NULL CHECK (typeof(amount_cents) = 'integer' AND amount_cents > 0),
    currency        TEXT NOT NULL DEFAULT 'BRL'
                    CHECK (length(currency) = 3 AND currency = upper(currency)),
    -- When it happened: the day, and the same with the hour, or NULL when that is not known.
    occurred_on     DATE NOT NULL,
    occurred_at     TEXT,
    recorded_at     TIMESTAMP NOT NULL,   -- when nheww put it here, by the server's clock: nothing changes it
    description     TEXT NOT NULL,
    counterparty_id INTEGER NOT NULL REFERENCES counterparties (id),   -- who was paid, who paid, or who gave back
    method          TEXT NOT NULL DEFAULT 'unknown' CHECK (method IN (
                        'pix', 'ted', 'bank_transfer', 'credit_card', 'debit_card', 'cash',
                        'boleto', 'direct_debit', 'voucher', 'other', 'unknown')),
    -- Of an expense or an estorno by credit card: which one, when it is known. Of a transfer: the cartão
    -- whose fatura it paid.
    cartao_id       INTEGER REFERENCES cartoes (id),
    -- The conta the money left (expense, transfer) or reached (income, refund), and the one a transfer reached:
    -- NULL when nobody knows. `filled`: nheww put it there, nobody said it (moved.py has the rule).
    conta_id        INTEGER REFERENCES contas (id),
    conta_filled    INTEGER NOT NULL DEFAULT 0 CHECK (conta_filled IN (0, 1)),
    to_conta_id     INTEGER REFERENCES contas (id),
    to_conta_filled INTEGER NOT NULL DEFAULT 0 CHECK (to_conta_filled IN (0, 1)),
    user_id         INTEGER REFERENCES users (id),   -- who paid (expense) or received (income, refund)
    category_id     INTEGER REFERENCES categories (id),
    notes           TEXT,
    search          TEXT NOT NULL,   -- description, counterparty and notes, in lower case and without accents
    -- Of an estorno: the purchase it gives back, all of it or a part, when it is known.
    refund_of       INTEGER REFERENCES transactions (id) ON DELETE SET NULL CHECK (refund_of IS NULL OR kind = 'refund'),
    purchase_id     INTEGER REFERENCES purchases (id),
    parcela         INTEGER CHECK ((parcela IS NULL) = (purchase_id IS NULL)),   -- which one, from 1
    status          TEXT NOT NULL DEFAULT 'confirmed' CHECK (status IN ('confirmed', 'void')),
    excluded_at     TIMESTAMP,
    -- The number of the change (entry_changes) that excluded it: what was excluded together comes back
    -- together.
    excluded_in     INTEGER,
    thread_id       INTEGER REFERENCES threads (id),   -- where nheww recorded it; NULL: a person, in the app
    attachment_id   INTEGER REFERENCES attachments (id) ON DELETE SET NULL,   -- its receipt
    created_by      INTEGER REFERENCES users (id),     -- who told it
    updated_at      TIMESTAMP NOT NULL DEFAULT (strftime('%Y-%m-%d %H:%M:%f000', 'now')),
    CHECK (occurred_at IS NULL OR occurred_on = substr(occurred_at, 1, 10)),
    CHECK (to_conta_id IS NULL OR (kind = 'transfer' AND conta_id IS NOT to_conta_id))
);
-- The figures of any period (money.py) are read from this index alone, without the rows. Partial,
-- because what is excluded is in no figure.
CREATE INDEX transactions_report_idx
    ON transactions (occurred_on, kind, amount_cents, category_id, user_id, method)
    WHERE status = 'confirmed';
-- "Quanto foi de mercado este ano?"
CREATE INDEX transactions_category_idx ON transactions (category_id, occurred_on) WHERE status = 'confirmed';
-- "Quanto já pagamos à Ronalda?"
CREATE INDEX transactions_counterparty_idx ON transactions (counterparty_id, kind, category_id)
    WHERE status = 'confirmed';
-- Whether one is there already: the same amount around the same day.
CREATE INDEX transactions_dedupe_idx ON transactions (amount_cents, occurred_on) WHERE status = 'confirmed';
CREATE INDEX transactions_cartao_idx ON transactions (cartao_id, occurred_on) WHERE cartao_id IS NOT NULL;
CREATE INDEX transactions_conta_idx ON transactions (conta_id, occurred_on) WHERE conta_id IS NOT NULL;
CREATE INDEX transactions_to_conta_idx ON transactions (to_conta_id, occurred_on) WHERE to_conta_id IS NOT NULL;
CREATE UNIQUE INDEX transactions_purchase_idx ON transactions (purchase_id, parcela) WHERE purchase_id IS NOT NULL;
CREATE INDEX transactions_refund_idx ON transactions (refund_of) WHERE refund_of IS NOT NULL;
CREATE INDEX transactions_thread_idx ON transactions (thread_id);
CREATE INDEX transactions_attachment_idx ON transactions (attachment_id) WHERE attachment_id IS NOT NULL;

-- What happened to a lançamento, in order. The number of the latest change is what tells whether it
-- is still as somebody saw it. It goes with the lançamento. What is done to a whole purchase is one
-- change, of the purchase; `parcela` is then one that was done to a parcela which is not there any more.
CREATE TABLE entry_changes (
    id             INTEGER PRIMARY KEY AUTOINCREMENT,
    transaction_id INTEGER REFERENCES transactions (id) ON DELETE CASCADE,
    purchase_id    INTEGER REFERENCES purchases (id) ON DELETE CASCADE,
    parcela        INTEGER,
    -- 'conferido': an extrato has it too. It may have given it its conta, its amount and its day. When the
    -- conferência is undone: 'desfeito', that was taken back; 'mantido', it was not (`stayed` says why).
    done           TEXT NOT NULL CHECK (done IN (
                       'registrado', 'atualizado', 'excluído', 'restaurado', 'conferido', 'desfeito', 'mantido')),
    user_id        INTEGER REFERENCES users (id),     -- who did it, or asked nheww to; NULL = not known, or nobody
    thread_id      INTEGER REFERENCES threads (id),   -- where nheww did it; NULL = the person, in the app
    conferencia_id INTEGER REFERENCES conferencias (id),   -- or a conferência did it
    fields         JSON NOT NULL DEFAULT '[]',        -- [{"field": "amount", "before": "45.00", "after": "54.00"}]
    -- Of what a conferência did, the rows it wrote, as they are in their tables, by which it is undone (undoing.py):
    -- [{"table", "id", "before": {column: value}, "after"}], only what changed; `before` is null of a row that is new.
    -- NULL: it is no such change, or it was undone.
    touched        JSON,
    at             TIMESTAMP NOT NULL,
    notified       INTEGER NOT NULL DEFAULT 0,
    CHECK ((transaction_id IS NULL) <> (purchase_id IS NULL))
);
CREATE INDEX entry_changes_transaction_idx ON entry_changes (transaction_id, id);
CREATE INDEX entry_changes_purchase_idx ON entry_changes (purchase_id, id) WHERE purchase_id IS NOT NULL;
CREATE INDEX entry_changes_notified_idx ON entry_changes (id) WHERE notified = 0;
CREATE INDEX entry_changes_conferencia_idx ON entry_changes (conferencia_id) WHERE conferencia_id IS NOT NULL;

-- What somebody told and nheww cannot record yet, because a detail is missing; and a movimento that nobody
-- told, or that may be several things, of which people have to say what it is. It is no lançamento: it is in no
-- total and in nothing that reads `transactions`. It waits for as long as it takes, and ends as a lançamento or
-- discarded.
CREATE TABLE pending_entries (
    id             INTEGER PRIMARY KEY AUTOINCREMENT,
    -- Its line: an item of the conversa, which stays where it is and shows what became of it. One that an
    -- extrato told has none, and is on the page of the conferência.
    message_id     INTEGER UNIQUE REFERENCES messages (id),
    thread_id      INTEGER REFERENCES threads (id),
    -- Of one that an extrato told: the movimento, why a person has to say what it is (conferencias.Why), and the
    -- lançamentos it may be, by number.
    movimento_id   INTEGER UNIQUE REFERENCES movimentos (id) ON DELETE CASCADE,
    why            TEXT,
    may_be         JSON NOT NULL DEFAULT '[]',
    -- In which round its conferência first asked it, from 1: what an extrato that joins brings is asked after what was asked
    -- before. NULL: not yet.
    round          INTEGER,
    not_these      JSON NOT NULL DEFAULT '[]',   -- the lançamentos that a person said it is not
    -- A later extrato has the same movimento, and people are asked there. If that one is undone they are asked here again.
    asked_by       INTEGER REFERENCES movimentos (id) ON DELETE SET NULL,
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
    CHECK ((status = 'open') = (settled IS NULL)),
    CHECK (movimento_id IS NOT NULL OR (message_id IS NOT NULL AND thread_id IS NOT NULL)),
    CHECK ((movimento_id IS NULL) = (why IS NULL))
);
CREATE INDEX pending_open_idx ON pending_entries (thread_id) WHERE status = 'open';
CREATE INDEX pending_transaction_idx ON pending_entries (transaction_id) WHERE transaction_id IS NOT NULL;
CREATE INDEX pending_settled_from_idx ON pending_entries (settled_from) WHERE settled_from IS NOT NULL;

-- The only relation the model's queries are told about: the lançamentos that count, with names in the
-- place of numbers and the amount in reais. LEFT joins, so that one without a person or a categoria is
-- there too. What a query sees is a copy with more columns (Database.query_readonly).
CREATE VIEW ledger AS
SELECT t.id,
       t.kind,
       t.amount_cents / 100.0 AS amount,
       t.currency,
       t.occurred_on,
       substr(t.occurred_at, 12, 5) AS time,
       t.description,
       p.name AS counterparty,
       t.method,
       k.name AS card,
       CASE WHEN t.kind IN ('expense', 'transfer') THEN a.name END AS left_account,
       CASE t.kind WHEN 'transfer' THEN b.name WHEN 'expense' THEN NULL ELSE a.name END AS reached_account,
       t.conta_id IS NULL AND t.method NOT IN ('cash', 'voucher')
           AND (t.method <> 'credit_card' OR t.kind NOT IN ('expense', 'refund')) AS no_account,
       u.name AS person,
       c.name AS category,
       CASE WHEN q.parcelas > 1 THEN q.parcelas END AS installments,
       CASE WHEN q.parcelas > 1 THEN t.parcela END AS installment,
       t.purchase_id AS purchase,
       t.notes,
       t.search,
       t.recorded_at
FROM transactions t
LEFT JOIN users u ON u.id = t.user_id
LEFT JOIN categories c ON c.id = t.category_id
LEFT JOIN counterparties p ON p.id = t.counterparty_id
LEFT JOIN purchases q ON q.id = t.purchase_id
LEFT JOIN cartoes k ON k.id = t.cartao_id
LEFT JOIN contas a ON a.id = t.conta_id
LEFT JOIN contas b ON b.id = t.to_conta_id
WHERE t.status = 'confirmed';


-- ===== Fixos =======================================================================================

-- What the casa pays or receives every month.
CREATE TABLE fixos (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    kind       TEXT NOT NULL CHECK (kind IN ('expense', 'income')),
    first      TEXT NOT NULL CHECK (first LIKE '____-__'),
    -- The last month of one that ended; NULL while it goes on. Before `first`: it never gave any.
    last       TEXT CHECK (last LIKE '____-__'),
    created_by INTEGER REFERENCES users (id),
    created_at TIMESTAMP NOT NULL
);

-- What a fixo is, from a month on, until the next of these begins. A change adds one, so that the months
-- before it stay as they were.
CREATE TABLE fixo_terms (
    fixo_id         INTEGER NOT NULL REFERENCES fixos (id) ON DELETE CASCADE,
    month           TEXT NOT NULL CHECK (month LIKE '____-__'),
    name            TEXT NOT NULL,       -- as the casa calls it: "Aluguel"
    counterparty_id INTEGER NOT NULL REFERENCES counterparties (id),
    category_id     INTEGER REFERENCES categories (id),
    -- As it was said. A month without that day has it on its last one.
    day             INTEGER NOT NULL CHECK (day BETWEEN 1 AND 31),
    amount_cents    INTEGER NOT NULL CHECK (amount_cents > 0),
    -- The amount is another one every month: this is what it is about, until one was paid.
    varies          INTEGER NOT NULL DEFAULT 0 CHECK (varies IN (0, 1)),
    -- Of one that varies: the month from which somebody said what it is about. What was paid since then is
    -- a better estimate, also after its day, name or categoria changed. NULL: the month of the row.
    said_in         TEXT CHECK (said_in LIKE '____-__'),
    PRIMARY KEY (fixo_id, month)
);
CREATE INDEX fixo_terms_counterparty_idx ON fixo_terms (counterparty_id);
CREATE INDEX fixo_terms_category_idx ON fixo_terms (category_id);

-- What a fixo gives in one month. It is no lançamento and in no total. Most have no row: previstos.py
-- works them out for any month, and one gets its row when something happens to it.
--
-- One is settled while its lançamento counts, or once somebody said that it did not happen that month
-- (`dismissed`). So the previsto of a lançamento that was excluded waits again, and one that is brought
-- back settles it again, with nothing to keep in step.
CREATE TABLE previstos (
    fixo_id        INTEGER NOT NULL REFERENCES fixos (id) ON DELETE CASCADE,
    month          TEXT NOT NULL CHECK (month LIKE '____-__'),
    transaction_id INTEGER REFERENCES transactions (id) ON DELETE SET NULL,
    dismissed      INTEGER NOT NULL DEFAULT 0 CHECK (dismissed IN (0, 1)),
    settled_by     INTEGER REFERENCES users (id),   -- who confirmed or dismissed it last
    -- Its line in the conversa, until it is the line of its lançamento.
    message_id     INTEGER UNIQUE REFERENCES messages (id),
    shown          INTEGER NOT NULL DEFAULT 0,      -- it was put in the conversa, which is done once
    notified       INTEGER NOT NULL DEFAULT 0,      -- people were told that it is due, likewise
    PRIMARY KEY (fixo_id, month),
    CHECK (NOT dismissed OR transaction_id IS NULL)
);
CREATE INDEX previstos_transaction_idx ON previstos (transaction_id) WHERE transaction_id IS NOT NULL;

-- nheww was asked for a fixo, or for a change to one, and put the button for it in the conversa: an
-- item with a text, like any other. The row is there for as long as the button is.
CREATE TABLE fixo_offers (
    message_id INTEGER PRIMARY KEY REFERENCES messages (id),
    what       TEXT NOT NULL CHECK (what IN ('create', 'change', 'end')),
    fixo_id    INTEGER REFERENCES fixos (id) ON DELETE CASCADE,
    month      TEXT NOT NULL CHECK (month LIKE '____-__'),  -- from which on
    terms      JSON,                                        -- how it is to be; NULL to end it
    CHECK ((what = 'create') = (fixo_id IS NULL)),
    CHECK ((what = 'end') = (terms IS NULL))
);


-- ===== Cotas =======================================================================================

-- A cota is the most the casa means to spend in a month on one or more categorias.
CREATE TABLE cotas (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    revision   INTEGER NOT NULL DEFAULT 1,
    changed_by INTEGER REFERENCES users (id)
);

-- How a cota is from a month on, until the next one of its rows: so a change says nothing of the months
-- before it.
CREATE TABLE cota_terms (
    cota_id     INTEGER NOT NULL REFERENCES cotas (id) ON DELETE CASCADE,
    month       TEXT NOT NULL CHECK (month LIKE '____-__'),
    limit_cents INTEGER CHECK (limit_cents > 0),   -- NULL: it ended, and is there only in the months before
    PRIMARY KEY (cota_id, month)
);

-- The categorias of a cota, from the same month on.
CREATE TABLE cota_categories (
    cota_id     INTEGER NOT NULL,
    month       TEXT NOT NULL,
    category_id INTEGER NOT NULL REFERENCES categories (id),
    PRIMARY KEY (cota_id, month, category_id),
    FOREIGN KEY (cota_id, month) REFERENCES cota_terms (cota_id, month) ON DELETE CASCADE
);
CREATE INDEX cota_categories_idx ON cota_categories (category_id);

-- That a cota reached 80% or 100% in a month. 'due': people are to be told. 'told': they were, and are not
-- again in that month, whatever happens. 'seen': a person's own change of the cotas did it, before their
-- eyes, and nobody is told. The first and the last go when the cota is below it again.
CREATE TABLE cota_alerts (
    cota_id   INTEGER NOT NULL REFERENCES cotas (id) ON DELETE CASCADE,
    month     TEXT NOT NULL,
    threshold INTEGER NOT NULL CHECK (threshold IN (80, 100)),
    state     TEXT NOT NULL CHECK (state IN ('due', 'told', 'seen')),
    PRIMARY KEY (cota_id, month, threshold)
);


-- ===== Metas =======================================================================================

-- What the casa saves for.
CREATE TABLE metas (
    id           INTEGER PRIMARY KEY AUTOINCREMENT,
    name         TEXT NOT NULL,
    slug         TEXT NOT NULL,
    amount_cents INTEGER NOT NULL CHECK (amount_cents > 0),
    until        DATE,                            -- the day it is for, if they said one
    revision     INTEGER NOT NULL DEFAULT 1,
    changed_by   INTEGER REFERENCES users (id),
    -- The item of the conversa that says that the amount was reached, which is said once.
    announced_in INTEGER REFERENCES messages (id),
    -- When a person removed it. The row stays, because what was put in it counts in the months it happened.
    removed_at   TIMESTAMP
);
CREATE UNIQUE INDEX metas_slug_idx ON metas (slug) WHERE removed_at IS NULL;

-- Money put into a meta (above zero) or taken out of it (below). It is no lançamento, and is in no list
-- or total of them. What a meta has is the sum of its rows that are not excluded, and is never kept.
CREATE TABLE savings (
    id           INTEGER PRIMARY KEY AUTOINCREMENT,
    meta_id      INTEGER NOT NULL REFERENCES metas (id),
    amount_cents INTEGER NOT NULL CHECK (typeof(amount_cents) = 'integer' AND amount_cents <> 0),
    occurred_on  DATE NOT NULL,                   -- these three as in transactions
    occurred_at  TEXT,
    recorded_at  TIMESTAMP NOT NULL,
    user_id      INTEGER NOT NULL REFERENCES users (id),   -- who put it in, or took it out
    created_by   INTEGER NOT NULL REFERENCES users (id),   -- who told of it
    closing      INTEGER NOT NULL DEFAULT 0 CHECK (closing IN (0, 1)),   -- the meta was removed: all it had
    told_in      INTEGER REFERENCES messages (id),         -- the message nheww read it in
    form_key     TEXT,                            -- of the form it was sent with, as messages.device_key
    message_id   INTEGER UNIQUE REFERENCES messages (id),  -- its line in the conversa
    excluded_at  TIMESTAMP,
    CHECK (occurred_at IS NULL OR occurred_on = substr(occurred_at, 1, 10))
);
CREATE INDEX savings_meta_idx ON savings (meta_id, occurred_on);
CREATE INDEX savings_day_idx ON savings (occurred_on) WHERE excluded_at IS NULL;
CREATE UNIQUE INDEX savings_form_idx ON savings (created_by, form_key) WHERE form_key IS NOT NULL;

-- Everything done to one, as entry_changes has it of a lançamento.
CREATE TABLE saving_changes (
    id        INTEGER PRIMARY KEY AUTOINCREMENT,
    saving_id INTEGER NOT NULL REFERENCES savings (id) ON DELETE CASCADE,
    done      TEXT NOT NULL CHECK (done IN ('registrado', 'atualizado', 'excluído', 'restaurado')),
    user_id   INTEGER REFERENCES users (id),
    thread_id INTEGER REFERENCES threads (id),    -- NULL: by hand, in the app
    fields    JSON NOT NULL,                      -- of a correction: [{"field", "before", "after"}]
    at        TIMESTAMP NOT NULL,
    notified  INTEGER NOT NULL DEFAULT 0
);
CREATE INDEX saving_changes_idx ON saving_changes (saving_id);
CREATE INDEX saving_changes_told_idx ON saving_changes (notified) WHERE notified = 0;


-- ===== Conferências ================================================================================

-- The casa's extratos are compared with the ledger, all that arrive before it ended, whoever sent them. `step`:
--   collecting  its extratos are read, and it waits for "Pode conferir" or for ten minutes without another file
--   comparing   nheww is at it
--   asking      what was clear is done, and the rest waits for people (pending_entries, readings, extratos.held)
--   finished    nothing waits, or a person ended it with what did
-- It is worked on apart from the messages, and goes on from its step after a stop. An extrato that joins one that asks takes
-- it back to comparing.
CREATE TABLE conferencias (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    message_id INTEGER NOT NULL UNIQUE REFERENCES messages (id),   -- its item in the conversa
    step       TEXT NOT NULL DEFAULT 'collecting' CHECK (step IN (
                   'collecting', 'comparing', 'asking', 'finished')),
    ended_by   INTEGER REFERENCES users (id),  -- of a finished one: NULL, nothing was left, or nobody answered
    -- The last extrato, the last answer, or when people were last asked: three days after it a conferência that asks
    -- ends by itself. While it collects, only the last file: ten minutes after it nheww begins.
    active_at  TIMESTAMP NOT NULL,
    asked_at   TIMESTAMP,                      -- when it first had something to ask
    ended_at   TIMESTAMP,
    told       INTEGER NOT NULL DEFAULT 0,     -- what phones were notified of: 1, that it asks; 2, that it is over
    reminded   INTEGER NOT NULL DEFAULT 0,     -- on the morning after
    -- Somebody undid it (undoing.py). It is finished then, its movimentos are nothing, and it is as if it had never been.
    undone_by  INTEGER REFERENCES users (id),
    undone_at  TIMESTAMP,
    CHECK (undone_at IS NULL OR step = 'finished')
);
-- The casa has one at a time.
CREATE UNIQUE INDEX conferencias_unfinished_idx ON conferencias ((1)) WHERE step <> 'finished';

-- An extrato that arrived, of one conta, or the fatura of one cartão. The file goes after its months, or with its message;
-- this stays. On both, what is below zero lowers what the casa has: a purchase on a cartão, and the total of its fatura.
CREATE TABLE extratos (
    id             INTEGER PRIMARY KEY AUTOINCREMENT,
    conferencia_id INTEGER NOT NULL REFERENCES conferencias (id) ON DELETE CASCADE,
    attachment_id  INTEGER REFERENCES attachments (id) ON DELETE SET NULL,
    conta_id       INTEGER REFERENCES contas (id),
    -- Of a fatura: its cartão, the month that cartoes.py calls it by, the day it closed, when the file says it, the day it is due,
    -- and whether it was still open when the file was made. The closed one of a month counts, and no open one before it
    -- (faturas.py).
    cartao_id      INTEGER REFERENCES cartoes (id),
    month          TEXT CHECK (month LIKE '____-__'),
    closes         DATE,
    due            DATE,
    is_open        INTEGER NOT NULL DEFAULT 0 CHECK (is_open IN (0, 1)),
    first_day      DATE NOT NULL,
    last_day       DATE NOT NULL,
    -- The balances, in cents: NULL when the file does not say. `opening_cents` may be what the extrato
    -- before it closed with. Whether the sum is right is worked out (conferencias.py).
    opening_cents  INTEGER,
    closing_cents  INTEGER,
    unread         INTEGER NOT NULL DEFAULT 0,  -- rows of an OFX with no day or amount that could be read
    -- What else was not read, as the page says it: [{"says", "lines"}] (reading.py).
    missed         JSON NOT NULL DEFAULT '[]',
    -- The last day that it has whole: the one on which the file was made is not. Before `first_day`: none is.
    whole_until    DATE NOT NULL,
    held           INTEGER NOT NULL DEFAULT 0,  -- its sum is wrong and nobody said to go on: nothing of it is compared
    compared       INTEGER NOT NULL DEFAULT 0,  -- nheww went through all of it: until then a person can take it out
    CHECK ((conta_id IS NULL) <> (cartao_id IS NULL)),
    CHECK ((cartao_id IS NULL) = (month IS NULL))
);
CREATE INDEX extratos_conferencia_idx ON extratos (conferencia_id);
CREATE INDEX extratos_conta_idx ON extratos (conta_id, last_day);
CREATE INDEX extratos_cartao_idx ON extratos (cartao_id, month) WHERE cartao_id IS NOT NULL;
CREATE INDEX extratos_attachment_idx ON extratos (attachment_id) WHERE attachment_id IS NOT NULL;

-- What the bank says happened, as it says it. Nothing changes what a row says, and it is kept for good. It is no
-- lançamento, and in no figure.
CREATE TABLE movimentos (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    extrato_id  INTEGER NOT NULL REFERENCES extratos (id) ON DELETE CASCADE,
    occurred_on DATE NOT NULL,      -- the day the bank entered it
    cents       INTEGER NOT NULL CHECK (typeof(cents) = 'integer' AND cents <> 0),   -- below 0: it went out
    text        TEXT NOT NULL,      -- the bank's words, without what is of nobody else's business (extrato.masked, recognising.hidden)
    -- And without what is another one each time (bankwords.called), '' when they name nobody. What the lançamentos with
    -- the same one were tells who that is and what it is for: nothing else has to be kept with a contraparte.
    called      TEXT NOT NULL,
    bank_key    TEXT,               -- the bank's own name for it, which it may repeat or give to another
    -- On a fatura: the last four digits of the card it was made with, and which parcela it is, of how many.
    digits      TEXT,
    parcela     INTEGER,
    parcelas    INTEGER CHECK ((parcelas IS NULL) = (parcela IS NULL)),
    -- What was written with the extrato said to leave it out: from the start it is a movimento that people took out
    -- (conciliacoes, of no lançamento), and it is in the sum.
    left_out    INTEGER NOT NULL DEFAULT 0,
    -- The movimento of another extrato of this conferência that this one is as well (Conferencias._count). That one is
    -- compared, asked about and shown, and this one is not.
    same_as     INTEGER REFERENCES movimentos (id) ON DELETE SET NULL
);
CREATE INDEX movimentos_same_idx ON movimentos (same_as) WHERE same_as IS NOT NULL;
CREATE INDEX movimentos_extrato_idx ON movimentos (extrato_id, occurred_on);
CREATE INDEX movimentos_called_idx ON movimentos (called) WHERE called <> '';

-- Which lançamento a movimento is. A movimento is one at most. A lançamento may be several: a transferência
-- leaves one conta and reaches another, two extratos may both have a day, and the yields of a month are one. While the lançamento is excluded, and after
-- it was erased (NULL), the movimento is none, and no other is made for it: a person took it out.
CREATE TABLE conciliacoes (
    movimento_id   INTEGER PRIMARY KEY REFERENCES movimentos (id) ON DELETE CASCADE,
    transaction_id INTEGER REFERENCES transactions (id) ON DELETE SET NULL,
    -- Who said so. Only what the program found by amount and day may be of another contraparte than the bank's.
    said_by        TEXT NOT NULL CHECK (said_by IN ('program', 'model', 'person')),
    -- What was done to the lançamento then: it was recorded, or this put it right. NULL: nothing, an earlier extrato had it.
    change_id      INTEGER REFERENCES entry_changes (id) ON DELETE SET NULL,
    -- The movimento of another extrato that this one is as well, when what it is was found there.
    by_twin        INTEGER REFERENCES movimentos (id) ON DELETE CASCADE,
    -- One of the yields of a month, which its lançamento adds up (yields.py). With no lançamento a person took that out.
    adds_up        INTEGER NOT NULL DEFAULT 0 CHECK (adds_up IN (0, 1)),
    -- Or it is money that people told for a meta, and then it is no lançamento. While that is excluded, or erased, it is as one that is.
    saving_id      INTEGER REFERENCES savings (id) ON DELETE SET NULL CHECK (saving_id IS NULL OR transaction_id IS NULL)
);
CREATE INDEX conciliacoes_transaction_idx ON conciliacoes (transaction_id);
CREATE INDEX conciliacoes_saving_idx ON conciliacoes (saving_id) WHERE saving_id IS NOT NULL;

-- A parcela that was expected on a closed fatura and is not on it, which people are asked about (inparcelas.py). It is asked for as long as nothing on a
-- fatura is that parcela, and once for each fatura without it.
CREATE TABLE not_come (
    id             INTEGER PRIMARY KEY AUTOINCREMENT,
    extrato_id     INTEGER NOT NULL REFERENCES extratos (id) ON DELETE CASCADE,
    transaction_id INTEGER NOT NULL REFERENCES transactions (id) ON DELETE CASCADE,   -- the parcela
    round          INTEGER,   -- as in pending_entries
    -- What was said of it before the last question: it was paid before, and that goes for this one alone or for all that are left.
    ahead          TEXT CHECK (ahead IN ('asked', 'one', 'rest')),
    said           TEXT CHECK (said IN ('later', 'ahead', 'cancelled')),   -- NULL: it waits for an answer
    said_by        INTEGER REFERENCES users (id),
    UNIQUE (extrato_id, transaction_id)
);

-- The lançamentos that people told and the extratos of a conferência should have and have not, under "Não estão no extrato" (absent.py). Of one that is over, what
-- nobody answered stays registered, and no later conferência lists it for the same conta.
CREATE TABLE absent (
    id             INTEGER PRIMARY KEY AUTOINCREMENT,
    conferencia_id INTEGER NOT NULL REFERENCES conferencias (id) ON DELETE CASCADE,
    transaction_id INTEGER NOT NULL REFERENCES transactions (id) ON DELETE CASCADE,
    contas         JSON NOT NULL,   -- the ones it could be of when it was listed; below zero, a cartão
    said           TEXT CHECK (said IN ('kept', 'excluded', 'moved')),   -- NULL: nobody answered
    said_by        INTEGER REFERENCES users (id),
    UNIQUE (conferencia_id, transaction_id)
);
CREATE INDEX absent_transaction_idx ON absent (transaction_id);

-- The lançamentos that stayed when a conferência was undone, by number, and why: a person had corrected it
-- since ('changed'), or another conferência has it too ('elsewhere').
CREATE TABLE stayed (
    conferencia_id INTEGER NOT NULL REFERENCES conferencias (id) ON DELETE CASCADE,
    transaction_id INTEGER NOT NULL REFERENCES transactions (id) ON DELETE CASCADE,
    why            TEXT NOT NULL CHECK (why IN ('changed', 'elsewhere')),
    PRIMARY KEY (conferencia_id, transaction_id)
);

-- An extrato that is being read, or that waits for a person to say what or whose it is. Then it goes into
-- `extratos`, and this row goes with its lines. It is worked on apart from the messages, and goes on after a stop. An OFX may
-- have the extratos of several contas, each with a row.
CREATE TABLE readings (
    id             INTEGER PRIMARY KEY AUTOINCREMENT,
    attachment_id  INTEGER NOT NULL REFERENCES attachments (id) ON DELETE CASCADE,
    conferencia_id INTEGER NOT NULL REFERENCES conferencias (id) ON DELETE CASCADE,
    sure           INTEGER NOT NULL,            -- 0: a person is asked whether it is an extrato
    conta_id       INTEGER REFERENCES contas (id),
    cartao_id      INTEGER REFERENCES cartoes (id),   -- of a fatura (`proposed.of` says that it is one)
    -- While there is neither: the ones it may be of, which a person is asked. []: it is of none that is registered, and people are
    -- offered the form of a new one, with what the file says (`proposed`, recognising.Proposed). Nothing but that form gets it.
    may_be         JSON NOT NULL DEFAULT '[]',
    proposed       JSON NOT NULL,
    called         TEXT NOT NULL DEFAULT '',    -- the bank, and the last digits of its number, as far as the file says them
    leave_out      TEXT NOT NULL DEFAULT '',    -- what was written with it, when that says to leave something out
    -- 1, or 2: the sum was wrong once, and all of it is read again. `before` is what the first time came to.
    time           INTEGER NOT NULL DEFAULT 1,
    before         JSON,
    asked          JSON NOT NULL DEFAULT '[]',  -- the sheets whose columns the model was asked about
    said           JSON NOT NULL DEFAULT '[]',  -- balances and days that its lines say of the whole (linereading.Said)
    missed         JSON NOT NULL DEFAULT '[]',  -- as in extratos
    extrato        JSON,                        -- once all is read (extrato.Extrato)
    left_out       JSON                         -- which of its movimentos, counted from 0; NULL: not looked at yet
);
CREATE INDEX readings_conferencia_idx ON readings (conferencia_id);
CREATE INDEX readings_attachment_idx ON readings (attachment_id);

-- Its lines, without what is of nobody else's business (recognising.hidden). Each belongs to one movimento, or is accounted for
-- in another way, once.
CREATE TABLE reading_lines (
    reading_id    INTEGER NOT NULL REFERENCES readings (id) ON DELETE CASCADE,
    line          INTEGER NOT NULL,     -- from 1
    place         JSON NOT NULL,        -- as in document_lines
    text          TEXT NOT NULL,
    width         INTEGER,              -- of a row: how many cells the heading over it has
    cells         JSON,                 -- and its own
    outcome       TEXT CHECK (outcome IN ('movimento', 'nothing', 'lost')),   -- NULL: still to be read
    -- The first line of the movimento, which has the rest of it.
    of            INTEGER,
    occurred_on   DATE,
    cents         INTEGER,
    called        TEXT,
    bank_key      TEXT,
    PRIMARY KEY (reading_id, line)
) WITHOUT ROWID;


-- ===== What a new casa starts with =================================================================

INSERT INTO categories (name, slug, description)
SELECT name, normalize(name), description FROM (
    SELECT 1 AS place, 'Mercado' AS name, 'Supermercado, feira, padaria, açougue, produtos de limpeza e de higiene' AS description
    UNION ALL SELECT 2, 'Restaurantes', 'Comer e beber fora: restaurante, lanchonete, bar, café, sorvete'
    UNION ALL SELECT 3, 'Delivery', 'Comida pronta pedida para entregar, pelo iFood ou direto com o restaurante'
    UNION ALL SELECT 4, 'Casa', 'Aluguel, condomínio, faxina, jardim, consertos, móveis, eletrodomésticos e utensílios'
    UNION ALL SELECT 5, 'Contas', 'Luz, água, gás, internet, telefone, impostos e tarifas do banco'
    UNION ALL SELECT 6, 'Transporte', 'Combustível, estacionamento, pedágio, ônibus, metrô, táxi, Uber, oficina e seguro do carro'
    UNION ALL SELECT 7, 'Saúde', 'Farmácia, consultas, exames, dentista, terapia e plano de saúde'
    UNION ALL SELECT 8, 'Educação', 'Escola, creche, cursos, livros e material escolar'
    UNION ALL SELECT 9, 'Diversão com a criança', 'Passeios, parques, brinquedos, festas e cinema com a criança'
    UNION ALL SELECT 10, 'Assinaturas', 'Streaming, música, aplicativos e outros serviços cobrados todo mês'
    UNION ALL SELECT 11, 'Outros', 'Só o que vocês decidirem pôr aqui'
)
ORDER BY place;
