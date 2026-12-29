-- The credit cards of the casa, and which one a lançamento was paid with (#27).

CREATE TABLE cartoes (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    name       TEXT NOT NULL,
    slug       TEXT NOT NULL,
    revision   INTEGER NOT NULL DEFAULT 1,      -- higher after every change: what a form was opened on
    changed_by INTEGER REFERENCES users (id),
    -- When a person removed it. The row stays, because its lançamentos go on saying which cartão it was.
    removed_at TIMESTAMP
);
CREATE UNIQUE INDEX cartoes_slug_idx ON cartoes (slug) WHERE removed_at IS NULL;

-- Its two days, from the fatura that closes in a month on, until the next of these rows. The first one
-- stands for the months before it too. As they were said: a month without a day has it on its last one.
CREATE TABLE cartao_terms (
    cartao_id INTEGER NOT NULL REFERENCES cartoes (id) ON DELETE CASCADE,
    month     TEXT NOT NULL CHECK (month LIKE '____-__'),
    closes    INTEGER NOT NULL CHECK (closes BETWEEN 1 AND 31),
    due       INTEGER NOT NULL CHECK (due BETWEEN 1 AND 31),
    PRIMARY KEY (cartao_id, month)
);

-- The faturas, by the month they close in, that people were told are due. No fatura has a row of its own
-- anywhere: cartoes.py works them out.
CREATE TABLE fatura_notices (
    cartao_id INTEGER NOT NULL REFERENCES cartoes (id) ON DELETE CASCADE,
    month     TEXT NOT NULL CHECK (month LIKE '____-__'),
    PRIMARY KEY (cartao_id, month)
);

-- Of an expense or an estorno by credit card: which one, when it is known. Of a transfer: the cartão
-- whose fatura it paid.
ALTER TABLE transactions ADD COLUMN cartao_id INTEGER REFERENCES cartoes (id);
CREATE INDEX transactions_cartao_idx ON transactions (cartao_id, occurred_on) WHERE cartao_id IS NOT NULL;

DROP VIEW ledger;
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
LEFT JOIN cartoes k ON k.id = t.cartao_id
WHERE t.status = 'confirmed';
