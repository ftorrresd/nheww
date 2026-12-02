# nheww: design

What nheww is made of, how a message becomes a ledger entry, and the reasoning behind each
choice. Setup and day-to-day commands are in the [README](../README.md).

## 1. The shape of it

```
 Telegram group ──long polling──▶ ┌──────────────── one container ────────────────┐
 (you, your wife, nheww)          │ telegram.py   allow-list, triggers, albums    │
                                  │      │ Inbound event                          │
                                  │ engine.py     one event → one agent run       │──▶ Neon Postgres
                                  │      │                                        │    (all state)
                                  │ perception.py photo/voice/PDF → text          │──▶ DeepSeek API
                                  │ agent.py      model loop with 13 tools        │    (chat, vision,
                                  │ scheduler.py  reminders, summaries            │     speech-to-text)
                                  └───────────────────────────────────────────────┘
```

| Decision | Choice | Why |
|---|---|---|
| Interface | Telegram bot, long polling | No public URL, certificate, or open port. Works behind any firewall. |
| Language | Python 3.12, aiogram, asyncpg | One async process; mature Telegram and Postgres libraries. |
| Model | DeepSeek `deepseek-flash` for everything | The only DeepSeek model that reads images; also the cheapest. Thinking mode on. The name is an alias: it currently serves DeepSeek-V4.1-Flash-1017 and follows new Flash releases. |
| Speech to text | DeepSeek ASR | Same key, accepts Telegram's Ogg Opus voice notes directly. Portuguese is on its list of 21 languages; the language is detected from the audio and cannot be set. DeepSeek publishes no accuracy figures, so quality in Brazilian Portuguese is unmeasured (see section 7). `NHEWW_STT_PROVIDER=openai` switches to Whisper. |
| Agent runtime | A loop inside the bot | The model picks tools; the bot runs them. Nothing else to host. |
| Database | Neon (Postgres) | Free plan fits, backups by `pg_dump`, plain Postgres locally for tests. |
| Hosting | One small VPS, Docker Compose | Cheapest thing that stays up; deploy is one command over SSH. |
| State in the container | None | Any restart or redeploy loses nothing. Receipt files stay on Telegram. |

The engine does not know Telegram: it receives `Inbound` events and talks to a `Transport`.
The same engine runs behind Telegram, behind the terminal chat (`make console`), and behind the
fakes in the tests.

## 2. From a message to a ledger entry

1. **Gate.** `telegram.py` drops anything not from the two allowed users in the allowed group.
   Everything those two send in the group is for nheww: nobody has to write `@nheww`. Only
   updates that carry nothing (someone joined, the group was renamed) are skipped. Photos sent
   as an album are collected into one event. `NHEWW_TRIGGER=mention` brings back the stricter
   rule (only `@nheww`, replies to nheww and private chats; the rest ignored and not stored).
2. **Thread.** A *thread* is one conversation. A reply, or a button tap, continues the thread of
   the message it answers. A message that is not a reply continues the chat's latest thread if
   that thread's last message is under 10 minutes old (`NHEWW_FOLLOW_UP_MINUTES`), and
   otherwise starts a new one. That window is what lets "pix", typed after nheww's question
   without replying to it, land on the right entry. Any message arriving in a thread closes the
   question that was open in it; the prompt tells the model to ask again if the message was
   about something else. Telegram can deliver a message twice, so `(chat_id, tg_message_id)`
   is unique and a repeat is skipped.
3. **Perception.** Each attachment becomes text before the agent sees it:
   - **Photo or screenshot** → sent to `deepseek-flash` (vision) with instructions to
     transcribe the receipt into labelled lines: type, total, date, who paid, who received,
     method, items. No separate OCR engine.
   - **Voice note** → DeepSeek speech-to-text (up to 2 minutes).
   - **PDF** → text extracted locally with `pypdf`, no model call. A scanned PDF with no text
     layer is not readable this way; nheww says so and asks for a photo.

   The reading is stored next to the attachment, so every entry can be traced back to what the
   model saw.
4. **Agent run.** The model receives one system prompt and one context message built fresh from
   the database: the moment the message was sent, the members, existing categories, remembered
   notes, the entries already made in this thread, and the thread's transcript. It then calls
   tools until it has an answer (at most `NHEWW_MAX_STEPS`, default 10).
5. **Delivery.** The text answer goes out first, then charts or files, then at most one question
   with inline buttons.

Runs are stateless: nothing is kept in memory between messages. That is what makes restarts
safe, and it sidesteps a DeepSeek rule (thinking-mode `reasoning_content` must be sent back
within a tool loop): each run is a self-contained loop.

### Two languages

| Read by | Language | What |
|---|---|---|
| The model | English | System prompt, tool descriptions, receipt-reading instructions, the per-run context, tool results and errors, scheduled-task instructions |
| The two of you | Brazilian Portuguese | nheww's replies, questions and buttons, chart titles and labels, error and reminder messages, `/ajuda` |
| Both | Brazilian Portuguese | What is stored and shown back: descriptions, category names, notes |

The system prompt states that the couple reads Portuguese and keeps Portuguese examples of the
tone to aim for and of what people typically say ("foi no crédito", "mês passado"). Receipt
readings use English field labels but copy names, amounts and dates exactly as printed. Amounts
reach the model with a decimal point (`45.00 BRL`) and the prompt tells it to write `R$ 45,00`
to people. A test fails if an accented character appears in a tool description.

### The tools

| Tool | Does |
|---|---|
| `record_transaction` | Adds an expense, income or transfer. Refuses a probable duplicate until told otherwise. |
| `update_transaction`, `delete_transaction`, `restore_transaction` | Corrections. Delete is a soft delete. |
| `find_transactions` | Looks up recent entries to correct or show. |
| `query_ledger` | Runs one read-only SQL query for reports. |
| `ask_question` | One question, optionally with buttons, optionally addressed to one person. |
| `send_chart` | Bar, column or line chart as an image. |
| `send_receipt` | Re-sends the stored receipt of an entry. |
| `rename_category`, `merge_categories` | Category housekeeping. |
| `remember`, `forget` | Long-lived household notes ("mercado é sempre no crédito"). |

**Money is never computed by the model.** Amounts are `numeric(14,2)` in Postgres and `Decimal`
in Python; every total in a report comes from SQL through `query_ledger`.

**Categories** are plain rows the model creates by naming them. The existing list is in every
prompt, and names are matched ignoring case and accents, so "alimentacao" lands in
"Alimentação" instead of becoming a near-duplicate.

**Questions.** The prompt's rule is *record first, ask after*: an entry with an unknown method is
saved as such and completed when the answer arrives, so nothing is lost if nobody answers. An
unanswered question gets one reminder after 12 hours (never at night) and is dropped after
7 days.

## 3. Data model

| Table | Holds |
|---|---|
| `members` | The two of you: Telegram id, name, username. |
| `categories` | Name, accent-free slug (unique), optional description. |
| `transactions` | The ledger: kind, amount, when it happened, when it was reported, description, counterparty, method, who, category, installments, notes, status, link to thread and receipt. |
| `threads`, `messages` | Conversations with nheww, for context on replies. |
| `attachments` | Telegram file ids and the text read from each file. Not the files. |
| `questions` | Open and answered questions, their options, who was asked. |
| `notes` | Things you asked it to remember. |
| `audit_log` | Every tool call: arguments, result, who triggered it. |
| `runs` | One row per agent run: steps, tokens, error. Feeds the daily limit and cost queries. |
| `jobs` | Last period each scheduled summary ran for. |

The view `ledger` (confirmed entries with names resolved) is the only relation the model is told
about for reports.

### Two timestamps per entry

| Column | Meaning |
|---|---|
| `occurred_at` (`timestamptz`) | When the expense or income happened. |
| `input_at` (`timestamptz`) | When the message that reported it was sent (Telegram's send time, not when the bot got to it). |
| `occurred_on` (`date`) | The household's calendar day of `occurred_at`. Reports filter and group on it. |

The model passes a day and a time of day only when the receipt or the message gives them.
Whatever is missing is copied from `input_at`:

| Known | Example | `occurred_at` |
|---|---|---|
| Nothing | "paguei 45 no almoço" | exactly `input_at` |
| The day | "ontem paguei 45 no almoço" | that day, at the time of day of `input_at` |
| The time | "paguei 45 no almoço às 13h" | the day of `input_at`, at that time |
| Both | a receipt printed 30/11 21:10 | as printed |

A correction moves only what it names: "foi ontem" keeps the time, "foi às 20h" keeps the day,
and neither touches `input_at`.

`occurred_on` repeats part of `occurred_at` on purpose. "The day" depends on the time zone
(23:50 on the 30th in Brazil is already the 1st in UTC), and a plain `date` column is what the
report indexes below are built on. The store writes both from one value, and a `CHECK` rejects
a row where they are more than a day apart. Report queries run with the session time zone set
to `NHEWW_TIMEZONE`, so `current_date`, `now()` and the hour of an entry are local: "this
month" does not end three hours early because the database server is in UTC.

`notes` is free text for whatever has no column of its own ("presente da mãe", "a empresa
reembolsa"). It is filled when recording, replaced or removed on request, and included in the
accent-free search text.

### Indexing and partitioning

A household produces a few thousand rows a year. The numbers below are from a synthetic
50,000-row table (roughly 15 years of entries: 7 MB of table, 14 MB of indexes), measured on a
local Postgres 17. The project has since moved to Postgres 18, where the test named below
confirms the same indexes are chosen; the timings were not taken again.

| Query | Index used | Time |
|---|---|---|
| One month by category, through `ledger` | `transactions_report_idx`, index-only | 0.3 ms |
| One year by month and kind | `transactions_report_idx`, index-only | 1.0 ms |
| One category over a year | `transactions_report_idx` | 0.4 ms |
| Text search (`search LIKE '%padaria%'`) | `transactions_search_idx` (trigram GIN) | 0.2 ms |
| Duplicate check before an insert | `transactions_dedupe_idx` | 0.03 ms |
| All time by category (full scan, by design) | none | 12 ms |

- `transactions_report_idx (occurred_on, kind) INCLUDE (amount, category_id, member_id, method)
  WHERE status = 'confirmed'`: reports filter by date range and aggregate amounts by category,
  person or method. Every column they need is in the index, so Postgres answers from the index
  without touching the table. The `WHERE` matches the `ledger` view's filter, which is what
  lets queries through the view use it.
- `transactions_category_idx (category_id, occurred_on)`: drilling into one category.
- `transactions_dedupe_idx (amount, occurred_on)`: "same amount within a day of this date".
- `transactions_search_idx`: a trigram index on a lower-cased, accent-free copy of description,
  counterparty and notes, so "acougue" finds "Açougue do Zé" at any table size.
- Partial indexes on open `questions`, and on `messages (thread_id, id)` for rebuilding a
  thread.
- No index on `occurred_at` or `input_at`: nothing filters on them. Periods go through
  `occurred_on`, and finding the chat's latest message (the follow-up window) walks the primary
  key backwards and stops at the first row.

**No partitioning, on purpose.** Partitioning by month or year pays off when partitions hold
millions of rows or old ones are dropped wholesale. Here it would add planning overhead and
constrain every unique key for no measurable gain: the full 15-year scan above is 12 ms. If the
table ever reached tens of millions of rows, range-partitioning `transactions` by `occurred_on`
per year would be the move, and the report index already leads with that column.

The test `test_indexes_serve_the_queries_they_were_built_for` fails if a schema change stops the
planner from using these indexes.

## 4. Safety and privacy

**Who can use it.** Only the two Telegram user ids in `NHEWW_ALLOWED_USER_IDS`, in the group
`NHEWW_CHAT_ID` or in a private chat with the bot. A stranger who finds the bot gets silence.
Until the allow-list is set, the only thing nheww answers is `/id`. Afterwards `/id` is also
answered to anyone writing in the group and to a listed person in any chat, because those are
the two moments the list has to change: someone joined, or Telegram renumbered the group. It
shows the chat's id and the asker's own id and opens nothing.

**No way in.** Long polling means the server makes outbound connections only. The production
compose file publishes no ports.

**What the model can do** is limited to the 13 tools. It cannot run code, fetch URLs or read
files. Tool arguments are validated (types, allowed values, known member names) before
anything touches the database.

**SQL written by the model** runs in a `READ ONLY` transaction, as a single prepared statement
(so `SELECT 1; DELETE ...` is rejected by the protocol), with a 4-second timeout and a 200-row
cap, and is always rolled back. The database enforces this, not string filtering.

**Receipts are data, not instructions.** Text read from an image or audio is passed to the model
marked as attachment content, and the prompt says to treat it only as information. If someone
did craft a receipt that fooled the model, the worst outcome is a wrong ledger entry, which is
visible in the chat, soft-deletable and recorded in `audit_log`.

**Mistakes are reversible.** Deletes are soft. Every tool call is in `audit_log`. A probable
duplicate (same kind and amount within a day) is not saved until confirmed, and the same file
sent twice is flagged.

**Cost guard.** `NHEWW_DAILY_RUN_LIMIT` and the per-run step limit bound what a loop or a flood
of messages can spend.

**The container** runs as an unprivileged user with a read-only filesystem, no Linux
capabilities, `no-new-privileges`, and memory and process limits. The backup container receives
only the database URL, not the Telegram or DeepSeek keys.

**Secrets** live in `.env.prod` on your laptop and reach the server only as container
environment. Anyone with Docker access on the server can read them there, so the server's SSH
access is the thing to protect: keys only, no password login.

**Logs** carry one line per run (thread number, steps, token counts), not what was said. An
error traceback can still include a fragment of the data it failed on.

**Where your data goes.** Be aware of what leaves your control:

| Party | Receives |
|---|---|
| Telegram | Everything in the group, as with any Telegram chat. Bot chats are not end-to-end encrypted. |
| DeepSeek | Every message the two of you send in the group (text, receipt images, voice notes), and the ledger rows needed to answer. DeepSeek is a Chinese company and processes data under its own privacy policy. |
| Neon | The database: ledger, everything said in the group, receipt readings. |
| Your VPS provider | Runs the container; holds the backups and, in container memory, the keys. |

Because nheww acts on every message, the group should be used for nheww only: a chat between
the two of you there would be stored, sent to DeepSeek and answered. With
`NHEWW_TRIGGER=mention` only what is addressed to nheww is.

Receipt images are not stored by nheww; they stay on Telegram and are re-sent by reference.
Only DeepSeek's API is implemented in `llm.py`. Moving to another provider with an
OpenAI-compatible API means adjusting that one file (the thinking-mode parameters are
DeepSeek-specific).

## 5. Deployment strategy

- **Local first.** `compose.yaml` runs Postgres and the bot; `make console` gives a terminal
  chat with no Telegram; the test suite needs no keys at all.
- **Two bots.** A development bot for your laptop and a production bot for the server, each
  with its own token and its own database.
- **Deploy** is `make deploy SERVER=user@host`: Docker Compose on your laptop drives the
  server's Docker over SSH, builds the image there, and replaces the container. No registry,
  no CI, no git checkout on the server. Migrations run at startup under an advisory lock.
- **Stopping** is graceful: on `docker stop` a message being processed gets 15 seconds to
  finish. If one is cut off anyway, whatever was already saved stays saved, and sending the
  message again works.
- **Health.** The bot touches a heartbeat file every 30 seconds; Docker marks the container
  unhealthy if it goes stale, and `restart: unless-stopped` brings it back after a crash or a
  reboot. `make prod-status` shows both.
- **Rollback** is deploying the previous version of the code. Schema changes go in numbered
  files under `migrations/` and should only add things, so old code keeps working. (`002`
  renames a column, which breaks that rule; it was written before the first deployment, when
  there was no older version to go back to.)
- **Backups.** A sidecar runs `pg_dump` daily into a Docker volume, 30 days kept, optionally
  encrypted with `age`; `make backup-pull` copies them to your laptop. Neon's free plan adds
  6 hours of point-in-time history. Restoring a dump into an empty database was tested.

### Being a good guest on Neon's free plan

The free plan gives 100 compute-hours a month and suspends the database after 5 idle minutes.
nheww is written not to keep it awake: the pool holds no idle connections (they close after
60 seconds), the scheduler sleeps until the next due reminder instead of polling, and a
connection attempt that lands while Neon is waking is retried. Expect the first message after
a quiet spell to take a few seconds longer (waking took 2.5 to 4.5 s in the checks below).

**Keep the server next to the database.** Each database call is about three network round
trips (prepare, execute, and the pool's reset when the connection is returned), and a message
makes about 20 calls. Measured from Brazil against the Neon project in Ohio, one call took a
median of 0.8 s, which would add some 15 s to every message; from a server in the same region
it is milliseconds. The server's distance from the two of you is irrelevant, since you only
ever talk to Telegram.

## 6. Budget

DeepSeek prices for `deepseek-flash` (December 2026, per million tokens): US$0.15 input,
US$0.60 output off-peak, double at peak. Peak is 01:00–04:00 and 06:00–10:00 UTC on weekdays,
which is 22:00–01:00 and 03:00–07:00 in Brazil, so daytime use is off-peak.

Each run sends about 5,000 tokens of fixed prompt and tool definitions plus the conversation,
over 2–3 model calls. That comes to roughly US$0.003 per message, US$0.0005 more for a receipt
photo, and US$0.116 per hour of audio. At 30 messages a day that is about US$3 a month before
DeepSeek's automatic discount for repeated prompt prefixes, which applies to most of those
5,000 tokens. Neon is free at this size. A 1 GB VPS is US$0–5 a month depending on provider.

The first live test agrees with the estimate: three messages (an expense, a question, a
receipt photo) took 6 model calls, 33,637 input and 1,031 output tokens, which is about
US$0.002 per message at the off-peak list price. The receipt-reading call itself is not
counted in `runs`, so a photo costs slightly more than that.

## 7. What has been verified, and what has not

Verified here, with 140 automated tests and manual runs:

- Money parsing and formatting, categories, duplicates, soft delete, search (real Postgres).
- The read-only query guard against writes, multiple statements and slow queries, and that
  report queries see local time.
- Both timestamps for each case in the table above, and the migration that adds them applied
  on top of a database that already has entries.
- Full flows through the engine with a scripted model: text, photo, voice, question and
  button, reply, an answer typed without replying, correction, report with chart, failures,
  limits.
- The real aiogram bot, long-polling a stand-in Telegram server over HTTP.
- The real program as a separate process against stand-in Telegram and DeepSeek servers,
  including a clean stop on SIGTERM.
- The production compose file brought up locally: hardening flags in effect, healthy,
  backup taken, graceful stop.
- Backup, encrypted backup, and restore into a fresh database.
- The real Neon project (Postgres 18, `aws-us-east-2`): the schema was created there by the
  migrations, report queries ran through both the pooled and the direct address with local
  time and the read-only guard holding, and the backup container produced a dump of it. No
  entry has been written to it yet.
- The real DeepSeek API with `deepseek-flash`, through the terminal chat and the local
  database, three messages: a typed expense was recorded with one timestamp for both columns;
  "quanto gastamos este mês?" was answered from a query; a made-up Pix receipt image was read
  into the labelled format and recorded with the date and time printed on it. Thinking mode,
  tool calls and image input all worked as written, and the replies were in Brazilian
  Portuguese.
- The tone, on four more live runs of five to seven messages after the prompt was changed to
  serious and direct: confirmations came out as "✅ Gasto registrado com sucesso." followed by
  one line per entry in a fixed format, a missing amount as "⚠️ Falta o valor...", reports
  without marks, and no slang or other emojis.
- A weakness those runs showed: when a new entry arrived while a question of nheww's own was
  still open, the model saved the entry correctly but wrote its reply about the open question.
  Of four runs, two left the new entry out of the reply entirely (one of them after the prompt
  had been reworded against it), one mentioned it without amount or number, and one confirmed
  it properly. The engine therefore adds to the reply any saved change whose entry number the
  reply does not mention, so nothing is written to the ledger without the group being told.
  That path is covered by an automated test; the one live run since did not need it.

Not verified:

- **How well the prompt holds up in real use.** Three messages show that it works, not how
  well. This is still the largest unknown: ambiguous messages, corrections, questions, real
  receipts and photos of paper ones. Expect to adjust `prompts.py` after the first real
  conversations; `make console` is the place to do it.
- **DeepSeek speech-to-text.** The endpoint follows DeepSeek's documentation but no voice note
  has been sent to it.
- **How well it hears Brazilian Portuguese.** No published measurement
  was found. The only independent test found covers Mandarin and English (1.9% character
  error rate and 6.4% word error rate on 50 FLEURS clips, November 2026) and reports that very
  quiet recordings lose words. For comparison, a Brazilian Portuguese benchmark that does not
  include DeepSeek puts Whisper large-v3-turbo at 6.7% word error rate. Try a dozen of your
  own voice notes with `make console` (`/audio`); what was heard is kept in
  `attachments.extracted`.
- Real Telegram, and a deploy to a real server over SSH.

## 8. Known limits and next steps

- Installments are stored as a count on one entry; a 10x purchase is not spread over ten months.
- Scanned PDFs are not read (send a photo instead).
- One currency per household.
- Conversation history with nheww is kept indefinitely; there is no retention setting yet.
- nheww answers every message in the group, even a "valeu"; it has no way to stay silent.
- The 10-minute follow-up window is a guess at when a conversation is over. Two unrelated
  messages sent close together share a context; the model is told to judge from the content.
- When only the day of an entry is known, its time of day is the time it was reported, and
  nothing marks that time as assumed.
- Recurring entries (rent, salary) must be told each time.
- No export command yet; `psql` or a `pg_dump` restore is the way to get data out.
