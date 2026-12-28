-- A purchase in parcelas is one lançamento for each, on a day of its own, linked to each other (#25).

-- What the parcelas of a purchase have in common. Everything else is each one's own, so that whatever
-- reads `transactions` by day (figures, faturas, coming months) counts each parcela where it falls.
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

ALTER TABLE transactions ADD COLUMN purchase_id INTEGER REFERENCES purchases (id);
ALTER TABLE transactions ADD COLUMN parcela INTEGER CHECK ((parcela IS NULL) = (purchase_id IS NULL));  -- which one, from 1
-- The number of the change (entry_changes) that excluded it: what was excluded together comes back together.
ALTER TABLE transactions ADD COLUMN excluded_in INTEGER;
CREATE UNIQUE INDEX transactions_purchase_idx ON transactions (purchase_id, parcela) WHERE purchase_id IS NOT NULL;

-- `installments` stays, for the lançamentos there are: they were counted whole in their first month, and
-- go on being so until somebody corrects the number of parcelas. No new one has it.

-- An item that shows a lançamento of a purchase shows the whole purchase, or that parcela alone.
ALTER TABLE messages ADD COLUMN whole INTEGER NOT NULL DEFAULT 1 CHECK (whole IN (0, 1));

-- What is done to a whole purchase is one change, of the purchase. `parcela`: one that was done to a
-- parcela which is not there any more.
CREATE TABLE new_entry_changes (
    id             INTEGER PRIMARY KEY AUTOINCREMENT,
    transaction_id INTEGER REFERENCES transactions (id) ON DELETE CASCADE,
    purchase_id    INTEGER REFERENCES purchases (id) ON DELETE CASCADE,
    parcela        INTEGER,
    done           TEXT NOT NULL CHECK (done IN ('registrado', 'atualizado', 'excluído', 'restaurado')),
    user_id        INTEGER REFERENCES users (id),     -- who did it, or asked nheww to; NULL = not known
    thread_id      INTEGER REFERENCES threads (id),   -- where nheww did it; NULL = the person, in the app
    fields         JSON NOT NULL DEFAULT '[]',        -- [{"field": "amount", "before": "45.00", "after": "54.00"}]
    at             TIMESTAMP NOT NULL,
    notified       INTEGER NOT NULL DEFAULT 0,
    CHECK ((transaction_id IS NULL) <> (purchase_id IS NULL))
);
INSERT INTO new_entry_changes (id, transaction_id, done, user_id, thread_id, fields, at, notified)
SELECT id, transaction_id, done, user_id, thread_id, fields, at, notified FROM entry_changes;
DROP TABLE entry_changes;
ALTER TABLE new_entry_changes RENAME TO entry_changes;
CREATE INDEX entry_changes_transaction_idx ON entry_changes (transaction_id, id);
CREATE INDEX entry_changes_purchase_idx ON entry_changes (purchase_id, id) WHERE purchase_id IS NOT NULL;
CREATE INDEX entry_changes_notified_idx ON entry_changes (id) WHERE notified = 0;

DROP VIEW ledger;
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
