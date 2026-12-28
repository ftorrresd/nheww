-- PDFs: which pages were not read, and what became of each line of a long one (#4).

-- What was read of each PDF, and which of its pages (from 1) were not: `beyond` the limits of
-- one file, or `blank`, without any text in them (scanned). The person is told of both.
CREATE TABLE documents (
    attachment_id INTEGER PRIMARY KEY REFERENCES attachments (id) ON DELETE CASCADE,
    pages         INTEGER NOT NULL,
    beyond        JSON NOT NULL DEFAULT '[]',
    blank         JSON NOT NULL DEFAULT '[]'
);

-- The lines of a PDF too long for one run, and what became of each. nheww works through them
-- a part at a time; a line without an outcome is still to be handled, so work that was stopped
-- goes on from there. An entry and the outcome of its lines are saved together: a line is
-- never recorded twice.
--   recorded  the entry transaction_id was made from it (an entry may take several lines)
--   existing  it is the entry transaction_id, which the ledger already had
--   nothing   no entry in it: a heading, a total, a balance
--   pending   something only the person knows is missing; note says what (pt-BR)
--   failed    the model did not deal with it
CREATE TABLE document_lines (
    attachment_id  INTEGER NOT NULL REFERENCES documents (attachment_id) ON DELETE CASCADE,
    line           INTEGER NOT NULL,   -- from 1, through the whole document
    page           INTEGER NOT NULL,
    text           TEXT NOT NULL,
    outcome        TEXT CHECK (outcome IN ('recorded', 'existing', 'nothing', 'pending', 'failed')),
    transaction_id INTEGER REFERENCES transactions (id),
    note           TEXT,
    PRIMARY KEY (attachment_id, line),
    CHECK ((outcome IS NOT NULL AND outcome IN ('recorded', 'existing')) = (transaction_id IS NOT NULL))
);
