-- Audio becomes the words that were said in it (#13).

-- How long an audio is, in seconds: of the file, and of the attachment, which outlives it.
ALTER TABLE files ADD COLUMN seconds INTEGER;
ALTER TABLE attachments ADD COLUMN seconds INTEGER;
-- What became of an audio: NULL while it was not listened to, 'later' when that did not work and is
-- going to be tried again, then 'heard' (its words are the text of its message), 'nothing' (there
-- were none) or 'failed'. With any of the last three the audio itself is not kept (erased_at).
ALTER TABLE attachments ADD COLUMN heard TEXT;

-- An event that has to wait before it is tried again: not before this moment, for the time after
-- this many. The person's other events go on meanwhile.
ALTER TABLE inbox ADD COLUMN not_before TIMESTAMP;
ALTER TABLE inbox ADD COLUMN tries INTEGER NOT NULL DEFAULT 0;

-- The audios of before: their words go to their messages too.
UPDATE messages SET text = (SELECT extracted FROM attachments a WHERE a.message_id = messages.id AND a.kind = 'voice')
WHERE text IS NULL AND EXISTS (SELECT 1 FROM attachments a WHERE a.message_id = messages.id AND a.kind = 'voice');
UPDATE attachments SET heard = CASE WHEN extracted IS NULL THEN 'failed' ELSE 'heard' END,
                       extracted = NULL, erased_at = strftime('%Y-%m-%d %H:%M:%f000', 'now')
WHERE kind = 'voice';
