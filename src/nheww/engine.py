"""The engine: what a person sends goes in; ledger changes and items of the conversa come out.

Every event takes the same path, and the order is fixed by the program:

    conversa and queue -> router -> one agent run on one thread -> reply, for everyone to see

- What a person sends is in the conversa, and in the queue (the inbox table), from the moment
  it arrives. Each person has their own line in the queue: one person's events are worked one at
  a time, oldest first, while different people are served at the same time. It survives a restart.
- The router (router.py) flags each message as a new thread or as the continuation of one.
- A run sees one thread and nothing else. When it ends the thread is cleared, unless nheww now
  waits for the person (a question): then it stays open for a few minutes.
- While a person's event is being worked on the conversa is told so; it ends before the answer.
- When nheww waits for a person, its last message says until when, and when a subject it had
  waited on is settled, that it is resolved. A thread nobody came back to is closed by a notice.
- Every entry a run saved is shown in the conversa, as a reference to the ledger, whatever the
  model wrote. That is also how the others learn of it.
- When the model has no credits every line stops where it is, the conversa says so once, and one
  event is tried again from time to time until the model answers.

The engine writes through a `Conversa`, reads files through `Files`, and keeps all state in the
database.
"""

from __future__ import annotations

import asyncio
import html
import logging
import time
from collections.abc import Callable, Mapping, Sequence
from datetime import datetime, timedelta
from typing import Any, cast

from .agent import run_agent
from .config import Settings
from .conversa import Conversa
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
from .files import Files
from .llm import LLM, OutOfCredits
from .models import Change, Inbound, OutFile, OutQuestion, User
from .perception import PerceptionError, Reading, perceive
from .prompts import SYSTEM_PROMPT, build_context, said_by_people
from .router import Router
from .store import Store
from .text import to_html
from .tools import RunState, Toolbox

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
MSG_NO_MODEL = (
    "⚠️ Estou indisponível: comecei sem a chave do modelo de linguagem. "
    "Vocês podem continuar conversando."
)
MSG_DOCUMENT_READ = "✅ Terminei de ler o PDF."
MSG_CUT_SHORT = "⚠️ Os créditos acabaram antes que eu concluísse esta solicitação."

# How much of an earlier conversation is shown as background to a possible follow-up: its last
# messages. A subject is usually two (the question and the answer).
EARLIER_MESSAGES = 8

# How often in a row the model may leave a part of a long document as it found it, or fail on
# it, before the program goes on without it.
PART_ATTEMPTS = 2


# What a person is told about a thread itself. To people a thread is an "assunto", known by its
# number (no "#": that is how entries of the ledger are written), and they hear of it only when
# it matters to them: when nheww is waiting for them, and when a subject it had waited on is
# resolved. A subject settled in one message carries no line at all. The line goes under the
# last thing nheww says at that moment.
def thread_waiting(thread_id: int, until: str) -> str:
    """`until`: the household's clock, "21:40"."""
    return f"Assunto {thread_id}: aguardo sua resposta até {until}."


def thread_resolved(thread_id: int) -> str:
    return f"Assunto {thread_id} resolvido."


def thread_expired(thread_id: int, until: str, recorded: bool = True) -> str:
    """The one notice that is a message of its own: nobody came back, so there is no last
    message to put it in. `until` is the time the waiting line gave. `recorded`: was any entry
    made in the thread? A question asked before recording (who was paid, which category)
    leaves nothing behind when it expires, and the person has to know that."""
    if recorded:
        reason = f"não recebi resposta até {until}. O que já registrei permanece."
    else:
        reason = (
            f"não recebi resposta até {until} e nenhum lançamento foi registrado. "
            "Quando puder, envie a mensagem novamente."
        )
    return f"⚠️ Assunto {thread_id}: {reason}"


CREDITS = "credits"  # the jobs row that remembers a hold across restarts: "out" or "ok"
# What the model is asked while the queue is held and empty, only to learn whether it answers.
PROBE = 'Answer with the JSON object {"ok": true} and nothing else.'


class _CutShort(OutOfCredits):
    """Credits ended after the run had saved something: the event is finished, not run again."""


def _pdf(reading: Reading) -> dict[str, Any] | None:
    """What the store keeps of a PDF besides its text."""
    if (pdf := reading.pdf) is None:
        return None
    lines = lines_of(pdf.texts)
    return {
        "pages": pdf.total,
        "beyond": pdf.beyond,
        "blank": pdf.blank,
        "lines": [] if fits_one_run(lines) else lines,
    }


def _with_changes(message: str, changes: Sequence[Change]) -> str:
    if not changes:
        return message
    done = "\n".join(f"• {html.escape(change.line)}" for change in changes)
    return f"{message}\n\nAções já concluídas:\n{done}"


# Nothing is written to the ledger without people being shown it: every entry a run recorded,
# changed or restored goes into the conversa under the reply, whatever the model wrote. When the
# model wrote nothing at all, one of these lines stands above them.
_SAVED = {
    "registrado": "✅ Registrei o lançamento.",
    "atualizado": "✅ Atualizei o lançamento.",
    "restaurado": "✅ Restaurei o lançamento.",
}
_SAVED_SEVERAL = "✅ Salvei os lançamentos."


def _saved(entries: Sequence[Mapping[str, Any]]) -> str:
    return _SAVED[entries[0]["done"]] if len(entries) == 1 else _SAVED_SEVERAL


# Seconds without a sign of the queue moving after which it has stopped. A call to the model
# that fails gives up after about 6 minutes (llm.py: three attempts of 120 s).
STOPPED_AFTER = 10 * 60


class _Watched:
    """The model, telling whenever a call to it ends, well or badly."""

    def __init__(self, llm: LLM, ended: Callable[[], None]) -> None:
        self._llm, self._ended = llm, ended

    def __getattr__(self, name: str) -> Any:
        call = getattr(self._llm, name)

        async def watched(*args: Any, **kwargs: Any) -> Any:
            try:
                return await call(*args, **kwargs)
            finally:
                self._ended()

        return watched


class Engine:
    def __init__(
        self,
        settings: Settings,
        store: Store,
        llm: LLM | None,
        conversa: Conversa,
        files: Files,
    ) -> None:
        """Without a model (only in dev mode, without its key) nheww answers every message by
        saying that it is unavailable."""
        self.settings = settings
        self.store = store
        # Any sign that the queue moves: an event taken or finished, an answer of the model.
        self.monotonic: Callable[[], float] = time.monotonic
        self.moved_at = float("-inf")
        self._left_since: float | None = None  # since when `stopped` has seen events in the queue
        self.available = llm is not None
        self.conversa = conversa
        self.files = files
        if llm is not None:
            self.llm = llm = cast(LLM, _Watched(llm, self._moved))
            self.router = Router(store, llm)
        # One lock per person: a person's events are worked one at a time, in order, while
        # other people's are worked at the same moment.
        self._lines: dict[int, asyncio.Lock] = {}
        self._credits = asyncio.Lock()  # the hold begins and ends once, whoever notices first
        self._background: set[asyncio.Task] = set()  # lines restarted when a hold ends
        self._busy: set[int] = set()  # the people whose events are being worked on now
        # Called when a thread starts waiting or the queue is held, so the scheduler can
        # recompute when it has to look again.
        self.on_wait: Callable[[], None] = lambda: None
        self._held: bool | None = None  # None = not read from the database yet

    # --- entry points ----------------------------------------------------------------------------

    async def start(self) -> None:
        """Pick up where the last run stopped: whatever is still in the queue. Never raises."""
        await self.drain()

    async def handle(self, ev: Inbound) -> None:
        """Take in one message or tap, and work that person's line. Never raises."""
        if not (ev.text.strip() or ev.attachments or ev.button):
            return
        try:
            queued = await self.store.receive(ev)
            if queued is None:
                log.info("ignoring message %s of user %s, received before", ev.key, ev.user_id)
                return
            if await self.held():
                await self._say(MSG_HELD, person=ev.user_id, reply_to=queued.message_id)
                return
        except Exception:
            log.exception("could not take in an inbound event")
            await self._say(MSG_ERROR, person=ev.user_id)
            return
        await self._work_line(ev.user_id)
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
        """Forget the threads nobody came back to in time. Their questions can no longer be
        answered, and the conversa says which subject was closed and why."""
        for gone in await self.store.expire_threads(self.store.db.clock()):
            text = thread_expired(
                gone["thread_id"],
                self._clock(gone["until"]),
                recorded=bool(await self.store.thread_transactions(gone["thread_id"])),
            )
            await self._say(
                text,
                person=gone["user_id"],
                thread_id=gone["thread_id"],
                reply_to=gone["question"],
                notice=True,
            )

    async def held(self) -> bool:
        """Is the queue stopped because the model has no credits? Without a model there is
        nothing to try again, and a hold from before waits for the next start with one."""
        if not self.available:
            return False
        if self._held is None:
            self._held = await self.store.job_key(CREDITS) == "out"
        return self._held

    async def stopped(self) -> bool:
        """Is there something in the queue that should move and does not? A person may wait for
        long behind their own long document, but then the model answers from time to time."""
        if await self.held() or not await self.store.queued_count():
            self._left_since = None
            return False
        now = self.monotonic()
        if self._left_since is None:
            self._left_since = now
        return now - max(self._left_since, self.moved_at) > STOPPED_AFTER

    def _moved(self) -> None:
        self.moved_at = self.monotonic()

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
        self._moved()
        if not self.available:
            await self._fail(job, MSG_NO_MODEL)
            return True
        try:
            try:
                await self._process(job)
            finally:
                await self._working(job["user_id"], False)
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
            await self._say(message, person=job["user_id"], reply_to=job["message_id"])
        else:
            await self._tell(
                job["thread_id"], job["user_id"], message, reply_to=job["message_id"], last=True
            )

    async def _hold(self) -> None:
        """The model has no credits: every line stops where it is and the conversa says so, once,
        however many runs met the missing credits at the same moment."""
        async with self._credits:
            already = await self.held()
            self._held = True
            if not already:
                await self.store.set_job_key(CREDITS, "out")
                log.warning("the model is out of credits: the queue is held")
        self.on_wait()
        if not already:
            await self._say(MSG_NO_CREDITS)

    async def _release(self) -> None:
        """The model answered again: the hold is over, the conversa says so, and every line is
        started again (in the background: the caller may be one of those lines)."""
        async with self._credits:
            if not await self.held():
                return
            self._held = False
            await self.store.set_job_key(CREDITS, "ok")
            log.info("the model answers again: the queue is released")
        await self._say(MSG_CREDITS_BACK)
        task = asyncio.create_task(self._work_lines())
        self._background.add(task)
        task.add_done_callback(self._background.discard)

    # --- one event -------------------------------------------------------------------------------

    async def _process(self, job: dict) -> None:
        """Route, read and answer one event.

        Each stage leaves its mark in the database (the thread of the event, what was read of
        each attachment), so an event stopped by missing credits continues from where it was
        instead of starting over.
        """
        user = await self.store.person(job["user_id"])
        if user is None:
            return
        ev = Inbound.from_queue(job)
        if ev.button is not None:
            await self._button(job, ev, user)
            return

        spent = (0, 0)
        await self._working(user.id, True)
        if job["thread_id"] is None:
            # Routed as of when the message arrived, however long it waited in the queue.
            route = await self.router.route(user, ev, job["received_at"])
            thread_id = route.thread_id
            if thread_id is None:
                thread_id = await self.store.create_thread(user.id)
            else:
                await self.store.resume_thread(thread_id)
            await self.store.set_route(job["id"], thread_id, route.flag, route.by)
            job.update(thread_id=thread_id, route=route.flag, routed_by=route.by)
            spent = (route.prompt_tokens, route.completion_tokens)
            log.info("event %s: %s thread %s (%s)", job["id"], route.flag, thread_id, route.by)
        hints = await self._read(job, ev)
        await self._read_in_parts(job, ev, user, hints)
        await self._run(
            job["thread_id"],
            user,
            reply_to=job["message_id"],
            hints=hints,
            at=ev.sent_at,
            spent=spent,
            message_id=job["message_id"],
        )

    async def _read(self, job: dict, ev: Inbound) -> list[str]:
        """Read the attachments of a message that were not read yet; returns notices for the
        run. What was read is kept for all of them at once: if one cannot be read, the person
        is told why and can simply send the message again."""
        message_id = job["message_id"]
        attachments = await self.store.attachments(message_id)
        if any(kept["extracted"] is None for kept in attachments):
            names = [user.name for user in await self.store.people()]
            readings: list[tuple[int, str, dict | None]] = []
            for kept, attachment in zip(attachments, ev.attachments, strict=True):
                data = await self.files.read(attachment.file)
                reading = await perceive(self.llm, data, attachment, names)
                readings.append((kept["id"], reading.text, _pdf(reading)))
            await self.store.keep_readings(readings)
            attachments = await self.store.attachments(message_id)

        hints: list[str] = []
        for kept in attachments:
            made = await self.store.transactions_for_file(kept["file"], message_id)
            if made is None:
                continue
            more = f" and {len(made) - 30} more" if len(made) > 30 else ""
            entries = (
                "Entries already made from it: " + ", ".join(f"#{i}" for i in made[:30]) + more
                if made
                else "No valid entry has come from it so far"
            )
            hints.append(
                f"Attachment #{kept['id']} is a file that was already sent before. {entries}."
            )
        if job["route"] == "continuation":
            # A new message in a thread answers (or supersedes) the question open in it.
            answer = ev.text.strip() or " ".join(kept["extracted"][:500] for kept in attachments)
            for question in await self.store.open_questions(job["thread_id"]):
                await self.store.answer_question(question["id"], answer)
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
                await self._say(
                    reading_in_parts(document),
                    person=user.id,
                    thread_id=job["thread_id"],
                    reply_to=job["message_id"],
                    notice=True,
                )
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
        users = await self.store.people()
        moment = (ev.sent_at or self.store.db.clock()).astimezone(self.settings.tz)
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

    async def _outcome(self, message_id: int | None) -> tuple[str, list[dict[str, Any]], bool]:
        """What the PDFs of a message came to, from the database, so that it is said whole
        even when the work was done before a restart: what is said of them, the entries shown
        one by one instead (when they are few), and whether any was worked through in parts."""
        blocks: list[str] = []
        shown: list[dict[str, Any]] = []
        documents = (
            await self.store.documents(message_id=message_id) if message_id is not None else []
        )
        for number, document in enumerate(documents, start=1):
            found = [await self.store.get_transaction(i) for i in document.entries()]
            entries = [entry for entry in found if entry is not None]
            few = len(entries) <= CARDS
            if few:
                shown += [entry | {"done": "registrado"} for entry in entries]
            name = "PDF" if len(documents) == 1 else f"PDF {number}"
            blocks.append(report(document, [] if few else entries, name))
        said = "\n\n".join(block for block in blocks if block)
        in_parts = any(len(document.open) < len(document.lines) for document in documents)
        return said, shown, in_parts

    async def _button(self, job: dict, ev: Inbound, user: User) -> None:
        if job["message_id"] is None:
            tapped = await self.store.take_tap(job["id"], user.id, *(ev.button or (0, 0)))
            if tapped is None:
                return  # already answered, or the thread was forgotten
            job["thread_id"], job["message_id"] = tapped
        await self._working(user.id, True)
        await self._run(job["thread_id"], user, reply_to=None)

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
        now = self.store.db.clock().astimezone(self.settings.tz)
        users = await self.store.people()
        about_pdfs, pdf_entries, in_parts = await self._outcome(message_id)
        # A long document that was worked through is answered for, whatever its runs added up to.
        if not in_parts and await self._over_the_limit():
            await self._working(user.id, False)
            await self._last_word(thread_id, user, MSG_LIMIT, reply_to)
            return

        # The moment of the input: when the message was sent (now, for a button
        # tap). It is what "hoje" and "ontem" are counted from, and the input
        # timestamp of whatever this run records, even if nheww only got to it later.
        moment = at.astimezone(self.settings.tz) if at is not None else now
        run = RunState(thread_id=thread_id, user=user, input_at=moment)
        toolbox = Toolbox(self.store, self.settings, run, users)
        transcript = await self.store.thread_transcript(thread_id)
        # What this message may be a follow-up of: the person's subjects settled in the last
        # few minutes, and the one they replied to. Shown as background, apart from the
        # conversation being answered: what was said, and the entries it was about.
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
            # nheww is seen at work for as long as the model and its tools are, and no longer:
            # it ends before anything is said.
            try:
                result = await run_agent(
                    self.llm, SYSTEM_PROMPT, context, toolbox, max_steps=self.settings.max_steps
                )
            finally:
                await self._working(user.id, False)
        except OutOfCredits:
            if not run.changes:
                raise  # nothing happened: the event waits and is run again when credits return
            # Something was saved before the credits ended. Running the event again would
            # save it twice, so it ends here and the person is told what was done.
            await record(0, 0, 0, "out of credits")
            await self._after_failure(run, MSG_CUT_SHORT, reply_to, about_pdfs, pdf_entries)
            raise _CutShort from None
        except Exception as exc:
            log.exception("agent run failed")
            await record(0, 0, 0, repr(exc)[:500])
            await self._after_failure(run, MSG_ERROR, reply_to, about_pdfs, pdf_entries)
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
            (self.store.db.clock() - now).total_seconds(),
        )
        entries = [entry for entry in pdf_entries if entry["id"] not in run.entries]
        entries += run.entries.values()
        text = to_html(result.text)
        if result.exhausted:
            text = _with_changes(MSG_EMPTY, run.changes)
        elif not text and in_parts and not result.asked:
            text = MSG_DOCUMENT_READ
        elif not text and run.entries:
            text = _saved(list(run.entries.values()))
        # Is this the end of the thread? Not while nheww waits for the person: for the answer
        # to a question it is about to ask, or to one that was already open. Decided before
        # anything is said, because the last message says how the subject stands: until when
        # nheww waits (one deadline, the one the thread is given), or that a subject it had
        # waited on is resolved.
        asks = any(isinstance(item, OutQuestion) for item in run.outbox)
        until = self._deadline() if asks or await self.store.open_questions(thread_id) else None
        await self._deliver(
            run,
            text,
            reply_to,
            entries=entries,
            about_pdfs=about_pdfs,
            until=until,
            # A run that ran out of steps did not resolve anything, whatever it saved.
            resolves=until is None and not result.exhausted,
            # The fixed message has already listed them.
            others=[] if result.exhausted else [c for c in run.changes if c.entry is None],
        )
        await self._settle(thread_id, until=until)

    async def _over_the_limit(self) -> bool:
        """Were all the runs of the day used up?"""
        now = self.store.db.clock().astimezone(self.settings.tz)
        midnight = now.replace(hour=0, minute=0, second=0, microsecond=0)
        return await self.store.runs_since(midnight) >= self.settings.daily_run_limit

    async def _after_failure(
        self,
        run: RunState,
        message: str,
        reply_to: int | None,
        about_pdfs: str = "",
        pdf_entries: Sequence[Mapping[str, Any]] = (),
    ) -> None:
        # What was read of a PDF stays recorded, so it is shown even though the reply failed.
        await self._show(run, pdf_entries)
        if about_pdfs:
            await self._say(
                about_pdfs,
                person=run.user.id,
                thread_id=run.thread_id,
                reply_to=reply_to,
                notice=True,
            )
        await self._last_word(
            run.thread_id, run.user, _with_changes(message, run.changes), reply_to
        )
        await self._show(run, list(run.entries.values()))

    async def _last_word(
        self, thread_id: int, user: User, message: str, reply_to: int | None
    ) -> None:
        """A run ends on a fixed message instead of an answer (an error, the daily limit): it
        is said, and the work on the thread is over. Nothing was resolved, so the message does
        not say so; if a question is still open, it says until when nheww waits."""
        await self._tell(thread_id, user.id, message, reply_to=reply_to, last=True, resolves=False)

    # --- what a person hears about a thread ------------------------------------------------------

    def _deadline(self) -> datetime:
        """Until when a thread waits for its person, if it starts waiting now."""
        return self.store.db.clock() + timedelta(minutes=self.settings.thread_minutes)

    def _clock(self, moment: datetime) -> str:
        """A deadline as the person reads it: "21:40", on the household's clock."""
        return f"{moment.astimezone(self.settings.tz):%H:%M}"

    def _standing(self, thread_id: int, until: datetime | None, resolves: bool) -> str | None:
        """The line about a subject under the last thing said in it, if there is one."""
        if until is not None:
            return thread_waiting(thread_id, self._clock(until))
        return thread_resolved(thread_id) if resolves else None

    async def _settle(self, thread_id: int, until: datetime | None = None) -> None:
        """The work on a thread is over. The thread is cleared for good, unless nheww now waits
        for the person in it, until `until` (the deadline its last message gave): then it stays
        open, and is forgotten if they do not come back in time."""
        if until is None:
            await self.store.clear_thread(thread_id)
        else:
            await self.store.wait_on_thread(thread_id, until)
            self.on_wait()

    async def _tell(
        self,
        thread_id: int,
        person: int,
        text: str,
        *,
        reply_to: int | None = None,
        last: bool = False,
        resolves: bool = True,
    ) -> None:
        """Say a fixed message in a person's thread. With `last`, nothing more will be said now:
        the work on the thread is over; the message says that the subject is resolved (unless
        `resolves` is False: an error resolves nothing), or, if a question is still open in it,
        until when nheww waits. Never raises."""
        until = standing = None
        try:
            if last:
                if await self.store.open_questions(thread_id):
                    until = self._deadline()
                resolves = resolves and await self.store.spoke(thread_id)
                standing = self._standing(thread_id, until, resolves)
        except Exception:
            log.exception("could not tell how thread %s stands", thread_id)
        await self._say(
            text, person=person, thread_id=thread_id, reply_to=reply_to, standing=standing
        )
        if last:
            try:
                await self._settle(thread_id, until)
            except Exception:
                log.exception("could not settle thread %s", thread_id)

    async def _show(self, run: RunState, entries: Sequence[Mapping[str, Any]]) -> None:
        for entry in entries:
            await self.conversa.show_entry(
                entry["id"], entry["done"], person=run.user.id, thread_id=run.thread_id
            )

    async def _deliver(
        self,
        run: RunState,
        text: str,
        reply_to: int | None,
        *,
        entries: Sequence[Mapping[str, Any]] = (),
        about_pdfs: str = "",
        until: datetime | None = None,
        resolves: bool = False,
        others: Sequence[Change] = (),
    ) -> None:
        """Say the answer, then show the `entries` the run saved, what became of the PDFs of
        the message, its `others` changes and the files, and last ask the question.

        A question about an entry that is not among those (one that is not recorded yet, or one
        recorded earlier) shows that entry with it.

        The last thing said (an answer, what became of the PDFs, a file or a question) says how
        the subject stands: with `until`, that nheww waits until then; with `resolves`, that a
        subject nheww had waited on is resolved (one settled at the first answer says nothing).
        """
        to = {"person": run.user.id, "thread_id": run.thread_id}
        files = [item for item in run.outbox if isinstance(item, OutFile)]
        questions = [item for item in run.outbox if isinstance(item, OutQuestion)]
        nothing = not (text or about_pdfs or files or questions)
        if nothing:
            # Nothing was said, so nothing was resolved; a question still open is still awaited.
            text, resolves = MSG_EMPTY, False
        resolves = resolves and await self.store.spoke(run.thread_id)
        standing = self._standing(run.thread_id, until, resolves)
        last = "question" if questions else "file" if files else "pdfs" if about_pdfs else "text"

        if text:
            await self.conversa.say(
                text, **to, reply_to=reply_to, standing=standing if last == "text" else None
            )
        await self._show(run, entries)
        if about_pdfs:
            await self.conversa.say(
                about_pdfs,
                **to,
                reply_to=None if text else reply_to,
                standing=standing if last == "pdfs" else None,
                notice=True,
            )
        if others:
            lines = "\n".join(f"✅ {html.escape(change.line, quote=False)}" for change in others)
            await self.conversa.say(lines, **to, notice=True)
        for number, file in enumerate(files, start=1):
            await self.conversa.show_file(
                file.attachment_id,
                html.escape(file.caption, quote=False),
                **to,
                standing=standing if last == "file" and number == len(files) else None,
            )
        shown = {entry["id"] for entry in entries}
        for item in questions:
            await self.conversa.ask(
                to_html(item.text),
                item.options,
                **to,
                about=item.transaction_id,
                show=item.transaction_id not in shown,
                draft=item.entry,
                reply_to=None if text or about_pdfs or files else reply_to,
                standing=standing,
            )

    # --- small helpers ---------------------------------------------------------------------------

    async def _say(self, text: str, **where: Any) -> None:
        """Say a fixed message; failures are logged, because this is already the fallback path."""
        try:
            await self.conversa.say(text, **where)
        except Exception:
            log.exception("could not write in the conversa")

    async def _working(self, person: int, on: bool) -> None:
        """Tell the conversa that nheww started or stopped working on what a person sent, once
        each. It is only for show, so it never fails a run."""
        if on == (person in self._busy):
            return
        (self._busy.add if on else self._busy.discard)(person)
        try:
            await self.conversa.working(person, on)
        except Exception as exc:
            log.debug("could not show whether nheww is working: %s", exc)
