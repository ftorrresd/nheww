-- What a message has changed while nheww works on it, and people were not told yet (#89): written with the change itself, so that
-- nheww may stop at any point, and nothing is done twice or left without its line.

-- The rows of a message go when its lines are in the conversa, which is with the end of its event at the latest.
CREATE TABLE changes_made (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    message_id INTEGER NOT NULL REFERENCES messages (id),
    tool       TEXT NOT NULL,             -- what the model called
    what       TEXT NOT NULL,             -- as in `opens`, or a lançamento, the money of a meta, a previsto, a memória
    number     INTEGER NOT NULL,
    fields     JSON,                      -- the names of what changed. NULL: it is new
    done       TEXT NOT NULL,             -- to a lançamento: 'atualizado', 'restaurado'
    whole      INTEGER NOT NULL CHECK (whole IN (0, 1)),   -- 0: one parcela alone, of a purchase that has others
    line       TEXT NOT NULL              -- what people are told
);
CREATE INDEX changes_made_idx ON changes_made (message_id);
