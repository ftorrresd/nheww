# nheww

A household finance assistant that lives in a Telegram group with the two of you. You tell it
what you spent or received (a photo of a receipt, a sentence, or a voice note) and it keeps
the ledger, asks when something is unclear, and answers questions about your money.
It talks in Brazilian Portuguese.

```
Ana:    [photo of a Pix receipt]
nheww:  ✅ Gasto registrado com sucesso.
        Padaria Pão Quente — R$ 89,90, Pix, Alimentação (#41)

Bruno:  paguei 250 no mercado
nheww:  ✅ Gasto registrado com sucesso.
        Compra no mercado — R$ 250,00, Mercado (#42)
nheww:  Bruno Qual foi a forma de pagamento?     [Pix] [Crédito] [Débito] [Dinheiro]
Bruno:  crédito
nheww:  ✅ Lançamento #42 atualizado.
        Compra no mercado — R$ 250,00, crédito, Mercado (#42)

Ana:    quanto gastamos com mercado este mês? manda um gráfico por categoria
nheww:  Gastos com Mercado em dezembro: R$ 1.840,00 em 12 lançamentos...  [chart]
```

nheww writes in a serious, direct tone, without slang. The only emojis are three status marks
at the start of a line: ✅ done, ⚠️ something is missing or needs attention, ❌ failed. The
tone is set in the "How you talk" section of `src/nheww/prompts.py`.

How it is built and why: [docs/DESIGN.md](docs/DESIGN.md).

## Using it in the group

The group is nheww's: everything either of you sends there is taken as meant for it. Nobody
has to write `@nheww`.

| You do | nheww does |
|---|---|
| Write an expense or income, in your own words, or say it in a voice note | Records it: amount, when, who, method (Pix, TED, crédito, débito, dinheiro, boleto...), category, notes |
| Send a receipt photo or PDF | Reads the receipt and records it; the receipt stays linked to the entry |
| Answer nheww's question by tapping a button, by replying, or by just typing the answer | Completes the entry it asked about |
| Say what was wrong ("foi no débito", "foi 54, não 45", "apaga esse") | Corrects what it just did. To correct something older, reply to nheww's message about it or give the number ("apaga o #42") |
| Ask anything: "quanto gastamos em outubro?", "compara com setembro", "manda o comprovante do #41" | Answers from the ledger, with a chart when it helps |
| "lembra que mercado é sempre no crédito do Bruno" | Remembers it for next time |
| "anota no #41 que foi presente da mãe" | Adds a note to the entry; notes are searchable later |

A message that is not a reply is read as part of the previous conversation when it comes within
10 minutes of it (`NHEWW_FOLLOW_UP_MINUTES`); after that it starts a new one. A reply always
belongs to the conversation of the message it answers.

Every entry keeps two timestamps: when it happened and when you reported it. nheww takes the
day and the time from the receipt or from what you say ("ontem", "às 20h"); whatever it does
not know is copied from the moment you sent the message, so with nothing said the two are the
same.

Categories are created as you go and can be renamed or merged by asking. Nothing is ever
hard-deleted: "apaga o #42" hides the entry from reports and "restaura o #42" brings it back.
Voice notes can be up to 2 minutes. A summary of the week arrives on Mondays at 08:00 and the
month's closing on the 1st. `/ajuda` shows a short help in the group.

## Try it on your machine

You need Docker. For `make test` and `make lint` you also need [uv](https://docs.astral.sh/uv/).

```sh
make test          # starts a local Postgres and runs the test suite (no keys needed)
make test-docker   # the same, entirely inside Docker
```

To talk to it you need a DeepSeek API key (<https://platform.deepseek.com>):

```sh
cp .env.example .env      # put DEEPSEEK_API_KEY in it
make console              # a chat in your terminal: no Telegram involved
```

```
Ana> paguei 45 no almoço, pix
Ana> /foto /samples/recibo.jpg          put files in ./samples first
Ana> /audio /samples/gasto.ogg
Ana> /b 104 2                           tap button 2 of message #104
Ana> /r 102 foi no débito               reply to message #102
Ana> /eu 2                              speak as the second person
```

Charts from the terminal chat are saved in `./out`. The local database is separate from
production; `make wipe` empties it.

To test in real Telegram, create a **second bot** just for development (next section), put its
token in `.env`, then:

```sh
make up        # local Postgres + the bot
make logs
make down
```

## Create the Telegram bot

Do this twice: one bot for production, one for development. Two programs cannot share one bot.

1. Talk to [@BotFather](https://t.me/BotFather): `/newbot`. Telegram requires the username to
   end in `bot` (for example `nheww_bot`). Keep the token.
2. `/setprivacy` → choose the bot → **Disable**. With privacy mode on, Telegram only delivers
   commands, replies to the bot, and messages containing its exact username, so nheww would
   never see a plain "paguei 45 no almoço". With it off, nheww receives every message in the
   group, and by default it handles and stores every one of them: use the group for nheww
   only.
3. Create the group, add your wife and the bot. (If the bot was already in the group when you
   changed privacy mode, remove it and add it again.)
4. `/setjoingroups` → **Disable**, so nobody can add your bot to another group.
5. Start nheww with `NHEWW_CHAT_ID` and `NHEWW_ALLOWED_USER_IDS` still empty. In this state it
   answers only one command. Each of you sends `/id` in the group; it replies with the group id
   and your user id.
6. Put the group id in `NHEWW_CHAT_ID` and both user ids, comma separated, in
   `NHEWW_ALLOWED_USER_IDS`. Restart. From now on nheww ignores everyone else and every other
   chat.

The list changes in two cases, and `/id` gives the number for both:

- **Someone joins later.** They send `/id` in the group; add their user id to
  `NHEWW_ALLOWED_USER_IDS`, after a comma.
- **nheww goes silent after a change to the group's settings.** Telegram gives a group a new id
  when it turns it into a supergroup (making the history visible to new members does that, for
  example). Send `/id` in the group and put the new chat id in `NHEWW_CHAT_ID`.

Then restart: `make up` locally, `make deploy SERVER=...` in production. Change `.env` and
`.env.prod` alike.

## Deploy

One small server runs two containers: the bot and a daily backup job. The database is Neon.
Nothing listens on the internet: the bot connects out to Telegram.

**1. Database.** A free project at <https://neon.com>, Postgres 18 (the version the local
database and the backup job use). Its connection string goes in `DATABASE_URL`; the pooled
address Neon shows by default is fine.

**2. Server.** Any Linux VPS with 1 GB of RAM works, but rent it **in the same region as the
database** (for a Neon project in `aws-us-east-2`, that is the US East). nheww makes about 20
database calls per message, so distance multiplies: measured from Brazil to a database in
Ohio, each call took 0.8 s. Where the server is relative to you does not matter; you talk to
Telegram, not to the server. Once, on the server:

```sh
curl -fsSL https://get.docker.com | sh
sudo ufw allow OpenSSH && sudo ufw enable      # SSH is the only way in
```

Log in with an SSH key, not a password. The user you deploy with must be allowed to run
`docker` (root, or a member of the `docker` group).

**3. Secrets.** On your laptop:

```sh
cp .env.example .env.prod
```

Fill in the production bot token, the DeepSeek key, the Neon connection string, and the two id
settings. This file stays on your laptop. It is never copied to the server or baked into the
image, and git ignores it.

**4. Ship it.**

```sh
make deploy SERVER=user@your-server
```

This builds the image on the server over SSH and starts everything. Database tables are created
on first start. Run the same command again after any change to update.

```sh
make prod-status SERVER=...     # is it up and healthy?
make prod-logs SERVER=...
make backup SERVER=...          # take a backup right now
make backup-pull SERVER=...     # copy the server's backups to ./backups on your laptop
make prod-stop SERVER=...
```

### Backups

The backup job dumps the whole database once a day (06:00 UTC, 03:00 in Brazil) and keeps
30 days on the server. Run `make backup-pull` now and then so a copy also lives on your laptop.

To encrypt backups, install [age](https://age-encryption.org), run `age-keygen -o key.txt`, and
put the public key (`age1...`) in `BACKUP_AGE_RECIPIENT` in `.env.prod`. Keep `key.txt` off the
server.

To restore into a new, empty database:

```sh
age -d -i key.txt backups/nheww-2026-12-02_0600.dump.age > nheww.dump    # only if encrypted
pg_restore --no-owner --no-acl -d "$NEW_DATABASE_URL" nheww.dump
```

## What it costs

| | |
|---|---|
| DeepSeek (model, receipt reading, voice) | about US$1–3 a month at ~30 messages a day |
| Neon | free plan |
| Server | US$0–5 a month |

The model cost is an estimate from DeepSeek's price list and the size of nheww's prompts.
Every message in the group costs a model run, small talk included.
`NHEWW_DAILY_RUN_LIMIT` (default 300) caps a runaway day. To see real usage:

```sql
SELECT date_trunc('month', started_at) AS month, count(*) AS runs,
       sum(prompt_tokens) AS input_tokens, sum(completion_tokens) AS output_tokens
FROM runs GROUP BY 1 ORDER BY 1;
```

## Settings

Everything is configured through environment variables; `.env.example` lists them all with
explanations. The ones you may want to change:

| Variable | Default | |
|---|---|---|
| `NHEWW_TRIGGER` | `all` | `mention` makes nheww act only on `@nheww` and on replies to it, and ignore the rest of the group |
| `NHEWW_FOLLOW_UP_MINUTES` | `10` | how long a conversation stays open to a message that is not a reply; `0` = replies only |
| `NHEWW_AGENT_MODEL` | `deepseek-flash` | currently DeepSeek V4.1 Flash; `deepseek-v4-pro` is stronger and about 4x the price |
| `NHEWW_REASONING_EFFORT` | `high` | `low` or `off` is faster and cheaper |
| `NHEWW_STT_PROVIDER` | `deepseek` | `openai` + the `NHEWW_STT_*` settings to use Whisper elsewhere |
| `NHEWW_WEEKLY_SUMMARY`, `NHEWW_MONTHLY_SUMMARY` | `true` | automatic summaries, Monday and day 1, 08:00; `false` turns one off |
| `NHEWW_TIMEZONE` | `America/Sao_Paulo` | |

## Code map

```
src/nheww/
  telegram.py    who may talk, which messages are for nheww, sending replies
  engine.py      one message in -> one agent run -> replies out
  perception.py  receipt photo / voice note / PDF -> text
  agent.py       the model loop          llm.py      DeepSeek client
  tools.py       what the model may do   prompts.py  what the model is told (in English)
  store.py       all SQL                 db.py       pool, migrations, read-only query guard
  charts.py      report charts           scheduler.py  reminders and summaries
  console.py     the terminal chat       migrations/   the database schema
tests/           unit tests, database tests, a fake Telegram and a fake DeepSeek
ops/             backup job, local database setup
```
