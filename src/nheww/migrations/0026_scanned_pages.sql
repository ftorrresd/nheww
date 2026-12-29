-- Scanned PDFs are read (#64): their pages without text are drawn, and the model reads them.

-- What the model read so far of the pages of a PDF, from its first one, until all of the message's
-- files are read (attachments.extracted): a message that waits for credits, or a restart, does not
-- have a page paid for twice. No text: the model could not read it. Empty: nothing is written on it.
CREATE TABLE pages_read (
    attachment_id INTEGER NOT NULL REFERENCES attachments (id) ON DELETE CASCADE,
    page          INTEGER NOT NULL,   -- from 1
    text          TEXT,
    PRIMARY KEY (attachment_id, page)
);

-- `blank` is now only the pages with nothing on them. `unread`: something is there, and it could not
-- be read. `skipped`: without text, past the most that are read of one file.
ALTER TABLE documents ADD COLUMN unread JSON NOT NULL DEFAULT '[]';
ALTER TABLE documents ADD COLUMN skipped JSON NOT NULL DEFAULT '[]';
-- Until now a page without text was `blank`, whether scanned or empty, and nobody had looked at it.
UPDATE documents SET unread = blank, blank = '[]';
