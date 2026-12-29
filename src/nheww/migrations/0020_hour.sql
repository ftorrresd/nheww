-- A lançamento always has its day, and has an hour only when it is known (#47). `occurred_at` is NULL when it is
-- not. In the ledger that the model queries it is `time`, the hour alone.

-- The hours there are stay, except those of the lines of a document, which had the hour of the message the
-- document came with. Those lines are:
-- - the ones document_lines knows, of a document that was read in parts, with all the parcelas each made;
-- - of a shorter one, the lançamentos that one file made and that have the very same hour, to the second.
-- An hour that a person corrected is theirs, and stays. No day changes.
DROP VIEW ledger;
CREATE TABLE new_transactions (
    id              INTEGER PRIMARY KEY AUTOINCREMENT,
    kind            TEXT NOT NULL CHECK (kind IN ('expense', 'income', 'transfer', 'refund')),
    amount_cents    INTEGER NOT NULL CHECK (typeof(amount_cents) = 'integer' AND amount_cents > 0),
    currency        TEXT NOT NULL DEFAULT 'BRL'
                    CHECK (length(currency) = 3 AND currency = upper(currency)),
    occurred_at     TEXT,            -- the same with the hour, 'YYYY-MM-DD HH:MM:SS'; NULL when that is not known
    occurred_on     DATE NOT NULL,   -- the day it happened, household time: 'YYYY-MM-DD'
    recorded_at     TIMESTAMP NOT NULL,   -- when nheww put it here, by the server's clock: nothing changes it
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
    CHECK (occurred_at IS NULL OR occurred_on = substr(occurred_at, 1, 10))
);
-- Each of these is found once, and not again for every lançamento.
WITH lines (id) AS (   -- made from the lines of a document read in parts
    SELECT transaction_id FROM document_lines WHERE outcome = 'recorded'
    UNION
    SELECT other.id
    FROM document_lines l
    JOIN transactions made ON made.id = l.transaction_id
    JOIN transactions other ON other.purchase_id = made.purchase_id AND other.attachment_id = l.attachment_id
    WHERE l.outcome = 'recorded'
), alike (attachment_id, hour) AS (   -- an hour that different lançamentos of one file share
    SELECT attachment_id, substr(occurred_at, 12) FROM transactions WHERE attachment_id IS NOT NULL
    GROUP BY 1, 2 HAVING count(DISTINCT COALESCE(-purchase_id, id)) > 1
), changed (transaction_id, purchase_id, parcela) AS (
    SELECT h.transaction_id, h.purchase_id, h.parcela FROM entry_changes h, json_each(h.fields) f
    WHERE f.value ->> 'field' = 'time'
), corrected (id) AS (   -- a person said the hour
    SELECT transaction_id FROM changed WHERE transaction_id IS NOT NULL
    UNION
    SELECT o.id FROM changed c JOIN transactions o
    ON o.purchase_id = c.purchase_id AND o.parcela = COALESCE(c.parcela, o.parcela)
)
INSERT INTO new_transactions (
    id, kind, amount_cents, currency, occurred_at, occurred_on, recorded_at, description, counterparty_id, method,
    user_id, category_id, installments, notes, status, search, thread_id, attachment_id, created_by, updated_at,
    excluded_at, purchase_id, parcela, excluded_in
)
SELECT
    id, kind, amount_cents, currency,
    CASE WHEN (id IN (SELECT id FROM lines)
               OR (attachment_id, substr(occurred_at, 12)) IN (SELECT attachment_id, hour FROM alike))
              AND id NOT IN (SELECT id FROM corrected)
         THEN NULL ELSE occurred_at END,
    occurred_on, recorded_at, description, counterparty_id, method,
    user_id, category_id, installments, notes, status, search, thread_id, attachment_id, created_by, updated_at,
    excluded_at, purchase_id, parcela, excluded_in
FROM transactions t;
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
       substr(t.occurred_at, 12, 5) AS time,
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
       t.recorded_at
FROM transactions t
LEFT JOIN users u ON u.id = t.user_id
LEFT JOIN categories c ON c.id = t.category_id
LEFT JOIN counterparties p ON p.id = t.counterparty_id
LEFT JOIN purchases q ON q.id = t.purchase_id
WHERE t.status = 'confirmed';
