-- Of a fixo that varies: the month from which somebody said what it is about. What was paid since then is
-- a better estimate, also after its day, name or categoria changed. NULL: the month of the row.
ALTER TABLE fixo_terms ADD COLUMN said_in TEXT CHECK (said_in LIKE '____-__');
