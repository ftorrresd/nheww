-- Cotas: the most the casa means to spend in a month on one or more categorias (#24).

CREATE TABLE cotas (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    revision   INTEGER NOT NULL DEFAULT 1,      -- higher after every change: what a form was opened on
    changed_by INTEGER REFERENCES users (id)
);

-- How a cota is from a month on, until the next one of its rows: so a change says nothing of the months
-- before it. No limit: the cota ended, and is there only in the months before.
CREATE TABLE cota_terms (
    cota_id     INTEGER NOT NULL REFERENCES cotas (id) ON DELETE CASCADE,
    month       TEXT NOT NULL CHECK (month LIKE '____-__'),
    limit_cents INTEGER CHECK (limit_cents > 0),
    PRIMARY KEY (cota_id, month)
);
CREATE TABLE cota_categories (
    cota_id     INTEGER NOT NULL,
    month       TEXT NOT NULL,
    category_id INTEGER NOT NULL REFERENCES categories (id),
    PRIMARY KEY (cota_id, month, category_id),
    FOREIGN KEY (cota_id, month) REFERENCES cota_terms (cota_id, month) ON DELETE CASCADE
);
CREATE INDEX cota_categories_idx ON cota_categories (category_id);

-- That a cota reached 80% or 100% in a month. 'due': people are to be told. 'told': they were, and are not
-- again in that month, whatever happens. 'seen': a person's own change of the cotas did it, before their
-- eyes, and nobody is told. The first and the last go when the cota is below it again.
CREATE TABLE cota_alerts (
    cota_id   INTEGER NOT NULL REFERENCES cotas (id) ON DELETE CASCADE,
    month     TEXT NOT NULL,
    threshold INTEGER NOT NULL CHECK (threshold IN (80, 100)),
    state     TEXT NOT NULL CHECK (state IN ('due', 'told', 'seen')),
    PRIMARY KEY (cota_id, month, threshold)
);
