-- Reactions, and messages their writer deleted (#37).

-- One for each person and item. `emoji` is NULL once it was taken back: the row stays, because it
-- says whether the writer of the message was told (`notified`), who is told once. `at` is when it
-- last changed.
CREATE TABLE reactions (
    id         INTEGER PRIMARY KEY,   -- in the order people first reacted
    message_id INTEGER NOT NULL REFERENCES messages (id) ON DELETE CASCADE,
    user_id    INTEGER NOT NULL REFERENCES users (id),
    emoji      TEXT,
    at         TIMESTAMP NOT NULL,
    notified   INTEGER NOT NULL DEFAULT 0,
    UNIQUE (message_id, user_id)
);
CREATE INDEX reactions_notified_idx ON reactions (id) WHERE notified = 0;

-- When the person who wrote it deleted it. Its row stays: it keeps the place, by which it is known
-- how far people have read, and the device's key, so that it cannot be sent again. Nothing of what
-- it said is in any table (deletion.py).
ALTER TABLE messages ADD COLUMN deleted_at TIMESTAMP;
CREATE INDEX messages_reply_idx ON messages (reply_to) WHERE reply_to IS NOT NULL;

-- People were told of a message that was then deleted, and the notification may still be on a
-- screen: it is to be replaced by one without the words.
ALTER TABLE inbox ADD COLUMN recall INTEGER NOT NULL DEFAULT 0;
CREATE INDEX inbox_recall_idx ON inbox (id) WHERE recall = 1;
