-- The categorias of a lançamento, of a fixo and of what waits are an ordered list (#92). What had one has a list of that one,
-- and what had none an empty list.
--
-- The columns that had the one go, so that nothing can read or write what is no longer true.


-- ===== The ledger ==================================================================================

-- What a lançamento was for. Its whole amount counts in each, so nothing that adds up the ledger goes through here but
-- the figure of a categoria. An expense or a refund has one at least: store.py sees to it, wherever one is written.
CREATE TABLE transaction_categories (
    transaction_id INTEGER NOT NULL REFERENCES transactions (id) ON DELETE CASCADE,
    place          INTEGER NOT NULL,   -- the order they are shown in, from 1. One that was taken away leaves a gap
    category_id    INTEGER NOT NULL REFERENCES categories (id),
    PRIMARY KEY (transaction_id, place)
) WITHOUT ROWID;
INSERT INTO transaction_categories (transaction_id, place, category_id)
SELECT id, 1, category_id FROM transactions WHERE category_id IS NOT NULL ORDER BY id;
-- The lançamentos of a categoria, and none has it twice.
CREATE UNIQUE INDEX transaction_categories_idx ON transaction_categories (category_id, transaction_id);

DROP VIEW ledger;
DROP INDEX transactions_report_idx;
DROP INDEX transactions_category_idx;
DROP INDEX transactions_counterparty_idx;
ALTER TABLE transactions DROP COLUMN category_id;

-- As they were, without the categoria: the figures of any period but those of the categorias, from the index alone; and
-- "Quanto já pagamos à Ronalda?"
CREATE INDEX transactions_report_idx
    ON transactions (occurred_on, kind, amount_cents, user_id, method)
    WHERE status = 'confirmed';
CREATE INDEX transactions_counterparty_idx ON transactions (counterparty_id, kind) WHERE status = 'confirmed';

-- As it was, with one row for each lançamento. `category`: the names of its categorias, in their order, parted by commas.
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
       (SELECT group_concat(name, ', ') FROM (
           SELECT c.name FROM transaction_categories x JOIN categories c ON c.id = x.category_id
           WHERE x.transaction_id = t.id ORDER BY x.place)) AS category,
       CASE WHEN q.parcelas > 1 THEN q.parcelas END AS installments,
       CASE WHEN q.parcelas > 1 THEN t.parcela END AS installment,
       t.purchase_id AS purchase,
       t.notes,
       t.search,
       t.recorded_at
FROM transactions t
LEFT JOIN users u ON u.id = t.user_id
LEFT JOIN counterparties p ON p.id = t.counterparty_id
LEFT JOIN purchases q ON q.id = t.purchase_id
LEFT JOIN cartoes k ON k.id = t.cartao_id
LEFT JOIN contas a ON a.id = t.conta_id
LEFT JOIN contas b ON b.id = t.to_conta_id
WHERE t.status = 'confirmed';

-- The history says the lists: {"field": "categories", "before": ["Casa"], "after": ["Casa", "Viagem"]}.
UPDATE entry_changes SET fields = (
    SELECT json_group_array(json(CASE WHEN value ->> 'field' = 'category' THEN json_object(
        'field', 'categories',
        'before', json(CASE WHEN value ->> 'before' IS NULL THEN '[]' ELSE json_array(value ->> 'before') END),
        'after', json(CASE WHEN value ->> 'after' IS NULL THEN '[]' ELSE json_array(value ->> 'after') END)
    ) ELSE value END)) FROM json_each(entry_changes.fields))
WHERE EXISTS (SELECT 1 FROM json_each(entry_changes.fields) WHERE value ->> 'field' = 'category');

-- And what undoes a conferência, the numbers: "category_ids": [3] in the place of "category_id": 3.
UPDATE entry_changes SET touched = (
    SELECT json_group_array(json(CASE WHEN json_type(value, '$.before.category_id') IS NULL THEN value ELSE json_remove(json_set(value,
        '$.before.category_ids', json(CASE WHEN value ->> '$.before.category_id' IS NULL THEN '[]' ELSE json_array(value ->> '$.before.category_id') END),
        '$.after.category_ids', json(CASE WHEN value ->> '$.after.category_id' IS NULL THEN '[]' ELSE json_array(value ->> '$.after.category_id') END)
    ), '$.before.category_id', '$.after.category_id') END)) FROM json_each(entry_changes.touched))
WHERE touched IS NOT NULL
  AND EXISTS (SELECT 1 FROM json_each(entry_changes.touched) WHERE json_type(value, '$.before.category_id') IS NOT NULL);

-- What waits says them by their names, as before: "categories": ["Casa"] in the place of "category": "Casa".
UPDATE pending_entries SET draft = CASE WHEN draft ->> 'category' IS NULL THEN json_remove(draft, '$.category')
    ELSE json_remove(json_set(draft, '$.categories', json_array(draft ->> 'category')), '$.category') END
WHERE json_type(draft, '$.category') IS NOT NULL;


-- ===== Fixos =======================================================================================

-- The categorias of a fixo, from the same month on: what the lançamento of each month gets.
CREATE TABLE fixo_categories (
    fixo_id     INTEGER NOT NULL,
    month       TEXT NOT NULL,
    place       INTEGER NOT NULL,   -- as in transaction_categories
    category_id INTEGER NOT NULL REFERENCES categories (id),
    PRIMARY KEY (fixo_id, month, place),
    FOREIGN KEY (fixo_id, month) REFERENCES fixo_terms (fixo_id, month) ON DELETE CASCADE
) WITHOUT ROWID;
INSERT INTO fixo_categories (fixo_id, month, place, category_id)
SELECT fixo_id, month, 1, category_id FROM fixo_terms WHERE category_id IS NOT NULL;
CREATE UNIQUE INDEX fixo_categories_idx ON fixo_categories (category_id, fixo_id, month);

DROP INDEX fixo_terms_category_idx;
ALTER TABLE fixo_terms DROP COLUMN category_id;

-- The buttons that wait. One that is to change a fixo names no categoria when that stays.
UPDATE fixo_offers SET terms = json_remove(json_set(terms, '$.categories',
    json(CASE WHEN terms ->> 'category' IS NULL THEN '[]' ELSE json_array(terms ->> 'category') END)), '$.category')
WHERE json_type(terms, '$.category') IS NOT NULL;
