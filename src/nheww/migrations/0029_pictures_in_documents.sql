-- Word documents are read (#63), and the pictures in them are not: how many there are, so that the reply says so.
ALTER TABLE documents ADD COLUMN pictures INTEGER NOT NULL DEFAULT 0;
