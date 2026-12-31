-- The link in the conversa that downloads lançamentos (#101).

-- `asked` has the period, the filters and the format, as the full list is asked for them (web/wire.py, ToDownload). There is no
-- lançamento and no file here: that is made of what the ledger has when somebody downloads it.
CREATE TABLE downloads (
    message_id INTEGER PRIMARY KEY REFERENCES messages (id),
    asked      JSON NOT NULL
);
