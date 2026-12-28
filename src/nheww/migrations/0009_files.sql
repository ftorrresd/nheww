-- Pictures and documents are kept on the server (#12).

-- One row for each file nheww has, by its name, which is made of its content (files.py). The file
-- itself is in a folder next to the database. An attachment whose file has no row here was sent,
-- and is not there any more.
CREATE TABLE files (
    file    TEXT PRIMARY KEY,
    kind    TEXT NOT NULL,       -- as in attachments
    size    INTEGER NOT NULL,    -- bytes
    width   INTEGER,             -- of a picture
    height  INTEGER,
    kept_at TIMESTAMP NOT NULL   -- when it last arrived
);

-- What its sender called it, made harmless; only to be shown.
ALTER TABLE attachments ADD COLUMN name TEXT;
-- The hash of the picture the device made this one from. Two devices reduce the same picture to
-- different bytes, and this is how it is recognised then.
ALTER TABLE attachments ADD COLUMN original TEXT;
CREATE INDEX attachments_original_idx ON attachments (original) WHERE original IS NOT NULL;
