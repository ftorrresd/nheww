-- How far each person has the conversa (#38): the place of the last item that reached one of
-- their devices, and of the last one that was on the screen of one. They only go forward, and
-- belong to the person, so they do not go with a device. 0: none yet.
ALTER TABLE users ADD COLUMN delivered INTEGER NOT NULL DEFAULT 0;
ALTER TABLE users ADD COLUMN read INTEGER NOT NULL DEFAULT 0;
