-- An estorno is a lançamento of a kind of its own (#35): money that a shop or a company gave back for a
-- purchase. Its amount is positive, as in every other, and what it does to a figure is said in db.py.

-- The table is made again because SQLite cannot change a CHECK. Everything else in it is as it was.
DROP VIEW ledger;
CREATE TABLE new_transactions (
    id              INTEGER PRIMARY KEY AUTOINCREMENT,
    kind            TEXT NOT NULL CHECK (kind IN ('expense', 'income', 'transfer', 'refund')),
    amount_cents    INTEGER NOT NULL CHECK (typeof(amount_cents) = 'integer' AND amount_cents > 0),
    currency        TEXT NOT NULL DEFAULT 'BRL'
                    CHECK (length(currency) = 3 AND currency = upper(currency)),
    occurred_at     TEXT NOT NULL,   -- when it happened, household time: 'YYYY-MM-DD HH:MM:SS'
    occurred_on     DATE NOT NULL,   -- its calendar day, 'YYYY-MM-DD'
    input_at        TEXT NOT NULL,   -- when the message reporting it was sent, household time
    description     TEXT NOT NULL,
    counterparty_id INTEGER NOT NULL REFERENCES counterparties (id),   -- who was paid, who paid, or who gave back
    method          TEXT NOT NULL DEFAULT 'unknown' CHECK (method IN (
                        'pix', 'ted', 'bank_transfer', 'credit_card', 'debit_card', 'cash',
                        'boleto', 'direct_debit', 'voucher', 'other', 'unknown')),
    user_id         INTEGER REFERENCES users (id),   -- who paid (expense) or received (income, refund)
    category_id     INTEGER REFERENCES categories (id),
    installments    INTEGER CHECK (installments IS NULL OR installments >= 1),   -- see 0014
    notes           TEXT,
    status          TEXT NOT NULL DEFAULT 'confirmed' CHECK (status IN ('confirmed', 'void')),
    search          TEXT NOT NULL,   -- lowercase, accent-free description + counterparty + notes
    thread_id       INTEGER REFERENCES threads (id),
    attachment_id   INTEGER REFERENCES attachments (id) ON DELETE SET NULL,
    created_by      INTEGER REFERENCES users (id),   -- who reported it
    updated_at      TIMESTAMP NOT NULL DEFAULT (strftime('%Y-%m-%d %H:%M:%f000', 'now')),
    excluded_at     TIMESTAMP,       -- when a person excluded it (0006)
    purchase_id     INTEGER REFERENCES purchases (id),
    parcela         INTEGER CHECK ((parcela IS NULL) = (purchase_id IS NULL)),   -- which one, from 1
    excluded_in     INTEGER,         -- the number of the change that excluded it (0014)
    -- The day is the day of the moment, in the same household time.
    CHECK (occurred_on = substr(occurred_at, 1, 10))
);
INSERT INTO new_transactions (
    id, kind, amount_cents, currency, occurred_at, occurred_on, input_at, description, counterparty_id, method,
    user_id, category_id, installments, notes, status, search, thread_id, attachment_id, created_by, updated_at,
    excluded_at, purchase_id, parcela, excluded_in
)
SELECT
    id, kind, amount_cents, currency, occurred_at, occurred_on, input_at, description, counterparty_id, method,
    user_id, category_id, installments, notes, status, search, thread_id, attachment_id, created_by, updated_at,
    excluded_at, purchase_id, parcela, excluded_in
FROM transactions;
-- The number of a lançamento that was erased for good is not given again.
DELETE FROM sqlite_sequence WHERE name = 'new_transactions';
INSERT INTO sqlite_sequence (name, seq) SELECT 'new_transactions', seq FROM sqlite_sequence WHERE name = 'transactions';
DROP TABLE transactions;
ALTER TABLE new_transactions RENAME TO transactions;

CREATE INDEX transactions_report_idx
    ON transactions (occurred_on, kind, amount_cents, category_id, user_id, method)
    WHERE status = 'confirmed';
CREATE INDEX transactions_category_idx ON transactions (category_id, occurred_on) WHERE status = 'confirmed';
CREATE INDEX transactions_dedupe_idx ON transactions (amount_cents, occurred_on) WHERE status = 'confirmed';
CREATE INDEX transactions_thread_idx ON transactions (thread_id);
CREATE INDEX transactions_counterparty_idx ON transactions (counterparty_id, kind, category_id)
    WHERE status = 'confirmed';
CREATE UNIQUE INDEX transactions_purchase_idx ON transactions (purchase_id, parcela) WHERE purchase_id IS NOT NULL;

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
       CASE WHEN q.id IS NULL THEN t.installments WHEN q.parcelas > 1 THEN q.parcelas END AS installments,
       CASE WHEN q.parcelas > 1 THEN t.parcela END AS installment,
       t.purchase_id AS purchase,
       t.notes,
       t.search,
       t.input_at
FROM transactions t
LEFT JOIN users u ON u.id = t.user_id
LEFT JOIN categories c ON c.id = t.category_id
LEFT JOIN counterparties p ON p.id = t.counterparty_id
LEFT JOIN purchases q ON q.id = t.purchase_id
WHERE t.status = 'confirmed';
