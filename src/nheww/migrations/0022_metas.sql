-- Metas: what the casa saves for, and the money put into each one or taken out of it (#29).

CREATE TABLE metas (
    id           INTEGER PRIMARY KEY AUTOINCREMENT,
    name         TEXT NOT NULL,
    slug         TEXT NOT NULL,
    amount_cents INTEGER NOT NULL CHECK (amount_cents > 0),
    until        DATE,                            -- the day it is for, if they said one
    revision     INTEGER NOT NULL DEFAULT 1,      -- higher after every change: what a form was opened on
    changed_by   INTEGER REFERENCES users (id),
    -- The item of the conversa that says that the amount was reached, which is said once.
    announced_in INTEGER REFERENCES messages (id),
    -- When a person removed it. The row stays, because what was put in it counts in the months it happened.
    removed_at   TIMESTAMP
);
CREATE UNIQUE INDEX metas_slug_idx ON metas (slug) WHERE removed_at IS NULL;

-- Money put into a meta (above zero) or taken out of it (below). It is no lançamento, and is in no list
-- or total of them. What a meta has is the sum of its rows that are not excluded, and is never kept.
CREATE TABLE savings (
    id           INTEGER PRIMARY KEY AUTOINCREMENT,
    meta_id      INTEGER NOT NULL REFERENCES metas (id),
    amount_cents INTEGER NOT NULL CHECK (typeof(amount_cents) = 'integer' AND amount_cents <> 0),
    occurred_on  DATE NOT NULL,                   -- these three as in transactions
    occurred_at  TEXT,
    recorded_at  TIMESTAMP NOT NULL,
    user_id      INTEGER NOT NULL REFERENCES users (id),   -- who put it in, or took it out
    created_by   INTEGER NOT NULL REFERENCES users (id),   -- who told of it
    closing      INTEGER NOT NULL DEFAULT 0 CHECK (closing IN (0, 1)),   -- the meta was removed: all it had
    told_in      INTEGER REFERENCES messages (id),         -- the message nheww read it in
    form_key     TEXT,                            -- of the form it was sent with, as messages.device_key
    message_id   INTEGER UNIQUE REFERENCES messages (id),  -- its line in the conversa
    excluded_at  TIMESTAMP,
    CHECK (occurred_at IS NULL OR occurred_on = substr(occurred_at, 1, 10))
);
CREATE INDEX savings_meta_idx ON savings (meta_id, occurred_on);
CREATE INDEX savings_day_idx ON savings (occurred_on) WHERE excluded_at IS NULL;
CREATE UNIQUE INDEX savings_form_idx ON savings (created_by, form_key) WHERE form_key IS NOT NULL;

-- Everything done to one, as entry_changes has it of a lançamento.
CREATE TABLE saving_changes (
    id        INTEGER PRIMARY KEY AUTOINCREMENT,
    saving_id INTEGER NOT NULL REFERENCES savings (id) ON DELETE CASCADE,
    done      TEXT NOT NULL CHECK (done IN ('registrado', 'atualizado', 'excluído', 'restaurado')),
    user_id   INTEGER REFERENCES users (id),
    thread_id INTEGER REFERENCES threads (id),    -- NULL: by hand, in the app
    fields    JSON NOT NULL,                      -- of a correction: [{"field", "before", "after"}]
    at        TIMESTAMP NOT NULL,
    notified  INTEGER NOT NULL DEFAULT 0
);
CREATE INDEX saving_changes_idx ON saving_changes (saving_id);
CREATE INDEX saving_changes_told_idx ON saving_changes (notified) WHERE notified = 0;
