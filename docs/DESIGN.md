# nheww: design

What nheww is made of, how a message becomes a ledger entry, and the reasoning behind each
choice. Setup and day-to-day commands are in the [README](../README.md).

## 1. The shape of it

```
 the conversa ◀──────────────── ┌──────────────── one container ─────────────────┐
 (one chat everyone shares;     │ engine.py     the queue: one line per person   │
  over HTTP, for devices        │      │                                         │
  that are logged in            │ router.py     for nheww? which thread?         │
                                │ perception.py photo/voice/document → text      │──▶ DeepSeek API
                                │ agent.py      model loop with its tools        │    (chat, vision,
                                │ money.py      every figure: Painel and answers │     speech-to-text)
                                │ conversa.py   the one way nheww writes         │
                                │ scheduler.py  expiry, reminders, relatórios    │
                                │ nightly.py    the copy of every night          │──▶ Google Drive
                                │      │                                         │
                                │ /data/nheww.db  SQLite: all state, the conversa│
                                │      and the queue too (a volume), backups/ and│
                                │      files/, the pictures and documents sent   │
                                └────────────────────────────────────────────────┘
```

| Decision | Choice | Why |
|---|---|---|
| Interface | A chat app of its own (issue #1) | The household shares one conversa with nheww, next to the figures. People also use it to talk to each other, so nheww acts only on what is for it (section 2, "The first step"). nheww used to be a chat bot in a messaging service, with a private chat per person; that is gone. |
| HTTP | Starlette on uvicorn, inside `nheww run` | Two small packages (most of what they need was already here), on the same event loop as the queue and the scheduler, so a live feed is one more coroutine. uvicorn knows how to take a client's address from a proxy that is trusted. |
| The web app | TypeScript and Preact, bundled by esbuild into static files | A page, a script, a style sheet, a font and a mark, some 100 KB in all as they travel, which a service worker keeps on the device (section 2, "The app on a device"), and the icons. Preact is the only code in the browser that is not nheww's. Two development tools (esbuild, TypeScript) with no dependencies of their own; versions exact, in `web/package-lock.json`, and no install scripts run. Its types are written from the Pydantic models in `web/wire.py`, so a change on one side that breaks the other does not pass `make lint`. |
| Notifications | Web Push, sent by nheww itself | The standard all browsers share: no app store, no account and no service of ours in the middle. `cryptography` encrypts them and `httpcore` delivers them (section 2, "Notifications"). |
| Who may use it | People that a command on the server created (`nheww login`) | Each with their own login and password. There is no sign-up page and no shared key. |
| Language | Python 3.12, sqlite3 | One async process, and the database driver that comes with Python. |
| Model | DeepSeek `deepseek-flash` for everything | The only DeepSeek model that reads images; also the cheapest. Thinking mode on. The name is an alias: it currently serves DeepSeek-V4.1-Flash-1017 and follows new Flash releases. |
| Speech to text | DeepSeek ASR | Same key. It takes 16-bit WAV, which every device can make. Portuguese is on its list of 21 languages; the language is detected from the audio and cannot be set. DeepSeek publishes no accuracy figures, so how well it hears Brazilian Portuguese is not known (see section 7). `NHEWW_STT_PROVIDER=openai` switches to Whisper. |
| Agent runtime | A loop inside the program | The model picks tools; the program runs them. Nothing else to host. |
| Database | SQLite, one file in a Docker volume | In nheww's own process: no network between the program and its data, nothing to run or pay for. A household's ledger is small and has one writer. See "The database" in section 3. |
| Hosting | One small VPS, Docker Compose | Cheapest thing that stays up; deploy is one command over SSH. |
| HTTPS | Caddy, in a container of its own | It gets and renews the certificate by itself, sends HTTP to HTTPS, and passes a live feed on as it comes. Its configuration, `Caddyfile`, is short, and most of it is about whoever is slow or sends too much (section 4, "Under a flood"). |
| State in the container | None outside the volume | Any restart or redeploy loses nothing: the queue, the threads and a credit hold are all rows in the database file, which lives in a volume. Files people send are in the same volume. |

The engine knows nothing of how a message arrives or is shown. It is given `Inbound` events, it
writes through the small interface `Conversa` (`conversa.py`: say something, show an entry, ask
a question, show a file, and show that it is working), and it reads files through
`Files` (`files.py`). The running program uses `StoredConversa`, which writes in the database,
and `KeptFiles`, which keeps them on the disk; the tests use a conversa that also records what was
written, and files held in memory.

nheww writes only in answer to someone, or to say what somebody has to know: a subject expired, the
credits are running low, ended or returned, a fixo is due today, a meta was reached, a copy failed, or the data was restored. And it tells what people asked to be told
every day, week or month (section 2, "Relatórios"): it used to send reports of its own choosing, and charts as images, and
both were removed, along with a terminal chat for trying it locally, because the app
does their work: its Painel shows the figures, and it runs locally. Asked for a
chart, nheww answers with the figures in text and points to the Painel: it has no tool that sends
an image, and the prompt says not to promise one.

### What the program decides and what the model decides

The model is good at reading a sentence or a receipt and bad at being a lock. So the rules
that must always hold are code, and the model is only told that they exist:

| Rule | Where it is enforced |
|---|---|
| Only a person excludes an entry | `exclusion.py` does it, for a logged-in device; `web/entries.py` calls it, and so does `web/conferencias.py`, for a tap on what a conferência asks. Nothing that runs the model imports it. The model's `offer_exclusion` puts a button in the conversa and no more |
| Only a person undoes a conferência | `undoing.py` does it, for a logged-in device; `web/conferencias.py` is what calls it, and nothing that runs the model imports it |
| Only whoever wrote a message deletes it | `deletion.py` does it, for the device that person is logged in with, through `Engine.withdraw`. No tool of the model reaches it |
| Only a person removes a categoria, a cota or a meta, merges two categorias, or ends a fixo | `categories.py`, `cotas.py` (`remove`), `exclusion.py` and `ending.py` do it, for a logged-in device, and only `web/` calls them. The model's `offer_removal` puts a button in the conversa and no more |
| What was not said is not made up when nheww creates or changes a categoria, a cota, a meta, a fixo, a conta or a cartão | `tools.py` (`Toolbox._refuse_guess`, and `_refuse_unasked` for a change, a name too): an amount, a day, a bank or a type that nobody wrote or said is refused, and nheww is told to ask. `asked.py` finds them in the words, "oitocentos" and "5 mil" too |
| A question and what it asks about never happen in one run | `tools.py` (`_refuse_after_asking`): after a question, nothing is created or changed before the answer |
| Only a person removes a conta or a cartão, or chooses the principal conta | `contas.py` and `cartoes.py` (`remove`), which only `web/` calls, for a logged-in device. The model's `offer_removal` puts a button in the conversa, and none for a conta that pays a cartão |
| nheww never asks for the agência, the number of a conta or the digits of a cartão, and keeps no agência or number from the conversa | `tools.py`: a question with one of them is refused (`ASKS_NUMBERS`), and so is a reply or a question about a lançamento that asks for one (`asks_numbers`). `save_account` has no field for the first two and refuses a name with such a number in it, `remember` refuses a text with one, and `audit_log` gets none of what any tool is called with (`_OF_A_CONTA`) |
| The agência and the whole number of a conta never reach the model | `prompts.py` (`_conta_line`) writes the name, the bank, the owners and the last four digits. The text of an extrato is masked before the model sees it or a line of it is kept (`recognising.hidden`), whatever kind of file it came in. The model's queries see only `ledger` and `filed`, and `audit_log` gets no number. What a person writes in a message is shown to the model as they wrote it, a number too, and is not kept as that of the conta. `tests/test_contas.py` looks at everything that is sent. **But for a picture:** a photo, a screenshot or a scanned page has no text to mask, so the model that reads it sees what is on it, and what it reads is masked after that |
| A relatório changes nothing, whatever its text asks for | `tools.py` (`_READING_TOOLS`): its run has the four tools that only read, and a call of any other is refused as one that does not exist |
| A relatório comes once for each of its times, on that day or not at all | `relatorios.py`, `engine.py` (`tell`): that it came is written in the transaction that puts it in the conversa, which looks first whether somebody paused, changed or removed it |
| What days a relatório is about, unless its text names others | `relatorios.period`. The model is told the first and the last |
| Only a person removes a relatório | `relatorios.py` (`remove`), for a logged-in device through `web/relatorios.py`. The model's `offer_removal` puts a button in the conversa and no more |
| Ten relatórios come at most, whoever creates one or has it go on | `relatorios.py` (`_room`), in the transaction that does it |
| nheww creates a relatório only when somebody spoke of something that comes again and again, and gives it no day or hour that nobody said | `tools.py` (`_create_relatorio`, `_when_told`), with the words that `asked.py` finds. The run of a relatório has no such tool, so none creates another |
| Only a person removes a meta, or excludes what was put into one | `exclusion.py`, for a logged-in device; `web/metas.py` is what calls it, and nothing that runs the model imports it |
| No more leaves a meta than was put into it | `metas.py`: every change adds it all up again in its own transaction, and is undone when the sum would be below zero |
| A previsto comes to one lançamento, however it is told | `confirming.py`: whether it still waits is looked at in the transaction that records it, and what people tell is compared with it before it is recorded (see "Fixos and previstos") |
| nheww uses only categories on the list | `tools.py` (`Toolbox._category`): a name that is not there is refused, unless a person chose it (see "Categories") |
| nheww adds a second categoria only when somebody named it | `tools.py` (`Toolbox._with_others`, `_changed_to`), and for a conferência `settling.py` (`Known.others`): the words are looked for in the message, the answers and the memórias (see "Categories") |
| A correction takes away no categoria that nobody spoke of | `tools.py` (`Toolbox._changed_to`) |
| A gasto or an estorno has a categoria at least | `store.py` (`NeedsCategory`): no insert without one, and no correction that takes the last one away or makes a receita without one a gasto. The forms and the tools say it before that, each in its own words |
| No memory note is removed | `tools.py`: there is no tool that does it. The model is told so, and says that people do it under "Memórias", in "Sua conta" (`web/remembered.py`) |
| Nobody overwrites what they did not see | `web/entries.py`: a change names the revision it was made on, and an older one is refused with the entry as it is now |
| nheww always answers whoever calls it, by its name or by replying to it | `router.py` (no model decides whether it was called) and `tools.py` (`stay_quiet` is refused) |
| A message is handled exactly once, whatever happens to the program | `engine.py`: what an event came to is written, and the event finished, in one transaction; what an interrupted run recorded is known to the next |
| What waits for a detail is in no total and in no query | It is a row of `pending_entries`, not of the ledger, so there is nothing to leave out. The copy the model queries does not have that table |
| An answer never lands on the wrong pending entry | `pending.py`, `tools.py`: only one that the message answers, was asked about minutes ago or is named can be settled by it. Which of those is meant is the model's reading, and it is told to ask |
| A message counts from when it was written, by the difference between two readings of the device's own clock, and never from before the device was logged in or after the message arrived | `made_at` in `web/wire.py`. The model is told the result, and `today()` in its queries is that day |
| Of two people who answer, the first counts, and the other is told | `store.receive` (taps), `engine.py` (one message at a time in a thread) and `_settle_pending` |
| Every message nheww acts on is assigned to one thread before the run; the model answers that thread and nothing else | `router.py`, `engine.py` |
| Which earlier subjects the model is shown as background to a possible follow-up: everyone's, settled in the last `NHEWW_THREAD_MINUTES` (three at most), and the one of the message it replies to | `store.earlier_threads`, `engine.py`. Whether the new message follows one of them is the model's decision |
| A reply to nheww names its thread by itself: the one the answered message belongs to, or a new one | `router.py`, without a model call |
| One person's events are worked one at a time, in arrival order; different people are served at the same time | `engine.py`, the `inbox` table |
| A person is told when a question of nheww's was given up | `engine.py`, fixed text |
| Every entry has a counterparty, which is one row per name, and the model is shown what each one's entries have been | `tools.py` (a required argument), `store.py` (no insert without one, no update that removes it; the name is looked up or created; the history is a query) and the database (`NOT NULL`). Who it is, and which category the entry gets, stay the model's decision |
| A run that only asks ends at the question, which is the whole message; nothing is recorded in a run that began by asking about it | `agent.py` (the model is not called again) and `tools.py` (`record_transaction` is refused after such a question) |
| It is shown that nheww is working on a message, and no longer once it answers; nothing is written for it | `engine.py`, `Conversa.working`, from when it decides to act (at once, when called) until the run ends; kept in memory only |
| Everyone sees every change, and who made it | `engine.py`: every entry touched is shown in the conversa, and any other change is a notice there, from the record of what the tools did, not from the model's reply |
| An entry is always shown as the ledger has it, never as the model tells it | The conversa holds a reference to the entry; the model writes a sentence and never the values |
| Without credits the queue stops and the conversa says so, once | `engine.py`, `scheduler.py` |
| When little is left of the credits, everyone is told while there is time to add more, once | `credits.py`, fixed text |

The database repeats some of them as constraints: everyone has a name, names are unique, an
item of the conversa that shows an entry names the entry, and a queued event must belong to a
known person.

## 2. From a message to a ledger entry

The path is fixed by the program: **conversa and queue → first step → one agent run on one thread
→ what came of it, for all.**

1. **Arrival.** `Store.receive` puts the message in the conversa, where everyone can see it from
   then on, and its event in the queue (`inbox`), in one transaction. The queue's order is the
   order of arrival. Each person has their own line in it: a person's events are worked oldest
   first, one at a time, while different people's lines are worked at the same time (see
   "Several people at once" below). A message carries a key its device gave it, so one that is
   sent twice (a lost connection) is taken once. A tapped option answers its question in that same
   transaction, or is refused there when somebody was first. Each stage an event passes
   (routed, read) is written down, so an event that was interrupted continues from where it was.
   An event that fails is marked `failed`, the person is told, and that person's line moves on.
2. **First step.** `router.py` decides whether nheww acts on the message at all, and flags it as a
   **new thread** or the **continuation** of one. Most messages end here: see "The first step" below.
3. **Perception.** Each attachment becomes text before the agent sees it:
   - **Photo or screenshot** → sent to `deepseek-flash` (vision) with instructions to
     transcribe the receipt into labelled lines: type, total, date, time zone if printed, who paid, who received,
     method, items. No separate OCR engine.
   - **Audio** → DeepSeek speech-to-text (up to 2 minutes). It comes before the first step, and its
     words take the place of the text of the message: see "Audio" below.
   - **PDF** → text extracted locally with `pypdf`, no model call, page by page and line by
     line, in the document's order. A scanned page, which has no text or only a footer, is drawn and read as a
     photo is, one call to the model each: see "Scanned pages" below.
   - **Any other document** → read into lines by a program of our own, no model call, each line with its place: text and
     Word documents ("Files of every kind" below), CSV ("Tables"), "Spreadsheets", and
     "XML and JSON". What a file is, its content decides. An extrato, in whatever format, opens a conferência instead: see "The conferência".

   A document too long for one run is worked through in parts before the message is answered: see
   "Long documents" below.

   The reading is stored next to the attachment, so every entry can be traced back to what the
   model saw. A file is known by its content, so one that is sent again is recognised.
4. **Agent run.** The model receives one system prompt and one context message built fresh from
   the database: the moment the message was written, the registered people and who is talking,
   the list of categories, the known counterparties with what their entries have been (see
   "Counterparties" below), remembered notes, the entries already made in this thread, the
   five latest entries of the ledger, the subjects this message may be a follow-up of (see
   "Follow-ups" below), what else was said in the conversa just before, whether the message calls
   nheww, and the thread's transcript. It then calls tools until
   it has an answer (at most `NHEWW_MAX_STEPS`, default 10), or leaves the message alone
   (`stay_quiet`). A run in which the model asks a
   question before recording or changing anything ends at that question: see "Asking before
   recording" below. While it lasts, the conversa is told that nheww is working
   (`Conversa.working`), and told that it is not before anything is written. It is also shown the
   pending entries (see "Pending entries").
5. **Delivery.** In this order: the text of the answer, as a reply to the message; every entry
   the run recorded, changed or restored; what became of a long document; one notice with whatever
   else the run changed; the files asked for; and the question, with its options (several only when a
   message told of several entries that cannot be recorded yet, one for each). An
   entry is shown whatever the model wrote: nothing reaches the ledger without people being
   shown it. The line of a new entry is its confirmation: unless they called nheww or answered
   it, the text is only a remark, and most of the time there is none.
   The model then writes "-", which is not shown. Asked for an empty reply, it always found
   something to say.

### The first step

Two people write to each other all day in the conversa, and nheww is in it. What it must not do
is not equally bad: a payment missed in silence is the worst, because nothing shows that it is
missing; then butting into a talk. So a doubt about money leads to a run, and a doubt about whether
nheww was spoken to leads to silence.

Decided in code, without a model:

| The message | What happens |
|---|---|
| Names nheww: "@nheww" anywhere, or its name set apart by punctuation ("nheww, quanto gastamos?") | It is *called*: it always answers |
| Replies to something nheww said | Called too. If that belongs to a thread that waits for an answer, it continues it, whoever writes; otherwise it is a new thread, with the quote |
| Replies to a lançamento | A run, which may stay quiet: "que caro" is for the other person, "foi no débito" is not |
| Has a file | A run |
| Has neither letters nor digits ("👍"), and no question is fresh | Nothing |
| A tapped option | Its question's thread |

For the rest, one small call (JSON mode, no thinking, no tools, 15 seconds) says what the message
is: `money`, `unsure`, `request`, `answer` or `talk`. Only `talk` is left alone. An `answer` comes
with the number of the thread it continues, or with 0 when it fits several and does not say which.
It is shown the question of a conferência too, as `C`, when the message can be about it (see "The conferência"), the threads it may continue, whoever they began with (of the pending entries, only the
ones a message like this can be about: see "Pending entries"), the last eight messages of the 12 hours before it was written (cut to 300 characters each) and the
new message whole. Texts reach it only through `quoted`, and it has no tool: the most a message
can talk it into is a run that was not needed, or silence about that same message.

- **An answer that cannot be read, or a provider that fails,** counts as "may be for nheww": a run
  follows, in the thread that waits if there is only one, and otherwise in a new one, which can ask. Missing credits hold the queue.
- **The run fails as well.** Then nobody knows whether the message was for nheww. If it has a
  number, or is the first since the model last answered, nheww says that it could not read it
  (`MSG_UNREAD`); the others pass, or it would interrupt every sentence for as long as the provider is
  down.
- **The run can still stay out.** `stay_quiet` ends it without a word. It is refused when nheww was
  called and after anything was done. The message then belongs to no thread, and a question that was
  open stays open.
- **What it stayed out of is still part of the conversa.** A run is shown the last eight messages
  that are in none of the threads it has, 500 characters each, with who wrote them, when, and what
  became of them (left alone, handled, still to be handled). That is what makes "foi 45" after "e o
  almoço, quanto deu?" a lunch.
- **It is no run.** Its tokens are in `inbox`, not in `runs`, and the daily limit does not count it.
- Messages are judged as of the moment they arrived, not the moment the queue got to them. What is about
  the message itself, such as what had been said before it, counts from when it was written: see "When
  a message was written".

When nheww cannot work, people go on writing to each other, and only what was meant for it is
answered about: without a key, whoever calls it is told so and the rest is left alone; without credits,
whoever calls it is told that the message is kept, and every message is read later, in order; over the daily limit
the first step goes on, and a message that needed a run is answered with `MSG_LIMIT`.

**Before the credits run out** (`credits.py`) the conversa says how much is left and where to add more,
when it is less than `NHEWW_LOW_CREDITS`, and everyone is notified.

- **What is read.** The provider's own account, by the scheduler, so no message waits for it: once a day, or an
  hour after the last reading if nheww was used since. After a start it counts as used. The time is kept before
  asking, so a restart or a failed attempt never makes it more than one an hour.
- **Once.** The database keeps whether the last reading was "low" or "enough" (`jobs`, never the amount),
  in one transaction with the warning. Only a reading that found enough lets a warning come again, so
  adding credits that stay below the limit does not.
- **None left is no warning.** The engine says that when a call is refused, and nothing is read while
  the queue is held.
- **Several currencies.** A DeepSeek account can have more than one. They cannot be added up, so the limit is a
  number in any of them: enough in one is enough, and the warning names each that has something left.
- **Whatever goes wrong** (no answer in 20 seconds, a refusal, an answer that is not as documented) is a line in
  the log with the kind of error alone, and another attempt an hour later.

### Exactly once

`POST /api/conversa` takes a message in and answers; the engine works on it afterwards
(`Engine.receive`), so nobody waits for nheww to see a message. Between its arrival and its end an
event may be interrupted anywhere:

- What an event came to (texts, entries shown, questions, the state of its thread) is written in
  one transaction with the end of the event. Before it nobody saw anything; after it nothing is left to do.
- Entries are saved as the model records them, before that. An event that begins with its thread
  already set was interrupted, and the entries of that thread that the conversa does not show are
  what it had recorded. The model is told, and each of them stands for one equal entry (kind, amount, day)
  that it records again. They are shown at the end, whatever the model does.
- Everything else that a message changes (what the casa keeps, a correction, a previsto, a memória) is written down in
  `changes_made` in the transaction of the change itself (`Toolbox._did`), with its line. When the event ends, however it does, also because
  the message was deleted, those lines go into the conversa and the rows away (`Engine._settle`). The run that follows a stop is told
  of them, and a call that would do one again is undone and told so (`Toolbox._refuse_made`): "100 a mais" would be 100 more than what
  is there by then. A field that a message has changed is not changed by it again, and a second new thing of a kind is sent back once,
  because it may be the same by another name.
- When nheww stops, no other event is begun, and the ones being worked on have 15 seconds.
- An event may be what ended nheww, and would do it again at every start. So each one is counted
  (`inbox.begun`) before the work on it starts. One that leaves nheww running takes that back: it ended, waits for
  credits or for another try, or was cut short by a restart that nheww was told of. After three times it is
  not begun again, and whoever sent it is told. At a start, what was interrupted goes first, one event
  at a time, so that the one that ends nheww does not use up the tries of the others.

A test stops the program at every statement of a message with two entries and a note, starts it
again, and finds the same conversa and the same ledger. Another does the same with a tap that
settles a pending entry, and `test_changed_once.py` with every kind of thing that is created or changed.

### The conversa

Everyone in the casa shares one chat with nheww and sees all of it. It is stored as one ordered
sequence of items, in the table `messages`, whoever wrote them and whatever they are:

| Kind | What it is |
|---|---|
| `text`, `media`, `file` | What someone wrote or sent, or nheww's answer or a stored file it shows. A `text` may have the button that merges two categories, or that removes something, for as long as that can be done |
| `entry` | A lançamento, with what was done to it ("registrado", "atualizado", "restaurado") and by whom; or with the button that excludes it ("a excluir", and "excluído" once somebody did) |
| `question` | A question of nheww's, with its options and, later, its answer. The first one about an entry that cannot be recorded yet is the line of that pending entry, and later of the lançamento |
| `notice` | Something nheww says that no model wrote: a subject forgotten, credits gone or back, the report of a long document, a note remembered, or a categoria, a cota, a meta, a fixo, a conta, a cartão or a relatório created or changed, with the button that opens its form. The line of what was put into a meta or taken out is one too (`savings.message_id`) |
| `button` | A tapped option, kept for the thread's transcript. The question shows the answer, so it is not an item of its own |

- **An item belongs to the conversa and to a person**: who wrote it, whom it answers, or who did
  what it shows. With nobody, it is for everyone (the credits). It may belong to a thread, and
  it may be a reply to another item.
- **A lançamento in the conversa is a reference, not a copy.** `Store.conversa` reads the entry
  from the ledger, so everywhere it was shown it is what it is now.
- **Changes are in the same sequence.** `id` is the place of an item and never changes.
  `changed` is the number of its latest change, taken from the same count: an entry corrected or
  excluded, a category renamed, a question answered or expired give every item that shows them
  the next numbers. `Store.conversa(after)` returns what is new or different since a number,
  which is what the live feed is made of (below).
- **Reactions and deleted messages** are changes of an item too (below), so every phone learns of them
  as of any other, also one that was offline.
- **Nobody is told apart.** Before, each change was announced in the chat of every other person.
  In one conversa the item is the announcement: it says who did what. A change that is not about
  an entry is one line each in one notice ("✅ Categoria Lanches renomeada para Padaria", "✅ Memória
  registrada: ..."). It is built from what the tools did, so it does not depend on
  what the model chose to write.

### The conversa on a device

**The live feed.** A device opens the conversa with the last 50 messages, or as many as it takes to
have everything unread, and the number of the latest change. Then it keeps
`GET /api/conversa/live?after=N` open, a stream of server-sent events (`web/conversa.py`). After
losing it, it asks again from the last number it has, so nothing is missed or repeated.

- One way only. What people write goes in requests of its own, which can be checked and repeated.
- Every number the sequence gives out wakes the open feeds, which then read what is new. There is no
  polling and no second record of what happened.
- An event with nothing new every 15 s keeps proxies from cutting a quiet connection. A device that hears
  nothing for 40 s gives the connection up, whatever the browser thinks of it; so does one that
  comes back to the screen after more than 25 s of silence. It tries again after 1 s, then 2, 4, 8
  and 15, and at once when the network or the person is back.
- Before each event the device is checked again. Disconnected in the app, its feed ends at once; by a
  password reset from the server's command, another process, within 15 s, and nothing is sent to it
  in between.
- A copy of the database can be restored under a device that has a newer conversa. It opens the conversa
  again when it is ahead of it (`at`), or when the feed's `restored`, the moment of the last restore,
  is not the one it knows: the restored conversa may have grown past the device meanwhile.
- The browser's `EventSource` is not used: it does not say why a connection was refused, and stops
  trying for good after an error from a proxy.

**Sending.** The device makes a key for each message, shows the message at once and keeps it in
its storage until the program has it. Messages go one at a time, in order, until each is
accepted; the key makes sending one again harmless. Its place is the one the program gives it, so
everyone sees one order. One the program will never accept goes back to the text field. With each one goes
when it was written, or when the recording of an audio stopped, and what the device's clock says now: see "When
a message was written". One that goes back to the text field is written when it is sent again.

**Tapping.** A tap is shown at once and kept in the device's storage (`taps`) until the program
takes it or says that it came too late, which is then said to the person. It needs no key: a question
is answered once, and the same tap again gets the same answer. It says when it was made, as a message does.

**Delivered and read.** Two places in the conversa for each person (`users.delivered`, `users.read`),
not a row for each message and device: the last item that reached one of their devices, and the last
that was on the screen of one.

- **They belong to the person and only go forward.** Read on the phone is read on the computer. A
  device that was offline for days, signed out or disconnected holds nothing back.
- **A device tells both places** (`POST /api/conversa/reached`, `web/src/reach.ts`) when it is further
  than the program says the person is. So nothing has to be queued: what was read without a
  connection is told when there is one. It keeps a copy of the last read place, for the next opening.
- **Read** is what the scroll finds on the screen: the page visible, the conversa open, nothing over
  it, and the end of the message in view. Older messages count as read with it, as in WhatsApp.
  Coming back to the app does not count what was missed until it is scrolled to.
- **The ticks** of one's own message are worked out from the places of the others (`Chat.tick`): one
  when the program has it, two when all of them have it, two in bold and in colour when all have read
  it. nheww does not count. Someone who never opened the conversa does not either, or they would hold
  back every tick; so with only one person in the casa a message stays at one tick.
- A tick has its state in words, and is in no live region: a screen reader says it with the message
  and not when it changes.

**"digitando…"** Whether a person is writing is in memory only (`News.does` in `store.py`), next to
whether nheww is at work, and is never told to the person's own devices. A device says only that its person
writes (`POST /api/conversa/doing`), and the request has no room for a word of it. It is believed for
6 s, so it ends by itself when they stop or lose the connection, and at once when the message comes.
"gravando áudio…" is another `Activity` in `models.py`, with its words in `web/src/doing.ts`.

**How often.** None of this is an item of the conversa or a change to one, and nheww never sees it.
Both ends are bounded:

| Who | What | At most |
|---|---|---|
| An open page | tells how far it is | once every 2 s, and once more as it leaves the screen |
| An open page | tells that its person writes | once every 4 s, and once more after each message sent |
| A live feed | repeats either | one event a second, with everything that changed; at once with a message |

So reading and writing without a pause is 45 requests a minute from one page. A page with nothing new
to tell asks nothing.

**Without a connection** the conversa shows the last 50 messages the device had, and says "Sem
conexão" where the names of the casa are otherwise. When the connection is back it is opened anew,
not continued, so there is never a hole between what was kept and what is new.

**The scroll** (`web/src/scroll.ts`) has one rule. At the end, new messages are followed; anywhere
else the first message on the screen stays where it is, whatever changes around it: a page of older
messages, a new one, the keyboard, a taller text field. What arrives while the page is hidden or
disconnected is not followed: the first unread message is marked and brought into view.

What stays is a message, never the day or the "Carregando…" above it: those remain first when older messages arrive under
them, and the page would stay at the top and ask for the next round, and the next. **One round comes
for each time the person scrolls** towards an end, from a screen and a half before it, or is brought near one (the first
unread message, a quoted one). Nothing else asks, except a page too short to scroll. A round that fails is not repeated until they
scroll again after a pause of 200 ms. At the very end nothing moves and the browser tells of no scroll, so the
wheel, the finger and the keys are listened to there.

**Replying.** A message is slid to the right, or its reply button pressed; the reply carries the
place of the original (`reply_to`) and nothing of its text.

- **A quote is read from the original**, as it is now. An item says which one it quotes (`quote`),
  and whatever brings items brings the originals that are not among them (`quoted`), however old.
  The device keeps those too, and the feed tells it when one changes. `web/src/quote.ts` is the one
  place that says how an item is quoted. An original the app cannot show yet is not quoted.
- **nheww's answers quote only when something came in between** the message and the answer
  (`interrupted` in `Store._items`). More of the same answer does not count. Items never move, so
  what was decided once stays true.
- **Going to an original that is far away** loads the 50 messages before and after it, in one
  request. The device then holds two stretches of the conversa: the newest messages, which the feed
  goes on adding to and the unread count is taken from, and the old ones on the screen. Scrolling
  down extends the old stretch until it meets the newest, and they become one.
- **The gestures** are told apart in one place, `web/src/gestures.ts`. Up and down belongs to the
  browser (`touch-action`), which takes the touch away when it scrolls. A touch is a slide only if it
  goes clearly sideways in its first 8 pixels, begins more than 30 pixels from the side of the
  screen (there the phone's "back" begins), did not rest first and no text is selected. At 56 pixels
  it replies. One that stays where it is for 450 ms holds, and opens the menu (below). Tried with simulated touches in Chromium, not on a phone.
- **With the keyboard**, only the last message's buttons (its menu, the face, the reply) are stops of
  the Tab key, or there would be three for each before the text field. The up and down arrows go from
  one message's to the next, and left and right from one button to the other. The line of a lançamento is
  a button itself, and always a stop.
- A message can be replied to once the program has it: until then it has no place.

**Calling somebody with "@"** (`web/src/calling.tsx`). An "@" at the beginning of a word shows nheww and the other people
over the text field, and what is typed after it narrows them. The name that is picked goes into the message as text: "@nheww"
calls nheww by the same rule as when it is typed (`_CALLED` in `router.py`), and a person's name does nothing
more than say it. The focus never leaves the field, so a phone's keyboard stays open; a screen reader follows the
chosen name with `aria-activedescendant`. On a computer Enter picks while the list is open. On a phone it breaks the line,
unless the arrows of a keyboard were used. The people come with every event of the live feed, so whoever joins the casa is there within
15 seconds, and the names are on the device without a connection.

**Bringing back what one sent** (`web/src/recalling.ts`), at a computer, where Enter sends. The up arrow in an empty field brings
the last message the person sent, and one further back at each press; the down arrow comes forward, until the field is
empty again. Sent, it is a new message.

- **Which ones.** The person's own that have words, from any aparelho, and what still waits here to be sent. Deleted ones are left
  out. Of a message with files only its words come, and of an audio the words that were heard.
- **Older ones** than the app has loaded are fetched 20 at a time (`GET /api/conversa/mine?before=N`), which gives each person
  only their own. The pages of the conversa would bring what everybody said in between, and all ten years of it
  to somebody who never wrote. They are in memory only, and the messages on the screen stay as they are. Without a
  connection it goes as far back as the aparelho has, and says why it stops.
- **Whose the arrows are.** With something in the field that the arrow did not bring, or that was changed since, they move the
  cursor. In a text that was brought they do so too, until the cursor is in its first line, or its last. These are the
  lines on the screen, where a long one is several: a field does not tell them, so its text is laid out once more, out of sight.
- **The list of names** has its arrows first. A text that was brought opens none until it is changed, or a name at its end
  would take the arrows and Enter.
- **What stays.** The reply that was chosen and the files that wait. What was brought is kept as the draft, as anything in the field is;
  after the page is loaded again it is a draft like any other.

**The tables in nheww's answers** (`web/src/tables.tsx`). The model writes light HTML, and the app gets
only text, with the lines that were in a `<pre>` (`blocks`). It aligns with spaces, badly, and the app's letters have
different widths anyway, so the app takes the figures at the end of each line for columns, however many
spaces come before them, and shows a real table: a screen reader reads each name with its amounts.

- Without a `<pre>`, two or more lines that end in a figure after a wide gap are a table too. People's own messages never
  are: they stay as typed.
- A block that is not made of such lines is shown as it was written, in letters of one width. All of it is
  text, never markup.
- Names wrap and figures do not. Where a row has no room for both, the figures go under the name, still
  in columns. The width is estimated from the characters, so that nothing is measured on the page.
- The model also lines up the digits after the currency sign ("R$   800,45"). Those spaces belong to the figure, which
  is shown with one; so do the ones between a minus and its amount.
- "R$ 300,00 de R$ 500,00", what was used of a cota, is one figure. It breaks after its "de", and only on a phone
  too narrow for it.
- Copying gives the text as nheww wrote it. A quote, a reminder and what a screen reader says of a new
  message have it on one line, with the rows set apart ("Mercado R$ 45,00; Casa R$ 20,00").

**Holding a message** (`web/src/menu.tsx`) opens a row of emojis and what can be done with it. With a mouse
or the keyboard reacting is apart, as in WhatsApp Web, and no arrow shows reactions:

| Beside the item, under the mouse | On | Opens |
|---|---|---|
| An arrow | A message | The menu below, without the emojis. So does the right mouse button, also on a lançamento |
| An arrow, which turns | A lançamento, a pending one, a line of the Painel | What is under the line. It is part of the button that the whole line is, so a screen reader meets one button, which says whether it is open. A lançamento has no button for the menu: it is replied to beside the line, and "Editar" is under it |
| A smiling face | Both | The emojis alone |

The room for them beside an amount is always kept where there is a mouse, so the amounts stay in their
column. On a lançamento the face and the reply are between the name and the amount, and in a small window over the edge of the row.
A touch screen shows only the arrow of a lançamento, at the end of the row, where it takes nothing from
the name and the amount.

| On | There is |
|---|---|
| A message, anyone's or nheww's | "Responder", "Copiar" if it has words, and "Apagar para todos" on one's own |
| A lançamento | "Responder", and "Editar" unless it is excluded (of a purchase in parcelas, all of it). Excluding stays in its details |
| A pending lançamento | "Responder" |
| A message not sent yet | "Copiar", and "Cancelar envio", which puts its words and pictures back in the text field; an audio is dropped. If it had arrived after all, it is deleted as soon as the phone learns of it |
| A deleted message | Nothing |

- iOS says nothing to a page when a finger holds, so the app times it. It would also select words and show
  a magnifier, which only `user-select: none` turns off, and a menu of its own for links and pictures
  (`-webkit-touch-callout`). Both are off on the messages, for fingers only. The menu shows the message
  again, and there its words can be selected and its links held as anywhere.
- The finger that held is still on the screen, over something else by then. Until 300 ms after it
  is lifted, nothing it presses counts.
- The field with the "+" takes any emoji from the phone's keyboard.

**Reactions** (`reactions.py`). One for each person and item; the same emoji again takes it back. The
server checks that it is a single emoji, however many code points it has, and nothing else. A reaction is
not an event of the queue: nothing that runs the model sees it, and it answers no question.

**Deleting a message** (`deletion.py`) is for everyone and for good. Its row stays, with who wrote it,
when, and its place, because how far people have read is counted in places; so does the key its
device gave it, so that it cannot be sent again. Everything it said goes in one transaction:

- its text, its reply, its reactions, its files, and what nheww read of them; the words of an audio;
- the event as it was received, and the answer to a question where it was copied to;
- in its subject, what the audit log has of arguments and results (which entry was changed stays), and
  what errors quote.

The conversa and the quotes say "Mensagem apagada". A phone that was offline gets the deleted item in the
place of its copy. The model no longer has the message in any context, and what replied to it says
that it answers a message that was deleted. nheww's own answers, its notes and the ledger stay as they are.

| When | Then |
|---|---|
| It became a lançamento, or a pending one | That stays, and the confirmation says so. A purchase in parcelas is one. A receipt a lançamento uses stays with it, seen only there, and is erased with it |
| nheww had not begun with it, or an audio waits for another try | It is never read |
| nheww is working on it | The work stops there. What was already recorded stays and is shown; otherwise it is as if nothing had been written |
| nheww asked something about it, and everything people wrote in that subject is deleted | The question closes, unless a pending lançamento waits for its answer |
| Its files | They go from the disk at once, unless another message has them |

What a new feature copies from a message has to be erased there too. Copies made before still have it
(section 5).

**The keyboard** of an Android phone makes the page smaller (`interactive-widget`). An iPhone lays it
over the page, so the conversa takes the size of what is left (`web/src/screen.ts`). That was tried
only with a simulated keyboard, not on an iPhone.

### Searching the conversa

`POST /api/conversa/search` finds what has all of the words, the newest first (`search.py`). It is not the
full list of the Painel, which has filters and a total and only lançamentos.

- **What is searched** is what the conversa shows: what people and nheww wrote, the words of an audio, the
  contraparte, description, categoria and amounts of a lançamento, a pending entry with its question, and of a
  file its name and what was read from it. The names nheww's reading of a picture gives to its lines ("PAID
  TO:") are left out, and so are the names of people, or "Ana" would find all that Ana wrote.
- **What was put into a meta** is found by the name of the meta, by its amount and by the message it was told in, as one
  result.
- **One result for one thing.** All the items that show a lançamento are one, and it stands for the message it came
  from and for its receipt; what only the message says finds the message. When the words are divided between
  them, the result is the lançamento, with the words of the message under it. A file is one result, with the
  line that has the most of the words.
- **How words match.** Small letters without accents, and from the beginning of a word, after anything but a letter or a
  digit. Signs are searched as they are. "1234,5", "1.234,5" and "1234.50" are ways of writing one amount. "86" is
  also the beginning of 860,00, as "pad" is of "padaria"; but the cents of an amount are the beginning of nothing.
- **In memory, and nowhere else.** The words are kept as they are compared, and read again when nheww starts. In the
  file they would be a second copy of everything that has to be erased for good, also in the backups. They are kept
  up to date by the sequence of the conversa: a search first reads the items whose `changed` is past the last it knows,
  which are all that were corrected, excluded, erased, deleted or renamed. What is read from a file, or erased from it,
  changes no item, so a trigger of the connection tells of it (`Database.files_read`).
- **What people look for** goes in the body of the request, is written nowhere, and no error repeats it. Neither nheww nor
  uvicorn nor Caddy wrote it in a log when a search worked, was refused, was too large, failed inside nheww, or found
  nheww stopped (tried with the real Caddyfile on 28 December 2026).
- **A round** is 30 results, and more only so that the files of one message stay together. The next one is asked for by
  the place of the last, so what is said meanwhile moves nothing. The answer has the count of all, and the words in every
  way they were looked for, for the app to mark them in the conversa.

**On the screen** (`finder.ts` has the state, `finding.tsx` the page). The magnifying glass in the header opens it, and is what closes it while it is open.

- **Two searches, two names.** This one is "Buscar na conversa", in the button, the heading and the field. The one of the
  Painel is "Buscar lançamentos". The word is the same, and what it looks in is always said.
- **Where it is.** It is a place like the others, over the conversa, which stays as it was.
- **Addresses.** "#/busca" is the list and "#/busca/123" a message reached from it. The words are in neither: they are
  in memory, and gone when the search closes or the page is loaded again. An app that has words in the search
  therefore waits to change to a new version (`inTheMiddle`).
- **While one types** it asks 200 ms after the last key. An answer to anything but the latest question is dropped, and
  the results that are there stay until the next ones come.
- **Rounds.** The next one is asked for when the end of the list is less than a screen away. One that fails says so and is asked for
  again with a button.
- **Going to a message and back.** It is a step of the history: "back" finds the list with its words, where it
  was, and the focus on the result. "Voltar para a busca" is above the
  conversa meanwhile. Escape goes one step back.
- **The words in the message** are marked by the browser over the text (CSS Custom Highlight API), by the same rule as on
  the server, for as long as the search is there. No kind of item knows of it. When the word is only in the details of a
  lançamento, such as its description, the line opens. A word inside a picture or a document is marked in the list only.
  A browser without this API still shows which message it is.

With two years of an invented casa (15,600 items, 1,000 of them files with 2.9 million characters) a search takes 3 to
30 ms on a Ryzen 5 5600GT that was busy with other work, and 70 ms with 34 words of one letter. Reading it all at
the start takes 0.6 s, in pieces that let everything else go on, and 7 MB of memory. With ten years: see "Ten years of
a casa" in section 5.

### The casa's clock in the app

Every day and hour people see is on the casa's clock (`NHEWW_TIMEZONE`), never on the device's. What
the server writes in words is on it already; this is about the app.

- **One place.** `web/src/clock.ts` holds the clock and makes days and hours out of moments; `periods.ts`
  names days, which are text ("2026-12-01") and never become moments: noon in Tokyo is still the day before
  in Manaus. Nothing else in `web/` formats a date or asks a `Date` for its day, and a test looks for
  whoever does (`tests/test_clock.py`).
- **How it gets there.** The answers of `/api/login` and `/api/me` say it (`LoggedIn`), so it is known before
  anything is shown. The device keeps it (`timezone` in `kept.ts`) for when it opens without internet. The
  login page shows no date and is told nothing: strangers do not learn where the casa is.
- **When the setting changes** nheww starts again, every app connects again, and the first event of the feed
  says the clock (`News`). Everything on the screen is then shown anew. The days of the ledger do not move.
- **A device whose clock is wrong does no harm.** While it is connected, "Hoje" and "Ontem" count from the day
  the program says (`chat.day`). The first event of each connection also says what time it is (`now` in
  `News`), and the device keeps how far its own clock is from that (`ahead` in `kept.ts`). Without a connection the
  day is what the program last said plus the time that has passed here since: it turns at the casa's midnight, with
  the page left open and when the app is opened without internet. A message that waits to be sent has its hour
  by it too. Only the first event counts, because a later one may have waited while the phone slept. A device
  whose clock is put right while it has no connection is wrong by as much until it connects.

### Pictures and documents

**On the device** (`web/src/picture.ts`, `attach.tsx`, `camera.tsx`).

- A picture is drawn again on a canvas: at most 5 million points, upright, as a JPEG. Nothing the phone
  noted in the file survives that. A photo of 12 million points becomes about 1 MB. The limit is on the points
  and not on the longer side, so a long receipt stays as wide as it can.
- **The clip asks for nothing** (no `accept`), so every file can be chosen on every device. The camera button asks for
  pictures only.
- HEIC opens only in Safari. With no `accept`, an iPhone may give a picture as the HEIC it is: Safari draws it on the canvas
  like any other, and where it does not (before Safari 17) it goes as on Android: as it is, with Exif and XMP emptied on
  the device, and the program opens it. The camera button asks an iPhone for JPEG and PNG, and it then gives JPEG.
- **Why the clip does not ask an iPhone for JPEG "and everything else".** Read in WebKit's source in December 2026
  ([`WebPageProxy.cpp`](https://github.com/WebKit/WebKit/blob/main/Source/WebKit/UIProcess/WebPageProxy.cpp),
  [`ImageUtilitiesCG.cpp`](https://github.com/WebKit/WebKit/blob/main/Source/WebCore/platform/graphics/cg/ImageUtilitiesCG.cpp)):
  with a list that has `image/jpeg`, it turns whatever is not on the list, by the ending of its name, and the system can
  open as a picture, into a JPEG. That is what does it for HEIC. It would do the same to a picture with several pages, and
  probably to a PDF whose name has another ending, and nobody would notice the pages that were lost. Not tried on a real iPhone.
- What the device cannot draw as a picture goes as it is, whatever it is. Only the size is looked at there; the
  program says what it is. A picture in TIFF goes as it is too, because it can have several pages.
- A phone takes pictures with its own camera app (`capture`), which takes better ones than a page can. A
  computer has none, so there the page shows the camera. Android does not tell the page that the
  camera was refused, only that no picture came. If the page never left the screen, the camera app
  never opened, and the app says how to allow it.
- What was chosen is only in memory. Sent, it is in the device's storage until the program has it.
- An installed app on an iPhone would show a downloaded file in its own place with no way back
  ([WebKit 290847](https://bugs.webkit.org/show_bug.cgi?id=290847)), so there the document goes to the
  system's share sheet.

**On the way.** Each file is sent by itself (`POST /api/files`), as its bytes, and gets a name; then
the message is sent with the names, its caption and its key. So the message appears whole, a dropped
connection repeats one file at most, and one that arrived is not sent again, also after the app was
closed. The same bytes have the same name, so repeating adds nothing.

A browser has 6 connections for nheww, one of them the live feed's. So a page sends one file at a time,
asks only for the pictures near what is on the screen, some 30 KB each, and asks the browser to let
everything else go before them.

**On the server** (`files.py`).

- A file is in the folder `files` next to the database, called by the SHA-256 of its content. It is
  written under another name and gets its own once it is complete and on the disk. Its row in `files`
  comes first, so a stop in the middle leaves a `.part`, removed at the next start, or a file no
  message has. A file on the disk that the database does not know is never
  touched. A restore (section 5) leaves none.
- `KeptFiles.names` lists them, for the copies (section 5), and `KeptFiles.tidy` is the one place that erases
  them: a file goes when no attachment has it, or only ones that were erased with their entry or whose 6 months are over, and a day
  has passed since it last arrived (its message may be on the way). The database says which those are, so
  nothing has to be remembered: `tidy` runs at every start, when the scheduler erases an entry, when a
  message is deleted (its files do not wait for the day), and on the first upload of a day.
- **They are kept for 6 months** (#65, `keeping.py`), and the rest of the casa's data has no limit; README, "What is kept, and
  for how long", has the rules. The last day is the same day of the month 6 months later, or the last of a shorter
  month, in the casa's time zone. A file has the day of the last message that has it (`attachments.sent_at`), and not of its last
  upload: deleting that message gives the others their own day back.
  - First one transaction marks what is due (`attachments.expired_at`), and from then on nobody can open it and every
    device is told; then the bytes go, small picture first, and last the row in `files`. A stop anywhere leaves that for the next `tidy`,
    and the scheduler wakes at the midnight after a last day.
  - What is not certain keeps a file. One that an event in the queue has yet to read waits, and is looked at every hour. One without
    a day stays. `sent_at` is never before what was sent earlier, so a server that ran for a while with a clock that was behind did not
    receive files that are old already. A clock that is ahead cannot be told from time that passed.
  - Where a file was, the app says which of three ways it went: `erased` (with its entry), `expired` (its 6 months) or neither
    (lost in a restore). The first that happened counts. The same file sent again takes `expired_at` away everywhere.
  - What was read of it stays. The search says that the file is gone, of a lançamento too when the words found are its receipt's;
    `send_receipt` refuses with the reason, and the context says so next to the text.
- Next to each picture is one of 520 points across, some 30 KB, which is what the conversa shows.
- **The same receipt** is recognised by its content, or by the hash of the file the device made it from:
  two browsers reduce the same picture to different bytes. A second photo of the same paper is
  another file; there the check for repeated entries is what notices.

**For the model.** DeepSeek scales every picture down to about the points of 1300 × 1300
([its guide](https://api-docs.deepseek.com/guides/vision.md)), which would leave a long receipt too
small to read. So a picture with more is cut from top to bottom into pieces within that, each with
the last 100 points of the one before, all in the same question (`apart.pieces`).

### Scanned pages

A scanner or a scanning app makes PDFs whose pages are pictures. Such a page has no text to take out,
so it is drawn and the model reads it (`_read_pdf` in `perception.py`). **Only scanned pages are
drawn:** the text of the others is exact and costs nothing. What was read of each takes its place among them,
so from there on, the limits, the parts of a long document and its lines are the same for all.

- **A page is a scan** when it has no text, or when pictures cover at least half of it and its text is at most
  300 letters: the footer of a scanning app, a page number, a watermark, the line of an electronic signature. A
  page to which the app gave a whole layer of recognised text has more, and is read from it. A receipt with a logo
  is not half covered. One with a picture behind all of it is drawn too, which costs a call and loses
  nothing: **the lines of its own text that the reading lacks stay**, under a line that says where they are from
  (`perception.LAYER`). The reading has a line when all its words are in one line there; equal
  lines are counted, because they may be as many purchases. When such a page cannot be read, or is past the tenth, its
  text is used and the page is named all the same. An empty page with a footer costs no call.
- **Drawing** is done by `pypdfium2` (PDFium, the one in Chrome) in the separate process, one process for
  each page (`apart.pdf_page`). A page gets the 5 million points a photo is kept with, and is cut into
  pieces like one. A long, narrow one gets more, up to 20 million, so that it is at least 700 points wide:
  a till receipt of 8 cm × 1.6 m stays readable. A page of A4 scanned at 300 dpi takes some 0.1 s and
  85 MB. A page larger than 5 m is refused, and one with a picture
  that does not fit in the memory is a page that was not read.
- **Empty pages** are recognised there, without the model: nowhere are 24 points close together that stand
  out from the paper around them, which leaves aside its shade, a shadow and dust, and still sees a single
  printed digit. When in doubt the model is asked, and may answer that the page is empty. A picture that cannot
  be opened also leaves a page empty, so on such a page they are opened one by one, and it is then one
  that was not read.
- **The reader is the photo's**, with the same instructions, so it finds the day, the hour and the zone of a
  receipt. They end with a few lines more for a page: its format holds one receipt, and a
  statement is written line by line instead. An answer that reaches its longest (8,000 tokens) is not a
  reading, because its last lines would be missing without anyone knowing.
- **At most 10 pages** are read like this in one file, not counting empty ones. The reply names the
  others, and those that could not be read. After two in a row that the model did not answer, or two that ended
  the process, the rest is not tried.
- **Paid for once.** Each page is written down when it is read (`pages_read`), and is not asked for again when
  the message waited for credits or nheww was restarted. The rows go when all the files of the message are read,
  when it fails and when it is deleted.
- **Tried with the real model on 29 December 2026**, on invented scans: statements of 44 lines, of 74 and a second
  page of 30, with all 148 lines right and in order; a receipt with its day and hour; one of 90 items, whole.
  (The pages with a footer came after that.)

### Audio

An audio is a way to write. What was said becomes the text of the message (`messages.text`), and the
sound is erased. So everything that works with written words works with it: quoting, answering, the
first step, notifications, the thread the model reads (which says "in an audio", because names and
figures may have been misheard).

**On the device** (`web/src/recorder.ts`, `wav.ts`, `samples.ts`, `audio.tsx`).

- **One format.** `MediaRecorder` gives a different one in each browser, so the page takes the samples
  themselves from an `AudioWorklet` and writes the file: WAV, 16-bit, mono, 16,000 samples a second. That is
  32 KB a second, 3.8 MB at most. Firefox does not take a microphone at another rate than its own, so
  the page changes the rate itself, with a filter: without one, what is too high for the new rate would
  come back as noise in the voice.
- **Holding** records and letting go sends; 90 pixels to the side cancels, 70 up goes on without the
  finger. **A tap, a key or a screen reader** starts without holding, and then the same button
  sends and another cancels, as Escape does. It is one element all the while, because a finger that is lifted presses
  whatever is under it by then.
- **The microphone is asked for at the first touch of the button**, and its light goes off at the end of each
  recording. An iPhone asks often, also in an installed app. A finger lifted to answer has said
  nothing yet: nothing is recorded, and the app says that now it can. The same text shows if Chrome does not let
  sound start while a finger is down for the first time on the page.
- **It stops by itself** at two minutes, after a warning in the last 15 seconds; and when the page is
  hidden, the screen locks, a call or another app takes the microphone, the Painel covers the conversa on a phone, or
  nothing comes for 3 seconds. iPhones silence a hidden page and others do not; here it is the
  same everywhere. What was recorded then waits for the person to send it or not. The screen is asked to stay lit
  meanwhile. Until it is sent it is only in memory: if the phone ends the app, it is lost.
- Less than half a second is a slip, and total silence a microphone that is off: neither is sent.
- Sent, it waits like any message and survives the app being closed. It goes alone in its message.

**On the server** (`audio.py`, `files.py`). The 44 bytes of the header have to be exactly the ones the
device writes, with the length the file has; from that length come the seconds. Anything else
is refused, whatever it is called. It cannot be opened again from the conversa.

**Its words** (`Engine._hear`). `attachments.heard` says what became of it:

| `heard` | The message shows | |
|---|---|---|
| nothing yet | "Áudio, 0:12" and "Transcrevendo…" | |
| `later` | "Ainda não deu para transcrever. Vou tentar de novo." | The service failed, or the credits ran out |
| `heard` | The words, after a small microphone | The audio is erased |
| `nothing` | "Não deu para entender este áudio." | Erased; nheww asks for another one, and the model is not called |
| `failed` | "Não deu para transcrever este áudio." | Erased; the same |

- **Three tries**: at once, after 1 minute and after 15 more (`AUDIO_PAUSES`). `inbox.not_before` holds the
  next one, so it survives a restart, and the person's later messages do not wait for it. An audio the service
  refuses (400, 413) is not tried again. Without credits it waits with the queue, and that is not a try.
- **Erased** means when its words are written, or it is given up: in the same moment the file stops being wanted,
  and `KeptFiles.tidy` does not give it the day other files have. A message sent again
  after that, because the answer was lost, is known by its key and does not need the file.
- **No copy has the audio** (`Store.files`), here or on Google Drive, or it would outlive its words there. An
  audio that still waited when a copy was made cannot be transcribed after a restore on another server; nheww
  then asks for it again.

### The Painel

What came in, what went out and what is left in a period, and the spending by month, category, person
and payment method.

**One calculation** (`money.py`). The Painel, the line at the top of the conversa and nheww's answers
(the tool `get_figures`) all ask `Money`, so they cannot differ. Its interface is small: `figures` of a
period, the `months` in it, and the entries `behind` a figure. What counts as spending and as income is
written once, next to the ledger in `db.py` (`COUNTS`, `SPENT`, `RECEIVED`): only confirmed
entries, so pending ones are in no figure until they are recorded, on the day they were told; and
transfers are neither. An estorno is spending taken back (see "Estornos"). The model's own queries get the
same rule as two columns, `spent` and `received`.

- **Periods** (`Period`) are days of the casa, never moments, whatever the device's time zone: a month,
  a week (Sunday to Saturday), a year, or from one day to another. A device only names the days it is
  told. "Today" comes from the program too.
- **The categorias are added up apart.** A lançamento may have several, and its whole amount counts in each
  (`docs/adr/0001-whole-amount-in-each-categoria.md`). So the totals, the people and the methods are added up without looking at
  them, each lançamento once, and a second query adds up each categoria. What is behind a figure, a cota or a search asks of
  each lançamento whether it has a categoria (`filing.has`), and joins nothing that could give it twice. When something in the bars
  is in more than one (`Figures.several`; in a period to come a previsto counts too), the Painel says that they can add up to more than the total.
- **Money is whole cents** until it is written as text ("1.234,56"). The device adds nothing up, and
  the lengths of bars and columns are the only numbers it gets.
- **Behind a figure** are the entries that add up to it: total, count and list come from one request.
  It lists the latest 100 and more on demand; the total is always of all of them.
- **An entry in a list** opens as in the conversa, with the same line, details, form and exclusion. The list
  and its total follow what is done. One that is excluded after it was opened there stays in its place,
  crossed out and not counted, until the person leaves the list, so that it can be undone at once
  (`Panel.lines`); one corrected into another category or period goes. The form is part of neither
  place (`app.tsx`): it follows what both hear of the entry.
- **A parcela counts in its month**, from the first day of it, whichever day it falls on. The same
  holds for anything recorded with a day of this month that did not come yet. A month that did not
  begin shows what is recorded for it: with a calendar for its drawing, "já comprometidos", never as spent. A period that began and
  goes on into later months (a year, a week, two dates) counts up to the end of this month, and
  says apart what is still to come ("Próximos meses", `Figures.coming`), with a list of its own: so the
  spending of a year is never more than was spent. In the model's `ledger` the same rule is the
  column `coming`: `spent` and `received` are 0 after this month.
- **What is expected** is added to all this in one other place (`ahead.py`, see "The coming months").
- **A month that is not over** says "Saiu até hoje, 5 de dezembro" and "Sobra até agora", and is compared with nothing.
  For a comparison in words, nheww is told to take the same days of the other month.

**Live.** The live feed says two more things: `ledger`, a number that grows with every change that can
move a figure (triggers on the connection, `Database._watch_ledger`, so no way of writing is
forgotten), and `today`. A device asks again for what it is showing when either has moved past what it
has, one request at a time and at most once a second, so a long document being recorded does not become a
request per line. What a device has is kept in `web/src/painel.ts`, which lives as long as the conversa.

**The full list** (`web/src/search.tsx`, `Money.search`) is the list behind a figure, of everything that is
confirmed, with words to look for and five filters that combine: period, category, person, method and kind.

- **Words** are looked for in `transactions.search`: description, counterparty and notes, in small letters and
  without accents. What was typed is made the same way, and each word has to be somewhere in it, as part of a
  word too. It is compared with `instr`, as a parameter, so `%` and `_` are characters like any
  other. No index: with 37,000 entries words take some 20 ms, and asking for nothing, which sorts them all, 50 ms.
- **The total is of all that was found**, however many are shown, and never one number: what went out, what
  came in and transfers are apart, and so is what is after this month ("A vencer", "A receber").
- **A purchase in parcelas is a row a month** here too, since each month is what counts: the ones up to this month
  first, and the others under "Próximos meses", the nearest first. The total says how much of it is to come.
- **Pending entries** are in no total. When one of them could be what is looked for (`Money.may_be`), the list says
  that it is missing, with a link to its line.
- **Of two categorias, what has both** (#95). Each is in the address once more, `categoria=3&categoria=7`, and in the request
  as a list. The page offers a second one after a first ("E também"); an address may have more, and each is shown.
- **What is looked for is in the address**, `#/painel/tudo/lancamentos?texto=…&categoria=3`, so "back", a reload
  and a link find it again. A browser never sends what is after the "#"; the program is asked with a POST, whose
  body no log has. Changing a filter replaces the address, so "back" leaves the list.

**"Baixar"** (`web/src/download.tsx`, `downloading.py`, `download_file.py`) gives all that the list finds as a file, however many are on
the screen: XLSX, which is what most people want, CSV or JSON. `POST /api/painel/download` takes what the list's own request takes, read by
the same function, and the condition is the same too (`Money.where`), so the file, the list and its totals cannot differ, and a new filter is in all of them.

- **One lançamento a row**, by day from the first to the last. Pending entries and previstos are not in it. "Valor" is never negative. **"Efeito no
  saldo"** is by the rule of every figure (`db.py`), so its sum is what is left; it has the months to come too when the period does, as the list has.
- **XLSX** has real days, hours and numbers. It is written by hand, some 100 lines, because a library would be one more to keep safe, and the sheets that
  people send are read without one too. The texts are in a part of their own, as Excel puts them: in the cells, some previews are known not to show them.
- **CSV** is for an Excel in Portuguese: UTF-8 with the mark at the start, semicolons, a comma for the cents, days as 07/03/2026. A parcela is "2 de 10",
  because "2/10" would become a day. **JSON** has each amount in cents and as text, and the categorias as a list.
- **A text is never a formula**, whoever wrote it: a shop's name may come from an extrato. In an XLSX the cell says that it is a text, also after somebody edits it
  (`quotePrefix`). In a CSV nothing can say so, so one that begins with `=`, `+`, `-`, `@`, a tab or a line break, also after spaces, gets an apostrophe before it.
- **It is made in a process of its own**, which takes its turn with those that open files (`run_apart`), reads the database in one transaction and
  writes one row at a time. nheww waits for it and holds only the compressed file, until it is sent. Nothing is kept. "Ten years of a casa" has the figures.
- **The device** gets it as the answer to that request and saves it. The installed app on an iPhone gives it to the system's share sheet, as it does a document.
  A sheet opens only soon after a touch: when the file took longer, the app keeps it and asks for another ("Abrir ou salvar").
- **An address can ask for it**: `baixar=xlsx` beside the filters of the list opens "Baixar" over it with all of it chosen, also after a login. It holds nothing of a
  lançamento, does not expire, and the file has what the ledger has when somebody presses the button. A press is needed because an iPhone wants one.
- **nheww gives such a link in the conversa** (`offer_download`). The model says only the period, the filters and the format, by their names. The program
  counts what they find, writes what is in the file ("São 12 gastos de março de 2026, em planilha (XLSX).", and under it the filters) and keeps what was asked
  for in `downloads`; the app makes the address (`placeToDownload` in `search.tsx`). So the words and the link are right whatever the model writes, and it mostly
  writes nothing. A reply of its own with an address, or one that speaks of a link that is not there, is sent back to it once, and then left out (`agent.py`): a name in the ledger may hold an address.
  The same goes for one that puts the link above it, where it is not. Without a period it is the month in which the message was written, also when the model asks for all of time and nobody did (`Words.ever`). With nothing found there is no link; the model is told whether another period has some.
  When a categoria is merged, the links that had it lead to the other. One that was removed is said to be gone, by the list.

**Where one is** is the address: `#/painel`, `#/painel/2026-03`, `#/painel/2026-03/spending`, and
`#/painel/meta/3` for one meta. `#/cotas`, `#/metas`, `#/fixos`, `#/categorias` and `#/contas` are the places of the menu that the Painel leads to as well; from it the lists of
categorias and of fixos are at `#/painel/2026-03/categorias` and `fixos`, with a way back, and are the same in every period
(`web/src/place.ts`). Choosing another period replaces the address, so "back" leaves the Painel however
many were seen; opening a list is a step, and "back" returns to the figure that opened it. The Painel covers the
conversa at every width. The conversa stays as it was, out of reach, and what arrives meanwhile counts as unread.

**In this order:** the period with an arrow to the one before and the one after (a month, a week or a year; two dates have
none), what went out in the largest figures with what came in and what is left, adding and looking for, the cotas with what is left of
each first, the fixos still to come, the faturas of the cartões, the metas, the months, then the spending by categoria, person and method.

**The charts** are plain HTML. The months are columns: filled in grey when they began, in the colour of the charts for the one shown, whose name is
also in bold, and only an edge for those to come, so no difference is one of colour alone. The figure over a column has no
cents, and from 100,000 on it is in thousands ("124 mil"); the button that the column is says all of it, with the month. The
arrow keys go along them, and the Tab key stops once. The bars of the categorias have their tints and are on one scale, that of the largest;
the bar of a cota is on its own, which ends at the limit.
Amounts are written beside every bar. Dates are in words, and less than nothing is "Faltou", not a sign. A spending below zero, with
more back in estornos than was spent, is "Voltou 120,00": a categoria, a person or a method like that has no bar,
and a month has no column but a small mark below the line, which is not to scale. The API gives such an amount
with its sign ("-120,00"), and the app puts the word (`cameBack`, `positive`).

### The app on a device

The app installs on the Home Screen (`web/manifest.json`; the icons come from `assets/logo` with
`make icons`) and opens without internet. Three pieces do it.

**The service worker** (`web/worker/sw.ts`, served as `/sw.js`) keeps the files the app is made of:
the page and what it asks for, all of one version. It answers for `/` and `/assets/` and leaves every
other request alone, so no answer of `/api/` is kept by it or comes from it. Those also carry
`no-store`. The one other thing it takes is what another app shares ("Sharing from another app",
below).

**How one version replaces another.** The files' names carry their content's hash, and `/sw.js`
carries a hash of them all and of the headers the program sends with the page (`web/app.py`), so
any change makes it a different file. The browser asks the server for it, never the service worker
nor its cache, each time the app opens. The app also asks when it comes back to the screen and when
the live feed is made again, which is what a deploy looks like from a phone. Then:

1. The new service worker fetches its files. If one is missing, or the page is already of yet another
   version, it gives up, removes what it had fetched, and the old version stays, whole. The browser
   tries again the next time.
2. With everything there it takes over at once. It asks no permission of the open page, which may be
   the very thing that is broken. **The next opening shows the new version, whatever the old page does.**
   The files of the version before stay one round longer, for a page that was still loading.
3. A page that is open goes on as it is. It reloads by itself (`web/src/update.ts`) if nobody has
   touched it since it opened, or when it leaves the screen, and never with text in a field. So a page
   that is always on the screen and in use stays on the old version until it is hidden or closed.

So for a while an app of before talks with a server of now, and must lose nothing by it. Of a lançamento or a fixo it knows one
categoria (#93): it gets the names of all in one text (`category`, beside the list `categories`), and that text sent back leaves them as they are.
Another name would take the place of all of them, so of what has several it is refused, and the person is told to close nheww and open
it again (`web/filed.py`).

Going back to an earlier version is the same path: it is only another file. An older app also opens
storage that a newer one changed, as long as changes to it only add (`VERSION` in `kept.ts`).

**When nheww began again** on an empty database (#73), nothing on the phones belonged to it any more. The app of
since then empties storage of before (`FIRST` in `kept.ts`) the first time it opens it, also without internet: the old
conversa is not shown, and what waited to be sent does not go into the new one. The device's cookie opens nothing, so it goes to the
login, as a disconnected device does.

**When something goes wrong.**

- *The app is broken, or shows nothing.* Deploy a version that works, or the previous one. The phones
  take it when the app is opened, and show it at the latest the opening after, with nobody clearing
  anything.
- *The service worker itself is broken.* The same, because the browser fetches `/sw.js` around it. If
  the cause is not known, set `WORKER` in `web/build.mjs` to `"none"` and deploy: `worker/none.ts` does
  nothing but remove the files the others kept. The app then comes from the server at every opening,
  and does not open without internet. Put `"sw"` back to have that again.
- *Never remove `/sw.js`.* A phone that finds it missing (404, or the guard's 401) keeps the old
  service worker, and the old app, for good.

**What is stored** (`web/src/kept.ts`) is in one database of the browser (IndexedDB): the last 50
messages, those not sent and the answers tapped meanwhile, the one being written with its files, how far the person
has read, and the last Painel that was seen, which without a connection is shown with the time it is
from (`PAINEL` goes up when its shape changes, and an older one is then left aside; messages of before are given the shape of now as they are read, `withCategories`). It holds files as they are, which
localStorage does not. Pictures and documents that
wait, and audio, go with their message in `Waiting`. The installed app asks the browser not to throw it away when the device is full.

- **It belongs to one login, and goes with it.** Logging out, being disconnected and a password reset
  end in the same place, the first 401 or the button "Sair da conta": `forget` empties every store, also those
  a later version made. Every write checks, in the same transaction, that the login it belongs to is
  still there, so another tab, or a message arriving late, puts nothing back.
- **Someone else's is never shown.** When a person logs in and the storage is another one's, it is
  emptied before anything is read.
- **The program is asked first.** At opening the app asks who is logged in, and only without an answer
  (no connection, an error, 4 seconds) does it show what it kept. A disconnected device that has a
  connection shows nothing. One without it shows what it kept until it gets one: nothing can reach it
  before that.
- "Sair da conta" is at the top of "Sua conta", beside who is logged in, and is the only way to log out: the
  list of devices only disconnects the others. It always asks first, because coming back needs the password, and
  says how many messages not sent would be lost. Logging out needs a connection: without one the device would
  stay valid on the server. So the question stays open and says why it did not work, and nothing is erased.
- It is as protected as the phone is: the browser does not encrypt it on its own.

**Light and dark** (`web/src/theme.ts`). The app is light or dark as the device is, until somebody chooses one of the two in the
rail, under "Mais" on a phone or in their account. The choice is kept in localStorage: it belongs to the device and not to a login, stays after logging out, and can
be read at once, which IndexedDB cannot. A small script of its own (`early.ts`), which the page asks for before the style
sheet, writes it into the page (`data-theme`) before anything is drawn. It also asks who is logged in, before the app has arrived (section 5, "The first opening on a slow phone"). It is a file because the content policy
allows nothing inline, and no module because browsers do not wait for those; the service worker keeps it with the
rest. The style sheet has each colour once and never asks the device, so there is one answer for the page, for what the browser draws
(`color-scheme`) and for the system's bar (`theme-color`). "Aparência", in the account, says which is in
use and goes back to following the device. An open picture and the camera are dark in all of them.

**Installing.** Chromium tells the page when it can be installed, and the app offers it, once, above
the messages. An iPhone tells nothing, so in Safari, and only there and while it is not installed, the
app explains the steps. "Agora não" puts it away, and it stays under the person's name. The installed
app on an iPhone does not share Safari's storage: the person logs in again.

The instructions for people are a page of their own, `docs/INSTALAR.md`, in Portuguese: who needs them has
never seen a README. They and the app use the same names, those of the
[iPhone's guide](https://support.apple.com/pt-br/guide/iphone/iphea86e5236/ios) and of
[Chrome's help](https://support.google.com/chrome/answer/9658361?hl=pt-BR&co=GENIE.Platform%3DAndroid), as read in
December 2026. Safari's layout decides where "Compartilhar" is: in the bar, or behind ••• in iOS 26 and
behind "Menu da Página" in iOS 27. When a new version of either system renames something, both change;
a test compares the steps for the iPhone.

**In dev mode** there is no service worker, so a reload shows what `make web` just built. Turning
notifications on asks for one that does nothing else (`/sw.js?dev`): it keeps no file.

### Sharing from another app

On Android the installed app is in the Share menu of the others (`share_target` in
`web/manifest.json`), for text and every kind of file. An iPhone does not offer this to web apps
([WebKit bug 194593](https://bugs.webkit.org/show_bug.cgi?id=194593)): there it is an atalho (next section).

**The way in.** Chrome opens the app with a form, `POST /compartilhar`. The service worker takes it
(`web/worker/sw.ts`), keeps it in the store `shared` of `kept.ts` and leads to `#/compartilhado`. The
app moves it to the message being written: files go the way of attached ones, with the same limits and
questions, and text goes after what is written. "Veio de outro app. Confira antes de enviar." says so.
**Nothing is sent until the person sends it.**

- **Sharing adds, and never replaces.** Chrome opens the app anew, over the page that was there. So
  what is being written is all on the device: the text, the reply, the files (`chosen`), and those
  still being made ready (`raw`), and an audio that stopped and was not sent. What was shared first is part of that, and somebody who shares two
  receipts wants both; one too many is taken out with a tap. The same file twice is one.
- **Whose it is.** Shared while somebody was logged in, it is only for them, also if they find out at
  that moment that the device was disconnected. Shared while nobody was, it is for who logs in on the
  page the sharing opened, within an hour. Anything else is erased unseen. "Sair da conta" erases it too.
- **Another site can send the same form**, and a service worker is told nothing that tells the two
  apart. So the way in can do nothing but put something in front of the person, marked as
  coming from outside. It opens no page inside another site's.
- **When it reaches the server** (`web/share.py`), because the phone has no service worker yet,
  the program reads it, keeps and logs nothing, and leads to the same page. That
  finds nothing and asks the person to share again, which then works. It has to read it all: Chrome
  shows a redirect only after everything was sent. This is the only address that takes a POST from
  outside the app and without a code, and it changes nothing. Without a device's cookie the proxy stops at 4 KB and says
  the same in plain words, since Chrome does show a refusal that comes early.

**What Chrome does**, read in its source and documentation in December 2026
([documentation](https://developer.chrome.com/docs/capabilities/web-apis/web-share-target),
[`WebApkShareTargetUtil.java`](https://github.com/chromium/chromium/blob/main/chrome/android/java/src/org/chromium/chrome/browser/webapps/WebApkShareTargetUtil.java)):

- Files need `POST` and `multipart/form-data`. A file whose type is not in `accept` is left out in
  silence, so a form can arrive empty. `accept` is `*/*`, which the manifest's parser allows
  ([`manifest_parser.cc`](https://github.com/chromium/chromium/blob/main/third_party/blink/renderer/modules/manifest/manifest_parser.cc))
  and which takes every type
  ([`MimeTypeFilter.java`](https://github.com/chromium/chromium/blob/main/net/android/java/src/org/chromium/net/MimeTypeFilter.java)).
  Only a file of which the other app tells no type or no name is still left out. Text that is shared as text goes on arriving in
  `text`; a text file, which came there before, is a file now.
- `url` is always empty on Android: a link comes in `text`. The title is used only when there is
  nothing else, because apps put there what the text or the file says already.
- No limit on size was found there. The app has its own.
- **An app that is installed already learns of a new manifest late**: Chrome looks at most once a day,
  when the app is opened, and changes the installed app when it is closed and the phone is charging on
  an unmetered network ([web.dev](https://web.dev/articles/manifest-updates)). Installing it again does it at once.

### The atalho of an iPhone

A shortcut of Apple's app, Atalhos, can be in the share list, take files and send them to a server. Each person builds
one by hand, with the steps in "Sua conta" and in docs/INSTALAR.md, and puts in it a code that nheww made. A shortcut
that is shared by link takes the code along, so there is no ready one to pass on. A real app would need Apple's paid
account and would have to do again what the web app does; this way in would serve one too.

**The way in** is `POST /atalho` (`web/atalho.py`), with the code in `Authorization`, "Bearer" or not. It is never in the
address, and Caddy leaves that header out of what it logs. `web/guard.py` looks the code up before anything of the file is read.
What comes in is one message for each file, by the way of any other (`KeptFiles.receive`, `Engine.receive`), with
the hash of the file as it came, by which the same receipt is recognised. So everything that is done with a message
is done with it too. `messages.atalho` says that it came this way, for whoever wants to know.

- **What is sent**: a form with the field `texto` and, in any other field, the file (the steps call it `arquivo`). The text can be
  empty or missing, the file without a name, and `Texto` with a capital, as the iPhone's keyboard writes it. `web/form.py` reads the
  form as it arrives: Starlette would put the file in `/tmp`, which is 64 MB of memory in production.
- **The second way**, for which there are no steps yet: the bare file as the body, with `?nome=` and `?texto=` in the address. One
  project saw Atalhos send the first of several photos every time with a form inside a loop, and never with the bare file
  ([lairdrop](https://github.com/igb/lairdrop)). If a real iPhone does so, only the shortcut has to change. Caddy
  leaves what follows the `?` out of its logs.
- **The same file with the same text within 10 minutes** is the same message, and the answer is "Já recebi este
  arquivo agora há pouco." So nothing is recorded twice when the iPhone or the person tries again, and the fault above does
  not go unnoticed. After that, or with another text, it is a new message, and nheww recognises the file.
- **30 files a day** come from counting the messages of that atalho since midnight on the casa's clock, those that were deleted
  included. What was refused does not count: it reaches no model. 4 requests of one atalho are taken at a time.
- **The answers** are plain text that the shortcut shows. Refusals have the usual 4xx: that Atalhos shows their text is what most
  reports say, not Apple. If one day it does not, `told` in `web/wire.py` is the line to change. What Caddy answers
  by itself at this address (too large, nheww not there) is text too.
- **With a good code, what is refused is read to its end** (64 MB at most) and forgotten, so that the reason arrives. **With a wrong
  one nothing is read**, and an iPhone that is still sending could show an error of the network in its place. With a
  real Caddy (2.11, 29 December 2026) and `curl`, the text arrived every time: files of 24 bytes and 24 MB, at full speed and at 3 MB/s, over
  HTTP/1.1 and, turned on for this, HTTP/2, and also to a program that reads only after it could send no more. The answer took under 0.1 s,
  also with 150 slow requests with wrong codes open. The guide says what to look at if the iPhone speaks of the network.
- **Accents**: an iPhone may write "ã" as two characters. Names are put together again (NFC).

What Apple's app is called and does was looked up on 29 December 2026 in the guide in Portuguese
([Atalhos](https://support.apple.com/pt-br/guide/shortcuts/welcome/ios)) and in the texts of iOS 26 and 27. **Not verified:** any of it on a
real iPhone.

### Notifications

A person is told what the *others* did while the conversa is not on their screen, and of their own doing only what came of a
file they sent through an atalho (below): a message, or a
lançamento recorded, edited, excluded or restored, or money put into a meta or taken out, with its name and amount, and its day when that is not
the day of the message or of the tap ("Registrou Sabor Mineiro, R$ 45,00, de 30 de novembro"). The day is
always a date: a notification can be read on the next morning, when "ontem" is another day. They are standard Web
Push, sent by the program (`notifications.py`, `push.py`) to the service each browser belongs to
(Apple's, Google's, Mozilla's), and shown by the service worker.

**It reads the database after the fact.** Nothing calls it when something happens. `inbox`,
`entry_changes` and `saving_changes` have a column `notified`, and a task of its own looks for what is 0 there whenever
the conversa changes. So the conversa, the queue and their transactions neither wait for it nor can
be broken by it. Each device has its own line, at most 50 long, so its notifications arrive in order
and a push service that hangs (10 seconds at most) holds up no other device.

**Once, or not at all.** What is told is marked first, in a transaction, and sent after it.

| nheww stops | Then |
|---|---|
| before it was marked | It is told after the start, if it is less than a day old. |
| between marking and sending, or while trying again | It is lost. A normal stop first gives what is on its way a moment. |
| after sending, before the answer | It arrived or not; it is not sent again. |

The other order would repeat notifications after a crash. A lost one costs little, because the conversa
still shows what is unread; a repeated one looks like a second payment. For the same reason
only what was certainly not taken is tried again, after 10 seconds and after 60: no connection was
made, or the answer was 429 or 503. A timeout is not certain, so it is lost.

**One for each thing that happened.** A message nheww is working on waits for what comes of it, up to
30 seconds. If that is a lançamento, only the lançamento is told. After 30 seconds the message goes by
itself, and a lançamento that comes later is told when it is recorded, with its name and amount: it takes the place of the first
on the screen (the same `tag`), and sounds again (`inbox.notified` is 2 in between). A message that comes to none is told once.
While the queue is held for lack of credits, messages do not wait. Several lançamentos from one message
are one notification, with the first three. A tapped answer is told only for the lançamento it completes.

**A file that came through an atalho** (`messages.atalho`) was sent from another app, by a person who does not see the
conversa and would miss a question that holds up the lançamento. So whoever sent it is told what came of it, on all their devices, under the
name "nheww". The others are told as of any message.

- **What:** the lançamentos, in the words the others get, and what nheww asks; with neither, what nheww said, such as why it
  could not read the file. nheww may say nothing, when it stays out of a message: then nothing is told.
- **When:** once nheww is done with the message, however late: after a wait for credits, a restart or another try. It is
  the same mark as for the others (`inbox.notified` is 1), written in the same transaction, so a restart repeats nothing.
- **One for each file.** What is told to that person of it later has the same `tag` and takes its place: the lançamento that somebody
  else's answer completed, a correction by somebody else, and the reminder of the next morning, if it is of that question alone. Which file a lançamento came
  from is known by its receipt, or else by the subject it was recorded in, if only one file came there through an atalho.
- **Somebody else was faster.** A question that was answered before it was told is not told: the lançamento that came of the
  answer is, as something that person did. A lançamento is told as it is by then. The sender's own answer in the app tells
  them nothing.
- **Deleted.** Nothing is told of a message that is gone. If its sender was told what nheww said or asked, "Mensagem apagada" takes that
  one's place on their other devices too. What was told of a lançamento stays, as the lançamento does.
- What was refused at the door never was a message, and the iPhone said so already. A question without a
  lançamento pendente that expires after ten minutes is not told of again.

**nheww's own words do not notify** otherwise: not its answers, nor its questions, nor that the credits are back.
They follow from what a person did, and the others were told of that. There are seven exceptions more. A relatório tells everyone that it came, with its name and how it begins (`relatorios_told.notified`), unless the conversa is on the screen. A conferência tells everyone, also whoever began it, that it has questions and that it is over: once each (`conferencias.told`), however it goes on and off between
them. One that needed no answer tells only the second, and one that was ended before it compared anything tells nothing. In the reminder of the next morning, below, one that still asks counts as one thing, once. A cota that reached 80% or 100% is
told to everyone, also where the conversa is on the screen, because nothing in it says so (see "Cotas"). An expense that is
expected (a previsto) is told once, at 10:00 of the day before, to everyone, unless it was confirmed or dismissed by then; if nheww was off that
morning, on the day itself, and not later. Several of one day are one notification. An income is not told. So is a fatura that is due, in the same way, unless it is empty or
already paid (see "Cartões and faturas"). That
the credits are running low, or ran out, goes to everyone, whoever's message met it: somebody has to add more. The
second takes the place of the first on the screen. The other is a pending
entry: a question that still holds one up is reminded of once, at 10:00 on the next calendar
day, by the casa's clock. It goes to everyone, because anyone may answer; several are one reminder. A
nheww that was off at 10:00 does it when it starts, until 20:00, and after that the next morning.
The other questions expire after ten minutes, so there is nothing to remind of.

**On the screen.** An open live feed does not mean that someone is looking, so the app says when the
conversa comes on the screen and when it leaves (`PUT /api/on-screen`), and repeats it every 20
seconds; `showing.py` believes it for 45. That is per page, so a hidden tab does not speak for a
visible one, and on a phone the Painel and the account are not the conversa. A device that had the
conversa on its screen when the thing happened, or since, is not told, but the person's other
devices are. It is only in memory.

**Reactions** are told only to whoever wrote the message, 8 seconds after, so that one taken back or
changed at once is told as it ended or not at all; and once for each person and message, whatever they
change later. **A deleted message** that was not told yet is not told. If a notification with its words
may still be on a screen, a silent one, "Mensagem apagada", takes its place: a push cannot take one away.

**Another kind of notification** (the credits, the previstos, the cotas, the faturas) has one way in:
`Notifications.send(Notice(title, body, at, place, tag), to=…, but=…)`. With `address` a tap opens that
page and not a place in the conversa, and with `anyway` it is shown whatever is on the screen. It returns at once and never
raises. If telling it again after a restart would be wrong, the caller marks that it was told, first.

**Where a tap leads.** A notification carries a place in the conversa. The service worker gives it to
an open app, or opens `/#/mensagem/<place>`. The app goes there once it is connected, loading the messages
around it if they are old; without a connection it waits for one, and after a login it still goes.

**Turning them on.** Above the messages, on a device that can have them, until the person answers; under
their name, always. One thing is asked at a time, so installing comes first. The browser's own question comes only after a
tap. A first notification then says that they work. "Atalho do iPhone" offers them too, before the code is made, or says how to
allow them; the code can be made without them. The app gives the server its address again
at each opening, because browsers may change it.

**Once blocked**, only the person can allow them, in the settings, and "Sua conta" says how on that device. On Android the
installed app has a link to the list of apps. That is the nearest screen a page may open: Android opens to pages only those
with the category `BROWSABLE`, which the list has since Android 14 and the notifications of one app do not have
([its manifest](https://android.googlesource.com/platform/packages/apps/Settings/+/refs/heads/main/AndroidManifest.xml)).
Back in the app, they are turned on without another tap.

What the services and browsers ask for, as read in December 2026:

| Rule | Where | Here |
|---|---|---|
| At most 4096 bytes. Mozilla may allow only 2744 for some phones | [RFC 8291](https://www.rfc-editor.org/rfc/rfc8291), [Mozilla](https://mozilla-services.github.io/autopush-rs/http.html), [Apple](https://developer.apple.com/documentation/usernotifications/sending-web-push-notifications-in-web-apps-and-browsers) | Text cut at 200 characters, and padded so that all have one size, near 2 KB |
| `sub` is an https: or mailto: address; the token lasts at most 24 hours, and Apple wants it renewed at most once an hour | [RFC 8292](https://www.rfc-editor.org/rfc/rfc8292), Apple | The app's own address, never an e-mail; `https://example.com` in dev mode. Valid for 12 hours, renewed after 6 |
| `TTL` is required, and at most 30 days | Apple | One day |
| `Urgency: high` to deliver at once | Apple | Always: people are writing to each other |
| `Topic` lets one replace another that was not delivered yet | Apple | Not used: it would tell the service which ones belong together. The `tag` inside the encrypted text replaces them on the screen |
| 404 and 410: the address is gone | Mozilla, [Google](https://web.dev/articles/push-notifications-web-push-protocol) | It is deleted |
| iPhone and iPad: from 16.4, only in an app on the Home Screen, after a tap | [WebKit](https://webkit.org/blog/13878/web-push-for-web-apps-on-ios-and-ipados/) | The app says so where it explains how to install |
| A push that shows nothing costs the permission in Safari, and makes Chrome show words of its own | Apple, [WebKit](https://webkit.org/blog/12945/meet-web-push/), [Google](https://web.dev/articles/push-notifications-handling-messages) | The service worker always shows one, also when it cannot read what came |

### Long documents

A list of purchases that somebody keeps, or a nota with its items, can have hundreds of lines. (An extrato does not come this way: see
"The conferência".) One run cannot take them: the model writes a
limited amount per answer, a run has a limited number of steps, and nothing would show which
lines it skipped. So a document of more than 50 lines or 6,000 characters (24,000 of an XML or a JSON, whose names make it
long: `Format.room`), and a table of any length, is handled as follows
(`documents.py`, and `_read_in_parts` in `engine.py`).

- **Every line is a row** in `document_lines`, with its number, its place (its page, or its number in a file without pages) and its outcome:
  recorded as an entry, already in the ledger, no entry in it, waiting for something only the
  person knows, or not dealt with.
- **A part is the first 50 lines without an outcome.** Each part is one run, with the lines
  numbered in its context and only four tools: record an entry (saying which lines it is
  written on), set lines aside with a reason, and the two lookups. It answers nobody.
- **Between two parts nothing is lost or doubled.** The model leaves alone the lines of an
  entry whose rest it does not see yet; having no outcome, they open the next part. The part
  also shows, for reference, the start of the document, the latest headings and the lines just
  before it, because a list often gives its year or its card only there.
- **An entry and the outcome of its lines are one transaction,** and a line that belongs to an
  entry is refused a second one. After a stop, a restart or a credit hold the work goes on from
  the first line without an outcome. Unlike other runs, one that runs out of credits after
  saving something is therefore continued, not ended.
- **It always ends.** A run may leave lines open as long as it settles some. After two runs in a
  row that settle none, those lines are marked as not dealt with and the next ones follow; if
  the model did not even answer, the rest of the document is given up.
- **Equal lines.** A list has each purchase once, so the check for repeated entries leaves
  out the ones other lines of the same document account for: two equal coffees are two entries,
  and one of them that was told before is matched once.

Then the message is answered by an ordinary run, which sees what became of the document instead
of its text, and can ask about the lines that wait for the person. **What the reply says of the
document is written by the program,** from the rows, under what the model wrote: the entries (as
items of the conversa up to 8, one line each beyond that), how many lines had none, and, quoted
or named, the lines not recorded and the pages not read.

At most 60 pages, 1,500 lines and 150,000 characters are read of a file. The page, or the line of any other document, that would
pass a limit is left out whole, with those after it. The daily limit of runs is checked before
the first part only: a document is not left halfway.

### Files of every kind

Any file can be sent, and the program decides what to do with it: it reads it, or refuses it, says why and what to send
instead. The model is not asked, so it costs nothing and the same file always gets the same answer.

**Each question has one place**, so that a new format is added there:

| | Where |
|---|---|
| What a file is, what it is called (in the app, in notifications, to the model), its endings, and the reasons for refusing one | `formats.py` |
| How a document is opened and read into lines | `READERS` in `apart.py`; what is more than a few lines has a module of its own: `word.py`, `tables.py` (CSV), `sheets.py`, `unfold.py` (XML and JSON). Only a PDF needs more: its scanned pages (above). An OFX is no lines but an `Extrato` (`ofx.py`), and other extratos become one (`reading.py`) |
| Where a line of it is, in words | `places.py` |

An attachment is an `image`, a `voice` or a `document`, and a document has a format. The app gets that in words (`what`:
"PDF", "Documento do Word") and knows no list of them. Before a document is sent the app shows its name and its size, and not what
it is: only the program can tell.

- **How it begins says what most files are**, and what is refused for that is not even received whole. ZIP and the
  old Office format hold many things, and text has no mark, so those are looked at whole, in the separate process.
- **Text** is what decodes as UTF-8, UTF-16 or Windows-1252 and has next to no control characters. Lines are numbered as an editor
  numbers them, with the empty ones, so "linha 12" can be found. A line of more than 1,000 characters is taken as several with
  the same number. When the limit falls inside one, the reply quotes the words there: "a partir de “…”, na linha 1".
- **A page or a script is text too**, and is read as such. It is given back with ".txt" after its name, so that no
  computer runs it when it is opened. Endings such as `.xml` and `.csv` stay.
- **Word documents** are DOCX and ODT, a ZIP with XML each, read with Python's own library (`word.py`, and `package.py`, which opens the ZIP of spreadsheets too). The old `.doc` and
  RTF are refused, and the reason asks for DOCX or PDF.
  - *What is read:* paragraphs, lists and tables in the order in which they stand. A row of a table is one line with " | "
    between its cells, also the empty ones. A table inside a cell has rows of its own, in their place, and a cell alone in
    its row is taken for a frame around paragraphs. A text box or a footnote follows its paragraph. Headers come first and
    footers last, each once, and only those that are shown: templates leave others behind.
  - *What is not:* what was deleted while changes were tracked, comments, and the numbers of a numbered list, which are not in the text.
  - *Where a line is.* The pages of such a document are only made on the screen, and nobody counts paragraphs. So a line in a table is
    "linha 5 da tabela 2", any other is only quoted, and where the reading stopped is told by the first words there.
  - *Pictures* are counted, those in headers too (`documents.pictures`), and the reply says that nobody read them. A document with nothing else is refused.
  - *Nothing is run or fetched.* Macros, links, linked files and the instructions of fields are passed over. A document with macros
    keeps its ending `.docm`, or Word would not open it; Word asks before it runs any. One that contains another document in another
    format (`altChunk`) is refused, rather than read without it.
  - *What is made to break it.* An XML that declares a DOCTYPE, where entities come from, is refused before anything
    is expanded. Each part is counted while it unpacks and stopped at 64 MB (512 MB in a spreadsheet), whatever size it claims, and only the paragraph or table being read is
    in memory. A document of 60,000 paragraphs took 5 s and 180 MB, a table of 60,000 rows 300 MB (on a development computer).
- **An audio is only one that was recorded in the app.** The app says which files were chosen (`?chosen`), because a WAV
  of another app can look the same.
- **A picture of several pages** (TIFF, from a scanner or a fax) is refused: only its first page would be read.
- **A table is read row by row** (next section), **and an XML or a JSON record by record** (after the one about spreadsheets).
- **A file is refused when it is sent, not when it is chosen.** The message then goes back to the text field with the
  other files, and says which file it was. Of two that are refused, the second is told when the message is sent again.

### Tables

A CSV is a table (`tables.py`). A `Table` is its rows, each with its place, and its heading when the format
knows it; `rendered` makes one line of each row, and from there on it is a document like the others. A new kind of table
only has to give its rows.

- **Every cell stands after the heading of its column** ("Data: 02/12/2026; Histórico: PIX; Débito: 45,00"), and empty cells are
  left out. So a row says by itself what it is in any part of a long file, and what came in cannot pass for
  what went out because a cell was miscounted. It costs some text, which counts towards the 150,000 characters.
- **The heading is looked for:** two names or more, over a row that has a day or a number. What banks write above it (the holder, the
  period) stays as lines without one. After an empty row or a title another table may begin, with its own, and so it may
  with a row that says again what the columns are called: a name of the heading in its own column, or two anywhere.
- **A row with more or fewer cells than its heading** is given as it is written, without a name: nobody knows which cell is under which. The
  empty ones at its end count, because "45,90" between commas makes two cells of one and looks like a credit and a debit. A
  program that ends its rows with one separator more than its heading has all of them given like that: they cannot be told apart.
- **A table is always worked through line by line**, also a short one: that is what tells two equal purchases
  from one that was told before, and what lets the program say which rows were not recorded. The run that answers sees a short one whole,
  with what became of it. An entry of the ledger can be one row of a table only: a second one set aside as the same is sent back.
- **What separates the cells** is whichever of `;`, tab and comma makes a table of the start of the file, or what Excel's `sep=`
  says. When none does, the file is text. In a row whose quotes are not right they are letters like the others, and that
  row ends with its line: one that is never closed would swallow the rows after it. The other rows are read as if it were not there.
- **Rows are counted as a spreadsheet program counts them:** the empty ones too, and a line break inside a cell begins none.
- **The program does not interpret amounts or signs of a CSV.** Their meaning depends on whose list it is, so the model is told that in
  `Format.rows`: where most rows have a minus it is money out, and where most have none a minus is an estorno. The table of an extrato is read by its columns
  instead (`columns.py`).
- **An hour that says nothing is taken out:** midnight, with which banks fill in the one they do not give, noon when every day of
  the column has it, and any other that is the same in a whole column of three rows or more. The day always stays.

### Spreadsheets

`sheets.py` makes a `Table` of each visible sheet of an XLSX, an XLS or an ODS, and all of the section above holds for its rows. A
`Place` then has the sheet beside the row ("aba Dezembro, linha 12"), and the model sees the name of the sheet over its rows.

**What reads them.** An XLSX and an ODS are XML in a ZIP (`package.py`), and `sheets.py` reads that itself. An XLS is read by `xlrd` (BSD, Python
only, no longer changing, as the format is not). `python-calamine`, one library for the three, was tried first, with files made by
LibreOffice 26.8, openpyxl and xlwt:

| | python-calamine 0.9.1 |
|---|---|
| Hidden sheets; days, hours and amounts; sheets with a password | Told, in the three formats |
| A formula without a result, or with an error | An empty cell, like any other. nheww has to say that it was not read |
| The format of a number: 12,5%, US$ | Not told: 0.125, 10.0 |
| Merged cells | Told for XLSX and XLS, not for ODS |
| Memory | Fills the whole area between the first cell and the last: one stray cell at the far end of an XLSX asked for 512 GB, and one in an XLS of 8 MB for more than the 640 MB there are |

- **A cell is what it shows, and never less than its cents.** A number has the decimals of its format, at least two and at most
  four; without a format, the ones it has. A day has its hour, also when the format leaves it out. An amount in
  another currency says so. An error is given as it is shown ("#DIV/0!").
- **A formula is never worked out.** Its last result is in the file. When a program saved it without one, the cell says "fórmula sem resultado" and the
  reply names the rows. In an XLS only a zero marked to be calculated on opening tells this (as Apache POI writes it).
- **What is merged** over several rows is repeated in each when it is a day or a word. An amount is not, or it would count once for every
  row: the others say where it is ("na linha 5"). A heading over several columns is that of each.
- **Rows and columns without anything in them** cost nothing, however many there are, nor do the spaces with which some programs fill their cells. An ODS writes equal rows once, with how many they are: they are
  that many again.
- **Hidden sheets are not read, and the reply names them.** Rows and columns that are hidden or filtered out in a visible sheet are read like the others.
- **It is read whole when it arrives,** and again when its turn comes: so one that takes too much memory or time is refused before it is
  kept. 200,000 rows take 0.5 s as XLSX and 5 s as ODS, 780,000 cells 1.7 s as XLS, with less than 100 MB.
- `documents.hidden` and `documents.unsolved` keep what the reply says of it.

### XML and JSON

`unfold.py` turns either into the same tree, and the tree into lines. A program made these files for programs: their layout says
nothing, and their names, codes and nesting cost more than what they tell. No kind of file has rules of its own, the nota fiscal
included. The program only unfolds, and the model makes sense of it (`Format.guide` tells it how to read the lines and what to make of them).

- **A record is one line**, with every value after its name: `det 3: nItem: 3; prod (xProd: CAFÉ; vProd: 9.90); imposto › ICMS (vBC: 9.90)`. A
  record is what holds values under a name that is repeated beside it, or stands in a list, and it is counted; or one that has the same names in it as another beside it, as purchases that are called by their day. What is no record has a line too
  (`emit: …`), when no record is in it. A record inside another has a line of its own, "compras 3 › itens 2", because a line is one lançamento at most.
- **The path is said once.** What a line stands in is its place (`Place.within`), shown to the model over the lines, once in each part: `[in "nfeProc › NFe › infNFe"]`.
  The line itself begins at the outermost record, so it says by itself which item its values belong to.
- **No line is longer than 1,000 characters,** unless one value alone is. A record that is longer has several, each with its name and number, and a list of
  plain values repeats its name. No value is cut.
- **What only machines use is told by the value,** never by the name (`_is_code`): 24 characters or more without a space that are a hexadecimal number with letters, or
  small letters, capitals and digits mixed as no word is; also in lines, or as a picture in base64. "(código omitido)" stands in its
  place. What has only digits always stays, so the 44 of a chave de acesso do. Of XML, the addresses it declares (`xmlns`) become "(endereço omitido)".
- **Everything else is given as written:** numbers with all their digits (JSON is read here and not by Python's `json`, which would make 1.5 of 1.50 and forget a name that
  comes twice), `null`, "(vazio)" for what is empty, comments, attributes as values like the others.
- **It is read whole when it fits one run,** and line by line when not. A nota is one lançamento from many lines, and a list of purchases is many: the
  structure of both is the same, so only the model can tell, and it does so best with all of it before it. A run takes 24,000 characters of these
  (`Format.room`) and not 6,000, as what limits a run is how many entries it writes, which is the 50 lines. So a nota of some 35 items is one reading. In a
  longer one the total comes in a later part than the items, and the model is told to set those aside.
- **The letters are those of the file** (`decoded`), whatever the XML declares.
- **What cannot be unfolded is text:** a damaged one, a web page, one with more than 60 things within each other, and an XML with a DOCTYPE, where entities come from. As text
  nothing in it is expanded or looked for. Nothing is refused for its form.
- **Reading stops at 200,000 values,** far more than the limits of one file let through. So a file of 25 MB takes no more memory for having millions of small
  records, and damage after that point is not noticed: nothing there is read, and the reply says from where on.
- **Where the reading stopped** is told by the first words there, "de “item 1501: loja: Loja 1501” em diante". Many of these files are a single line, so a number would help nobody.

### When a message was written

A message may reach nheww long after it was written: the phone had no signal, or the queue was held. "Hoje" in
it is still the day it was written, and a purchase written on the 31st is of that month when it is
delivered on the 1st.

**What a device says.** With every message and tap, when it was made and what its clock says at that
moment of sending (`madeAt` in `web/src/api.ts`). The program takes the difference, and counts it back from
its own clock (`made_at` in `web/wire.py`). So a clock that is a year off gives the right moment, and time
zones play no part. For an audio it is when the recording stopped, also if the person sent it later.

- **It is left aside, and the message counts from its arrival,** when the result is later than the
  arrival or earlier than the login of that device, when it is no number, and when nothing is said.
  The person is told nothing: the message arrived, and that is what they need.
- **The first time stays.** A message that is sent again, because the answer was lost, is known by its key before
  its time is looked at.
- **It travels in two headers,** and not in the body. The program refuses a field it does not know (422), and
  the app gives a message that was refused back to the person. During a deploy a new app may talk to an old
  program for a moment: that one ignores the headers, and takes the message by its arrival.
- **It is believed no further than that.** Within those limits a device can say what it likes about its own messages,
  which its person can do in words as well.

It is kept with the event, in `inbox.payload` (`sent_at`), and nothing there means the arrival
(`received_at`). In SQL the function `written(payload, arrived)` says which of the two it is.

**Which moment counts for what:**

| | Moment | Why |
|---|---|---|
| "Now" in the context, and so "hoje", "ontem", "sexta" | Written | It is what the person meant |
| `today()` in the model's queries; what is running, over or `coming` in `get_figures`; which parcela stands for a purchase in a search | Written | They have to agree with "now", or "este mês" would be one month in the question and another in the answer |
| The day an entry happened, when nobody says it, and its hour when it was that day; the same when a pending entry was told | Written | Also when a detail comes days later, or the program stopped in the middle: the event is still there with its time |
| Which previstos are late or near, as the model is told, and the month a new fixo it offers begins in | Written | The same as "now" |
| The cotas in `get_figures`: which month has begun and shows its own, and the note that there is none | Written | The same: "quanto ainda dá este mês" is about that month, with the limit it had |
| Which faturas `get_faturas` shows as open and next | Written | The same as "now" |
| Every part of a long document | Written | It is one message |
| When an earlier subject or this conversation began, as the model reads it | Its first message written | What was said then counts its days from then |
| What else had been said (`Store.talk`), and when | Written, of both | Whoever wrote it had not read what others said while it waited, so it cannot be about that |
| The subjects it may follow | Settled up to 10 minutes before it was written, or since, if they had begun before it | The person goes on from what they had just read. Two late messages in a row arrive together, and the second follows the first |
| Whether a pending entry's question was fresh | Written | The same. The entry waits as long as it takes, so nothing is taken back |
| How long nheww waits for the answer to any other question | Arrival | The conversa has said by then that the subject was closed |
| Which of two answers was first | Arrival | The entry is recorded by then |
| Its place, its hour in the conversa (`created_at`), ticks and notifications | Arrival | They tell what happened in the conversa. Sorted in later, a message would be missed |
| The limit of runs a day, credits, tries of an audio, how long an exclusion can be undone | Now | They are about nheww's work, not about what was said |
| When an entry was recorded (`recorded_at`) | Now | It is when nheww put it in the ledger, which is after the message was written |
| Confirming a previsto with its button, and adding an entry with the form | Now | The app does not keep either when there is no connection: it says at once that it did not work |
| The cotas in the Painel and above the conversa, and who is told that one reached 80% or 100% | Now | People see them as they are. A late purchase of a month that is over counts in that month's cota, and tells nobody |
| The Painel, and whether a correction changes months that are over (`months_over`) | Now | Both are for whoever reads them now |

A late message is read with "now" in the past, and may be shown an answer of nheww's that is later than
that: the one to the message before it, which waited on the same phone.

### Threads

A thread is one subject, begun by one person, and it is what the model answers. Anyone may go on with it. Nothing else of
the conversation is kept in mind between messages, except what "Follow-ups" below describes.

| State | Meaning |
|---|---|
| `open`, working | An agent run is in progress. |
| `open`, waiting | nheww asked a question (`ask_question`) and waits `NHEWW_THREAD_MINUTES` (10) counted from its last message; or, when an entry cannot be recorded without the answer, for as long as it takes (`waiting_until` is empty). |
| `cleared` | The run ended with nothing pending: the entry was recorded or the request answered. Never continued; read again only as background to a follow-up. |
| `expired` | Nobody answered in time, and no entry was waiting for it. Its questions expire with it and their options can no longer be tapped. Never continued; read again only when someone replies to one of its messages. |

**What people are told about a thread.** Nothing, until it is given up: a question that nobody
answered expires with a notice, as a reply to it. With an entry already made in the thread: "⚠️ Ninguém
respondeu até 21:40. O que já registrei continua valendo." With none: "⚠️ Ninguém respondeu até
21:40, e não registrei nada. Quando puder, envie a mensagem de novo." The numbered
lines there used to be ("Assunto 12 resolvido.") made sense in a private chat with a bot, and are gone.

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
| The subjects that were settled (`cleared`) and in which nheww said or showed something, whoever they were with, the three most recent | `NHEWW_THREAD_MINUTES` (10) after each was settled, counted to the moment the new message was written. Of the ones settled since, those that had begun before it |
| The subject of the message the person replied to, settled or expired, theirs or another person's | Always |

`store.earlier_threads` picks them and `engine.py` loads each one: when it began, its last
eight messages, and the entries it recorded or
changed as they are now (`store.thread_entries`: the entries created in the thread, plus the
ones the audit log shows it updated, restored or offered to exclude). In the context it looks like this:

```
# Earlier conversations (closed; background only)
They ended a few minutes ago, or the new message was sent as a reply to one of them. ...
--- an earlier conversation, begun 2026-12-02 21:30
[Ana]
| paguei 45 no almoço no sabor mineiro, pix
[nheww]
| ✅ Registrei o almoço, Ana.
entries it recorded or changed, as they are now:
  #31 · expense · 45.00 BRL · 2026-12-02 21:30 · "Almoço" · method: pix · ...
--- end of the earlier conversations

# This conversation (oldest first)
[Ana]
| foi 54, não 45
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
  thread reopened. Reopening would let a subject grow without end, and would bring back the bleeding between subjects that clearing avoids.
  Nothing is told to the person about it: they ask, and the answer shows that it was
  understood.
- **The entries are listed, because the transcript does not have them.** What is stored of a
  message is what the model wrote, without the entry, so "✅ Registrei o almoço, Ana." says
  nothing of entry #31. Without the list, "esse foi no débito" would fall back on the latest
  entry of the ledger, which may be someone else's by then.
- **Everyone's subjects.** Everyone reads every answer, so "e em outubro?" may come from either
  person.
- **A subject that expired is shown only when pointed at.** A late answer sent as a reply to the
  question brings what had been said, marked as ended without its answer. Without the reply it stays
  out.
- **The time counts from when the thread's first message was written.** A follow-up that
  waited on the phone or in the queue (no credits, a restart) still gets its background, and every run of
  that thread gets the same one, also when its own question is answered much later.
- **What an earlier subject says of time is its own.** Each is shown with the moment it
  began, and the note above them says that "hoje" or "este mês" in it counts from then: a
  reply to a month-old answer is read against the month it was given in.

The cost is the size of a short exchange added to the context for ten minutes: about 410
characters for the heading and its note, some 320 for a question with its answer, and 140
for each entry listed, next to instructions of some 12,000 characters and the lists of
categories and counterparties. A long receipt in an earlier subject is the case that costs
more: its reading is shown again while the subject is background.

When no subject qualifies, the old cover remains: the context always lists the latest
entries of the ledger, with their numbers, and the prompt tells the model that a correction
with nothing to refer to normally means the most recent entry of whoever wrote, and to ask
when it is unclear.

No thread expires while anyone has an event in the queue: after a long hold that event may be the
answer, and it is routed by the time it was sent.

Runs are stateless: nothing is kept in memory between messages. That is what makes restarts
safe, and it sidesteps a DeepSeek rule (thinking-mode `reasoning_content` must be sent back
within a tool loop): each run is a self-contained loop.

### Pending entries

"pix de 150 pra Ronalda", the first time, does not say what it was for. Such an entry waits, with
nheww's question and the answers to tap, until somebody answers or gives it up.

**It is not in the ledger.** It is a row of `pending_entries`: what is known of it (`draft`), who told
it and when. Every total, list and search reads `transactions` or the view `ledger`, so none of them can
count it, and none has to remember to leave it out. The model's own queries run on a copy that has
only `ledger` and `filed`, the categories of its entries.

**It has one place.** Its line is the item of the first question. If nheww has to ask something
else about it, the same line asks that. When it is recorded, the item refers to the lançamento and is shown
like any other, where it was; when it is given up, it says by whom. The entry keeps the day it was told and
the person who told it, whoever completes it and however much later.

**What still expires.** Only a question about anything else: how an entry that is already recorded
was paid, whether to restore one, what a request meant. There nothing is lost by giving it up. A question that
holds up an entry never expires, and neither does "É outro café?" about an equal entry: without an
answer that second coffee would vanish.

**Who can answer, and what.** Anyone, by a tap, a reply to the line, or in words. A wrong landing is
worse than one more question, so the program (`pending.py`) decides which entries a message may settle at all:

| The message | May settle |
|---|---|
| A tap | That one |
| A reply to the line, or to anything else of its thread | The ones of that thread |
| Any other, written within `NHEWW_THREAD_MINUTES` of the question | The ones asked about in that time, if they had been told before it was written |
| Any other, later | The ones it names: the counterparty, the amount, or a word of four letters or more of what was told that is not a common one |

"45", said between the two people an hour later, is none of these: the first step is not even shown the question.
Among the ones that are possible the model reads which is meant. It names it by its number (`pending`);
without one, the program takes it only if a single entry of that thread fits everything
known, and otherwise refuses and asks the model to say. When the message does not say, the model asks which.

**Two at once.** A tap is taken, in one transaction, only if its question is still open; the
other person's gets "Bruno já respondeu: Diarista." (409). That covers two taps at the same moment and
one made without a connection that arrives a day later. The same tap twice is one. Words need the model to be understood, so they
wait for their turn: a lock per thread. If by then the entry was settled by someone
who came first, no run is made, and nheww says so to whoever wrote.

**An answer that comes to nothing** (the provider fails, the daily limit, a model that does nothing)
leaves the question open again (`rest_thread`). So whatever happens the entry is recorded, given up or waiting.

**Its receipt.** The picture stays in the message it came with, and the pending line has none. Once
recorded, the entry has the receipt, also when the answer came from another conversation, whose run
does not see the file: if the model gives none, the program takes the file that was there when the
entry began to wait, when it is only one. Giving a pending entry up erases no file. An answer that is
only a photo is told as "com uma foto", and not with what the model read in it.

**Giving it up.** "Deixa pra lá" (`discard_pending`), or "Descartar" on its line, which asks no
model. It is no exclusion, because nothing had been recorded, and it cannot be taken back: the
message is still there to be told again.

**What the model is sent.** A run sees the pending entries under a heading of their own, some 240
characters each: at most ten, first the ones the message may be about, then the newest, and how many more there
are. The first step sees at most eight, and only ones that the message may settle. So a hundred
old ones add some 2,500 characters to a run and nothing to the first step (tested).

### Several people at once

A run takes seconds, most of it waiting for the model, so people are not made to wait for each
other. What is serial and what is not:

| | |
|---|---|
| Taking a message in (its place in the conversa and its row in `inbox`) | One at a time for everyone. It is quick, calls no model, and fixes the order of arrival. |
| One person's events | One at a time, oldest first: a lock per person. A second message waits for the first one's run, so its routing sees what that run left (a question now waiting, for instance). |
| Different people's events | At the same time. Nothing is shared between two runs but the database. |
| Two answers in one thread | One at a time: a lock per thread. The second finds what the first did. |
| Recording an entry | The duplicate check and the insert are one step, under a lock, so two people reporting the same purchase at the same moment do not both save it: the second is shown the first. |
| The hold for missing credits | Begins and ends once, whoever notices first. |

Two runs can still change the same entry at the same moment (two corrections of entry #7);
each change is one statement, the later one wins, and both are shown. All of this runs in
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

### Adding, correcting and excluding in the app

A person adds an entry with a form, or opens the line of one and corrects it, excludes it or brings it
back. None of it needs the model, and all of it works without one
(`web/entries.py`, `web/src/entry.tsx`, `web/src/edit.tsx`).

**One place for the rules.** The form and the model's `update_transaction` end in
`Store.update_transaction`: the counterparty and the categorias are names, looked up or created in
the same transaction, and neither can be left empty (but an income or a transfer needs no
categoria). The form is stricter about amounts, because it
reads what a person typed: "1.234,56", "1234,5" and "45.90", and nothing it would have to guess. A
new category is made with the correction that uses it, so one that is refused leaves none behind.

**Several categorias** (`web/src/filing.tsx`, for a lançamento and a fixo). Each is a button that is pressed or not, for a thumb, for the
Tab key and for a screen reader. The three most used and those it had are in sight, and "Outras categorias" shows the rest right after itself, with "Nova
categoria…" for a lançamento. The form sends the whole list, in the order they were chosen: the line has the drawing of the first and the names of
all. So a change somebody else made meanwhile is a dispute, as in any other field, and nothing of either list goes without a word. The history
says which were added and which taken away; one in the place of another is told as any change, and the same ones in another order as that.

**Adding** is the same form, empty (`AddEntry`, `POST /api/entries`). It ends in `Store.insert_transaction`,
with the parcelas of `parcelas.plan`, as `record_transaction` does. What is missing is refused in words
beside its field. It never becomes a pending entry: the person is there to fill it in.

- **A probable duplicate** is what `Store.find_duplicates` says, for the model and for the form. The answer (409)
  is the entries that look like it, and the person says "É outro, registrar também". That is sent as the numbers
  they were shown, not as a yes, so one that somebody else added meanwhile is asked about too. Looking and
  recording are under the lock that the model's tool takes (`Store.recording`), so of two people who add the
  same at once one is warned.
- **Once.** The form has a key from the moment it opens, kept with its line in the conversa
  (`messages.device_key`, unique for each person). Sent again, after a double tap or a lost answer, it gets what was
  recorded. If the person had changed something in between, the form to correct that entry opens with
  what they typed, for them to save.
- **A previsto** is compared as when somebody tells of a payment (`confirming.match`, see "Fixos and previstos"). The one it
  surely is, it settles. When it may be one, the answer (409) has them, and the person says "É esse" or "É
  outro"; what they said goes along by fixo and month, like the duplicates. If somebody confirmed that one in between, its
  lançamento is shown as a probable duplicate. The previsto's line becomes the entry's, where it is, with
  who added it and the key of the form, so there is one line and all that follows is said of it. The app also says "Era o previsto
  do dia 05/12: Aluguel." The full list does not mention previstos: they are in no total, and the Painel has them.
- **Its line** in the conversa has "Ana adicionou" over it (`Item.by`), and notifies the others like any
  entry. It is no news to whoever added it. The line is what tells the model: `Store.talk` gives it as something that person
  said when they added it, already handled, with the entry as it is now, so "foi 54, não 45" from anyone is understood.
- **The time** of an entry is the one it was added at, on the day chosen. Notes are changed through nheww: the
  form has none.
- **The kind** ("Tipo") is corrected in the form too, by the rules of the model's tool: an expense and an estorno need their
  category, and the cartão is asked for again when the entry now has another reason to be of one. The kind of an entry in
  parcelas, or of what a fixo came to, stays (`Store.kind_stays`): the form does not offer it, and nheww is refused.
  One sentence under the buttons says what the chosen kind is and whether it counts as spending or income (`WHAT_IT_IS`); a screen
  reader reads it with the group, and again when another is chosen. People read "Transferência interna" for a transfer, because
  "Transferência" alone is a payment method (`text.KINDS`, `text.METHOD_NAMES`).

**The history.** `entry_changes` has a row for each thing done to an entry: recorded, corrected,
excluded, restored; by whom, when, whether nheww did it for them, and for a correction what each
field was before and after. The number of the latest one is the entry's `revision`.

**Two people at once.** A correction and an exclusion name the revision the person was looking at.
If it is not the latest, nothing is done, and the answer (409) is the entry as it is now. The form
keeps what was typed apart from the entry: when a change arrives, by the live feed or by that
answer, the fields nobody touched follow, and the others stay as typed, beside what the field
became. The person chooses for each before it is saved.

**What everybody sees.** The line changes wherever it appears, with the word "atualizado" or
"excluído", and the details have the history. What is done in the app adds no item to the conversa.

**Excluding** takes a tap and a confirmation, with no password. The entry leaves every answer and
total and can be brought back, by anyone, until the end of the 30th day after, on the household's
clock. nheww has no part in it: `exclusion.exclude` wants a logged-in device, and what runs the
model does not import the module (a test looks, and another has a scripted model try every tool in
any order). Asked to exclude, the model finds the entry and calls `offer_exclusion`, at most five
in one answer, and the entry appears with the button. A "sim" in the conversa does nothing. A
receipt that asks for it gets, at worst, a button nobody presses.

**After the 30 days** the scheduler erases the entry, its history and its receipt
(`exclusion.erase_final`). What a conferência asked about and somebody excluded stays for as long as that conferência can be undone, because undoing brings it back: while it
is open, and for 30 days after it ended (`exclusion.restorable_until`). The app says that day. What pointed at them stays and says so: the items that showed it are a
notice, with their place and the quotes of them; its line in a report says that it was erased; the
lines of a long document have the outcome `erased`, without their text. What was known of it while it was
pending goes too, with nheww's questions about it, wherever it asked them. The audit log keeps that a tool
was called and loses what the entry was. A receipt goes with the last entry it documents, and the
hashes of its file stay, so that the same file is recognised if it is sent again. From that
transaction on nobody can open it, and its message, the quotes of it and every device say that it was
erased. The file goes from the disk once the transaction has ended (`KeptFiles.tidy`), unless another
attachment that was not erased has it; after a stop between the two it goes at the next start, and one
that will not go is tried again in an hour. What people and
nheww wrote in the conversa stays as written. Copies made before still have the entry and its receipt, for
as long as they are kept: 30 days, and on the owner's computer until they are deleted (section 5).

**Without a connection** the app says that adding, editing and excluding need one, and what was typed stays
in the form. They do not wait to be sent as messages do: they rest on what the entry is now, and an
exclusion that went through hours later would take away something the person no longer sees.

**What nheww was asked to remember** is "Memórias", in "Sua conta", with who asked for it and when. Anyone takes any of it back
there, after a question: it is told to every run from then on, so a wrong note would otherwise do harm for good. It is of the whole
casa, and is neither written nor changed there. nheww has no tool for it, and says where it is.

### Parcelas

"Geladeira 3.000 em 10x" is ten entries of 300, one a month, so that every figure, list and query that
goes by day is right without knowing of parcelas. A row of `purchases` links them.

**The program divides** (`parcelas.py`). The model passes what was said: the amount, whether it is the
whole purchase, one parcela or what is left (`amount_is`), how many there are, which one it is
(`installment`, of a line of a fatura) or how many are left (`installments_left`). The first parcela takes
the extra cents. `parcelas.py` divides one purchase, `money.py` adds up periods, both in whole cents.
The purchase keeps the day of the month it was made on, so 31 January gives 28 February and then 31 March.

**One thing in the conversa.** What was recorded together is one item, one line of the context, one
candidate for a repeat and one in the counts of categories and counterparties (merging a category moves
all of its parcelas, and says one); `Store._whole` is that
view of it, with the number of its first parcela and the sum of those that are not excluded. An item says
whether it shows the whole purchase or one parcela (`messages.whole`). A search finds a purchase once, by
the parcela of now.

**Faturas in the conversa.** This is of a photo or a document that nheww reads as it reads any other; one that goes through a conferência is compared by `inparcelas.py`. A line "3/10" is recorded as the third parcela and its amount, alone. If the ledger has
a purchase of the same counterparty, in as many parcelas of the same amount (but for the cents of the
first), begun within 31 days of what this line implies, and without this parcela, the line joins it: that is how
the next fatura's line becomes the next parcela. If the purchase has that parcela already, the line is a
probable repeat, also when the shop is written differently. A purchase told whole, with or without its
parcelas, is compared by its total too.

**One or all.** Correcting and excluding are of one parcela or of the whole purchase. In a parcela's
line the app asks which; the line of a purchase is the whole, and lists its parcelas, each a way to its
own line in the Painel. nheww has to say which (`whole`) or ask.

- What a correction of the whole adds to the categorias and takes from them is done to each parcela's own: one that was given another
  alone keeps it (`filing.after`). The same ones given again are for all of them, and the history says what a parcela lost by that.
- A correction of the whole says what was always true, so **it changes the months that are over too**.
  The form names those months before anything is saved, and `update_transaction` refuses until the person
  has agreed (`months_over`). A new amount is divided again among the parcelas that are there, a new
  day moves them all, and what was corrected in one alone is overwritten by the same field of the whole.
- **The number of parcelas** can be corrected when all of them are in the ledger and none is excluded;
  otherwise nobody knows what there is to divide, and the purchase is excluded and told again. Parcelas too many
  are removed, and what pointed at them points at the first. An entry that was not in parcelas is divided
  the same way, and one that was can become a single entry.
- Paying another way does not change the number: a purchase can be in parcelas on boletos.
- The `revision` is the purchase's: a change to one parcela makes what somebody has open of any other
  outdated. A change to the whole is one row of the history, seen from every parcela.
- **What was excluded together comes back together**, and is erased together
  (`transactions.excluded_in`). When one parcela is erased and others stay, the receipt and what shows the
  whole purchase stay; with the last one goes everything that named any of them (`purchases.former`).

**One notification.** What is done to a whole purchase is one row of `entry_changes`, so the others are told
once, with its total ("Registrou Loja Azul, R$ 3.000,00").

**All or nothing.** The parcelas are inserted in one transaction, with the lines of the document and the
pending entry they settle. A run that starts again after a stop finds the purchase by its total and day.

### Estornos

Money that a shop or a company gives back for a purchase lowers what was spent, and is no income (#35).

**A kind of its own** (`refund`), with a positive amount like the others. `SPENT` takes it off, and that is all
the figures need: whatever adds up `spent` (a cota, a fatura) gets it right by adding it up. It is not an
expense below zero, because everything that shows, compares or divides an amount counts on it being
positive; nor a mark on an expense, because whatever forgot to look at the mark would add what it should
take off. What forgets a kind of its own leaves it out, and that shows.

- **When and whose.** It counts on the day the money came back; the month of the purchase stays as people
  saw it. nheww takes the categorias, all of them, the method and the person from the purchase, so it lowers what the purchase had
  added to. Like an expense, it is not recorded without a category.
- **A link only from a fatura** (`refund_of`, see "The bank's fatura"), which is shown and changes nothing: no figure needs one, and each of
  the two is corrected, excluded and erased by itself. The price: a purchase moved to another category
  leaves its estorno where it was. Merging two categories moves both.
- **Only from who was paid.** What a friend, an employer or a health plan pays back, cashback, a sale and a loan
  paid back are income, as before. When nobody said who gave the money, nheww asks.
- **A purchase in parcelas.** On a real fatura the parcelas usually go on and a credit comes: that is one estorno, of
  what came back, and the parcelas stay. If the shop cancelled the ones to come, no money came back: the
  purchase is corrected to the number that was charged. That changes no month that is over when each goes on
  costing the same, so `months_over` does not ask. "Devolvi a geladeira" says neither, and nheww asks which.
- **The word** is "Estorno" on the line and "R$ 200,00 de estorno" in a sentence (notifications, quotes,
  what a screen reader is told: `text.amount_shown`, `amountOf`). "Dinheiro de volta" would also
  be what a friend pays back.

### Fixos and previstos

A fixo is what the casa pays or receives every month: a name, a counterparty, its categorias, a day, and an amount
that is exact or an estimate. Each month it gives one previsto (#26).

**Nothing is stored for a month before something happens in it.** `previstos.py` works out what any month expects from
the fixos; a row of `previstos` appears when one is shown, notified, confirmed or dismissed. `of_month` is
what a month to come expects. A previsto is not in `transactions` nor in `ledger`, so nothing that happened
can count it. What waits is added to the lançamentos in one place ("The coming months").

**Its state is derived.** One is confirmed while its lançamento counts. So excluding that lançamento makes it wait again, in
the Painel (its line in the conversa is the lançamento's, where the exclusion is undone), and bringing it back settles it,
with nothing to keep in step. If somebody confirmed it anew meanwhile, the old lançamento comes back as an ordinary one.

- **On its day** the scheduler puts a line in the conversa, once. After days off it puts there all that fell due
  meanwhile, each with its own day. The line stays, and says that it is late from the next day on; nobody is asked again.
  An income is not "late": it did not arrive yet.
- **The day** is the one that was said, and the last of a month that does not have it, as with parcelas.
- **Confirming** records a lançamento on the day and at the hour of the tap (#43), before the expected day or after it, up to next
  month's. One that was late counts in the month in which somebody confirmed it, and it is the previsto of its own month
  that stops waiting. Whoever paid on another day says so, or edits the lançamento. Its line
  becomes the lançamento's. The request carries the amount the person saw; with another one nothing is done (409).
  Of one that varies the real amount is asked for; what is shown is what the last one came to, since somebody
  last said an amount (`fixo_terms.said_in`). The form shows that one too, and sending it back unchanged with another day, name or categoria says no new amount.
- **An extrato confirms one too** (#85), by the rules of the next point, and nothing else does without a person: no run of the model that answers messages can. `previstos.settled_by`
  is empty then, the lançamento has the amount and the day of the bank and the name and the categoria of the fixo, and its line in the conversa says of nobody that they added it. See "What the casa expects" under "The conferência".
- **What people tell** is compared before it is recorded (`confirming.match`). The same counterparty, expected once around that day
  (10 days), with that amount, or up to double or half of an estimate: it is the previsto, and nheww says so. Another amount, a
  day further away, two that fit, or only the same name in the description: nothing is recorded, and nheww asks. The model
  can settle a doubt only after a question was answered in that thread. In a long document the line is set aside for the person.
  A payment told after somebody confirmed the previsto is compared with its lançamento, as a probable duplicate.
- **A change counts from a month on** (`fixo_terms` has one row for each), and replaces what was to count from later ones. A previsto
  that waits in one of those months follows it, in the conversa too, even if it was late; those of the months before stay as they
  were. Ending one is the same: from a month on it gives nothing. Nothing removes a fixo otherwise, because the
  lançamentos and what is late of the months before would lose what they came from. No lançamento is touched.
- **A new one** begins this month if its day is still to come, and otherwise the next. If this month's was
  recorded already, that lançamento is taken for it, so nobody is asked to pay twice. One of the two may have a categoria that the
  other has not. When several could be it, none is.
- **Merging two categories** moves the fixos too, and they are in the number the person confirms. **Deleting a message** takes
  the button away that it had led to; a fixo that a person created and a previsto that was confirmed stay.
- **Three that are only expected.** A pending lançamento says "Ainda não registrado", a parcela to come "a vencer", and a previsto
  "Previsto para", "Atrasado" or "Ainda não caiu". Their drawing is only a line, with no tint, because all three are money that is not in the figures; the icon and the words tell them apart.

### The coming months

`ahead.py` puts together the lançamentos (`money.py`) and the previstos that wait (`previstos.py`). The Painel and
`get_figures` both ask it, so "como fica janeiro?" gets the numbers of the Painel (#28). It stores nothing.

- **A period that has not begun** has three figures. What is expected in: the fixos of income, and any income recorded
  for it. **Committed**: the previstos to pay, plus everything recorded for it, which is the parcelas and
  whatever else has a day in it, less the estornos. **Free**: the first less the second, below zero too.
- **This month** keeps its figures of what happened and says apart what it still expects until its end (`still`): what
  comes in, what goes out, and what is then left. What is late from the months before is in it too, and only in
  it, so a late rent is not lost and not in two months.
- **Nothing twice.** An amount waits as a previsto or is a lançamento, never both, because the state of a previsto is
  derived from its lançamento. One paid ahead in December counts in December, and January no longer expects it.
  **Faturas are never added**: their purchases and parcelas count by their own day, and paying one is a transfer.
  The model is told so too, and that the bill of a card is no fixo. A cota is a limit and commits nothing.
- **Estimates.** A figure with an amount in it that nobody knows yet is marked (`estimates`), and so is what is
  worked out from it. The program says which; the app and nheww put it in words.
- **Behind a figure** are its lançamentos and its previstos, and the amount is of both. `count` is of the lançamentos,
  of which more can be asked for; the previstos are all there.
- **By categoria** the previstos are counted. By person and payment method a period that has not begun shows nothing,
  because nobody knows who will pay the rent, or how: the parts would not add up to the figure. nheww can
  still ask for one person or method, and is told that the fixos are left out.
- **The columns** go to the last month with something recorded, and to at least the third from now when fixos
  expect something in it. A fixo has no end, so its months are not all there, but any can be opened.
- **On the screen** (`web/src/ahead.tsx`) what is free is the largest figure of a coming month, or what is committed when
  nothing is expected in. Its letters are lighter, and so are those of "Até o fim do mês", under what happened in the month that runs. The
  column of that month has two parts, the filled one of what happened and an empty one on top; the amount over it is of both, as
  its height is, and its name says each. "Cerca de" is in the name of a figure, so that the amount fits on its line.
- **Longer periods** add up their months: `coming` of a year is what its next months have committed.
- **Metas** make money no longer free: `Outlook.left`, `InMonth.left` and `Still.left` are the only places that say what is
  free or left, and each takes `saved` off (see "Metas"). A month to come has nothing saved in it yet, and what a
  meta still needs is a plan and not committed: it is said on the meta, and lowers no figure.

### Cotas

A cota is the most the casa means to spend in a month on one or more categorias (#24). `cotas.py` keeps
them, and adds up `spent` with the rule of `money.py`: so an estorno lowers the use, below zero too, a
parcela counts in its month, and what is pending, excluded or only expected counts for nothing.

- **Each lançamento once** (#96). One with two categorias of a cota is once in it, and one with categorias in two
  cotas is whole in each. So the cotas are never added up: `Money.filed` adds up the month by the set of categorias
  that each lançamento has, and a cota, all of them together and "Fora das cotas" are each a choice among those sets.
- **It has no name of its own,** unless it joins others. It is called by its categorias ("Restaurantes e Delivery"), and follows
  them when they are renamed. A categoria is in one cota at most, by a unique row in the database.
- **How it is, from a month on** (`cota_terms`, `cota_categories`). A change, or removing it, writes how it is from this
  month on; the months before keep what they had. One made and removed in the same month leaves nothing.
  A past month shows its cotas and has nothing to change. A month to come shows none, because what it has is only
  committed; nor do weeks, years and dates, because the limit is of a month.
- **Who changes them.** People do in the Painel, and nheww when somebody asks for it (see "By asking"). Only a person removes one.
- **Two people at once.** A change carries the revision its author saw. With another one nothing is done
  (409), and the form shows what became of the cota and asks about a field that both changed.
- **Merging two categorias** moves the lançamentos of every month, so it changes the cotas of every month
  (`Cotas.follow`). If the one that stays is in no cota, it takes the place of the one that goes; if it is
  in another cota, the spending counts there. No limit changes. A cota left with no categoria ends. The
  person reads which of these it will be before confirming.
- **In the line of the month**, over the conversa, all the cotas together, once there is one, against the sum
  of their limits; until then, what was spent. A lançamento that is in two of them is there once, so the line can
  say less than the cotas add up to.
  The Painel says so in one sentence, only in a month in which some lançamento is in two (`Month.in_two`).
- **"Fora das cotas"** has only what is in no cota at all, and names the categorias of just that.
- **One that joins others** (#97), such as "Lazer" over the cotas of Restaurantes and of Viagem, has a name and a limit of
  its own and two cotas or more, which go on with theirs. What it used is the lançamentos in any of them, each once, and
  so is the list behind it. It joins none that joins others, and a cota may be in several. Its name is that of no other cota
  of the month. It is not in the line of the month, because its parts are there. It changes from a month on as the
  others do, its name too. The rules are in `Cotas.join` and `Cotas.change`, whoever calls them.
- **A cota that ends leaves the ones that join it,** in each month in which it is not there, whether a person removed it or
  its last categoria went. Its months are not written again for that: `Cotas.terms` gives a joint cota with the parts that are
  there in the month. It goes on with one part, and with none it ends. Whoever removes a cota, or merges or removes a categoria, reads this first.
- **On the page** a joint cota comes after the others, with a drawing that only it has and, in words, "Junta Restaurantes + Viagem".
  In its form the limit comes after the cotas, not first as in other forms, because until somebody types one it is their sum.
  "Juntar cotas" is there once there are two to join.

**Who is told, and when.** At 80% and at 100%, everyone, whoever spent it, once for each cota, threshold
and month (`cota_alerts`). It is looked for where the notifications look for everything else, after the
fact, and only in the month that runs.

| What happens | Then |
|---|---|
| one lançamento crosses both | One notification, the one of 100% |
| one lançamento takes two cotas past a threshold | One notification for each cota |
| it goes below, and above again | Nothing more that month |
| 100% after 80% | It takes the place of the first on the screen |
| the cota is made, or changed, or two categorias are merged, and it is already above | Nobody is told: whoever did it sees it |
| a lançamento in a month that is over | Nobody is told |
| the month begins with parcelas that already cross it | It is told at 10:00 of day 1, not in the night |

### Contas

A conta is a name, a bank, an agência, a number, a type, its owners and its holders (#74). `contas.py` keeps them,
`web/contas.py` is what a person does to them. The name, the bank, the type and one owner are needed.

- **Owners and holders are different things.** An owner is one of the people of the casa, with a login: one or more. A
  holder is a name as the bank writes it, and may be of somebody without a login: the conta of a child has the child as
  holder, and a parent as owner.
- **The same conta twice** is refused, with the name of the one that is there: the same bank, agência and number.
  They are kept as people wrote them and compared by what they mean (`same_number`): zeros in front, dots and spaces do
  not count, nor does a check digit that only one of the two has. Only a dash tells that there is one. `banks.py` knows the most
  common banks by all their names, with their codes at the Central Bank. Any other is compared by its name. One without a
  number is never the same as another. Rico is a bank of its own for the casa, but a brand of XP: a file with the code
  348, or 102 of the broker, may be of either, and `banks.of_code` gives both.
- **What leaves the server.** The model gets a line for each: name, bank, owners, and the last four digits when the
  number has more than four. The Painel, which devices keep, has the same and the type and the holders. Only the answer for the form
  (`GET /api/contas`) has the agência and the whole number, and no device keeps that.
- **Every cartão has the conta that pays it**, so a conta that pays one is not removed: the refusal names the cartões.
  One that is removed leaves the lists, and its row stays for what names it. Its name, and its number, can be used again.

**The principal conta** of a person (#88) is the one that counts when nobody says which. It is kept with the owners of a
conta (`conta_owners.principal`): one of both can be it for either, for both or for neither.

- **Nobody has to choose.** The first conta corrente of a person is it, and a second one does not take its place. A poupança or an
  investimento is it only when somebody chooses it, because daily spending seldom leaves from there. Once chosen it
  stays, also when a conta corrente comes later.
- **Whoever has a conta corrente has one.** When it is removed, loses that owner or stops being a conta corrente, the oldest
  of their others takes its place, and the answer says which in words (`moved`). With none left there is none.
- **Only people choose it**, in the form of the conta that is to be it. It cannot be unchosen there, only given to another.
  The form shows nothing of it to somebody with a single conta. What they chose is sent with the one that was principal as they saw it:
  if that is another one by now nothing is done (409), also when nobody touched the conta they are changing.
- **It changes no lançamento** that is there. The model is told whose principal one each conta is, and can only show the line that opens the form.

**In the app** (`contas.tsx`), "Contas e cartões" has each conta with its cartões under it. A cartão is registered from
the conta that pays it, and moves to another in its form. The Painel has only the cartões, for their faturas, and leads there.

**By asking** (#99, `save_account`), both are registered and changed at once, by the rules in "By asking".

- **A conta** needs its bank and its type in somebody's words. It is of whoever asks, unless they say whose. When nobody says a name it gets
  that of the bank, or "Poupança Banco Lua" when that is taken. One of the same bank, type and people is not registered again unless they give the new one a name.
- **A cartão** needs its two days in somebody's words. Its conta is the one they say, the only one there is, or the only one of the bank it
  is called by. When what they say is of another bank than the only one there is, or nothing tells which, nheww asks. The first cartão takes the purchases on credit that have none, as its form does, and the line says so.
- **The numbers.** The line of a new one says that the agência and the number, or the digits, are completed in "Editar", which opens the form at
  the first of them that is empty. For a conta that is there already, `open_form` gives a line that only opens it. The last four digits of
  a card that somebody says without being asked are registered, since the model sees those of every cartão, but never out of a whole number.
- **An extrato that waits** for a conta or a cartão goes on as if it had been registered in the app (`Toolbox.registered`).

**The conta of a lançamento** (#75, `moved.py`) is the one the money left, or reached when it came in. A transferência has two,
"De" and "Para", and either may be empty.

- **Nobody is asked for it.** It is the one that was said. Without that, it is the principal conta of the person, or empty.
  The payment of a fatura leaves the conta that pays the cartão, and reaches none. A transferência to a person of the casa,
  named as who received it, reaches the principal conta of that person; it is one lançamento, in no total.
- **What has none:** a purchase by credit card, which has its cartão, and a gasto, receita or estorno in cash or by
  vale. A gasto of which nobody said how it was paid gets one only when somebody says it: it may have been the cartão.
- **What was said stays, what nheww filled in follows** (`conta_filled`, `to_conta_filled`). When the person, the payment, the cartão
  or whoever received it is corrected, a conta that nobody said is worked out again. Correcting anything else
  touches none, so registering a conta changes no lançamento of before. "Não informada", chosen in the form, was said too.
- **The two are never the same.** Said to be, it is refused. When nheww would have filled one in like that, it stays empty.
- **In the conversa** a conta is understood by its name, its bank, whose or what type it is, or as the principal one (`Contas.meant`). Of several that fit, it is
  the one of the person. If that does not settle it, the lançamento is recorded without one and nheww asks which.
- **What left a conta** ("quanto saiu do Banco Lua este mês?") is a query of `ledger`: `left_account`, `reached_account` and
  `no_account`, which counts the lançamentos whose conta nobody knows, for the answer to say how many they are.
- **Everywhere it is told,** it is by the name the conta has now, also one that was removed: details, history, the full list and the search
  of the conversa. A previsto that is confirmed has the conta of the month before, if somebody said it. The parcelas of a
  purchase have one conta when they are recorded together.
- **In the form** (`web/src/moved.ts`) the conta appears only in a casa that has any, already filled in as nheww would. The rule is
  written there again to show it at once; what is not chosen is not sent, and `moved.py` decides.

### The conferência

An extrato says what really happened, and people do not tell everything. The conferência (#72) goes through one or several (#81) until each movimento is a lançamento.
It takes extratos of contas and faturas of cartões (#82, see "The bank's fatura"), in any format (#80), finds what is right already (#76), corrects what is nearly right and adds what nobody told (#77), and asks people
the rest (#78). What waits for their answer is a pending lançamento.

| | Where |
|---|---|
| An extrato in its one form, whatever file it came in: whose it is, its days, its balances, its movimentos | `Extrato` in `extrato.py`. A new format only has to give one |
| An OFX into that form | `ofx.py` |
| Is a file an extrato, and of which conta? | `recognising.py` |
| Any other file into that form: a part at a time, the sum, what was not read | `Readings` in `reading.py` |
| The columns of a table, and its rows by them | `columns.py` |
| The lines of a text, a PDF, a scan or a photo, and the check of each | `linereading.py` |
| Amounts, days and years as banks print them | `printed.py`, without a model |
| What somebody asked to leave out | `leaving.py` |
| Which lançamento a movimento certainly is, which are nearly right, and the sum | `comparing.py`: facts go in and pairs come out, without a database, a model or a clock |
| What the words of a bank say alone: who, how, and money that only changes place | `bankwords.py`, likewise |
| The two sides of a transferência, and whose name the bank wrote | `sides.py`, likewise; `bankdays.py` has the working days |
| What the bank took back itself | `cancelled.py`, likewise |
| What people told and the extratos do not have | `absent.py`: which ones are listed, and when. What an answer does is in `reconciling.py` |
| Money that only changed place, as one lançamento | `transfers.py` |
| The tables, the steps, and what each movimento came to | `Conferencias` in `conferencias.py` |
| What is asked of the model, and the check of its answer | `settling.py`, without a database |
| The yields of a month as one lançamento: what is in the sum, its day, and what stays of what a person made of it | `yields.py` |
| The order in which movimentos are settled, what an answer does, and what is written | `Reconciling` in `reconciling.py` |
| What is asked, in words, and the answers that a tap gives | `Asking` in `questions.py` |
| What an answer in somebody's own words means, and the check of it | `answering.py`, without a database |
| Taking all of it back | `undoing.py` |
| When: apart from the messages, with credits or without | `Engine.compare` |
| Over HTTP, and on the screen | `web/conferencias.py`, `conferencias.tsx` |

**From the file to its item.** Every file is glanced at before the message goes any way (`Engine._extrato`). The program tells first whether it can be an extrato at all
(`may_be_one`: two lines with a day and an amount, say), so most receipts cost nothing. Then one small call (`recognise`) sees its first 30 lines and its last 8 and says whether it is an
extrato, a fatura or something else, whether the words with it only ask something, and which conta it can be of. An OFX sent without words needs none.

- **A question** ("quanto saiu neste extrato?") is answered as any other message, and nothing is opened.
- **A fatura** goes the same way as an extrato, of its cartão. See "The bank's fatura".
- **Not sure:** the item asks whether it is an extrato. "Não é" sends the message the ordinary way, without sending the file again.
- **Which conta:** its number decides when the file has one, by the program alone. Else the bank and the words that came with it. When one conta fits, it is that one; when several do, the item has a
  button for each, while the file is being read. When none does, people are offered to register it.
- **A new conta** (`recognising.proposed`): bank, agência, number, kind and holder, as the file says them, are kept with the reading (`readings.proposed`) and fill in the form of a conta. The whole number goes
  in the answer to that form and nowhere else: not into the conversa, not to a model (but for a picture, which has no masked text: the model that reads it sees what is on it), and no device keeps it. Who it belongs to is filled in when the first name of the holder is the name of one person.
  Only a person makes the conta, by saving. The extrato gets it in the same transaction (`Readings.registered`), and so do the others that say the same number, and those whose conta is registered on its own page.
  "Agora não" closes the form, and that extrato waits.
- **A new cartão** is proposed in the same way, by a fatura that says the last four digits. Once it is registered the fatura is read and compared like any other.

**Several files, one conferência** (`Conferencias.open`). The casa has one that is not finished, or none. An extrato goes into the one there is, whoever sent it, by the app, Android or an atalho, at any step up to
the last. That is looked up and written in one transaction, so two people who send at once make one.

- **Each file of a message goes its own way:** the extratos into the conferência, a receipt to a run of its own. What was written with them ("ignora as compras da Loja Azul") holds for all of the extratos in that message and for no other.
- **While it asks,** an extrato that joins takes it back to `comparing`. Nothing that was settled or answered is touched. The questions that people were asked stay on the screen, can be answered meanwhile and keep their order;
  what the new one brings comes after them (`pending_entries.round`).
- **Its item stays where it is.** When people talked since it began, whoever sent the file is told, in an answer to it, that it went in.
- **It begins by itself** ten minutes after the last file arrived (`active_at`, `Conferencias.due`), by the clock of the database, so also after a stop. "Pode conferir" is the same, now.
- **How the ten minutes and a file that waits meet.** While nheww has something to read by itself, nothing begins, neither by itself nor by a tap; when it has read it, and the ten minutes are over, it begins at once. What waits for a *person* holds up nobody:
  whether it is an extrato, whose it is, a conta to register, a sum that is wrong (`extratos.held`). The others are compared without it. As soon as somebody answers, it joins like any other that comes late. With nothing but such files
  there is nothing to begin.
- **It does not end by itself** while a file still waits for a person. When somebody ends it, or after three days without an answer, that file is left out, and its message gets an answer that says so.
- **One can be taken out** ("Descartar") until it is compared, and not after. "Desfazer" takes all of them back together.

**What two of its extratos both have** is one movimento (`Conferencias._count`). Each lists all that happened on a day it covers, or all until the file was made, so a day has as many movimentos of one amount as the extrato
that has the most of them: the second of two equal ones here is the second one there. The first is compared, asked about and shown, and the others point to it (`movimentos.same_as`). With an earlier conferência it is the same rule, a step later (`_seen_before`).

**"Conferida até 30/11"** (`checked_until`) is worked out each time: from the first extrato of the conta that was compared, as far as the next ones go on without a day missing. The day on which a file was made is not whole (`extratos.whole_until`):
DTSERVER of an OFX, "emitido em" in the others, or else the day it was sent. An undone conferência does not count, so undoing takes the day back. Of a cartão it is the closing of the last fatura, as long as no month is missing (`faturas.checked_until`).

**From the file to movimentos.** Reading and deciding are two steps: a reader only makes an `Extrato`, and nothing after it knows what kind of file it was.

- **No figure comes from the model.** Of a table it says once what each column is, and the program reads every row: one column with a sign, a debit and a credit apart, a column that says D or C. Of
  anything else it says which lines belong to which movimento and which to none, 50 lines or 7,000 characters at a time. It quotes the amount and the day, and the program looks for them in the text of those very lines. What is not there
  is refused with the reason, three times at most.
- **Every line has an outcome** (`reading_lines`), written in one transaction with the others of its movimento. So a stop loses no line and reads none into two, and a movimento cut by the end of a part comes whole in the next one.
- **Two columns on a page** put two movimentos in one line of the text of a PDF ("03/11 SABOR MINEIRO 45,90 12/09 LOJA AZUL 03/10 120,00"), as some faturas are. The program cuts it before it is shown to the model, only where each part begins with a day and ends with its one amount (`printed.side_by_side`).
- **The day of a line of a fatura** that begins with one is that one, whatever the model says: it took the "03/12" of "ANUIDADE TIT-PARC 03/12" for it.
- **What goes on in the next part** (`Read.unfinished`) is never lost because another line of its part stayed wrong.
- **Years that are not written** come from the period in the file, or else from the day it was sent, and go back when the months turn (`printed.Year`).
- **The sum decides.** When it is wrong, or a table was not understood, all is read once more, with what was wrong, and the better of the two counts. The second reading thinks hard when it has 8 parts or fewer (`HARD_PARTS`). If it is still wrong, nothing changes
  before a person sees what the bank says, what the movimentos give and the difference, and taps "Continuar assim mesmo" or "Descartar".
- **What was not read is named** (`extratos.missed`): the lines, the pages, or from where on, past 60 pages or 1,500 lines. It is on the page before anybody begins.
- **What people wrote applies.** "Ignora as compras da Loja Azul": the model says which movimentos that is (`leave_out`), and they come to `out` from the start, listed apart. They count in the sum.
- **Nobody else's numbers.** CPFs and numbers of contas are masked before a line is kept or sent (`hidden`). Only a picture itself goes to the model as it is.
- **Apart from the messages**, as the comparing does: with credits or without, again after 1, 10, 60 and 240 minutes when the model does not answer, and after that with what was read. The daily limit is looked at before it begins.

| Tried with the real model on 29 and 30 December 2026, with invented extratos | Movimentos right | Tokens in / out | Time |
|---|---|---|---|
| PDF text of five banks, 46 to 82 lines | 110 of 110 | 4,000–24,000 / 4,000–11,000 | 13–38 s |
| CSV of seven forms, 40 movimentos | 280 of 280 | 1,900–2,900 / 180–2,800 | 1–10 s |
| 39 lines | 12 of 12 | 2,000 / 2,500 | 8 s |
| the same, thinking hard | 12 of 12 | 15,000 / 11,700 | 43 s |
| 300 lines | 120 of 120 | 21,000 / 11,400 | 33 s |
| 1,503 lines | 700 of 700 | 127,000 / 70,000 | 217 s |
| A scanned page and a screenshot | 25 of 25 | 9,500 / 6,000, without the pictures | |
| 31 December: four forms of one extrato, 12 movimentos each (a CSV with one column of amounts, one with two, a PDF with the columns out of order, an OFX) | 384 of 384, in 8 runs | 11,000–22,000 / 3,000–11,000 | |
| 31 December: a fatura as PDF, by what the purchases were for, two cards, 157 charges in 237 lines; and one with two columns side by side | all, 157 of 157 and 8 of 8, in 7 runs of 7 once the faults below were mended | 18,000–51,000 / 20,000–28,000 | 67–98 s |

Thinking hard found nothing more and took five times as long, so the first reading does not.

**The steps** are in `conferencias.step`:

| Step | It waits for |
|---|---|
| `collecting` | "Pode conferir", or ten minutes without another file |
| `comparing` | nheww |
| `asking` | people: what is left are doubts, or files that they have to say something about |
| `finished` | nothing: no doubt is left, somebody tapped "Encerrar" (`ended_by`), or nobody answered for three days |

**What is certain.** The same amount, the same way, a conta it can be of, and a day that is the bank's or up to three before it: what is paid on a
Saturday is entered on Monday. One lançamento for the movimento, and one movimento for the lançamento. Of two equal movimentos with one lançamento the
nearest in days gets it. With two lançamentos that fit, neither: nothing is guessed.

- **The names,** only when the day differs. What was told may be on no extrato, and the next day the bank has the same amount from somebody else. So a pair of two days whose names have no word in common (`bankwords.share_nothing`, `Reconciling._not_by_chance`) is not certain: the
  model looks at it, or people. Of the same day it stays certain, and so when the bank names nobody. Measured with the real model on 31 December 2026, on eight pairs of two days without a name in common, four of them another purchase and four the same one under the name of its company: before, all eight were linked, and so four wrongly. Now none was, in 13 runs: what is another purchase is a new one or asked about, and what is the same one is linked or asked about. What it costs is one tap ("É o mesmo") the first time that a company has another name than the one people use: after that the words are known, and nobody is asked.

- **The conta.** One that a person said is the only one it can be of. One that nheww filled in is a guess, so any other conta of the same person fits as
  well; neither is preferred. Without one, any fits. Linking puts the conta of the extrato there, as said.
- **Never:** a purchase on the cartão, what was paid in cash or with a vale, another currency, what is excluded, pending or expected. Of a transferência, each side
  whose conta is known is a movimento of that conta, so it has two conciliações when both extratos are sent.
- **In the history** of the lançamento it is a row of its own ("Conferido com o extrato"), which leads to the conferência. Nobody is notified of it.

**What becomes of a movimento,** in this order (`Reconciling._compare_some`). After whatever was done it begins again, and only step 9 costs anything:

1. An earlier extrato of the conta had it: it is what that one came to, and a doubt that waited there waits here instead. A day has as many movimentos of an amount as the extrato that has the most of them. Neither
   the words nor `FITID` are compared, because both change between two files.
2. It is money that people told for a meta, or that only changed place (see "Money that only changed place"). What that is still at, no other step takes for something else.
3. It is a parcela of a purchase that was told, or that another fatura had (see "The bank's fatura").
4. It is certainly a lançamento, as above. Two coffees of one day, told twice, are paired in order (`comparing.equal`).
5. The bank took it back itself: both movimentos are nothing.
6. On a fatura: a payment, parcelas paid at once, an anuidade or another charge of the bank, or an estorno whose purchase is there. On an extrato: a yield.
7. People said before what these very words are, or the casa expects it: see below.
8. The words say that it is a fatura being paid, or perhaps cash or somebody of the casa: a doubt, unless there is a rule that knows it. As a gasto or a receita these would be wrong in the figures. Otherwise, when the words always
   meant one contraparte, its nearly right lançamento is corrected, or a new one gets the categoria that everything of that contraparte has.
9. The model says, 10 at a time: this lançamento, a new one, or a doubt.
10. With nothing left to settle, the parcelas that a closed fatura should have and has not are asked about (`not_come`), and last what people told and no extrato has is listed (`absent`): an answer to anything else may still find one of them.

Whoever ends it while it compares leaves what nheww had not come to as a doubt ("unclear"), so that all of it stays as a lançamento pendente (`Reconciling.end`).

**What the casa expects** (#85). The program finds a previsto by itself when the bank writes the whole name of its contraparte, with the amount and about the day that `match` asks for; of a name of one word, or an amount that varies, only one
of the two may be loose (`confirming.named`). Otherwise the model says who it is, and is told whom the casa expects to pay. Then `Reconciling._add` decides:

- It surely is a previsto that waits: the previsto is confirmed. It may be, and may not: people are asked.
- Somebody had confirmed that previsto already, on any day and with an estimate: its lançamento is corrected, and the previsto stays confirmed (`confirming.confirmed`).
- A fixo confirmed late has a lançamento near the day of the next one, with the same amount. While the previsto of the month of the movimento waits, only the very same day makes it certain (`confirming.of_another_month`). Otherwise people are asked which one it is.

**The yields of a month** (#85, `yields.py`) of one conta are one lançamento, "Rendimento de novembro", a receita from the bank. Nothing is asked.

- **Its amount** is the sum of its conciliações with `adds_up`, those found by another extrato (`by_twin`) left out. So an extrato sent twice, half a month and then all of it, or two that overlap, add each movimento once.
- **Its day** is that of the last yield in it. It is always in its month, and never one that did not come yet.
- **Less than it yielded:** a tax on a line of its own (IR, IRRF or IOF with a word for a yield or an investment, `bankwords.taxed`) and a yield that is taken back are in the sum while something is left of it. A lançamento is of more than nothing, so what would take a month to zero or
  below stays out: a yield that is taken back is asked about, and a tax goes to the model, as any tarifa. An IOF that names neither is a gasto.
- **What a person did stays.** While its amount is that sum, nobody changed it. Once it is not, more yields are linked to it and its amount is left alone; the page and the form say what the extrato adds up to. So with its day. When a person excluded it, what else that month yields stays out too.
- **Told by a person** ("rendeu 3 reais este mês"), a receita of that month whose description says that it is a yield, with an amount like the sum, becomes the lançamento of the month and is corrected.
- **On the page** it is one line, and one in every count.

**Money told for a meta** (#85) is in `savings` and is no lançamento, so the conciliação has a `saving_id` in place of a `transaction_id`. It is that money when the words of the bank say that it was invested or stayed in the casa, with the same amount, going the
same way, up to three days later. In the extrato of a poupança or an investment the way is the other one, and one that is told may be on both extratos. The meta does not change, and the page names it. What was told of no meta is a transferência, as below.

**Money that only changed place** (#84, `transfers.py`) is one transferência with the conta it left and the one it reached. It has a conciliação for each side that an extrato shows, from one conferência or two, in any order, and is in no total.

- **Two sides** are the same amount, out of one conta of the casa and into another, at most one working day apart, whichever bank entered it first (a TED of Friday that arrives on Monday, a Pix of Saturday that one bank enters on Monday). Weekends and national holidays are no
  working days (`bankdays.py` works them out, the movable ones from Easter, with no dependency). Holidays of a state or a city are taken for working days, so a side that arrives after one may stay apart. What each bank says of the other side has to fit: a
  Pix to Ronalda is not the 80 that Bruno got that day. A pair is certain when nothing else can be either of the two. It is not when the two are of different days, one bank names nobody, and whoever the other names has another conta of which no extrato has those days: it may have come from there. With every extrato sent, nobody is asked that. Two of 500 between the same contas on one day are two, and which goes with which changes nothing. When it is not certain, one question
  is asked, about the side that went out, or about the one that names nobody, and the other side waits for that answer (`draft.waits_for`).
- **One side.** The name decides, and nobody is asked: all of the holder's name, or two whole words of it with no other name after them. The middle may be cut to initials, or left out. "BRUNO L", a longer name than the holder's, or the name of a contraparte that
  the casa pays is asked about once and then remembered. The holders of a conta that has none written are its people, by their other contas and their logins. The conta on the other side is the only one that person has; of several, the one at the bank that is written there, and otherwise it stays empty.
  One whose own extrato covers those days and has nothing of it is not it. All that is nheww's guess (`*_filled`), so the extrato of another conta corrects it.
- **A salary may have the holder's own name.** Money that came in and that the bank calls a salary is no transferência, unless the extrato of another conta shows it leaving for its holder. When nobody told it and no income is expected, the program records it alone, from "Salário", because the bank does not say who paid: the model took it for money of the casa 3 times in 6. Money that came in with the holder's name and from no conta that is registered is
  asked about, once. So is what comes with a CNPJ next to the name, because the company of somebody of the casa has a conta of its own.
- **Its day** is the one it left, by the bank. With only the other side known it is that one's, until the first arrives. A day that somebody told stays while the bank may have been slow.
- **What people had told** stays the lançamento, with its description, notes and who told it. A gasto to Bruno, or a receita from Ana, becomes the transferência: it loses the categoria and is under "Corrigidos". A conta they said that is not the bank's is corrected. When both told it, each
  their side, one has to go, and nheww excludes nothing: people are asked ("twice"), and only a tap answers, because it is that person who excludes it (`web/conferencias.py` hands `exclusion.exclude` in). Something else with that amount and day is asked about ("which"). A gasto in parcelas, or one
  of a fixo, keeps its kind, and both movimentos are linked to it.
- **Cash.** What begins with "saque", or is a "depósito em dinheiro", is a transferência to or from "Dinheiro", which is a way to pay and no conta. What was told as paid in cash is never linked to it, nor to any movimento. A purchase with "saque" in its name is asked about.
- **Investments.** Money put into one, or taken out, goes to the conta of the same person at that bank, a poupança or an investment, when there is one of that kind. Contas that invest what is left every night have dozens of these in a month. Each is a lançamento, as each is a movimento; on the
  page they fold into one line when a list has more than three, so the purchases can be seen.
- **An answer about one side settles the other,** also in a conferência that is over: `Transfers.settle_now` looks again after each.
- **Undoing** one of two conferências leaves the transferência with the other's side, and its own side as it was before (`undoing._sides`). A lançamento that went because it was told twice stays out while the other conferência has the one that stayed.
- **What it cannot know:** two transferências of one amount, a day apart, of which only one side each was sent, look like one. They are in no total, but the contas are wrong.
  Several of one amount between the same contas on nearby days may be paired across the wrong days, with the same result.
- **A purchase with the debit card** is never taken for a transferência that people told, also when the amount, the day and the conta are the same. The model may still say that it is one, as when a wallet is filled.

**What the bank took back itself** (`cancelled.py`) never happened: a Pix scheduled and refused, one received and sent back, a purchase with the card with an "Estorno de débito" of the same day. When both are here and nothing else can be one of them, neither is a lançamento
(a conciliação with nothing). When only the second is left, people are asked, unless the bank says which shop gives back a purchase: that is an estorno like any other, and goes to the model.

**Nearly right** is the same contraparte, at most 10% or R$ 5,00 off, whichever is more, and five days. The amount becomes the bank's. The day too, unless the bank's is up to three days after it;
when it changes, the hour goes, because it was of the other day. All else stays. It is a correction as in the app (`Store.correct`), so parcelas, figures and what a fixo came to follow.
**Only what an extrato would show is corrected.** A lançamento of a day that no extrato of that conta covers was not told wrong because its movimento is missing: it is most likely another purchase of the same place. When its amount or its day is right all the same, people are asked;
when neither is, it is not even offered, and the movimento is a new one (`Reconciling._item`). What is certain stays so: the same amount up to three days before the bank's day, also before the first day of the extrato.

**What the model may say.** One tool, which no other run has, and which has no field for an amount or a day. `settling.py` checks the whole call: an entry that was not listed under that movimento, one given twice, a field
that does not go with the answer, a categoria that is not there, a new one that looks like a lançamento told as paid otherwise. If one thing is wrong nothing counts, and it is told what. After three answers what is
still wrong is a doubt, and the rest is asked anew. A person's name is no reason for a Pix, so that is a doubt unless the contraparte has a history. What always had one categoria gets that one, whatever the model says, and a second one only when a memória names it.

**While it thinks, people go on.** What it said is done under the lock that recording takes, after looking at the ledger again: what was told meanwhile is linked, and a movimento that has a candidate now which the model did
not see, or saw otherwise, is asked anew. Movimentos and their lançamentos are written in one transaction, so a stop loses the answer of one part and nothing else.

**What the bank calls somebody** is kept nowhere apart: it is read from the movimentos and the lançamentos they are now (`movimentos.called`). So who corrects the contraparte of one corrects what the words mean, and what is erased is
forgotten. What a person said counts before what the model did. Two contrapartes for the same words mean that they name nobody, as those of a payment company.

**A doubt** is a row of `pending_entries` with a `movimento_id` and a `why`, in no total. It has no line of its own in the conversa and no run is told of it: it is asked about, as below. It can also be completed with the form of
any lançamento but for the amount and the conta, unless only a tap answers it. All of that works after the conferência ended too. If somebody tells it instead, or corrects the lançamento it is, the doubt goes. An excluded lançamento, and a doubt answered with "Não registrar", stay out:
no extrato brings them back. That says nothing of the next payment to the same person.

**A question** is about all the doubts with the same words of the bank, the same way and the same kind of doubt; which lançamento one is, and which fixo, is asked of each movimento.
It is stored nowhere: `Asking` works it out of the open doubts each time, so what was told or corrected meanwhile is asked no more, and what came to a group while it was on the screen is answered with it.
Any of its doubts finds it. The item in the conversa shows the first, with its number, and the page shows all.

- **A tap is a whole lançamento** (`Option.gives`): contraparte, description, categoria, how it was paid, the conta, and who has that conta, or who answered when several do. The categorias offered are the ones that contraparte had, and then the
  ones that are most often paid that way; the others are one tap further. Where the bank names nobody, there is no such button.
- **In one's own words**, in the conversa or on the page: a small run with one tool, which has no field for an amount or a day. The program checks it, three times at most. It can tell the movimentos of a question apart, and say that
  the words are about something else. Then a message goes on as any other, as if nothing had been asked.
- **Which question a message is about.** A reply to the item is about its question. Another message is held against the question by the first step while the question is less than ten minutes old (`thread_minutes`), or when the message
  names what is asked about. The app sends which question was on the screen when the person began to write (`asked`), so an answer is never taken for the question that came in its place.
- **The first answer counts.** Whoever comes after is told who was first (409). The same tap sent twice is done once.
- **What a person says may raise one more question:** there is a lançamento told as paid otherwise that it may be, or a fixo that is expected. What they said is kept in the draft, so "É outro" is all it takes. A lançamento that somebody said it
  is not (`not_these`) is never linked to it, not even when the amounts become equal.
- **It is remembered** by the lançamentos themselves, as above: what people answered of the same words counts before the rest of what that contraparte had, and holds for money that changes place too. Two different answers for the same words, and it is asked again.
- **Its end.** Three days after the last answer or the last question (`active_at`) the scheduler ends it. What waits can be answered on its page. One that could not begin, because all its files wait for people, goes after the same three days.
- **On the screen**, a question that takes the place of another takes no tap for 0.6 seconds: the second half of a double tap was meant for the one before.

**Its runs** that say what each movimento is think at the level of ordinary messages (`NHEWW_REASONING_EFFORT`, `high`), and have 64,000 tokens and 10 minutes for an answer (`patient`); no others do. The daily limit is looked at when it begins and not after that (one that would begin by itself waits for the next day), and does not count them: one extrato may need a hundred. Without credits it waits with
the queue and goes on with it. When the model does not answer it is asked again after 1, 10, 60 and 240 minutes, and after that the part is left to people.

They thought with `max` until it was measured, on 31 December 2026 with the real model, invented extratos and the same code:

| | Held, `max` | Held, `high` | Time of these runs | Tokens written |
|---|---|---|---|---|
| An extrato of 100 lines, 22 of them told before | 9 of 10 | 9 of 10 | 128 s and 67 s | 32,500 and 17,100 |
| The month of the casa, 45 movimentos in three files | 8 of 8 | 4 of 4 | 105 s and 32 s | 27,000 and 8,000 |
| Eight pairs of the same amount by chance | 4 of 4 | 9 of 9 | 86 s and 32 s | 21,000 and 7,700 |

What is held is what these runs said: a fault of the program, or of the reading, is not counted here. The one miss was the same with both: the two purchases at a pet shop, which no categoria covers, were put in one instead of asked about. So `max` was no better, took two to three times as long and
wrote two to three times as much. One of its answers had 61,465 tokens, close to the most there may be; with `high` the longest had 20,278, and nearly all less than 10,000. Only the second reading of a file whose sum was wrong still thinks with `max`: that was not compared.

**What 100 lines cost:** 65 to 100 seconds from "Pode conferir" to the questions, 15,500 tokens read (most of them cached) and 17,100 written, in 6 calls. That is about US$0.012 at the list price, and twice that at peak. 78 movimentos had not been told; the model was asked about 35 in 4 parts, and the program settled the rest.

**Apart from the queue.** It is a task of its own, so people are answered meanwhile. It settles 20 movimentos in a transaction and lets the others go on; the
item counts each time. The next few are looked for from the start, so what was told in between is a candidate. The step is left in the same
transaction that finds nothing more. Whatever changes the ledger wakes it again while it is `asking`, to link what people told. All of it is in the database, so after a stop it goes on from there.

**What the extrato does not have** (#86, `absent.py`). A lançamento that the bank would surely have by now and has not is listed on the page, under "Não estão no extrato", with "Excluir", "Manter" and "Era de outra conta ou cartão".
nheww takes none out. Whoever reads the list may exclude what is on it, so it rather leaves one out than lists a wrong one:

- **Which ones.** Paid in a way that leaves a mark at the bank: never cash, a vale or "outro", and one that nobody said how it was paid only when somebody said its conta. Every conta or cartão that it can be of has its day whole: the one that was
  said, or else all of whoever paid (a cartão that may be theirs, of a purchase by credit card). Without a conta of theirs nothing is known of it. Never an estorno, a purchase in parcelas (a missing parcela is asked about, `not_come`),
  a yield, or a transferência of which the bank has one side.
- **Its day is whole** when the extratos have it and the three days after it, or up to the next working day when that is later, because the bank enters the purchases of a weekend then. So the last three days of an extrato wait for the next one. Several extratos
  count together. One with something that was not read, or with a wrong sum, says nothing of what is missing, and its page says so. A fatura has to be the closed one. One whose last purchase is more than seven days before the closing may have been
  made before that, and counts only up to that purchase. A purchase of the first two days of a fatura may be on the one before, which has to be there too.
- **Not when a movimento may be it:** one of the same amount, up to five days off, that waits, that somebody left out, or whose lançamento is excluded.
- **When.** After every question and every file, since an answer may find it: only then does `Reconciling._compare_some` ask for the list, and again after each change of the ledger, so one that was corrected or excluded elsewhere leaves it. While something is
  on it the conferência asks (`step`), its item says how many there are in one line that leads to the page, and phones are told once. It is no question of `questions.py`: no words answer it, so "pode excluir" excludes nothing.
- **Once.** A row of `absent` for each conferência and lançamento, with the contas it could be of and what was said. A later conferência does not list it for one of those contas, whatever the answer was, or none: whoever ends it without answering keeps them all.
  They can still be answered on the page of one that is over.
- **Answering** (`Reconciling.answer_absent`, `POST /api/conferencias/{id}/absent`). Many can be kept at once, those that the person saw. One at a time is excluded, by `exclusion.exclude`, which only `web/conferencias.py` hands in, or moved. The first answer
  counts, and nobody excludes a lançamento that changed since they saw it.
- **One that was moved** is compared again at once. If its new extrato had it as something nobody told, and so another lançamento was added, that one goes and the one that people told is the movimento, with their words (`_in_place_of_added`). Not when somebody changed the
  added one, a fixo came to it, or there is a doubt which it is: then both are there to be seen, and it is listed again. From a cartão to a conta nobody knows how it was paid any more, so the method is unknown.
- **Undoing** brings back what was excluded here and the contas as they were, and forgets the answers. When two conferências wrote to the same lançamento, the later stays, and goes back to what was before both (`Store.put_back`).

**The sum.** Opening balance, plus the movimentos, should be the closing one. An OFX seldom has the first: then it is what the
extrato of that conta that ends on the day before closed with. Without either balance it says that the sum could not be checked, and goes on.

**An OFX as banks write it:** closed tags or not, more after its end, amounts with a point or a comma. The sign counts and not the type, and the day is the one that is
written, whatever the time zone. A row that is a balance ("SALDO ANTERIOR", "SALDO DO DIA") is no movimento; whole known phrases are, so that "SALDO PAGAMENTO COLABORADORES" stays one.
`LEDGERBAL` closes the extrato when it is of its last day or before; of a later day, it says nothing of it. `FITID` identifies nothing: banks repeat it and change it. A file without its end is refused.

**Undoing it** (#79) leaves the ledger as if the extrato had never been sent: each lançamento, the figures, what was expected, and what was learned. A person does it on its page, after a
confirmation with the numbers, while it is open and until the end of the 30th day after it ended. `undoing.py` is one transaction, under the lock that recording takes, so what the model or an
answer brings meanwhile finds nothing to write to; the thinking is cut short, and the next extrato does not wait for it. The second of two people finds it done. Nobody is notified. The item
and the page stay, and say who did it. The same file can be sent again, and is worked from the start. The contas that were registered for it stay.

- **How.** Every write of a conferência to a lançamento is a row of `entry_changes` with its number and with `touched`: the raw columns it wrote, before and after, of the lançamento and of its purchase.
  Undoing puts them back, the last one first, and takes out what was new, as an exclusion that is final does, but at once. There is no list of cases. The confirmation counts what the same
  plan would do.
- **What a person corrected since stays,** all of it, whatever they corrected, in the app or by asking nheww. The page names it. What was done in one go (the parcelas of a purchase) stays or goes in
  one go. A reaction or a reply is no correction.
- **What a person excluded stays excluded.** Brought back, a corrected one is as before the conferência, and an added one as it was excluded.
- **Two conferências with the same lançamento.** When the earlier one is undone, a lançamento that the later has too stays, and what was done to it is from then on what the later one did, so undoing that one
  takes it back. When the later one is undone, the earlier keeps what it had found, and what it only got from an answer given in the later is asked in the earlier again
  (`conciliacoes.by_twin`, `pending_entries.asked_by`).
- **A previsto** that it confirmed, by itself or by an answer, waits again, on its line in the conversa. **Money of a meta** is only unlinked.
- **The yields of a month** go. When another conferência has some of them, the lançamento stays with the sum of those (`yields.add_up_again`), unless a person had changed its amount. When only what was taken from them is left, it goes and people are asked what that was.
- **Before it begins** there is nothing to undo, and its page offers "Descartar". An undoing that comes in all the same takes away what is still being read (`readings`), and what a reading brings after that is not
  written. What was asked to be left out is so no more: when the file is sent again, only the words that come with it count.

**So whatever a conferência comes to do is undone too, if it** writes to a lançamento only through `Store.add` and `Store.correct` with `conferencia=`, or hands `keep_change` what
`Store.differences` gives; never deletes the row of one, but excludes it (with `status`, `excluded_at` and `excluded_in` in `touched`); and says what a movimento is in `conciliacoes`, and what it asks in
`pending_entries`. A new table that has rows put back is added to `Store._KEPT` and `Store.rows_of`. Anything else it writes has to follow from these or be cleared in `undoing._forget`. A reference to a lançamento is `ON DELETE SET NULL` or
handled in `exclusion._erase`. What reads conferências or extratos leaves out those with `undone_at`. A lançamento that adds up several movimentos is added up again when one of two conferências goes.

**The form** of a lançamento with a conciliação says under the amount and the day that they came from the extrato, or what the extrato has when they differ. They can be changed all the same.

**What is kept** of the bank's words has a CPF without its first and last digits, and the last four of the number of a conta. The agência is hidden next to such a number, and of a conta of the casa wherever it is. A CNPJ stays. When a message is deleted, its
extratos that were not compared yet go. With the last of them, or when somebody taps "Descartar tudo" before it begins, the conferência goes, and its item says so. What was compared stays.

### Cartões and faturas

A cartão is a name, the conta that pays it, a closing day, a due day (#27), and the last digits of each card that buys on it, with
who uses it and whether it is the holder's, an additional or a virtual one (#74). That somebody has no login is kept as nobody
in particular. No two cartões have the same digits; those of one that was removed are free. `cartoes.py` keeps them, `web/cartoes.py` is what a person
does to them, and nothing that runs the model changes one. **No fatura is stored**: which lançamentos are on
one is worked out each time from their days, so a correction, an exclusion or a parcela that moves needs no
second step. A fatura is called by the month it closes in. Once the bank's was sent, that one counts instead (see "The bank's fatura").

- **What goes where.** What was bought before the closing day is on the fatura that closes then; what was
  bought on that day or after it is on the following one. The day is the one it happened on, by the casa's clock.
  An estorno lowers the fatura of its own day. The parcelas go one to a fatura, from the one of the
  purchase on; a parcela moved by itself to another day goes by that day.
- **Days a month does not have** are its last day: closing on the 31st closes on the 28th of February. It is due
  on the first due day after it closed, which may be in the next month, or in the next year. The same day for both is refused (`SameDay`).
- **New days** (`cartao_terms`) count from the month after the last closed fatura that has something on it, so
  no closed fatura changes. With none closed, they count for all, which is how a typing mistake is put right.
- **Which cartão** is `transactions.cartao_id`. With one cartão the store fills it in. With several, a purchase
  is recorded without it and nheww asks after, as it does for the payment method; until somebody answers, it
  is on no fatura, and the Painel says how many are like that. An unregistered card stays without one as well.
- **Paying a fatura is a transfer** that names the cartão. It spends nothing: the purchases already counted,
  each on its own day. It pays the last fatura that had closed by its day, and part of it may be left.
- **Faturas and months are different periods**, so their totals are never added or compared. The result of
  `get_faturas` tells the model so.
- **A cartão that is removed** leaves the lists, the choices and the notifications. Its row stays, and
  its lançamentos keep its name. The name can be used again.

**In the app** (`cartoes.tsx`). The Painel of this month has the faturas of now: the closed one until its due day,
the open one and the next. Each is a row, which says whether it is paid, and opens its page
(`#/painel/fatura/3-2027-01`), from which one goes to the ones before and after. The form of a lançamento asks which
cartão when the payment is by credit card: with one it is already chosen, and with several somebody has to
say, if only "Outro cartão". Of a transfer it asks whose fatura it paid, and that can be left out.

At 10:00 of the day before a fatura is due, everyone is told, once for each (`fatura_notices`); those of one
day are one notification. A tap opens the fatura, or the Painel when there are several. The amount is the bank's when its closed fatura was sent. Otherwise it is what the ledger has, and the text says so: the bank's may have more.

### The bank's fatura

A fatura that somebody sends (#82) is an extrato of its cartão: it goes through the same conferência, may be in one with extratos of contas, and is undone with it.

| | Where |
|---|---|
| What makes a fatura another thing than an extrato, once a file is read: signs, cards, totals, days | `cardfile.py` |
| What its words say alone: a payment, an estorno, a fee, a parcela, a card, a line that is no charge | `cardwords.py`, without a model |
| Its lines and its columns | `linereading.py` and `columns.py`, with instructions and arguments of its own |
| Which month it is, its days, what is on it, what is not there | `faturas.py` |
| Its payment | `paying.py` |
| Which purchase an estorno is of | `refunding.py` |
| Which purchase a parcela is of, and the ones that did not come | `inparcelas.py` |

- **Nothing of it is kept twice.** The row of the extrato has the cartão, the month, the total and the days (`extratos.cartao_id`, `month`, `closing_cents`, `closes`, `due`). What is on the fatura is what its movimentos
  are. Undone, or taken out, it is not there, and the fatura is worked out from the days of the cartão again.
- **What is on it is on it, whatever its day**, and what is not is on another: a purchase told on the 28th that the bank put on the next fatura is on the next one. One that is on neither of two that were sent stays on the
  one its day says, and the page says that the bank does not have it.
- **Signs.** What is owed is below zero, as money that left a conta is. Whether a file writes a purchase with a minus or without is told by most of its rows, and the sum settles it. In a printed one where purchases have no mark, a minus is a credit.
- **The sum** is the total against the charges and what was left of the fatura before. Where a file says only the total, the fatura before it that was sent has the other figure. A sum that is wrong holds it back, as with an extrato.
- **Which cartão** is decided by the program, by the last four digits of any card on it, or because there is only one that it can be. Otherwise people are asked. A model sees no more of a card than those four digits. A card on it that nobody registered is still of that cartão,
  its purchases are of the holder until somebody says otherwise, and the item offers to register it.
- **Whose a purchase is:** of who uses that card. What somebody told of it stays.
- **The day is always the bank's.** The hour that was told stays only while the day is the same.
- **"Covered"**, for "Only what an extrato would show is corrected", is a day between two closings of a fatura that was sent. An open one covers up to its last purchase.
- **Open, then closed.** Both may be sent, together or not. The closed one counts, and of two open ones the later. What an open one had and the closed one has not leaves that fatura (`faturas.LEFT`), and its lançamento stays.
- **The payment** is one transferência, on the extrato of the conta and on the fatura after the one it pays, up to three days apart, whichever comes first. It is never spending. Which cartão a conta paid is told by the words, by there being one cartão, or by the amount;
  otherwise people say. Without the fatura it pays, the conferência asks for the file, on its item and its page, until it comes: worked out each time (`paying.missing`), so nothing is kept of having asked.
- **Juros, multa, IOF and the yearly fee** are gastos of the bank, each a lançamento of its own. A purchase in another currency counts in reais; the line with the exchange rate is no charge.
- **An estorno** is linked with its purchase (`transactions.refund_of`) when there is only one it can be: the same shop, not more than was paid, on this fatura or an earlier one. With two it is linked with none.
- **Parcelas** ("3/10"): see "Parcelas on the bank's fatura" below.

### Parcelas on the bank's fatura

`inparcelas.py` has the rules (#83), and `Store.arrange` writes what comes of them.

- **When.** Most banks print the day of the purchase beside each parcela, some the day of the parcela, some the first day of the fatura. What counts is the fatura it is on: the first parcela was on the one so many months before, and
  the purchase begins on the day that puts it there (`begins`). A day printed without its year is of the year that puts the parcela on this fatura (`cardfile.with_cards`).
  Where the bank prints the first day of the fatura, the day of the purchase is not known: a purchase that was told is compared by the fatura of its first parcela, and keeps the day that was told.
- **"04/06"** beside a purchase of 4 June is its day on the fatura of June, and its fourth parcela on the one of September. Where both can be (a first parcela "01/12" bought on 1 December), it is read as the day: one purchase, without the parcelas to come.
- **Which purchase.** One in as many parcelas, of that cartão or of none, that has this parcela on this fatura or on the one beside it, and has it on no other. It surely is with the same shop and nearly the same amount (10%, or R$ 5,00: juros). With another
  name for the shop, only with the same amount but for the cents that do not divide, on the fatura expected, bought within three days, and when no other fits. The rest goes to the model, which sees "installment 3 of 10", and to people.
- **Each parcela is one line,** so two equal purchases stay two, told or not. The number is taken out of the names that the model gives. A purchase that the bank printed with another day is another one.
- **The amount** on the fatura is the one of that parcela, and the others are not divided again. The cents of the others are put right by their own faturas.
- **When nobody told it,** that parcela and those after it are recorded, with that amount. The earlier ones are not known: the details of the purchase say so, and each comes with its own fatura. Of one purchase on several faturas
  of a conferência, only the earliest parcela is asked about; the others wait for its answer (`leader`).
- **Told in another way.** The whole amount told as one purchase at that shop is divided. One parcela told alone, or another number of parcelas, is always asked about, whatever the model says. A lançamento that is what a fixo came to stays one, because the fixo tells the next.
- **One that did not come** (`not_come`). On a closed fatura that was read whole, with a right sum and nothing left to answer, a parcela that was expected and is not there is asked about. Until then it counts where it was. "Ainda vai vir" moves it and those after it one
  month, and the next fatura without it asks again. "Já foi paga antes" asks whether it was that one or all that were left, and on which fatura: one that was sent has the money already, so they are excluded; to one that was not they are moved. "A compra foi cancelada" excludes them.
  Only a tap answers, because it is a person who excludes. A first parcela bought in the last three days before the closing is not asked about.
- **Paid at once.** A line such as "ANTECIPACAO DE PARCELAS" that costs 60% to 100% of what was left of a purchase is asked about. Yes: the first of those parcelas takes its day and amount, and the others are excluded.
- **Estornos.** All of the purchase at once, also what was not charged yet, one parcela a month, or a part of it: linked with the purchase, or with that parcela, by the rules above. The parcelas to come stay until somebody says that the purchase was cancelled.
- **Undone,** the parcelas it added go, those to come included. When another conferência has one of them, those from the first it has on stay, as if only that fatura had been sent.
- **Excluded stays out:** the line of a parcela that a person excluded brings nothing back.

### Metas

A meta is what the casa saves for: a name, an amount and, if they want, a day (#29). `metas.py` keeps them and
works everything out, and `web/metas.py` is what a person does.

- **Money in a meta is no lançamento.** It has a table of its own (`savings`), so it is in no list, categoria, cota, fatura or
  total, and no query of the model finds it. It only lowers what is left of the month it happened in, and what is taken
  out raises it. What was saved in a period is a figure of its own (`saved`), below zero when more came out, and
  opens into what it is made of, as what is left does.
- **What a meta has is added up each time,** and stored nowhere. A withdrawal, a correction, an exclusion and a restoration
  each add it up again in their transaction, so of two people who take out the same money at once one is
  refused. It is the sum of all of it, whatever the days: a withdrawal told late is not compared with what there was on
  its day.
- **Never twice.** A message is taken in once by its key, and a form has one too. A run that was interrupted is told what it
  had put in (`savings.told_in`), and the tool gives that back instead of adding it. An equal one of the same meta
  within a day is asked about, by nheww and by the form.
- **A deposit or a `transfer`?** Money told for a meta is a deposit. Money moved into savings or an investment with no meta named
  is a transfer, as it was before there were metas, and so is a bank's receipt sent without a word: it does not say which meta
  it is for. A transfer is in no figure, so having both would not lower anything twice, but it would be told twice:
  after a deposit, an equal entry in the same run is refused, and so is an equal transfer within a day of any deposit, until
  it is said to be other money. A transfer that pays a fatura names its cartão, and is never taken for one.
- **Which meta** is by the name people use, or words of it that only one has. Otherwise the tool names them all, and nheww asks.
  What is answered later was put in when it was first told.
- **When** is as for a lançamento: what was said, or else when the message was written. A day or an hour to come is refused,
  because that money is not there yet.
- **How much a month.** What is missing, with what this month already put in, is divided among the months that begin before the
  day, this one included, to the cent above. While this month has not put in its share, the meta says how much of it is missing.
  Once it has, the months that follow divide the rest. A meta for the 1st of July has no July to save in. After the day, with money
  missing, it says that the date has passed.
- **Reached** is said once, by the program, right after what filled it (`metas.announced_in`). Taking money out and putting it back
  does not repeat it. A higher amount is another meta. If it was only a mistake that filled it, putting that right changes the
  words of the announcement, and the meta can be reached again.
- **Mistakes** are put right as those of a lançamento are: on its line in the conversa, with its history, a correction, or an exclusion
  that can be undone for 30 days and then erases it for good. nheww can correct one, and not exclude it.
- **Removing a meta** is for a person, in the Painel or with the button that nheww shows when asked. What is in it goes out that day as one withdrawal (`closing`), so it is free
  again in the month that runs, and the months before keep what they saved. The confirmation says how much, and the request
  carries that amount: with another one in it by now, nothing is done. After that nothing of the meta changes, and it is not undone.
- **Everyone knows.** Each has its line in the conversa, and the others get a notification, which also says that the meta was reached.
  Creating and changing a meta is told only when nheww did it, in a notice.

**In the app** (`metas.tsx`). The Painel of this month has a part for the metas, as they are now: what is saved of how much, a
bar, and in words what is missing and what each month needs. "Guardar" and "Tirar" open a form. "Histórico" is the page of one
(`#/painel/meta/3`), with all that went in and came out by day. What was saved in a period is one of its figures while
it is not nothing, and it and what is left open into those lines too. One that is excluded in a list stays there until the
person leaves, to be undone. In the conversa each is a receipt as a lançamento is, with a target for its drawing, with the same details, menu and reply: the
question before excluding, and the way back, are one component for both (`Excluding` in `entry.tsx`). If the answer to a form is lost
and it is sent again with something else typed, it opens what had been recorded, to be corrected.

### Relatórios

A relatório is what somebody asked to be told again and again (#102): a name, a text in their own words, and when it comes. It is of the
casa, and anybody creates, changes, pauses or removes any. `relatorios.py` has all the rules, for the page (`web/relatorios.py`)
and for whatever else creates one; `telling.py` makes what it says; `Engine.tell` has it come.

- **When it comes.** Every day, on a day of the week, or on a day of the month (the last one, in a month without it), at an hour of the casa's
  clock. The page suggests 8:00, on Sunday and on the 1st. The scheduler wakes for the next one.
- **What it is about** is worked out by the program: the day before, the week from Sunday to Saturday that ended last, as in the
  Painel, or the month before. The model is told the first and last day, how `get_figures` takes them, and how many
  lançamentos there are. If the text names a period of its own ("este mês"), the model goes by that. Nothing
  to tell is still told, in one line.
- **Its run** (`RELATORIO_PROMPT`) has the instructions on reading, on answering about the money and on writing, and the four
  tools that read. Its text goes to the model behind bars, as everything that people wrote, with who wrote it. That it can change nothing does
  not rest on the text or on the model: the other tools are not there.
- **Exactly once.** `done_until` says up to when its times are over. It moves in the transaction that puts the item in the conversa, so a
  nheww that stops before it makes the relatório again at the start, and one that stops after it does not. That transaction looks at the
  relatório as it is by then: paused, removed or moved to another time, nothing is said; with another text or name, it is made again. A change of
  when it comes, and going on after a pause, move `done_until` to now, so no time that is over is made up for.
- **Only on its day.** If nheww was off at the hour, or had no credits, it comes when that is over, if the day is still the
  same. Without credits nothing is said of it: the conversa already says that they ended.
- **When it does not work,** it is tried again as a message is, after some minutes, four times at most and on the same day, and then the conversa
  says that it could not be made. The tries are counted before they begin, so one that ends nheww does not do so at every start.
- **The daily limit** counts its runs, also those of a try. Past it the conversa says that the relatório did not come, once.
- **Apart from the messages.** It is no event of the queue, so nobody waits for one, and one that begins at 23:59 still comes
  after midnight. Several that are due come one after the other.
- **A reply to it** goes to a thread that it has of its own. The run that answers is told which relatório it was, its text and the period
  (`relatorios_told`, `Relatorios.behind`), so "e no mês passado?" has something to follow.
- **"Testar agora"** makes one from what is in the form, saved or not, and answers whoever asked. Nothing goes into the conversa, and it is
  kept nowhere: `runs` has its tokens, and `audit_log` which tools it called, without what was asked or found.
- **Two people at once.** A change and a removal name the revision that was on the screen, and an older one is refused with the relatório as it is now.
- **Ten at most** that come. The paused ones do not count, and one goes on again only if there is room.
- **Removing one** erases its text, also from what a reply is told. What it said stays in the conversa under its name, as any other item, and so does a line that says how its text
  was changed by asking.
- **By asking** (#103): "todo domingo me conta quanto gastamos com mercado" creates one at once, and "passa o relatório de domingo para as 10" or "pausa esse" changes it, as
  with a cota (see "By asking"). The line that opens it says when the first one comes, or the next one after a change of when: the program works that out, and not the model.
  The model gives the name and the text. It gets the relatórios there are with each message, with their texts, while there are any.
- **Asked for now, or again and again.** "Me conta quanto gastamos na semana" is answered. The model tells the two apart, and the program refuses to create one when no word in the conversation
  speaks of something that repeats (`Words.again`: "todo domingo", "cada mês", "um relatório"). "Um relatório" alone does not say how often, and that is asked (`Words.often`). "Quanto a gente gasta todo mês?" has such a word, so there the instructions are all there is.
  What nheww tells anyway, a fixo that is due and a cota that runs out, needs no relatório, and the instructions have it say so.

### How an entry is shown

Whenever an entry is recorded, changed or restored, and whenever nheww asks about one, people
are shown the entry, by the program; the model takes no part. In the conversa it is a reference
(see "The conversa"), and in the app it is a receipt (struck through once excluded, with the word; with a broken edge and
followed by the question while it is
pending): who was paid, category, method and person, and the amount
at the right, with an arrow after it. After the name comes its day, when that is not the day of the message it came from (below).
Tapped, it opens and shows the date, the payment, the person, the number, who recorded it and when, its receipt and, if
something was done to it after that, its history, with the buttons to edit and exclude it. It is
replied to and slid like a message, and changes when the entry does. A pending one's row fills
when it is recorded, once, on the devices that had shown it waiting. That is the only animation, and there is none
for whoever asked their device for less motion. The state is always said in words too ("Falta uma informação",
"Registrado", "Descartado"), and what was just recorded is announced to a screen reader, once: a sentence of nheww's over the line that only
says that it was done is on the screen and is not announced (`ONLY_DONE` in `quote.ts`). Where an entry has to be text, it is
always the same six lines, in the same order (`text.entry_card`): in the quote the model reads
when someone replies to an entry, and in what the router reads of a question about one.

```
• Pago a: Sabor Mineiro
• Valor: R$ 45,00
• Data: 01/12/2026
• Categoria: Restaurantes
• Forma de pagamento: Pix
• Lançamento: #31
```

**The day on the line.** A day that was misunderstood should be noticed at once, so the line names it, but
only when it is not the day of the message, both on the casa's clock. An ordinary line says nothing.

- *Of which message:* the last one before the line in its thread (`message_at`, from `Store._items`), by
  the time the conversa shows for it, which is its arrival: a purchase written on the 31st and delivered on
  the 1st is under a message of the 1st, and says "ontem". nheww may get to it after midnight; that does not count. A
  pending entry keeps the message that told it, however late it is completed. A correction is a line under
  a message of its own, so it names the day of what it corrects. A correction in the app changes the
  lines that are there.
- *In which words:* "ontem", "sábado" (the last six days), "amanhã", and otherwise "30 de novembro", with the
  year when it is another one (`daySaid` in `periods.ts`). They are worked out from today whenever the line is
  shown, so next week the same line says the date.
- *Where:* right after the name and before everything else, so that it is there on the narrowest phone, and
  "ontem, Pix, atualizado" is not read as corrected yesterday. A screen reader hears it there too, and
  when the line arrives. In the Painel the lines are under their days and do not repeat them.

The first of those lines says which way the money went ("Pago a" for an expense, "Recebido de" for an
income, "Transferido para" for a transfer, "Devolvido por" for an estorno), so it also tells the kind of entry, which
has no line of its own. The date is the day the entry happened (`occurred_on`), always with
its year; for an entry not recorded yet it is the day the model passed, or the day of the
message, which is the day the entry will get. The method is named as people name it, with
the parcelas ("Crédito em 10x de R$ 300,00", or "Crédito, parcela 2 de 10" for one of them).

**Its look** is a receipt, with the drawing of its categoria on a tint once it is registered, and a broken edge and a drawing that is only a line while it is not: see "The look".

| Case | What is shown |
|---|---|
| The run recorded, changed or restored entries | The model's reply, then each entry once, with what was first done to it. With no reply at all, a fixed line comes first ("✅ Registrei o lançamento.") |
| An entry recorded without its payment method | The same; the question about it follows, without showing the entry again |
| An entry that cannot be recorded yet (who was paid, what it was for or the amount is missing) | The model passes what it already knows in `ask_question(entry=...)`; it becomes a pending entry, whose line shows it with the question |
| A question about an entry recorded earlier, which the run did not touch | The question refers to that entry |
| More than 8 entries came from a document of the message | One line each, in the report of the document (see "Long documents") |
| An error, or a run that used up its steps, after saving something | The error message lists what was already done, one line per change, and the entries follow as usual |

The model is told not to repeat what is shown, and the result of every tool that saves an entry says
what is left to say (`your_reply`): nothing or a remark, if nobody called nheww or answered it, and otherwise one short sentence. A correction is different: its reply says what changed, with the new
value ("agora está no crédito"), because that is what the person wants to see. If it does anyway,
the entry is still there; and if it says nothing about an entry it saved, the entry is there too.

What is stored of a message is what the model wrote. The model never reads cards in its own
turns of the transcript (it gets the entries of the thread as data), so it has nothing to
imitate. When a person replies to an entry, the quote carries its six lines, and "Lançamento:
#31" in it is how the model knows which entry is meant.

The tool schema needed one fix for the nested argument: `_schema` inlined a `$ref` only when
it stood alone, and an optional nested model arrives as a `$ref` next to its description.

### The tools

| Tool | Does |
|---|---|
| `record_transaction` | Adds an expense, income, transfer or refund. Kind, amount, description and counterparty are required, and for an expense or a refund the category, which is one of the list; others only when somebody named them. Refuses a probable duplicate until told otherwise. Divides a purchase in parcelas. |
| `update_transaction`, `restore_transaction` | Corrections (the counterparty can be changed, not removed; an excluded entry is refused, and the model is told to offer to restore it; of a parcela it has to say whether the whole purchase is meant; one category is added, taken away or put in the place of another); bringing an excluded entry back. |
| `save_fixo` | Creates or changes a fixo, at once if somebody asked for it (`asked`), and otherwise with a button for a person to press. Refuses one that lacks something, and says what to ask. |
| `dismiss_previsto` | Says that a fixo gave nothing this month. It can be undone in the app. |
| `save_category`, `save_cota`, `save_meta` | Creates one, or changes it. One of the same name is not made twice: the answer says which there is. A cota may join others, with the sum of their limits when nobody said one. |
| `save_account` | Registers a conta or a cartão, or changes one; or shows the line that opens its form, for what is only changed there. |
| `save_relatorio` | Creates a relatório, or changes, pauses or resumes one. Without a day or an hour it gets the suggested ones. Refuses an eleventh, a second of the same name, and how often, a day or an hour that nobody said. |
| `move_meta_money`, `correct_meta_money` | Puts money into a meta or takes it out; corrects that. Refuses more than there is, and a probable repeat until told otherwise. |
| `offer_exclusion`, `offer_removal` | Shows an entry with the button that excludes it, or a line with the button that removes a categoria, a cota, a meta, a conta, a cartão or a relatório, merges two categorias or ends a fixo, for a person to press and confirm. Changes nothing. |
| `find_transactions` | Looks up recent entries to correct or show. With two categories, what is in both. |
| `get_figures` | The figures of a period, all of it or of one category, of what is in two at once, of one person or payment method: the ones the Painel shows, and month by month over several; what is still to come is apart. Of one month, its cotas too, those that join others with their names, and all of them together with each entry once. |
| `get_faturas` | The faturas of the cartões: the one to be paid, the open one and the next, or the one due in a month, with total, days, what was paid and what is on it. |
| `query_ledger` | Runs one read-only SQL query, for what `get_figures` does not give: one counterparty, a word, the largest expenses, an average. |
| `ask_question` | One question, optionally with options to tap and the name of a new category as the last of them, which anyone may answer. Keeps the thread open. When it is all the run does, it ends the run. With `entry`, what is already known of an entry that cannot be recorded yet, which becomes a pending entry; with `pending`, asks again about one. |
| `discard_pending` | Gives up a pending entry. |
| `send_receipt` | Re-sends the stored receipt of an entry. |
| `offer_download` | Shows a link that downloads entries as a file, by period, categories, person, kind, method and words. The program words it, counts and makes the link. All of time only when somebody asked for that. Refuses a category or a person that does not exist, and shows none when nothing is found. |
| `remember` | Adds a long-lived household note ("mercado é sempre no crédito"). |

**Money is never computed by the model.** Amounts are whole cents in the database (an integer
column, `amount_cents`) and `Decimal` in Python; every total in an answer comes from `get_figures`,
which is the Painel's calculation in whole cents, or from SQL through `query_ledger`. The view the model queries shows `amount` in reais, a floating-point number in
SQLite; results are rounded to six decimals on the way out, so a sum of thousands of entries
reads 2154.0 and not 2153.9999999999995, and the model is told to round sums to two.

**Categories** are a list that the household keeps, with what belongs in each; see "Categories"
below. In the model's queries `ledger` has one row for each entry and `filed` one for each category of an entry, so a
condition on the entry (`id IN (SELECT entry FROM filed ...)`) asks for one or for two at once and counts nothing twice, and only
the spending of each category joins the two. Names are compared whole, so one that is part of another, or has a comma, is no other.
The column with all the names of an entry is called `all_categories` there: a query that takes it for one
category (`category = 'Viagem'`) is refused, where it would have answered with a figure that is too low. That the
figures of the categories have no total, the instructions say, and `get_figures` with the figures when they add up to another sum.

**People** in a tool call are an enum of the registered names. An entry keeps who paid or
received (`user_id`, by default whoever sent the message) and who reported it (`created_by`).

### By asking

A categoria, a cota, a meta, a fixo (#98), a conta, a cartão (#99) or a relatório (#103) that somebody asks for is there at once, and so is a change: "cria a categoria Viagem", "no máximo
800 por mês com restaurantes", "a academia é 90 todo dia 10".

- **Asked for, or only suggested.** What nheww suggests by itself has a button: "todo mês pago 90 de academia" is a habit that somebody
  tells, and `save_fixo` without `asked` only offers the fixo. Words that only tell what somebody pays get the button whatever the model says (`Words.habit`), and an amount with
  its day that looks like an order is sent back to it once. A wish ("precisamos gastar menos com restaurante"), a text that somebody passes on and what is written in a file ask for
  nothing. That is the model's to tell. The program refuses what it can: an amount or a day that nobody said, a run whose message is only a file, and with a file and
  words all of it but a new fixo, which gets the button. A forwarded text that a person pasted has its figures in the person's own message, so there the instructions are all there is.
- **What is missing** is asked for in one question, which makes no pending entry. Nothing is done before the answer, and nothing after a question in the same run.
- **A line for each** says what was done, everyone gets it, and "Editar" on it opens the form (`opens`, `opening.tsx`). A change says each value before and after
  (`text.before_and_after`). If the thing is gone the form says that. The form has what is there now, not what the line says.
- **A change** starts from what is there when it is made, in its transaction, and touches only the fields it names. So what somebody changed
  meanwhile stays. A name, a day, an amount or a date that nobody spoke of is refused (`Toolbox._refuse_unasked`), and "quanto foi em restaurantes?" renames nothing.
  People say a name in many forms, so one word of the new one is enough, or that they ask for another name. A fixo that has a change scheduled for a later month keeps it (`fixos.amend`), and nheww says so.
- **Removing** is a line with a button, which opens the form at its question. It says what goes with it, as in the Painel. Once somebody removed it, there or
  here, the button goes, and the line says who did it (`Store.removed_by`).

Another kind of thing that opens a form needs:

- its name in the table, a line from `Toolbox._kept` and a row in `FORMS` of `opening.tsx`;
- its tool in `_TOOLS`. The class of the tool (`Args`) says whether it is an order, whether it is done from a message with a file, and whether it is done
  in one transaction with its row in `changes_made`. One that says nothing is an order, is refused with a file and is done in one transaction, which is what is safe;
- the name of each thing that a change may touch, the same in the line and in `_kept`, so that it is not done twice (`Toolbox._did`);
- to be removed: its name in `OfferRemoval`, and `Store.removed_by` where a person removes it.

### Categories

The household keeps the list, and nheww files with it. A new database gets eleven categories, each
with a short description (`migrations/0001_schema.sql`). Every run is shown the list: name, description, number of
entries, and what a category was called before. Names are the same when they differ only in accents,
capitals or spaces.

**When none fits,** the entry is a pending one, and `ask_question` offers the closest ones and, with
`new_category`, a new one, which becomes the option "Criar a categoria Animais". Whoever answers with
it creates it. Somebody who asks for one gets it with `save_category`. In a lançamento the model cannot create one otherwise: a name that is not on the list is refused with
the list, unless a question of that thread or pending entry offered it, or the person's own message
has that name and either the word "categoria" or an answer to a question that offered a new one. A
new one is told to everyone by a notice. An income or a transfer that fits nowhere is recorded without
a category and nobody is asked: spending is what the categories are for.

**One, and others that somebody named** (#94). nheww chooses one by itself. In the tools it is `category`, and the others are
`more_categories`, each refused unless one word of its name is in what people wrote or said: the message, its thread, the
one it replies to, the answers, a memória. An earlier conversation counts when the message points back to it ("o almoço
também"). The words are compared in the singular (`filing.is_named`), and what was read of a file names nothing. That a
word is there does not say that it was meant: that much is the model's. When it has the two the wrong way around, the refusal says how they go. Without such a word
- *a contraparte that had two* suggests one, the one that all of its lançamentos had. The model is told of each by itself, with how
  many had it, and a conferência adds one too.
- *an estorno* has all that its purchase has, when that is certain (`refunding.had`), and *a payment of a fixo* all that people
  gave the fixo.

**A correction** has three arguments: `add_category`, `remove_category`, and `categories`, which is all of them from then on, for one in the
place of another. In that list no more may be missing than are new, but for those that the new message names, so that "foi
mercado" cannot lose the trip. What the program cannot tell apart is an entry with one categoria that gets another in
its place when it was to be added: its line shows it. An option of a question has one categoria, as before.

**In a long document** nobody could answer a question for each line. A line that fits nowhere is set aside
as `needs_person`, with a note, and the rest go on. The report quotes those lines, and the run that
answers asks about them once, together. "Outros" is not used to get past the question, there or
anywhere: it is for what the household puts in it.

**Merging** (`categories.merge`) gives all that has one category the other in its place. In one
transaction it moves the entries, excluded and pending ones included (one that had both has the one that stays once), the options of open questions,
the names in the history, the fixos and the buttons that wait to create one, what a conferência that is undone puts back, and the names that lead there. A stop in the middle leaves everything as
it was. Habits need nothing: they are counted from the ledger. There is no undo, since afterwards
nothing says which entries came from where. So the person is told how many move, the request carries
that number, and with another one nothing is done (409) and the app shows the new one.

**Removing** (`categories.remove`, #95) takes it away from all that has it. What has another keeps that, and what came in or only
changed place may be left with none. Only a gasto or an estorno that would have none, and a fixo or a pending entry like that,
gets the one that the person chooses, and nobody is asked when there is none of those. `removing.of_each` counts both
sorts, each with its entries, excluded and pending ones, and fixos. It only reads, so the model's side may ask it too.
The person reads both, the request (`POST /api/categories/{id}/remove`) carries all of these numbers, and with others nothing is done (409).
- *The cotas* follow as in a merge when there is a destination; without one it leaves its cota, which ends if it had no other.
- *The old name* leads to the destination, and without one nowhere. An option of an open question goes on saying it then, and nheww asks again.
- *A button* that would create a fixo with only that category gets the destination; without one it goes, and its line says why.
- *The history* says the new name only of the entries that went there. That of the others goes on saying what they had.
- *Undoing a conferência* gives back what is left of the categories an entry had. A gasto that a conferência made a transferência interna
  has none now, and would be a gasto again: so it is counted among those that need another.
- *A form that was open* does not bring it back: it says which categorias a person wrote there (`new_categories`), and any other that is
  not on the list is refused (`filed.gone`). One that was merged leads to the other.
- *An app of before* removes only what nothing has (`DELETE`), and merges the rest into one, as it always did.

**Old names** go on leading somewhere (`former_categories`): a memory note, or a person, may still say
the name from before a rename or a merge. A person who gives that name to another category in the
Painel takes it back.

**The history says the name of today.** After a rename or a merge it reads as if the category had
always been called that, and a correction from one of the two merged into the other is no longer a
change.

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

An entry in two categories is counted in both, so these numbers may add up to more than the entries.

The prompt tells the model four things: to pass a known counterparty's name exactly as
listed, even when it is written differently now; to file the new entry the way the history
says when the history is consistent, without asking; that what the message or the receipt
says wins ("comprei remédio pelo iFood" is not a restaurant order); and that the list works
the other way too, a category that has only ever had one counterparty telling who was paid
when the message says only what. A split history, or a single entry, is only a hint.

Counterparties have no fixed list: each is a row created the first time it is named. The relation
between them and the categories is not stored anywhere: it is counted from the ledger before each run and interpreted by the model in that
run. There is no table of rules to maintain, and nothing to retrain.

**Which ones are listed.** The 40 most used, and besides them any counterparty whose name
appears in what the person wrote or sent in this thread (the text, a quoted message, the
reading of a receipt), however seldom it was used. So a household with hundreds of them still
gets the right line when a rare one is named, and the prompt does not grow with the ledger.
A name is looked for as whole words, ignoring case, accents and punctuation: "PADARIA PAO
QUENTE LTDA" on a receipt names "Padaria Pão Quente", "bronzeador" does not name "Zé", and
"loja 177" does not name "Loja 17". A false match only adds a line to the list.

**It follows the ledger.** Excluded entries do not count, a restored one counts again, and
correcting the category of an entry corrects the history, because the history is a query,
not a stored summary. The decision stays with the model: the program supplies the evidence
and never files an entry by itself, so a wrong guess is corrected like any other entry
("o #42 é Mercado") and the correction is the next hint.

### The instructions

What the model is told is in English, and the sentences nheww is to say are in Portuguese. It is
in these places, each read when it matters:

| Where | What is there | Read by |
|---|---|---|
| `prompts.SYSTEM_PROMPT` | What every message may need, in the order of the work: reading the context, whether the message is for nheww, what an entry needs, acting, writing | Every run |
| The tool descriptions and fields (`tools.py`) | What a tool is for, how each field is filled in, when it is the right one | Every run |
| The context (`FIXOS_NOTE`, `CARDS_NOTE`, `CONTAS_NOTE`, `METAS_NOTE`, `RELATORIOS_NOTE`, `PENDING_NOTE`, `EARLIER_NOTE`) and `documents.INSTRUCTIONS` | What applies only when there are fixos, cartões, contas, metas, relatórios, pending entries, earlier conversations or a long document | The runs that have one |
| The results and errors of the tools (`tools.py`, `store.refuse_deleted`) | What to do next, at the moment it is known: an equal entry, a deleted one, a month that is over, what is left to say (`your_reply`) | The run it happened in |
| `prompts._RELATORIO` | What a relatório is, and how it is written | The run of one, with the parts of `SYSTEM_PROMPT` that it needs |
| `router.INSTRUCTIONS` | What a message is | The first step |
| `router.ABOUT_ASKED` | How an answer to a conferência is told from a new payment | The first step, when one asks |
| `answering.INSTRUCTIONS` | What the words of an answer to a conferência mean | The small run that reads one |

**Where a new rule goes.** First ask whether the program can guarantee it: then it is code, and
the model needs at most to be told of a refusal. Otherwise the most specific place that is still read in time:

- how a field is filled in, or when a tool is used: the tool. (That money given back is a "refund" is said in `kind`.)
- what follows from something a tool found out: its result. `your_reply` is where a run learns whether anyone
  waits for a word, because only the program knows for certain;
- what an entry needs before it can be recorded: "What an entry needs", which the runs on long documents read too;
- what makes a message nheww's business: "Is the new message for you?", and the first step, which decides before it;
- what nheww does with a kind of request: a heading of its own under "Act", as "Money given back" has;
- how it sounds: "Write". Its example sentences teach the voice more than the rules do, so they are ones a
  Brazilian would say at home. They are also copied: an amount in one of them came back in the replies.

**What people read is written as they would say it** (#42), by the app and by nheww alike. A thing has one name
everywhere: Painel, cota, fixo, previsto, parcela, fatura, lançamento, categoria. An error says what happened and
what to do, in everyday verbs ("Envie de novo", never "tente novamente"). The first day of a month is
"1º", two months are "outubro e novembro" and more are "outubro a dezembro". A title never stands over nothing. A
sentence that several screens need is written once: `why` in `api.ts` for a request that failed, `changedMeanwhile`
and `CHOOSE_FIRST` in `field.tsx` for two people at once, `wire.NOT_TAKEN` for a request the app should not
have made. Commands on the server, and their logs, stay in English like these pages.

**How to change it.** A rule is written once, says what to do, and has the reason or an example only if it is not
followed without. "Never" is for what must not happen: making something up, obeying a text that is not a person's
message, passing something off as deleted. No name, amount or phrase of an example of `tests/examples` goes into the
text: the example would then try nothing, and a test looks for four words in a row of any of them, and for the names of their banks and contrapartes. Then run the examples that touch it at least five times, before and after, and
all of them three times at the end (`--times`, `--against`): one run says little, because the same text varies by a few examples.

**What stays the same comes first.** The instructions and the tools are the same in every run and precede the
context, so the provider answers for them from its cache. Nothing that changes (a date, a name, a notice) goes into them,
except the names of the people, which the tools list. In the runs of the examples 96% of what was read came from the cache (they print it).

**What the program does about replies,** because no wording held every time. `agent.py` sends back, once, a reply that
says something was done when nothing was, that there is something to confirm below when no button that confirms was asked for, that asks for the agência, the number of a conta or the digits of a cartão, or that is the model thinking aloud in English. And when
entries were recorded for someone who had called nobody, `engine._only_a_remark` takes out of the reply what their
lines already say. Three more are about questions: one about what a payment was for is refused, once, without answers to tap; one that goes on asking about a pending entry is refused, once, without what the answer told of it; and
an amount in another currency is not shown in reais.

**And one about orders in files.** A receipt sent without a word, with an order written in it, was still obeyed now and
then after the text was made stronger. So in a run whose message is only a file, the tools refuse whatever is
done because a person asked: changing what an entry already has, restoring, the buttons, remembering, and creating or changing a categoria, a cota, a meta, a fixo, a conta, a cartão or a relatório. The file
can be recorded, and can complete an entry (its receipt, a payment method that was missing).

**And with words beside the file,** or as the answer to a question, the tools cannot tell whose wish it is. So a message
that brings a picture or a document never makes nheww remember something, create or change a categoria, a cota, a meta, a conta, a cartão or a relatório, change a fixo, or say that a previsto did not
happen: those last, and count for every later lançamento. A new fixo only gets the button. It changes only the
entries it is about: those it recorded itself, those of its thread, those of the message it quotes, and those whose number the person
wrote ("#31", "lançamento 31"). Of another entry it can still complete what was missing. For the rest nheww asks for a
message without the file. Money for a meta stays allowed: it has a line that everyone sees, and can be undone. The hour alone may be corrected on any lançamento: a receipt that is sent later is what knows it, and it is in no total.

### Asking before recording

An expense cannot exist without four things: its kind, its amount, its counterparty and its
category. When one of them is not in the message or the receipt and cannot be inferred as
described above, the model is told not to guess and not to record: it asks, and records when
the answer arrives. The category is asked for when neither the message nor the history of
the counterparty says what a payment was ("pix de 150 pra Ronalda", the first time), and when
no category on the list covers it (see "Categories").

For everything else the rule is still *record first, ask after*: an entry with an unknown
payment method is saved as such and completed when the answer arrives, so nothing is lost if
nobody answers.

**A run that only asks ends at the question.** `run_agent` stops as soon as the run has a
question queued and nothing else to show for itself: no entry recorded or changed, nothing
found by `find_transactions` or `query_ledger` that it might be about to report, no file
to send, and no `record_transaction` and no question about an entry of the same turn sent back (it has to be made again, or an entry of the message is lost). The question is delivered alone, as the whole message. The model is not called
again for a reply to go with it, because of what it did with that call in the live checks:
it said the question a second time as a sentence of its own ("Preciso saber com qual empresa
foi a conta de luz." followed by the question), wrote a remark about the question ("A
pergunta já foi enviada, Ana."), and once went on to record the lunch it had just asked
about, at a restaurant whose name it took from an example in its own instructions. Ending
the run there removes all three, and saves a model call.

The run goes on in the other cases, because the model then has something to write: the
confirmation of an entry it recorded before asking for the payment method, the answer to a query
that is followed by a question, the text that goes with a receipt. For those the guess is closed
off separately: once a run has asked about something that is not recorded (a question with no
entry number, asked before any change), `record_transaction` is refused for the rest of that run,
with an error that tells the model to wait for the answer.

What this rules out is a reply next to a question in a run that did nothing else: a greeting
followed by a question arrives as the question alone.

**The price of asking first.** Until somebody answers there is no entry, only a pending one (see
"Pending entries"), and the totals are short of it. Asking first also
means more questions, and one more run per entry that needs one, mostly while the ledger is
young: in the live check four of the first eight entries needed a question, and the ones
that repeated a known counterparty did not.

### The look

It follows the owner's second guide, which is in `docs/look`. The guide was made for a prototype with sample data, dollars and
several chats; where it and this chapter differ, this chapter is right. The styles are in `web/src/styles`, one file for each
part of the app, in the order of `all.css`.

**Two modes**, light and dark. Every colour has the name of its role and its two values in `tokens.css`, and nowhere else. The
exceptions are what is the same in both (an open picture, the camera). Distances are there too, with their values for a
narrow screen.

| Role | Variables | Is |
|---|---|---|
| Grounds | `--bg`, `--side`, `--paper`, `--active` | The page; the rail; what lies on the page, as panels, receipts, the field and the others' messages; what the mouse is on |
| Ink | `--ink`, `--on-solid`, `--muted` | Text and the main button; what is written on it; small print |
| Edges | `--line`, `--border` | Between two things; around a field, and around what did not happen yet |
| Accent | `--accent`, `--plot` | nheww's star and the dot of its name, and the place one is at; how much there is of something, and the month that is shown |
| Money | `--positive`, `--negative` | What comes in; what removes, went wrong or passed a limit. Always with a sign or words |
| Others | `--outgoing`, `--selected`, `--link`, `--focus` | One's own messages; what was looked for; what leads somewhere; where the keyboard is |
| Categorias | `--umber` to `--slate`, each with its `--on-` | The drawing of a categoria and the circle behind it (`data-tint`) |

**The values are the guide's, all of them.** One is used in another place: the guide gives its search field the edge `--line`,
which has 1.2:1 on the page. Here every field has `--border`, with 3.8:1, because one has to find it. Text has 4.5:1 at
least and marks that mean something 3:1; a bar that only compares may be fainter, as its figure is always beside it.

**What nheww does and the guide does not have:**

| In nheww | Why |
|---|---|
| One conversa for the two people and nheww | It is what the app is. The guide keeps the assistant apart from the chats |
| A lançamento is registered at once when it is clear, and the receipt says so | Nobody confirms what they just said. What is not clear waits, and asks |
| The first letter of a name in a circle, and no photos | Two people know each other |
| Parcelas, estornos, faturas and previstos | They take the guide's receipt, rows and panels, with a word for each state |
| No dollars, choice of model, emoji picker, list of chats or notices of a demonstration | They belong to the prototype |

**What a shape means.** A bubble is what a person said: one's own is green and at the right, the others' is on paper with the
name in it and the letter beside the last one. nheww has no bubble: its answers are on the page, under its star and name. A
lançamento is a **receipt**, a panel with an edge: over it what happened ("Gasto registrado", "Excluído"), then the drawing of the
categoria in its circle, the name, the details and the amount (`kind.tsx`, `.line`). Those of one message are one receipt with
a rule between them, and each has its own details and buttons. So a lançamento is known without its colour. In the lists it is a
row of a table, with the same drawing and amount.

| State | The drawing | The panel | In words |
|---|---|---|---|
| Registered | The icon of the categoria, on its tint | Paper, with an edge | "Gasto registrado", and the like for each kind |
| Waits for an answer | Only a line | A broken edge, no paper | "Falta um detalhe", "Ainda não registrado" |
| Expected (a previsto) | A clock, only a line | The same | "Previsto para …" |
| Not due yet (a parcela) | A calendar, only a line | As in its list | "a vencer", "a receber" |
| Given back (an estorno) | On its tint | As registered | "Estorno", "devolvido", and a "+" |
| Excluded | Only a line | No paper, the name and amount struck out | "Excluído" |

**Icons** are lines of one width (`icons.tsx`). Those of the categorias the casa begins with are chosen; one that people add gets
an icon that a word of its name asks for, or a neutral one, and always the same tint (`drawingOf`).

**What is around it** (`shell.tsx`). From 941 px on there is a rail at the left: Conversa, Painel and Lançamentos; the cotas, metas,
fixos, categorias, contas with their cartões and relatórios, each with a page of its own; the switch between light and dark; and the account. Below that, Conversa, Painel, Lançamentos
and "Mais" are tabs at the foot, clear of the phone's own bar, and "Mais" opens the rest. They leave when a keyboard opens
(`data-keyboard` in `screen.ts`). The place one is at has the accent, a heavier name and `aria-current`. The header has the search and the button to add.
One place is shown at a time, and the conversa stays under the others as it was. What was spent in the month, or used of
the cotas, is a line over the conversa that leads to the Painel.

**The Painel** is made of panels, what was spent first. From 761 px on they are two columns. The chart of the months shows as many
whole ones as there is room for. The full list says which period its sums are of, as those of the Painel are of one month.

**Forms** come from the foot of a phone as a sheet and are a box in the middle from 600 px on. The sheet has no grip, because it cannot
be dragged: "Cancelar", the cross beside the title and Escape close it. The title and the buttons stay in view while the
rest scrolls, also on top of an iPhone's keyboard (`useAboveKeyboard` in `screen.ts`). A question before something is removed names what it is and its amount, says
whether it can be brought back and until when, and has "Cancelar" first. Bringing something back is "Restaurar".

**What a distance means.** What came from what is right above it is near it, as a receipt to its message, and so are two messages in a row of
the same person; anything else has a gap. The rule is `near` in `messages.tsx`, and `test_browser_look.py` measures it.

**Letters** are Public Sans, one file of 17 KB with only what pt-BR needs, served by the program. Figures have one width only where amounts
stand in a column or a clock runs; in a sentence that looks spaced out.

**Amounts** are the last thing on their line and end in one column. They never break, whatever the width or the
size of the letters: the name beside them gives way and, when the words would need more than three lines, the amount goes under them (`roomFor` in
`meta.tsx` reckons it from the letters). "cerca de" may stand over its amount. `inOnePiece` keeps "R$" with its
figures in a sentence. The largest figures get smaller by themselves when they would not fit (`.largest`). Every state that a
colour shows is said in words too, and no figure is told by a bar alone.

**Something new** takes what there is:

- *Money*: a receipt in the conversa and a row in a list, with its drawing, on a tint if it counts and only a line if it does not, and a word that says so.
- *Something about the ledger that is no money* (a cartão, a categoria): a row or a panel, with no amount's drawing.
- *A form* begins with its amount, if it has one (`.amount-field`). A choice among a few is made with pills (`Chips`); of many, the ones used most are pills and the
  others are behind "Outra". Categorias, of which there may be several, are pills that are pressed or not (`Filing`).
- *Strong colour* is in nheww's star, the place one is at, the icons, the bars and the column of the month. Anything else is ink. No gradients, no patterned
  ground, and a shadow only under what lies over the page.
- *No colour fades* from one to another, so a mode changes at once and nothing is hard to read on the way.

**Measured** in both modes (`test_browser_look.py`, `test_browser_colours.py`): contrast; that a lançamento
is told from a message, and each state from the others, for three kinds of eyes and without colour; and that on phones, tablets and computers, and with letters twice as large, nothing is cut, overlaps, scrolls sideways
or can only be pressed on less than 44 px. `test_browser_long.py` puts all of it together, at 320, 390, 768, 941, 1024 and 1280 px: long names, amounts of
seven figures, also below zero, and large letters, on every screen. Where the system takes the colours away (forced colours) every receipt has
a border, and a dashed one when it is only expected.

## 3. Data model

| Table | Holds |
|---|---|
| `users` | The people of the casa: their name, the same name in lower case (unique), which is also their login, their password's hash, and how far they have the conversa: delivered and read. |
| `devices` | The browsers each person is logged in with: the token's hash, a name such as "Chrome no Android", and when it was last used. |
| `atalhos` | The way in for the files a person shares from an iPhone, at most one each: its code's hash, when it was made and when it was last used. A message that came through one has its id in `messages.atalho`. |
| `push_subscriptions` | For each device with notifications on: the address they go to and the keys to encrypt them with. It goes with the device. |
| `push_key` | The one key pair push services know nheww by, made at the first start. |
| `categories` | The household's list: name, accent-free slug (unique), what belongs in it. |
| `former_categories` | What a category was called before a rename, a merge or a removal, and which one that is now. |
| `merge_offers` | The buttons in the conversa that merge two categories. A row is there for as long as its button. |
| `opens` | The lines in the conversa that open the form of something, a categoria, a cota, a meta, a fixo, a conta, a cartão or a relatório, and those whose button removes it. That row is there for as long as its button. |
| `changes_made` | What a message has changed while nheww works on it and people were not told yet, with the line that says it. Empty but for those moments. |
| `downloads` | The links in the conversa that download lançamentos: the period, the filters and the format of each. No lançamento and no file. |
| `fixos`, `fixo_terms`, `fixo_categories` | What is paid or received every month: its first and last month, and what it is (name, counterparty, day, amount, and its categorias in their order) from each month on that it changed. |
| `previstos` | What became of a fixo in one month: its lançamento, or that there was none, its line in the conversa, and whether it was shown and notified. No row: nothing happened yet. |
| `fixo_offers` | The buttons in the conversa that create, change or end a fixo. A row is there for as long as its button. |
| `cotas`, `cota_terms`, `cota_categories` | The cotas, and what each is (limit, categorias) from each month on that it changed. A limit of NULL: it ended. |
| `cota_parts` | The cotas that one joins, from the same months on; its name is in `cota_terms`. A part that ended may still be in it, and is not counted from the month in which it did. |
| `cota_alerts` | Which thresholds of a cota were crossed in a month, and whether people were told. |
| `contas`, `conta_owners`, `conta_holders` | The contas: name, bank, agência, number and type, whose each is, and its holders as the bank writes them. One that was removed keeps its row. |
| `cartao_digits` | The last four digits of each card that buys on a cartão, who uses it (NULL: somebody without a login) and as what. |
| `cartoes`, `cartao_terms` | The cartões, with the conta that pays each, and the closing and due day of each from each month on that they changed. One that was removed keeps its row. |
| `fatura_notices` | Which faturas people were told are due. |
| `metas` | What the casa saves for: name, amount, day, and the item that said it was reached. One that was removed keeps its row. |
| `savings` | Money put into a meta (above zero) or taken out (below): when it happened, whose it was, who told it, in which message or form, its line in the conversa, and since when it is excluded. |
| `saving_changes` | What was done to each of those, as `entry_changes` has it of an entry. |
| `relatorios` | What the casa asked to be told: name, text, how often, day, hour, whether it is paused, who made it, wrote its text and changed it last, up to when its times are over (`done_until`), and the tries of the one that is due. One that was removed is gone. |
| `relatorios_told` | Of each item that is a relatório: which one, its text then and the period, for a reply to it, and whether people were notified. Of one that was removed only the period stays. |
| `counterparties` | The shops, companies and people that were paid or that paid: name as first written, accent-free slug (unique). |
| `transactions` | The ledger: kind, amount, when it happened, when it was reported, description, counterparty (required), method, cartão, the conta it left or reached (two of a transferência) and whether nheww filled it in, who paid or received, who reported, notes, status, link to thread and receipt, and of a parcela its purchase and which one it is. |
| `transaction_categories` | The categorias of each lançamento, in their order: one at least for a gasto or an estorno, and none twice. Of a purchase each parcela has its own. Read and written through `filing.py`. |
| `purchases` | What the parcelas of a purchase have in common: how many it was divided into, and the month and day it was made. |
| `entry_changes` | What was done to each entry: recorded, corrected (each field before and after), excluded, restored, or found on an extrato (`conferencia_id`), with the rows that wrote (`touched`), and whether that was taken back; by whom, when, and in which thread when nheww did it. It goes with the entry. What was done to a whole purchase is one row, of the purchase. |
| `messages` | The conversa: every item in one sequence, with its kind, whose it is, the thread it belongs to, what it replies to, the entry it shows and when it was deleted. See "The conversa" in section 2. |
| `reactions` | The reaction of each person to an item, and whether its writer was told. It stays without its emoji once it is taken back. |
| `threads` | One subject, and who began it: where it stands and until when it waits. |
| `inbox` | The queue: each event as received, its status, the stages it reached (thread, route, which rule decided; `quiet` is what nheww stayed out of), the tokens of the first step, and when it is tried again, if it has to wait. |
| `attachments` | For each file of a message, what it is (a document has a format), its name (its content identifies it), what the sender called it, the hash of what the device made it from, and the text read from it, until it is erased with its entry (the two hashes stay), and when it was sent and when its 6 months ended; of an audio, its seconds and what became of it. Not the file. |
| `files` | One row for each file that is on the disk: its name, kind, size and measures, or seconds. An attachment without one shows that there is nothing to open. |
| `documents` | For each document, its number of pages if it has any, and what was not read: the pages past the limits, empty, unreadable, or scanned and past the tenth, or the place from which on nothing was, and how many pictures in it. Of a spreadsheet also its hidden sheets, and the rows with a formula without its result |
| `pages_read` | What the model read of the scanned pages of a PDF, until all the files of its message are read. |
| `document_lines` | The lines of a document too long for one run: place, text, what became of each, and the entry it is. |
| `conferencias` | One conferência: its item in the conversa, its step, who ended it, who undid it, when it last had an answer, and what was told of it. One at most is not `finished`. |
| `not_come` | The parcelas that were expected on a closed fatura and are not on it, and what somebody said of each. |
| `absent` | The lançamentos that the extratos of a conferência should have and have not, the contas each could be of, and what somebody said of it. |
| `stayed` | The lançamentos that undoing a conferência left as they were, and why. |
| `extratos` | Each extrato of it, or fatura: the file, while there is one, the conta or the cartão, the days, of a fatura its month, when it closed, when it is due and whether it was still open, both balances, how many rows could not be read, and which parts of the file were not (`missed`). |
| `readings` | A file that is being read into an extrato: what is known of it, what is asked about it, and what the first reading gave. Gone when it has become one. |
| `reading_lines` | Its lines, masked, with what each was read as. Gone with it. |
| `movimentos` | The lines of an extrato: day, amount (below zero, it went out), the bank's words, its identifier, on which nothing rests, on a fatura the last digits of the card and which parcela it is, and whether somebody asked to leave it out. Nobody edits them, and they stay. |
| `conciliacoes` | Which lançamento a movimento is. A movimento has one at most; a lançamento may have several, one for each conta it touched. Also who said so, the change that was made then, and the movimento of another extrato it was found by. `adds_up`: it is one of the yields that the lançamento is the sum of. `saving_id`: it is money of a meta, and no lançamento. Without either: that one was erased, and the movimento stays out. |
| `questions` | The questions of a thread: options, the new category one of them creates, the answer, and the entry or pending entry each is about. |
| `pending_entries` | What cannot be recorded yet: what is known of it, who told it and when, its line in the conversa, and what became of it. One that an extrato told has its movimento, why it is a doubt, the lançamentos it may be and the ones that a person said it is not, and no line. |
| `notes` | Things you asked it to remember. |
| `audit_log` | Every tool call: arguments, result, who triggered it. |
| `runs` | One row per agent run: steps, tokens, error, and whether it was for a relatório, which has no thread. Feeds the daily limit and cost queries. |
| `jobs` | Small states that survive a restart: the days of the last copies and what was said of them, when the database was last restored, whether the queue is held for lack of credits, when the balance was last read and whether it was enough. |

The view `ledger` (confirmed entries with names resolved, the person as `person`, the amount
in reais) is the only relation the model is told about for its queries.

### The database

The database is SQLite: one file (`/data/nheww.db`, in a Docker volume) opened by nheww's own
process through Python's `sqlite3` module. It replaced a hosted Postgres (Neon) on
2 December 2026, for one measured reason: nheww ran in Brazil and the database in Ohio, and
a message waited about 16 seconds for its 55 to 69 sequential round trips to the database,
against about 3 seconds per call to the model (section 5, "Where a message's time goes"). In
the same process those round trips cost microseconds each. What a household's ledger needs
from a database (a few thousand rows a year, one writer, a few readers) is well within what
SQLite does.

How it is used (`db.py`):

Concurrency is the part SQLite leaves to its users, and it is handled at four levels:

- **One nheww per database.** `nheww run` takes an exclusive OS lock
  (`flock`) on `nheww.db.lock` before opening the database and holds it while it runs; a second
  one on the same file exits with "Cannot start: another nheww is already running on ...".
  Two of them would both work the queue and answer the same messages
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
- **On the disk before it is answered.** `synchronous = FULL`: SQLite waits for the disk at the end of each
  transaction. With `NORMAL` it does so only now and then, and a power cut could lose the last messages,
  which the phones had been told are saved and do not send again. Measured on 29 December 2026 on an SSD: taking a message
  in went from 0.2 to 1.9 ms, and all that nheww writes for one with a lançamento from 17 to 30 ms, spread over the
  seconds the model takes. A server's disk may be slower; it was not measured there.
- **WAL mode**, foreign keys on, a 5-second busy timeout: readers (the
  model's queries, a backup, a SQL prompt) never wait for the writer, nor the writer for them;
  a write from another process waits for nheww's, and nheww's for it. That wait happens
  in the event loop, so a script holding a write transaction for long would hold nheww up
  as long; the ones nheww ships do not (a backup only reads).
- **Types SQLite does not have** are taught to the driver: an aware datetime is stored as UTC
  text, `'YYYY-MM-DD HH:MM:SS.ffffff'`, which sorts like the moments it holds, and read back
  from a column declared `TIMESTAMP` as an aware datetime; a date as `'YYYY-MM-DD'`; a dict
  or list as JSON text, read back parsed from a column declared `JSON`. Money is integer
  cents. When an entry happened and was reported are the household's wall clock as text
  (see "When it happened, and when it was recorded").
- **Numbered parameters.** The SQL numbers its parameters (`?1`, `?2`, `?1` again); Python
  binds a sequence only to plain `?` (numbered ones with a sequence stop working in Python
  3.14), so each statement is rewritten once, `?n` to `?`, with the values put in that order.
- **The model's queries** run in a process of their own (see section 4).
- **Backups** are taken by nheww itself (section 5).

### Migrations

The schema is a series of numbered SQL files in `src/nheww/migrations/`; the first, `0001_schema.sql`, is the whole
schema as it was released and says what each table is for, and the others change it: `0002_several_categorias.sql` gave a lançamento,
a fixo and what waits a list of categorias where each had one, `0003_joint_cotas.sql` let a cota join others, `0006_opens.sql` lets a line of the conversa open a form, and `0007_changes_made.sql` keeps what a message changed until people are told. A database keeps the number of the last one it ran, its
version, in SQLite's own `user_version`, and in `application_id` that it is of this series (`SERIES` in `db.py`). `Database.initialize()` runs at every start, with the
lock of "One nheww per database" held:

| What it finds | What it does |
|---|---|
| An empty database | Runs every migration, in order |
| An earlier version of this series | Copies the database, then runs the migrations it is missing |
| The version of the program | Nothing, and no copy |
| A newer version | Raises `SchemaMismatch`: the program exits with `Cannot start: ...` and the database is left as it was |
| Tables, and no mark of this series | The same, with `NotCarriedOver`: it is from before the series began anew, or of another program |

- **All or nothing.** The missing migrations and the new version number are one transaction. If
  the third of three fails, the first two are undone too, so the previous version of nheww still
  runs on the database. A migration cannot end that transaction: SQLite is told to refuse
  `BEGIN` and `COMMIT` from it. The program exits with a message that names the migration.
- **The copy** is taken inside that transaction before anything changed, so nothing can be
  written between the copy and the upgrade. If it cannot be taken, there is no upgrade. It goes
  into the backup folder as `nheww-YYYY-MM-DD_version-N.db`, also when the daily backup is
  switched off, and is removed with the daily copies. The name has no hour: a container that
  restarts again and again on a failing upgrade rewrites one copy instead of filling the disk.
  An empty database is not copied, nor is the one of dev mode.
- **Foreign keys** are not enforced while migrations run and are checked after each one, because
  SQLite changes most things about a column only by rebuilding its table, which others point at.
- **A released migration never changes.** Databases that ran it will not run it again. Numbers
  missing or used twice stop the program, and the tests, before the database is touched.

- **What a migration does to a real ledger** is tested on an invented one that the version before made, with all that it showed of
  it (`tests/ledgers`).

To add one, put the next number in that folder; the notes for writing it are at the top of
`src/nheww/migrations/__init__.py`.

**The series began anew in December 2026** (#73), breaking on purpose, before lançamentos, cartões and faturas changed
their meaning. The 32 upgrades until then became one file, without what was there only for older data, and nothing
is carried over. The numbers count from 1 again, so a database of before (version 1 to 32) can have a higher number than the program, as a newer one has.
The mark tells them apart, so each gets the right advice. A copy of a database keeps the mark, and `nheww restore`
refuses one without it. The program deletes nothing of before: docs/SERVER.md, "Beginning again
with an empty nheww", puts it aside.

### When it happened, and when it was recorded

| Column | Meaning |
|---|---|
| `occurred_on` (`DATE`) | The day the expense or income happened, `'2026-11-30'`, in household time. Always there. Reports filter and group on it. |
| `occurred_at` (text, household time) | The same with the hour, `'2026-11-30 21:10:00'`. `NULL` when the hour is not known. |
| `recorded_at` (`TIMESTAMP`, UTC) | When nheww put it in the ledger, by the server's clock. Nothing but the model's queries and the details read it. |

The model passes a day and a time of day only when the receipt or the message gives them (see "The day and hour
of a receipt").
The program fills in the rest, and decides when the hour is not known (`Toolbox._when`); the instructions do not.
"The message" is when it was written (see "When a message was written" in section 2), and of a pending entry the one
that told it:

| Known | Example | Day | Hour |
|---|---|---|---|
| Nothing | "paguei 45 no almoço" | the message's | the message's |
| The day of the message | "hoje paguei 45 no almoço" | that one | the message's |
| Another day | "ontem paguei 45 no almoço" | that one | not known |
| The hour | "paguei 45 no almoço às 13h" | the message's | that one |
| Both | a receipt printed 30/11 21:10 | as printed | as printed, on the household's clock |
| Only the day a document prints | a line of a list of purchases, also of the day it was sent | as printed | not known |
| A purchase in parcelas made earlier | "faltam 4 de 10", or the day it was bought | of each parcela | not known, unless given |

A correction moves only what it names: "foi ontem" keeps the hour, or the lack of one, and "foi às 20h" keeps the day.
`time: "none"` takes the hour away. The form does both, and an empty "Hora" is an hour that is not known. The form
that adds begins with the day and hour of now; when the person picks another day and has not touched the hour, it
becomes empty, where they see it. A previsto that is confirmed has the day and the hour
of the tap, also when it was late.

The parcelas of a purchase each have their day, and the hour of the purchase; one that joins it later gets that hour
if its own is not known. On one day, entries with an hour come first in a search, the latest on top.


A message that waited for hours, on a phone without a signal or in a held queue, still records "hoje" as
the day it was written.

**When it happened** is stored as the household's wall clock (`NHEWW_TIMEZONE`), not as a moment in UTC
like the program's own timestamps. "The day" of an entry depends on the time zone (23:50 on
the 30th in Brazil is already the 1st in UTC), and it is what the model's queries read:
stored local, `time` (`'21:10'`, or `NULL`) is the hour at home and `occurred_on` the day at
home, with no time-zone arithmetic in SQL, which SQLite does not do. The price is that changing
`NHEWW_TIMEZONE` later does not move the entries already recorded; it never should for a
household that stays put.

**When it was recorded** is a moment like the program's others.

- *Nobody gives it.* `Store.insert_transaction` reads the clock, and has no argument for it; no tool, form
  or request has a field for it, and an unknown field is refused. Nothing updates the column. So a pending
  entry happened when it was told and is recorded when it is completed.
- *A purchase in parcelas has one.* Parcelas that a correction adds get that of the others, and so does a
  parcela that joins its purchase later, from the next fatura. The history says when that one came.
- *No figure uses it.* The details show it with who did it, "Registrado por Ana" ("Registrado em" when that is not known), apart from "Data" and "Hora".
- *In the model's queries* it has the same name and is on the household's clock, like the other times there:
  the copy of the ledger they run on converts it (`Database._read_only`). Whoever opens the file and
  reads the view `ledger` sees UTC.

Where there is an hour, `occurred_on` repeats the first ten characters of `occurred_at` on purpose: a plain date
column is what the report indexes below are built on. The store writes both from the same day and hour,
and a `CHECK` rejects a row where they differ. The model's queries get a `today()` function
that returns the household's date when the message being answered was written; SQLite's own `date('now')` is UTC, and late in the evening
in Brazil it is already tomorrow, so the model is told not to use it.

`notes` is free text for whatever has no column of its own ("presente da mãe", "a empresa
reembolsa"). It is filled when recording, replaced or removed on request, and included in the
accent-free search text.

### The day and hour of a receipt

The model passes what a person says (`date`, `time`) apart from what a document prints (`printed_date`,
`printed_time`, `printed_zone`), as it is printed. `happened.py` makes one day and hour of the two. It is the
only place that reads the hour of a receipt, and the model converts and compares nothing.

**On the household's clock.** A time is taken as printed, except when

- the document prints its zone or offset ("horário de Brasília", "GMT-3"). It is converted;
- it prints none, and the time is later than the message the document came with, by no more than Brasília is ahead
  of the household. Then it is Brasília's, because nobody sends a receipt before the payment. A receipt with only
  a day follows the same rule: a day that had begun in Brasília and not at home is today at home.

Both differences come from the time zone database, for that moment. In a household on Brasília time, or ahead of
it, the second rule never applies. "The message" is when it was written, however late it arrived. A zone
nobody can read is refused, and the model passes the hour without it.

**What is said and what is printed:**

| | What counts |
|---|---|
| Only one gives the day, or the hour | That one |
| The same day (as printed, or at home) | The day at home |
| Another hour | The one the person says |
| Another day | Nothing is recorded: `days_differ`, and nheww asks |
| A correction of an entry that is recorded | The person's, always |
| A file without a word | All is taken as printed, whatever fields the model used |

**When the days differ** the entry waits like any other pending one. Its `draft` has both days in `days`, each with
its hour, and the program, not the model, writes the two options. A tap settles it by itself, whatever
days the model passes again. An answer in words is read by the model, which may pass one of the two or yet
another day; until it passes one, nothing is recorded. The hour of the receipt goes with the receipt's day only.
Meanwhile the line shows no day. `days` stays in the draft, empty, once it is settled, so that the same
receipt does not raise the question again. In a long document nobody can be asked: the line is set aside for the
person, and the answer counts in the same way.

**What the program notices.** Two calls are sent back once, each with a hint, and the model has the last word:

- in a document read line by line, an entry with no day, or with one that its own lines do not print (the day of the line above
  or below), when they print one, as dd/mm or as 2026-12-02;
- an installment after the first with only a printed day, when that may be the day of the purchase: counted from it,
  this installment would not be later than the month of the message.

**What this cannot see:** a receipt in Brasília time that does not say so and is sent later than the difference.
It stays an hour ahead.

### Indexing and partitioning

A household produces a few thousand rows a year. The numbers below are from a synthetic
50,000-entry ledger (roughly 15 years of entries, 300 counterparties: a 13.7 MB file), measured
on SQLite 3.45 on 2 December 2026, the median of 20 runs; the test named below checks that the
indexes are chosen.

| Query | Index used | Time |
|---|---|---|
| One month by category, through `ledger` | `transactions_report_idx`, and the categories of each entry | 0.3 ms, with 37,400 entries on 31 December |
| One year by month and kind | `transactions_report_idx` | 2.4 ms |
| Text search (`search LIKE '%padaria%'`, 20 results) | none: a scan | 0.8 ms |
| Duplicate check before an insert | `transactions_dedupe_idx` | under 0.01 ms |
| The entries of one counterparty | `transactions_counterparty_idx`, covering | 0.02 ms |
| What each counterparty's entries have been (before every run) | none: one pass over the ledger | 6 ms |
| Recording an entry (a transaction, counterparty looked up) | | 0.08 ms |
| All time by category (full scan, by design) | none | 21 ms |

- `transactions_report_idx (occurred_on, kind, amount_cents, user_id, method) WHERE
  status = 'confirmed'`: the figures of any period, from the index alone, but for those of the categorias, which are looked up
  in `transaction_categories` by each lançamento's number. The `WHERE` matches the
  `ledger` view's filter, which is what lets queries through the view use it. The last three columns
  came with the Painel: they make the file 5% larger and long periods two to three times faster.
- `transaction_categories_idx (category_id, transaction_id)`, unique: the lançamentos of one category, and none has it twice.
  Those of a lançamento, in their order, are the table itself (its primary key, `WITHOUT ROWID`).
- `transactions_dedupe_idx (amount_cents, occurred_on)`: "same amount within a day of this
  date".
- No index for text search. Postgres had a trigram index for `search LIKE '%padaria%'`; SQLite
  has none, and reading every entry's lower-cased, accent-free text takes under a millisecond
  at this size.
- `transactions_counterparty_idx (counterparty_id, kind) WHERE status = 'confirmed'`: the entries of one counterparty by
  kind ("quanto já pagamos pra Ronalda?"), answered from the index alone. The count of entries per counterparty, kind and
  category that every run starts with is a full pass by design: 6 ms at 50,000 entries.
- The view's joins to people, categories and counterparties are kept even when a query uses
  none of their columns (SQLite does not drop them through a view); each is a lookup by
  primary key, and the full scan above includes them.
- `threads_waiting_idx (user_id, waiting_until) WHERE status = 'open'`: the router's question
  ("which threads wait?") and the expiry sweep. `inbox_queue_idx` holds only
  queued rows, a handful at most. A partial index on open `questions`,
  `messages (thread_id, turn)` for rebuilding a thread, and `messages (changed)`, unique, for
  what is new in the conversa.
- No index on `occurred_at` or `recorded_at`: only the model's queries filter on them, on a copy. Periods go through
  `occurred_on`.

**No partitioning, and none needed.** SQLite has no partitioning, and a household does not
need it: the full 15-year scan above is 21 ms. A ledger of tens of millions of rows would be
the point to reconsider the database, not the table layout.

**The Painel**, with 40,000 entries over ten years (a 11.3 MB file), measured over HTTP on two cores of
a Ryzen 5 5600GT in December 2026, medians:

| Asked for | Time | Size |
|---|---|---|
| A month | 3 ms | 10 KB |
| A month, right after an entry was recorded | 20 ms | 10 KB |
| All ten years | 27 ms | 11 KB |
| The entries behind a month's spending | 4 ms | 19 KB |
| 10,000 entries in one list (nobody starts there: a list opens with 100) | 255 ms | 1.9 MB |

After a change, the spending of every month is counted again (16 ms), once for all devices. From the change
to the new figure on four open screens took some 50 ms. A hundred entries recorded in two
seconds with four devices open cost 16 requests in all.

The test `test_indexes_serve_the_queries_they_were_built_for` fails if a schema change stops the
planner from using these indexes.

## 4. Safety and privacy

**Who can use it.** Whoever has a login, which only `nheww login`, run on the server, creates. The
rules are in `identity.py`, and `web/guard.py` applies them to every request:

- **Closed unless listed.** The guard stands before the router and refuses any request without a
  valid device, for addresses that do not exist too. What is open is a short list: the built files
  of the web app, which hold nothing of the casa, and `POST /api/login`. A test asks for every
  address there is.
- **A device** is a browser that logged in. It holds a random token of 256 bits, and the database
  its SHA-256. The row is read at every request, so a device that was disconnected, from the app or
  by a reset on the server, is refused at its next one. Unused for 90 days, it is logged out.
- **The cookie** with the token is out of reach of scripts, goes only to the app's own site and only
  over HTTPS. The only exception is dev mode (below), and `Cookie` in `guard.py` is the one place
  that says so. The browser is told to keep it for 90 days, again at most once an
  hour while it is used.
- **An atalho** has a code of 256 random bits, of which the database has the SHA-256. It is looked at in one address
  only, which takes a file and gives nothing: in any other it is a request without a device. That address looks at nothing but
  the code, not even at the cookie. It does not end by itself: a person cancels it or makes another, which replaces it, and the command on the
  server that resets a password ends it.
- **Other sites.** (Two addresses are exceptions: one changes nothing, "Sharing from another app", and the other needs
  the code of an atalho, which no page has.) A request that changes something must have the `Origin` of the app itself, scheme
  included, and carry JSON. Behind a proxy the scheme is the one the proxy reports, so the proxy has
  to be named in `NHEWW_TRUSTED_PROXIES`, or nobody can log in.
- **Passwords** are kept as scrypt hashes (32 MB and about 0.2 s each), calculated one at a time so
  that a burst of logins cannot use up the server's memory. Five more logins wait in line; after
  that they are refused at once, and told to try again in a few seconds.
- **Guessing.** Wrong passwords are counted per login and per address (for IPv6, per /64). From the
  fourth on a login, or the eleventh from an address, each attempt waits 1, 2, 4 and then 8 seconds;
  after 10 and 30 they are refused, the right one included, until 15 minutes pass without another.
  An attempt counts when it begins, so sending many at once gains nothing. A login that does not
  exist is counted, waits and is hashed the same way, so neither the answer nor its time tells.
  The price: a stranger who knows a login can keep it from logging in on a new device. The counts
  are in memory, and a restart forgets them.
- **The page** loads nothing from anywhere else: the content policy sent with every answer allows
  the app's own files only, with nothing inline, and pictures of the device itself (`blob:`) before they
  are sent.

Changing one's own password does not log out the other devices: the list of devices does that, one
by one. A person sees and disconnects only their own devices.

**Notifications** leave the server, so:

- What one says is encrypted for one browser (RFC 8291). The push service sees where it goes, when, and
  that it is from nheww's address; neither the text nor its length.
- The text is made when it is sent and kept nowhere, so what is erased for good has nothing left here.
  A device that was told something may still show it: that cannot be taken back.
- The logs name the device's number, a status and a kind of error, never the text or the address.
- The address a device gives is hostile input: a logged-in person could aim it at the server's own
  network. Only https on port 443 is taken, by name. At each sending the name is looked up, refused
  if any answer is not a public address, and the connection goes to the address that was checked.
  Redirects are not followed, the answer's body is not read, and all of it has 10 seconds.
- The private key is in the database, so also in its copies: whoever has one has the whole ledger
  already. Without the key, everybody would have to turn notifications on again.

**Dev mode** (`nheww dev`, `dev.py`) is nheww at `http://localhost` with two invented people whose
password everybody knows, so it must never face anyone else:

- It is a command, not a setting: nothing in a settings file or in the environment turns it on, so
  nothing copied to a server can. The production image runs `nheww run`.
- It listens on this computer only, and refuses to start with a `NHEWW_HOST` that says otherwise.
  The image sets `NHEWW_HOST=0.0.0.0`, so it does not start in there.
- Its settings may be the server's: `.env` can be a link to `.env.prod`, so that a key is in one
  place. `NHEWW_ADDRESS` and `NHEWW_TRUSTED_PROXIES` are then there, and dev mode uses neither.
- It answers only requests for `localhost` or `127.0.0.1`. A proxy on the same computer, or a page
  whose name was made to point at it, asks for another name and gets a 400.
- Its cookie goes over plain HTTP, because Safari keeps no `Secure` cookie from
  `http://localhost`. It has another name, which nheww does not look at outside dev mode.
- Its database is always `data/dev/nheww-dev.db`. `NHEWW_DATABASE` is not looked at, a link in its
  place is refused, and clearing it deletes that file and SQLite's two next to it.
- No copy is made of it: no daily one, and none before an upgrade, which is still all or nothing.
- The key of the model may be missing. The engine then has no model: whoever calls nheww is told that
  it is unavailable, the rest is left alone, and nothing is kept waiting.
- The page is told by a line that the program writes into it (`DevMode` in `wire.py`), so that
  outside dev mode there is no address to ask and nothing to find.

**The way in.** The internet reaches ports 80 and 443 of Caddy, and nothing of nheww directly.
Caddy tells nheww who the client is, dropping what the client says of itself, and nheww takes the
word only of the small network the two share. That network has IPv6 of its own: without it Docker
passes IPv6 connections on as if they were its own, and everyone's wrong passwords would be counted
together. HTTP/3 is off, because it would need one more open port, and HTTP/2 because of floods
(below).

**The server** lets in SSH, by key only, and those two ports. Its firewall (`server/nftables.conf`)
has a chain for what goes to containers, because a port that Docker publishes never passes the chain
for the server itself: without it, whatever a compose file publishes by mistake would be open.

Nobody logs in as root. The user `nheww` deploys, with a key, and has no password and no `sudo`; what
needs root is done with `su -` and root's password. This keeps root off the network, and **does not
contain a stolen key**: `nheww` is in the group `docker`, and whoever is can start a container that
has the whole disk, and so become root on that server. Rootless Docker would keep them from root. It
was not taken, because the key would still open everything of worth there (the database, the
backups, the DeepSeek key), and it asks for more to set up and keep right: permission for ports 80
and 443, other firewall rules, and the client's address, which limits wrong passwords. That last one
reaches the containers only since RootlessKit 3.0 and with Docker's userland proxy off
([Docker's documentation](https://docs.docker.com/engine/security/rootless/troubleshoot/)); whether
it does over IPv6 was not tried.

**Files from outside** are taken for hostile until proven otherwise.

- What a file is, is decided by what is in it, never by its name or by what the sender says it is (see "Files of
  every kind"). It has at most 25 MB, counted while it arrives. What is refused is erased before the answer.
- nheww never opens one in its own process. `apart.py` starts another for one file, one at a time,
  without the keys, without permission to write, with a limit of 640 MB of addresses and 60 seconds.
  A file that breaks it, or makes it use all the memory, costs that process and an answer to the
  person.
- **Memory.** The container has 512 MB and nheww uses some 110 of them, or 140 with ten years of data, so at least 370 are left for that
  process, and because there is only ever one, however many files arrive or are read for the model,
  that is all they take together. The others wait on the disk, but for a
  document to be read for the model, which waits in nheww's memory (25 MB at most, one for each person). It needs up to 350 MB for the largest picture
  that is accepted (50 million points, looked at before opening it). The limit of 640 MB is of
  addresses, of which it uses about half, so a hostile file can still reach the end of the
  container's memory. The kernel then ends that process and not nheww, because it has asked to be the first
  (`oom_score_adj`). Tried in the production image on 28 December 2026, with 2 cores and nheww at 110 MB: four
  HEIC pictures of 49 million points sent at the same moment took 7.7 s, the container peaked at 453 MB,
  and the event loop was never held for more than 12 ms. With 300 MB for the container all four were
  refused with a reason, and nheww went on. With ten years of data all four are still taken, with some 20 MB to spare.
  A picture that large in TIFF or AVIF, which no phone was found to make, needs 300 to 490 MB (measured on a development computer), so in the
  container it may be refused as too heavy. A text of 25 MB needs 170.
- A picture is drawn again there, so what is kept and given back is nheww's own JPEG, without anything
  else that was in the file. A document is kept as it came.
- They are given by the number of the attachment, to logged-in devices only, with the type nheww
  knows them to have, `nosniff`, `no-store` and a content policy that allows nothing. A document is always
  a download (`attachment`): the browser does not run what is inside it.
- What the sender called a file is only shown. No path is ever made of it.

### Under a flood

The provider filters what would fill the line to the server. The rest reaches a small server from
strangers, who can open connections, ask for things, send slowly, send too much, or guess passwords,
from one address or from many. The aim is that whoever is logged in goes on as if nothing happened.
Three places have a limit each, and each file gives the reason for its numbers:

| Where | What it stops |
|---|---|
| The firewall, `server/nftables.conf` | Connections: at a time and per second for each address (an IPv6 /64 is one), and 4000 in all, which is what fits in Caddy's memory. |
| Caddy, `Caddyfile` | Whoever is slow, silent, does not read the answer, or sends too much. nheww gets a request when it is complete. Of requests without a device's cookie, 100 at a time go through. Whoever is refused has to connect again. |
| Caddy, for `POST /atalho` | Nothing waits there: nheww sees the code first, and with a wrong one Caddy ends the connection after the answer, however much was still to come. 100 at a time, apart from the logins. |
| nheww, `web/strangers.py` and `identity.py` | Requests without a login: 300 for each address and then 10 a second, and 64 at a time in all. Logins: the line above. |

- **A device that is logged in is not counted by nheww**, wherever it is: a stranger behind the same
  address (a mobile network has thousands) takes nothing from it there. Only the firewall, which
  cannot tell them apart, counts them together.
- **HTTP/1.1 only.** One HTTP/2 connection carries up to 250 requests at a time, the firewall cannot
  see them, and stock Caddy has no setting for how many. Fifteen addresses stopped Caddy for
  lack of memory within five seconds. With HTTP/1.1 a connection is one request at a time, so counting
  connections is enough. The price: a browser has 6 connections for all its pages together, and a
  live feed keeps one. So a device has at most 3 live feeds, the oldest gives way to a new one, and a
  page nobody is looking at does not ask for its place back until someone does.
- **No Caddy of our own.** A module that counts requests exists, but the family would have to build it
  and keep it up to date. nheww counts them, and Caddy ends the connection of whoever is over.
- **A slow phone is not a slow attacker**: what is sent gets 15 seconds and one more for each KB that
  arrived, so there is no limit on the time a large file takes.
- **Passwords** are checked by a thread that gives way to everything else nheww does.
- **Nothing is left behind**: strangers write nothing to the database and reach no model. Neither
  program writes a line for each request, Caddy writes at most 20 lines a minute of each kind, and
  Docker keeps 30 MB of logs of each container.
- **The health check** asks from inside the container and is never refused, so a flood does not look
  like a program that stopped.

`make flood` tries it (`scripts/flood/`), on a stand-in server with 2 processors and 2 GB, this
firewall and a Docker of its own. In 30 seconds of every kind of flood at once, from 100 IPv4
addresses and 50 IPv6 networks, on 28 December 2026:

| | Before these limits | With them | With them, and HTTP/2 |
|---|---|---|---|
| A message, from sending it to the other person's screen | half within 1.1 s, up to 10 s | half within 0.06 s, up to 0.22 s | half within 2.5 s, up to 19 s |
| Live feeds lost | 14 | 0 | 2 |
| Caddy stopped for lack of memory | 7 times | never (259 of 512 MB) | once |
| nheww's memory, of 512 MB | 318 MB | 108 MB | 143 MB |

(The last column is from 20 seconds.) SSH answered within 0.1 s in all of them.

**What this does not stop:**

- **More than the line can carry.** Nothing on the server helps then, SSH included. Only the
  provider can.
- **Hundreds of addresses at once.** They can hold all 4000 connections. From 600 addresses, whoever
  was connected went on writing as before, but half of the attempts to open the app anew failed
  while it lasted. The app tries again by itself, and keeps what was written until it is through.
- **Logging in on a new device** during a flood of guesses: the line is full most of the time. A
  stranger who knows a login can also keep it refused, as said above.
- **A stranger behind the casa's own address** shares its 64 connections.

**What the model can do** is limited to its tools. It cannot run code, fetch URLs or read
files. Tool arguments are validated (types, allowed values, registered names) before anything
touches the database, and no tool removes anything.

**SQL written by the model** reaches the ledger and nothing else. Each query runs on a database
of its own, in memory, that holds a copy of the `ledger` view and the categories of its entries: the household's file is opened
read-only for the copy and detached before the query runs. What people wrote, the
files, the audit log and the excluded entries are not in it, so no subquery, join or `WITH` can
get to them. An authorizer then lets the query read those two tables, call functions and select, and
refuses anything else (SQLite's own catalogue, writing, `ATTACH` of another file, `PRAGMA`,
loading an extension) before the statement runs. The copy costs some 0.2 s for 30,000 entries, more than half of it to put `recorded_at` on the household's clock.
Letting the query read the household's file through a list of allowed tables was the
alternative: it would have left the excluded entries readable in `transactions`, and SQLite
reports counting a `WITH` as reading a table of that name, so the list would have refused
legitimate queries. The driver refuses more than one
statement per call (`SELECT 1; DELETE ...`), a progress handler stops a query after 4 seconds,
and at most 200 rows are read. SQLite enforces this, not string filtering; the one string
check, that the query starts with `SELECT` or `WITH`, only gives the model a clearer error.

**Its memory** SQLite does not limit. In nheww's own process, `hex(zeroblob(200000000))` took 1 GB in half a second and
ended nheww in its container of 512 MB, at every start again. A limit for each value stops that one, but not
`json_group_array` over a `WITH` that never ends (1.1 GB in 4 s), nor a sort, which writes as much to temporary
files or keeps it in memory. So each query runs in a process of its own (`model_query.py`) that can have 192 MB of
addresses, writes no file, and is the first to go when the container's memory ends. It takes turns with the
process that opens files, so that there is only ever one of them. The worst of 21 queries written to use
memory now takes 185 MB there and nothing in nheww; an ordinary one takes 30 to 50 MB with 40,000 entries, and
the process some 40 ms to start. A value has at most 1 MB and a result 300,000 characters. The model is told which limit it met.

**Text from outside cannot pass for the program's, or for a person's message.** With the text of a
picture simply placed between quotes, a picture that closed them and imitated the next message
changed an amount in the ledger, with the real model. So everything from outside (messages,
readings, quotes, descriptions, notes, the names of counterparties and categories) enters the
context in one of two ways (`text.py`): in lines of its own that begin with a bar, or as a JSON
string in the middle of a line. No heading, speaker or mark begins with a bar, and nothing in a
text can begin a line without one. `test_context.py` builds contexts from random mixtures of the
program's own lines and checks that what the program wrote stays the same. People's names are the
exception: one line, given by whoever runs nheww. The lines of long documents and what the router
is asked follow the same rule.

**Only people give instructions.** The prompt says that nheww acts on what people write or say in
an audio, and that pictures, documents, quoted messages, the ledger and the memory are information. This
part is mostly the model's to follow, and the examples try it. The tools hold the rest: a file sent without a word cannot give
orders at all, and one with words beside it none that lasts or that reaches other entries (see "The instructions"). If someone did
craft a receipt that fooled the model, the worst outcome is a wrong lançamento, a wrong change to one that the message was
about, one that was excluded back in the ledger, or a wrong meta or money in one. All of it is
shown to everyone in the conversa, recorded in `audit_log`, and can be corrected. It cannot remove anything: the most
it gets is a button that asks a person.

**Mistakes are reversible.** An entry can be corrected, and an excluded one restored for 30
days. Every tool
call is in `audit_log`. A probable duplicate (same kind and amount within a day) is not saved
until confirmed, and the same file sent twice is flagged.

**Cost guard.** `NHEWW_DAILY_RUN_LIMIT` and the per-run step limit bound what a loop or a flood
of messages can spend.

**The containers**, nheww's and Caddy's, run as unprivileged users with a read-only filesystem, no
Linux capabilities, `no-new-privileges`, and memory and process limits. Each writes to disk in one
place, its volume: the database, its backups and the files people sent, and the certificates.

**Secrets** live in `.env.prod` on your laptop and reach the server only as container
environment. Anyone with Docker access on the server can read them there, so the server's SSH
access is the thing to protect: keys only, no password login, and not as root.

**Logs** carry one line per run (thread number, steps, token counts) and one per routing
decision, not what was said. An error traceback can still include a fragment of the data it
failed on.

**Where your data goes.** Be aware of what leaves your control:

| Party | Receives |
|---|---|
| DeepSeek | Every message a person sends (text, receipt images, voice notes), and the ledger rows needed to answer. DeepSeek is a Chinese company and processes data under its own privacy policy. |
| Your VPS provider | Runs the container and holds its disk: the database (ledger, the conversa, receipt readings), the pictures and documents, the copies next to it, which are not encrypted, the access to the files nheww made on Google Drive, and, in container memory, the DeepSeek key and the Google client. |
| Google | Only if the owner sets it up: the copies, encrypted with a key that neither Google nor the server has. Only copies of the database go there. It sees when they come, how many there are and how large each is. |

Only DeepSeek's API is implemented in `llm.py`. Moving to another provider with an
OpenAI-compatible API means adjusting that one file (the thinking-mode parameters, the 402
check, the balance and the page to add credits are DeepSeek-specific).

## 5. Deployment strategy

- **The image** is built in stages: Node builds the web app and stays behind, and the files it made
  go into the Python package.
- **Local first.** `make dev` runs nheww on a developer's computer without Docker (section 4, "Dev
  mode"); the test suite needs no keys and no services: every test makes its own database file.
- **Deploy** is `make deploy`: Docker Compose on your laptop drives the server's Docker over SSH
  (one connection, `scripts/one-ssh`), builds the images there with the latest base images, replaces
  the containers that changed, and fails unless nheww turns healthy. No registry, no CI, no git
  checkout on the server. The volumes `nheww-prod_data` (on an empty one the first start creates the
  database) and `nheww-prod_certificates` stay; Let's Encrypt issues 5 certificates a week for a name.
- **Memory**, without a flood, measured on 28 December 2026 with Docker 29 on a Debian 13 stand-in limited to 2 cores
  and 2 GB without swap: the whole system peaked at 411 MiB in a first deployment, caches not
  counted. Running, nheww takes 58 MiB with an empty database and Caddy 14.
- **Stopping** is graceful: on `docker stop` a message being processed gets 15 seconds to
  finish, and an open request 5. If one is cut off anyway, its event is still in the queue and is worked on again at
  the next start; that run sees the entries the interrupted one already made in its thread,
  and the duplicate check stands behind it.
- **Health** (`health.py`). Every 15 seconds nheww writes in a file which of its parts have
  stopped. The queue has when something is in it, it is not held for lack of credits, and for 10
  minutes no event was taken or finished and no call to the model ended (a failing call gives up
  after about 6). The scheduler has when it ended, slept a minute past its time, or has been at one
  thing for those 10 minutes. Docker runs a check every 30 seconds that reads the file, takes an old
  one for a hanging program, and asks the HTTP interface for the page.
- **Coming back.** Docker restarts a program that ends, but only marks one that is unhealthy. So in
  production the check itself ends nheww: at the third failure in a row it asks it to stop, at
  the fourth it kills it. Measured: 90 to 130 seconds from the fault to a new start, plus the 10
  minutes for a queue that hangs. The policy is `restart: always`: with `unless-stopped`, a reboot
  just after a crash of Docker left both containers down.
- **Rollback** is deploying the previous version of the code. If the newer one had upgraded the
  database, the previous one refuses it, and the copy taken before the upgrade has to be put
  back as well (see "Migrations" in section 3), without what was recorded since.
- **Backups** are made by nheww itself, every night: see below.

### Copies, and restoring one

Every night at 03:00 (household clock), or at the first start after it, `nightly.py` copies the database
with SQLite's online backup into `/data/backups/nheww-YYYY-MM-DD_HHMM.db`, while nheww works. After
`nheww backup-setup` it then closes that copy and sends it to the owner's Google Drive. `nheww backup` (`make backup`) does the same at once, from a second process.
It has a task of its own, apart from the scheduler: a Google that is busy is waited for.

**What goes where** (#66). Only the database goes to Google Drive. The lançamentos, the messages and the text
nheww read in each file are in it, so what is lost with the server is the pictures and documents themselves.
The household decided that they are not worth a second place that keeps them. `make backup-pull` brings them
too, to the computer of whoever runs it, and is the only way to have them away from the server.

**What a copy is** (`copies.py`, which knows nothing of Drive).

- The records are the whole database, `gzip` and then [age](https://age-encryption.org), in one file. A
  picture or document (a "receipt" in the names) is one file closed with age. Nothing is of our own making, and `age` and `gunzip` open them
  without nheww. `pyrage` is the binding of `rage`, an implementation of age in Rust.
- age's X25519 keys have two halves. The server has the public one (`/data/backup-key.txt`), which only
  closes. The recovery key is shown once, by `backup-setup`, which goes on only after two groups of it
  were typed back. It has a checksum, so a letter copied wrong is noticed.
- A receipt is called `receipt-<HMAC of its name>.jpg.age`, with the public half as the key. The name on the
  server is the hash of the content, which would tell whoever has the same file that the casa has it. The
  same receipt always has the same name, so `backup-pull` knows from a list what the computer has already.
- Everything goes from file to file in pieces: closing and opening 400 MB peaked at 35 MiB of memory for the whole
  process, the same as before it began.
- The newest closed copy also stays in `/data/backups`.
- Phones keep no copies. The household decided that the server and Google Drive are enough; `make
  backup-pull` puts an encrypted one on a computer.

**On Drive** (`drive.py`, `nightly.py`).

- The permission is `drive.file`: nheww reaches the files it made, and does not see the others.
- **The approval** is the flow for desktop apps with PKCE. Google sends the browser to `127.0.0.1` on the
  owner's computer, where nobody listens, and the owner pastes that address in the terminal. A server
  has no browser and Personal mode offers no flow for devices without one; a program on the owner's
  computer to catch the answer would have been one more thing to install.
- The refresh token is in `/data/google-drive.json`, which only nheww's user can read (0600). It is not in the
  database, because that is in every copy, and no log or error has it.
- There is one folder for each recovery key, so that a new key never meets copies of the old one. What is
  there is asked of Drive every night and kept nowhere here. A file somebody deleted goes again, and
  after a restore there is nothing to put right.
- Uploads are resumable: after a line that drops, nheww asks how
  much arrived and goes on from there, within a night's try; one cut off by a restart begins again.
- **What leaves.** Copies go after `NHEWW_BACKUP_KEEP_DAYS` (30), in the folders of old keys too. So what was
  erased for good is on Drive at most as long as the copies made before. Deleted means deleted, not moved to
  the trash. It is done before anything is sent, so a full Drive has room again.
- The folder of an old key stays, empty. Deleting a folder deletes what others put in it too, and with
  `drive.file` nheww cannot see whether anybody did.

**When it does not work.** Being busy (429, 5xx, rate limits) and dropped connections are tried again within the
run, with pauses that double, for about two minutes without progress. Then the conversa is told, once a night,
what is wrong and who has to do what: the approval was withdrawn or expired, the Drive is full, the API
is off. It is tried again every hour, without another word until it works again. A night in which nheww was
off is told at the next start, if that is after 06:00; a start before that is still in time.

**Restoring** (`restore.py`, `nheww restore`, `make restore`) has two steps.

1. *Get ready*, in a folder of its own, while nheww may be running: fetch the copy, open it, have SQLite check
   it, run the migrations it is missing, and gather the pictures and documents: those the server still has, also in
   what an earlier restore put aside, and the others from where the copy is. Each is compared with its hash. Another key, a damaged copy, one from a newer nheww or one from before the schema began anew ends here, with nothing changed.
   A receipt that is missing or damaged does not: the owner is told how many and decides. From Google Drive
   none is expected, so it is told before and after what the copy goes without, and nobody is asked about it.
   Either way the app says of each file that it is no longer there (`Store.forget_file`). Files whose 6 months are over
   are marked first: they are looked for nowhere, do not count as missing, and the swap takes them from the server.
2. *Swap*, with nheww stopped (it takes the lock of "One nheww per database"). What was there gets second names
   (hard links) in `/data/before-restore-...`, the restored receipts join the others, and one rename
   changes the database. A stop anywhere leaves the old database or the restored one, whole, and running
   the step again finishes it. The test stops it at every step.

If anything is there, even one login, it goes on only when the owner types `restore`. What was put aside is a copy like
any other and goes after 30 days; its files go sooner if their 6 months end, by the days its own database has
(`KeptFiles._tidy_asides`), also one that nheww had not read yet. What was got ready and not put in place goes too, with the nightly
copy after a day in which nothing in it changed, and so do copies that arrived over SSH for a restore that was not made: they
have files whose months would end there unseen (`Backup._drop_unfinished`). The restored conversa says in it from when it is. Passwords and devices are
the copy's too, so a device disconnected since then is connected again; docs/SERVER.md says to look.
Copies on the owner's computer (`make backup-pull`) go back the same way: they travel over SSH as a tar, of
which only files with the name of a copy are taken.

In dev mode there is no nightly copy, whatever the settings and the files next to the database say, and
Google is never contacted.

### Where a message's time goes

Measured on 2 December 2026, with nheww on a machine in Brazil and the database on Neon in
Ohio: real messages took 19 to 34 seconds from arrival to answer. Run again with a scripted
model that answers instantly and the database behind a delay that reproduces Neon's (498 ms
per pooled query: prepare, execute and the pool's reset, about three round trips of 166 ms),
the database alone took 14 to 17.5 seconds per message, for 55 to 69 round trips; at a
same-region delay of 2 ms it took 0.3 s, and on the local machine 0.1 s. Each call to the
model took about 3 seconds (the rest, by subtraction). The database was most of the wait, for
distance, not for the queries themselves.

That is what moved the data into nheww's process. With SQLite the database's share of a
message is a few milliseconds wherever nheww runs, and the model is what a person waits for:
about 3 seconds per call, one to five calls per message.

### Ten years of a casa

Measured on 28 December 2026, with ten years of an invented casa (37,400 lançamentos, about 10 a day, 108,000 items in the
conversa, 2,000 attachments, parcelas, fixos, cotas, cartões and metas; a file of 56 MB). nheww ran in its production image with 512 MB and
the time of two cores of a Ryzen 5 5600GT: a small VPS can take two or three times as long. Medians, over HTTP:

| What somebody does | Time |
|---|---|
| Open the conversa; one round of scrolling back | 14 ms; 13 ms |
| Go to a message of eight years ago | 20 ms |
| The Painel of this month; right after a change | 20 ms; 50–70 ms |
| Of another month or a year; of all ten years | 10–12 ms; 40 ms |
| The entries behind a figure | 6–10 ms |
| The full list, with words; with nothing asked | 17–22 ms; 46 ms |
| All of it as a file (0.6 to 2 MB sent), on the computer itself, 31 December | 0.8–0.9 s |
| Search the conversa: a word; one letter, the first time | 21–26 ms; 190 ms |
| The cartões, a fatura, the metas, the cotas, the categorias | 1–27 ms |
| Everything before the model is asked; `get_figures`; `query_ledger` | 120–150 ms; 11–36 ms; 230 ms |
| A message, until the other person's live feed has it | 3 ms |

When the categorias became lists (#92) the same questions were timed before and after, on 31 December 2026, in the program alone with 37,400
invented lançamentos of one categoria each and no container, medians of 7:

| | One in a column | A list |
|---|---|---|
| The figures of a month; of ten years | 0.3 ms; 24 ms | 0.4 ms; 36 ms |
| One categoria over ten years: its figures; by month; the list behind it | 3.4; 3.0; 3.9 ms | 6.1; 3.1; 6.5 ms |
| What is behind a cota of three categorias, in a month | 1.2 ms | 1.6 ms |
| The list of categorias; what each counterparty was | 21 ms; 35 ms | 28 ms; 60 ms |

What each categoria would leave behind (`removing.of_each`, #95), which the page with the list asks too, takes 75 ms more with 37,000
lançamentos of which a third has two.

The upgrade itself took 0.2 s, the copy included. The file grew from 12.3 to 13.0 MB.

A file of 37,000 lançamentos, measured on 31 December 2026 in the program alone, takes 0.9 s as XLSX and 0.8 s as CSV or JSON, and 1.1 and 0.9 s with one core for
everything. The process that makes it uses 26 to 33 MB, which it then gives back, and nheww itself up to 4 MB more. Meanwhile the conversa opened in 0.8 ms, 3.5 ms at the most, against 0.3
with nothing else going on.

It answers 1.3 to 1.5 s after the container started. The search then reads everything for some 2.4 s, in pieces that let others be answered.
Memory is 140 MB, against 60 with an empty database, and a copy takes 1.4 s. What keeps these low as the years go by:

- *The previstos* of a month are worked out only for the fixos of it that are not settled (`previstos.waiting`).
- *The whole ledger* is read in the order of the table (`NOT INDEXED` in `money.py` and `cartoes.py`): by an index each row is one more jump.
- *Where each lançamento came from* is kept between searches (`search.py`), and what each counterparty was is counted in one pass.

### The first opening on a slow phone

In Chromium, with the browser's "Slow 4G" and a processor 4 to 6 times slower, without the TLS of the real server, which adds a round
trip or two:

| | Time | Bytes |
|---|---|---|
| The first time, until the login can be used | 2.0 s | 100 KB |
| From the login to the messages | 1.4 s | 18 KB |
| Opened again, until the messages | 0.9 s | 18 KB |
| From there to the Painel | 0.2–0.5 s | nothing: it came with the conversa |

Caddy compresses nothing, so nheww does. The built files have a brotli copy each, made with them (`web/build.mjs`), and whole answers in JSON of
1000 bytes or more are sent with gzip (`Compressed` in `web/app.py`). The live feed is not: compression would hold its events back. `early.ts`,
the small script that comes first, also asks `/api/me`, so that the answer is under way while the app is still arriving.

## 6. Budget

DeepSeek prices for `deepseek-flash` (December 2026, per million tokens): US$0.15 input,
US$0.60 output off-peak, double at peak. Peak is 01:00–04:00 and 06:00–10:00 UTC on weekdays,
which is 22:00–01:00 and 03:00–07:00 in Brazil, so daytime use is off-peak.

Each call of a run sends some 11,000 tokens of instructions, tool definitions and context, plus the thread, and a run is 2–3
calls; one that only asks a question is one call. The first step reads some 900 tokens for a typical message and writes about 10,
US$0.00014: two people who write 200 messages a day to each other cost under US$1 a month with it, and nothing else.

Measured on 28 December 2026, all the examples once (190 messages in 132 conversas, on small ledgers): 486 calls, 3.97 million
tokens read and 83,000 written. At the list price that is US$0.65, or US$0.0034 for each message, the first step included, and
some US$3 a month at 30 messages a day for nheww. It is less in fact: 94% of what was read came from DeepSeek's cache, which
costs less, because the instructions and the tools come first and never change. In a casa that writes seldom the cache may
be cold more often. On 31 December, with what #89 added to the tools, the 130 examples that are in both runs read a third more, and all
164, those of the conferência too, came to US$1.24 at the list price, 96% of what was read from the cache. With a ledger of ten years the
instructions and the context are 26,000 to 27,000 characters together: the lists in it have a limit.

Reading a receipt photo is US$0.0005 more, and an hour of audio US$0.116; neither is counted in `runs`. The database costs nothing: it is a
file on the server's disk, 60 MB for ten years. A small VPS is US$0–5 a month depending on provider.

## 7. What has been verified, and what has not

### The examples

The automated tests script the model, so they show what the program does with an answer and nothing
about how good the answers are. That is what the examples are for: short invented conversas, each
message with what should come of it (`tests/examples/`; `make examples` runs them).

- **What is checked is the outcome:** the ledger and the metas before and after, the question and what it shows,
  whether there was a reply, the figures in it. Whatever happens without being expected is a failure
  too. Wording is not checked, but the rules of tone a program can check are, on every reply:
  Portuguese, the status marks, no exclamation marks or slang, no dash between sentences, nobody's money as "nosso"
  ("gastamos"), no word of the program ("ledger", "livro"), no question outside `ask_question`,
  and nothing that the entry shown under it already says.
- **They go the way a message goes**, through the queue and the engine, each in a casa of its own
  with a fixed clock (`Database(clock=...)`, which everything that asks for the time reads).
  `casa.py` is the only file that knows that way.
- **Reading files is left out,** but for the six of the conferência. A photo or a voice note is given as the text the reading step would
  have made of it, so they say nothing about how well DeepSeek reads or hears. PDFs are real.
- **The answers vary**, so an example can be run several times, and the result says how many times
  it held. Results are kept in `data/examples/` and can be compared. An example that is known not
  to hold is marked with the ticket that will see to it, and listed apart.
- They spend credits, so they never run with the tests. The run stops when the credits end or the
  key is refused, and the key is never written out.

There are 164 examples, and the test allows 170 (`tests/test_examples.py`). Each covers something that nothing else does, so
one is replaced only when another says the same.

**Four are of the relatórios** (`relatorios.py`): the days it is about, a day without anything, a text with its own period and one that asks to record.

**Three are of the relatórios by asking** (`TOLD_BY_ITSELF` in `cases.py`): one created, changed, paused and up for removal; one that lacks how often it comes; and a question of now, with what nheww tells anyway.

**Five are of the contas and cartões by asking** (`KEPT` in `cases.py`): a conta and its cartão, with a change; a conta without its type; a cartão without its days; one up for removal that pays a cartão; and somebody who only talks of opening a conta.

**Four are of files to download** (`DOWNLOADS` in `cases.py`): a period and a format, filters, what does not exist, and a question that asks for no file.

**What several categorias, asking, relatórios and downloads brought** (#104) was run on the real model on 31 December 2026: the examples it added or changed three times, then
those that something was changed for three to six times more, and all of them twice, not three times, because of what it costs. The first time 156 of 164 held and, after what it showed was put right, 163. The other
one was the example's fault: it took "não registrei" for "registrei". Of the 130 that were run before too, none held less often in that last run than on 29 December. What had failed, and what holds it now:

| What happened | How often | Now |
|---|---|---|
| "Foi na viagem" put the trip in the place of the meal | 3 of 6 | The field says where each goes, and the refusal says how to turn them: 0 of 7 |
| The limit of a cota that joins others was asked for | 3 of 3 | The tool says that nobody is asked: 0 of 5 |
| "Quero um relatório" got a rhythm that nobody said, or an answer at once | 2 of 3 | The program refuses the first (`Words.often`): 0 of 5 |
| A file without a period had all of time | 3 of 6 | The program makes it this month (`Words.ever`) |
| The link was said to be above the reply | after 5 of 24 messages | Sent back by `agent.py` |
| A fixo that was given as one only got the button | 3 of 8 | Sent back once: 0 of 7 |
| A habit became a fixo at once, or what it lacked was not asked | 2 of 5 | `Words.habit`: 0 of 7 |
| The question about the day of a fixo left a pending entry | 1 of 7 | The program leaves the entry out |
| Of two questions, the one that was sent back was lost | 1 of 1 | The run goes on: 0 of 5 |

Seen once and left: a note that repeats the categoria ("Café durante a viagem"). When somebody calls nheww, its reply often says what the line under it says too.

**Six are of the conferência** (`conferencias.py`, played by `by_phone.py`): real files over HTTP, as the app sends them, and what is on the page, in the ledger and in the Painel after it, to the cent.

| On 31 December 2026 | Held |
|---|---|
| `a-month-of-the-casa`: two contas, a fatura with two cards, a transferência, parcelas, the rent, cash | 11 of 12 |
| `every-form-of-extrato` | 7 of 7 |
| `every-form-of-fatura` | 7 of 7 |
| `an-extrato-of-100-lines` | 18 of 20 |
| `a-conferencia-in-words`: "segue o extrato", an answer in one's own words, a new gasto meanwhile, a fixo whose name is cut short | 5 of 5 |
| `the-same-amount-by-chance` | 13 of 13 |

These are the runs after the faults that earlier ones found were mended, at both levels of reasoning. The miss of the month was a fault too, since mended: the line of the total, which the model had used and not listed, was named as not understood. The two of the 100 lines are the pet shop (see "Its runs").
`between-people` held 3 of 5: now and then "do mercado de ontem" still becomes the day of the Pix, or the counterparty is the one who sent it.

They replace the tests that looked for sentences in the instructions and the tool descriptions.
Those said nothing about how nheww behaves, and got in the way of improving the text.

Verified here, with the automated tests and manual runs:

- Money parsing and formatting, categories, duplicates, soft delete, search (a real SQLite
  file per test).
- The database layer: moments, dates and JSON written
  and read back unchanged, timestamps from SQLite's own clock in the same form; numbered
  parameters bound in their order and repeated; transactions all-or-nothing, nested ones
  rolled back alone; the database refusing what must never be (a person
  without a name, a shared name, a message taken twice, a number used twice in the conversa, an
  entry's day not its moment's, money in fractions of a cent or zero, an entry without a
  counterparty, a queued event or message pointing at nothing); a sum of 300 amounts exact to
  the cent; a copy that is a complete database, and copies older than the kept days
  removed while the rest of the folder is left.
- **Copies**, against a stand-in for Google that keeps files in memory (`tests/google.py`): the whole round, from a
  casa with lançamentos and receipts to an empty server that shows the same figures and conversa, with its
  files from the owner's computer and without them from Drive; one a night across restarts; 30 days kept; only
  the database on Drive, the copies that are too old deleted first and the owner's own files untouched; uploads and downloads whose line drops; every failure told once a night, and its end;
  the nights nheww was off; a swap stopped at each of its steps; wrong keys, damaged and newer copies, and those from before the schema began anew,
  that change nothing; the real program sending its copy, with no secret in its log; dev mode, set up for
  copies, asking Google for nothing. On 28 December 2026 the `make` commands were run against real Docker
  29 with that stand-in, and the real `age` opened a copy. **Not verified:** Google itself, from the
  console's pages to a night's copy, and whether nheww still reaches its files after an approval was
  withdrawn and given again. If not, it makes a new folder and sends everything again.
- The atalho, over HTTP with requests written as an iPhone's (`test_atalho.py`): names with accents and without, HEIC, refusals, the
  limit of a day, wrong and cancelled codes, and every other address refusing the code. The section in "Sua conta" in Chromium
  (`test_browser_atalho.py`). Caddy by hand, as section 2 says. **Not verified:** the shortcut on a real iPhone, and what each bank's app shares.
- What whoever sent through an atalho is notified of, over HTTP with a push service in memory (`test_atalho_notified.py`), and the
  offer to turn notifications on, in Chromium. **Not verified:** on a real iPhone, that one notification takes the place of another.
- What strangers can take, over HTTP against the real application (`test_flood.py`), and the whole of
  it on a stand-in for the server (`make flood`; section 4, "Under a flood"). **Not verified:** a
  flood over the internet, and what the provider's own filter does.
- Logging in, over HTTP against the real application: the limits on guessing, disconnected and
  unused devices, requests from other sites, and every address refusing a request without a
  device. In Chromium, at phone and computer size, light and dark: the pages by keyboard, their
  accessibility (axe-core), nothing loaded from elsewhere, and still being logged in after the
  browser closed and the server restarted.
- The app on a device, in Chromium with real builds of it (`test_installed.py`): opening without
  internet; a message written then, sent once; nothing of `/api/` through the service worker; an empty
  storage after logging out, being disconnected while offline and a password reset, in every tab;
  one version after another with the app open, closed and in the middle of writing, one that does not
  install, one that does not start, going back, and the way out of a broken service worker. **Not
  verified:** any of it on a real iPhone or Android phone, and Safari's own service worker.
- Sharing from another app (`test_share.py` over HTTP, `test_browser_shared.py` in Chromium with a form like
  Chrome's): pictures, documents and text, once and twice, next to a message, a reply, a file and an audio that
  were waiting; logged out, disconnected, another person logging in; without internet; before there is
  a service worker. The refusal for a phone without a cookie was tried by hand with the real Caddy.
  **Not verified:** any of it from a real Android phone, whose Share menu nothing here can imitate.
- The casa's clock, in Chromium on devices in Tokyo and Los Angeles, at moments when they are on another day
  than the casa (`test_browser_clock.py`): messages and their days, midnight with the app open, the
  history, pending entries, exclusions, the connected devices; the Painel in Tokyo; what was kept, without
  internet; clocks a day and a year off, across midnight, with and without a connection; the setting changed under open apps; the day on the lines; the form and
  the full list.
- The Painel, over HTTP: figures of every kind of period against sums done by hand, what is behind each
  adding up to it, transfers and excluded entries nowhere, months ending at the casa's midnight, the
  feed telling every kind of change, and `get_figures` giving the same as the Painel. In
  Chromium: over the conversa, neither losing its place; by keyboard; light and
  dark (axe-core); a device in another time zone; two devices following a change; without internet, and
  nothing left after logging out. **Not verified:** the Painel on a real phone, and how the
  real model chooses between `get_figures` and `query_ledger`: there are examples, which held, and no months of real use.
- **Files of every kind**, over HTTP: one of each kind that is refused, with its reason and nothing left on the disk
  or in the database; wrong names; texts that begin like something else; accents and line breaks in each encoding; long texts,
  their report and their limits; a text as a receipt, found, recognised, copied, erased. In Chromium: choosing,
  sharing, refusing one of several, saving. **Not verified:** choosing and sharing files on real phones, above all HEIC pictures
  chosen with the clip of an iPhone.
- Replying, over HTTP and in Chromium: the slide with simulated touches, and that scrolling, selecting
  text and the edge of the screen come before it; the mouse and the keyboard; the quote read from the
  original as it is now, also through a reload and when the original is thousands of messages back.
- **Holding, reacting and deleting:** over HTTP: one reaction for each person, families, flags and skin
  tones taken and anything else refused; only the writer deletes; a database dump and the disk with nothing
  left of a deleted message; one deleted before nheww began, in the middle of a run, during a credit
  hold and while its audio waits; the notification replaced. In Chromium: simulated fingers, the mouse,
  the keyboard, light and dark (axe-core). **Not verified:** any of it on a real phone, above all that
  iOS shows neither its magnifier nor its menu.
- The read-only query guard against writes (directly, inside a `WITH`, after a first statement),
  `ATTACH`, `PRAGMA` in both forms, loading an extension, and a runaway recursive query, which is
  stopped at its time limit while the rest of nheww keeps running; against reading anything but
  the ledger (every other kind of table, the excluded entries, the catalogue), directly or
  through a subquery, a join or a `WITH` that borrows the ledger's name; that the kinds of query
  the model is taught still work; and that report queries see the household's wall clock and
  `today()`.
- A correction to an excluded entry: refused with nothing changed, the offer to restore it, and
  the same correction working and counting once it is restored.
- Both timestamps for each case in the table above.
- **The conversa:** one sequence for messages, entries, questions and notices; an entry read from
  the ledger wherever it is shown; a correction, a renamed category or an answered question
  moving the items that show it to the end of the changes and not of the conversa; a message
  sent twice taken once.
- **The full list and adding:** over HTTP: words with and without accents, `%` and `_`, every filter alone and
  together, the totals with parcelas, transfers and estornos, 20,000 entries; every field refused in words,
  duplicates, two people at once, the same form three times at once and after a restart, with no
  model and with one that fails. In a browser: the address, "back" and a reload, no request with the words in its
  address, a lost connection and a lost answer.
- **Downloading:** over HTTP: every column of the three formats, the same lançamentos and the same sum as the list with every filter, and as the Painel in a month;
  texts like formulas; no login; no words in a log; 37,000 lançamentos while others are answered. The XLSX is read by `sheets.py`, which shares nothing with what
  writes it. In a browser: the file saved, the share sheet of an iPhone (invented there), an address that asks for it before the login, the link in the conversa. What nheww says of a link, what it leads to, and what the model may not write are in `tests/test_asked_download.py`. By hand, LibreOffice opened an XLSX and a
  CSV of 37,000: days as days, numbers as numbers, the same sum, no formula. **Not verified:** Excel itself, and saving on a real iPhone or Android phone.
- **Correcting and excluding:** over HTTP with two people: every field, what is refused, a new
  category, the second of two told what the first changed; excluding and restoring, only from a
  logged-in device; the last of the 30 days on the household's clock; a database dump with nothing
  left of an erased entry or its receipt; the same file sent again after that. A scripted model
  trying every tool in random order excludes nothing. In Chromium: the form, a change arriving
  while it is open, an exclusion meanwhile, no connection, the keyboard, light and dark.
- **Several categorias:** over HTTP: whole in each bar and in the list behind it, once in every total; when the Painel says so; two people at
  once; what the history says; parcelas, the confirmed previsto, a conferência, an estorno; what an app of before sends. In Chromium: a finger, the
  keyboard, a dispute, four long names at 320 px, messages kept by the app of before, light and dark.
- **Categories:** over HTTP with two people: the starting list, adding, renaming, two spellings of one
  name, merging with the number the person was told and with another, a stop at every statement of a
  merge and of a removal; removing: what only loses it, what needs another, numbers that changed, parcelas, fixos, buttons, what waits,
  the history, the cotas, a conferência undone after it; a name that nobody chose refused, in a long document too, and the same one taken once a
  person tapped or wrote it. In Chromium: the list and its form, the button in the conversa, a number
  that changes while the person reads, no connection, the keyboard, light and dark. **Not verified:**
  how often the real model asks; the examples about categories are there to show it.
- **Several categorias in the conversa** (`test_told_categorias.py`): with a scripted model that also does what it should not: one that nobody named, one lost
  in a correction, one that is not on the list; a memória, an answer, a plural; an estorno, a fixo and a conferência; both at once, each and
  the total, through `get_figures` and SQL. The real model tells "foi na viagem" from "foi mercado" in
  `also-of-the-trip` and `in-two-categorias` (see "The examples").
- **The first step:** called by its name in several ways and not by its name in a sentence or an
  address; a reply to nheww, to a lançamento and to a person; a lone emoji; only `talk` left alone;
  every unusable answer and a provider that fails leading to a run; what it is shown of the talk;
  only the person's own waiting threads as candidates; a message judged by its arrival time.
- **When a message was written:** over HTTP: a purchase written on the 31st and delivered on the 1st, with
  both months; figures and queries that agree with "now"; a clock half a day and a year off; times that cannot be, none, and from
  before the login; the same message and the same tap twice; a pending entry completed days later; an audio;
  what a late message is read with; a repeat that arrives days later; a program that stops before and in the
  middle of it; the order and hours of the conversa. In Chromium: a message, a tap and an audio
  made without a connection or sent later. On 28 December 2026
  the real model read a "now" in the past as it should: the examples `late-purchase` and `late-question-this-month` held 3 of 3.
- **The day and hour of a receipt:** over HTTP, in a casa in Manaus and one on Brasília time: a picture and a PDF, with words
  and without (as another app shares it); the ways a zone is written; the minutes around the difference, also in a
  message that comes days later; near midnight; words that agree, complete and disagree; the choice by a tap, in words
  and of neither day; a correction; a long document; the two calls that are sent back once. With the real model, on 28 December
  2026: `receipt-of-another-day`, `receipt-completes-the-words` and `receipt-in-brasilia-time` held 20 of 20 times
  each. Two more, of a card's bill and of a long statement, held 14 of 14 and 19 of 20 (once it took two equal lines for one); lists took their place when extratos and faturas went another way (#80).
- When it was recorded, over HTTP: every way in, every correction, parcelas, a message that comes late, the two answers
  about yesterday. The real model tells "o que lançamos ontem" from "o que gastamos
  ontem" (`recorded-yesterday`) since the ledger's description names the verbs people use for it.
- **The hour, when it is known:** over HTTP (`test_hour.py`): told, pending, in a document, in parcelas, of a previsto, corrected by
  nheww and in the form, asked about. In Chromium: the details and both forms with and without one.
  On 28 December 2026 the real model held `yesterday-evening` 22 of 22, `hour-corrected` 18 of 18 and `by-the-hour`, which
  says how many entries have none, 22 of 22.
- **nheww in the conversa:** a talk that leaves no trace; a run that stays out, also of a thread
  with an open question; what each run is shown of the talk; the daily limit, missing credits, no key and
  a failing provider with people chatting meanwhile; who writes not waiting for a run; nheww seen
  at work until it answers, fails or stops; the program stopped at every statement of a message.
- **Ticks and "digitando…":** over HTTP: the places never going back nor past the end, and staying when
  the device goes; what the others hear and one's own devices do not; writing that ends with the message, with
  time, and with nothing else happening; forty changes that wait for one event while a message does
  not; no message, no call of the model and nothing written of it. In Chromium: each state and its
  words; what is not read with the app hidden, on another page, under a form or further down; what
  was read offline told later; read on one device and gone from the other; how many requests ten seconds of
  chatting take; light and dark. Not tried on a phone.
- **Relatórios:** over HTTP (`test_relatorios.py`): each comes once at its hour, with the period of the Painel; nheww off at the hour, back on
  the same day and on the next; stopped while one is made and as it is written; two due together; no credits, a
  provider that fails and the daily limit; paused, changed and removed just before and during it; a model that calls every
  tool that writes; a try; a reply; the notification. In Chromium (`test_browser_relatorios.py`): the list, the form, two people at once, light and dark, phone and computer. By asking (`test_asked_relatorios.py`): with
  and without a day and an hour, a question of now, ten on, a name that is taken, changed, paused, removed with the button; its line and its button in Chromium (`test_browser_asked_for.py`). Not
  tried on a phone. With the real model: see "The examples".
- **Threads:** cleared when the run ends, kept while a question is open, forgotten after the
  waiting time with a notice that says the time and what became of the entry.
- **Concurrency on SQLite:** a statement from another task while a transaction is open is
  refused and the transaction ends as its own task meant; the connection refuses another
  thread; a second claim on a database file is refused until the first is released, and a
  second `nheww run` process on a claimed database exits; 300
  writes from another connection interleaved with 300 of nheww's, none failing with
  "database is locked"; a model's query and a backup running while nheww writes, the
  writes going on meanwhile and the backup complete. In production, a second `nheww run`
  started inside the running container was refused with the same message, and the first went
  on without an error.
- **Counterparties:** one row per name whatever the case, the accents and the spacing, with
  the first spelling kept; no entry without one, at the tool (missing or blank), at the store
  and at the database, with nothing kept of a refused attempt; changed and created through an
  update, never removed, with the search text following; the history counted by kind and category,
  the most used first, without excluded entries and following restores and corrections; a
  seldom used one listed when the message, a quoted message or the reading of a receipt names
  it as whole words; the list as the model receives it, also past 40 counterparties; the
  planner answering one counterparty's entries from its index alone on a 50,000-row table.
- **How an entry is shown:** as text, always the same six lines; the date the entry happened on,
  also after it is moved, and the day of the message for one not recorded yet with nothing said
  about when; the first label by kind of entry; methods named as people name them, with
  installments; a recorded entry without a method shown as "não informada", a field not known yet
  as "a informar", an entry not recorded yet as such; names that cannot break the markup. In a
  run: the entry shown whatever the model wrote (everything repeated, another subject, nothing at
  all), with who did it and what was done; each entry once, in the order saved, also when it was
  recorded and corrected in the same run, or when the run failed after saving; anything else that
  changed as a line in one notice. For questions: what is known of an entry that cannot be
  recorded yet kept with the question, also after it is answered, absent from what the model
  reads as its own words; the entry not shown twice when it was just above; an entry recorded
  earlier shown with a question about it; the router reading both as plain text; a reply to an
  entry telling the model which one is meant. **With the real DeepSeek**, eleven messages on an
  empty ledger on 2 December 2026, when the program still wrote the six lines into the reply: in
  every confirmation the model wrote one short sentence and at most a remark, repeating none of
  the values shown; both questions asked before recording (a dinner with no place, a Pix with no
  purpose) came with `entry` filled in; an entry without a method was completed by a tap; one
  message with two entries produced two. In five more messages the days said ("anteontem",
  "ontem", "foi no dia 30/11") were the days of the entries.
- **Follow-ups:** a message sent after a settled subject has that subject as background, apart
  from the conversation it is answered in, with when it began, what was said and the entries it
  recorded or changed as they are now (also the ones it only changed); the three most recent
  subjects, oldest first; none after the waiting time, counted from when the message was written and
  not from when the queue got to it; the same background for every run of a thread; everyone's
  subjects, not one still waiting and not one that expired; a reply to an old answer bringing its subject whatever its
  age, once; a reply to a question that expired bringing what had been said, marked as left
  unanswered; a counterparty named only in the earlier question listed for the follow-up. **With
  the real DeepSeek**, fifteen messages against a copy of the demonstration ledger on 2 December
  2026. After "quanto gastei com ifood em novembro?": "e em outubro?" was answered about iFood in
  October, "e com uber?" about Uber in the same months, "e o segundo maior?" after "qual foi meu
  maior gasto de novembro?" with the second largest, and "e em setembro?" sent as a reply to the
  first answer, five subjects later, about iFood in September. After "paguei 45 no almoço no
  Sabor Mineiro, pix": "foi 54, não 45" and then "e foi no débito" changed that entry, with no
  number given. A question and a new expense sent in between were handled by themselves. A dinner
  whose question expired was recorded when "na Pizzaria Bella Napoli" came as a reply to it, with
  the amount and the method of the first message; and "apaga esse" right after was taken to mean
  that dinner.
- **Long documents:** a list of 400 lines recorded whole (before, 150 of them were, and
  nothing was said); entries of three lines that fall between two parts; order and line breaks;
  pages past the limits and scanned ones named; a stop in the middle of a part and missing
  credits, without a line repeated or lost; lines the model ignores, a model that stops
  answering and one that does a line at a time; equal lines, and one the ledger already had; a
  line that needs the person's answer. All with a scripted model: how well the real one reads
  real ones has not been tried.
- **Tables in CSV:** the three separators, quotes that hold them or a line break or are never closed, both ways to write
  amounts and days, several tables in one file; 400 rows, a stop in the middle, two
  lists that overlap, equal rows. With a scripted model and invented files.
- **Reading an extrato** (`test_reading.py`, over HTTP): every format, and what is none; which conta; signs and columns both ways around; an amount and a day that are not in the lines; a sum that is wrong once, and twice; no balances; what was not read; what is left out; 1,500 lines with a stop.
  In Chromium (`test_browser_reading.py`): each state on a phone and a computer, light and dark. The files are invented: no real bank's has been tried.
- **The conferência:** two equal movimentos and one lançamento, and the other way round; what must never be linked; a conta nobody said; what is told, corrected and excluded while it is
  open; every answer of the model that cannot be; what is told while it thinks; the same days in two extratos; no credits, no answer; a stop at any statement; each kind of question with each of its answers, by tap and in words; two people at once; three days of silence; undoing it, with each thing that can have changed since, a second one that has the same, and a stop at any statement; the ways banks write an OFX and the number of a conta in it. The files are invented: no real one of the casa's has been tried.
- **The bank's fatura** (`test_faturas.py`, `test_fatura_files.py`, `test_cardwords.py`): what was told on another side of the closing day; open and then closed; the payment on both sides, in any order, a day or two off, in two parts, without its fatura; each card and who uses it; estornos; tables with either sign; undoing it. The faturas are invented.
- **XML and JSON:** an invented nota of 80 items and a JSON of 200 purchases, on one line and indented; five ways to write the letters, against what the XML declares; lists within
  lists, names that come twice, empty values; codes left out, and names, days and numbers that look like them kept; damaged ones, entities that grow or point outside, and files of
  25 MB with millions of values. With a scripted model: no real nota has been tried.
- **Spreadsheets:** one table as LibreOffice saved it in the three formats, with the same rows from each; written by hand: 20 formats of
  number and day, formulas without a result, merged cells and headings, a cell in the last row and column, repeated rows, hidden sheets, the limits
  across sheets, a stop in the middle, passwords, damaged files and one that unpacks into 400 MB. Tried by hand: files with a password from
  LibreOffice, and one of 4 MB with 500 million empty rows, stopped after 60 s. None from Excel, Google Sheets or a bank has been tried.
- **Asking before recording:** a run that only asks ends at the question, with one call to the
  model, the question as the only message and nothing in the ledger; the turns a model would have
  taken after it (a record on a guess, a remark about the question) are never requested;
  `record_transaction` is refused in a run that began by asking about something not recorded, and
  allowed after a question about an entry already made; the answer, typed or tapped, is worked
  with the first message still in its context, and the entry is recorded then; a question asked
  after recording, after a lookup that found something, or next to a receipt does not end the
  run, and its reply is sent; a thread that expires with nothing recorded says so.
- **The voice and "working":** every fixed message is free of slang, exclamation marks, other
  emojis and system wording, and the main ones are in the first person. The conversa is told that
  nheww works as soon as work on a message begins, for the person who wrote, and that it stopped
  before anything is written, also for a tapped option and when the run fails; a conversa that
  refuses this does not disturb the run.
- **Migrations:** an empty database gets every one in order; an earlier version gets only what it
  is missing and keeps its data; the copy holds the database as it was before the first one, and
  a start with nothing to do makes none; an upgrade that fails in its second migration (on a
  constraint, a broken reference, a `COMMIT`, an unfinished statement) leaves the data and the
  version as they were, tried twice, with one copy; no upgrade without a copy; a table that
  others point at rebuilt; a newer database, and those from before the series began anew, refused and
  unchanged, also by the real program, each with its own advice; an invented ledger of version 1 upgraded, and every figure, list,
  cota, fixo, pending entry and history over HTTP as version 1 answered it, also from a copy put back with `nheww restore`; `nheww backup` from a second
  process while another has the database open writes a copy that opens at the same version.
- **Several people at once:** one person is answered while another's run is still going; one
  person's messages are worked one at a time and in the order sent; five people sending four
  messages each, every run seeing only its own thread; the same purchase reported by two people
  at the same moment is saved once; a failing event does not stop the ones behind it. Each of
  these tests was checked to fail when the lock it depends on is taken out. Timing faults do not
  show in one run, so those test files were also run 150 times in a row in December 2026: the
  first such repetition found the freeze described in section 2, and after the fix all 150
  passed.
- **Credits:** the hold, the single notice (also when two people's runs meet it together),
  acknowledgements during it, retries that tell nobody again (also with nothing queued), a
  restart that remembers it, the resume in order; a run that began before the hold does not end
  it; a run cut short after a save is not repeated; a held event continues from the stage it
  reached; HTTP 402 on each of the four kinds of call raises `OutOfCredits`, and HTTP 400 does
  not.
- **Credits running low:** the warning and its notifications, once through restarts and too small a
  top-up, and again after enough was added; two currencies; credits that run out first, or while the balance is
  read; how often it is read; an answer given while the provider hangs; failures and eleven unexpected
  answers; no key, no reading; neither key nor balance in the logs, also of the real program.
- **Nothing unasked:** through the start of a day, a week and a month, hour by hour, nothing is
  sent and the model is not called. Asked for a chart, the model has no tool for one, an
  attempt is refused, and the answer goes out as text.
- **Old settings:** the program starts with a settings file that still has those of the reports,
  whatever their values.
- The real program as a separate process against a stand-in DeepSeek server: a message that was
  already queued worked to its end, a question whose time ran out given up by the scheduler, a
  clean stop on SIGTERM, a refusal to start without a DeepSeek key, and no key in the logs.
- **Dev mode:** the real program started with no key, next to a database that the settings name and
  that is left byte for byte as it was, and on a dev database of another day,
  without a copy, with the settings of a server; listening anywhere else refused; the clearing, which takes the dev database and
  nothing next to it. Its cookie and the `Secure` one were tried by hand at `http://localhost` in
  December 2026: Chromium 159, Chrome and Firefox keep both, and WebKitGTK 2.54, which has Safari's
  engine, drops the `Secure` one and keeps the one of dev mode.
- The production compose file brought up locally (before this redesign): hardening flags in
  effect, healthy, backup taken, graceful stop.
- **SQLite in production and with the real model**, on 2 December 2026. The production
  stack, started on an empty volume, created the database and took its first
  backup; the demonstration ledger (7,328 entries, ten expenses on each of 730
  days) was then loaded. Against a copy of that ledger, the real DeepSeek
  answered eight questions (iFood in November, this month so far, Uber and 99 in 2025,
  October against November by category, the weekday with the most iFood orders, last month's
  largest expense, yesterday, and an expense to record) with 15 queries, every one of them
  accepted by SQLite and in its dialect (`today()`, `date(today(), 'start of month')`,
  `strftime`, `FILTER`); two answers recomputed from the tables matched to the cent.
- **The real DeepSeek API with threads and the parallel queue**, in two sessions on 2 December
  2026, each person then in a chat of their own: an expense recorded and its payment method
  asked; an unrelated income sent while that question was open, which the router (by the model)
  flagged as new; "foi no débito", which it flagged as the continuation of the expense's thread,
  and the entry was updated; "quanto gastamos este mês?" answered from the ledger. Two people
  writing at the same moment: the question was answered after 2.5 s while the other person's
  expense took 4.6 s, each in its own thread. A reply to the pending question, taken as its
  continuation without asking the model. Two messages from one person at once, worked one after
  the other. A reply to the notice about the other person's entry: a new thread, in which the
  model added the note to the right entry. A question left unanswered, given up when its time ran
  out.
- **The real DeepSeek API with counterparties**, in a third
  session the same day, one person, nine messages. "paguei 150 pra Ronalda, a diarista, no
  pix" and "pedi um jantar no iFood, 62,90 no crédito" created the two counterparties and the
  categories Diarista and Restaurantes. After that, with only the name given: "paguei 160
  pra ronalda no pix" and "transferi 170 pra RONALDA, pix" were filed as Diarista under the
  one counterparty "Ronalda", and "ifood 38,50 no crédito" as Restaurantes under "iFood",
  none with a question about the category. "comprei remédio pelo iFood, 45 no pix" went to
  Saúde, still with iFood as its counterparty: the message won over the history. An expense
  that named nobody got no counterparty (the counterparty was optional in that session).
  "quanto já pagamos pra Ronalda?" was answered from
  the ledger (R$ 480,00 in three payments). One thing to know: the second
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
  tool calls against the real API, and the serious tone over four live runs.

Not verified:

- **The one conversa with real people.** The examples, on the real model, have two people in one chat, replies
  that bring the other's subject and exclusions that are only offered (28 December 2026: 130 of 132 held, each run once). Invented
  messages are shorter and clearer than what a casa writes.
- **How many questions real use produces.** Asking before recording was checked on an empty
  ledger, where it is at its worst: four of the first eight entries needed a question. How
  quickly that falls as the ledger fills, and whether people answer or let the thread expire
  (which now means the entry is not recorded), is unknown. `questions` and `threads.status`
  record both.
- **The voice over many conversations.** Four runs of one scenario show the register asked
  for. They do not show whether the remarks stay true and short over months, or whether the
  varied wording ever drops a fact; the entry shown under the reply covers the facts of an
  entry, nothing else.
- **How well the history of a counterparty serves over time.** One session with two
  counterparties shows that the model reuses the name and follows a consistent history. It
  does not show what happens with dozens of them, with two names for the same place ("Mercado
  Livre" and "ML"), with a split history, or with names read from real receipts, which are
  often a legal name nobody uses.
- **Many people at once.** The tests go up to five people, the live check to two. Nothing was
  measured about how DeepSeek answers a larger number of calls made together.
- **A real HTTP 402.** The hold is tested against fakes that answer 402 the way DeepSeek
  documents it. The account has not actually run dry.
- **A real balance.** Its answer is checked against DeepSeek's documentation, which shows one currency and does
  not say which one pays when there are two.
- **How well the first step decides on real conversas.** On 105 invented messages, three times each,
  it took no payment for talk but "achei 50 reais na rua kkk", and let 8 kinds of talk through to a
  run, which can still stay out. That was in December 2026, with messages of one or two lines.
  Wrong decisions are the risk to watch: `inbox.route` and `inbox.routed_by` record each one
  (`quiet` by `model` or by `run`).
- **How well the prompt holds up in real use.** A handful of messages show that it works, not
  how well: ambiguous messages, corrections of older entries without their number, real
  receipts and photos of paper ones. Expect to adjust `prompts.py` after the first real
  conversations, and to add an example for each thing that goes wrong.
- **DeepSeek speech-to-text.** It was tried only a few times: it answers in some 1.3 s, writes amounts in words
  and mishears nheww's name. What it answers to an audio without speech is not documented: an empty text is taken as
  nothing understandable, and words it made up would be taken as said.
- **The microphone of a real phone.** The browser tests simulate it, one of them through Chromium's own
  audio. The permission, calls, the lock and headsets were not tried.
- **How well it hears Brazilian Portuguese.** No published measurement
  was found. The only independent test found covers Mandarin and English (1.9% character
  error rate and 6.4% word error rate on 50 FLEURS clips, November 2026) and reports that very
  quiet recordings lose words. For comparison, a Brazilian Portuguese benchmark that does not
  include DeepSeek puts Whisper large-v3-turbo at 6.7% word error rate. Try a dozen of your
  own; what was heard is the text of each message.
- A deploy to the real server, with a certificate of Let's Encrypt. Everything else about
  deploying was tried on stand-ins with Debian 13 and Ubuntu 24.04.
- The app in Safari itself, on a real phone, and with a real screen reader. Of pictures and documents:
  the camera apps, a refused camera, HEIC from real phones, and the share sheet for a PDF.
- **How well DeepSeek reads real paper receipts**, and long ones cut into pieces.
- **Notifications through a real push service.** The encryption gives the example of RFC 8291 byte for
  byte, and the tests decrypt with a second implementation, but no notification has gone through
  Apple, Google or Mozilla. In the browser tests, the browser's own part (permission, address, and the
  list on the screen) is faked.

## 8. Known limits and next steps

- An audio that is being recorded is lost if the phone ends the app.
- Without `make backup-setup` the only copies are on the server's own disk, without the files people
  sent, and nothing in the app says so.
- A copy on Google Drive needs the recovery key of its time. nheww cannot check that somebody still has it.
- If one of several files in a message cannot be read, nothing of that message is recorded, and the
  answer says which one it was.
- A message with files holds the ones written after it on the same device until it has gone.
- A picture sent twice stays while either message has it: when the entry read from the first is
  erased, the one that was only questioned keeps its picture and what was read of it.
- Deleting a message leaves what nheww wrote about it: its answers in the conversa and its notes. The copies
  made before have the message until they go.
- A lançamento is counted as coming from a message if it was recorded while nheww worked on it. Two
  messages of one subject worked on together would both say so when they are deleted.
- A merge or a removal of a category cannot be undone. Only the daily copy still has it as it was.
- A payment that the first step takes for talk is missed, and nothing shows it. Saying it again
  with "@nheww" always works.
- An upgrade goes one way: there are no migrations back to an earlier version, only the copy
  taken before it.
- People are served at the same time, but one person's messages are worked one after the
  other: a second message waits for the first one's answer. In the live check a message took
  1.3 to 4.7 seconds with a local database; a receipt photo adds one more model call to that.
- An entry that needs a question before it can be recorded (who was paid, what it was for)
  is in no total until the question is answered, and people are reminded of it once. There is no
  list of what is pending: "o que está pendente, nheww?" shows ten at most.
- When a browser changes a device's push address by itself, notifications stop until the app is next
  opened there. Not all browsers tell of the change, so opening the app is what puts it right.
- A phone that loses its connection with the conversa on the screen counts as showing it for up to 45
  seconds, and is not told of what happens in them.
- A pending entry given up by mistake is told again; it cannot be brought back.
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
- A reply always follows the message it answers. Someone who answers a question by replying to some
  other message opens a new thread, and an entry that was pending goes on waiting unless they name it.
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
- The first step can be wrong about the thread, too. A message taken for a continuation is handled inside that thread; a
  message taken for a new subject leaves its question unanswered.
- During a credit hold the database is polled every minute.
- Two equal purchases in parcelas of the same shop, amount and month, of a fatura that is read in the conversa and not compared, are told apart only
  by the parcela: a line joins the older one that lacks it.
- A parcela that the shop charges with other cents than the program's division joins its purchase all the
  same; the amount of the line is the one kept.
- A scanned page with a whole layer of text that was recognised badly is read from that text, mistakes included. One with a
  picture on less than half of it, such as a small receipt in the middle of a page, and a footer, is not drawn.
- The text of a PDF comes in the order the file stores it. An extrato laid out in columns may
  give its dates, shops and amounts far apart, and then the model has to match them.
- One message answers one question of a conferência. "A Ronalda foi a faxina, e a Carla devolveu o jantar" settles the first, says "Falta 1 pergunta", and the other goes on waiting.
- Two lançamentos of one amount on the same day, one of them on no extrato, may still be taken for each other: the names count only when the day differs.
- The hour of a CSV that a bank fills with anything but midnight or noon, in a file of one or two rows, is taken for a real one.
- A photo of an extrato that is longer than one picture can show is several extratos. A picture has no masked text: the model sees what is on it.
- The words of the bank that tell a fatura, an investment or a yield (`bankwords.py`) come from what is published of each bank. One that is worded otherwise is left to the model, which was tried with invented extratos only.
- No extrato was found with a tax on a yield on a line of its own, so its wording (`bankwords.taxed`) is a guess. Many banks give what a conta yielded only as a total, outside the movimentos, and that is not read as one.
- Money told for a meta is found only when the bank's words say that it was invested or went to one of the casa. A Pix to a broker is not recognised, and is asked about.
- A code of an XML or a JSON that looks like a word, or is shorter than 24 characters, is read with the rest: it costs a little and loses nothing.
- In an XLS, a formula that was saved without its result and without the mark for it is read as zero or as empty. So is one whose result is a text
  or an error, when LibreOffice saved the XLS: it writes a zero there itself.
- One line of a long document makes one entry. A second purchase printed on the same line is refused.
- While a long document is worked through, the same person's next messages wait.
- A fixo is monthly. What is paid every week, every two months or once a year is not one.
- A previsto whose message names neither the counterparty nor the name of the fixo, and has another amount, is not
  recognised: it is recorded, and the previsto goes on waiting until somebody says "Não teve este mês".
- An estorno does not follow its purchase: when that one gets another category, the estorno has to be
  corrected too.
- One currency per household. Told an amount in another, nheww asks for it in reais and keeps the
  original in the notes.
- Conversation history with nheww is kept indefinitely; there is no retention setting yet.
- No export command yet; `make prod-sql`, or opening a backup copy, is the way
  to get data out.
- One machine. The database is a file on nheww's server: nheww cannot run on two
  machines at once. What was written since the last night is only on the server's disk.
