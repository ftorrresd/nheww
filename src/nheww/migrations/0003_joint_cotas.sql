-- A cota may join others, with a name and a limit of its own (#97). None does yet.

-- The name of a cota that joins others, from the same month on. NULL: it is one of categorias, which name it.
ALTER TABLE cota_terms ADD COLUMN name TEXT;

-- The cotas that one joins, from the same month on. A row stays when its part ends: cotas.py counts, in each month, the
-- parts that are there in it.
CREATE TABLE cota_parts (
    cota_id INTEGER NOT NULL,
    month   TEXT NOT NULL,
    part_id INTEGER NOT NULL REFERENCES cotas (id) ON DELETE CASCADE,
    PRIMARY KEY (cota_id, month, part_id),
    FOREIGN KEY (cota_id, month) REFERENCES cota_terms (cota_id, month) ON DELETE CASCADE
);
CREATE INDEX cota_parts_idx ON cota_parts (part_id);
