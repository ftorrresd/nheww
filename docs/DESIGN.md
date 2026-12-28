# nheww: design

What nheww is made of, how a message becomes a ledger entry, and the reasoning behind each
choice. Setup and day-to-day commands are in the [README](../README.md).

## 1. The shape of it

```
 private chats ──long polling──▶ ┌──────────────── one container ─────────────────┐
 (one per person,                │ telegram.py   private chats only, albums       │
  each with the bot)             │      │ Inbound event                           │
                                 │ gate.py       login; key + "sim" to destroy    │
                                 │      │ admitted events                         │
                                 │ engine.py     the queue: one line per person   │
                                 │      │                                         │
                                 │ router.py     new thread, or a continuation?   │
                                 │ perception.py photo/voice/PDF → text           │──▶ DeepSeek API
                                 │ agent.py      model loop with 12 tools         │    (chat, vision,
                                 │ scheduler.py  expiry, credits, backup          │     speech-to-text)
                                 │      │                                         │
                                 │ /data/nheww.db  SQLite: all state, the queue   │
                                 │                 too (a volume), and backups/   │
                                 └────────────────────────────────────────────────┘
```

| Decision | Choice | Why |
|---|---|---|
| Interface | Telegram bot, long polling, private chats | No public URL, certificate, or open port. Works behind any firewall. Each person has their own chat with the bot; there is no group. |
| Who may use it | An access key, then a name | Set once in the environment. No list of Telegram ids to maintain; a new person needs only the key. |
| Language | Python 3.12, aiogram, sqlite3 | One async process; a mature Telegram library, and the database driver that comes with Python. |
| Model | DeepSeek `deepseek-flash` for everything | The only DeepSeek model that reads images; also the cheapest. Thinking mode on. The name is an alias: it currently serves DeepSeek-V4.1-Flash-1017 and follows new Flash releases. |
| Speech to text | DeepSeek ASR | Same key, accepts Telegram's Ogg Opus voice notes directly. Portuguese is on its list of 21 languages; the language is detected from the audio and cannot be set. DeepSeek publishes no accuracy figures, so quality in Brazilian Portuguese is unmeasured (see section 7). `NHEWW_STT_PROVIDER=openai` switches to Whisper. |
| Agent runtime | A loop inside the bot | The model picks tools; the bot runs them. Nothing else to host. |
| Database | SQLite, one file in a Docker volume | In the bot's own process: no network between the bot and its data, nothing to run or pay for. A household's ledger is small and has one writer. See "The database" in section 3. |
| Hosting | One small VPS, Docker Compose | Cheapest thing that stays up; deploy is one command over SSH. |
| State in the container | None outside the volume | Any restart or redeploy loses nothing: the queue, the threads and a credit hold are all rows in the database file, which lives in a volume. Receipt files stay on Telegram. |

The engine does not know Telegram: it receives `Inbound` events and talks to a `Transport`.
The same engine runs behind Telegram and behind the fakes in the tests.

nheww writes only in answer to someone, to pass on what someone changed, or to say that a
subject expired or that the credits ended or returned. It used to send daily, weekly and monthly
reports, and charts as images; both were removed, along with a terminal chat for trying it
locally, because the shared-chat app (issue #1) will do their work: its Painel shows the figures, and
it runs locally. Asked for a chart, nheww answers with the figures in
text: it has no tool that sends an image, and the prompt says not to promise one.

### What the program decides and what the model decides

The model is good at reading a sentence or a receipt and bad at being a lock. So the rules
that must always hold are code, and the model is only told that they exist:

| Rule | Where it is enforced |
|---|---|
| Nobody is listened to before giving the key and a name | `gate.py`, before anything is queued, stored or sent to the model |
| nheww listens in private chats only | `telegram.py` and again in `gate.py` |
| Deleting an entry, merging categories and deleting a memory note need the key and then "sim" | `tools.py` (the tools execute nothing) and `gate.py` (the only caller of `execute_destructive`) |
| The key never reaches the model, the queue or the database | `gate.py` consumes the message and deletes it from the chat |
| Every message is assigned to one thread before the model runs; the model answers that thread and nothing else | `router.py`, `engine.py` |
| Which earlier subjects the model is shown as background to a possible follow-up: the same person's, settled in the last `NHEWW_THREAD_MINUTES` (three at most), and the one of the message they replied to | `store.earlier_threads`, `engine.py`. Whether the new message follows one of them is the model's decision |
| A Telegram reply names its thread by itself: the one the answered message belongs to, or a new one | `router.py`, without a model call |
| One person's events are worked one at a time, in arrival order; different people are served at the same time | `engine.py`, the `inbox` table |
| A person is told when a thread of theirs is opened, and when it is closed or forgotten | `engine.py`, fixed text: a line in the first and in the last message of the thread |
| Every entry has a counterparty, which is one row per name, and the model is shown what each one's entries have been | `tools.py` (a required argument), `store.py` (no insert without one, no update that removes it; the name is looked up or created; the history is a query) and the database (`NOT NULL`). Who it is, and which category the entry gets, stay the model's decision |
| A run that only asks ends at the question, which is the whole message; nothing is recorded in a run that began by asking about it | `agent.py` (the model is not called again) and `tools.py` (`record_transaction` is refused after such a question) |
| The person sees Telegram's own typing indicator while their message is worked on, and not after the answer; no message is written for it | `engine.py`, a `sendChatAction` signal every 4 seconds for as long as the router, the reading of attachments and the agent run last |
| Other users are told of every change, and shown every entry it touched | `engine.py` (`told`), from the record of what the tools did, not from the model's reply |
| An entry is always shown as the same six lines, to whoever recorded, changed or restored it, to the other users, and when it is asked about | `text.entry_card`, placed by `engine.py`; the model writes around the lines and never the lines |
| Without credits the queue stops and everyone is told, once | `engine.py`, `scheduler.py` |

The database repeats some of them as constraints: nobody is `active` without a name, names and
Telegram accounts are unique, a person has at most one pending authorization, an authorization
has only the five states the gate uses, and a queued event must belong to a known user.

## 2. From a message to a ledger entry

The path is fixed by the program: **gate → queue → router → one agent run on one thread →
reply → the others are told.**

1. **Telegram.** `telegram.py` drops anything that is not a private chat and anything sent by a
   bot. Photos sent as an album are collected into one event.
2. **Gate.** `gate.py` decides what happens to the event, one decision at a time:
   - *A person it has never seen* gets a row in `users` and "Olá. Sou o nheww, o assistente
     financeiro desta casa. O acesso é restrito: para começar, informe a chave de acesso, por
     favor."
   - *Awaiting the key.* A message that is the key and nothing else is accepted (upper and
     lower case are the same: a phone capitalises the first letter of a message); any other
     text counts as a wrong key. Five in a row and the person is ignored for 60 minutes:
     silence, because every answer would be one more guess granted. The first contact,
     commands and messages without text only repeat the prompt and are not counted. That
     includes `/start`, which Telegram's own "Iniciar" button sends when someone opens the bot
     and whose name cannot be changed, and `/entrar`, the same door with a Portuguese name.
   - *Awaiting the name.* A text of 2 to 40 characters with at least one letter, not used by
     someone else (compared ignoring case). Then the person is `active`, gets the help text,
     and the others are told that someone joined.
   - *Active, with an authorization pending.* The message is that authorization's answer (see
     "Destructive operations" below).
   - *Active.* A `/command` gets the help text; `/start` and `/entrar` first say that access
     is already granted. The key typed out of place is discarded with a notice. Everything
     else is admitted.

   A message that is the key is compared in constant time and then deleted from the chat (best
   effort: a failure to delete never breaks the login). Until a person is active nothing they
   send goes further than this module, so a stranger costs no model call and leaves no message
   in the database, only the `users` row. At startup `telegram.py` registers the command menu
   (`/entrar`, `/ajuda`, with Portuguese descriptions); if Telegram refuses, the bot runs
   without it.
3. **Queue.** An admitted event is written to `inbox`. Admission and enqueueing happen under
   one lock, so the queue's order is the order of arrival. Each person has their own line in
   it: a person's events are worked oldest first, one at a time, while different people's
   lines are worked at the same time (see "Several people at once" below). Telegram can
   deliver a message twice, so `(chat_id, tg_message_id)` is unique and a repeat is skipped.
   Each stage an event passes (routed, read) is written on its row, so an event that was
   interrupted continues from where it was. An event that fails is marked `failed`, the person
   is told, and that person's line moves on.
4. **Router.** `router.py` flags the message as a **new thread** or the **continuation** of
   one. Only threads nheww is still waiting on, of that same person, can be continued:
   - A Telegram reply decides by itself. If the message it answers belongs to a waiting thread
     of that person (the question, the person's own message, the answer that opened the
     thread), it continues that thread. If it answers anything else (a notice about someone's
     entry, a message of a thread already closed), it is a new thread, and the text
     it answered travels with it as a quote. Either way no model is asked: the person pointed
     at a message, and that says more than a guess from the wording. The lookup is by chat, so
     a reply can never land in another person's thread.
   - If the person has no thread waiting, the message is new. No model call.
   - Otherwise a small model call (JSON mode, no thinking, no tools) is shown each waiting
     thread as its first message and its pending question, plus the new message, and answers
     `{"thread": 12}` or `{"thread": null}`.
   - If that answer is unusable, the message continues the thread waited on most recently. A
     wrong "continuation" costs little (the agent sees the thread and is told to treat an
     unrelated message as a new subject); a wrong "new" would lose the answer to a question.

   A button tap needs no routing: the button names its question, and the question its thread.
   Messages are routed as of the moment they arrived, not the moment the queue got to them.
   When the message is new, the thread is created; the person learns its number from the
   first thing nheww says in it (see "Threads" below).
5. **Perception.** Each attachment becomes text before the agent sees it:
   - **Photo or screenshot** → sent to `deepseek-flash` (vision) with instructions to
     transcribe the receipt into labelled lines: type, total, date, who paid, who received,
     method, items. No separate OCR engine.
   - **Voice note** → DeepSeek speech-to-text (up to 2 minutes).
   - **PDF** → text extracted locally with `pypdf`, no model call, page by page and line by
     line, in the document's order. A scanned page has no text layer and is not readable this
     way; nheww names such pages and asks for a photo. A PDF too long for one run is worked
     through in parts before the message is answered: see "Long documents" below.

   The reading is stored next to the attachment, so every entry can be traced back to what the
   model saw.
6. **Agent run.** The model receives one system prompt and one context message built fresh from
   the database: the moment the message was sent, the registered people and who is talking,
   existing categories, the known counterparties with what their entries have been (see
   "Counterparties" below), remembered notes, the entries already made in this thread, the
   five latest entries of the ledger, the subjects this message may be a follow-up of (see
   "Follow-ups" below), and the thread's transcript. It then calls tools until
   it has an answer (at most `NHEWW_MAX_STEPS`, default 10). A run in which the model asks a
   question before recording or changing anything ends at that question: see "Asking before
   recording" below. From the moment the event is taken off the queue until the run ends, the
   engine sends Telegram's typing signal (the Bot API's `sendChatAction` with `typing`) to
   that person's chat every 4 seconds, and stops before anything is delivered. Telegram itself draws the indicator under the bot's name, for 5 seconds per
   signal or until a message from the bot arrives. It is not a message and leaves nothing in
   the chat. The first signal goes out the moment the work begins, without waiting for
   Telegram's answer; routing and the run share one signal; and before a message is sent to
   a chat whose work is over, a signal still on its way there is let through first (at most
   2 seconds), because one that reached Telegram after the answer would show "digitando…"
   under it.
7. **Delivery.** The text answer goes out first, then files, then at most one question
   with inline buttons. Every entry the run recorded, changed or restored is put into the
   answer by the engine as its card (see "The card of an entry" below), whatever the model
   wrote: nothing is written to the ledger without the person being shown it. The last
   message says how the subject stands, when there is something to say about it (see "What
   the person is told about a thread").
8. **The others are told.** Every tool that changes something records the change
   (`models.Change`): one line in plain Portuguese ("Lançamento #1 registrado: Almoço (Sabor
   Mineiro) — R$ 45,00, Pix, Restaurantes"; the counterparty is named in brackets unless the
   description already has it, as in "Almoço no Sabor Mineiro") and, when it is about an
   entry, that entry as it was left and what was done to it. After the run every other active
   user gets one notice, built by `engine.told`: the name of who did it, then each change in
   order. An entry is shown as its card, the same six lines the person who did it read, under
   a line that says what was done and the entry's description, which the card does not have:

   ```
   Ana
   ✅ Lançamento registrado: Almoço
   • Pago a: Sabor Mineiro
   • Valor: R$ 45,00
   • Data: 01/12/2026
   • Categoria: Restaurantes
   • Forma de pagamento: Pix
   • Lançamento: #1
   ```

   The same goes for an entry changed, restored or deleted (the deletion's card is what was
   taken out of the ledger). An entry touched more than once in a run is told once, as what
   was first done to it and as it was left; several entries are set apart by an empty line.
   What is not an entry stays a line: "✅ Categoria Lanches renomeada para Padaria", "✅ Nota
   de memória registrada: ...", "✅ Novo usuário cadastrado no nheww.". The notice is built
   from what the tools did, so it does not depend on what the model chose to write, and it
   carries nothing about the other person's subject. The one-line form remains where a line
   is what fits: the report of a run that failed after saving, the result of an authorized
   operation shown to who authorized it, and the audit log.

### Long documents

A card statement can have hundreds of lines. One run cannot take them: the model writes a
limited amount per answer, a run has a limited number of steps, and nothing would show which
lines it skipped. So a PDF of more than 50 lines or 6,000 characters is handled as follows
(`documents.py`, and `_read_in_parts` in `engine.py`).

- **Every line is a row** in `document_lines`, with its number, its page and its outcome:
  recorded as an entry, already in the ledger, no entry in it, waiting for something only the
  person knows, or not dealt with.
- **A part is the first 50 lines without an outcome.** Each part is one run, with the lines
  numbered in its context and only four tools: record an entry (saying which lines it is
  written on), set lines aside with a reason, and the two lookups. It answers nobody.
- **Between two parts nothing is lost or doubled.** The model leaves alone the lines of an
  entry whose rest it does not see yet; having no outcome, they open the next part. The part
  also shows, for reference, the start of the document, the latest headings and the lines just
  before it, because a statement gives its year and its cards only there.
- **An entry and the outcome of its lines are one transaction,** and a line that belongs to an
  entry is refused a second one. After a stop, a restart or a credit hold the work goes on from
  the first line without an outcome. Unlike other runs, one that runs out of credits after
  saving something is therefore continued, not ended.
- **It always ends.** A run may leave lines open as long as it settles some. After two runs in a
  row that settle none, those lines are marked as not dealt with and the next ones follow; if
  the model did not even answer, the rest of the document is given up.
- **Equal lines.** A statement lists each purchase once, so the check for repeated entries leaves
  out the ones other lines of the same document account for: two equal coffees are two entries,
  and one of them that was told before is matched once.

Then the message is answered by an ordinary run, which sees what became of the document instead
of its text, and can ask about the lines that wait for the person. **What the reply says of the
document is written by the program,** from the rows, under what the model wrote: the entries (as
cards up to 8, one line each beyond that), how many lines had none, and, quoted or named, the
lines not recorded and the pages not read. The other users get a line with the number of
entries when there are more than 8.

At most 60 pages, 1,500 lines and 150,000 characters are read of a file. The page that would
pass a limit is left out whole, with those after it. The daily limit of runs is checked before
the first part only: a document is not left halfway.

### Threads

A thread is one subject with one person, and it is what the model answers. Nothing else of
the conversation is kept in mind between messages, except what "Follow-ups" below describes.

| State | Meaning |
|---|---|
| `open`, working | An agent run is in progress. |
| `open`, waiting | nheww asked a question (`ask_question`) or requested an authorization, and waits `NHEWW_THREAD_MINUTES` (10) counted from its last message. |
| `cleared` | The run ended with nothing pending: the entry was recorded or the request answered, or an authorization was given or refused. Never continued; read again only as background to a follow-up. |
| `expired` | The person did not come back in time. Its questions and authorization expire with it and the questions' buttons are removed. Never continued; read again only when the person replies to one of its messages. |

**What the person is told about a thread.** To people a thread is an *assunto*, and they hear
about it only when it matters to them: when nheww is waiting for them, and when a subject it
had waited on is settled. Its number is the row's id, shared by everyone's threads, so one person's numbers have gaps; it carries no "#", which is how entries are
written. The line is in italics, at the end of the last message nheww sends at that moment,
never a message of its own (except when the subject expires).

| When | What the person reads |
|---|---|
| A subject settled at the first answer, which is most of them | Nothing about the subject |
| nheww now waits for the person: a question, the request for the key, the request for the "sim", or an error in a subject whose question is still open | "Assunto 12: aguardo sua resposta até 21:40." under the last message |
| The run that settles a subject nheww had waited on: an answer, the caption of a receipt, the result of an authorized operation, its cancellation | "Assunto 12 resolvido." under the last message |
| The same, when that run ends on an error, the daily limit or nothing to say | Nothing: it resolved nothing |
| The subject expires | A message of its own, as a reply to the unanswered question. With an entry already made in the thread: "⚠️ Assunto 12: não recebi resposta até 21:40. O que já registrei permanece." With none (the question came before recording): "...: não recebi resposta até 21:40 e nenhum lançamento foi registrado. Quando puder, envie a mensagem novamente." For an authorization: "...: não recebi a autorização até 21:40 e cancelei a operação." |

The time is the deadline itself, on the household's clock: the engine works it out once, when
it decides the thread will wait, and the same moment goes into the line, into the thread's
`waiting_until` and into an authorization's `expires_at`, so the expiry message names the time
the person was given. Whether a run leaves its thread waiting is known before anything is sent
(it asked a question, requested an authorization, or an earlier question is still open), so
the line is in the message from the start and nothing is edited afterwards.

This replaced an earlier wording, "Atendimento 12 aberto." above the first message of every
thread and "Atendimento 12 encerrado." below its last, which put two lines around even a
"De nada." The household found the term wrong for what it did. The present lines say only what
a person can act on: that an answer is expected, by when, and that it is no longer.

Three consequences of putting the lines inside messages:

- **What is stored is what was said.** `messages.text` has the text without the line, so the
  transcript the model reads never contains it, and the prompt only tells the model that such
  lines exist and that it must not write them. Only the expiry message is stored, as a message
  of kind `notice`, which the transcript leaves out.
- **A quote is cleaned.** Telegram quotes a replied-to message as plain text, line included.
  `engine.unframed` takes it off before the quote is stored or shown to the model.
- **A tapped question loses its line.** When a button is tapped, the question is rewritten
  with the chosen answer in place of the buttons and of the waiting line: nheww no longer waits.

A person reads nothing between sending a message and getting its answer. What they see
instead is Telegram's "typing…" under nheww's name, kept up for the whole of the work (step 6
above).

Clearing a thread the moment its run ends is what lets many subjects be in flight without
bleeding into each other: three receipts sent in a row are three threads, each run answers
one, and each question waits on its own. The price would be that "e em outubro?" or "foi no
débito", sent right after an answer, arrived with no history. "Follow-ups" below is what
covers that.

`ask_question` is the only way for the model to keep a thread open. A question written only in
its reply does not: its answer arrives in a new thread, and the prompt says so.

### Follow-ups

A subject that was fully answered is over, and the next message starts another. People do
not talk that way: after "quanto gastei com iFood em novembro?" comes "e em outubro?", and
after "paguei 45 no almoço" comes "foi 54, não 45". So the context of a new thread also
shows, under a heading of their own and before the conversation being answered, the subjects
it may be a follow-up of:

| Which | Until when |
|---|---|
| The same person's subjects that were settled (`cleared`), the three most recent | `NHEWW_THREAD_MINUTES` (10) after each was settled, counted to the moment the new message arrived |
| The subject of the message the person answered with Telegram's reply, settled or expired | Always |

`store.earlier_threads` picks them and `engine.py` loads each one: when it began, its last
eight messages as that person read them in their own chat, and the entries it recorded or
changed as they are now (`store.thread_entries`: the entries created in the thread, plus the
ones the audit log shows it updated, deleted or restored). In the context it looks like this:

```
# Earlier conversations with this person (closed; background only)
They ended a few minutes ago, or the new message was sent as a reply to one of them. ...
--- an earlier conversation, begun 2026-12-02 21:30
[Ana] paguei 45 no almoço no sabor mineiro, pix
[nheww] ✅ Registrei o almoço, Ana.
entries it recorded or changed, as they are now:
  #31 · expense · 45.00 BRL · 2026-12-02 21:30 · "Almoço" · method: pix · ...
--- end of the earlier conversations

# This conversation (oldest first)
[Ana] foi 54, não 45
  ↑ NEW MESSAGE: this is the one you are answering now.
```

What the program decides is which subjects are shown. Whether the new message follows one of
them is the model's reading of it, and the prompt says how to read it: a short message that
only makes sense as a continuation is one, and is answered about the same thing with only
what it changes; a correction that names no entry is about the entry of the subject it
follows; a message that stands on its own has nothing to do with them, however recent; and
none of them is ever answered again.

Choices made here, and why:

- **The thread model stays.** A follow-up is a new thread with background, not the old
  thread reopened. Reopening would make "Assunto 12 resolvido." untrue, would let a subject
  grow without end, and would bring back the bleeding between subjects that clearing avoids.
  Nothing is told to the person about it: they ask, and the answer shows that it was
  understood.
- **The entries are listed, because the transcript does not have them.** What is stored of a
  message is what the model wrote, without the card, so "✅ Registrei o almoço, Ana." says
  nothing of entry #31. Without the list, "apaga esse" would fall back on the latest entry of
  the ledger, which may be someone else's by then.
- **Only one's own subjects.** Another person's question is not background.
- **A subject that expired is shown only when pointed at.** After "nenhum lançamento foi
  registrado. Quando puder, envie a mensagem novamente.", a late answer sent as a reply to
  the question brings what had been said, marked as ended without its answer, so the entry
  can be recorded then, on the day of that conversation. Without the reply it stays out: an
  unfinished entry in the background of an unrelated message is an invitation to record it.
- **The time counts from the arrival of the thread's first message.** A follow-up that
  waited in the queue (no credits, a restart) still gets its background, and every run of
  that thread gets the same one, also when its own question is answered much later.
- **What an earlier subject says of time is its own.** Each is shown with the moment it
  began, and the note above them says that "hoje" or "este mês" in it counts from then: a
  reply to a month-old answer is read against the month it was given in.

The cost is the size of a short exchange added to the context for ten minutes: about 410
characters for the heading and its note, some 320 for a question with its answer, and 140
for each entry listed, next to a system prompt of 20,800 characters and the lists of
categories and counterparties. A long receipt in an earlier subject is the case that costs
more: its reading is shown again while the subject is background.

When no subject qualifies, the old cover remains: the context always lists the latest
entries of the ledger, with their numbers, and the prompt tells the model that a correction
with nothing to refer to normally means the most recent entry of whoever wrote, and to ask
when it is unclear.

A thread is not expired while its person still has an event in the queue: after a long hold
that event may be the answer, and it is routed by the time it was sent.

Runs are stateless: nothing is kept in memory between messages. That is what makes restarts
safe, and it sidesteps a DeepSeek rule (thinking-mode `reasoning_content` must be sent back
within a tool loop): each run is a self-contained loop.

### Several people at once

A run takes seconds, most of it waiting for the model, so people are not made to wait for each
other. What is serial and what is not:

| | |
|---|---|
| Taking an event in (the gate's decision, then its row in `inbox`) | One at a time for everyone. It is quick, calls no model, and fixes the order of arrival. |
| One person's events | One at a time, oldest first: a lock per person. A second message waits for the first one's run, so its routing sees what that run left (a question now waiting, for instance). |
| Different people's events | At the same time. Nothing is shared between two runs but the database. |
| Recording an entry | The duplicate check and the insert are one step, under a lock, so two people reporting the same purchase at the same moment do not both save it: the second is shown the first. |
| The hold for missing credits | Begins and ends once, whoever notices first. |

Two runs can still change the same entry at the same moment (two corrections of entry #7);
each change is one statement, the later one wins, and both are announced. All of this runs in
one event loop on one database connection: a store method runs its statements without
awaiting anything in between, so no other run's statement can land in the middle of it, and
the database is never what people wait for each other on. (What they wait on is the model.)

After a hold ends, every line is restarted in the background and whoever caused the restart
waits for those lines before returning. That wait removes the finished lines from its list
itself. An earlier version left that to the tasks' completion callbacks, and froze the whole
process about once in fifty runs of the test suite: waiting for tasks that have all finished
does not hand control back to the event loop, so the callbacks never ran. It is the kind of
fault only repetition finds; `test_waiting_for_restarted_lines_that_have_already_finished_ends`
pins it.

### Destructive operations

`delete_transaction`, `merge_categories` and `forget` cannot be executed by the model. Calling
one validates the request (the entry exists and is not already deleted, the categories exist
and differ, the note exists), builds a summary in Portuguese of exactly what would happen, and
returns `authorization_required`. The agent loop stops right there, so the model writes nothing
about it. Then the program takes over:

```
model calls delete_transaction ──▶ nothing changes; request stored in `authorizations`
nheww: ⚠️ Operação destrutiva solicitada: • Excluir o lançamento #2: ...   informe a chave
person types the key  ──▶ message deleted; status awaiting_confirmation; the 10 minutes restart
nheww: ✅ Chave aceita. Para confirmar, responda sim.
person types "sim"    ──▶ gate.py executes the stored operation, audits it, tells the others
```

A wrong key, any answer other than "sim" (or "yes"; case, accents and a final "." or "!" are
ignored), or 10 minutes of silence cancels the request. Each step is a compare-and-set on the
row's status, so an operation cannot be executed twice or skip a step. What is executed is the
stored request, not anything the model says later. Several destructive calls made in one run
are authorized together. A person has one pending request at a time, so their next typed
message is unambiguously its answer.

Updating and restoring an entry, and renaming a category, lose nothing and need no key.

### When the model has no credits

DeepSeek answers HTTP 402 when the balance is gone. Any of the four kinds of call can meet it
(router, receipt reading, speech to text, agent), and all raise `OutOfCredits`:

- Every line stops where it is: no person's next event is started. The event that met the
  missing credits stays `queued` with the stage it reached, so a receipt already read is not
  read again and its thread is the same one: it is opened, in the person's eyes, by the
  answer when it finally comes.
- Every active user is told once, however many runs met the missing credits at the same
  moment. The hold is a row in `jobs`, so a restart does not forget it and does not announce
  it again.
- Messages that arrive meanwhile are admitted, queued and acknowledged; the model is not called
  for them.
- The scheduler tries again every `NHEWW_CREDIT_RETRY_SECONDS` (60): with events queued it
  works one, the oldest; with none (the credits ended in a run that had already saved
  something, so its event is finished) it asks the model something tiny. When that attempt succeeds the hold ends, everyone is told, and every line
  is worked again, each in its order.
- Only a run that began during the hold can end it. A run that was already in the air when
  the credits ended may still deliver its answer; that proves nothing about the balance, so
  the hold stays until an attempt made after it succeeds.
- If the credits end after a run had already saved something, running the event again would
  save it twice. That event is finished instead: the person is told what was completed and that
  the request was cut short, and the others get the usual notice.
- Failed attempts write no row to `runs`, so retries do not eat the daily limit.

### Two languages

| Read by | Language | What |
|---|---|---|
| The model | English | System prompt, tool descriptions, router and receipt-reading instructions, the per-run context, tool results and errors |
| People | Brazilian Portuguese | nheww's replies, questions and buttons, the gate's and the engine's fixed messages, the lines about threads, notices to the other users, the command menu |
| Both | Brazilian Portuguese | What is stored and shown back: descriptions, category names, notes |

The system prompt states that people read Portuguese and keeps Portuguese examples of the
tone to aim for and of what people typically say ("foi no crédito", "mês passado"). Receipt
readings use English field labels but copy names, amounts and dates exactly as printed. Amounts
reach the model with a decimal point (`45.00 BRL`) and the prompt tells it to write `R$ 45,00`
to people. A test fails if an accented character appears in a tool description, and another if
a fixed message contains slang, an exclamation mark, an emoji other than the three status
marks, or the wording of a system reporting on itself.

### The voice

nheww is meant to read as an assistant, not as a notification system, and to stay serious.
The "How you talk" section of the prompt asks for: the first person ("Registrei", "Não
consegui ler o comprovante"); the person's name now and then; one short sentence that says
what was done and what it was ("✅ Registrei o almoço, Ana."); varied openings; at most one
short remark, and only one the context or a tool result supports ("Mantive em Diarista, como
das outras vezes."); a greeting returned in kind and only when the person greeted; "De nada."
for thanks. Serious is spelled out as no slang, no jokes, no exclamation marks, no flattery
and no filler, and it is distinguished from bureaucratic. The fixed messages of the gate and
the engine (login, help, errors, the expiry of a thread, the hold for credits) are written in
the same voice, by hand.

Two things keep this from costing accuracy. The facts of an entry are not the model's to
write: the program shows them, as the entry's card. And the notices to the other users are not
written by the model at all: they are the record of what the tools did.

### The card of an entry

Whenever an entry is recorded, changed or restored, and whenever nheww asks about one, the
person reads it as the same six lines, in the same order:

```
• Pago a: Sabor Mineiro
• Valor: R$ 45,00
• Data: 01/12/2026
• Categoria: Restaurantes
• Forma de pagamento: Pix
• Lançamento: #31
```

`text.entry_card` builds them from the entry as the store returns it, and `engine.py` puts
them into the message; the model takes no part. The labels are constants in `text.py`. The
first one says which way the money went ("Pago a" for an expense, "Recebido de" for an
income, "Transferido para" for a transfer), so the card also tells the kind of entry, which
has no line of its own. The date is the day the entry happened (`occurred_on`), always with
its year; for an entry not recorded yet it is the day the model passed, or the day of the
message, which is the day the entry will get. The method is named as people name it, with
the installments ("Crédito em 3x").

| Case | What is shown |
|---|---|
| The run recorded, changed or restored entries | One card per entry, each as it is at the end of the run, under the first paragraph of the model's reply; the rest of the reply goes below the cards. With no reply at all, under a fixed line ("✅ Registrei o lançamento.") |
| An entry recorded without its payment method | The same card, with "Forma de pagamento: não informada"; the question about it follows as a message of its own, without repeating the card |
| An entry that cannot be recorded yet (who was paid, what it was for or the amount is missing) | The model passes what it already knows in `ask_question(entry=...)`; the card goes above the question, with each missing field "a informar" and "Lançamento: ainda não registrado" |
| A question about an entry recorded earlier, which the run did not touch | That entry's card above the question |
| Up to 8 entries came from a PDF of the message | Their cards, also when the run that answers fails; more than 8 are listed one line each (see "Long documents") |
| An error, or a run that used up its steps, after saving something | No card: the error message lists what was already done, one line per change, as before |
| The notices to the other users | The same card, for every entry recorded, changed, restored or deleted, under the name of who did it and a line saying what was done to what ("✅ Lançamento registrado: Almoço"). What is not an entry (a category, a memory note, a new user) stays a line. See "The others are told" above |

The first paragraph above the card and the rest below it is the whole of the model's freedom
of layout, and it needs no marker in the reply: the model is told that its first paragraph
stands above the list and anything after it below. It is also told, in the prompt and again
in the result of every tool that saves an entry, not to repeat what the list shows. If it does
anyway, the card is still there; and if it says nothing about an entry it saved, the card is
there too. This replaced an earlier safeguard, a line added by the engine when the reply did
not mention a saved entry's number.

What is stored of a message is what the model wrote, without the card, like the line about
the subject: the model never reads cards in its transcript (it gets the entries of the thread
as data), so it has nothing to imitate. The one exception is the question: what is kept in
`questions.text` is the question with its card, because a tapped button rewrites that message
and the card has to stay in it, while `messages.text`, which the transcript is built from,
keeps the question alone. The router, which reads the pending question, gets it as plain
text. When a person uses Telegram's reply on a message with a card, the quote carries the card
as plain text, and "Lançamento: #31" in it is how the model knows which entry is meant.

The tool schema needed one fix for the nested argument: `_schema` inlined a `$ref` only when
it stood alone, and an optional nested model arrives as a `$ref` next to its description.

### The tools

| Tool | Does |
|---|---|
| `record_transaction` | Adds an expense, income or transfer. Kind, amount, description, counterparty and category are required. Refuses a probable duplicate until told otherwise. |
| `update_transaction`, `restore_transaction` | Corrections (the counterparty can be changed, not removed; a deleted entry is refused, and the model is told to offer to restore it); bringing a deleted entry back. |
| `delete_transaction` | **Destructive.** Requests a soft delete; executed only after key and "sim". |
| `find_transactions` | Looks up recent entries to correct or show. |
| `query_ledger` | Runs one read-only SQL query, for every figure in an answer. |
| `ask_question` | One question, optionally with buttons, to the person being talked to. Keeps the thread open. When it is all the run does, it ends the run. With `entry`, what is already known of an entry that cannot be recorded yet, which is shown above the question as its card. |
| `send_receipt` | Re-sends the stored receipt of an entry. |
| `rename_category` | Category housekeeping. |
| `merge_categories` | **Destructive.** Requests moving one category's entries into another and removing it. |
| `remember` | Adds a long-lived household note ("mercado é sempre no crédito"). |
| `forget` | **Destructive.** Requests deleting such a note. |

**Money is never computed by the model.** Amounts are whole cents in the database (an integer
column, `amount_cents`) and `Decimal` in Python; every total in an answer comes from SQL through
`query_ledger`. The view the model queries shows `amount` in reais, a floating-point number in
SQLite; results are rounded to six decimals on the way out, so a sum of thousands of entries
reads 2154.0 and not 2153.9999999999995, and the model is told to round sums to two.

**Categories** are plain rows the model creates by naming them. The existing list is in every
prompt, and names are matched ignoring case and accents, so "alimentacao" lands in
"Alimentação" instead of becoming a near-duplicate.

**People** in a tool call are an enum of the registered names. An entry keeps who paid or
received (`user_id`, by default whoever sent the message) and who reported it (`created_by`).

### Counterparties

The counterparty of an entry is its other side: the shop, company or person that was paid,
or that paid; for a transfer, where the money went. Every entry has one. That is held in
three places, so that it does not depend on the model remembering it: the tool's argument is
required and cannot be blank, the store refuses to insert an entry without one and to update
one away, and the column is `NOT NULL`.

The model is told where a counterparty comes from, in this order: the message or the receipt
names it, by its short everyday name ("iFood", "Ronalda"); or what was paid points at exactly
one counterparty the household already has ("a conta de luz", when the only one ever filed
under energy is "Amazonas Energia"), and then the confirmation names it so the person can
correct it; or it asks before recording. Where there is usually no name to give (parking in
the street, a street vendor, a toll), or the person answers that they do not know, it uses a
plain name for the kind of place ("Estacionamento", "Ambulante") or, failing that, "Não
identificado". It is told never to invent a shop or a person.

**One row, one name.** A counterparty is a row of `counterparties`, found by its accent-free,
lower-case slug, like a category: "IFOOD", "ifood" and "iFood" are the same row, and the
spelling it was first given is the one kept and shown. The tools take and return a name; the
store looks it up or creates it in the same database transaction as the entry. An entry
points at the row (`transactions.counterparty_id`), and the `ledger` view shows the name as
`counterparty`, so "quanto já pagamos pra Ronalda?" is one `WHERE` in `query_ledger`.

**The history is the hint.** What the earlier entries with a counterparty were tells what the
next one probably is: someone who has always been paid as "Diarista" is the diarista again.
Nothing is configured and nothing is learned apart from the ledger itself: before every run,
`store.counterparty_habits` counts the confirmed entries of each counterparty by kind and
category, and the context lists them, the most used first:

```
# Known counterparties (name | entries so far | what they were: kind in category, with how many)
- iFood | 10 | expense in Restaurantes (9), expense in Mercado (1)
- Ronalda | 4 | expense in Diarista (4)
```

The prompt tells the model four things: to pass a known counterparty's name exactly as
listed, even when it is written differently now; to file the new entry the way the history
says when the history is consistent, without asking; that what the message or the receipt
says wins ("comprei remédio pelo iFood" is not a restaurant order); and that the list works
the other way too, a category that has only ever had one counterparty telling who was paid
when the message says only what. A split history, or a single entry, is only a hint.

So both categories and counterparties are dynamic. Neither has a fixed list: each is a row
created the first time the model names it. And the relation between them is not stored
anywhere: it is counted from the ledger before each run and interpreted by the model in that
run. There is no table of rules to maintain, and nothing to retrain.

**Which ones are listed.** The 40 most used, and besides them any counterparty whose name
appears in what the person wrote or sent in this thread (the text, a quoted message, the
reading of a receipt), however seldom it was used. So a household with hundreds of them still
gets the right line when a rare one is named, and the prompt does not grow with the ledger.
A name is looked for as whole words, ignoring case, accents and punctuation: "PADARIA PAO
QUENTE LTDA" on a receipt names "Padaria Pão Quente", "bronzeador" does not name "Zé", and
"loja 177" does not name "Loja 17". A false match only adds a line to the list.

**It follows the ledger.** Deleted entries do not count, a restored one counts again, and
correcting the category of an entry corrects the history, because the history is a query,
not a stored summary. The decision stays with the model: the program supplies the evidence
and never files an entry by itself, so a wrong guess is corrected like any other entry
("o #42 é Mercado") and the correction is the next hint.

### Asking before recording

An entry cannot exist without four things: its kind, its amount, its counterparty and its
category. When one of them is not in the message or the receipt and cannot be inferred as
described above, the model is told not to guess and not to record: it asks, and records when
the answer arrives. The category is asked for when neither the message nor the history of
the counterparty says what a payment was ("pix de 150 pra Ronalda", the first time): the
earlier prompt told the model to avoid asking for the category, and that line is gone.

For everything else the rule is still *record first, ask after*: an entry with an unknown
payment method is saved as such and completed when the answer arrives, so nothing is lost if
nobody answers.

**A run that only asks ends at the question.** `run_agent` stops as soon as the run has a
question queued and nothing else to show for itself: no entry recorded or changed, nothing
found by `find_transactions` or `query_ledger` that it might be about to report, no file
to send. The question is delivered alone, as the whole message. The model is not called
again for a reply to go with it, because of what it did with that call in the live checks:
it said the question a second time as a sentence of its own ("Preciso saber com qual empresa
foi a conta de luz." followed by the question), wrote a remark about the question ("A
pergunta já foi enviada, Ana."), and once went on to record the lunch it had just asked
about, at a restaurant whose name it took from an example in its own instructions. Ending
the run there removes all three, and saves a model call.

The run goes on in the other cases, because the model then has something to write: the
confirmation of an entry it recorded before asking for the payment method, the answer to a
query that is followed by a question, the text that goes with a receipt. For those the guess is closed off
separately: once a run has asked about something that is not recorded (a question with no
entry number, asked before any change), `record_transaction` is refused for the rest of that
run, with an error that tells the model to wait for the answer.

What this rules out is a reply next to a question in a run that did nothing else: a greeting
followed by a question arrives as the question alone.

**The price of asking first.** Until the person answers there is no entry. If they never do,
the thread expires and nothing was recorded, where the earlier design would have saved the
entry with what it knew. The expiry message says which of the two happened (see "What the
person is told about a thread"), and asks them to send the message again. Asking first also
means more questions, and one more run per entry that needs one, mostly while the ledger is
young: in the live check four of the first eight entries needed a question, and the ones
that repeated a known counterparty did not.

## 3. Data model

| Table | Holds |
|---|---|
| `users` | Everyone who ever wrote to the bot: Telegram id, private chat id, the name they gave, where they stand (`awaiting_key`, `awaiting_name`, `active`), wrong keys in a row and a block's end. |
| `categories` | Name, accent-free slug (unique), optional description. |
| `counterparties` | The shops, companies and people that were paid or that paid: name as first written, accent-free slug (unique). |
| `transactions` | The ledger: kind, amount, when it happened, when it was reported, description, counterparty (required), method, who paid or received, who reported, category, installments, notes, status, link to thread and receipt. |
| `threads`, `messages` | One subject with one person, and what was said in it, without the lines about the thread. A message has a kind; the kind `notice` is the message that tells a person that a thread expired, which the model does not read. |
| `inbox` | The queue: each admitted event as received, its status, and the stages it reached (thread, route, which rule decided, stored message). |
| `attachments` | Telegram file ids and the text read from each file. Not the files. |
| `documents` | For each PDF, its number of pages and which were not read: past the limits, or without text. |
| `document_lines` | The lines of a PDF too long for one run: page, text, what became of each, and the entry it is. |
| `questions` | The question a thread is waiting on, its options, the answer. |
| `authorizations` | Destructive operations requested by the model: the stored operations, the step reached, when the request expires. |
| `notes` | Things you asked it to remember. |
| `audit_log` | Every tool call and every authorized operation: arguments, result, who triggered it. |
| `runs` | One row per agent run: steps, tokens (the router's included), error. Feeds the daily limit and cost queries. |
| `jobs` | Small states that survive a restart: the day of the last backup, and whether the queue is held for lack of credits. |

The view `ledger` (confirmed entries with names resolved, the person as `person`, the amount
in reais) is the only relation the model is told about for its queries.

### The database

The database is SQLite: one file (`/data/nheww.db`, in a Docker volume) opened by the bot's own
process through Python's `sqlite3` module. It replaced a hosted Postgres (Neon) on
2 December 2026, for one measured reason: the bot ran in Brazil and the database in Ohio, and
a message waited about 16 seconds for its 55 to 69 sequential round trips to the database,
against about 3 seconds per call to the model (section 5, "Where a message's time goes"). In
the same process those round trips cost microseconds each. What a household's ledger needs
from a database (a few thousand rows a year, one writer, a few readers) is well within what
SQLite does.

How it is used (`db.py`):

Concurrency is the part SQLite leaves to its users, and it is handled at four levels:

- **One bot per database.** `nheww run` takes an exclusive OS lock
  (`flock`) on `nheww.db.lock` before opening the database and holds it while it runs; a second
  one on the same file exits with "Cannot start: another nheww is already running on ...",
  before reaching Telegram. Two bots would both work the queue and answer the same messages
  twice; Postgres would have let them, here the file system does not. The lock goes away with
  the process however it ends, so a crash never leaves a stale one. Other processes may still
  open the file for a moment: `nheww backup`, a SQL prompt, a script.
- **One connection, in the event loop.** Statements run synchronously: each takes
  microseconds to a few milliseconds, less than handing it to a thread would cost. Because a
  store method awaits nothing between its statements, nothing else runs in the middle of it;
  the methods that change several rows also wrap them in a transaction, so a crash keeps all
  of it or none. Transactions nest through savepoints. The connection is opened with
  `check_same_thread`, so a use from any other thread fails at once.
- **A transaction belongs to its task.** The rule "never await inside a transaction" is
  checked, not trusted: while a transaction is open, a statement from any other task raises
  instead of silently becoming part of it (and being undone with it, or committing half of
  it). `BEGIN IMMEDIATE` takes the write lock when the transaction starts, so two writers
  never deadlock upgrading a read lock.
- **WAL mode**, `synchronous = NORMAL`, foreign keys on, a 5-second busy timeout: readers (the
  model's queries, a backup, `make sql`) never wait for the writer, nor the writer for them;
  a write from another process waits for the bot's, and the bot's for it. That wait happens
  in the event loop, so a script holding a write transaction for long would hold the bot up
  as long; the ones nheww ships (the backup reads, the demonstration loader writes in one
  transaction of a fifth of a second) do not.
- **Types SQLite does not have** are taught to the driver: an aware datetime is stored as UTC
  text, `'YYYY-MM-DD HH:MM:SS.ffffff'`, which sorts like the moments it holds, and read back
  from a column declared `TIMESTAMP` as an aware datetime; a date as `'YYYY-MM-DD'`; a dict
  or list as JSON text, read back parsed from a column declared `JSON`. Money is integer
  cents. When an entry happened and was reported are the household's wall clock as text
  (see "Two timestamps per entry").
- **Numbered parameters.** The SQL numbers its parameters (`?1`, `?2`, `?1` again); Python
  binds a sequence only to plain `?` (numbered ones with a sequence stop working in Python
  3.14), so each statement is rewritten once, `?n` to `?`, with the values put in that order.
- **The model's queries** run on a connection of their own, in a thread (see section 4).
- **Backups** are taken by the bot itself (section 5).

### Migrations

The schema is a series of numbered SQL files in `src/nheww/migrations/`; the first is the whole
schema as it was when migrations began. A database keeps the number of the last one it ran, its
version, in SQLite's own `user_version`. `Database.initialize()` runs at every start, with the
lock of "One bot per database" held:

| What it finds | What it does |
|---|---|
| An empty database | Runs every migration, in order |
| An earlier version | Copies the database, then runs the migrations it is missing |
| The version of the program | Nothing, and no copy |
| A newer version, or tables and no version (made before migrations) | Raises `SchemaMismatch`: the program exits with `Cannot start: ...` and the database is left as it was |

- **All or nothing.** The missing migrations and the new version number are one transaction. If
  the third of three fails, the first two are undone too, so the previous version of nheww still
  runs on the database. A migration cannot end that transaction: SQLite is told to refuse
  `BEGIN` and `COMMIT` from it. The program exits with a message that names the migration.
- **The copy** is taken inside that transaction before anything changed, so nothing can be
  written between the copy and the upgrade. If it cannot be taken, there is no upgrade. It goes
  into the backup folder as `nheww-YYYY-MM-DD_version-N.db`, also when the daily backup is
  switched off, and is removed with the daily copies. The name has no hour: a container that
  restarts again and again on a failing upgrade rewrites one copy instead of filling the disk.
  An empty database is not copied.
- **Foreign keys** are not enforced while migrations run and are checked after each one, because
  SQLite changes most things about a column only by rebuilding its table, which others point at.
- **A released migration never changes.** Databases that ran it will not run it again. Numbers
  missing or used twice stop the program, and the tests, before the database is touched.

To add one, put the next number in that folder; the notes for writing it are at the top of
`src/nheww/migrations/__init__.py`. Databases from before migrations are not imported. Until
December 2026 the schema was one file, and any change to it meant a new, empty database.

### Two timestamps per entry

| Column | Meaning |
|---|---|
| `occurred_at` (text, household time) | When the expense or income happened: `'2026-11-30 21:10:00'`. |
| `input_at` (text, household time) | When the message that reported it was sent (Telegram's send time, not when the queue got to it). |
| `occurred_on` (`DATE`) | The calendar day of `occurred_at`, `'2026-11-30'`. Reports filter and group on it. |

The model passes a day and a time of day only when the receipt or the message gives them.
Whatever is missing is copied from `input_at`:

| Known | Example | `occurred_at` |
|---|---|---|
| Nothing | "paguei 45 no almoço" | exactly `input_at` |
| The day | "ontem paguei 45 no almoço" | that day, at the time of day of `input_at` |
| The time | "paguei 45 no almoço às 13h" | the day of `input_at`, at that time |
| Both | a receipt printed 30/11 21:10 | as printed |

A correction moves only what it names: "foi ontem" keeps the time, "foi às 20h" keeps the day,
and neither touches `input_at`. Because `input_at` is the send time, a message that waited in
a held queue for hours still records "hoje" as the day it was written.

These two are stored as the household's wall clock (`NHEWW_TIMEZONE`), not as moments in UTC
like the program's own timestamps. "The day" of an entry depends on the time zone (23:50 on
the 30th in Brazil is already the 1st in UTC), and they are what the model's queries read:
stored local, `strftime('%H', occurred_at)` is the hour at home and `occurred_on` the day at
home, with no time-zone arithmetic in SQL, which SQLite does not do. The price is that changing
`NHEWW_TIMEZONE` later does not move the entries already recorded; it never should for a
household that stays put.

`occurred_on` repeats the first ten characters of `occurred_at` on purpose: a plain date
column is what the report indexes below are built on. The store writes both from one value,
and a `CHECK` rejects a row where they differ. The model's queries get a `today()` function
that returns the household's date; SQLite's own `date('now')` is UTC, and late in the evening
in Brazil it is already tomorrow, so the model is told not to use it.

`notes` is free text for whatever has no column of its own ("presente da mãe", "a empresa
reembolsa"). It is filled when recording, replaced or removed on request, and included in the
accent-free search text.

### Indexing and partitioning

A household produces a few thousand rows a year. The numbers below are from a synthetic
50,000-entry ledger (roughly 15 years of entries, 300 counterparties: a 13.7 MB file), measured
on SQLite 3.45 on 2 December 2026, the median of 20 runs; the test named below checks that the
indexes are chosen.

| Query | Index used | Time |
|---|---|---|
| One month by category, through `ledger` | `transactions_report_idx` | 0.1 ms |
| One year by month and kind | `transactions_report_idx` | 2.4 ms |
| One category over a year | `transactions_category_idx` | 0.4 ms |
| Text search (`search LIKE '%padaria%'`, 20 results) | none: a scan | 0.8 ms |
| Duplicate check before an insert | `transactions_dedupe_idx` | under 0.01 ms |
| The entries of one counterparty | `transactions_counterparty_idx`, covering | 0.02 ms |
| What each counterparty's entries have been (before every run) | none: one pass over the ledger | 6 ms |
| Recording an entry (a transaction, counterparty looked up) | | 0.08 ms |
| All time by category (full scan, by design) | none | 21 ms |

- `transactions_report_idx (occurred_on, kind) WHERE status = 'confirmed'`: reports filter by
  date range. The `WHERE` matches the `ledger` view's filter, which is what lets queries
  through the view use it. (SQLite has no `INCLUDE`; the rows are read from the table, which
  at this size is a few hundred lookups for a month.)
- `transactions_category_idx (category_id, occurred_on)`: drilling into one category.
- `transactions_dedupe_idx (amount_cents, occurred_on)`: "same amount within a day of this
  date".
- No index for text search. Postgres had a trigram index for `search LIKE '%padaria%'`; SQLite
  has none, and reading every entry's lower-cased, accent-free text takes under a millisecond
  at this size.
- `transactions_counterparty_idx (counterparty_id, kind, category_id) WHERE status =
  'confirmed'`: the entries of one counterparty by kind and category ("quanto já pagamos pra
  Ronalda?"), answered from the index alone. The count of entries per counterparty, kind and
  category that every run starts with is a full pass by design: 6 ms at 50,000 entries.
- The view's joins to people, categories and counterparties are kept even when a query uses
  none of their columns (SQLite does not drop them through a view); each is a lookup by
  primary key, and the full scan above includes them.
- `threads_waiting_idx (user_id, waiting_until) WHERE status = 'open'`: the router's question
  ("which threads is this person still in?") and the expiry sweep. `inbox_queue_idx` holds only
  queued rows, a handful at most. Partial indexes on open `questions` and pending
  `authorizations`, and `messages (thread_id, id)` for rebuilding a thread.
- No index on `occurred_at` or `input_at`: nothing filters on them. Periods go through
  `occurred_on`.

**No partitioning, and none needed.** SQLite has no partitioning, and a household does not
need it: the full 15-year scan above is 21 ms. A ledger of tens of millions of rows would be
the point to reconsider the database, not the table layout.

The test `test_indexes_serve_the_queries_they_were_built_for` fails if a schema change stops the
planner from using these indexes.

## 4. Safety and privacy

**Who can use it.** Whoever knows the access key, in a private chat with the bot. A stranger
who finds the bot is asked for the key and, after five wrong ones in a row, ignored for an
hour at a time. The key is one shared secret for the household: anyone who has it can read the
whole ledger and add to it, and can delete from it. Changing the key does not log out people
who are already in.

**How strong the key is, is the household's choice.** nheww accepts any key of 4 characters or
more and ignores letter case. The lockout allows one Telegram account 120 guesses a day. For a
long random key that makes guessing pointless. For a short word or a name it does not: the
candidates are a few thousand, which one account gets through in weeks and several accounts in
days, and nothing tells the household that someone is trying (a block is only a line in the
log). A short key keeps out people who stumble on the bot; it does not keep out someone who
wants in. Because a message that is exactly the key is always consumed as the key, a key that
is an everyday word also swallows that word whenever someone sends it on its own.

**The key itself** exists in the environment and in people's heads. The program compares it in
constant time, deletes the message that carried it, and never writes it to the database, the
logs, the queue or a prompt; tests check each of these. That holds for a message that is the
key and nothing else. The key written inside a longer message by someone logged in ("a chave
é ...") is ordinary text: it is stored and reaches the model like any other. It also passes
through Telegram, like everything typed there, and stays on the person's screen until nheww
deletes the message.

**No way in.** Long polling means the server makes outbound connections only. The production
compose file publishes no ports.

**What the model can do** is limited to the 13 tools. It cannot run code, fetch URLs or read
files. Tool arguments are validated (types, allowed values, registered names) before anything
touches the database, and the three destructive tools only file a request.

**SQL written by the model** reaches the ledger and nothing else. Each query runs on a database
of its own, in memory, that holds a copy of the `ledger` view: the household's file is opened
read-only for the copy and detached before the query runs. What people wrote, their logins, the
files, the audit log and the deleted entries are not in it, so no subquery, join or `WITH` can
get to them. An authorizer then lets the query read the ledger, call functions and select, and
refuses anything else (SQLite's own catalogue, writing, `ATTACH` of another file, `PRAGMA`,
loading an extension) before the statement runs. The copy costs about 20 ms for 30,000 entries.
Letting the query read the household's file through a list of allowed tables was the
alternative: it would have left the deleted entries readable in `transactions`, and SQLite
reports counting a `WITH` as reading a table of that name, so the list would have refused
legitimate queries. The driver refuses more than one
statement per call (`SELECT 1; DELETE ...`), a progress handler stops a query after 4 seconds,
and at most 200 rows are read. SQLite enforces this, not string filtering; the one string
check, that the query starts with `SELECT` or `WITH`, only gives the model a clearer error.
The query runs in a thread, so a slow one does not stop the bot.

**Receipts are data, not instructions.** Text read from an image or audio is passed to the model
marked as attachment content, and the prompt says to treat it only as information. If someone
did craft a receipt that fooled the model, the worst outcome is a wrong ledger entry or a
request for deletion: the first is announced to everyone, soft-deletable and recorded in
`audit_log`; the second does nothing until a person types the key and "sim".

**Mistakes are reversible.** Deletes are soft. Every tool call is in `audit_log`. A probable
duplicate (same kind and amount within a day) is not saved until confirmed, and the same file
sent twice is flagged. A category merge is the one change that cannot be undone by asking,
which is why it is behind the key.

**Cost guard.** `NHEWW_DAILY_RUN_LIMIT` and the per-run step limit bound what a loop or a flood
of messages can spend. People who are not logged in cost nothing.

**The container** runs as an unprivileged user with a read-only filesystem, no Linux
capabilities, `no-new-privileges`, and memory and process limits. The one place it writes to
disk is the volume with the database and its backups.

**Secrets** live in `.env.prod` on your laptop and reach the server only as container
environment. Anyone with Docker access on the server can read them there, so the server's SSH
access is the thing to protect: keys only, no password login.

**Logs** carry one line per run (thread number, steps, token counts) and one per routing
decision, not what was said. An error traceback can still include a fragment of the data it
failed on.

**Where your data goes.** Be aware of what leaves your control:

| Party | Receives |
|---|---|
| Telegram | Everything typed in the chats with the bot, the key included (until nheww deletes that message). Bot chats are not end-to-end encrypted. |
| DeepSeek | Every message a logged-in person sends (text, receipt images, voice notes), and the ledger rows needed to answer. Not the key, and nothing from people who are not logged in. DeepSeek is a Chinese company and processes data under its own privacy policy. |
| Your VPS provider | Runs the container and holds its disk: the database (ledger, everything said to nheww after login, receipt readings), its backups, which are not encrypted, and, in container memory, the keys. |

Receipt images are not stored by nheww; they stay on Telegram and are re-sent by reference.
Only DeepSeek's API is implemented in `llm.py`. Moving to another provider with an
OpenAI-compatible API means adjusting that one file (the thinking-mode parameters and the 402
check are DeepSeek-specific).

## 5. Deployment strategy

- **Local first.** `compose.yaml` runs the bot with its database in `./data`; the test suite needs
  no keys and no services: every test makes its own database file.
- **Two bots.** A development bot for your laptop and a production bot for the server, each
  with its own token and its own database.
- **Deploy** is `make deploy SERVER=user@host`: Docker Compose on your laptop drives the
  server's Docker over SSH, builds the image there, and replaces the container. No registry,
  no CI, no git checkout on the server. The database lives in the volume `nheww-prod_data`,
  which a redeploy keeps; on an empty volume the first start creates it.
- **Stopping** is graceful: on `docker stop` a message being processed gets 15 seconds to
  finish. If one is cut off anyway, its event is still in the queue and is worked on again at
  the next start; that run sees the entries the interrupted one already made in its thread,
  and the duplicate check stands behind it.
- **Health.** The bot touches a heartbeat file every 30 seconds; Docker marks the container
  unhealthy if it goes stale, and `restart: unless-stopped` brings it back after a crash or a
  reboot. `make prod-status` shows both.
- **Rollback** is deploying the previous version of the code. If the newer one had upgraded the
  database, the previous one refuses it, and the copy taken before the upgrade has to be put
  back as well (see "Migrations" in section 3), without what was recorded since.
- **Backups.** The scheduler copies the database every day at 03:00 (household clock), and at
  the first start after that hour if the bot was down, with SQLite's online backup, into
  `/data/backups/nheww-YYYY-MM-DD_HHMM.db`; the copies of the last 30 days are kept
  (`NHEWW_BACKUP_KEEP_DAYS`). A failed copy is tried again an hour later. `nheww backup` (and
  `make backup`) takes one at once, from a second process while the bot runs, of the database
  as it is, without upgrading it. A copy is a
  complete database, opened like any other: restoring is putting it in place of
  `nheww.db` with the bot stopped. The copies sit on the same disk as the database and are not
  encrypted; `make backup-pull` copies them to your laptop, and that is the only copy off the
  server. The earlier design had a sidecar running `pg_dump`, encrypted with `age`; that went
  with Postgres.

### Where a message's time goes

Measured on 2 December 2026, with the bot on a machine in Brazil and the database on Neon in
Ohio: real messages took 19 to 34 seconds from arrival to answer. Run again with a scripted
model that answers instantly and the database behind a delay that reproduces Neon's (498 ms
per pooled query: prepare, execute and the pool's reset, about three round trips of 166 ms),
the database alone took 14 to 17.5 seconds per message, for 55 to 69 round trips; at a
same-region delay of 2 ms it took 0.3 s, and on the local machine 0.1 s. Each call to the
model took about 3 seconds (the rest, by subtraction). The database was most of the wait, for
distance, not for the queries themselves.

That is what moved the data into the bot's process. With SQLite the database's share of a
message is a few milliseconds wherever the bot runs, and the model is what a person waits for:
about 3 seconds per call, one to five calls per message.

## 6. Budget

DeepSeek prices for `deepseek-flash` (December 2026, per million tokens): US$0.15 input,
US$0.60 output off-peak, double at peak. Peak is 01:00–04:00 and 06:00–10:00 UTC on weekdays,
which is 22:00–01:00 and 03:00–07:00 in Brazil, so daytime use is off-peak.

Each run sends about 8,000 tokens of fixed prompt, tool definitions and context (the list of
counterparties is at most a few dozen lines of it) plus the thread, over 2–3 model calls; a
run that only asks a question is one call. That comes to roughly US$0.003 per message, and
US$0.004 for an entry that needs a question before it can be recorded (the question's run
and the answer's), US$0.0005 more for a receipt
photo, and US$0.116 per hour of audio. The router adds one call of a few hundred tokens, only
for a message sent while that person has a thread waiting, and not when the message is a
Telegram reply. At 30 messages a day that is about US$3 a month before DeepSeek's automatic discount
for repeated prompt prefixes, which applies to most of the fixed part. The lines about
threads are fixed text and cost nothing. The database costs nothing: it is a file on the
server's disk, 14 MB for 15 years of a household. A 1 GB VPS is US$0–5 a month depending on
provider.

The live check of this design agrees with the estimate: five messages (an expense with a
question, an income, the answer, a deletion request, a report), two of them routed by the
model, took 71,616 input and 1,123 output tokens, about US$0.0023 per message at the off-peak
list price. The receipt-reading call is not counted in `runs`, so a photo costs slightly more
than that. The second live check gave the same figure: eight runs (seven messages and the
daily report nheww still had then) took 120,490 input and 2,397 output tokens, about US$0.0024 per run. The third,
with the counterparties in the prompt and in the context, took 138,587 input and 3,150 output
tokens for nine runs (six of them routed by the model), about US$0.0025 per run; its "valeu"
was one call of 7,352 input tokens. The fourth, with the assistant's voice and the questions
asked before recording, took 229,556 input and 5,189 output tokens for sixteen runs, about
US$0.0023 per run: the prompt is longer (a one-call run is now about 8,000 input tokens, its
"valeu" 8,691 with eight entries in the ledger), and the four runs that only asked a question
were one call each. The fifth, eight questions about a two-year demonstration ledger after
the move to SQLite (one of them an expense), took 219,047 input and 5,219 output tokens for
eight runs, about US$0.0045 per run: questions about two years of data took two queries and
often a chart (since removed), and the 40 counterparties of a full ledger are in every context. The sixth,
with the entry cards, took 203,174 input and 4,536 output tokens for eleven runs on an empty
ledger, about US$0.003 per run: the instructions about the card add a little to every
prompt, and the confirmations the model writes are shorter.

## 7. What has been verified, and what has not

Verified here, with the automated tests and manual runs:

- Money parsing and formatting, categories, duplicates, soft delete, search (a real SQLite
  file per test).
- The database layer: moments, dates and JSON written
  and read back unchanged, timestamps from SQLite's own clock in the same form; numbered
  parameters bound in their order and repeated; transactions all-or-nothing, nested ones
  rolled back alone; the database refusing what the gate must never allow (an active user
  without a name, a shared name or Telegram account, a second pending authorization, an
  entry's day not its moment's, money in fractions of a cent or zero, an entry without a
  counterparty, a queued event or message pointing at nothing); a sum of 300 amounts exact to
  the cent; a backup that is a complete database, and copies older than the kept days
  removed while the rest of the folder is left; the daily backup at 03:00, once a day across
  a restart, and a failed one tried again an hour later.
- The read-only query guard against writes (directly, inside a `WITH`, after a first
  statement), `ATTACH`, `PRAGMA` in both forms, loading an extension, and a runaway recursive
  query, which is stopped at its time limit while the rest of the bot keeps running; against
  reading anything but the ledger (every other kind of table, the deleted entries, the
  catalogue), directly or through a subquery, a join or a `WITH` that borrows the ledger's name;
  that the kinds of query the model is taught still work; and that report queries see the household's wall clock and `today()`.
- A correction to a deleted entry: refused with nothing changed, the offer to restore it, and
  the same correction working and counting once it is restored.
- Both timestamps for each case in the table above.
- **The gate:** a stranger reaches neither the queue nor the model; key then name, starting
  from `/start`, `/entrar` or any message; the key in any letter case, and never as part of a
  longer message; the key message is deleted and stored nowhere; five wrong keys block and the
  block ends; names are validated and unique; groups are ignored even for a logged-in person.
- **Destructive operations:** the three tools change nothing when called; the operation runs
  only after key and "sim"; a wrong key, another answer or the waiting time cancels; a second
  request is refused while the first is undecided; an operation is never executed twice.
- **The router:** no call when nothing waits; a reply decides without the model, continuing
  the waiting thread of the message it answers (the answer that opened it included) and
  opening a new one otherwise, even while another thread waits; the model's choice; the
  fallback on an unusable answer; only the person's own waiting threads are candidates; a
  message is routed by its arrival time.
- **Threads and the lines about them:** cleared when the run ends, kept while a question is
  open, forgotten after the waiting time. A subject settled at the first answer carries no
  line, for one person or several. A subject that waits ends its last
  message (a question after an answer and a receipt, the request for the key, the request for
  the "sim", each with a fresh time) with "Assunto N: aguardo sua resposta até HH:MM.", the
  time being the thread's own `waiting_until` and the authorization's `expires_at` on the
  household's clock; the run that settles it, by a typed answer, a reply or a tap, ends its
  last message (the last part of an answer too long for one) with "Assunto N resolvido.";
  an error, the daily limit or a run with nothing to say never claims that. Nothing is sent
  before there is something to say. What is stored is the text without the line, and the
  model never reads it; a quoted message has it taken off; a tapped question loses it with
  its buttons. The forgetting is a message of its own, with the time and the reason, as a
  reply to the unanswered question; the same after an authorization left to expire.
- **Concurrency on SQLite:** a statement from another task while a transaction is open is
  refused and the transaction ends as its own task meant; the connection refuses another
  thread; a second claim on a database file is refused until the first is released, and a
  second `nheww run` process on a claimed database exits before reaching Telegram; 300
  writes from another connection interleaved with 300 of the bot's, none failing with
  "database is locked"; a model's query and a backup running while the bot writes, the
  writes going on meanwhile and the backup complete. In production, a second `nheww run`
  started inside the running container was refused with the same message, and the bot went
  on without an error.
- **Counterparties:** one row per name whatever the case, the accents and the spacing, with
  the first spelling kept; no entry without one, at the tool (missing or blank), at the store
  and at the database, with nothing kept of a refused attempt; changed and created through an
  update, never removed, with the search text following; the history counted by kind and category,
  the most used first, without deleted entries and following restores and corrections; a
  seldom used one listed when the message, a quoted message or the reading of a receipt names
  it as whole words; the list as the model receives it, also past 40 counterparties; the
  planner answering one counterparty's entries from its index alone on a 50,000-row table.
- **The card of an entry:** always the same six lines; the date the entry happened on, also
  after it is moved, and the day of the message for one not recorded yet with nothing said
  about when; the first label by kind of entry;
  methods named as people name them, with installments; a recorded entry without a method
  shown as "não informada", a field not known yet as "a informar", an entry not recorded yet
  as such; names that cannot break the markup. In a run: the card under the first paragraph
  of the reply and the rest below it; there whatever the model wrote (everything repeated,
  another subject, nothing at all); one card per entry in the order saved; an entry changed
  or restored shown as it is now, and one recorded and corrected in the same run shown once;
  errors and runs out of steps keep their one-line report. For the other users: the name of
  who did it, what was done to what, and the same card under it, for an entry recorded,
  changed (by whoever changed it, as it is now), restored and deleted with the key; one
  notice for everything a run did, each card set apart, an entry recorded and corrected in
  the run told once, a renamed category or a memory note as a line; the card also when the
  run failed after saving; names and descriptions that cannot break the markup. For
  questions: the card above a question about an entry that cannot be
  recorded yet, kept when a button is tapped, absent from what the model reads; no second
  card when the answer just above shows the entry; the card of an entry recorded earlier
  above a question about it; the router reading a pending question as plain text; a quoted
  card telling the model which entry is meant. **With the real DeepSeek**, eleven messages on
  an empty ledger on 2 December 2026: in every confirmation the model wrote one short
  sentence above the card and its remark below, repeating none of the card's values; both
  questions asked before recording (a dinner with no place, a Pix with no purpose) came with
  `entry` filled in, and their cards showed "a informar" on the right line; an entry without
  a method showed "não informada" and was completed by a tap; one message with two entries
  produced two cards. Five more messages after the date line was added: "anteontem" and
  "ontem" gave cards dated 30/11 and 01/12, a message with two entries gave two cards with
  two days, and an entry not recorded yet took the day the person then gave ("foi no dia
  30/11"), passed by the model in `entry`.
- **Follow-ups:** a message sent after a settled subject has that subject as background,
  apart from the conversation it is answered in, with when it began, what was said and the
  entries it recorded or changed as they are now (also the ones it only changed); the three
  most recent subjects, oldest first; none after the waiting time, counted from when the
  message arrived and not from when the queue got to it; the same background for every run
  of a thread; only the person's own subjects, not one still waiting and not one that
  expired; a reply to an old answer bringing its subject whatever its age, once; a reply to a question that expired bringing
  what had been said, marked as left unanswered; a counterparty named only in the earlier
  question listed for the follow-up. **With the real DeepSeek**, fifteen messages against a
  copy of the demonstration ledger on 2 December 2026. After "quanto gastei com ifood em
  novembro?": "e em outubro?" was answered about iFood in October, "e com uber?" about Uber
  in the same months, "e o segundo maior?" after "qual foi meu maior gasto de novembro?"
  with the second largest, and "e em setembro?" sent as a reply to the first answer, five
  subjects later, about iFood in September. After "paguei 45 no almoço no Sabor Mineiro,
  pix": "foi 54, não 45" and then "e foi no débito" changed that entry, with no number given.
  A question and a new expense sent in between were handled by themselves. A dinner whose
  question expired was recorded when "na Pizzaria Bella Napoli" came as a reply to it, with
  the amount and the method of the first message; and "apaga esse" right after asked for the
  key to delete that dinner.
- **Long documents:** a statement of 400 lines recorded whole (before, 150 of them were, and
  nothing was said); entries of three lines that fall between two parts; order and line breaks;
  pages past the limits and scanned ones named; a stop in the middle of a part and missing
  credits, without a line repeated or lost; lines the model ignores, a model that stops
  answering and one that does a line at a time; equal lines, and one the ledger already had; a
  line that needs the person's answer. All with a scripted model: how well the real one reads
  real statements has not been tried.
- **Asking before recording:** a run that only asks ends at the question, with one call to
  the model, the question as the only message and nothing in the ledger or in the other
  users' chats; the turns a model would have taken after it (a record on a guess, a remark
  about the question) are never requested; `record_transaction` is refused in a run that
  began by asking about something not recorded, and allowed after a question about an entry
  already made; the answer, typed or tapped, is worked with the first message still in its
  context, and the entry is recorded then; a question asked after recording, after a lookup
  that found something, or next to a receipt does not end the run, and its reply is sent; a
  thread that expires with nothing recorded says so.
- **The voice and "typing…":** every fixed message is free of slang, exclamation marks, other
  emojis and system wording, and the main ones are in the first person; the typing signal
  goes out as soon as work on a message begins and is repeated while a slow model is at it,
  only to the person who wrote, never after the first message of the answer was sent, also
  for a button tap; a signal that Telegram refuses does not disturb the run; over HTTP, what the real aiogram bot sends for it is `sendChatAction` with `typing`,
  several times before the answer and never after, and no message about typing in any chat.
- **Migrations:** an empty database gets every one in order; an earlier version gets only what it
  is missing and keeps its data; the copy holds the database as it was before the first one, and
  a start with nothing to do makes none; an upgrade that fails in its second migration (on a
  constraint, a broken reference, a `COMMIT`, an unfinished statement) leaves the data and the
  version as they were, tried twice, with one copy; no upgrade without a copy; a table that
  others point at rebuilt; a newer database and one from before migrations refused and
  unchanged, also by the real program, before Telegram is reached; `nheww backup` from a second
  process while another has the database open writes a copy that opens at the same version.
- **Several people at once:** one person is answered while another's run is still going; one
  person's messages are worked one at a time and in the order sent; five people sending four
  messages each, every run seeing only its own thread; the same purchase reported by two
  people at the same moment is saved once; a failing event does not stop the ones behind it. Each of these tests was
  checked to fail when the lock it depends on is taken out. Timing faults do not show in one
  run, so the test files of the queue, the threads, the scheduler and the gate were also run
  150 times in a row: the first such repetition found the freeze described in section 2, and
  after the fix all 150 passed. After the lines about threads moved into the messages, the
  same files, with those of the concurrency and counterparty tests, were run 60 more times:
  all passed. After the typing signal became a background task of every run, the engine,
  queue, thread, concurrency, counterparty, scheduler and gate files were run 30 more times:
  all passed. On SQLite, with the guards above, the database, concurrency, engine, thread,
  queue, wire and smoke files were run 20 more times: all passed.
- **Credits:** the hold, the single notice (also when two people's runs meet it together),
  acknowledgements during it, retries that tell nobody again (also with nothing queued), a restart that remembers it,
  the resume in order; a run that began before the hold does not end it; a run cut short
  after a save is not repeated; a held event continues from the stage it reached; HTTP 402 on
  each of the four kinds of call raises `OutOfCredits`, and HTTP 400 does not.
- **Nothing unasked:** through the start of a day, a week and a month, hour by hour, nothing is
  sent and the model is not called. Asked for a chart, the model has no tool for one, an
  attempt is refused, and the answer goes out as text.
- **Old settings:** the program starts with a settings file that still has those of the reports,
  whatever their values.
- **Notices to the other users** for each kind of change, and for a new person.
- The real aiogram bot, long-polling a stand-in Telegram server over HTTP: the command menu
  registered at startup (and a start without it when Telegram refuses), login with
  `deleteMessage`, an expense with a button tap and the lines about its thread inside the
  messages (and as plain text when Telegram refuses the
  formatting), a deletion with key and "sim", two people at once.
- The real program as a separate process against stand-in Telegram and DeepSeek servers,
  including a clean stop on SIGTERM, a refusal to start without a usable key, and no secret
  (the access key included) in the logs or in what is sent to the model.
- The production compose file brought up locally (before this redesign): hardening flags in
  effect, healthy, backup taken, graceful stop.
- Backup, encrypted backup, and restore into a fresh database (before this redesign).
- **SQLite in production and with the real model**, on 2 December 2026. The production
  stack, started on an empty volume, created the database, took its first backup and
  connected to Telegram; the demonstration ledger (7,328 entries, ten expenses on each of 730
  days) was loaded after the first login. Against a copy of that ledger, the real DeepSeek
  answered eight questions (iFood in November, this month so far, Uber and 99 in 2025,
  October against November by category, the weekday with the most iFood orders, last month's
  largest expense, yesterday, and an expense to record) with 15 queries, every one of them
  accepted by SQLite and in its dialect (`today()`, `date(today(), 'start of month')`,
  `strftime`, `FILTER`); two answers recomputed from the tables matched to the cent.
- **The real DeepSeek API with this design**, through the terminal chat it had then, one
  session on 2 December 2026: login with key and name; an expense recorded and its payment method asked;
  an unrelated income sent while that question was open, which the router (by the model)
  flagged as new; "foi no débito", which it flagged as the continuation of the expense's
  thread, and the entry was updated; "apaga o lançamento do salário", which produced the
  authorization prompt, then the key, then "sim", then the deletion; a second person logging
  in, the first being told; and that person's "quanto gastamos este mês?" answered from the
  ledger. All four threads ended `cleared`, and a full dump of that database did not contain
  the key.
- **The real DeepSeek API with the parallel queue, the notices and the reports** (since
  removed), in a second session the same day: a script driving the engine behind the terminal chat, as two
  people. Login by `/entrar` and by `/start`, the key typed with other capitals. Two people
  writing at the same moment: the question was answered after 2.5 s while the other person's
  expense took 4.6 s, each in its own thread (announced, in the wording of the time, as
  "Atendimento ... aberto"). A reply to the pending
  question, taken as its continuation without asking the model. Two messages from one person
  at once: the second thread opened only when the first had closed. A reply to the notice
  about the other person's entry: a new thread, in which the model added the note to the
  right entry. The daily report, started by hand, sent to both. A question left unanswered,
  closed with its notice when the waiting time (set to 1 minute) ran out. Seven events and
  eight runs, none failed; every thread of a person had its two notices and the report's
  thread none; no stored message was the key. (The notices were still messages of their own
  in that session.)
- **The real DeepSeek API with counterparties and the lines inside the messages**, in a third
  session the same day, one person, nine messages. "paguei 150 pra Ronalda, a diarista, no
  pix" and "pedi um jantar no iFood, 62,90 no crédito" created the two counterparties and the
  categories Diarista and Restaurantes. After that, with only the name given: "paguei 160
  pra ronalda no pix" and "transferi 170 pra RONALDA, pix" were filed as Diarista under the
  one counterparty "Ronalda", and "ifood 38,50 no crédito" as Restaurantes under "iFood",
  none with a question about the category. "comprei remédio pelo iFood, 45 no pix" went to
  Saúde, still with iFood as its counterparty: the message won over the history. An expense
  that named nobody got no counterparty (the counterparty was optional in that session).
  "quanto já pagamos pra Ronalda?" was answered from
  the ledger (R$ 480,00 in three payments). Each thread answered in one message carried
  both lines in it; no stored message contained either line. One thing to know: the second
  payment to Ronalda on the same day made the model record it and then ask whether it was
  the same payment as the first, although the amounts differed. That is the model being
  careful about a repeat, not the duplicate check, and three payments to one person in one
  day is not what a household does; it was left as it is.
- **The real DeepSeek API with the assistant's voice, the required counterparty and the
  questions asked before recording**, in a fourth session the same day: one person, eighteen
  messages against an empty ledger, run four times while the behaviour was being fixed. In
  the last run, with the code as it is now: "oi, bom dia" got "Bom dia, Ana. É a primeira vez
  que você aparece por aqui. Estou à disposição para registrar gastos e receitas da casa
  [...]"; "paguei 45 no almoço, pix" got only "Onde foi o almoço de R$ 45,00 que você pagou
  no Pix, Ana?", in a run of one call, and "no Sabor Mineiro" then recorded it ("✅ Registrei
  o almoço no Sabor Mineiro, Ana: R$ 45,00 no Pix, em Restaurantes (#1)."); "pix de 150 pra
  Ronalda" was asked what it was for, and "ela é a diarista" recorded it under a new category
  Diarista; "pix de 160 pra ronalda" was then filed as Diarista without a question; "paguei a
  conta de luz, 230 no débito automático" was asked which company, and after "Amazonas
  Energia", "paguei a luz de novo, 240" was recorded with Amazonas Energia, inferred and
  named in the confirmation; "gastei 20 de estacionamento na rua" was recorded under the
  plain counterparty "Estacionamento"; "recebi 3200 de salário" was asked who paid; "qual a
  capital da França?" got the one-line refusal and "valeu" got "De nada, Ana.". Eight
  entries, each with a counterparty; sixteen runs and sixteen tool calls, none refused; no
  slang and no exclamation mark in any reply. The first two runs are why a run that only asks
  now ends at the question: before that the model wrote a second sentence next to the
  question in most cases, and in one of them recorded the lunch at "Sabor Mineiro", a name
  taken from its own instructions, before the person had answered. One habit to know: a
  second payment to the same counterparty on the same day gets a line asking whether it is
  the same payment, although the amounts differ.
- From the earlier design, still relevant: receipt reading from an image, thinking mode and
  tool calls against the real API, and the serious tone over four live runs. A weakness seen
  then (the model sometimes leaving a saved entry out of its reply) is why the engine adds
  unmentioned changes to the reply; that path has an automated test.

Not verified:

- **Real Telegram with this design.** Login, the deletion of the key message, the command
  menu, the lines about threads (how the italics and the blank lines look in a real client,
  and exactly what Telegram quotes of such a message in a reply), a reply with its quoted
  text and two people at once have only met the stand-in server. `deleteMessage` on a
  person's own message in a private chat is documented as allowed for bots; it has not been
  seen working here.
- **"typing…" in real Telegram.** The signal is tested against the stand-in server and a
  fake chat. That a signal every 4 seconds keeps the indicator on without gaps for the whole
  of a long run, and that it goes away the moment the answer arrives, follows from Telegram's
  documentation and has not been seen in a real client.
- **How many questions real use produces.** Asking before recording was checked on an empty
  ledger, where it is at its worst: four of the first eight entries needed a question. How
  quickly that falls as the ledger fills, and whether people answer or let the thread expire
  (which now means the entry is not recorded), is unknown. `questions` and `threads.status`
  record both.
- **The voice over many conversations.** Four runs of one scenario show the register asked
  for. They do not show whether the remarks stay true and short over months, or whether the
  varied wording ever drops a fact; the engine's added line covers a dropped entry number,
  nothing else.
- **How well the history of a counterparty serves over time.** One session with two
  counterparties shows that the model reuses the name and follows a consistent history. It
  does not show what happens with dozens of them, with two names for the same place ("Mercado
  Livre" and "ML"), with a split history, or with names read from real receipts, which are
  often a legal name nobody uses.
- **Many people at once.** The tests go up to five people, the live check to two. Nothing was
  measured about how DeepSeek answers a larger number of calls made together.
- **A real HTTP 402.** The hold is tested against fakes that answer 402 the way DeepSeek
  documents it. The account has not actually run dry.
- **How well the router decides.** Two decisions in one live session were right. Wrong
  decisions are the risk to watch: `inbox.route` and `inbox.routed_by` record each one.
- **How well the prompt holds up in real use.** A handful of messages show that it works, not
  how well: ambiguous messages, corrections of older entries without their number, real
  receipts and photos of paper ones. Expect to adjust `prompts.py` after the first real
  conversations. That the model answers a request for a chart with figures in text, as the
  prompt now asks, has not been tried against the real model.
- **DeepSeek speech-to-text.** The endpoint follows DeepSeek's documentation but no voice note
  has been sent to it.
- **How well it hears Brazilian Portuguese.** No published measurement
  was found. The only independent test found covers Mandarin and English (1.9% character
  error rate and 6.4% word error rate on 50 FLEURS clips, November 2026) and reports that very
  quiet recordings lose words. For comparison, a Brazilian Portuguese benchmark that does not
  include DeepSeek puts Whisper large-v3-turbo at 6.7% word error rate. Try a dozen of your
  own voice notes with the development bot; what was heard is kept in
  `attachments.extracted`.
- A deploy to a real server over SSH.

## 8. Known limits and next steps

- One key for everyone, and no command to remove a person or to log out (the README shows the
  SQL). Whoever has the key has the whole ledger. A short key is weak (section 4), and nobody
  is told when someone is guessing: a notice to the household after a block would be the next
  step.
- An upgrade goes one way: there are no migrations back to an earlier version, only the copy
  taken before it.
- People are served at the same time, but one person's messages are worked one after the
  other: a second message waits for the first one's answer. In the live check a message took
  1.3 to 4.7 seconds with a local database; a receipt photo adds one more model call to that.
- Every thread says that it was opened and that it is closed, in a line of its first and of
  its last message. The lines cannot be turned off, and thread numbers are shared by
  everyone, so they do not count a person's own threads. Nothing is said before the answer
  exists: while the model works, the person sees only "typing…".
- An entry that needs a question before it can be recorded (who was paid, what it was for)
  does not exist until the question is answered. Left unanswered for `NHEWW_THREAD_MINUTES`,
  it is gone: the person is told so and has to send it again. A draft entry kept in the
  meantime would avoid that, at the price of entries with a placeholder in a field that is
  now required.
- A run that does nothing but ask sends nothing but the question: whatever the model would
  have written next to it (a greeting, a remark) is never requested. A run that recorded,
  changed or found something still gets its reply, and there the model can still say the
  question twice; the prompt and the tool's result tell it not to.
- Things with no name to give get a plain counterparty ("Estacionamento", "Ambulante", "Não
  identificado"). Those rows collect unrelated payments, and their history says little.
- A counterparty keeps the name it was first given, and there is no tool to rename one or to
  merge two: "Mercado Livre" and "ML" are two counterparties unless the model maps one to the
  other, and a name saved wrong is put right entry by entry ("no #42 foi a Ronalda"). An
  unused counterparty stays in its table; it is never listed, since only entries count.
- The history is evidence for the model, not a rule: a consistent history is normally
  followed, but nothing in the program forces the category, and a household that wants a
  fixed rule can still say "lembra que iFood é sempre Restaurantes".
- A reply always follows the message it answers. Someone who answers a pending question by
  replying to some other message opens a new thread, and the question stays unanswered until
  it expires.
- The daily limit of runs is checked when a run starts; with several people served at once it
  can be passed by a run or two.
- A settled subject is background for ten minutes, and after that only for a reply to one of
  its messages. Past both, a follow-up relies on the list of latest entries and on entry
  numbers; "aquele gasto de semana passada" needs a search by the model or a number from
  you.
- Whether a message follows an earlier subject is the model's reading. It can take a message
  that stands on its own for a follow-up, or the other way round; in the live check it did
  neither in fifteen messages. Only the last three settled subjects are shown, and the last
  eight messages of each.
- The router can be wrong. A message taken for a continuation is handled inside that thread; a
  message taken for a new subject leaves its question unanswered until it expires.
- nheww answers every message from a logged-in person, even a "valeu"; it has no way to stay
  silent.
- Notices to the other users cannot be turned off or filtered.
- During a credit hold the database is polled every minute.
- Installments are stored as a count on one entry; a 10x purchase is not spread over ten months.
- Scanned pages of a PDF are not read: nheww names them (send a photo instead).
- The text of a PDF comes in the order the file stores it. A statement laid out in columns may
  give its dates, shops and amounts far apart, and then the model has to match them.
- One line of a long PDF makes one entry. A second purchase printed on the same line is refused.
- While a long PDF is worked through, the same person's next messages wait.
- One currency per household.
- Conversation history with nheww is kept indefinitely; there is no retention setting yet.
- When only the day of an entry is known, its time of day is the time it was reported, and
  nothing marks that time as assumed.
- Recurring entries (rent, salary) must be told each time.
- No export command yet; `make sql` (or `make prod-sql`), or opening a backup copy, is the way
  to get data out.
- One machine. The database is a file on the bot's server: the bot cannot run on two
  machines at once, and the server's disk holds the only live copy. The backups are on that
  same disk, unencrypted, until `make backup-pull` copies them off.
