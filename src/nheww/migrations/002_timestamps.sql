-- Two timestamps per entry: when it happened, and when it was reported. Notes join the search.
--
--   occurred_at  when the expense or income happened
--   input_at     when the message that reported it was sent (this column was created_at)
--
-- Whatever part of occurred_at nobody stated (the day, the time, or both) is copied from
-- input_at, so an entry reported with no date and no time has occurred_at = input_at.
--
-- occurred_on stays. It is the household's calendar day of occurred_at and it is what reports
-- filter and group by, so every index built on it keeps working unchanged. The application
-- writes both columns from one value; the CHECK below catches them ever drifting apart.
-- No index on occurred_at: nothing filters on it.

DROP VIEW ledger;

ALTER TABLE transactions RENAME COLUMN created_at TO input_at;
ALTER TABLE transactions ADD COLUMN occurred_at timestamptz;

-- Rows from before this migration knew only the day: they get the time of day at which they
-- were reported. Migrations run with the session time zone set to the household's, so the
-- casts below are in local time.
UPDATE transactions SET occurred_at = occurred_on + input_at::time;

ALTER TABLE transactions ALTER COLUMN occurred_at SET NOT NULL;
-- A local calendar day is never more than one day away from the UTC day of the same moment.
ALTER TABLE transactions ADD CONSTRAINT transactions_occurred_day_check CHECK (
    occurred_on BETWEEN (occurred_at AT TIME ZONE 'UTC')::date - 1
                    AND (occurred_at AT TIME ZONE 'UTC')::date + 1
);

-- Notes become searchable: `search` now holds description + counterparty + notes, lower-case
-- and accent-free. The application keeps it so from here on; this brings older rows along.
UPDATE transactions
SET search = search || ' ' || lower(translate(notes,
        'áàâãäéèêëíìîïóòôõöúùûüçñÁÀÂÃÄÉÈÊËÍÌÎÏÓÒÔÕÖÚÙÛÜÇÑ',
        'aaaaaeeeeiiiiooooouuuucnAAAAAEEEEIIIIOOOOOUUUUCN'))
WHERE notes IS NOT NULL;

CREATE VIEW ledger AS
SELECT t.id,
       t.kind,
       t.amount,
       t.currency,
       t.occurred_on,
       t.occurred_at,
       t.description,
       t.counterparty,
       t.method,
       m.name AS member,
       c.name AS category,
       t.installments,
       t.notes,
       t.search,
       t.input_at
FROM transactions t
LEFT JOIN members m ON m.id = t.member_id
LEFT JOIN categories c ON c.id = t.category_id
WHERE t.status = 'confirmed';
