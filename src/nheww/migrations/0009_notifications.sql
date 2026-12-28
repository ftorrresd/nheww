-- Notifications (#15). Nothing of what they say is kept: only where to send them, and what people
-- were already told of.

-- The key push services know nheww by. A browser takes notifications only from the key it was given
-- when they were turned on, so it lives as long as the database, and is in its copies.
CREATE TABLE push_key (
    id      INTEGER PRIMARY KEY CHECK (id = 1),
    private TEXT NOT NULL
);

-- Where the notifications of a device go, which is a secret of that browser, and what they are
-- encrypted with. It goes with the device: disconnected, unused for too long, or logged out by a
-- password reset. One browser has one address, whoever is logged in.
CREATE TABLE push_subscriptions (
    device_id INTEGER PRIMARY KEY REFERENCES devices (id) ON DELETE CASCADE,
    address   TEXT NOT NULL UNIQUE,
    p256dh    TEXT NOT NULL,
    auth      TEXT NOT NULL
);

-- What people were told of, or need not be. It is marked before anything is sent, so that a stop
-- in between loses a notification and never repeats one. Of what there is already, nobody is told.
ALTER TABLE inbox ADD COLUMN notified INTEGER NOT NULL DEFAULT 0;
UPDATE inbox SET notified = 1;
CREATE INDEX inbox_notified_idx ON inbox (id) WHERE notified = 0;
ALTER TABLE entry_changes ADD COLUMN notified INTEGER NOT NULL DEFAULT 0;
UPDATE entry_changes SET notified = 1;
CREATE INDEX entry_changes_notified_idx ON entry_changes (id) WHERE notified = 0;
-- The one reminder of a question nobody answered.
ALTER TABLE questions ADD COLUMN reminded INTEGER NOT NULL DEFAULT 0;
