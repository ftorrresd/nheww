-- inbox.notified: 0, the others were told of nothing yet; 1, of all of it; 2, of the message by itself, because
-- nheww was taking long over it: what it comes to is still to be told.
DROP INDEX inbox_notified_idx;
CREATE INDEX inbox_notified_idx ON inbox (id) WHERE notified <> 1;
