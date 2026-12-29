-- An OFX that did not arrive whole: the reply says so, and which transaction was the last whole one (#61).
ALTER TABLE documents ADD COLUMN cut INTEGER NOT NULL DEFAULT 0;
