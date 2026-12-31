-- Relatórios (#102): what the casa asked nheww to tell in the conversa again and again.

CREATE TABLE relatorios (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    revision   INTEGER NOT NULL DEFAULT 1,
    name       TEXT NOT NULL,
    asks       TEXT NOT NULL,             -- in the words of whoever wrote it
    every      TEXT NOT NULL CHECK (every IN ('day', 'week', 'month')),
    -- Of the week, from 0, a Sunday; or of the month. In a month without it, it is the last one.
    day        INTEGER,
    hour       TEXT NOT NULL CHECK (hour LIKE '__:__'),   -- on the casa's clock
    paused     INTEGER NOT NULL DEFAULT 0 CHECK (paused IN (0, 1)),
    created_by INTEGER NOT NULL REFERENCES users (id),
    written_by INTEGER NOT NULL REFERENCES users (id),    -- the text, last: who says "eu" in it
    changed_by INTEGER NOT NULL REFERENCES users (id),
    created_at TIMESTAMP NOT NULL DEFAULT (strftime('%Y-%m-%d %H:%M:%f000', 'now')),
    -- Its times up to this one are over: it came, or was not to come then. It is written with what comes, so that each
    -- comes once.
    done_until TIMESTAMP NOT NULL,
    -- The time that nheww is at, how often it began, and when it goes on after it did not work.
    trying     TIMESTAMP,
    tries      INTEGER NOT NULL DEFAULT 0,
    again_at   TIMESTAMP,
    CHECK (CASE every WHEN 'day' THEN day IS NULL WHEN 'week' THEN day BETWEEN 0 AND 6 ELSE day BETWEEN 1 AND 31 END)
);

-- What came of one, by its message, which begins with its name: what a reply to it is about. Of one that was removed only that
-- it was a relatório stays.
CREATE TABLE relatorios_told (
    message_id   INTEGER PRIMARY KEY REFERENCES messages (id),
    relatorio_id INTEGER REFERENCES relatorios (id),
    asks         TEXT,                    -- as it was then
    period       TEXT NOT NULL,           -- as money.Period writes it
    notified     INTEGER NOT NULL DEFAULT 0 CHECK (notified IN (0, 1)),
    CHECK ((relatorio_id IS NULL) = (asks IS NULL))
);
CREATE INDEX relatorios_told_idx ON relatorios_told (relatorio_id);

-- One for a relatório has no thread, and the daily limit counts it.
ALTER TABLE runs ADD COLUMN relatorio INTEGER NOT NULL DEFAULT 0 CHECK (relatorio IN (0, 1));
