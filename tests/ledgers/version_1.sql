BEGIN TRANSACTION;
CREATE TABLE absent (
    id             INTEGER PRIMARY KEY AUTOINCREMENT,
    conferencia_id INTEGER NOT NULL REFERENCES conferencias (id) ON DELETE CASCADE,
    transaction_id INTEGER NOT NULL REFERENCES transactions (id) ON DELETE CASCADE,
    contas         JSON NOT NULL,   -- the ones it could be of when it was listed; below zero, a cartão
    said           TEXT CHECK (said IN ('kept', 'excluded', 'moved')),   -- NULL: nobody answered
    said_by        INTEGER REFERENCES users (id),
    UNIQUE (conferencia_id, transaction_id)
);
INSERT INTO "absent" VALUES(1,1,23,'[1]',NULL,NULL);
CREATE TABLE atalhos (
    id           INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id      INTEGER NOT NULL UNIQUE REFERENCES users (id),
    code         TEXT NOT NULL UNIQUE,   -- its hash: the code itself is only in the shortcut on the iPhone
    made_at      TIMESTAMP NOT NULL,
    last_used_at TIMESTAMP               -- NULL: not yet
);
CREATE TABLE attachments (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    message_id INTEGER NOT NULL REFERENCES messages (id) ON DELETE CASCADE,
    kind       TEXT NOT NULL CHECK (kind IN ('image', 'voice', 'document')),
    -- One of FORMATS in formats.py, which this does not list: a new one needs no upgrade.
    format     TEXT CHECK ((format IS NOT NULL) = (kind = 'document')),
    file       TEXT NOT NULL,        -- its name, made of its content (files.py)
    -- The hash of what the device made it from. Two devices reduce the same picture to different bytes,
    -- and this is how it is recognised then.
    original   TEXT,
    name       TEXT,                 -- what its sender called it, made harmless; only to be shown
    -- It is no extrato (recognising.py), or somebody only asks about the one it is: it is read as any other file, and
    -- not asked about again after a stop. NULL: nobody looked yet, or it is one.
    taken_for  TEXT CHECK (taken_for IN ('other', 'question')),
    -- What was read of it; NULL until then. Of an audio always: its words are the text of its message.
    extracted  TEXT,
    seconds    INTEGER,              -- of an audio, how long it is
    -- What became of an audio: NULL while it was not listened to, 'later' when that did not work and is
    -- going to be tried again, then 'heard', 'nothing' (there were no words) or 'failed'. With any of
    -- the last three the audio itself is not kept (erased_at).
    heard      TEXT,
    -- When it was sent, by which its 6 months are counted (keeping.py). It is never before what was sent
    -- earlier, which a clock that was behind for a while would say.
    sent_at    TIMESTAMP NOT NULL,
    -- Its 6 months were over, and it was erased. What was read of it stays. NULL again when the same file
    -- is sent once more.
    expired_at TIMESTAMP,
    -- When it was erased with the last lançamento it documented, and what was read of it too. The row
    -- stays: its message is still there, and the same file sent again is recognised.
    erased_at  TIMESTAMP
);
INSERT INTO "attachments" VALUES(1,41,'document','ofx','c0e5c05079cd8278015906ac019d77cef814ddffa370dd37532cb8c91f94320a.ofx',NULL,'extrato.ofx',NULL,'Nubank, conta final 5678, de 01/11/2026 a 30/11/2026
Entrou: 0,00, em 0 movimentações
Saiu: 77,90, em 2 movimentações
Saldo no fim: 1.000,00
05/11/2026 | -45,00 | Compra no débito - SABOR MINEIRO
06/11/2026 | -32,90 | Compra no débito - FARMACIA BOA HORA',NULL,NULL,'2026-11-28 15:00:00.000000',NULL,NULL);
CREATE TABLE audit_log (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    thread_id  INTEGER REFERENCES threads (id),
    user_id    INTEGER REFERENCES users (id),
    tool       TEXT NOT NULL,
    args       JSON NOT NULL,
    ok         INTEGER NOT NULL CHECK (ok IN (0, 1)),
    result     TEXT,
    created_at TIMESTAMP NOT NULL DEFAULT (strftime('%Y-%m-%d %H:%M:%f000', 'now'))
);
INSERT INTO "audit_log" VALUES(1,NULL,1,'add_conta','{"conta": 1, "name": "Nubank da Ana"}',1,'in the app','2026-09-03 15:00:00.000000');
INSERT INTO "audit_log" VALUES(2,NULL,1,'add_cartao','{"cartao": 1, "name": "Cartão da Ana", "closes": 28, "due": 5}',1,'in the app','2026-09-03 15:00:00.000000');
INSERT INTO "audit_log" VALUES(3,NULL,1,'create_fixo','{"fixo": 1, "month": "2026-09"}',1,'in the app','2026-09-03 15:00:00.000000');
INSERT INTO "audit_log" VALUES(4,NULL,1,'create_fixo','{"fixo": 2, "month": "2026-09"}',1,'in the app','2026-09-03 15:00:00.000000');
INSERT INTO "audit_log" VALUES(5,NULL,1,'create_fixo','{"fixo": 3, "month": "2026-09"}',1,'in the app','2026-09-03 15:00:00.000000');
INSERT INTO "audit_log" VALUES(6,NULL,1,'create_fixo','{"fixo": 4, "month": "2026-09"}',1,'in the app','2026-09-03 15:00:00.000000');
INSERT INTO "audit_log" VALUES(7,NULL,1,'confirm_previsto','{"fixo": 1, "month": "2026-09"}',1,'in the app','2026-09-20 15:00:00.000000');
INSERT INTO "audit_log" VALUES(8,NULL,1,'confirm_previsto','{"fixo": 2, "month": "2026-09"}',1,'in the app','2026-09-20 15:00:00.000000');
INSERT INTO "audit_log" VALUES(9,NULL,1,'confirm_previsto','{"fixo": 3, "month": "2026-09"}',1,'in the app','2026-09-20 15:00:00.000000');
INSERT INTO "audit_log" VALUES(10,NULL,1,'dismiss_previsto','{"fixo": 4, "month": "2026-09"}',1,'','2026-09-20 15:00:00.000000');
INSERT INTO "audit_log" VALUES(11,NULL,1,'change_fixo','{"fixo": 1, "month": "2026-12"}',1,'in the app','2026-10-10 15:00:00.000000');
INSERT INTO "audit_log" VALUES(12,NULL,1,'confirm_previsto','{"fixo": 1, "month": "2026-10"}',1,'in the app','2026-10-10 15:00:00.000000');
INSERT INTO "audit_log" VALUES(13,1,1,'record_transaction','{"kind": "expense", "amount": 45, "date": "2026-10-10", "description": "Almoço", "counterparty": "Sabor Mineiro", "category": "Restaurantes", "method": "pix"}',1,'{"ok": true, "transaction": {"id": 19, "kind": "expense", "amount": "45.00", "currency": "BRL", "date": "2026-10-10", "time": "12:00", "description": "Almoço", "counterparty": "Sabor Mineiro", "method": "pix", "card": null, "cartao_id": null, "account": "Nubank da Ana", "conta_id": 1, "to_account": null, "to_conta_id": null, "person": "Ana", "category": "Restaurantes", "installments": null, "installment": null, "purchase": null, "notes": null, "status": "confirmed", "receipt": null, "recorded_at": "2026-10-10 12:00"}, "category": "Restaurantes", "your_reply": "\"-\", because the entry''s line in the chat has everything, the category too, and nobody waits for a reply. Only when they did not say who was paid and you inferred it, or it is the expense of somebody other than who wrote, or something is unusual: that remark, and nothing else."}','2026-10-10 15:00:00.000000');
INSERT INTO "audit_log" VALUES(14,NULL,NULL,'settle_movimentos','{"movimentos": [1, 2], "refused": 0}',1,'','2026-11-28 15:00:00.000000');
INSERT INTO "audit_log" VALUES(15,NULL,1,'merge_category','{"category": "Bares", "into": "Lazer", "entries": 1}',1,'in the app','2026-11-28 15:00:00.000000');
INSERT INTO "audit_log" VALUES(16,NULL,1,'end_fixo','{"fixo": 4, "month": "2027-02"}',1,'in the app','2026-12-01 15:00:00.000000');
INSERT INTO "audit_log" VALUES(17,2,1,'ask_question','{"question": "Como você pagou?", "options": ["Pix"], "entry": {"kind": "expense", "amount": 90, "category": "Alimentação", "counterparty": "Sabor Mineiro"}}',1,'{"ok": true, "status": "The question will be shown after your reply, with nothing recorded of what you asked until the answer arrives. End your turn now.", "your_reply": "Only what the question does not say: what you recorded or changed, or the answer to what they had asked. If there is none of that, \"-\"."}','2026-12-01 15:00:00.000000');
INSERT INTO "audit_log" VALUES(18,3,2,'ask_question','{"question": "Foi com o quê?", "options": ["Pix"], "entry": {"kind": "expense", "amount": 150, "counterparty": "Ronalda"}}',1,'{"ok": true, "status": "The question will be shown after your reply, with nothing recorded of what you asked until the answer arrives. End your turn now.", "your_reply": "Only what the question does not say: what you recorded or changed, or the answer to what they had asked. If there is none of that, \"-\"."}','2026-12-01 15:00:00.000000');
INSERT INTO "audit_log" VALUES(19,4,1,'offer_fixo','{"what": "create", "name": "Internet", "kind": "expense", "amount": 119.9, "counterparty": "Rede Clara", "category": "Contas", "day": 12}',1,'{"ok": true, "status": "Nothing was done yet. The button is shown under your reply, and says what it does.", "your_reply": "Only this: ''É só confirmar no botão abaixo, Ana.''"}','2026-12-01 15:00:00.000000');
INSERT INTO "audit_log" VALUES(20,5,2,'offer_fixo','{"what": "change", "fixo": 1, "amount": 2700, "from_month": "2027-03"}',1,'{"ok": true, "status": "Nothing was done yet. The button is shown under your reply, and says what it does.", "your_reply": "Only this: ''É só confirmar no botão abaixo, Ana.''"}','2026-12-01 15:00:00.000000');
CREATE TABLE cartao_digits (
    cartao_id INTEGER NOT NULL REFERENCES cartoes (id) ON DELETE CASCADE,
    place     INTEGER NOT NULL,   -- in the order they were written, from 1
    digits    TEXT NOT NULL CHECK (digits GLOB '[0-9][0-9][0-9][0-9]'),
    use       TEXT NOT NULL CHECK (use IN ('holder', 'additional', 'virtual')),
    user_id   INTEGER REFERENCES users (id),   -- who uses it; NULL: somebody without a login
    PRIMARY KEY (cartao_id, place)
);
INSERT INTO "cartao_digits" VALUES(1,1,'1234','holder',1);
CREATE TABLE cartao_terms (
    cartao_id INTEGER NOT NULL REFERENCES cartoes (id) ON DELETE CASCADE,
    month     TEXT NOT NULL CHECK (month LIKE '____-__'),
    closes    INTEGER NOT NULL CHECK (closes BETWEEN 1 AND 31),
    due       INTEGER NOT NULL CHECK (due BETWEEN 1 AND 31),
    PRIMARY KEY (cartao_id, month)
);
INSERT INTO "cartao_terms" VALUES(1,'1900-01',28,5);
CREATE TABLE cartoes (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    name       TEXT NOT NULL,
    slug       TEXT NOT NULL,
    -- The one that pays its fatura. While the cartão is there, it is not removed.
    conta_id   INTEGER NOT NULL REFERENCES contas (id),
    revision   INTEGER NOT NULL DEFAULT 1,
    changed_by INTEGER REFERENCES users (id),
    -- When a person removed it. The row stays, because its lançamentos go on saying which cartão it was.
    removed_at TIMESTAMP
);
INSERT INTO "cartoes" VALUES(1,'Cartão da Ana','cartao da ana',1,1,1,NULL);
CREATE TABLE categories (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    name        TEXT NOT NULL,
    slug        TEXT NOT NULL UNIQUE,
    description TEXT,
    created_at  TIMESTAMP NOT NULL DEFAULT (strftime('%Y-%m-%d %H:%M:%f000', 'now'))
);
INSERT INTO "categories" VALUES(1,'Mercado','mercado','Supermercado, feira, padaria, açougue, produtos de limpeza e de higiene','2026-12-31 13:09:40.822000');
INSERT INTO "categories" VALUES(2,'Alimentação','alimentacao','Comer fora','2026-12-31 13:09:40.822000');
INSERT INTO "categories" VALUES(3,'Delivery','delivery','Comida pronta pedida para entregar, pelo iFood ou direto com o restaurante','2026-12-31 13:09:40.822000');
INSERT INTO "categories" VALUES(4,'Casa','casa','Aluguel, condomínio, faxina, jardim, consertos, móveis, eletrodomésticos e utensílios','2026-12-31 13:09:40.822000');
INSERT INTO "categories" VALUES(5,'Contas','contas','Luz, água, gás, internet, telefone, impostos e tarifas do banco','2026-12-31 13:09:40.822000');
INSERT INTO "categories" VALUES(6,'Transporte','transporte','Combustível, estacionamento, pedágio, ônibus, metrô, táxi, Uber, oficina e seguro do carro','2026-12-31 13:09:40.822000');
INSERT INTO "categories" VALUES(7,'Saúde','saude','Farmácia, consultas, exames, dentista, terapia e plano de saúde','2026-12-31 13:09:40.822000');
INSERT INTO "categories" VALUES(8,'Educação','educacao','Escola, creche, cursos, livros e material escolar','2026-12-31 13:09:40.822000');
INSERT INTO "categories" VALUES(9,'Diversão com a criança','diversao com a crianca','Passeios, parques, brinquedos, festas e cinema com a criança','2026-12-31 13:09:40.822000');
INSERT INTO "categories" VALUES(10,'Assinaturas','assinaturas','Streaming, música, aplicativos e outros serviços cobrados todo mês','2026-12-31 13:09:40.822000');
INSERT INTO "categories" VALUES(11,'Outros','outros','Só o que vocês decidirem pôr aqui','2026-12-31 13:09:40.822000');
INSERT INTO "categories" VALUES(12,'Lazer','lazer',NULL,'2026-12-31 13:09:40.836000');
INSERT INTO "categories" VALUES(14,'Viagem','viagem',NULL,'2026-12-31 13:09:40.837000');
CREATE TABLE conciliacoes (
    movimento_id   INTEGER PRIMARY KEY REFERENCES movimentos (id) ON DELETE CASCADE,
    transaction_id INTEGER REFERENCES transactions (id) ON DELETE SET NULL,
    -- Who said so. Only what the program found by amount and day may be of another contraparte than the bank's.
    said_by        TEXT NOT NULL CHECK (said_by IN ('program', 'model', 'person')),
    -- What was done to the lançamento then: it was recorded, or this put it right. NULL: nothing, an earlier extrato had it.
    change_id      INTEGER REFERENCES entry_changes (id) ON DELETE SET NULL,
    -- The movimento of another extrato that this one is as well, when what it is was found there.
    by_twin        INTEGER REFERENCES movimentos (id) ON DELETE CASCADE,
    -- One of the yields of a month, which its lançamento adds up (yields.py). With no lançamento a person took that out.
    adds_up        INTEGER NOT NULL DEFAULT 0 CHECK (adds_up IN (0, 1)),
    -- Or it is money that people told for a meta, and then it is no lançamento. While that is excluded, or erased, it is as one that is.
    saving_id      INTEGER REFERENCES savings (id) ON DELETE SET NULL CHECK (saving_id IS NULL OR transaction_id IS NULL)
);
INSERT INTO "conciliacoes" VALUES(1,22,'model',24,NULL,0,NULL);
INSERT INTO "conciliacoes" VALUES(2,24,'model',25,NULL,0,NULL);
CREATE TABLE conferencias (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    message_id INTEGER NOT NULL UNIQUE REFERENCES messages (id),   -- its item in the conversa
    step       TEXT NOT NULL DEFAULT 'collecting' CHECK (step IN (
                   'collecting', 'comparing', 'asking', 'finished')),
    ended_by   INTEGER REFERENCES users (id),  -- of a finished one: NULL, nothing was left, or nobody answered
    -- The last extrato, the last answer, or when people were last asked: three days after it a conferência that asks
    -- ends by itself. While it collects, only the last file: ten minutes after it nheww begins.
    active_at  TIMESTAMP NOT NULL,
    asked_at   TIMESTAMP,                      -- when it first had something to ask
    ended_at   TIMESTAMP,
    told       INTEGER NOT NULL DEFAULT 0,     -- what phones were notified of: 1, that it asks; 2, that it is over
    reminded   INTEGER NOT NULL DEFAULT 0,     -- on the morning after
    -- Somebody undid it (undoing.py). It is finished then, its movimentos are nothing, and it is as if it had never been.
    undone_by  INTEGER REFERENCES users (id),
    undone_at  TIMESTAMP,
    CHECK (undone_at IS NULL OR step = 'finished')
);
INSERT INTO "conferencias" VALUES(1,42,'finished',NULL,'2026-11-28 15:00:00.000000','2026-11-28 15:00:00.000000','2026-12-01 15:00:00.000000',0,0,NULL,NULL);
CREATE TABLE conta_holders (
    conta_id INTEGER NOT NULL REFERENCES contas (id) ON DELETE CASCADE,
    place    INTEGER NOT NULL,   -- in the order they were written, from 1
    name     TEXT NOT NULL,
    PRIMARY KEY (conta_id, place)
);
CREATE TABLE conta_owners (
    conta_id INTEGER NOT NULL REFERENCES contas (id) ON DELETE CASCADE,
    user_id  INTEGER NOT NULL REFERENCES users (id),
    -- Is it the principal one of this person, which counts when nobody says which? One of theirs at most is.
    principal INTEGER NOT NULL DEFAULT 0 CHECK (principal IN (0, 1)),
    PRIMARY KEY (conta_id, user_id)
);
INSERT INTO "conta_owners" VALUES(1,1,1);
CREATE TABLE contas (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    name       TEXT NOT NULL,
    slug       TEXT NOT NULL,
    bank       TEXT NOT NULL,
    agency     TEXT NOT NULL DEFAULT '',
    number     TEXT NOT NULL DEFAULT '',
    kind       TEXT NOT NULL CHECK (kind IN ('checking', 'savings', 'investment')),
    revision   INTEGER NOT NULL DEFAULT 1,
    changed_by INTEGER REFERENCES users (id),
    -- When a person removed it. The row stays, for whatever names it.
    removed_at TIMESTAMP
);
INSERT INTO "contas" VALUES(1,'Nubank da Ana','nubank da ana','Nubank','0001','1234567-8','checking',1,1,NULL);
CREATE TABLE cota_alerts (
    cota_id   INTEGER NOT NULL REFERENCES cotas (id) ON DELETE CASCADE,
    month     TEXT NOT NULL,
    threshold INTEGER NOT NULL CHECK (threshold IN (80, 100)),
    state     TEXT NOT NULL CHECK (state IN ('due', 'told', 'seen')),
    PRIMARY KEY (cota_id, month, threshold)
);
CREATE TABLE cota_categories (
    cota_id     INTEGER NOT NULL,
    month       TEXT NOT NULL,
    category_id INTEGER NOT NULL REFERENCES categories (id),
    PRIMARY KEY (cota_id, month, category_id),
    FOREIGN KEY (cota_id, month) REFERENCES cota_terms (cota_id, month) ON DELETE CASCADE
);
INSERT INTO "cota_categories" VALUES(2,'2026-09',4);
INSERT INTO "cota_categories" VALUES(2,'2026-09',1);
INSERT INTO "cota_categories" VALUES(1,'2026-09',2);
INSERT INTO "cota_categories" VALUES(1,'2026-09',3);
INSERT INTO "cota_categories" VALUES(1,'2026-09',12);
CREATE TABLE cota_terms (
    cota_id     INTEGER NOT NULL REFERENCES cotas (id) ON DELETE CASCADE,
    month       TEXT NOT NULL CHECK (month LIKE '____-__'),
    limit_cents INTEGER CHECK (limit_cents > 0),   -- NULL: it ended, and is there only in the months before
    PRIMARY KEY (cota_id, month)
);
INSERT INTO "cota_terms" VALUES(2,'2026-09',300000);
INSERT INTO "cota_terms" VALUES(1,'2026-09',90000);
CREATE TABLE cotas (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    revision   INTEGER NOT NULL DEFAULT 1,
    changed_by INTEGER REFERENCES users (id)
);
INSERT INTO "cotas" VALUES(1,2,1);
INSERT INTO "cotas" VALUES(2,1,1);
CREATE TABLE counterparties (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    name       TEXT NOT NULL,   -- as first written: "iFood", "Ronalda"
    slug       TEXT NOT NULL UNIQUE,
    created_at TIMESTAMP NOT NULL DEFAULT (strftime('%Y-%m-%d %H:%M:%f000', 'now'))
);
INSERT INTO "counterparties" VALUES(1,'Imobiliária Sol','imobiliaria sol','2026-12-31 13:09:40.840000');
INSERT INTO "counterparties" VALUES(2,'Energia do Vale','energia do vale','2026-12-31 13:09:40.841000');
INSERT INTO "counterparties" VALUES(3,'Horizonte Azul','horizonte azul','2026-12-31 13:09:40.842000');
INSERT INTO "counterparties" VALUES(4,'Academia Corpo Ativo','academia corpo ativo','2026-12-31 13:09:40.843000');
INSERT INTO "counterparties" VALUES(5,'Sabor Mineiro','sabor mineiro','2026-12-31 13:09:40.851000');
INSERT INTO "counterparties" VALUES(6,'Mercado Bom Cesto','mercado bom cesto','2026-12-31 13:09:40.854000');
INSERT INTO "counterparties" VALUES(7,'Loja Azul','loja azul','2026-12-31 13:09:40.858000');
INSERT INTO "counterparties" VALUES(8,'Escola Lua','escola lua','2026-12-31 13:09:40.862000');
INSERT INTO "counterparties" VALUES(9,'Bar da Lua','bar da lua','2026-12-31 13:09:40.864000');
INSERT INTO "counterparties" VALUES(10,'Cofrinho Lua Azul','cofrinho lua azul','2026-12-31 13:09:40.877000');
INSERT INTO "counterparties" VALUES(12,'iFood','ifood','2026-12-31 13:09:40.916000');
INSERT INTO "counterparties" VALUES(13,'Farmácia Boa Hora','farmacia boa hora','2026-12-31 13:09:41.110000');
INSERT INTO "counterparties" VALUES(14,'Ronalda','ronalda','2026-12-31 13:09:41.132000');
INSERT INTO "counterparties" VALUES(15,'Cinema Lua','cinema lua','2026-12-31 13:09:41.134000');
INSERT INTO "counterparties" VALUES(16,'Padaria','padaria','2026-12-31 13:09:41.135000');
CREATE TABLE devices (
    id           INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id      INTEGER NOT NULL REFERENCES users (id),
    token        TEXT NOT NULL UNIQUE,   -- its hash: the token itself is only on the device
    name         TEXT NOT NULL,          -- what a person knows it by: "Chrome no Android"
    logged_in_at TIMESTAMP NOT NULL,
    last_used_at TIMESTAMP NOT NULL      -- to within an hour
);
INSERT INTO "devices" VALUES(1,1,'818d43d0e1402a67b7fdb38055ae89c170da29feee87eb8e94157ca225625dc2','Chrome no Android','2026-09-01 15:00:00.000000','2026-12-01 15:00:00.000000');
INSERT INTO "devices" VALUES(2,2,'5bd1a11526a7ab204a017f7a3fee133db2e0ee3993a790cf9276d76483591b6a','Chrome no Android','2026-09-01 15:00:00.000000','2026-12-01 15:00:00.000000');
INSERT INTO "devices" VALUES(3,1,'8fc3c600fe0dcefe617c0f7145da0b0881945657a268b99c81cf5a8aca68080c','Chrome no Android','2026-12-20 15:00:00.000000','2026-12-20 15:00:00.000000');
CREATE TABLE document_lines (
    attachment_id  INTEGER NOT NULL REFERENCES documents (attachment_id) ON DELETE CASCADE,
    line           INTEGER NOT NULL,   -- from 1, through the whole document, of those with something in them
    place          JSON NOT NULL,      -- where a person finds it (places.py)
    text           TEXT NOT NULL,
    outcome        TEXT CHECK (outcome IN ('recorded', 'existing', 'nothing', 'pending', 'failed', 'erased')),
    transaction_id INTEGER REFERENCES transactions (id),
    note           TEXT,
    PRIMARY KEY (attachment_id, line),
    CHECK ((outcome IS NOT NULL AND outcome IN ('recorded', 'existing')) = (transaction_id IS NOT NULL))
);
CREATE TABLE documents (
    attachment_id INTEGER PRIMARY KEY REFERENCES attachments (id) ON DELETE CASCADE,
    pages         INTEGER,                      -- NULL: it is of a format without pages
    beyond        JSON NOT NULL DEFAULT '[]',   -- past the limits of one file
    blank         JSON NOT NULL DEFAULT '[]',   -- with nothing on them
    unread        JSON NOT NULL DEFAULT '[]',   -- scanned, and could not be read
    skipped       JSON NOT NULL DEFAULT '[]',   -- scanned, past the most that are read of one file
    stopped       JSON,                         -- from where on nothing was read, when it has no pages
    pictures      INTEGER NOT NULL DEFAULT 0,   -- how many are in a Word document: they are not read
    hidden        JSON NOT NULL DEFAULT '[]',   -- the names of a spreadsheet's hidden sheets: neither are they
    unsolved      JSON NOT NULL DEFAULT '[]'    -- its rows with a formula that was saved without its result
);
CREATE TABLE entry_changes (
    id             INTEGER PRIMARY KEY AUTOINCREMENT,
    transaction_id INTEGER REFERENCES transactions (id) ON DELETE CASCADE,
    purchase_id    INTEGER REFERENCES purchases (id) ON DELETE CASCADE,
    parcela        INTEGER,
    -- 'conferido': an extrato has it too. It may have given it its conta, its amount and its day. When the
    -- conferência is undone: 'desfeito', that was taken back; 'mantido', it was not (`stayed` says why).
    done           TEXT NOT NULL CHECK (done IN (
                       'registrado', 'atualizado', 'excluído', 'restaurado', 'conferido', 'desfeito', 'mantido')),
    user_id        INTEGER REFERENCES users (id),     -- who did it, or asked nheww to; NULL = not known, or nobody
    thread_id      INTEGER REFERENCES threads (id),   -- where nheww did it; NULL = the person, in the app
    conferencia_id INTEGER REFERENCES conferencias (id),   -- or a conferência did it
    fields         JSON NOT NULL DEFAULT '[]',        -- [{"field": "amount", "before": "45.00", "after": "54.00"}]
    -- Of what a conferência did, the rows it wrote, as they are in their tables, by which it is undone (undoing.py):
    -- [{"table", "id", "before": {column: value}, "after"}], only what changed; `before` is null of a row that is new.
    -- NULL: it is no such change, or it was undone.
    touched        JSON,
    at             TIMESTAMP NOT NULL,
    notified       INTEGER NOT NULL DEFAULT 0,
    CHECK ((transaction_id IS NULL) <> (purchase_id IS NULL))
);
INSERT INTO "entry_changes" VALUES(1,1,NULL,NULL,'registrado',1,NULL,NULL,'[]',NULL,'2026-09-03 15:00:00.000000',0);
INSERT INTO "entry_changes" VALUES(2,2,NULL,NULL,'registrado',1,NULL,NULL,'[]',NULL,'2026-09-03 15:00:00.000000',0);
INSERT INTO "entry_changes" VALUES(3,NULL,1,NULL,'registrado',1,NULL,NULL,'[]',NULL,'2026-09-20 15:00:00.000000',0);
INSERT INTO "entry_changes" VALUES(4,NULL,2,NULL,'registrado',2,NULL,NULL,'[]',NULL,'2026-09-20 15:00:00.000000',0);
INSERT INTO "entry_changes" VALUES(5,11,NULL,NULL,'registrado',2,NULL,NULL,'[]',NULL,'2026-09-20 15:00:00.000000',0);
INSERT INTO "entry_changes" VALUES(6,12,NULL,NULL,'registrado',1,NULL,NULL,'[]',NULL,'2026-09-20 15:00:00.000000',0);
INSERT INTO "entry_changes" VALUES(7,13,NULL,NULL,'registrado',1,NULL,NULL,'[]',NULL,'2026-09-20 15:00:00.000000',0);
INSERT INTO "entry_changes" VALUES(8,14,NULL,NULL,'registrado',1,NULL,NULL,'[]',NULL,'2026-09-20 15:00:00.000000',0);
INSERT INTO "entry_changes" VALUES(9,1,NULL,NULL,'atualizado',1,NULL,NULL,'[{"field": "amount", "before": "86.50", "after": "96.50"}, {"field": "category", "before": "Alimentação", "after": "Lazer"}]',NULL,'2026-10-10 15:00:00.000000',0);
INSERT INTO "entry_changes" VALUES(10,1,NULL,NULL,'atualizado',2,NULL,NULL,'[{"field": "description", "before": "Compra", "after": "Almoço de domingo"}, {"field": "category", "before": "Lazer", "after": "Alimentação"}]',NULL,'2026-10-10 15:00:00.000000',0);
INSERT INTO "entry_changes" VALUES(11,15,NULL,NULL,'registrado',1,NULL,NULL,'[]',NULL,'2026-10-10 15:00:00.000000',0);
INSERT INTO "entry_changes" VALUES(12,16,NULL,NULL,'registrado',2,NULL,NULL,'[]',NULL,'2026-10-10 15:00:00.000000',0);
INSERT INTO "entry_changes" VALUES(13,16,NULL,NULL,'atualizado',2,NULL,NULL,'[{"field": "kind", "before": "expense", "after": "transfer"}]',NULL,'2026-10-10 15:00:00.000000',0);
INSERT INTO "entry_changes" VALUES(16,NULL,2,NULL,'atualizado',1,NULL,NULL,'[{"field": "category", "before": "Educação", "after": "Lazer"}]',NULL,'2026-10-10 15:00:00.000000',0);
INSERT INTO "entry_changes" VALUES(17,4,NULL,NULL,'atualizado',1,NULL,NULL,'[{"field": "category", "before": "Casa", "after": "Transporte"}]',NULL,'2026-10-10 15:00:00.000000',0);
INSERT INTO "entry_changes" VALUES(18,18,NULL,NULL,'registrado',1,NULL,NULL,'[]',NULL,'2026-10-10 15:00:00.000000',0);
INSERT INTO "entry_changes" VALUES(19,19,NULL,NULL,'registrado',1,1,NULL,'[]',NULL,'2026-10-10 15:00:00.000000',0);
INSERT INTO "entry_changes" VALUES(20,20,NULL,NULL,'registrado',1,NULL,NULL,'[]',NULL,'2026-11-28 15:00:00.000000',0);
INSERT INTO "entry_changes" VALUES(21,21,NULL,NULL,'registrado',2,NULL,NULL,'[]',NULL,'2026-11-28 15:00:00.000000',0);
INSERT INTO "entry_changes" VALUES(22,22,NULL,NULL,'registrado',1,NULL,NULL,'[]',NULL,'2026-11-28 15:00:00.000000',0);
INSERT INTO "entry_changes" VALUES(23,23,NULL,NULL,'registrado',1,NULL,NULL,'[]',NULL,'2026-11-28 15:00:00.000000',0);
INSERT INTO "entry_changes" VALUES(24,22,NULL,NULL,'conferido',NULL,NULL,1,'[{"field": "amount", "before": "44.00", "after": "45.00"}]','[{"table": "transactions", "id": 22, "before": {"amount_cents": 4400}, "after": {"amount_cents": 4500}}]','2026-11-28 15:00:00.000000',1);
INSERT INTO "entry_changes" VALUES(25,24,NULL,NULL,'registrado',NULL,NULL,1,'[]','[{"table": "transactions", "id": 24, "before": null}]','2026-11-28 15:00:00.000000',1);
INSERT INTO "entry_changes" VALUES(26,23,NULL,NULL,'conferido',NULL,NULL,1,'[{"field": "kind", "before": "expense", "after": "transfer"}, {"field": "category", "before": "Lazer", "after": null}]','[{"table": "transactions", "id": 23, "before": {"kind": "expense", "category_id": 12}, "after": {"kind": "transfer", "category_id": null}}]','2026-11-28 15:00:00.000000',1);
INSERT INTO "entry_changes" VALUES(27,21,NULL,NULL,'atualizado',1,NULL,NULL,'[{"field": "category", "before": "Delivery", "after": "Alimentação"}]',NULL,'2026-11-28 15:00:00.000000',0);
INSERT INTO "entry_changes" VALUES(28,11,NULL,NULL,'atualizado',1,NULL,NULL,'[{"field": "method", "before": "pix", "after": "cash"}]',NULL,'2026-11-28 15:00:00.000000',0);
INSERT INTO "entry_changes" VALUES(29,25,NULL,NULL,'registrado',1,NULL,NULL,'[]',NULL,'2026-12-01 15:00:00.000000',0);
INSERT INTO "entry_changes" VALUES(30,26,NULL,NULL,'registrado',2,NULL,NULL,'[]',NULL,'2026-12-01 15:00:00.000000',0);
INSERT INTO "entry_changes" VALUES(31,27,NULL,NULL,'registrado',1,NULL,NULL,'[]',NULL,'2026-12-01 15:00:00.000000',0);
INSERT INTO "entry_changes" VALUES(32,28,NULL,NULL,'registrado',1,NULL,NULL,'[]',NULL,'2026-12-01 15:00:00.000000',0);
INSERT INTO "entry_changes" VALUES(33,29,NULL,NULL,'registrado',2,NULL,NULL,'[]',NULL,'2026-12-01 15:00:00.000000',0);
CREATE TABLE extratos (
    id             INTEGER PRIMARY KEY AUTOINCREMENT,
    conferencia_id INTEGER NOT NULL REFERENCES conferencias (id) ON DELETE CASCADE,
    attachment_id  INTEGER REFERENCES attachments (id) ON DELETE SET NULL,
    conta_id       INTEGER REFERENCES contas (id),
    -- Of a fatura: its cartão, the month that cartoes.py calls it by, the day it closed, when the file says it, the day it is due,
    -- and whether it was still open when the file was made. The closed one of a month counts, and no open one before it
    -- (faturas.py).
    cartao_id      INTEGER REFERENCES cartoes (id),
    month          TEXT CHECK (month LIKE '____-__'),
    closes         DATE,
    due            DATE,
    is_open        INTEGER NOT NULL DEFAULT 0 CHECK (is_open IN (0, 1)),
    first_day      DATE NOT NULL,
    last_day       DATE NOT NULL,
    -- The balances, in cents: NULL when the file does not say. `opening_cents` may be what the extrato
    -- before it closed with. Whether the sum is right is worked out (conferencias.py).
    opening_cents  INTEGER,
    closing_cents  INTEGER,
    unread         INTEGER NOT NULL DEFAULT 0,  -- rows of an OFX with no day or amount that could be read
    -- What else was not read, as the page says it: [{"says", "lines"}] (reading.py).
    missed         JSON NOT NULL DEFAULT '[]',
    -- The last day that it has whole: the one on which the file was made is not. Before `first_day`: none is.
    whole_until    DATE NOT NULL,
    held           INTEGER NOT NULL DEFAULT 0,  -- its sum is wrong and nobody said to go on: nothing of it is compared
    compared       INTEGER NOT NULL DEFAULT 0,  -- nheww went through all of it: until then a person can take it out
    CHECK ((conta_id IS NULL) <> (cartao_id IS NULL)),
    CHECK ((cartao_id IS NULL) = (month IS NULL))
);
INSERT INTO "extratos" VALUES(1,1,1,1,NULL,NULL,NULL,NULL,0,'2026-11-01','2026-11-30',NULL,100000,0,'[]','2026-11-27',0,1);
CREATE TABLE fatura_notices (
    cartao_id INTEGER NOT NULL REFERENCES cartoes (id) ON DELETE CASCADE,
    month     TEXT NOT NULL CHECK (month LIKE '____-__'),
    PRIMARY KEY (cartao_id, month)
);
CREATE TABLE files (
    file    TEXT PRIMARY KEY,    -- its name, as in attachments
    kind    TEXT NOT NULL,       -- these two as well
    format  TEXT,
    size    INTEGER NOT NULL,    -- bytes
    width   INTEGER,             -- of a picture
    height  INTEGER,
    seconds INTEGER,             -- of an audio
    kept_at TIMESTAMP NOT NULL   -- when it last arrived
);
INSERT INTO "files" VALUES('c0e5c05079cd8278015906ac019d77cef814ddffa370dd37532cb8c91f94320a.ofx','document','ofx',812,NULL,NULL,NULL,'2026-11-28 15:00:00.000000');
CREATE TABLE fixo_offers (
    message_id INTEGER PRIMARY KEY REFERENCES messages (id),
    what       TEXT NOT NULL CHECK (what IN ('create', 'change', 'end')),
    fixo_id    INTEGER REFERENCES fixos (id) ON DELETE CASCADE,
    month      TEXT NOT NULL CHECK (month LIKE '____-__'),  -- from which on
    terms      JSON,                                        -- how it is to be; NULL to end it
    CHECK ((what = 'create') = (fixo_id IS NULL)),
    CHECK ((what = 'end') = (terms IS NULL))
);
INSERT INTO "fixo_offers" VALUES(73,'create',NULL,'2026-12','{"name": "Internet", "counterparty": "Rede Clara", "day": 12, "cents": 11990, "varies": false, "kind": "expense", "category": "Contas"}');
INSERT INTO "fixo_offers" VALUES(76,'change',1,'2027-03','{"cents": 270000}');
CREATE TABLE fixo_terms (
    fixo_id         INTEGER NOT NULL REFERENCES fixos (id) ON DELETE CASCADE,
    month           TEXT NOT NULL CHECK (month LIKE '____-__'),
    name            TEXT NOT NULL,       -- as the casa calls it: "Aluguel"
    counterparty_id INTEGER NOT NULL REFERENCES counterparties (id),
    category_id     INTEGER REFERENCES categories (id),
    -- As it was said. A month without that day has it on its last one.
    day             INTEGER NOT NULL CHECK (day BETWEEN 1 AND 31),
    amount_cents    INTEGER NOT NULL CHECK (amount_cents > 0),
    -- The amount is another one every month: this is what it is about, until one was paid.
    varies          INTEGER NOT NULL DEFAULT 0 CHECK (varies IN (0, 1)),
    -- Of one that varies: the month from which somebody said what it is about. What was paid since then is
    -- a better estimate, also after its day, name or categoria changed. NULL: the month of the row.
    said_in         TEXT CHECK (said_in LIKE '____-__'),
    PRIMARY KEY (fixo_id, month)
);
INSERT INTO "fixo_terms" VALUES(1,'2026-09','Aluguel',1,4,5,240000,0,NULL);
INSERT INTO "fixo_terms" VALUES(2,'2026-09','Luz',2,5,10,21000,1,NULL);
INSERT INTO "fixo_terms" VALUES(3,'2026-09','Salário',3,NULL,5,520000,0,NULL);
INSERT INTO "fixo_terms" VALUES(4,'2026-09','Academia',4,7,12,9000,0,NULL);
INSERT INTO "fixo_terms" VALUES(1,'2026-12','Aluguel',1,11,5,260000,0,NULL);
CREATE TABLE fixos (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    kind       TEXT NOT NULL CHECK (kind IN ('expense', 'income')),
    first      TEXT NOT NULL CHECK (first LIKE '____-__'),
    -- The last month of one that ended; NULL while it goes on. Before `first`: it never gave any.
    last       TEXT CHECK (last LIKE '____-__'),
    created_by INTEGER REFERENCES users (id),
    created_at TIMESTAMP NOT NULL
);
INSERT INTO "fixos" VALUES(1,'expense','2026-09',NULL,1,'2026-09-03 15:00:00.000000');
INSERT INTO "fixos" VALUES(2,'expense','2026-09',NULL,1,'2026-09-03 15:00:00.000000');
INSERT INTO "fixos" VALUES(3,'income','2026-09',NULL,1,'2026-09-03 15:00:00.000000');
INSERT INTO "fixos" VALUES(4,'expense','2026-09','2027-01',1,'2026-09-03 15:00:00.000000');
CREATE TABLE former_categories (
    slug        TEXT PRIMARY KEY,
    category_id INTEGER NOT NULL REFERENCES categories (id) ON DELETE CASCADE
);
INSERT INTO "former_categories" VALUES('restaurantes',2);
INSERT INTO "former_categories" VALUES('bares',12);
CREATE TABLE inbox (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id     INTEGER NOT NULL REFERENCES users (id),
    message_id  INTEGER REFERENCES messages (id),   -- of a tap, NULL until it is worked on
    payload     JSON NOT NULL,         -- the event as received (models.Inbound)
    status      TEXT NOT NULL DEFAULT 'queued' CHECK (status IN ('queued', 'done', 'failed')),
    thread_id   INTEGER REFERENCES threads (id),
    route       TEXT CHECK (route IN ('new', 'continuation', 'quiet')),
    routed_by   TEXT,                  -- which rule decided, 'model', or 'run' (it left by itself)
    -- Of the first step (router.py), which is no run and is not in `runs`.
    prompt_tokens     INTEGER NOT NULL DEFAULT 0,
    completion_tokens INTEGER NOT NULL DEFAULT 0,
    -- One that has to wait before it is tried again: not before this moment, for the time after this
    -- many. The person's other events go on meanwhile.
    not_before  TIMESTAMP,
    tries       INTEGER NOT NULL DEFAULT 0,
    -- How many times nheww began to work on it and was ended in the middle, by the event itself or by
    -- anything else (Engine._work). One that did not end nheww takes its own time back.
    begun       INTEGER NOT NULL DEFAULT 0,
    -- What the others were told of: 0, nothing yet; 1, all of it; 2, the message by itself, because nheww
    -- was taking long over it: what it comes to is still to be told. It is marked before anything is
    -- sent, here and wherever a table has it, so that a stop in between loses a notification and never
    -- repeats one.
    notified    INTEGER NOT NULL DEFAULT 0,
    -- They were told of a message that was then deleted, and the notification may still be on a screen:
    -- it is to be replaced by one without the words.
    recall      INTEGER NOT NULL DEFAULT 0,
    received_at TIMESTAMP NOT NULL DEFAULT (strftime('%Y-%m-%d %H:%M:%f000', 'now')),
    finished_at TIMESTAMP
);
INSERT INTO "inbox" VALUES(1,1,29,'{"key": "message-0008", "text": "almoço 45 no Sabor Mineiro no pix", "attachments": [], "reply_to": null, "asked": null, "button": null, "sent_at": null}','done',1,'new','model',50,5,NULL,0,1,0,0,'2026-10-10 15:00:00.000000','2026-10-10 15:00:00.000000');
INSERT INTO "inbox" VALUES(2,1,41,'{"key": "message-1", "text": "", "attachments": [{"kind": "document", "file": "c0e5c05079cd8278015906ac019d77cef814ddffa370dd37532cb8c91f94320a.ofx", "duration": null, "name": null, "original": null, "format": "ofx"}], "reply_to": null, "asked": null, "button": null, "sent_at": null}','done',NULL,NULL,NULL,0,0,NULL,0,1,0,0,'2026-11-28 15:00:00.000000','2026-11-28 15:00:00.000000');
INSERT INTO "inbox" VALUES(3,1,67,'{"key": "message-0017", "text": "paguei 90 no restaurante", "attachments": [], "reply_to": null, "asked": null, "button": null, "sent_at": null}','done',2,'new','model',50,5,NULL,0,1,0,0,'2026-12-01 15:00:00.000000','2026-12-01 15:00:00.000000');
INSERT INTO "inbox" VALUES(4,2,69,'{"key": "message-0018", "text": "paguei 150 pra Ronalda", "attachments": [], "reply_to": null, "asked": null, "button": null, "sent_at": null}','done',3,'new','model',50,5,NULL,0,1,0,0,'2026-12-01 15:00:00.000000','2026-12-01 15:00:00.000000');
INSERT INTO "inbox" VALUES(5,1,71,'{"key": "message-0019", "text": "internet 119,90 todo dia 12", "attachments": [], "reply_to": null, "asked": null, "button": null, "sent_at": null}','done',4,'new','model',50,5,NULL,0,1,0,0,'2026-12-01 15:00:00.000000','2026-12-01 15:00:00.000000');
INSERT INTO "inbox" VALUES(6,2,74,'{"key": "message-0020", "text": "o aluguel vai pra 2.700 em março", "attachments": [], "reply_to": null, "asked": null, "button": null, "sent_at": null}','done',5,'new','model',50,5,NULL,0,1,0,0,'2026-12-01 15:00:00.000000','2026-12-01 15:00:00.000000');
CREATE TABLE jobs (
    name     TEXT PRIMARY KEY,
    last_key TEXT NOT NULL,
    ran_at   TIMESTAMP NOT NULL DEFAULT (strftime('%Y-%m-%d %H:%M:%f000', 'now'))
);
INSERT INTO "jobs" VALUES('balance-read','2026-12-01T12:00:00-03:00','2026-12-01 15:00:00.000000');
INSERT INTO "jobs" VALUES('balance','enough','2026-12-31 13:09:40.836000');
CREATE TABLE merge_offers (
    message_id INTEGER PRIMARY KEY REFERENCES messages (id),
    source_id  INTEGER NOT NULL REFERENCES categories (id) ON DELETE CASCADE,
    target_id  INTEGER NOT NULL REFERENCES categories (id) ON DELETE CASCADE
);
CREATE TABLE messages (
    id             INTEGER PRIMARY KEY AUTOINCREMENT,
    changed        INTEGER NOT NULL,
    -- Its order within its thread. What a person sends takes its place in the conversa at
    -- once, but may wait in the queue: in its subject it comes after what nheww said meanwhile.
    turn           INTEGER NOT NULL,
    thread_id      INTEGER REFERENCES threads (id),   -- NULL until routed, or about no subject
    direction      TEXT NOT NULL CHECK (direction IN ('in', 'out')),
    -- Who wrote it (in); whom it is for, or who did what it tells (out). NULL = everyone.
    user_id        INTEGER REFERENCES users (id),
    kind           TEXT NOT NULL CHECK (kind IN (
                       'text', 'media', 'button', 'question', 'entry', 'file', 'notice')),
    text           TEXT,      -- plain when a person wrote it, light HTML when nheww did
    reply_to       INTEGER REFERENCES messages (id),
    transaction_id INTEGER REFERENCES transactions (id),
    -- Of one in parcelas: the whole purchase is shown, or that parcela alone.
    whole          INTEGER NOT NULL DEFAULT 1 CHECK (whole IN (0, 1)),
    done           TEXT,
    attachment_id  INTEGER REFERENCES attachments (id),
    device_key     TEXT,      -- made on the device that sent it, so that sending again adds nothing
    -- The atalho it came through; NULL: the app. It is no reference, because the message stays when the
    -- atalho goes.
    atalho         INTEGER,
    created_at     TIMESTAMP NOT NULL DEFAULT (strftime('%Y-%m-%d %H:%M:%f000', 'now')),
    -- When the person who wrote it deleted it. Its row stays: it keeps the place, by which it is known
    -- how far people have read, and the device's key, so that it cannot be sent again. Nothing of what
    -- it said is in any table (deletion.py).
    deleted_at     TIMESTAMP,
    CHECK ((kind = 'entry') = (done IS NOT NULL)),
    CHECK (kind <> 'entry' OR transaction_id IS NOT NULL)
);
INSERT INTO "messages" VALUES(1,1,1,NULL,'out',1,'notice','Ana guardou R$ 300,00 na meta Viagem, em 03/09/2026.',NULL,NULL,1,NULL,NULL,NULL,NULL,'2026-09-03 15:00:00.000000',NULL);
INSERT INTO "messages" VALUES(2,52,2,NULL,'out',1,'entry',NULL,NULL,1,0,'registrado',NULL,'formulario-0000',NULL,'2026-09-03 15:00:00.000000',NULL);
INSERT INTO "messages" VALUES(3,3,3,NULL,'out',1,'entry',NULL,NULL,2,0,'registrado',NULL,'formulario-0001',NULL,'2026-09-03 15:00:00.000000',NULL);
INSERT INTO "messages" VALUES(4,11,4,NULL,'out',1,'entry',NULL,NULL,12,1,'registrado',NULL,NULL,NULL,'2026-09-20 15:00:00.000000',NULL);
INSERT INTO "messages" VALUES(5,13,5,NULL,'out',1,'entry',NULL,NULL,14,1,'registrado',NULL,NULL,NULL,'2026-09-20 15:00:00.000000',NULL);
INSERT INTO "messages" VALUES(6,12,6,NULL,'out',1,'entry',NULL,NULL,13,1,'registrado',NULL,NULL,NULL,'2026-09-20 15:00:00.000000',NULL);
INSERT INTO "messages" VALUES(7,64,7,NULL,'out',NULL,'text','Academia, previsto para 12/09: não teve em setembro',NULL,NULL,1,NULL,NULL,NULL,NULL,'2026-09-20 15:00:00.000000',NULL);
INSERT INTO "messages" VALUES(8,26,8,NULL,'out',1,'entry',NULL,NULL,3,1,'registrado',NULL,'formulario-0002',NULL,'2026-09-20 15:00:00.000000',NULL);
INSERT INTO "messages" VALUES(9,25,9,NULL,'out',2,'entry',NULL,NULL,8,1,'registrado',NULL,'formulario-0003',NULL,'2026-09-20 15:00:00.000000',NULL);
INSERT INTO "messages" VALUES(10,57,10,NULL,'out',2,'entry',NULL,NULL,11,0,'registrado',NULL,'formulario-0004',NULL,'2026-09-20 15:00:00.000000',NULL);
INSERT INTO "messages" VALUES(15,28,15,NULL,'out',1,'entry',NULL,NULL,18,1,'registrado',NULL,NULL,NULL,'2026-10-10 15:00:00.000000',NULL);
INSERT INTO "messages" VALUES(16,16,16,NULL,'out',NULL,'text','Salário, R$ 5.200,00, previsto para 05/10',NULL,NULL,1,NULL,NULL,NULL,NULL,'2026-10-10 15:00:00.000000',NULL);
INSERT INTO "messages" VALUES(17,17,17,NULL,'out',NULL,'text','Luz, cerca de R$ 198,40, previsto para 10/10',NULL,NULL,1,NULL,NULL,NULL,NULL,'2026-10-10 15:00:00.000000',NULL);
INSERT INTO "messages" VALUES(20,20,20,NULL,'out',1,'entry',NULL,NULL,15,0,'registrado',NULL,'formulario-0005',NULL,'2026-10-10 15:00:00.000000',NULL);
INSERT INTO "messages" VALUES(21,22,21,NULL,'out',2,'entry',NULL,NULL,16,0,'registrado',NULL,'formulario-0006',NULL,'2026-10-10 15:00:00.000000',NULL);
INSERT INTO "messages" VALUES(23,31,23,NULL,'out',2,'notice','O lançamento que estava aqui foi excluído e apagado de vez.',NULL,NULL,0,NULL,NULL,'formulario-0007',NULL,'2026-10-10 15:00:00.000000',NULL);
INSERT INTO "messages" VALUES(29,29,30,1,'in',1,'text','almoço 45 no Sabor Mineiro no pix',NULL,NULL,1,NULL,NULL,'message-0008',NULL,'2026-10-10 15:00:00.000000',NULL);
INSERT INTO "messages" VALUES(30,53,30,1,'out',1,'entry',NULL,NULL,19,1,'registrado',NULL,NULL,NULL,'2026-10-10 15:00:00.000000',NULL);
INSERT INTO "messages" VALUES(32,65,32,NULL,'out',NULL,'text','Academia, R$ 90,00, previsto para 12/10',NULL,NULL,1,NULL,NULL,NULL,NULL,'2026-11-28 15:00:00.000000',NULL);
INSERT INTO "messages" VALUES(33,33,33,NULL,'out',NULL,'text','Aluguel, R$ 2.400,00, previsto para 05/11',NULL,NULL,1,NULL,NULL,NULL,NULL,'2026-11-28 15:00:00.000000',NULL);
INSERT INTO "messages" VALUES(34,34,34,NULL,'out',NULL,'text','Salário, R$ 5.200,00, previsto para 05/11',NULL,NULL,1,NULL,NULL,NULL,NULL,'2026-11-28 15:00:00.000000',NULL);
INSERT INTO "messages" VALUES(35,35,35,NULL,'out',NULL,'text','Luz, cerca de R$ 198,40, previsto para 10/11',NULL,NULL,1,NULL,NULL,NULL,NULL,'2026-11-28 15:00:00.000000',NULL);
INSERT INTO "messages" VALUES(36,66,36,NULL,'out',NULL,'text','Academia, R$ 90,00, previsto para 12/11',NULL,NULL,1,NULL,NULL,NULL,NULL,'2026-11-28 15:00:00.000000',NULL);
INSERT INTO "messages" VALUES(37,37,37,NULL,'out',1,'entry',NULL,NULL,20,0,'registrado',NULL,'formulario-0009',NULL,'2026-11-28 15:00:00.000000',NULL);
INSERT INTO "messages" VALUES(38,56,38,NULL,'out',2,'entry',NULL,NULL,21,0,'registrado',NULL,'formulario-0010',NULL,'2026-11-28 15:00:00.000000',NULL);
INSERT INTO "messages" VALUES(39,54,39,NULL,'out',1,'entry',NULL,NULL,22,0,'registrado',NULL,'formulario-0011',NULL,'2026-11-28 15:00:00.000000',NULL);
INSERT INTO "messages" VALUES(40,51,40,NULL,'out',1,'entry',NULL,NULL,23,0,'registrado',NULL,'formulario-0012',NULL,'2026-11-28 15:00:00.000000',NULL);
INSERT INTO "messages" VALUES(41,41,41,NULL,'in',1,'media',NULL,NULL,NULL,1,NULL,NULL,'message-1',NULL,'2026-11-28 15:00:00.000000',NULL);
INSERT INTO "messages" VALUES(42,59,42,NULL,'out',1,'notice','Conferência de extratos: Nubank da Ana, de 01/11 a 30/11, 2 movimentações.',41,NULL,1,NULL,NULL,NULL,NULL,'2026-11-28 15:00:00.000000',NULL);
INSERT INTO "messages" VALUES(60,60,60,NULL,'out',1,'entry',NULL,NULL,25,0,'registrado',NULL,'formulario-0013',NULL,'2026-12-01 15:00:00.000000',NULL);
INSERT INTO "messages" VALUES(61,61,61,NULL,'out',2,'entry',NULL,NULL,26,0,'registrado',NULL,'formulario-0014',NULL,'2026-12-01 15:00:00.000000',NULL);
INSERT INTO "messages" VALUES(62,62,62,NULL,'out',1,'entry',NULL,NULL,27,0,'registrado',NULL,'formulario-0015',NULL,'2026-12-01 15:00:00.000000',NULL);
INSERT INTO "messages" VALUES(63,63,63,NULL,'out',1,'entry',NULL,NULL,28,0,'registrado',NULL,'formulario-0016',NULL,'2026-12-01 15:00:00.000000',NULL);
INSERT INTO "messages" VALUES(67,67,68,2,'in',1,'text','paguei 90 no restaurante',NULL,NULL,1,NULL,NULL,'message-0017',NULL,'2026-12-01 15:00:00.000000',NULL);
INSERT INTO "messages" VALUES(68,68,68,2,'out',1,'question','Como você pagou?',67,NULL,1,NULL,NULL,NULL,NULL,'2026-12-01 15:00:00.000000',NULL);
INSERT INTO "messages" VALUES(69,69,70,3,'in',2,'text','paguei 150 pra Ronalda',NULL,NULL,1,NULL,NULL,'message-0018',NULL,'2026-12-01 15:00:00.000000',NULL);
INSERT INTO "messages" VALUES(70,70,70,3,'out',2,'question','Foi com o quê?',69,NULL,1,NULL,NULL,NULL,NULL,'2026-12-01 15:00:00.000000',NULL);
INSERT INTO "messages" VALUES(71,71,72,4,'in',1,'text','internet 119,90 todo dia 12',NULL,NULL,1,NULL,NULL,'message-0019',NULL,'2026-12-01 15:00:00.000000',NULL);
INSERT INTO "messages" VALUES(72,72,72,4,'out',1,'text','É só confirmar no botão abaixo.',71,NULL,1,NULL,NULL,NULL,NULL,'2026-12-01 15:00:00.000000',NULL);
INSERT INTO "messages" VALUES(73,73,73,4,'out',1,'text','Criar o fixo Internet? R$ 119,90 todo dia 12 para Rede Clara, em Contas, a partir de dezembro de 2026.',NULL,NULL,1,NULL,NULL,NULL,NULL,'2026-12-01 15:00:00.000000',NULL);
INSERT INTO "messages" VALUES(74,74,75,5,'in',2,'text','o aluguel vai pra 2.700 em março',NULL,NULL,1,NULL,NULL,'message-0020',NULL,'2026-12-01 15:00:00.000000',NULL);
INSERT INTO "messages" VALUES(75,75,75,5,'out',2,'text','É só confirmar no botão abaixo.',74,NULL,1,NULL,NULL,NULL,NULL,'2026-12-01 15:00:00.000000',NULL);
INSERT INTO "messages" VALUES(76,76,76,5,'out',2,'text','Mudar o fixo Aluguel? Fica assim: R$ 2.700,00 todo dia 5 para Imobiliária Sol, em Outros, a partir de março de 2027.',NULL,NULL,1,NULL,NULL,NULL,NULL,'2026-12-01 15:00:00.000000',NULL);
CREATE TABLE metas (
    id           INTEGER PRIMARY KEY AUTOINCREMENT,
    name         TEXT NOT NULL,
    slug         TEXT NOT NULL,
    amount_cents INTEGER NOT NULL CHECK (amount_cents > 0),
    until        DATE,                            -- the day it is for, if they said one
    revision     INTEGER NOT NULL DEFAULT 1,
    changed_by   INTEGER REFERENCES users (id),
    -- The item of the conversa that says that the amount was reached, which is said once.
    announced_in INTEGER REFERENCES messages (id),
    -- When a person removed it. The row stays, because what was put in it counts in the months it happened.
    removed_at   TIMESTAMP
);
INSERT INTO "metas" VALUES(1,'Viagem','viagem',500000,'2027-07-31',1,1,NULL,NULL);
CREATE TABLE movimentos (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    extrato_id  INTEGER NOT NULL REFERENCES extratos (id) ON DELETE CASCADE,
    occurred_on DATE NOT NULL,      -- the day the bank entered it
    cents       INTEGER NOT NULL CHECK (typeof(cents) = 'integer' AND cents <> 0),   -- below 0: it went out
    text        TEXT NOT NULL,      -- the bank's words, without what is of nobody else's business (extrato.masked, recognising.hidden)
    -- And without what is another one each time (bankwords.called), '' when they name nobody. What the lançamentos with
    -- the same one were tells who that is and what it is for: nothing else has to be kept with a contraparte.
    called      TEXT NOT NULL,
    bank_key    TEXT,               -- the bank's own name for it, which it may repeat or give to another
    -- On a fatura: the last four digits of the card it was made with, and which parcela it is, of how many.
    digits      TEXT,
    parcela     INTEGER,
    parcelas    INTEGER CHECK ((parcelas IS NULL) = (parcela IS NULL)),
    -- What was written with the extrato said to leave it out: from the start it is a movimento that people took out
    -- (conciliacoes, of no lançamento), and it is in the sum.
    left_out    INTEGER NOT NULL DEFAULT 0,
    -- The movimento of another extrato of this conferência that this one is as well (Conferencias._count). That one is
    -- compared, asked about and shown, and this one is not.
    same_as     INTEGER REFERENCES movimentos (id) ON DELETE SET NULL
);
INSERT INTO "movimentos" VALUES(1,1,'2026-11-05',-4500,'Compra no débito - SABOR MINEIRO','compra no debito sabor mineiro','a1',NULL,NULL,NULL,0,NULL);
INSERT INTO "movimentos" VALUES(2,1,'2026-11-06',-3290,'Compra no débito - FARMACIA BOA HORA','compra no debito farmacia boa hora','a2',NULL,NULL,NULL,0,NULL);
CREATE TABLE not_come (
    id             INTEGER PRIMARY KEY AUTOINCREMENT,
    extrato_id     INTEGER NOT NULL REFERENCES extratos (id) ON DELETE CASCADE,
    transaction_id INTEGER NOT NULL REFERENCES transactions (id) ON DELETE CASCADE,   -- the parcela
    round          INTEGER,   -- as in pending_entries
    -- What was said of it before the last question: it was paid before, and that goes for this one alone or for all that are left.
    ahead          TEXT CHECK (ahead IN ('asked', 'one', 'rest')),
    said           TEXT CHECK (said IN ('later', 'ahead', 'cancelled')),   -- NULL: it waits for an answer
    said_by        INTEGER REFERENCES users (id),
    UNIQUE (extrato_id, transaction_id)
);
CREATE TABLE notes (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    text       TEXT NOT NULL,
    created_by INTEGER REFERENCES users (id),
    created_at TIMESTAMP NOT NULL DEFAULT (strftime('%Y-%m-%d %H:%M:%f000', 'now'))
);
CREATE TABLE pages_read (
    attachment_id INTEGER NOT NULL REFERENCES attachments (id) ON DELETE CASCADE,
    page          INTEGER NOT NULL,   -- from 1
    text          TEXT,               -- NULL: the model could not read it. Empty: nothing is written on it
    PRIMARY KEY (attachment_id, page)
);
CREATE TABLE pending_entries (
    id             INTEGER PRIMARY KEY AUTOINCREMENT,
    -- Its line: an item of the conversa, which stays where it is and shows what became of it. One that an
    -- extrato told has none, and is on the page of the conferência.
    message_id     INTEGER UNIQUE REFERENCES messages (id),
    thread_id      INTEGER REFERENCES threads (id),
    -- Of one that an extrato told: the movimento, why a person has to say what it is (conferencias.Why), and the
    -- lançamentos it may be, by number.
    movimento_id   INTEGER UNIQUE REFERENCES movimentos (id) ON DELETE CASCADE,
    why            TEXT,
    may_be         JSON NOT NULL DEFAULT '[]',
    -- In which round its conferência first asked it, from 1: what an extrato that joins brings is asked after what was asked
    -- before. NULL: not yet.
    round          INTEGER,
    not_these      JSON NOT NULL DEFAULT '[]',   -- the lançamentos that a person said it is not
    -- A later extrato has the same movimento, and people are asked there. If that one is undone they are asked here again.
    asked_by       INTEGER REFERENCES movimentos (id) ON DELETE SET NULL,
    draft          JSON NOT NULL,       -- what is known of it, and always its day
    told_by        INTEGER REFERENCES users (id),
    told_at        TIMESTAMP NOT NULL,  -- when the message that told it was sent
    status         TEXT NOT NULL DEFAULT 'open' CHECK (status IN ('open', 'recorded', 'discarded')),
    transaction_id INTEGER REFERENCES transactions (id) ON DELETE SET NULL,
    settled_by     INTEGER REFERENCES users (id),
    settled_from   INTEGER REFERENCES messages (id),  -- the message that settled it, if one did
    -- The number the conversa's sequence was at. A message placed before it was sent by someone
    -- who still saw it waiting.
    settled        INTEGER,
    CHECK ((status = 'open') = (settled IS NULL)),
    CHECK (movimento_id IS NOT NULL OR (message_id IS NOT NULL AND thread_id IS NOT NULL)),
    CHECK ((movimento_id IS NULL) = (why IS NULL))
);
INSERT INTO "pending_entries" VALUES(1,68,2,NULL,NULL,'[]',NULL,'[]',NULL,'{"installments": null, "amount_is": null, "installment": null, "installments_left": null, "purchase_date": null, "kind": "expense", "amount": "90.00", "description": null, "date": "2026-12-01", "time": null, "person": null, "counterparty": "Sabor Mineiro", "category": "Alimentação", "method": null, "card": null, "account": null, "to_account": null, "notes": null, "currency": "BRL"}',1,'2026-12-01 15:00:00.000000','open',NULL,NULL,NULL,NULL);
INSERT INTO "pending_entries" VALUES(2,70,3,NULL,NULL,'[]',NULL,'[]',NULL,'{"installments": null, "amount_is": null, "installment": null, "installments_left": null, "purchase_date": null, "kind": "expense", "amount": "150.00", "description": null, "date": "2026-12-01", "time": null, "person": null, "counterparty": "Ronalda", "category": null, "method": null, "card": null, "account": null, "to_account": null, "notes": null, "currency": "BRL"}',2,'2026-12-01 15:00:00.000000','open',NULL,NULL,NULL,NULL);
CREATE TABLE previstos (
    fixo_id        INTEGER NOT NULL REFERENCES fixos (id) ON DELETE CASCADE,
    month          TEXT NOT NULL CHECK (month LIKE '____-__'),
    transaction_id INTEGER REFERENCES transactions (id) ON DELETE SET NULL,
    dismissed      INTEGER NOT NULL DEFAULT 0 CHECK (dismissed IN (0, 1)),
    settled_by     INTEGER REFERENCES users (id),   -- who confirmed or dismissed it last
    -- Its line in the conversa, until it is the line of its lançamento.
    message_id     INTEGER UNIQUE REFERENCES messages (id),
    shown          INTEGER NOT NULL DEFAULT 0,      -- it was put in the conversa, which is done once
    notified       INTEGER NOT NULL DEFAULT 0,      -- people were told that it is due, likewise
    PRIMARY KEY (fixo_id, month),
    CHECK (NOT dismissed OR transaction_id IS NULL)
);
INSERT INTO "previstos" VALUES(1,'2026-09',12,0,1,NULL,1,0);
INSERT INTO "previstos" VALUES(3,'2026-09',14,0,1,NULL,1,0);
INSERT INTO "previstos" VALUES(2,'2026-09',13,0,1,NULL,1,0);
INSERT INTO "previstos" VALUES(4,'2026-09',NULL,1,1,7,1,0);
INSERT INTO "previstos" VALUES(1,'2026-10',18,0,1,NULL,1,0);
INSERT INTO "previstos" VALUES(3,'2026-10',NULL,0,NULL,16,1,0);
INSERT INTO "previstos" VALUES(2,'2026-10',NULL,0,NULL,17,1,1);
INSERT INTO "previstos" VALUES(4,'2026-10',NULL,0,NULL,32,1,0);
INSERT INTO "previstos" VALUES(1,'2026-11',NULL,0,NULL,33,1,0);
INSERT INTO "previstos" VALUES(3,'2026-11',NULL,0,NULL,34,1,0);
INSERT INTO "previstos" VALUES(2,'2026-11',NULL,0,NULL,35,1,0);
INSERT INTO "previstos" VALUES(4,'2026-11',NULL,0,NULL,36,1,0);
CREATE TABLE purchases (
    id           INTEGER PRIMARY KEY AUTOINCREMENT,
    -- How many it was divided into, whichever of them are recorded: the 10 of "2 de 10". One, when it
    -- turned out not to be in parcelas after all.
    parcelas     INTEGER NOT NULL CHECK (parcelas BETWEEN 1 AND 120),
    -- When it was made: the month and the day of the first parcela. A month without that day has the
    -- parcela on its last one, and the next go back to it: so it is kept, and not worked out.
    month        TEXT NOT NULL CHECK (month LIKE '____-__'),
    day_of_month INTEGER NOT NULL CHECK (day_of_month BETWEEN 1 AND 31),
    -- Numbers of lançamentos that were parcelas of it and are gone (it has fewer now, or one was erased
    -- for good), for what still names them to be erased with the purchase.
    former       JSON NOT NULL DEFAULT '[]'
);
INSERT INTO "purchases" VALUES(1,5,'2026-09',18,'[]');
INSERT INTO "purchases" VALUES(2,3,'2026-09',19,'[]');
CREATE TABLE push_key (
    id      INTEGER PRIMARY KEY CHECK (id = 1),
    private TEXT NOT NULL
);
CREATE TABLE push_subscriptions (
    device_id INTEGER PRIMARY KEY REFERENCES devices (id) ON DELETE CASCADE,
    address   TEXT NOT NULL UNIQUE,
    p256dh    TEXT NOT NULL,
    auth      TEXT NOT NULL
);
CREATE TABLE questions (
    id             INTEGER PRIMARY KEY AUTOINCREMENT,
    thread_id      INTEGER NOT NULL REFERENCES threads (id),
    message_id     INTEGER REFERENCES messages (id),        -- its item in the conversa
    transaction_id INTEGER REFERENCES transactions (id),    -- the lançamento it is about
    pending_id     INTEGER REFERENCES pending_entries (id), -- or the pending entry
    text           TEXT NOT NULL,
    options        JSON NOT NULL DEFAULT '[]',
    new_category   TEXT,   -- the name of a categoria that is not on the list and that an option creates
    status         TEXT NOT NULL DEFAULT 'open' CHECK (status IN ('open', 'answered', 'expired')),
    answer         TEXT,
    answered_in    INTEGER REFERENCES messages (id),
    asked_at       TIMESTAMP NOT NULL DEFAULT (strftime('%Y-%m-%d %H:%M:%f000', 'now')),
    answered_at    TIMESTAMP,
    reminded       INTEGER NOT NULL DEFAULT 0   -- the one reminder of a question nobody answered
);
INSERT INTO "questions" VALUES(1,2,68,NULL,1,'Como você pagou?','["Pix"]',NULL,'open',NULL,NULL,'2026-12-01 15:00:00.000000',NULL,0);
INSERT INTO "questions" VALUES(2,3,70,NULL,2,'Foi com o quê?','["Pix"]',NULL,'open',NULL,NULL,'2026-12-01 15:00:00.000000',NULL,0);
CREATE TABLE reactions (
    id         INTEGER PRIMARY KEY,   -- in the order people first reacted
    message_id INTEGER NOT NULL REFERENCES messages (id) ON DELETE CASCADE,
    user_id    INTEGER NOT NULL REFERENCES users (id),
    emoji      TEXT,
    at         TIMESTAMP NOT NULL,    -- when it last changed
    notified   INTEGER NOT NULL DEFAULT 0,
    UNIQUE (message_id, user_id)
);
CREATE TABLE reading_lines (
    reading_id    INTEGER NOT NULL REFERENCES readings (id) ON DELETE CASCADE,
    line          INTEGER NOT NULL,     -- from 1
    place         JSON NOT NULL,        -- as in document_lines
    text          TEXT NOT NULL,
    width         INTEGER,              -- of a row: how many cells the heading over it has
    cells         JSON,                 -- and its own
    outcome       TEXT CHECK (outcome IN ('movimento', 'nothing', 'lost')),   -- NULL: still to be read
    -- The first line of the movimento, which has the rest of it.
    of            INTEGER,
    occurred_on   DATE,
    cents         INTEGER,
    called        TEXT,
    bank_key      TEXT,
    PRIMARY KEY (reading_id, line)
) WITHOUT ROWID;
CREATE TABLE readings (
    id             INTEGER PRIMARY KEY AUTOINCREMENT,
    attachment_id  INTEGER NOT NULL REFERENCES attachments (id) ON DELETE CASCADE,
    conferencia_id INTEGER NOT NULL REFERENCES conferencias (id) ON DELETE CASCADE,
    sure           INTEGER NOT NULL,            -- 0: a person is asked whether it is an extrato
    conta_id       INTEGER REFERENCES contas (id),
    cartao_id      INTEGER REFERENCES cartoes (id),   -- of a fatura (`proposed.of` says that it is one)
    -- While there is neither: the ones it may be of, which a person is asked. []: it is of none that is registered, and people are
    -- offered the form of a new one, with what the file says (`proposed`, recognising.Proposed). Nothing but that form gets it.
    may_be         JSON NOT NULL DEFAULT '[]',
    proposed       JSON NOT NULL,
    called         TEXT NOT NULL DEFAULT '',    -- the bank, and the last digits of its number, as far as the file says them
    leave_out      TEXT NOT NULL DEFAULT '',    -- what was written with it, when that says to leave something out
    -- 1, or 2: the sum was wrong once, and all of it is read again. `before` is what the first time came to.
    time           INTEGER NOT NULL DEFAULT 1,
    before         JSON,
    asked          JSON NOT NULL DEFAULT '[]',  -- the sheets whose columns the model was asked about
    said           JSON NOT NULL DEFAULT '[]',  -- balances and days that its lines say of the whole (linereading.Said)
    missed         JSON NOT NULL DEFAULT '[]',  -- as in extratos
    extrato        JSON,                        -- once all is read (extrato.Extrato)
    left_out       JSON                         -- which of its movimentos, counted from 0; NULL: not looked at yet
);
CREATE TABLE runs (
    id                INTEGER PRIMARY KEY AUTOINCREMENT,
    thread_id         INTEGER REFERENCES threads (id),   -- NULL: of a conferência, which the daily limit does not count
    started_at        TIMESTAMP NOT NULL DEFAULT (strftime('%Y-%m-%d %H:%M:%f000', 'now')),
    steps             INTEGER NOT NULL DEFAULT 0,
    tool_calls        INTEGER NOT NULL DEFAULT 0,
    prompt_tokens     INTEGER NOT NULL DEFAULT 0,
    completion_tokens INTEGER NOT NULL DEFAULT 0,
    error             TEXT
);
INSERT INTO "runs" VALUES(1,1,'2026-10-10 15:00:00.000000',2,1,100,20,NULL);
INSERT INTO "runs" VALUES(2,NULL,'2026-11-28 15:00:00.000000',1,1,100,20,NULL);
INSERT INTO "runs" VALUES(3,2,'2026-12-01 15:00:00.000000',1,1,100,20,NULL);
INSERT INTO "runs" VALUES(4,3,'2026-12-01 15:00:00.000000',1,1,100,20,NULL);
INSERT INTO "runs" VALUES(5,4,'2026-12-01 15:00:00.000000',2,1,100,20,NULL);
INSERT INTO "runs" VALUES(6,5,'2026-12-01 15:00:00.000000',2,1,100,20,NULL);
CREATE TABLE saving_changes (
    id        INTEGER PRIMARY KEY AUTOINCREMENT,
    saving_id INTEGER NOT NULL REFERENCES savings (id) ON DELETE CASCADE,
    done      TEXT NOT NULL CHECK (done IN ('registrado', 'atualizado', 'excluído', 'restaurado')),
    user_id   INTEGER REFERENCES users (id),
    thread_id INTEGER REFERENCES threads (id),    -- NULL: by hand, in the app
    fields    JSON NOT NULL,                      -- of a correction: [{"field", "before", "after"}]
    at        TIMESTAMP NOT NULL,
    notified  INTEGER NOT NULL DEFAULT 0
);
INSERT INTO "saving_changes" VALUES(1,1,'registrado',1,NULL,'[]','2026-09-03 15:00:00.000000',0);
CREATE TABLE savings (
    id           INTEGER PRIMARY KEY AUTOINCREMENT,
    meta_id      INTEGER NOT NULL REFERENCES metas (id),
    amount_cents INTEGER NOT NULL CHECK (typeof(amount_cents) = 'integer' AND amount_cents <> 0),
    occurred_on  DATE NOT NULL,                   -- these three as in transactions
    occurred_at  TEXT,
    recorded_at  TIMESTAMP NOT NULL,
    user_id      INTEGER NOT NULL REFERENCES users (id),   -- who put it in, or took it out
    created_by   INTEGER NOT NULL REFERENCES users (id),   -- who told of it
    closing      INTEGER NOT NULL DEFAULT 0 CHECK (closing IN (0, 1)),   -- the meta was removed: all it had
    told_in      INTEGER REFERENCES messages (id),         -- the message nheww read it in
    form_key     TEXT,                            -- of the form it was sent with, as messages.device_key
    message_id   INTEGER UNIQUE REFERENCES messages (id),  -- its line in the conversa
    excluded_at  TIMESTAMP,
    CHECK (occurred_at IS NULL OR occurred_on = substr(occurred_at, 1, 10))
);
INSERT INTO "savings" VALUES(1,1,30000,'2026-09-03','2026-09-03 12:00:00','2026-09-03 15:00:00.000000',1,1,0,NULL,'form-00001',1,NULL);
CREATE TABLE stayed (
    conferencia_id INTEGER NOT NULL REFERENCES conferencias (id) ON DELETE CASCADE,
    transaction_id INTEGER NOT NULL REFERENCES transactions (id) ON DELETE CASCADE,
    why            TEXT NOT NULL CHECK (why IN ('changed', 'elsewhere')),
    PRIMARY KEY (conferencia_id, transaction_id)
);
CREATE TABLE threads (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id       INTEGER NOT NULL REFERENCES users (id),
    status        TEXT NOT NULL DEFAULT 'open' CHECK (status IN ('open', 'cleared', 'expired')),
    waiting_until TIMESTAMP,         -- set while nheww waits for the person; NULL while it works
    created_at    TIMESTAMP NOT NULL DEFAULT (strftime('%Y-%m-%d %H:%M:%f000', 'now')),
    closed_at     TIMESTAMP
);
INSERT INTO "threads" VALUES(1,1,'cleared',NULL,'2026-10-10 15:00:00.000000','2026-10-10 15:00:00.000000');
INSERT INTO "threads" VALUES(2,1,'open',NULL,'2026-12-01 15:00:00.000000',NULL);
INSERT INTO "threads" VALUES(3,2,'open',NULL,'2026-12-01 15:00:00.000000',NULL);
INSERT INTO "threads" VALUES(4,1,'cleared',NULL,'2026-12-01 15:00:00.000000','2026-12-01 15:00:00.000000');
INSERT INTO "threads" VALUES(5,2,'cleared',NULL,'2026-12-01 15:00:00.000000','2026-12-01 15:00:00.000000');
CREATE TABLE transactions (
    id              INTEGER PRIMARY KEY AUTOINCREMENT,
    kind            TEXT NOT NULL CHECK (kind IN ('expense', 'income', 'transfer', 'refund')),
    amount_cents    INTEGER NOT NULL CHECK (typeof(amount_cents) = 'integer' AND amount_cents > 0),
    currency        TEXT NOT NULL DEFAULT 'BRL'
                    CHECK (length(currency) = 3 AND currency = upper(currency)),
    -- When it happened: the day, and the same with the hour, or NULL when that is not known.
    occurred_on     DATE NOT NULL,
    occurred_at     TEXT,
    recorded_at     TIMESTAMP NOT NULL,   -- when nheww put it here, by the server's clock: nothing changes it
    description     TEXT NOT NULL,
    counterparty_id INTEGER NOT NULL REFERENCES counterparties (id),   -- who was paid, who paid, or who gave back
    method          TEXT NOT NULL DEFAULT 'unknown' CHECK (method IN (
                        'pix', 'ted', 'bank_transfer', 'credit_card', 'debit_card', 'cash',
                        'boleto', 'direct_debit', 'voucher', 'other', 'unknown')),
    -- Of an expense or an estorno by credit card: which one, when it is known. Of a transfer: the cartão
    -- whose fatura it paid.
    cartao_id       INTEGER REFERENCES cartoes (id),
    -- The conta the money left (expense, transfer) or reached (income, refund), and the one a transfer reached:
    -- NULL when nobody knows. `filled`: nheww put it there, nobody said it (moved.py has the rule).
    conta_id        INTEGER REFERENCES contas (id),
    conta_filled    INTEGER NOT NULL DEFAULT 0 CHECK (conta_filled IN (0, 1)),
    to_conta_id     INTEGER REFERENCES contas (id),
    to_conta_filled INTEGER NOT NULL DEFAULT 0 CHECK (to_conta_filled IN (0, 1)),
    user_id         INTEGER REFERENCES users (id),   -- who paid (expense) or received (income, refund)
    category_id     INTEGER REFERENCES categories (id),
    notes           TEXT,
    search          TEXT NOT NULL,   -- description, counterparty and notes, in lower case and without accents
    -- Of an estorno: the purchase it gives back, all of it or a part, when it is known.
    refund_of       INTEGER REFERENCES transactions (id) ON DELETE SET NULL CHECK (refund_of IS NULL OR kind = 'refund'),
    purchase_id     INTEGER REFERENCES purchases (id),
    parcela         INTEGER CHECK ((parcela IS NULL) = (purchase_id IS NULL)),   -- which one, from 1
    status          TEXT NOT NULL DEFAULT 'confirmed' CHECK (status IN ('confirmed', 'void')),
    excluded_at     TIMESTAMP,
    -- The number of the change (entry_changes) that excluded it: what was excluded together comes back
    -- together.
    excluded_in     INTEGER,
    thread_id       INTEGER REFERENCES threads (id),   -- where nheww recorded it; NULL: a person, in the app
    attachment_id   INTEGER REFERENCES attachments (id) ON DELETE SET NULL,   -- its receipt
    created_by      INTEGER REFERENCES users (id),     -- who told it
    updated_at      TIMESTAMP NOT NULL DEFAULT (strftime('%Y-%m-%d %H:%M:%f000', 'now')),
    CHECK (occurred_at IS NULL OR occurred_on = substr(occurred_at, 1, 10)),
    CHECK (to_conta_id IS NULL OR (kind = 'transfer' AND conta_id IS NOT to_conta_id))
);
INSERT INTO "transactions" VALUES(1,'expense',9650,'BRL','2026-09-02',NULL,'2026-09-03 15:00:00.000000','Almoço de domingo',5,'pix',NULL,1,1,NULL,0,1,2,NULL,'almoco de domingo sabor mineiro',NULL,NULL,NULL,'confirmed',NULL,NULL,NULL,NULL,1,'2026-10-10 15:00:00.000000');
INSERT INTO "transactions" VALUES(2,'expense',39870,'BRL','2026-09-03',NULL,'2026-09-03 15:00:00.000000','Compra',6,'debit_card',NULL,1,0,NULL,0,1,1,NULL,'compra mercado bom cesto',NULL,NULL,NULL,'confirmed',NULL,NULL,NULL,NULL,1,'2026-12-31 13:09:40.854000');
INSERT INTO "transactions" VALUES(3,'expense',24000,'BRL','2026-09-18',NULL,'2026-09-20 15:00:00.000000','Compra',7,'credit_card',1,NULL,0,NULL,0,1,4,NULL,'compra loja azul',NULL,1,1,'confirmed',NULL,NULL,NULL,NULL,1,'2026-12-31 13:09:40.859000');
INSERT INTO "transactions" VALUES(4,'expense',24000,'BRL','2026-10-18',NULL,'2026-09-20 15:00:00.000000','Compra',7,'credit_card',1,NULL,0,NULL,0,1,6,NULL,'compra loja azul',NULL,1,2,'confirmed',NULL,NULL,NULL,NULL,1,'2026-10-10 15:00:00.000000');
INSERT INTO "transactions" VALUES(5,'expense',24000,'BRL','2026-11-18',NULL,'2026-09-20 15:00:00.000000','Compra',7,'credit_card',1,NULL,0,NULL,0,1,4,NULL,'compra loja azul',NULL,1,3,'confirmed',NULL,NULL,NULL,NULL,1,'2026-12-31 13:09:40.859000');
INSERT INTO "transactions" VALUES(6,'expense',24000,'BRL','2026-12-18',NULL,'2026-09-20 15:00:00.000000','Compra',7,'credit_card',1,NULL,0,NULL,0,1,4,NULL,'compra loja azul',NULL,1,4,'confirmed',NULL,NULL,NULL,NULL,1,'2026-12-31 13:09:40.859000');
INSERT INTO "transactions" VALUES(7,'expense',24000,'BRL','2027-01-18',NULL,'2026-09-20 15:00:00.000000','Compra',7,'credit_card',1,NULL,0,NULL,0,1,4,NULL,'compra loja azul',NULL,1,5,'confirmed',NULL,NULL,NULL,NULL,1,'2026-12-31 13:09:40.859000');
INSERT INTO "transactions" VALUES(8,'expense',10000,'BRL','2026-09-19',NULL,'2026-09-20 15:00:00.000000','Compra',8,'boleto',NULL,NULL,0,NULL,0,2,12,NULL,'compra escola lua',NULL,2,1,'confirmed',NULL,NULL,NULL,NULL,2,'2026-10-10 15:00:00.000000');
INSERT INTO "transactions" VALUES(9,'expense',10000,'BRL','2026-10-19',NULL,'2026-09-20 15:00:00.000000','Compra',8,'boleto',NULL,NULL,0,NULL,0,2,12,NULL,'compra escola lua',NULL,2,2,'confirmed',NULL,NULL,NULL,NULL,2,'2026-10-10 15:00:00.000000');
INSERT INTO "transactions" VALUES(10,'expense',10000,'BRL','2026-11-19',NULL,'2026-09-20 15:00:00.000000','Compra',8,'boleto',NULL,NULL,0,NULL,0,2,12,NULL,'compra escola lua',NULL,2,3,'confirmed',NULL,NULL,NULL,NULL,2,'2026-10-10 15:00:00.000000');
INSERT INTO "transactions" VALUES(11,'expense',6490,'BRL','2026-09-19',NULL,'2026-09-20 15:00:00.000000','Compra',9,'cash',NULL,NULL,0,NULL,0,2,12,NULL,'compra bar da lua',NULL,NULL,NULL,'confirmed',NULL,NULL,NULL,NULL,2,'2026-11-28 15:00:00.000000');
INSERT INTO "transactions" VALUES(12,'expense',240000,'BRL','2026-09-20','2026-09-20 12:00:00','2026-09-20 15:00:00.000000','Aluguel',1,'unknown',NULL,NULL,0,NULL,0,1,4,NULL,'aluguel imobiliaria sol',NULL,NULL,NULL,'confirmed',NULL,NULL,NULL,NULL,1,'2026-12-31 13:09:40.865000');
INSERT INTO "transactions" VALUES(13,'expense',19840,'BRL','2026-09-20','2026-09-20 12:00:00','2026-09-20 15:00:00.000000','Luz',2,'unknown',NULL,NULL,0,NULL,0,1,5,NULL,'luz energia do vale',NULL,NULL,NULL,'confirmed',NULL,NULL,NULL,NULL,1,'2026-12-31 13:09:40.866000');
INSERT INTO "transactions" VALUES(14,'income',520000,'BRL','2026-09-20','2026-09-20 12:00:00','2026-09-20 15:00:00.000000','Salário',3,'unknown',NULL,1,1,NULL,0,1,NULL,NULL,'salario horizonte azul',NULL,NULL,NULL,'confirmed',NULL,NULL,NULL,NULL,1,'2026-12-31 13:09:40.867000');
INSERT INTO "transactions" VALUES(15,'refund',15000,'BRL','2026-10-08',NULL,'2026-10-10 15:00:00.000000','Sofá',7,'credit_card',1,NULL,0,NULL,0,1,4,NULL,'sofa loja azul',NULL,NULL,NULL,'confirmed',NULL,NULL,NULL,NULL,1,'2026-12-31 13:09:40.875000');
INSERT INTO "transactions" VALUES(16,'transfer',50000,'BRL','2026-10-09',NULL,'2026-10-10 15:00:00.000000','Compra',10,'pix',NULL,NULL,0,NULL,0,2,11,NULL,'compra cofrinho lua azul',NULL,NULL,NULL,'confirmed',NULL,NULL,NULL,NULL,2,'2026-10-10 15:00:00.000000');
INSERT INTO "transactions" VALUES(18,'expense',240000,'BRL','2026-10-10','2026-10-10 12:00:00','2026-10-10 15:00:00.000000','Aluguel',1,'unknown',NULL,NULL,0,NULL,0,1,4,NULL,'aluguel imobiliaria sol',NULL,NULL,NULL,'confirmed',NULL,NULL,NULL,NULL,1,'2026-12-31 13:09:40.890000');
INSERT INTO "transactions" VALUES(19,'expense',4500,'BRL','2026-10-10','2026-10-10 12:00:00','2026-10-10 15:00:00.000000','Almoço',5,'pix',NULL,1,1,NULL,0,1,2,NULL,'almoco sabor mineiro',NULL,NULL,NULL,'confirmed',NULL,NULL,1,NULL,1,'2026-12-31 13:09:40.908000');
INSERT INTO "transactions" VALUES(20,'expense',35000,'BRL','2026-11-20',NULL,'2026-11-28 15:00:00.000000','Mala',7,'credit_card',1,NULL,0,NULL,0,1,14,NULL,'mala loja azul',NULL,NULL,NULL,'confirmed',NULL,NULL,NULL,NULL,1,'2026-12-31 13:09:40.914000');
INSERT INTO "transactions" VALUES(21,'expense',5830,'BRL','2026-11-21',NULL,'2026-11-28 15:00:00.000000','Compra',12,'pix',NULL,NULL,0,NULL,0,2,2,NULL,'compra ifood',NULL,NULL,NULL,'confirmed',NULL,NULL,NULL,NULL,2,'2026-11-28 15:00:00.000000');
INSERT INTO "transactions" VALUES(22,'expense',4500,'BRL','2026-11-05',NULL,'2026-11-28 15:00:00.000000','Compra',5,'debit_card',NULL,1,0,NULL,0,1,2,NULL,'compra sabor mineiro',NULL,NULL,NULL,'confirmed',NULL,NULL,NULL,NULL,1,'2026-11-28 15:00:00.000000');
INSERT INTO "transactions" VALUES(23,'transfer',25000,'BRL','2026-11-07',NULL,'2026-11-28 15:00:00.000000','Compra',10,'pix',NULL,1,1,NULL,0,1,NULL,NULL,'compra cofrinho lua azul',NULL,NULL,NULL,'confirmed',NULL,NULL,NULL,NULL,1,'2026-11-28 15:00:00.000000');
INSERT INTO "transactions" VALUES(24,'expense',3290,'BRL','2026-11-06',NULL,'2026-11-28 15:00:00.000000','Farmácia Boa Hora',13,'debit_card',NULL,1,0,NULL,0,1,7,NULL,'farmacia boa hora farmacia boa hora',NULL,NULL,NULL,'confirmed',NULL,NULL,NULL,NULL,NULL,'2026-12-31 13:09:41.110000');
INSERT INTO "transactions" VALUES(25,'expense',21040,'BRL','2026-12-01',NULL,'2026-12-01 15:00:00.000000','Compra',6,'pix',NULL,1,1,NULL,0,1,1,NULL,'compra mercado bom cesto',NULL,NULL,NULL,'confirmed',NULL,NULL,NULL,NULL,1,'2026-12-31 13:09:41.130000');
INSERT INTO "transactions" VALUES(26,'refund',3000,'BRL','2026-12-01',NULL,'2026-12-01 15:00:00.000000','Compra',6,'pix',NULL,NULL,0,NULL,0,2,1,NULL,'compra mercado bom cesto',NULL,NULL,NULL,'confirmed',NULL,NULL,NULL,NULL,2,'2026-12-31 13:09:41.131000');
INSERT INTO "transactions" VALUES(27,'income',12000,'BRL','2026-12-01',NULL,'2026-12-01 15:00:00.000000','Bolo',14,'pix',NULL,1,1,NULL,0,1,NULL,NULL,'bolo ronalda',NULL,NULL,NULL,'confirmed',NULL,NULL,NULL,NULL,1,'2026-12-31 13:09:41.133000');
INSERT INTO "transactions" VALUES(28,'expense',8000,'BRL','2026-12-28',NULL,'2026-12-01 15:00:00.000000','Compra',15,'pix',NULL,1,1,NULL,0,1,12,NULL,'compra cinema lua',NULL,NULL,NULL,'confirmed',NULL,NULL,NULL,NULL,1,'2026-12-31 13:09:41.134000');
INSERT INTO "transactions" VALUES(29,'expense',1200,'BRL','2026-12-01','2026-12-01 12:00:00','2026-12-01 15:00:00.000000','Pão',16,'cash',NULL,NULL,0,NULL,0,2,NULL,NULL,'pao padaria',NULL,NULL,NULL,'confirmed',NULL,NULL,NULL,NULL,2,'2026-12-31 13:09:41.135000');
CREATE TABLE users (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    name       TEXT NOT NULL,
    -- The name as it is compared: case-folded by the program. Names identify people to each
    -- other and to the model, so two people cannot share one, however it is capitalized.
    name_key   TEXT NOT NULL UNIQUE,
    password   TEXT,   -- only as a slow hash (identity.py); NULL: cannot log in
    created_at TIMESTAMP NOT NULL DEFAULT (strftime('%Y-%m-%d %H:%M:%f000', 'now')),
    -- How far they have the conversa: the place of the last item that reached one of their devices, and
    -- of the last one that was on the screen of one. They only go forward. 0: none yet.
    delivered  INTEGER NOT NULL DEFAULT 0,
    read       INTEGER NOT NULL DEFAULT 0
);
INSERT INTO "users" VALUES(1,'Ana','ana','scrypt$2$8$3$EgJr99F3RgvDevj4/wHl1w==$THImHIqa61s0IUBadGfhW/OzJJCWZMHe0vNlmXc0yHg=','2026-12-31 13:09:40.832000',0,0);
INSERT INTO "users" VALUES(2,'Bruno','bruno','scrypt$2$8$3$C7CZpKOcffS1+Bk0kPowXg==$N579uKO+KkjcziUmRKFPDZe9BVibswZwq672juV9M7E=','2026-12-31 13:09:40.832000',0,0);
CREATE INDEX devices_user_idx ON devices (user_id);
CREATE UNIQUE INDEX messages_changed_uidx ON messages (changed);
CREATE INDEX messages_thread_idx ON messages (thread_id, turn, id);
CREATE INDEX messages_transaction_idx ON messages (transaction_id) WHERE transaction_id IS NOT NULL;
CREATE INDEX messages_attachment_idx ON messages (attachment_id) WHERE attachment_id IS NOT NULL;
CREATE UNIQUE INDEX messages_device_uidx ON messages (user_id, device_key) WHERE device_key IS NOT NULL;
CREATE INDEX messages_reply_idx ON messages (reply_to) WHERE reply_to IS NOT NULL;
CREATE INDEX messages_atalho_idx ON messages (atalho) WHERE atalho IS NOT NULL;
CREATE INDEX reactions_notified_idx ON reactions (id) WHERE notified = 0;
CREATE INDEX attachments_message_idx ON attachments (message_id);
CREATE INDEX attachments_file_idx ON attachments (file);
CREATE INDEX attachments_original_idx ON attachments (original) WHERE original IS NOT NULL;
CREATE INDEX threads_waiting_idx ON threads (user_id, waiting_until) WHERE status = 'open';
CREATE INDEX inbox_queue_idx ON inbox (user_id, id) WHERE status = 'queued';
CREATE INDEX inbox_message_idx ON inbox (message_id);
CREATE INDEX inbox_thread_idx ON inbox (thread_id) WHERE thread_id IS NOT NULL;
CREATE INDEX inbox_notified_idx ON inbox (id) WHERE notified <> 1;
CREATE INDEX inbox_recall_idx ON inbox (id) WHERE recall = 1;
CREATE INDEX questions_thread_idx ON questions (thread_id) WHERE status = 'open';
CREATE INDEX questions_message_idx ON questions (message_id);
CREATE INDEX questions_pending_idx ON questions (pending_id) WHERE pending_id IS NOT NULL;
CREATE INDEX runs_started_idx ON runs (started_at);
CREATE INDEX audit_log_thread_idx ON audit_log (thread_id);
CREATE INDEX former_categories_idx ON former_categories (category_id);
CREATE UNIQUE INDEX contas_slug_idx ON contas (slug) WHERE removed_at IS NULL;
CREATE UNIQUE INDEX conta_owners_principal_idx ON conta_owners (user_id) WHERE principal;
CREATE UNIQUE INDEX cartoes_slug_idx ON cartoes (slug) WHERE removed_at IS NULL;
CREATE INDEX transactions_report_idx
    ON transactions (occurred_on, kind, amount_cents, category_id, user_id, method)
    WHERE status = 'confirmed';
CREATE INDEX transactions_category_idx ON transactions (category_id, occurred_on) WHERE status = 'confirmed';
CREATE INDEX transactions_counterparty_idx ON transactions (counterparty_id, kind, category_id)
    WHERE status = 'confirmed';
CREATE INDEX transactions_dedupe_idx ON transactions (amount_cents, occurred_on) WHERE status = 'confirmed';
CREATE INDEX transactions_cartao_idx ON transactions (cartao_id, occurred_on) WHERE cartao_id IS NOT NULL;
CREATE INDEX transactions_conta_idx ON transactions (conta_id, occurred_on) WHERE conta_id IS NOT NULL;
CREATE INDEX transactions_to_conta_idx ON transactions (to_conta_id, occurred_on) WHERE to_conta_id IS NOT NULL;
CREATE UNIQUE INDEX transactions_purchase_idx ON transactions (purchase_id, parcela) WHERE purchase_id IS NOT NULL;
CREATE INDEX transactions_refund_idx ON transactions (refund_of) WHERE refund_of IS NOT NULL;
CREATE INDEX transactions_thread_idx ON transactions (thread_id);
CREATE INDEX transactions_attachment_idx ON transactions (attachment_id) WHERE attachment_id IS NOT NULL;
CREATE INDEX entry_changes_transaction_idx ON entry_changes (transaction_id, id);
CREATE INDEX entry_changes_purchase_idx ON entry_changes (purchase_id, id) WHERE purchase_id IS NOT NULL;
CREATE INDEX entry_changes_notified_idx ON entry_changes (id) WHERE notified = 0;
CREATE INDEX entry_changes_conferencia_idx ON entry_changes (conferencia_id) WHERE conferencia_id IS NOT NULL;
CREATE INDEX pending_open_idx ON pending_entries (thread_id) WHERE status = 'open';
CREATE INDEX pending_transaction_idx ON pending_entries (transaction_id) WHERE transaction_id IS NOT NULL;
CREATE INDEX pending_settled_from_idx ON pending_entries (settled_from) WHERE settled_from IS NOT NULL;
CREATE VIEW ledger AS
SELECT t.id,
       t.kind,
       t.amount_cents / 100.0 AS amount,
       t.currency,
       t.occurred_on,
       substr(t.occurred_at, 12, 5) AS time,
       t.description,
       p.name AS counterparty,
       t.method,
       k.name AS card,
       CASE WHEN t.kind IN ('expense', 'transfer') THEN a.name END AS left_account,
       CASE t.kind WHEN 'transfer' THEN b.name WHEN 'expense' THEN NULL ELSE a.name END AS reached_account,
       t.conta_id IS NULL AND t.method NOT IN ('cash', 'voucher')
           AND (t.method <> 'credit_card' OR t.kind NOT IN ('expense', 'refund')) AS no_account,
       u.name AS person,
       c.name AS category,
       CASE WHEN q.parcelas > 1 THEN q.parcelas END AS installments,
       CASE WHEN q.parcelas > 1 THEN t.parcela END AS installment,
       t.purchase_id AS purchase,
       t.notes,
       t.search,
       t.recorded_at
FROM transactions t
LEFT JOIN users u ON u.id = t.user_id
LEFT JOIN categories c ON c.id = t.category_id
LEFT JOIN counterparties p ON p.id = t.counterparty_id
LEFT JOIN purchases q ON q.id = t.purchase_id
LEFT JOIN cartoes k ON k.id = t.cartao_id
LEFT JOIN contas a ON a.id = t.conta_id
LEFT JOIN contas b ON b.id = t.to_conta_id
WHERE t.status = 'confirmed';
CREATE INDEX fixo_terms_counterparty_idx ON fixo_terms (counterparty_id);
CREATE INDEX fixo_terms_category_idx ON fixo_terms (category_id);
CREATE INDEX previstos_transaction_idx ON previstos (transaction_id) WHERE transaction_id IS NOT NULL;
CREATE INDEX cota_categories_idx ON cota_categories (category_id);
CREATE UNIQUE INDEX metas_slug_idx ON metas (slug) WHERE removed_at IS NULL;
CREATE INDEX savings_meta_idx ON savings (meta_id, occurred_on);
CREATE INDEX savings_day_idx ON savings (occurred_on) WHERE excluded_at IS NULL;
CREATE UNIQUE INDEX savings_form_idx ON savings (created_by, form_key) WHERE form_key IS NOT NULL;
CREATE INDEX saving_changes_idx ON saving_changes (saving_id);
CREATE INDEX saving_changes_told_idx ON saving_changes (notified) WHERE notified = 0;
CREATE UNIQUE INDEX conferencias_unfinished_idx ON conferencias ((1)) WHERE step <> 'finished';
CREATE INDEX extratos_conferencia_idx ON extratos (conferencia_id);
CREATE INDEX extratos_conta_idx ON extratos (conta_id, last_day);
CREATE INDEX extratos_cartao_idx ON extratos (cartao_id, month) WHERE cartao_id IS NOT NULL;
CREATE INDEX extratos_attachment_idx ON extratos (attachment_id) WHERE attachment_id IS NOT NULL;
CREATE INDEX movimentos_same_idx ON movimentos (same_as) WHERE same_as IS NOT NULL;
CREATE INDEX movimentos_extrato_idx ON movimentos (extrato_id, occurred_on);
CREATE INDEX movimentos_called_idx ON movimentos (called) WHERE called <> '';
CREATE INDEX conciliacoes_transaction_idx ON conciliacoes (transaction_id);
CREATE INDEX conciliacoes_saving_idx ON conciliacoes (saving_id) WHERE saving_id IS NOT NULL;
CREATE INDEX absent_transaction_idx ON absent (transaction_id);
CREATE INDEX readings_conferencia_idx ON readings (conferencia_id);
CREATE INDEX readings_attachment_idx ON readings (attachment_id);
DELETE FROM "sqlite_sequence";
INSERT INTO "sqlite_sequence" VALUES('categories',14);
INSERT INTO "sqlite_sequence" VALUES('users',2);
INSERT INTO "sqlite_sequence" VALUES('devices',3);
INSERT INTO "sqlite_sequence" VALUES('contas',1);
INSERT INTO "sqlite_sequence" VALUES('audit_log',20);
INSERT INTO "sqlite_sequence" VALUES('cartoes',1);
INSERT INTO "sqlite_sequence" VALUES('fixos',4);
INSERT INTO "sqlite_sequence" VALUES('counterparties',16);
INSERT INTO "sqlite_sequence" VALUES('cotas',2);
INSERT INTO "sqlite_sequence" VALUES('metas',1);
INSERT INTO "sqlite_sequence" VALUES('savings',1);
INSERT INTO "sqlite_sequence" VALUES('messages',76);
INSERT INTO "sqlite_sequence" VALUES('saving_changes',1);
INSERT INTO "sqlite_sequence" VALUES('transactions',29);
INSERT INTO "sqlite_sequence" VALUES('entry_changes',33);
INSERT INTO "sqlite_sequence" VALUES('purchases',2);
INSERT INTO "sqlite_sequence" VALUES('inbox',6);
INSERT INTO "sqlite_sequence" VALUES('threads',5);
INSERT INTO "sqlite_sequence" VALUES('runs',6);
INSERT INTO "sqlite_sequence" VALUES('attachments',1);
INSERT INTO "sqlite_sequence" VALUES('conferencias',1);
INSERT INTO "sqlite_sequence" VALUES('readings',1);
INSERT INTO "sqlite_sequence" VALUES('extratos',1);
INSERT INTO "sqlite_sequence" VALUES('movimentos',2);
INSERT INTO "sqlite_sequence" VALUES('absent',1);
INSERT INTO "sqlite_sequence" VALUES('pending_entries',2);
INSERT INTO "sqlite_sequence" VALUES('questions',2);
COMMIT;
