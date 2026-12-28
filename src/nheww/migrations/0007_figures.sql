-- The figures of any period (money.py) are read from this index alone, without the rows: three times
-- faster over ten years, which every device asks for again after each change. It takes the place of
-- the one of the reports and is found by the same condition on the day.
DROP INDEX transactions_report_idx;
CREATE INDEX transactions_report_idx
    ON transactions (occurred_on, kind, amount_cents, category_id, user_id, method)
    WHERE status = 'confirmed';
