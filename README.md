# nheww

A household finance assistant on Telegram. Each person of the household talks to it in their
own private chat with the bot, and all of them share one ledger. You tell it what you spent or
received (a photo of a receipt, a sentence, or a voice note) and it keeps the ledger, asks when
something is unclear, answers questions about your money, and tells the others what you
recorded. It talks in Brazilian Portuguese.

```
Ana:    paguei 45 no almoço, pix
nheww:  • Pago a: a informar
        • Valor: R$ 45,00
        • Data: 02/12/2026
        • Categoria: Restaurantes
        • Forma de pagamento: Pix
        • Lançamento: ainda não registrado

        Onde foi o almoço, Ana?

        Assunto 1: aguardo sua resposta até 21:40.
Ana:    no Sabor Mineiro
nheww:  ✅ Registrei o almoço, Ana.

        • Pago a: Sabor Mineiro
        • Valor: R$ 45,00
        • Data: 02/12/2026
        • Categoria: Restaurantes
        • Forma de pagamento: Pix
        • Lançamento: #1

        Assunto 1 resolvido.

        (meanwhile, in Bruno's chat)
nheww:  Ana
        ✅ Lançamento registrado: Almoço
        • Pago a: Sabor Mineiro
        • Valor: R$ 45,00
        • Data: 02/12/2026
        • Categoria: Restaurantes
        • Forma de pagamento: Pix
        • Lançamento: #1

Bruno:  pix de 160 pra ronalda
nheww:  ✅ Anotei o Pix para a Ronalda, Bruno.

        • Pago a: Ronalda
        • Valor: R$ 160,00
        • Data: 02/12/2026
        • Categoria: Diarista
        • Forma de pagamento: Pix
        • Lançamento: #2

        Mantive em Diarista, como das outras vezes.
```

Ana did not say where the lunch was. Every entry says who was paid, so nheww asked before
recording anything. Bruno did not say what his payment was for: Ronalda had been paid before,
always as the diarista, and nheww filed this one the same way (see "Who was paid" below).

Every entry is shown the same way, as six lines that never change: who was paid (or "Recebido
de" for money that came in, "Transferido para" for a transfer), the amount, the day it
happened, the category, the payment method and the entry's number. The day is the one you
said or the receipt shows; with nothing said, the day you sent the message. The program
writes those lines, not the model, whenever
an entry is recorded, changed or restored; what the model writes goes around them, a sentence
above and, when there is something to add, a remark below. An entry that cannot be recorded
yet is shown the same way above the question, with what is missing marked "a informar" and
"ainda não registrado" in place of its number; one recorded without its payment method shows
"não informada" until you say how it was paid. The other users are shown the same six lines.

nheww talks as an assistant would, not as a system: in the first person, calling you by your
name now and then, in short natural sentences ("Registrei", "Anotei", "Não consegui ler o
comprovante"). It stays serious: no slang, no jokes, no exclamation marks. The only emojis are
three status marks at the start of a line: ✅ done, ⚠️ something is missing or needs
attention, ❌ failed. The voice is set in the "How you talk" section of
`src/nheww/prompts.py`; the fixed messages (login, errors, notices) are written the same way.

While nheww is working on your message, Telegram shows its own typing indicator ("digitando…"
under nheww's name, the same one you see when a person is typing), from the moment the message
arrives until the answer is sent. It is not a message: nothing is written in the chat for it.

How it is built and why: [docs/DESIGN.md](docs/DESIGN.md).

## Getting in

nheww listens only in private chats, and only to people who have logged in. The first time
someone opens the bot, Telegram shows its **Start** button ("Iniciar"), which sends `/start`:

```
Ana:    /start
nheww:  Olá. Sou o nheww, o assistente financeiro desta casa. O acesso é restrito: para
        começar, informe a chave de acesso, por favor.
Ana:    ••••                      nheww deletes this message from the chat
nheww:  ✅ Chave aceita. Como devo chamar você?
Ana:    Ana
nheww:  ✅ Prazer, Ana. O seu cadastro está concluído. ...
```

`/start` is Telegram's own command and its name cannot be changed, so nheww answers `/entrar`
in the same way, and the command menu next to the message box lists `/entrar` and `/ajuda`, in
Portuguese. The commands are only the obvious door: any first message is answered with the
request for the key. Someone who is already logged in and sends one of them is told so.

The key is the value of `NHEWW_ACCESS_KEY`; everyone in the household uses the same one. Upper
and lower case are the same, because a phone capitalises the first letter of a message. The
name is how nheww and the other people will refer to that person; two people cannot use the
same name. Until both steps are done, nothing the person sends is read, stored or sent to the
model. After five wrong keys in a row nheww stays silent to that person for an hour. Messages
in groups are ignored.

A message that is exactly the key is always treated as the key, even from someone logged in
with nothing to authorize: it is deleted from the chat and goes nowhere. So the key should not
be a word that people would send on its own, such as a name.

These rules are in the program (`src/nheww/gate.py`), not in the model's instructions: the model
never sees the key, and a message that is the key never reaches it.

## Using it

| You do | nheww does |
|---|---|
| Write an expense or income, in your own words, or say it in a voice note | Records it: amount, when, who, who was paid or who paid, method (Pix, TED, crédito, débito, dinheiro, boleto...), category, notes. If it cannot tell who was paid or what it was for, it asks first and records when you answer |
| Send a receipt photo or PDF | Reads the receipt and records it; the receipt stays linked to the entry |
| Answer nheww's question by tapping a button, by replying, or by just typing the answer | Completes the entry it asked about |
| Say what was wrong ("foi no débito", "foi 54, não 45") | Corrects the entry. For an older one, give the number ("o #42 foi no crédito") |
| "apaga o #42" | Asks for the access key and then for a "sim" before deleting (see below) |
| Ask anything: "quanto gastamos em outubro?", "compara com setembro", "manda o comprovante do #41" | Answers from the ledger, with a chart when it helps |
| "lembra que mercado é sempre no crédito do Bruno" | Remembers it for next time |
| "anota no #41 que foi presente da mãe" | Adds a note to the entry; notes are searchable later |
| Anything else: "oi", "me conta uma piada", "qual é a capital da França?" | Answers in one line that it only looks after the household's finances ("valeu" gets "De nada."). It records nothing, and it does not answer the question |

**Everyone is told.** Whenever someone records, changes, restores or deletes an entry, renames
or merges a category, or adds or removes a memory note, every other user gets a notice in
their own chat, headed by the name of who did it. An entry comes as the same six lines its
author was shown, under a line that says what was done ("✅ Lançamento atualizado: Almoço"),
as it is after the change; a deleted one, as it was. The rest comes as one line each ("✅
Categoria Lanches renomeada para Padaria"). A new person logging in is announced too.

**Who was paid.** Every entry has a counterparty: the shop, company or person on the other
side ("iFood", "Ronalda", "Padaria Pão Quente"). nheww takes it from your message or from the
receipt. When neither names it, it uses the only one your ledger points at ("a conta de luz",
when the only company ever filed under energy is Amazonas Energia) and says which one it
used. Otherwise it asks ("Onde foi o almoço de R$ 45,00, Ana?") and records the entry when
you answer. For things that have no name to give (parking in the street, a street vendor) it
uses a plain one: "Estacionamento", "Ambulante". Each counterparty is kept under a single
name, however it is written the next time ("ifood", "IFOOD"), so you can ask "quanto já
pagamos pra Ronalda?". A counterparty can be corrected, never removed.

**What it was for.** Categories are not a fixed list and nobody sets up what each
counterparty is. Both are created as you write, and before every answer nheww is shown what
the entries with each counterparty have been so far. If Ronalda was always paid as "Diarista"
and iFood was always "Restaurantes", then "pix de 160 pra ronalda" and "ifood 38,50" are filed
that way without a question. What you say wins over the history ("comprei remédio pelo iFood"
goes to health, not to restaurants), and a correction ("o #42 é Mercado") changes the history
too, because the history is just the ledger counted again. When neither your message nor the
history says what a payment was for ("pix de 150 pra Ronalda", the first time), nheww asks
before recording: "Esse Pix de R$ 150,00 para a Ronalda foi referente a quê?".

A question asked before recording is the whole message: the entry as far as nheww understood
it, then the question, and nothing is in the ledger until you answer. The other details are
asked after recording (the payment method, usually), so those entries exist even if you never
answer.

**Assuntos.** Each subject is its own thread, an *assunto*: an expense and what follows from
it, or a question and its answer. Most are settled in one message, and nheww says nothing about
them. Once it has recorded the entry or answered the request, the subject is over; your next
message starts a new one.

**Follow-ups.** A subject that is over is still remembered for a while. For 10 minutes
(`NHEWW_THREAD_MINUTES`) after an answer, your next messages are read with it in mind, so you
can go on without repeating yourself:

```
Ana:    quanto gastei com ifood em novembro?
nheww:  Em novembro você gastou R$ 1.263,97 no iFood, Ana, em 21 pedidos.
Ana:    e em outubro?
nheww:  Em outubro você gastou R$ 1.241,65 no iFood, Ana, em 19 pedidos.
Ana:    paguei 45 no almoço no Sabor Mineiro, pix
nheww:  ✅ Registrei o almoço, Ana. (...)
Ana:    foi 54, não 45
nheww:  ✅ Corrigi o valor do almoço no Sabor Mineiro, Ana. (...)
```

nheww keeps your last three subjects in mind that way, and a message that has nothing to do
with them is read by itself. After the 10 minutes, use Telegram's **Reply** on the message
you want to go on from, however old: its whole conversation comes along. That also works for
a question you did not answer in time: reply to it with the answer and the entry is recorded
then.

A subject stays open only while nheww is waiting for you: for the answer to a question it
asked, or for the key and the "sim" of a deletion. Then, and only then, the last message it
sends ends with the subject's number and the time it waits until, 10 minutes later
(`NHEWW_THREAD_MINUTES`): "Assunto 12: aguardo sua resposta até 21:40." When your answer
settles it, the last message says "Assunto 12 resolvido." (An error does not say that: it
resolved nothing.) The numbers are shared by the whole household and by the reports, so yours
have gaps.

When the time runs out, nheww forgets the subject and says so, in the only message that is
about a subject and nothing else: "⚠️ Assunto 12: não recebi resposta até 21:40. O que já
registrei permanece." An entry that was already saved stays, and "o #42 foi no pix" completes
it later. When the question came before recording (who was paid, what it was for), there is
no entry yet, and the message says so: "... não recebi resposta até 21:40 e nenhum lançamento
foi registrado. Quando puder, envie a mensagem novamente." An answer that comes after that is
read as a new subject, which knows what you had said only if you send it as a reply to the
question.

You can have several subjects open at once (three receipts in a row, each with a question
pending). nheww works out which one a message belongs to. Telegram's **Reply** settles it for
certain: a reply to any message of an open subject continues it, and a reply to anything else
(a notice about someone's entry, a report, an old message) starts a new subject about the
message you replied to, with the conversation that message was part of in mind.

**Several people at once.** People are served at the same time: one person's long request does
not make anyone else wait. Your own messages are worked one after the other, in the order you
sent them.

**Reports.** Everyone gets three, on the household's clock (`NHEWW_TIMEZONE`, Manaus unless
you change it): a daily report at 10:00 with yesterday's entries and totals and the month so
far; the week's summary on Mondays at 16:00; and the month's closing on the 1st at 15:00. A
report that comes due while nheww is switched off is sent when it is back, once; days that
were missed are not made up. Each can be turned off (see Settings).

**Deleting needs the key.** Three operations destroy something: deleting an entry, merging two
categories, and deleting a memory note. For these nheww first shows exactly what will happen
and asks for the access key; with the right key it asks you to answer `sim`; only then is the
operation carried out. Any other answer at either step cancels it, and so does waiting more
than 10 minutes.

```
Ana:    apaga o lançamento do salário
nheww:  ⚠️ Operação destrutiva solicitada:
        • Excluir o lançamento #2: Salário de dezembro (Empresa X) — R$ 3.000,00, Pix, Salário, em 02/12/2026

        Para autorizar, informe a chave de acesso. Qualquer outra resposta cancela a operação.

        Assunto 7: aguardo sua resposta até 21:40.
Ana:    ••••
nheww:  ✅ Chave aceita. Para confirmar, responda sim. Qualquer outra resposta cancela a operação.

        Assunto 7: aguardo sua resposta até 21:41.
Ana:    sim
nheww:  ✅ Lançamento #2 excluído: Salário de dezembro (Empresa X) — R$ 3.000,00, Pix, Salário

        Assunto 7 resolvido.
```

A deleted entry is hidden from reports, not erased: "restaura o #2" brings it back, and that
needs no key. A deleted entry cannot be corrected: nheww changes nothing, says that it is
deleted and offers to restore it first.

**When the DeepSeek credits run out**, nheww tells every user, once, and stops answering.
Messages sent meanwhile are kept in a queue, in order, and each is acknowledged. Every minute
nheww tries one of them; once credits are added that one goes through, everyone is told, and
the rest of the queue is worked from where it stopped.

**Timestamps.** Every entry keeps two: when it happened and when you reported it. nheww takes
the day and the time from the receipt or from what you say ("ontem", "às 20h"); whatever it
does not know is copied from the moment you sent the message.

Categories are created as you go and can be renamed by asking. Voice notes can be up to
2 minutes. `/ajuda`, or any other `/command`, shows a short help.

## Try it on your machine

You need Docker. For `make test` and `make lint` you also need [uv](https://docs.astral.sh/uv/).

```sh
make test          # runs the test suite (no keys needed; each test makes its own database)
make test-docker   # the same, entirely inside Docker
```

To talk to it you need a DeepSeek API key (<https://platform.deepseek.com>):

```sh
cp .env.example .env      # put DEEPSEEK_API_KEY and NHEWW_ACCESS_KEY in it
make console              # a chat in your terminal: no Telegram involved
```

In the terminal chat you are "pessoa 1" and log in like anyone else: `/entrar` (or anything
else), the key, a name. Each message of nheww's is shown with a number (`[#109]`), which is
what `/b` and `/r` take.

```
pessoa 1> /entrar
pessoa 1> (the access key)
pessoa 1> Ana
Ana> paguei 45 no almoço no Sabor Mineiro
Ana> /b 109 2                           tap button 2 of message #109
Ana> /r 109 foi no débito               reply to message #109
Ana> /foto /samples/recibo.jpg          put files in ./samples first
Ana> /audio /samples/gasto.ogg
Ana> /eu 2                              speak as a second person, who logs in too
```

A terminal has no typing indicator, so while the model works on a message the terminal chat
prints one line, `(nheww está digitando para a pessoa 1…)`. In Telegram no such line exists:
the app shows its own indicator.

Charts from the terminal chat are saved in `./out`. The terminal chat has its own database
(`data/console.db`), separate from the local bot's and from production; `make wipe` deletes
both local databases.

To test in real Telegram, create a **second bot** just for development (next section), put its
token in `.env`, then:

```sh
make up        # the bot; its database is data/nheww.db
make logs
make sql       # a SQL prompt on that database
make down
```

## The database

The database is one SQLite file next to the bot: `data/nheww.db` locally, `/data/nheww.db` in
the volume `data` in production. nheww creates it, with every table, the first time it starts.
There is nothing to install, sign up for or connect to, and no network between the bot and its
data: a message's queries take milliseconds in all.

One bot per database: a running nheww holds a lock on `nheww.db.lock` next to the file, and a
second one (`make console` and `nheww init` count too) refuses to start with "Cannot start:
another nheww is already running on ...". Short visits from other programs are fine while it
runs: `make sql`, `make backup`, a script. Their writes and the bot's wait for each other for
up to 5 seconds; nothing is ever read half-written.

## Create the Telegram bot

Do this twice: one bot for production, one for development. Two programs cannot share one bot.

1. Talk to [@BotFather](https://t.me/BotFather): `/newbot`. Telegram requires the username to
   end in `bot` (for example `nheww_bot`). Keep the token; it goes in `TELEGRAM_BOT_TOKEN`.
2. `/setjoingroups` → **Disable**. nheww ignores groups anyway; this keeps the bot out of them.
3. Choose the access key and put it in `NHEWW_ACCESS_KEY`: at least 4 characters, not starting
   with `/`; upper and lower case are the same. Prefer a long one that nobody would type by
   accident. With a short key the only thing that slows guessing down is the hour of silence
   after five wrong tries, and anyone who finds the bot's username can try. nheww refuses to
   start without a key.
4. Start nheww. It registers its command menu (`/entrar`, `/ajuda`) with Telegram by itself.
   Each person opens the bot in Telegram, presses **Start**, and logs in with the key and a
   name.

Changing the key later does not log anyone out: it is asked only at login and before a
destructive operation. There is no command to remove a person. To do it, change the key, restart,
and set that person back to the door in the database (`make sql` locally, `make prod-sql` in
production):

```sql
UPDATE users SET status = 'awaiting_key' WHERE name = 'Fulano';
```

## Deploy

One small server runs one container, the bot, with its database in a Docker volume on the same
machine. Nothing listens on the internet: the bot connects out to Telegram.

**1. Server.** Any Linux VPS with 1 GB of RAM works, anywhere: you talk to Telegram, not to
the server, and the database is on the server's own disk. Once, on the server:

```sh
curl -fsSL https://get.docker.com | sh
sudo ufw allow OpenSSH && sudo ufw enable      # SSH is the only way in
```

Log in with an SSH key, not a password. The user you deploy with must be allowed to run
`docker` (root, or a member of the `docker` group).

**2. Secrets.** On your laptop:

```sh
cp .env.example .env.prod
```

Fill in the production bot token, the DeepSeek key and the access key. This file stays on your
laptop. It is never copied to the server or baked into the image, and git ignores it.

**3. Ship it.**

```sh
make deploy SERVER=user@your-server
```

This builds the image on the server over SSH and starts the bot. On its first start nheww
creates the database in the volume. Run the same command again after any change to update; if
the new version needs a different database schema, it upgrades the database itself (see
"Upgrades" below).

```sh
make prod-status SERVER=...     # is it up and healthy?
make prod-logs SERVER=...
make prod-sql SERVER=...        # a SQL prompt on the production database
make backup SERVER=...          # copy the database into the backup folder right now
make backup-pull SERVER=...     # copy the server's backups to ./backups on your laptop
make prod-stop SERVER=...       # stop the bot; the database volume is kept
```

### Backups

nheww copies its database every day at 03:00 (household clock) into `backups/` next to it
(`/data/backups` in the volume) and keeps the copies of the last 30 days
(`NHEWW_BACKUP_KEEP_DAYS`). A copy is taken while the bot works and is a complete SQLite
database, `nheww-YYYY-MM-DD_HHMM.db`. The copies live on the same disk as the database, so a
lost server loses them too: run `make backup-pull` now and then so they also live on your
laptop. They are not encrypted.

To restore one, stop nheww, put the copy in the place of the database, and start it again:

```sh
make prod-stop SERVER=...
DOCKER_HOST=ssh://user@your-server docker run --rm -v nheww-prod_data:/data -v "$PWD/backups:/b:ro" \
  alpine sh -c 'rm -f /data/nheww.db-wal /data/nheww.db-shm && cp /b/nheww-2026-12-02_0300.db /data/nheww.db && chown 10001:10001 /data/nheww.db'
make deploy SERVER=...
```

A copy from an earlier version of nheww is upgraded when nheww starts on it. One from a newer
version is refused.

### Upgrades

When a new version of nheww starts on a database from an earlier one, it upgrades it: it copies
the database into the backup folder (`nheww-YYYY-MM-DD_version-N.db`, N being the version it was
at; kept as long as the daily copies), then runs the migrations that are missing. A start with
nothing to upgrade makes no copy.

- **An upgrade that fails** changes nothing. nheww stops with `Cannot start: The migration ...
  failed`, and the previous version of nheww still runs on the database.
- **Going back to an earlier version** after an upgrade that worked: the earlier version refuses
  the database (`Cannot start: The database is at version ...`). Restore the copy taken before
  the upgrade, as above; what was recorded since is lost.

### Starting from scratch

This erases every entry and every login: pull a backup first if they matter. It is needed only
to begin anew, or for a database made before nheww had migrations, which cannot be upgraded
(`Cannot start: The database was made before nheww had migrations`). nheww leaves such a database
as it was; erase it, and the next start creates a new one.

- Local: `make wipe`, then `make up`.
- Production: stop the bot and delete its volume, then deploy:

```sh
make prod-stop SERVER=...
DOCKER_HOST=ssh://user@your-server docker volume rm nheww-prod_data
make deploy SERVER=...
```

`nheww init` creates the database, or upgrades it, without starting the bot.

## What it costs

| | |
|---|---|
| DeepSeek (model, receipt reading, voice) | about US$1–3 a month at ~30 messages a day |
| Server (bot and database) | US$0–5 a month |

**A run** is the unit of cost: one time nheww puts the model to work on one thing, which is
a message from a logged-in person, a button tap, or a scheduled report. In a run the program
builds the context from the database and calls the model; the model either answers or asks
for a tool (record an entry, query the ledger, ask a question), the program carries that out
and calls the model again with the result, and so on until there is an answer (at most
`NHEWW_MAX_STEPS` calls, 10 by default). Each run is one row in the table `runs`. Measured
against the real API: "valeu" is a run of one call, about 8,000 input tokens, US$0.001; an
expense is a run of two or three calls, about US$0.0025. A subject (*assunto*) has one run
per message in it: the expense is one run, your answer to its question is another. An expense
that nheww has to ask about before recording (who was paid, what it was for) costs one more
run of one call, the question itself; the more history the ledger has, the less often that
happens.

The model cost is an estimate from DeepSeek's price list and the size of nheww's prompts.
Every message from a logged-in person costs a run, small talk and off-topic questions included;
a message sent while a question of nheww's is pending costs one more small call, to decide
which thread it belongs to (a Telegram reply decides that without a call), and a receipt photo
or a voice note one more, to read or hear it. Each report is one run: the daily one adds about
30 a month. Messages from people who are not logged in, the key and "sim" steps, `/ajuda`, and
the lines about threads call no model and cost nothing; neither does the history of who was
paid, which is a database query. `NHEWW_DAILY_RUN_LIMIT` (default
300) is the most runs in one day, everyone's together; past it nheww says that the daily limit
was reached and answers again the next day. To see real usage:

```sql
SELECT substr(started_at, 1, 7) AS month, count(*) AS runs,
       sum(prompt_tokens) AS input_tokens, sum(completion_tokens) AS output_tokens
FROM runs GROUP BY 1 ORDER BY 1;
```

## Settings

Everything is configured through environment variables; `.env.example` lists them all with
explanations. The ones you may want to change:

| Variable | Default | |
|---|---|---|
| `NHEWW_ACCESS_KEY` | none, required | what people type to log in and to authorize a destructive operation |
| `NHEWW_THREAD_MINUTES` | `10` | how long nheww waits for an answer before closing the thread, and how long a settled subject stays in mind for a follow-up |
| `NHEWW_AGENT_MODEL` | `deepseek-flash` | currently DeepSeek V4.1 Flash; `deepseek-v4-pro` is stronger and about 4x the price |
| `NHEWW_REASONING_EFFORT` | `high` | `low` or `off` is faster and cheaper |
| `NHEWW_CREDIT_RETRY_SECONDS` | `60` | while the model has no credits, how often nheww tries again |
| `NHEWW_STT_PROVIDER` | `deepseek` | `openai` + the `NHEWW_STT_*` settings to use Whisper elsewhere |
| `NHEWW_DAILY_SUMMARY`, `NHEWW_WEEKLY_SUMMARY`, `NHEWW_MONTHLY_SUMMARY` | `true` | the reports: every day at 10:00, Mondays at 16:00, the 1st at 15:00; `false` turns one off |
| `NHEWW_TIMEZONE` | `America/Manaus` | the household's clock: what "hoje" means, the day of each entry, the hours of the reports and of the backup |
| `NHEWW_DATABASE` | `data/nheww.db` (`/data/nheww.db` in Docker) | the database file |
| `NHEWW_BACKUP`, `NHEWW_BACKUP_KEEP_DAYS` | `true`, `30` | the daily copy of the database, and how many days of copies are kept |

## Code map

```
src/nheww/
  telegram.py    Telegram in and out: private chats, albums, buttons, sending
  gate.py        login by key and name; key + "sim" before anything is destroyed
  engine.py      the queue (people in parallel, each person in order) -> router -> one agent
                 run -> replies, with the lines that open and close a thread
  router.py      new thread, or the continuation of one that is waiting?
  perception.py  receipt photo / voice note / PDF -> text
  agent.py       the model loop          llm.py      DeepSeek client
  tools.py       what the model may do   prompts.py  what the model is told (in English)
  store.py       all SQL                 db.py       SQLite: types, upgrades, the
                                                     model's queries (the ledger, read-only,
                                                     and nothing else), backups
  charts.py      report charts           scheduler.py  expiry, credit retries, reports, backup
  console.py     the terminal chat       migrations/   the database schema, step by step
tests/           unit tests, database tests, a fake Telegram and a fake DeepSeek
```
