-- A PDF is one format of document, and there are others (#60).

-- `format` is one of FORMATS in formats.py, which this does not list: a new one needs no migration.
CREATE TABLE new_attachments (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    message_id INTEGER NOT NULL REFERENCES messages (id) ON DELETE CASCADE,
    kind       TEXT NOT NULL CHECK (kind IN ('image', 'voice', 'document')),
    format     TEXT CHECK ((format IS NOT NULL) = (kind = 'document')),
    file       TEXT NOT NULL,        -- its name (0009), made of its content
    extracted  TEXT,                 -- what was read of it; of an audio nothing, its message has the words
    erased_at  TIMESTAMP,            -- when it went for good with its lançamento (0006)
    name       TEXT,                 -- what its sender called it, made harmless; only to be shown
    original   TEXT,                 -- the hash of what the device made it from (0009)
    seconds    INTEGER,              -- of an audio
    heard      TEXT                  -- what became of an audio (0013)
);
INSERT INTO new_attachments (id, message_id, kind, format, file, extracted, erased_at, name, original, seconds, heard)
SELECT id, message_id, CASE kind WHEN 'pdf' THEN 'document' ELSE kind END, CASE kind WHEN 'pdf' THEN 'pdf' END,
       file, extracted, erased_at, name, original, seconds, heard
FROM attachments;
-- A number is never given twice (0001), also not that of the last one when it is gone.
DELETE FROM sqlite_sequence WHERE name = 'new_attachments';
INSERT INTO sqlite_sequence (name, seq) SELECT 'new_attachments', seq FROM sqlite_sequence WHERE name = 'attachments';
DROP TABLE attachments;
ALTER TABLE new_attachments RENAME TO attachments;
CREATE INDEX attachments_message_idx ON attachments (message_id);
CREATE INDEX attachments_file_idx ON attachments (file);
CREATE INDEX attachments_original_idx ON attachments (original) WHERE original IS NOT NULL;

ALTER TABLE files ADD COLUMN format TEXT;   -- as in attachments
UPDATE files SET kind = 'document', format = 'pdf' WHERE kind = 'pdf';

-- Not every document has pages. `stopped` is the place from which nothing was read, past the limits of one
-- file, when it is not told by pages (`beyond`). A place is what places.py keeps of one: {"page": 3}, {"row": 12}.
CREATE TABLE new_documents (
    attachment_id INTEGER PRIMARY KEY REFERENCES attachments (id) ON DELETE CASCADE,
    pages         INTEGER,
    beyond        JSON NOT NULL DEFAULT '[]',
    blank         JSON NOT NULL DEFAULT '[]',
    unread        JSON NOT NULL DEFAULT '[]',   -- this and `skipped`: 0026
    skipped       JSON NOT NULL DEFAULT '[]',
    stopped       JSON
);
INSERT INTO new_documents (attachment_id, pages, beyond, blank, unread, skipped)
SELECT attachment_id, pages, beyond, blank, unread, skipped FROM documents;
DROP TABLE documents;
ALTER TABLE new_documents RENAME TO documents;

-- The outcomes are explained in 0002 and 0006.
CREATE TABLE new_document_lines (
    attachment_id  INTEGER NOT NULL REFERENCES documents (attachment_id) ON DELETE CASCADE,
    line           INTEGER NOT NULL,   -- from 1, through the whole document, of those with something in them
    place          JSON NOT NULL,      -- where a person finds it
    text           TEXT NOT NULL,
    outcome        TEXT CHECK (outcome IN ('recorded', 'existing', 'nothing', 'pending', 'failed', 'erased')),
    transaction_id INTEGER REFERENCES transactions (id),
    note           TEXT,
    PRIMARY KEY (attachment_id, line),
    CHECK ((outcome IS NOT NULL AND outcome IN ('recorded', 'existing')) = (transaction_id IS NOT NULL))
);
INSERT INTO new_document_lines (attachment_id, line, place, text, outcome, transaction_id, note)
SELECT attachment_id, line, json_object('page', page), text, outcome, transaction_id, note FROM document_lines;
DROP TABLE document_lines;
ALTER TABLE new_document_lines RENAME TO document_lines;

-- What waits in the queue names its files too. Inside what somebody wrote, a quotation mark has a bar before it.
UPDATE inbox SET payload = replace(payload, '"kind": "pdf"', '"kind": "document", "format": "pdf"');
