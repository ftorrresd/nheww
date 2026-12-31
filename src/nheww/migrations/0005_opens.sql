-- What an item of the conversa opens (#98): the form of what its line is about, or the step of that form that removes it.

-- `number` is of the table that `what` says, whose numbers are never given again: when it leads to nothing, that thing is gone.
-- The row of a button that removes goes with what it was to remove.
CREATE TABLE opens (
    message_id INTEGER PRIMARY KEY REFERENCES messages (id),
    what       TEXT NOT NULL CHECK (what IN ('category', 'cota', 'meta', 'fixo', 'conta', 'cartao', 'relatorio')),
    number     INTEGER NOT NULL,
    removing   INTEGER NOT NULL DEFAULT 0 CHECK (removing IN (0, 1))
);
CREATE INDEX opens_idx ON opens (what, number);
