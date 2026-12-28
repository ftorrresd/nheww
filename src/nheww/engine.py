"""The engine: what a person sends goes in; ledger changes and chat messages come out.

Every event takes the same path, and the order is fixed by the program:

    gate -> queue -> router -> one agent run on one thread -> reply -> the other users are told

- The gate (gate.py) decides who is listened to, and is the only place where something is
  destroyed. What it handles (login, the access key, a typed "sim") never gets past it.
- The queue (the inbox table) holds everything that was admitted, in arrival order. Each person
  has their own line in it: one person's events are worked one at a time, oldest first, while
  different people are served at the same time. It survives a restart.
- The router (router.py) flags each message as a new thread or as the continuation of one.
- A run sees one thread and nothing else. When it ends the thread is cleared, unless nheww now
  waits for the person (a question, an authorization): then it stays open for a few minutes.
- While a person's event is being worked on, their chat shows "digitando…"; it ends before
  the answer is sent.
- The first message nheww sends in a person's thread says that the thread was opened, and the
  last one that it is closed. A thread nobody came back to is closed by a message of its own.
- When the model has no credits every line stops where it is, every user is told once, and one
  event is tried again from time to time until the model answers.

The engine knows nothing about Telegram. It talks to a `Transport` (Telegram in production, a
fake in tests) and keeps all state in the database.
"""

from __future__ import annotations

import asyncio
import contextlib
import html
import logging
import re
from collections.abc import AsyncIterator, Awaitable, Callable, Collection, Mapping, Sequence
from datetime import UTC, datetime, timedelta
from typing import Any, Protocol

from .agent import run_agent
from .config import Settings
from .documents import (
    CARDS,
    INSTRUCTIONS,
    Document,
    Line,
    fits_one_run,
    lines_of,
    next_part,
    part_context,
    reading_in_parts,
    report,
)
from .gate import Gate
from .llm import LLM, OutOfCredits
from .models import Change, Inbound, OutFile, OutQuestion, Sender, User
from .perception import PerceptionError, Reading, perceive
from .prompts import SYSTEM_PROMPT, build_context, said_by_people
from .router import Router
from .store import Store
from .text import entry_card, split_message, to_telegram_html, with_cards
from .tools import RunState, Toolbox, entry_change

log = logging.getLogger(__name__)

# Fixed messages are in the voice the prompt asks of the model: an assistant speaking in the
# first person, serious and courteous, without slang or exclamation marks, and with no emoji
# other than the three status marks: ✅ done, ⚠️ needs attention, ❌ failed.
MSG_ERROR = (
    "❌ Tive um problema e não consegui concluir a solicitação. "
    "Envie a mensagem novamente em alguns instantes, por favor."
)
MSG_LIMIT = "⚠️ Chegamos ao limite diário de mensagens. Volto a atender amanhã."
MSG_EMPTY = (
    "❌ Não consegui concluir a solicitação. Reformule a mensagem e envie novamente, por favor."
)
MSG_NO_CREDITS = (
    "⚠️ Os créditos do modelo de linguagem acabaram e precisei suspender o atendimento. "
    "Guardo na fila as mensagens enviadas e respondo a cada uma, em ordem, quando os créditos "
    "forem repostos."
)
MSG_HELD = (
    "⚠️ O atendimento está suspenso por falta de créditos. Guardei a sua mensagem e respondo "
    "quando os créditos forem repostos."
)
MSG_CREDITS_BACK = "✅ Os créditos foram repostos. Estou de volta ao atendimento."
MSG_DOCUMENT_READ = "✅ Terminei de ler o PDF."
MSG_CUT_SHORT = "⚠️ Os créditos acabaram antes que eu concluísse esta solicitação."

# Telegram's own typing indicator ("digitando…" under the bot's name, the Bot API's
# sendChatAction) lasts five seconds after each signal: while a person's message is being
# worked on, the signal is sent again a little before that. No message is written for it.
TYPING_EVERY = 4.0
TYPING_GRACE = 2.0  # seconds a signal still on its way may hold up the answer

# How much of an earlier conversation is shown as background to a possible follow-up: its last
# messages. A subject is usually two (the question and the answer).
EARLIER_MESSAGES = 8

# How often in a row the model may leave a part of a long document as it found it, or fail on
# it, before the program goes on without it.
PART_ATTEMPTS = 2


# What a person is told about a thread itself. To people a thread is an "assunto", known by its
# number (no "#": that is how entries of the ledger are written), and they hear of it only when
# it matters to them: when nheww is waiting for them, and when a subject it had waited on is
# resolved. A subject settled in one message carries no line at all. The line is the last one
# of the last message nheww sends at that moment, in italics.
def thread_waiting(thread_id: int, until: str) -> str:
    """`until`: the household's clock, "21:40"."""
    return f"Assunto {thread_id}: aguardo sua resposta até {until}."


def thread_resolved(thread_id: int) -> str:
    return f"Assunto {thread_id} resolvido."


def thread_expired(thread_id: int, until: str, authorization: bool, recorded: bool = True) -> str:
    """The one notice that is a message of its own: nobody came back, so there is no last
    message to put it in. `until` is the time the waiting line gave. `recorded`: was any entry
    made in the thread? A question asked before recording (who was paid, which category)
    leaves nothing behind when it expires, and the person has to know that."""
    if authorization:
        reason = f"não recebi a autorização até {until} e cancelei a operação."
    elif recorded:
        reason = f"não recebi resposta até {until}. O que já registrei permanece."
    else:
        reason = (
            f"não recebi resposta até {until} e nenhum lançamento foi registrado. "
            "Quando puder, envie a mensagem novamente."
        )
    return f"⚠️ Assunto {thread_id}: {reason}"


def framed(text: str, thread_id: int, *, until: str | None = None, resolved: bool = False) -> str:
    """A message of a thread as its person reads it (Telegram HTML). When nheww now waits for
    them, a last line says until when; when the message ends a subject nheww had waited on,
    a last line says that it is resolved."""
    if until is not None:
        line = thread_waiting(thread_id, until)
    elif resolved:
        line = thread_resolved(thread_id)
    else:
        return text
    return f"{text}\n\n<i>{line}</i>"


_FRAME = re.compile(r"\s*Assunto \d+(?:: aguardo sua resposta até \d{1,2}:\d{2}| resolvido)\.\Z")


def unframed(quoted: str | None) -> str | None:
    """A quoted message of nheww's without the line about its thread: what was said."""
    return (_FRAME.sub("", quoted.strip()).strip() or None) if quoted else None


CREDITS = "credits"  # the jobs row that remembers a hold across restarts: "out" or "ok"
# What the model is asked while the queue is held and empty, only to learn whether it answers.
PROBE = 'Answer with the JSON object {"ok": true} and nothing else.'

Buttons = list[tuple[str, str]]  # (label, callback data)


class Transport(Protocol):
    """How the engine reaches a chat. Message ids are the chat's own (Telegram's)."""

    async def send_text(
        self,
        chat_id: int,
        text: str,
        *,
        reply_to: int | None = None,
        buttons: Buttons | None = None,
    ) -> int: ...

    async def send_file(self, chat_id: int, kind: str, file_id: str, caption: str) -> int: ...

    async def edit_text(self, chat_id: int, message_id: int, text: str) -> None: ...

    async def clear_buttons(self, chat_id: int, message_id: int) -> None: ...

    async def delete_message(self, chat_id: int, message_id: int) -> None: ...

    async def typing(self, chat_id: int) -> None: ...

    async def download(self, file_id: str) -> bytes: ...


class _Pulse:
    """The typing signal of one chat: the task that repeats it, and what stops it."""

    def __init__(self) -> None:
        self.stop = asyncio.Event()
        self.task: asyncio.Task = None  # type: ignore[assignment] - set right after creation
        self.users = 0  # blocks of work using it now


class _CutShort(OutOfCredits):
    """Credits ended after the run had saved something: the event is finished, not run again."""


def _with_changes(message: str, changes: Sequence[Change]) -> str:
    if not changes:
        return message
    done = "\n".join(f"• {html.escape(change.line)}" for change in changes)
    return f"{message}\n\nAções já concluídas:\n{done}"


def told(name: str, changes: Sequence[Change]) -> str:
    """What the other users read about what `name` did: the name, then one "✅" line per
    change, in order. A change to an entry is told as what was done and the entry's
    description, with the entry's card right under it, as it was left: the same lines the
    person who did it was shown. An entry changed more than once is told once, as what was
    first done to it ("registrado", for one recorded and then corrected).

        <b>Ana</b>
        ✅ Lançamento registrado: Almoço no Sabor Mineiro
        • Pago a: <b>Sabor Mineiro</b>
        ...
        • Lançamento: <b>#1</b>

    A card is set apart from what follows and from a card before it by an empty line.
    """
    items: list[tuple[str, dict[str, Any] | None]] = []  # (the line or what was done, the entry)
    where: dict[int, int] = {}  # entry number -> its place in `items`
    for change in changes:
        if change.entry is None:
            items.append((change.line, None))
        elif change.entry["id"] in where:
            place = where[change.entry["id"]]
            items[place] = (items[place][0], change.entry)
        else:
            where[change.entry["id"]] = len(items)
            items.append((change.done, change.entry))
    out = f"<b>{html.escape(name)}</b>"
    carded = False
    for position, (said, entry) in enumerate(items):
        if entry is None:
            block = f"✅ {html.escape(said)}"
        else:
            what = html.escape(entry.get("description") or "")
            head = f"✅ Lançamento {said}: {what}" if what else f"✅ Lançamento {said}"
            block = f"{head}\n{entry_card(entry)}"
        out += ("\n\n" if position and (carded or entry is not None) else "\n") + block
        carded = entry is not None
    return out


# Nothing is written to the ledger without the person being shown it: every entry a run
# recorded, changed or restored goes into the reply as its card (text.entry_card), whatever the
# model wrote. When the model wrote nothing at all, one of these lines stands above the cards.
_SAVED = {
    "registrado": "✅ Registrei o lançamento.",
    "atualizado": "✅ Atualizei o lançamento.",
    "restaurado": "✅ Restaurei o lançamento.",
}
_SAVED_SEVERAL = "✅ Salvei os lançamentos."


def _saved(entries: Sequence[Mapping[str, Any]]) -> str:
    return _SAVED[entries[0]["done"]] if len(entries) == 1 else _SAVED_SEVERAL


class Engine:
    def __init__(self, settings: Settings, store: Store, llm: LLM, transport: Transport) -> None:
        self.settings = settings
        self.store = store
        self.llm = llm
        self.transport = transport
        self.gate = Gate(settings, store, transport, self.announce, self._tell)
        self.router = Router(store, llm)
        # Taking an event in (the gate's decision, then its place in the queue) is done for one
        # event at a time, so the queue keeps the order in which events arrived.
        self._intake = asyncio.Lock()
        # One lock per person: a person's events are worked one at a time, in order, while
        # other people's are worked at the same moment.
        self._lines: dict[int, asyncio.Lock] = {}
        self._credits = asyncio.Lock()  # the hold begins and ends once, whoever notices first
        self._background: set[asyncio.Task] = set()  # lines restarted when a hold ends
        self._pulses: dict[int, _Pulse] = {}  # the typing signal of each chat being worked on
        # Called when a thread starts waiting or the queue is held, so the scheduler can
        # recompute when it has to look again.
        self.on_wait: Callable[[], None] = lambda: None
        self._held: bool | None = None  # None = not read from the database yet

    # --- entry points ----------------------------------------------------------------------------

    async def start(self) -> None:
        """Pick up where the last run stopped: whatever is still in the queue. Never raises."""
        await self.drain()

    async def handle(self, ev: Inbound) -> None:
        """Take in one message or button tap, and work that person's line. Never raises."""
        try:
            async with self._intake:
                user = await self.gate.admit(ev)
                if user is None:
                    return
                queued = await self.store.enqueue(user.id, ev.chat_id, ev.message_id, ev.payload())
            if queued is None:
                log.info("ignoring redelivered message %s", ev.message_id)
                return
            if await self.held():
                await self._say(ev.chat_id, MSG_HELD, ev.message_id)
                return
        except Exception:
            log.exception("could not take in an inbound event")
            await self._say(ev.chat_id, MSG_ERROR, ev.message_id)
            return
        await self._work_line(user.id)
        await self._settled()

    async def drain(self) -> None:
        """Work everything that is queued: people at the same time, each person's events one
        after the other. While the queue is held this is an attempt: the oldest event is tried
        alone, and the rest follows only if the model answered. Never raises."""
        try:
            if await self.held():
                oldest = await self.store.next_queued()
                if oldest is None:
                    return
                await self._work_line(oldest["user_id"], attempt=True)
                if await self.held():
                    return
        except Exception:
            log.exception("the queue stopped on an unexpected error")
            return
        await self._work_lines()
        await self._settled()

    async def retry(self) -> None:
        """While the queue is held, find out whether the model answers again. Never raises.

        With events waiting, working on the oldest one is the test. With none (the credits
        ended in a run that had already saved something, so its event is finished), nothing
        would ever call the model, so it is asked something tiny instead: without that, nobody
        would learn that the credits are back."""
        if not await self.held():
            return
        if await self.store.queued_count():
            await self.drain()
            return
        try:
            await self.llm.classify(PROBE, "ping")
            await self._release()
        except OutOfCredits:
            pass
        except Exception as exc:
            log.warning("could not find out whether the model answers again: %s", exc)
        await self._settled()

    async def sweep(self) -> None:
        """Forget the threads nobody came back to in time. Their buttons go away, and each
        person is told which thread was closed and why."""
        for gone in await self.store.expire_threads(datetime.now(UTC)):
            for message_id in gone["buttons"]:
                await self._quiet(self.transport.clear_buttons(gone["chat_id"], message_id))
            text = thread_expired(
                gone["thread_id"],
                self._clock(gone["until"]),
                gone["authorization"],
                recorded=bool(await self.store.thread_transactions(gone["thread_id"])),
            )
            await self._say(
                gone["chat_id"], text, gone["tg_message_id"], gone["thread_id"], kind="notice"
            )

    async def held(self) -> bool:
        """Is the queue stopped because the model has no credits?"""
        if self._held is None:
            self._held = await self.store.job_key(CREDITS) == "out"
        return self._held

    async def announce(self, user: User, changes: Sequence[Change]) -> None:
        """Tell every other user what `user` just did: a line per change, and each entry as
        its card (see `told`). Never raises."""
        if not changes:
            return
        try:
            text = told(user.name or "", changes)
            for other in await self.store.active_users():
                if other.id != user.id:
                    await self._say(other.chat_id, text, None)
        except Exception:
            log.exception("could not tell the other users about a change")

    # --- the queue -------------------------------------------------------------------------------

    async def _work_lines(self) -> None:
        """Work every person's line, all at the same time. Never raises."""
        try:
            people = await self.store.queued_users()
        except Exception:
            log.exception("could not read who is waiting in the queue")
            return
        await asyncio.gather(*(self._work_line(user_id) for user_id in people))

    async def _work_line(self, user_id: int, *, attempt: bool = False) -> None:
        """Work one person's events, oldest first, until none is left or the model has no
        credits. While the queue is held nothing is started, unless this is the `attempt` that
        finds out whether the model answers again. Never raises."""
        async with self._lines.setdefault(user_id, asyncio.Lock()):
            try:
                while not await self.held() or attempt:
                    job = await self.store.next_queued(user_id)
                    if job is None or not await self._work(job):
                        return
            except Exception:
                log.exception("the line of user %s stopped on an unexpected error", user_id)

    async def _settled(self) -> None:
        """Wait for the lines that were restarted in the background when a hold ended."""
        while self._background:
            tasks = list(self._background)
            await asyncio.gather(*tasks, return_exceptions=True)
            # Taken out here, not left to the tasks' done callbacks: waiting for tasks that
            # are already done does not give the event loop a turn, so those callbacks would
            # never run and this loop would never end.
            self._background.difference_update(tasks)

    async def _work(self, job: dict) -> bool:
        """Work on one queued event. False when the queue has to stop here (no credits)."""
        try:
            await self._process(job)
        except _CutShort:
            await self.store.finish_queued(job["id"])
            await self._hold()
            return False
        except OutOfCredits:
            await self._hold()  # the event stays queued, with whatever stage it reached
            return False
        except PerceptionError as exc:
            await self._fail(job, str(exc))  # an attachment that cannot be read: say why
            return True
        except Exception:
            log.exception("could not process queued event %s", job["id"])
            await self._fail(job, MSG_ERROR)
            return True
        await self.store.finish_queued(job["id"])
        return True

    async def _fail(self, job: dict, message: str) -> None:
        await self.store.finish_queued(job["id"], "failed")
        if job["thread_id"] is None:
            await self._say(job["chat_id"], message, job["tg_message_id"])
        else:
            await self._tell(
                job["thread_id"], job["chat_id"], message, reply_to=job["tg_message_id"], last=True
            )

    async def _hold(self) -> None:
        """The model has no credits: every line stops where it is and everyone is told, once,
        however many runs met the missing credits at the same moment."""
        async with self._credits:
            already = await self.held()
            self._held = True
            if not already:
                await self.store.set_job_key(CREDITS, "out")
                log.warning("the model is out of credits: the queue is held")
        self.on_wait()
        if not already:
            await self._tell_everyone(MSG_NO_CREDITS)

    async def _release(self) -> None:
        """The model answered again: the hold is over, everyone is told, and every line is
        started again (in the background: the caller may be one of those lines)."""
        async with self._credits:
            if not await self.held():
                return
            self._held = False
            await self.store.set_job_key(CREDITS, "ok")
            log.info("the model answers again: the queue is released")
        await self._tell_everyone(MSG_CREDITS_BACK)
        task = asyncio.create_task(self._work_lines())
        self._background.add(task)
        task.add_done_callback(self._background.discard)

    async def _tell_everyone(self, text: str) -> None:
        for user in await self.store.active_users():
            await self._say(user.chat_id, text, None)

    # --- one event -------------------------------------------------------------------------------

    async def _process(self, job: dict) -> None:
        """Route, read and answer one event.

        Each stage leaves its mark on the queue row (thread, then message), so an event
        stopped by missing credits continues from where it was instead of starting over.
        """
        user = await self.store.user_by_id(job["user_id"])
        if user is None or not user.active:
            return
        ev = Inbound.from_queue(job, Sender(user.telegram_id, user.name or "", user.username))
        if ev.button is not None:
            await self._button(job, ev, user)
            return

        spent = (0, 0)
        hints: list[str] = []
        async with self._working(ev.chat_id):
            if job["thread_id"] is None:
                # Routed as of when the message arrived, however long it waited in the queue.
                route = await self.router.route(user, ev, job["received_at"])
                thread_id = route.thread_id
                if thread_id is None:
                    thread_id = await self.store.create_thread(user.id, ev.chat_id)
                else:
                    await self.store.resume_thread(thread_id)
                await self.store.set_route(job["id"], thread_id, route.flag, route.by)
                job.update(thread_id=thread_id, route=route.flag, routed_by=route.by)
                spent = (route.prompt_tokens, route.completion_tokens)
                log.info("event %s: %s thread %s (%s)", job["id"], route.flag, thread_id, route.by)
            if job["message_id"] is None:
                hints = await self._read(job, ev, user)
        await self._read_in_parts(job, ev, user, hints)
        return await self._run(
            job["thread_id"],
            user,
            reply_to=ev.message_id,
            hints=hints,
            at=ev.sent_at,
            spent=spent,
            message_id=job["message_id"],
        )

    async def _read(self, job: dict, ev: Inbound, user: User) -> list[str]:
        """Read the attachments and put the message in its thread; returns notices for the run.

        Attachments are read before anything is stored: if one cannot be read, the person is
        told why and can simply send it again.
        """
        thread_id = job["thread_id"]
        names = [u.name for u in await self.store.active_users() if u.name]
        readings: list[Reading] = []
        seen_before: list[list[int] | None] = []
        for attachment in ev.attachments:
            data = await self.transport.download(attachment.file_id)
            readings.append(await perceive(self.llm, data, attachment, names))
            seen_before.append(await self.store.transactions_for_file(attachment.file_unique_id))

        text = ev.text.strip()
        if ev.unsupported:  # a note for the model, so it can tell the person
            also = ", ".join(ev.unsupported)
            text = f"{text}\n[also sent, but nheww cannot read it: {also}]".strip()
        message_id = await self.store.add_message(
            thread_id=thread_id,
            chat_id=ev.chat_id,
            direction="in",
            kind="media" if ev.attachments else "text",
            tg_message_id=ev.message_id,
            user_id=user.id,
            text=text or None,
            # A reply inside an open thread quotes what the model already sees. A reply to
            # anything else (a closed thread, a notice about someone's entry) carries it along,
            # without the lines about the thread that the quoted message may have had.
            quoted=unframed(ev.quoted) if job["routed_by"] != "reply" else None,
        )
        hints: list[str] = []
        for attachment, reading, previous in zip(
            ev.attachments, readings, seen_before, strict=True
        ):
            attachment_id = await self.store.add_attachment(
                message_id,
                attachment.kind,
                attachment.file_id,
                attachment.file_unique_id,
                reading.text,
            )
            if (pdf := reading.pdf) is not None:
                lines = lines_of(pdf.texts)
                await self.store.add_document(
                    attachment_id,
                    pdf.total,
                    pdf.beyond,
                    pdf.blank,
                    [] if fits_one_run(lines) else lines,
                )
            if previous is not None:
                more = f" and {len(previous) - 30} more" if len(previous) > 30 else ""
                made = (
                    "Entries already made from it: "
                    + ", ".join(f"#{i}" for i in previous[:30])
                    + more
                    if previous
                    else "No valid entry has come from it so far"
                )
                hints.append(
                    f"Attachment #{attachment_id} is a file that was already sent before. {made}."
                )
        await self.store.set_queued_message(job["id"], message_id)
        job["message_id"] = message_id
        if job["route"] == "continuation":
            await self._close_questions(
                thread_id, text or " ".join(reading.text[:500] for reading in readings)
            )
        return hints

    async def _read_in_parts(
        self, job: dict, ev: Inbound, user: User, hints: Sequence[str]
    ) -> None:
        """Work through the long PDFs of a message, before it is answered: one run per part,
        until every line is accounted for (see documents.py). What was done is in the database
        line by line, so after a stop or a credit hold this goes on from where it was, and
        nothing is recorded twice. Raises OutOfCredits: the event waits, whatever was saved."""
        for document in await self.store.documents(message_id=job["message_id"]):
            if not document.open:
                continue
            if len(document.open) == len(document.lines):  # nothing done in it yet
                if await self._over_the_limit():
                    return  # the run that follows meets the same limit, and says so
                await self._say(ev.chat_id, reading_in_parts(document), ev.message_id)
            misses = 0
            while part := next_part(document):
                left = len(document.open)
                failed = False
                try:
                    await self._run_part(job["thread_id"], user, document, part, ev, hints)
                except OutOfCredits:
                    raise
                except Exception as exc:
                    log.exception("a run on a part of a document failed")
                    failed = True
                    await self.store.add_run(
                        job["thread_id"], steps=0, tool_calls=0, prompt_tokens=0,
                        completion_tokens=0, error=repr(exc)[:500],
                    )  # fmt: skip
                document = (await self._document(document.id, job["message_id"])) or document
                misses = 0 if len(document.open) < left else misses + 1
                if misses < PART_ATTEMPTS:
                    continue
                # The model does not get past these lines; the person is told which they are.
                # When it does not even answer, the rest would only fail the same way.
                misses = 0
                given_up = document.open if failed else next_part(document)
                await self.store.settle_lines(
                    document.id, [line.number for line in given_up], "failed"
                )
                document = (await self._document(document.id, job["message_id"])) or document

    async def _document(self, attachment_id: int, message_id: int) -> Document | None:
        documents = await self.store.documents(message_id=message_id)
        return next((found for found in documents if found.id == attachment_id), None)

    async def _run_part(
        self,
        thread_id: int,
        user: User,
        document: Document,
        part: Sequence[Line],
        ev: Inbound,
        hints: Sequence[str],
    ) -> None:
        """One run on one part of a document. It only acts on the ledger: nothing is said."""
        users = await self.store.active_users()
        moment = (ev.sent_at or datetime.now(UTC)).astimezone(self.settings.tz)
        toolbox = Toolbox(
            self.store,
            self.settings,
            RunState(thread_id=thread_id, user=user, input_at=moment, document=document.id),
            users,
        )
        words = "\n".join([ev.text, *(line.text for line in part)])
        context = build_context(
            now=moment,
            currency=self.settings.currency,
            user=user,
            users=users,
            categories=await self.store.list_categories(),
            notes=await self.store.list_notes(),
            transcript=await self.store.thread_transcript(thread_id),
            transactions=await self.store.thread_transactions(thread_id),
            counterparties=await self.store.counterparty_habits(words),
            hints=hints,
            part=part_context(document, part),
        )
        attempt = await self.held()
        async with self._working(user.chat_id):
            result = await run_agent(
                self.llm,
                SYSTEM_PROMPT + INSTRUCTIONS,
                context,
                toolbox,
                max_steps=self.settings.max_steps,
            )
        if attempt:
            await self._release()
        await self.store.add_run(
            thread_id,
            steps=result.steps,
            tool_calls=toolbox.calls,
            prompt_tokens=result.prompt_tokens,
            completion_tokens=result.completion_tokens,
            error="step limit reached" if result.exhausted else None,
        )

    async def _outcome(
        self, message_id: int | None
    ) -> tuple[str, list[dict[str, Any]], list[Change], bool]:
        """What the PDFs of a message came to, from the database, so that it is said whole
        even when the work was done before a restart: what the reply says of them, the entries
        it shows as cards instead (when they are few), what the other users are told, and
        whether any was worked through in parts."""
        blocks: list[str] = []
        carded: list[dict[str, Any]] = []
        changes: list[Change] = []
        documents = (
            await self.store.documents(message_id=message_id) if message_id is not None else []
        )
        for number, document in enumerate(documents, start=1):
            found = [await self.store.get_transaction(i) for i in document.entries()]
            entries = [entry for entry in found if entry is not None]
            few = len(entries) <= CARDS
            if few:
                carded += entries
                changes += [entry_change("registrado", entry) for entry in entries]
            else:
                changes.append(Change(f"{len(entries)} lançamentos registrados de um PDF"))
            name = "PDF" if len(documents) == 1 else f"PDF {number}"
            blocks.append(report(document, [] if few else entries, name))
        said = "\n\n".join(block for block in blocks if block)
        in_parts = any(len(document.open) < len(document.lines) for document in documents)
        return said, carded, changes, in_parts

    async def _button(self, job: dict, ev: Inbound, user: User) -> None:
        if job["message_id"] is None:
            question_id, index = ev.button or (0, 0)
            question = await self.store.get_question(question_id)
            if (
                question is None
                or question["status"] != "open"
                or question["user_id"] != user.id
                or not 0 <= index < len(question["options"])
            ):
                return  # stale button: already answered, or the thread was forgotten
            option = question["options"][index]
            if not await self.store.answer_question(question_id, option):
                return
            thread_id = question["thread_id"]
            await self.store.resume_thread(thread_id)
            await self.store.set_route(job["id"], thread_id, "continuation", "button")
            job.update(thread_id=thread_id, route="continuation", routed_by="button")
            if question["tg_message_id"]:
                # The chosen answer takes the place of the buttons, and of the line that said
                # nheww was waiting: it no longer is.
                answered = (
                    f"{to_telegram_html(question['text'])}\n\n✅ <b>{html.escape(option)}</b>"
                )
                await self._quiet(
                    self.transport.edit_text(
                        question["chat_id"], question["tg_message_id"], answered
                    )
                )
            message_id = await self.store.add_message(
                thread_id=thread_id,
                chat_id=ev.chat_id,
                direction="in",
                kind="button",
                user_id=user.id,
                text=option,
            )
            await self.store.set_queued_message(job["id"], message_id)
            job["message_id"] = message_id
        await self._run(job["thread_id"], user, reply_to=None)

    async def _close_questions(self, thread_id: int, answer: str) -> None:
        """A new message in a thread answers (or supersedes) the question that was open in it."""
        for question in await self.store.open_questions(thread_id):
            closed = await self.store.answer_question(question["id"], answer)
            if closed and question["options"] and question["tg_message_id"]:
                await self._quiet(
                    self.transport.clear_buttons(question["chat_id"], question["tg_message_id"])
                )

    # --- the run ---------------------------------------------------------------------------------

    async def _run(
        self,
        thread_id: int,
        user: User,
        *,
        reply_to: int | None,
        hints: Sequence[str] = (),
        at: datetime | None = None,
        spent: tuple[int, int] = (0, 0),
        message_id: int | None = None,
    ) -> None:
        """One agent run on one thread. Raises OutOfCredits when the model could not be paid
        for and nothing was saved (the caller keeps the event for later). `message_id` is the
        message being answered: what its PDFs came to goes into the reply, whatever the model
        writes."""
        now = datetime.now(self.settings.tz)
        users = await self.store.active_users()
        about_pdfs, pdf_entries, pdf_changes, in_parts = await self._outcome(message_id)
        # A long document that was worked through is answered for, whatever its runs added up to.
        if not in_parts and await self._over_the_limit():
            await self._last_word(thread_id, user, MSG_LIMIT, reply_to)
            return

        # The moment of the input: when the message was sent (now, for a button
        # tap). It is what "hoje" and "ontem" are counted from, and the input
        # timestamp of whatever this run records, even if the bot only got to it later.
        moment = at.astimezone(self.settings.tz) if at is not None else now
        run = RunState(thread_id=thread_id, user=user, input_at=moment)
        toolbox = Toolbox(self.store, self.settings, run, users)
        transcript = await self.store.thread_transcript(thread_id)
        # What this message may be a follow-up of: the person's subjects settled in the last
        # few minutes, and the one they replied to. Shown as background, apart from the
        # conversation being answered: what was said, as that person read it in their own
        # chat, and the entries it was about.
        earlier = []
        for before in await self.store.earlier_threads(thread_id, self.settings.thread_minutes):
            earlier.append(
                {
                    "at": before["created_at"].astimezone(self.settings.tz),
                    "unanswered": before["status"] == "expired",
                    "messages": await self.store.thread_transcript(before["id"], EARLIER_MESSAGES),
                    "entries": await self.store.thread_entries(before["id"]),
                }
            )
        said = said_by_people([*(m for before in earlier for m in before["messages"]), *transcript])
        context = build_context(
            now=moment,
            currency=self.settings.currency,
            user=user,
            users=users,
            categories=await self.store.list_categories(),
            notes=await self.store.list_notes(),
            transcript=transcript,
            transactions=await self.store.thread_transactions(thread_id),
            latest=await self.store.latest_transactions(),
            # What the entries with each known counterparty have been: the most used ones, and
            # any other that the person named in this thread or in the ones it may follow.
            counterparties=await self.store.counterparty_habits(said),
            hints=hints,
            earlier=earlier,
        )

        async def record(steps: int, prompt: int, completion: int, error: str | None) -> None:
            await self.store.add_run(
                thread_id,
                steps=steps,
                tool_calls=toolbox.calls,
                prompt_tokens=prompt + spent[0],
                completion_tokens=completion + spent[1],
                error=error,
            )

        # A run that starts while the queue is held is the attempt to find out whether the
        # model answers again. One that started before the hold proves nothing by finishing.
        attempt = await self.held()
        try:
            # The person sees "digitando…" for as long as the model and its tools are at work,
            # and no longer: it ends before anything is sent.
            async with self._working(user.chat_id):
                result = await run_agent(
                    self.llm,
                    SYSTEM_PROMPT,
                    context,
                    toolbox,
                    max_steps=self.settings.max_steps,
                )
        except OutOfCredits:
            if not run.changes:
                raise  # nothing happened: the event waits and is run again when credits return
            # Something was saved before the credits ended. Running the event again would
            # save it twice, so it ends here and the person is told what was done.
            await record(0, 0, 0, "out of credits")
            await self._after_failure(
                run, MSG_CUT_SHORT, reply_to, about_pdfs, pdf_entries, pdf_changes
            )
            raise _CutShort from None
        except Exception as exc:
            log.exception("agent run failed")
            await record(0, 0, 0, repr(exc)[:500])
            await self._after_failure(
                run, MSG_ERROR, reply_to, about_pdfs, pdf_entries, pdf_changes
            )
            return

        if attempt:
            await self._release()  # the model ran to the end: whatever held the queue is over
        await record(
            result.steps,
            result.prompt_tokens,
            result.completion_tokens,
            "step limit reached" if result.exhausted else None,
        )
        # One line per run, without anything the people wrote: the logs stay free of their data.
        log.info(
            "run thread=%s steps=%s tools=%s tokens=%s+%s seconds=%.1f",
            thread_id,
            result.steps,
            toolbox.calls,
            result.prompt_tokens,
            result.completion_tokens,
            (datetime.now(self.settings.tz) - now).total_seconds(),
        )
        if run.pending:
            # The person's next message answers the authorization, so a question asked in the
            # same run could never be answered: it is not sent.
            run.outbox = [item for item in run.outbox if not isinstance(item, OutQuestion)]
        cards: list[str] = []
        if result.exhausted:
            text = _with_changes(MSG_EMPTY, run.changes)
            cards = [entry_card(entry) for entry in pdf_entries]
        else:
            # The entries this run saved are shown as their cards, under the first paragraph of
            # what the model wrote; if it wrote nothing, under a fixed line.
            entries = list(run.entries.values())
            again = {entry["id"] for entry in entries}
            pdf_entries = [entry for entry in pdf_entries if entry["id"] not in again]
            cards = [entry_card(entry) for entry in (*pdf_entries, *entries)]
            text = result.text
            if not text.strip() and in_parts and not (result.asked or result.halted):
                text = MSG_DOCUMENT_READ
            elif not text.strip() and entries:
                text = _saved(entries)
        # Is this the end of the thread? Not while nheww waits for the person: for the
        # authorization it is about to ask, for the answer to a question it is about to send,
        # or to one that was already open. Decided before anything is sent, because the last
        # message says how the subject stands: until when nheww waits (one deadline, the one
        # the thread is given), or that a subject it had waited on is resolved.
        waiting = bool(run.pending)
        asks = any(isinstance(item, OutQuestion) for item in run.outbox)
        closes = not asks and await self._closes(thread_id, waiting=waiting)
        until = None if closes else self._deadline()
        await self._deliver(
            run,
            text,
            reply_to,
            model_text=not result.exhausted,
            cards=cards,
            about_pdfs=about_pdfs,
            may_be_silent=result.halted,
            # A request for authorization follows, and it is the message that says until when.
            until=None if run.pending else until,
            # A run that ran out of steps did not resolve anything, whatever it saved.
            resolves=closes and not result.exhausted,
        )
        if run.pending and until is not None:
            await self.gate.request(thread_id, user, run.pending, until)
        await self._settle(thread_id, waiting=waiting, until=until)
        await self.announce(user, [*pdf_changes, *run.changes])

    async def _over_the_limit(self) -> bool:
        """Were all the runs of the day used up?"""
        midnight = datetime.now(self.settings.tz).replace(hour=0, minute=0, second=0, microsecond=0)
        return await self.store.runs_since(midnight) >= self.settings.daily_run_limit

    async def _after_failure(
        self,
        run: RunState,
        message: str,
        reply_to: int | None,
        about_pdfs: str = "",
        pdf_entries: Sequence[Mapping[str, Any]] = (),
        pdf_changes: Sequence[Change] = (),
    ) -> None:
        # What was read of a PDF stays recorded, so it is shown even though the reply failed.
        said = "\n\n".join(
            part for part in (*(entry_card(entry) for entry in pdf_entries), about_pdfs) if part
        )
        for part in split_message(said):
            await self._say(run.user.chat_id, part, reply_to)
        await self._last_word(
            run.thread_id, run.user, _with_changes(message, run.changes), reply_to
        )
        await self.announce(run.user, [*pdf_changes, *run.changes])

    async def _last_word(
        self, thread_id: int, user: User, message: str, reply_to: int | None
    ) -> None:
        """A run ends on a fixed message instead of an answer (an error, the daily limit): it
        is said, and the work on the thread is over. Nothing was resolved, so the message does
        not say so; if a question is still open, it says until when nheww waits."""
        await self._tell(
            thread_id, user.chat_id, message, reply_to=reply_to, last=True, resolves=False
        )

    # --- what a person hears about a thread ------------------------------------------------------

    async def _spoke(self, thread_id: int) -> bool:
        """Has nheww already said something in this thread? Then it has waited for the person
        in it (a thread only goes on after nheww waited), and the person knows its number."""
        return await self.store.first_reply(thread_id) is not None

    async def _closes(self, thread_id: int, *, waiting: bool = False) -> bool:
        """Is the thread over once the work in progress ends? Not while nheww waits for the
        person: for an authorization (`waiting`) or for the answer to an open question."""
        return not waiting and not await self.store.open_questions(thread_id)

    def _deadline(self) -> datetime:
        """Until when a thread waits for its person, if it starts waiting now."""
        return datetime.now(UTC) + timedelta(minutes=self.settings.thread_minutes)

    def _clock(self, moment: datetime) -> str:
        """A deadline as the person reads it: "21:40", on the household's clock."""
        return f"{moment.astimezone(self.settings.tz):%H:%M}"

    async def _settle(
        self, thread_id: int, *, waiting: bool = False, until: datetime | None = None
    ) -> None:
        """The work on a thread is over. The thread is cleared for good, unless nheww now waits
        for the person: then it stays open until `until` (the deadline its last message gave),
        and is forgotten if they do not come back in time."""
        if await self._closes(thread_id, waiting=waiting):
            await self.store.clear_thread(thread_id)
        else:
            await self.store.wait_on_thread(thread_id, until or self._deadline())
            self.on_wait()

    async def _tell(
        self,
        thread_id: int,
        chat_id: int,
        text: str,
        *,
        reply_to: int | None = None,
        last: bool = False,
        until: datetime | None = None,
        resolves: bool = True,
    ) -> None:
        """Say a fixed message in a person's thread. With `until`, nheww waits for the person
        until then, and the message says so. With `last`, nothing more will be said now: the
        work on the thread is over; the message says that the subject is resolved (unless
        `resolves` is False: an error resolves nothing), or, if a question is still open in
        it, until when nheww waits. Never raises."""
        try:
            if last:
                if await self._closes(thread_id):
                    resolves = resolves and await self._spoke(thread_id)
                else:
                    until = self._deadline()
            else:
                resolves = False
            shown = framed(
                text,
                thread_id,
                until=self._clock(until) if until is not None else None,
                resolved=resolves,
            )
        except Exception:
            log.exception("could not tell how thread %s stands", thread_id)
            shown, until = text, None
        await self._say(chat_id, text, reply_to, thread_id, shown=shown)
        if last:
            try:
                await self._settle(thread_id, until=until)
            except Exception:
                log.exception("could not settle thread %s", thread_id)

    async def _deliver(
        self,
        run: RunState,
        text: str,
        reply_to: int | None,
        *,
        model_text: bool,
        cards: Sequence[str] = (),
        about_pdfs: str = "",
        may_be_silent: bool = False,
        until: datetime | None = None,
        resolves: bool = False,
    ) -> None:
        """Send the answer, then the files, then the question (so its buttons come last).

        `cards` are the entries the run saved: they go under the first paragraph of the answer.
        `about_pdfs` is what became of the PDFs of the message; it goes under all the rest.
        A question about an entry that the answer does not show (one that is not recorded yet,
        or one recorded earlier) carries that entry's card above it.

        The last message sent now says how the subject stands: with
        `until`, that nheww waits for them until then; with `resolves`, that a subject nheww
        had waited on is resolved (a subject settled at the first answer says nothing). What is
        stored of each message is what was said, without cards or that line: the model never
        reads them."""
        chat_id = run.user.chat_id
        resolves = resolves and await self._spoke(run.thread_id)
        files = [item for item in run.outbox if isinstance(item, OutFile)]
        questions = [item for item in run.outbox if isinstance(item, OutQuestion)]

        def frame(content: str, *, last: bool) -> str:
            if not last:
                return content
            by = self._clock(until) if until is not None else None
            return framed(content, run.thread_id, until=by, resolved=resolves)

        sent = 0
        await self._settle_typing(chat_id)
        if text.strip() or cards or about_pdfs:
            body = to_telegram_html(text) if model_text else text
            body = "\n\n".join(part for part in (with_cards(body, cards), about_pdfs) if part)
            body = frame(body, last=not files and not questions)
            for i, part in enumerate(split_message(body)):
                message_id = await self.transport.send_text(
                    chat_id, part, reply_to=reply_to if i == 0 else None
                )
                await self._record_out(run, "text", message_id, (text or None) if i == 0 else None)
                sent += 1
        for number, file in enumerate(files, start=1):
            caption = frame(html.escape(file.caption), last=number == len(files) and not questions)
            message_id = await self.transport.send_file(chat_id, file.kind, file.file_id, caption)
            await self._record_out(run, "file", message_id, file.caption)
            sent += 1

        for number, item in enumerate(questions, start=1):
            # The question as it is shown, with the card of the entry it is about. That is
            # also what is kept of the question itself, so that a tapped button rewrites
            # the message with its card; the conversation the model reads keeps the
            # question alone.
            card = await self._question_card(item, shown=run.entries if cards else ())
            asked = f"{card}\n\n{item.text}" if card else item.text
            question_id = await self.store.add_question(
                run.thread_id, item.transaction_id, asked, item.options
            )
            buttons = [(option, f"q:{question_id}:{i}") for i, option in enumerate(item.options)]
            message_id = await self.transport.send_text(
                chat_id,
                frame(to_telegram_html(asked), last=number == len(questions)),
                reply_to=reply_to if sent == 0 else None,
                buttons=buttons or None,
            )
            stored = await self._record_out(run, "question", message_id, item.text)
            await self.store.attach_question_message(question_id, stored)
            sent += 1

        if sent == 0 and not may_be_silent:
            # Nothing was said, so nothing was resolved; a question still open is still awaited.
            resolves = False
            await self._say(
                chat_id, MSG_EMPTY, reply_to, run.thread_id, shown=frame(MSG_EMPTY, last=True)
            )

    async def _question_card(self, item: OutQuestion, shown: Collection[int]) -> str | None:
        """The card that goes above a question: of the entry it is about, unless the answer
        sent just before already shows that entry (`shown`); or of the entry that cannot be
        recorded until the question is answered, with what is still missing marked."""
        if item.transaction_id is not None:
            if item.transaction_id in shown:
                return None
            entry = await self.store.get_transaction(item.transaction_id)
            return entry_card(entry) if entry is not None else None
        return entry_card(item.entry) if item.entry is not None else None

    # --- small helpers ---------------------------------------------------------------------------

    async def _record_out(self, run: RunState, kind: str, message_id: int, text: str | None) -> int:
        return await self.store.add_message(
            thread_id=run.thread_id,
            chat_id=run.user.chat_id,
            direction="out",
            kind=kind,
            tg_message_id=message_id,
            text=text,
        )

    async def _say(
        self,
        chat_id: int,
        text: str,
        reply_to: int | None,
        thread_id: int | None = None,
        *,
        kind: str = "text",
        shown: str | None = None,
    ) -> None:
        """Send a fixed message; failures are logged, because this is already the fallback path.
        `shown` is what the person reads when it is more than what is kept of the message: the
        text with the lines about its thread."""
        try:
            await self._settle_typing(chat_id)
            message_id = await self.transport.send_text(chat_id, shown or text, reply_to=reply_to)
            if thread_id is not None:
                await self.store.add_message(
                    thread_id=thread_id,
                    chat_id=chat_id,
                    direction="out",
                    kind=kind,
                    tg_message_id=message_id,
                    text=text,
                )
        except Exception:
            log.exception("could not send message to chat %s", chat_id)

    async def _typing(self, chat_id: int) -> None:
        await self._quiet(self.transport.typing(chat_id))

    @contextlib.asynccontextmanager
    async def _working(self, chat_id: int) -> AsyncIterator[None]:
        """Keep Telegram's typing indicator on a person's screen while their message is being
        worked on: the signal goes out at once and again every few seconds, because Telegram
        drops it after five. It stops when the work does, so that nothing is announced that
        will not come.

        A message is worked on in two stretches (routing and reading it, then the run), each in
        a block of its own; the second one carries on the signal of the first instead of
        sending a new one. Nothing waits for Telegram here: _settle_typing does, before
        anything is sent to the chat."""
        pulse = self._pulses.get(chat_id)
        if pulse is not None and not pulse.task.done():
            pulse.stop.clear()  # the same signal goes on
        else:
            pulse = self._pulses[chat_id] = _Pulse()
            pulse.task = asyncio.create_task(self._pulse(chat_id, pulse.stop))
            # Let it start now: the first signal must not wait for the work to pause, and with
            # the database in the same process the work may not pause before the model call.
            # Only the request is begun here; the work does not wait for Telegram's answer.
            await asyncio.sleep(0)
        pulse.users += 1
        try:
            yield
        finally:
            pulse.users -= 1
            if pulse.users == 0:
                pulse.stop.set()

    async def _pulse(self, chat_id: int, stop: asyncio.Event) -> None:
        while not stop.is_set():
            await self._typing(chat_id)
            with contextlib.suppress(TimeoutError):
                await asyncio.wait_for(stop.wait(), TYPING_EVERY)

    async def _settle_typing(self, chat_id: int) -> None:
        """Before a message goes to a chat whose work is over: a typing signal still on its way
        is let through first, because one that reached Telegram after the message would show
        "digitando…" under it. Telegram has TYPING_GRACE seconds for it; then it is dropped.
        While the work goes on (a message sent in the middle of it) the signal goes on too."""
        pulse = self._pulses.get(chat_id)
        if pulse is None or not pulse.stop.is_set():
            return
        await asyncio.wait({pulse.task}, timeout=TYPING_GRACE)
        pulse.task.cancel()
        if self._pulses.get(chat_id) is pulse:
            del self._pulses[chat_id]

    @staticmethod
    async def _quiet(action: Awaitable[None]) -> None:
        """Cosmetic chat updates (typing, removing buttons) must never fail a run."""
        try:
            await action
        except Exception as exc:
            log.debug("cosmetic chat update failed: %s", exc)
