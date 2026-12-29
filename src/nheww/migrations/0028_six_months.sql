-- Pictures and documents are kept for 6 months (#65).

-- When it was sent, by which its 6 months are counted (keeping.py). It is never before what was sent
-- earlier, which a clock that was behind for a while would say. NULL: not known, and it stays.
ALTER TABLE attachments ADD COLUMN sent_at TIMESTAMP;
-- Its 6 months were over, and it was erased. What was read of it stays. NULL again when the same file is
-- sent once more. An attachment whose file is not there without this or `erased_at` was lost: it did
-- not come back in a restore.
ALTER TABLE attachments ADD COLUMN expired_at TIMESTAMP;

UPDATE attachments SET sent_at = said.at
FROM (SELECT id, max(created_at) OVER (ORDER BY id) AS at FROM messages) AS said
WHERE said.id = attachments.message_id;

-- By which every item that shows a file is found, when it can no longer be opened.
CREATE INDEX messages_attachment_idx ON messages (attachment_id) WHERE attachment_id IS NOT NULL;
CREATE INDEX transactions_attachment_idx ON transactions (attachment_id) WHERE attachment_id IS NOT NULL;
