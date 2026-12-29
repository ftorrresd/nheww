-- How many times nheww began to work on an event and was ended in the middle of it, by the event
-- itself or by anything else (Engine._work). One that did not end nheww takes its own time back.
ALTER TABLE inbox ADD COLUMN begun INTEGER NOT NULL DEFAULT 0;
