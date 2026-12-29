-- What the reply says of a spreadsheet (#62). `hidden`: the names of its hidden sheets, which are not read.
-- `unsolved`: the places of the rows with a formula that was saved without its result.
ALTER TABLE documents ADD COLUMN hidden JSON NOT NULL DEFAULT '[]';
ALTER TABLE documents ADD COLUMN unsolved JSON NOT NULL DEFAULT '[]';
