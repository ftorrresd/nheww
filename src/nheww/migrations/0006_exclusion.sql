-- Who did what to each lançamento, and what a person excluded (#11).

-- When a person excluded it: it can be brought back for 30 days, and then it goes for good.
ALTER TABLE transactions ADD COLUMN excluded_at TIMESTAMP;
-- For one excluded before, nobody was told of 30 days: they begin with this upgrade.
UPDATE transactions SET excluded_at = strftime('%Y-%m-%d %H:%M:%f000', 'now') WHERE status = 'void';

-- What happened to a lançamento, in order. The number of the latest change is what tells whether it
-- is still as somebody saw it. It goes with the lançamento.
CREATE TABLE entry_changes (
    id             INTEGER PRIMARY KEY AUTOINCREMENT,
    transaction_id INTEGER NOT NULL REFERENCES transactions (id) ON DELETE CASCADE,
    done           TEXT NOT NULL CHECK (done IN ('registrado', 'atualizado', 'excluído', 'restaurado')),
    user_id        INTEGER REFERENCES users (id),     -- who did it, or asked nheww to; NULL = not known
    thread_id      INTEGER REFERENCES threads (id),   -- where nheww did it; NULL = the person, in the app
    fields         JSON NOT NULL DEFAULT '[]',        -- [{"field": "amount", "before": "45.00", "after": "54.00"}]
    at             TIMESTAMP NOT NULL
);
CREATE INDEX entry_changes_transaction_idx ON entry_changes (transaction_id, id);

-- What is known of the ones there are. The audit log has the corrections, not what each changed.
INSERT INTO entry_changes (transaction_id, done, user_id, thread_id, at)
SELECT t.id, 'registrado', t.created_by, t.thread_id,
       COALESCE((SELECT min(m.created_at) FROM messages m WHERE m.transaction_id = t.id AND m.done = 'registrado'),
                (SELECT h.created_at FROM threads h WHERE h.id = t.thread_id), t.updated_at)
FROM transactions t ORDER BY t.id;
INSERT INTO entry_changes (transaction_id, done, user_id, thread_id, at)
SELECT t.id, CASE a.tool WHEN 'restore_transaction' THEN 'restaurado' ELSE 'atualizado' END, a.user_id, a.thread_id, a.created_at
FROM audit_log a JOIN transactions t ON t.id = CAST(json_extract(a.args, '$.transaction_id') AS INTEGER)
WHERE a.ok = 1 AND a.tool IN ('update_transaction', 'restore_transaction') ORDER BY a.id;
INSERT INTO entry_changes (transaction_id, done, at)
SELECT id, 'excluído', excluded_at FROM transactions WHERE status = 'void' ORDER BY id;

-- When a receipt was erased, with the last lançamento it documented. The row stays, without what was
-- read of the file: the message it came with is still there, and the same file sent again is recognised.
ALTER TABLE attachments ADD COLUMN erased_at TIMESTAMP;

-- A line of a long PDF whose lançamento went for good has no text any more:
--   erased    what it said went with its entry; the PDF stays, because it documents others
CREATE TABLE new_document_lines (
    attachment_id  INTEGER NOT NULL REFERENCES documents (attachment_id) ON DELETE CASCADE,
    line           INTEGER NOT NULL,   -- from 1, through the whole document
    page           INTEGER NOT NULL,
    text           TEXT NOT NULL,
    outcome        TEXT CHECK (outcome IN ('recorded', 'existing', 'nothing', 'pending', 'failed', 'erased')),
    transaction_id INTEGER REFERENCES transactions (id),
    note           TEXT,
    PRIMARY KEY (attachment_id, line),
    CHECK ((outcome IS NOT NULL AND outcome IN ('recorded', 'existing')) = (transaction_id IS NOT NULL))
);
INSERT INTO new_document_lines (attachment_id, line, page, text, outcome, transaction_id, note)
SELECT attachment_id, line, page, text, outcome, transaction_id, note FROM document_lines;
DROP TABLE document_lines;
ALTER TABLE new_document_lines RENAME TO document_lines;
