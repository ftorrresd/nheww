-- What the casa pays or receives every month, and what each month was expected of it (#26).

-- Months are text ("2026-12"), which compares as they follow each other.
CREATE TABLE fixos (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    kind       TEXT NOT NULL CHECK (kind IN ('expense', 'income')),
    first      TEXT NOT NULL CHECK (first LIKE '____-__'),
    -- The last month of one that ended; NULL while it goes on. Before `first`: it never gave any.
    last       TEXT CHECK (last LIKE '____-__'),
    created_by INTEGER REFERENCES users (id),
    created_at TIMESTAMP NOT NULL
);

-- What it is, from a month on, until the next of these begins. A change adds one, so that the months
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
