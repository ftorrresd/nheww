"""The engine: what a person sends goes in; ledger changes and items of the conversa come out.

Every message takes the same path, and the order is fixed by the program:

    conversa and queue -> first step -> one agent run on one thread -> what came of it, for all

- What a person sends is in the conversa, and in the queue (the inbox table), from the moment
  it arrives: everyone sees it at once, whatever nheww is doing. Each person has their own line in
  the queue: one person's events are worked one at a time, oldest first, while different people
  are served at the same time. It survives a restart.
- An audio becomes the words that were said in it before anything else looks at the message: from
  then on it is a written one. When that does not work it is tried again later, and what the same
  person sends meanwhile does not wait for it.
- The first step (router.py) decides whether nheww acts on a message or stays out of it, and flags
  it as a new thread or as the continuation of one.
- A run sees one thread, what was said around it, the pending entries, and nothing else. It may
  still find that the message is not for nheww, and leave it. When it ends the thread is cleared,
  unless nheww now waits for an answer: for a few minutes, or, when an entry cannot be recorded
  without it, for as long as it takes (a pending entry).
- Anyone may answer. A thread is worked on by one message at a time, so of two answers the first
  counts, and whoever sent the second is told.
- While a message is being acted on the conversa is told so; it ends before the answer.
- What a run came to is written, its thread settled and its event finished in one transaction, so
  a stop leaves either all of it or none. What it recorded before a stop is known to the next
  attempt, which does not record it again. An event that nheww did not survive three times is
  given up, and whoever sent it is told.
- Every entry a run saved is shown in the conversa, as a reference to the ledger, whatever the
  model wrote. That is also how the others learn of it.
- What people asked to be told every day, week or month (relatorios.py) comes by itself, once for each
  time it is due, from a run that can only read.
- When the model has no credits every line stops where it is, the conversa says so once, and one
  event is tried again from time to time until the model answers. People go on writing meanwhile.

The engine writes through a `Conversa`, reads files through `Files`, and keeps all state in the
database.
"""

from __future__ import annotations

import asyncio
import html
import logging
import re
import time
from collections.abc import AsyncIterator, Awaitable, Callable, Iterable, Mapping, Sequence
from contextlib import asynccontextmanager
from dataclasses import replace
from datetime import datetime, timedelta
from functools import partial
from typing import Any, cast
from weakref import WeakValueDictionary

from . import answering, columns, conferencias, deletion, formats, metas, previstos, settling
from .agent import run_agent
from .answering import Understood, understand
from .cardfile import every_card
from .cartoes import Cartao, Cartoes
from .conferencias import Conferencias, Gone, Unread
from .config import Settings
from .confirming import said_of
from .contas import Conta, Contas
from .conversa import Conversa
from .documents import (
    FEW,
    INSTRUCTIONS,
    Document,
    Line,
    next_part,
    part_context,
    reading_in_parts,
    report,
)
from .extrato import last_four
from .files import Files
from .linereading import Row
from .llm import LLM, OutOfCredits
from .models import (
    Attachment,
    Change,
    Inbound,
    OutDownload,
    OutExclusion,
    OutFile,
    OutFixo,
    OutForm,
    OutMerge,
    OutQuestion,
    OutRemoval,
    User,
)
from .one_call import Spent
from .pending import listed, may_settle
from .perception import (
    NOT_HEARD,
    NOT_TRANSCRIBED,
    PerceptionError,
    ReadBefore,
    Reading,
    hear,
    perceive,
)
from .printed import Year
from .prompts import DOCUMENT_PROMPT, SYSTEM_PROMPT, build_context, said_by_people
from .questions import Asking
from .reading import NoAnswer, Readings
from .recognising import (
    Proposed,
    Seen,
    hidden,
    hidden_in_cells,
    may_be_one,
    proposed,
    proposed_card,
    proposed_of,
    recognise,
    which_cartoes,
    which_contas,
    without_numbers,
)
from .reconciling import Answered, NotOffered, Reconciling
from .reconciling import Settled as AnsweredBefore
from .relatorios import MOST_TRIES, Due, Relatorio, Relatorios, When, period
from .router import TALK, Router
from .settling import Answer, Part, Settled, settle
from .store import Queued, Store, TooLate
from .telling import Asked, tell
from .text import METHOD_NAMES, fmt_money, to_html
from .tools import RunState, Toolbox, entry_change, entry_numbers

log = logging.getLogger(__name__)

# Fixed messages are in the voice the prompt asks of the model: an assistant speaking in the
# first person, serious and courteous, without slang or exclamation marks, and with no emoji
# other than the three status marks: ✅ done, ⚠️ needs attention, ❌ failed.
MSG_ERROR = (
    "❌ Tive um problema e não consegui terminar. "
    "Envie a mensagem de novo daqui a pouco, por favor."
)
MSG_GIVEN_UP = (
    "❌ Tentei três vezes e não consegui terminar. "
    "Envie de novo ou escreva de outro jeito, por favor."
)
MSG_UNREAD = (
    "❌ Não consegui ler esta mensagem. Se for um lançamento ou algo para mim, "
    "envie de novo daqui a pouco, por favor."
)
# Minutes until a conferência asks the model again, each time it does not answer. After the last one people are asked.
THINK_AGAIN = (1, 10, 60, 240)
MSG_LIMIT = (
    "⚠️ Já cheguei ao meu limite de hoje e não li esta mensagem. Envie de novo amanhã, por favor."
)
MSG_EMPTY = (
    "❌ Não consegui fazer o que você pediu. Escreva de outro jeito e envie de novo, por favor."
)
MSG_NO_CREDITS = (
    "⚠️ Meus créditos acabaram e parei de ler a conversa. Vocês podem continuar conversando: "
    "quando alguém colocar mais, leio tudo o que ficou para trás e registro o que faltar."
)
MSG_HELD = (
    "⚠️ Estou sem créditos agora. Guardei a sua mensagem e respondo quando alguém colocar mais."
)
MSG_CREDITS_BACK = "✅ Já tenho créditos de novo e voltei a ler a conversa."
MSG_NO_MODEL = (
    "⚠️ Não consigo ler nem responder: falta a chave do DeepSeek no servidor. "
    "Vocês podem continuar conversando."
)
MSG_NOT_TOLD = "❌ Não consegui fazer o relatório <b>{}</b>."
MSG_NOT_TOLD_LIMIT = "⚠️ O relatório <b>{}</b> não saiu: já cheguei ao meu limite de hoje."
MSG_DOCUMENT_READ = "✅ Terminei de ler {the}."
MSG_ABROAD = "⚠️ {} está em outra moeda, e só confiro os que estão em reais."
MSG_DISCARDED = "✅ Descartei o lançamento pendente."
MSG_MOVED = "✅ Anotei na meta."
MSG_NOT_CLEAR = "Não entendi o que foi. Diga quem recebeu ou pagou e com o que foi, ou toque em uma das respostas na conferência."
MSG_ASKED_NO_MORE = "⚠️ Essa pergunta da conferência não espera mais resposta."
MSG_OFFERED = "Para excluir, toque em Excluir e confirme."
MSG_MERGE = "Para juntar, toque em Juntar e confirme."
MSG_FIXO = "É só confirmar no botão abaixo."
MSG_REMOVAL = "Para remover, toque em Remover e confirme."
MSG_CUT_SHORT = "⚠️ Os créditos acabaram antes de eu terminar."

SAVINGS_SHOWN = 10  # of what was put into metas or taken out, the latest, in the context


# How many pending entries a run is shown, whatever it is about. The others are only counted.
PENDING_SHOWN = 10

# How much of an earlier conversation is shown as background to a possible follow-up: its last
# messages. A subject is usually two (the question and the answer).
EARLIER_MESSAGES = 8

# How often in a row the model may leave a part of a long document as it found it, or fail on
# it, before the program goes on without it.
PART_ATTEMPTS = 2

# How long an audio waits for each other try when it could not be transcribed. Then it is given up.
AUDIO_PAUSES = (timedelta(minutes=1), timedelta(minutes=15))


# How many times nheww may be ended in the middle of the same event. Then it is not begun again: it
# may be what ends nheww.
MOST_BEGUN = 3


def thread_expired(until: str, recorded: bool = True) -> str:
    """Nobody answered nheww's question, and the thread is closed. `until`: the household's clock,
    "21:40". `recorded`: was any entry made in the thread? A question asked before recording (who
    was paid, which category) leaves nothing behind when it expires, and the person has to know
    that."""
    if recorded:
        return f"⚠️ Ninguém respondeu até {until}. O que já registrei continua valendo."
    return (
        f"⚠️ Ninguém respondeu até {until}, e não registrei nada. "
        "Quando puder, envie a mensagem de novo."
    )


def _lines_of(reading: Reading) -> list[str]:
    if reading.document is None:
        return reading.text.splitlines()
    return [text for _, text in reading.document.lines]


def _called(bank: str, ends: str) -> str:
    return ", ".join(filter(None, [bank, f"final {ends}" if ends else ""]))


# What a run reads in place of a file that the program takes care of.
COMPARED = "(The statement of a bank account, or the bill of a credit card. nheww compares it with the ledger by itself: record nothing from it.)"
ASKED_ABOUT = "(The statement of a bank account, or the bill of a credit card. The person only asks about it: answer, and record nothing from it.)"
LONGEST_ASKED = 60_000  # letters of an extrato that somebody asks about and that has no columns


def _only_a_remark(text: str, entries: Iterable[Mapping[str, Any]]) -> str:
    """The reply to a message nobody waits for an answer to, when entries were recorded and nothing
    else was done. Their lines say it all, so "✅ Registrei o almoço." goes, and so does a sentence that
    tells the number, the amount, the category or the payment method again, or the part of it that does. Any other remark stays, and
    so does what is said of an entry that was there already ("já")."""
    told, parties = [], []
    for entry in entries:
        parties.append(html.escape(entry["counterparty"]))
        told += [rf"#\s?{entry['id']}\b", rf"\blançamento {entry['id']}\b"]
        told.append(re.escape(fmt_money(entry["amount"], entry["currency"])) + r"(?!\d)")
        for category in entry["categories"]:
            told.append(rf"\b(?:em|categoria)\s+{re.escape(html.escape(category))}\b")
        if method := METHOD_NAMES.get(entry["method"]):
            told.append(
                rf"\b(?:no|na|em|por|pelo|pela|via|com)\s+(?:cartão de\s+)?{re.escape(method)}\b"
            )
    again = re.compile("|".join(told) or r"(?!)", re.IGNORECASE)

    def repeats(sentence: str) -> bool:
        for party in parties:  # "Energia do Vale" is not the category "Energia"
            sentence = sentence.replace(party, "")
        return again.search(sentence) is not None and not re.search(
            r"\bjá (?:est|tinha|havia|foi|foram)", sentence
        )

    paragraphs = []
    for paragraph in text.split("\n\n"):
        sentences = re.split(r"(?<=\.)\s+", paragraph.strip())
        # "Ficou como gasto do Bruno, que pagou pelo Pix.": what comes after "que" goes, and the rest is kept.
        shorter = [
            re.sub(r", que [^,]*\.$", ".", one) if repeats(one) else one for one in sentences
        ]
        kept = [one for one in shorter if not one.startswith("✅") and not repeats(one)]
        paragraphs.append(" ".join(kept))
    return "\n\n".join(filter(None, paragraphs))


def answered_before(person: str, pending: Mapping[str, Any]) -> str:
    """For whoever answered a question that was settled by the time nheww got to the answer."""
    first = pending["settled_by"]
    who = "Você já tinha respondido" if first == person else f"{first} respondeu primeiro"
    if pending["status"] == "discarded":
        return f"⚠️ {who}, {person}, e o lançamento foi descartado."
    return (
        f"⚠️ {who}, {person}, e o lançamento já está registrado. "
        "Se tiver algo errado, me diga que eu corrijo."
    )


def answered_first(person: User, first: User | None) -> str:
    """For whoever answered a question of a conferência after somebody else."""
    if first is None:
        return MSG_ASKED_NO_MORE
    who = (
        "Você já tinha respondido" if first.id == person.id else f"{first.name} respondeu primeiro"
    )
    return f"⚠️ {who}, {person.name}. Se tiver algo errado, me diga que eu corrijo."


def answer_taken(done: Answered, left: int) -> str:
    """What an answer in words came to, and how many questions are left. Without a word of the lançamento, which may be erased."""
    count = len(done.recorded)
    if count:
        said = "✅ Anotei." if count == 1 else f"✅ Anotei as {count} movimentações."
    elif done.left:
        said = "✅ Certo, não vou registrar."
    else:
        said = "Certo, não é o que perguntei. Mas ainda não sei o que foi."
    if not left:
        return f"{said} Era a última pergunta."
    return f"{said} " + ("Falta 1 pergunta." if left == 1 else f"Faltam {left} perguntas.")


# Said to the model when the program had stopped in the middle of a run.
INTERRUPTED = (
    "You were interrupted while you worked on the new message. The entries made in this "
    "conversation that it reports, and what was put into metas, are already recorded from it, and people have not been told yet: "
    "do not record them again. Do only what is left of the message."
)

MADE_BEFORE = (
    "Before you were interrupted, you had also done this, because the new message asks for it:\n{}\n"
    "It is done, and what you see of it has that change already: do not do it again. The system says so in the chat."
)

CREDITS = "credits"  # the jobs row that remembers a hold across restarts: "out" or "ok"
# What the model is asked while the queue is held and empty, only to learn whether it answers.
PROBE = 'Answer with the JSON object {"ok": true} and nothing else.'


class _CutShort(OutOfCredits):
    """Credits ended after the run had saved something: the event is finished, not run again."""


def _marked(change: Change) -> str:
    return f"✅ {html.escape(change.line, quote=False)}"


def _with_changes(message: str, changes: Sequence[Change]) -> str:
    if not changes:
        return message
    done = "\n".join(f"• {html.escape(change.line)}" for change in changes)
    return f"{message}\n\nO que já foi feito:\n{done}"


# Nothing is written to the ledger without people being shown it: every entry a run recorded,
# changed or restored goes into the conversa under the reply, whatever the model wrote. A new
# entry's own line is all the confirmation it needs; after a change, or when nheww was called, one
# of these stands above when the model wrote nothing.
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


class _TryLater(Exception):
    """The event stays in the queue, and is worked on again when its time comes."""


class NotClear(Exception):
    """Somebody answered a question of a conferência with words that do not say what it was."""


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
        """Without a model (only in dev mode, without its key) people write to each other, and
        whoever calls nheww is told that it is unavailable."""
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
        self.router = Router(store, llm, settings.thread_minutes)
        self.conferencias = Conferencias(store)
        self.reconciling = Reconciling(store)
        self.contas = Contas(store)
        self.readings = Readings(store, files)
        self._reading: asyncio.Task | None = None
        self._read_again = False
        # When the model may be asked again about an extrato that is being read, as `think_at` is of a conferência.
        self.read_at: datetime | None = None
        self._unanswered = 0
        self._comparing: asyncio.Task | None = None
        self._compare_again = False
        self._thinking: asyncio.Task | None = None  # the model, about movimentos
        # When a conferência may ask the model again after it did not answer. None: now.
        self.think_at: datetime | None = None
        self._failed = 0  # how often in a row it did not
        self.relatorios = Relatorios(store)
        self._telling: asyncio.Task | None = None
        self._tell_again = False
        # What was told may be what a conferência misses.
        store.db.on_ledger.append(self.compare)
        # One lock per person: a person's events are worked one at a time, in order, while
        # other people's are worked at the same moment.
        self._lines: dict[int, asyncio.Lock] = {}
        # And one per thread: two people may answer the same question at the same moment.
        self._threads: WeakValueDictionary[int, asyncio.Lock] = WeakValueDictionary()
        self._credits = asyncio.Lock()  # the hold begins and ends once, whoever notices first
        self._background: set[asyncio.Task] = set()  # lines restarted when a hold ends
        self._attending: set[asyncio.Task] = set()  # messages taken in and worked on by themselves
        self._stopping = False
        self._busy: set[int] = set()  # the people whose events are being worked on now
        # The model answered neither step for the last message nobody had addressed to nheww, and
        # people were told. The next ones without a number in them are not worth saying it again.
        self._told_unread = False
        # Called when a thread starts waiting or the queue is held, so the scheduler can
        # recompute when it has to look again.
        self.on_wait: Callable[[], None] = lambda: None
        self.may_begin = (
            True  # nobody knows when the conferência begins by itself: `begin_alone` has to look
        )
        # Called when a message was deleted, so that the scheduler erases its files.
        self.on_withdrawn: Callable[[], None] = lambda: None
        # The messages being worked on, by place, and those of them that were deleted since.
        self._at: dict[int, asyncio.Task] = {}
        self._withdrawn: set[int] = set()
        # Called once when the credits run out, with the place in the conversa that says so.
        self.on_hold: Callable[[int | None], None] = lambda place: None
        self._held: bool | None = None  # None = not read from the database yet

    # --- entry points ----------------------------------------------------------------------------

    async def start(self) -> None:
        """Pick up where the last run stopped: whatever is still in the queue. Never raises.

        If nheww was ended in the middle of some events, one of them may have done it. They come
        first, one at a time, so that it does not take the others with it again."""
        try:
            for user_id in await self.store.interrupted_users():
                await self._work_line(user_id, only_first=True)
        except Exception:
            log.exception("could not take up what was interrupted")
        for event in self.store.left_untold():
            await self._abandon(event)
        self.compare()
        self.read()
        await self.drain()

    async def receive(self, ev: Inbound) -> tuple[int, bool]:
        """Take in a message or a tap, and work on it after returning: whoever sent it does not
        wait. -> its place in the conversa (of a tap, the item it is on), and False if it was
        already there. Raises TooLate for a tap that no longer counts."""
        queued = await self.store.receive(ev)
        if queued is None:
            return await self.store.place_of(ev), False
        place = await self.store.place_of(ev) if ev.button else queued.message_id
        task = asyncio.create_task(self._attend(ev, queued))
        self._attending.add(task)
        task.add_done_callback(self._attending.discard)
        return place, True

    def withdraw(self, place: int, person: int) -> None:
        """Whoever wrote a message deletes it for everyone (deletion.py). nheww does not begin with
        it any more, and stops where it is if it had begun."""
        left = deletion.delete(self.store, place, person)
        if left is not None:
            if place in self._at:
                self._withdrawn.add(place)
                self._at[place].cancel()  # _work goes on from there
            elif left["thread_id"] is not None:  # it had waited in the middle for credits
                task = asyncio.create_task(self._abandon(left))
                self._attending.add(task)
                task.add_done_callback(self._attending.discard)
        self.on_withdrawn()
        self._look_when()

    async def handle(self, ev: Inbound) -> None:
        """Take in one message or tap, and work that person's line. Never raises."""
        if not (ev.text.strip() or ev.attachments or ev.button):
            return
        try:
            queued = await self.store.receive(ev)
        except TooLate:
            return
        except Exception:
            log.exception("could not take in an inbound event")
            await self._say(MSG_ERROR, person=ev.user_id)
            return
        if queued is None:
            log.info("ignoring message %s of user %s, received before", ev.key, ev.user_id)
            return
        await self._attend(ev, queued)

    async def _attend(self, ev: Inbound, queued: Queued) -> None:
        """Work the line of whoever sent this. Never raises."""
        try:
            if await self.held():
                if await self.store.audio(queued.message_id):
                    await self.store.heard(queued.message_id, "later")
                if await self.router.calls(ev):
                    place = None if ev.button else queued.message_id
                    await self._say(MSG_HELD, person=ev.user_id, reply_to=place)
                return
        except Exception:
            log.exception("could not look at an inbound event")
        await self._work_line(ev.user_id)
        await self._settled()

    async def idle(self) -> None:
        """Until every message that was taken in has been dealt with."""
        while self._attending:
            tasks = list(self._attending)
            await asyncio.gather(*tasks, return_exceptions=True)
            self._attending.difference_update(tasks)  # as in _settled

    async def stop(self, grace: float) -> None:
        """nheww is stopping: no other event is begun, and the ones being worked on have `grace`
        seconds to end. One that does not is still in the queue at the next start."""
        self._stopping = True
        if tasks := self._attending | self._background:
            _, late = await asyncio.wait(tasks, timeout=grace)
            for task in late:
                task.cancel()
            await asyncio.gather(*late, return_exceptions=True)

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
                f"{gone['until'].astimezone(self.settings.tz):%H:%M}",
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

    def compare(self) -> None:
        """Have the conferência that runs, if one does, go on by itself with what there is to do now."""
        self._compare_again = self.may_begin = True
        if self._thinking is not None:
            # Not now: this may be in the middle of a transaction.
            asyncio.get_running_loop().call_soon(self._think_no_more)
        if self._comparing is None and not self._stopping:
            try:
                asyncio.get_running_loop()
            except RuntimeError:
                return  # a script, and not the program
            self._comparing = task = asyncio.create_task(self._compare())
            self._attending.add(task)
            task.add_done_callback(self._attending.discard)

    def _think_no_more(self) -> None:
        """Its conferência was undone or ended: the next one does not wait for an answer that nobody needs."""
        if self._thinking is not None and not self.store.db.value(
            "SELECT 1 FROM conferencias WHERE step = 'comparing'"
        ):
            self._thinking.cancel()

    async def think_again(self) -> None:
        """The time of `think_at` has come."""
        self.think_at = None
        self.compare()

    async def _compare(self) -> None:
        """Never raises. It comes to an end: what changes the ledger while it is at it is looked at again, and
        when nothing is certain any more it changes nothing."""
        try:
            while self._compare_again and not self._stopping:
                self._compare_again = False
                await self.reconciling.compare(
                    self._think if self.available else None,
                    later=await self.held() or self.think_at is not None,
                )
        except OutOfCredits:
            await self._hold()  # _release takes it up again
        except NoAnswer:
            if self._failed <= len(THINK_AGAIN):
                pause = timedelta(minutes=THINK_AGAIN[self._failed - 1])
                self.think_at = self.store.db.clock() + pause
                self.on_wait()
            else:
                self._failed = 0
                try:
                    await self.reconciling.give_up()
                    self._compare_again = True
                except Exception:
                    log.exception("a conferência could not leave the rest to people")
        except Exception:
            log.exception("a conferência stopped on an unexpected error")
        finally:
            self._comparing = None
            if self._compare_again:
                self.compare()  # what changed while this one ended

    def read(self) -> None:
        """Have the extratos that wait to be read read, apart from the messages."""
        self._read_again = True
        if self._reading is None and not self._stopping:
            try:
                asyncio.get_running_loop()
            except RuntimeError:
                return  # a script, and not the program
            self._reading = task = asyncio.create_task(self._read_extratos())
            self._attending.add(task)
            task.add_done_callback(self._attending.discard)

    async def read_on(self) -> None:
        """The time of `read_at` has come."""
        self.read_at = None
        self.read()

    async def _read_extratos(self) -> None:
        """Never raises. What was read is kept part by part, and it goes on from there."""
        try:
            while self._read_again and not self._stopping:
                self._read_again = False
                if self.available and self.read_at is None and not await self.held():
                    await self.readings.read(self.llm, self._asked)
        except OutOfCredits:
            await self._hold()  # _release takes it up again
        except NoAnswer:
            if self._unanswered <= len(THINK_AGAIN):
                pause = timedelta(minutes=THINK_AGAIN[self._unanswered - 1])
                self.read_at = self.store.db.clock() + pause
                self.on_wait()
            else:
                self._unanswered = 0
                try:
                    await self.readings.give_up()
                    self._read_again = True
                except Exception:
                    log.exception("the reading of an extrato could not be given up")
        except Exception:
            log.exception("the reading of an extrato stopped on an unexpected error")
        finally:
            self._reading = None
            if self._read_again:
                self.read()
            else:
                self._look_when()  # one that waited for this may begin by itself

    def tell(self) -> None:
        """Have the relatórios that are due told, apart from the messages."""
        self._tell_again = True
        if self._telling is None and not self._stopping:
            self._telling = task = asyncio.create_task(self._tell())
            self._attending.add(task)
            task.add_done_callback(self._attending.discard)

    async def _tell(self) -> None:
        """Never raises. One after the other: which are due is decided at once, so that one of 23:59 still comes when the one
        before it took a while."""
        try:
            while self._tell_again and not self._stopping:
                self._tell_again = False
                if not self.available or await self.held():
                    return  # _release takes it up again
                for due in self.relatorios.due():
                    if self._stopping:
                        return
                    await self._tell_one(due)
        except OutOfCredits:
            await self._hold()
        except Exception:
            log.exception("a relatório stopped on an unexpected error")
        finally:
            self._telling = None
            if self._tell_again:
                self.tell()

    async def _tell_one(self, due: Due) -> None:
        """It comes once: what it says is written together with that it came. Whoever pauses, changes or removes it until then is
        obeyed. Raises OutOfCredits."""
        tries = due.tries
        while (one := self.relatorios.still(due)) is not None:
            if tries >= MOST_TRIES:  # the last one may have ended nheww
                await self._not_told(due, one, MSG_NOT_TOLD)
                return
            if await self.over_the_limit():
                await self._not_told(due, one, MSG_NOT_TOLD_LIMIT)
                return
            self.relatorios.begin(due)
            tries += 1
            writer = await self.store.person(one.writer_id)
            assert writer is not None  # noqa: S101 - nobody is ever deleted
            at = due.at.astimezone(self.settings.tz)
            about = period(one.when.every, at.date())
            asked = Asked(one.asks, one.when.every, about, writer, at)
            try:
                text = await tell(self.store, self.settings, self.llm, asked)
            except (OutOfCredits, asyncio.CancelledError):
                self.relatorios.begin(due, -1)
                raise
            except Exception as exc:
                log.warning("a relatório could not be made: %s", type(exc).__name__)
                until = self.store.db.clock() + timedelta(minutes=THINK_AGAIN[tries - 1])
                if tries < MOST_TRIES and until.astimezone(self.settings.tz).date() == at.date():
                    self.relatorios.put_off(due, until)
                    self.on_wait()
                    return
                tries = MOST_TRIES
                continue
            with self.store.db.transaction():
                now = self.relatorios.still(due)
                if now is not None and now.revision == one.revision:
                    # A thread, for a reply to it to be about it.
                    thread_id = await self.store.create_thread(one.creator_id)
                    await self.store.clear_thread(thread_id)
                    said = f"<b>{html.escape(one.name, quote=False)}</b>\n{text}"
                    place = await self.conversa.say(said, thread_id=thread_id)
                    self.relatorios.told(one, place, about)
                    self.relatorios.done(due)
                    return
            tries = 0  # another one than it was

    async def _not_told(self, due: Due, one: Relatorio, message: str) -> None:
        with self.store.db.transaction():
            await self.conversa.say(message.format(html.escape(one.name, quote=False)))
            self.relatorios.done(due)

    async def try_relatorio(self, asks: str, when: When, person: User) -> str:
        """What it would say if it came now, for whoever wrote it alone. Raises OutOfCredits, telling.NothingSaid, and whatever the
        model's client raises."""
        now = self.store.db.clock().astimezone(self.settings.tz)
        about = period(when.every, now.date())
        asked = Asked(asks, when.every, about, person, now, trying=True)
        return await tell(self.store, self.settings, self.llm, asked)

    async def _asked[T](
        self, name: str, attachment: int, call: Callable[[Spent], Awaitable[T]]
    ) -> T:
        """A question about an extrato that is being read: a run of its own, with no thread."""
        spent, error = Spent(), None
        try:
            came = await call(spent)
        except OutOfCredits:
            error = "out of credits"
            raise
        except Exception as exc:
            log.warning("the model did not read a part of an extrato: %s", type(exc).__name__)
            error, self._unanswered = type(exc).__name__, self._unanswered + 1
            raise NoAnswer from exc
        finally:
            await self.store.add_run(
                None,
                steps=spent.steps,
                tool_calls=spent.steps,
                prompt_tokens=spent.prompt_tokens,
                completion_tokens=spent.completion_tokens,
                error=error,
            )
        self._unanswered = 0
        # Nothing of what it says: people may erase it later.
        about = {"attachment": attachment, "refused": spent.refused}
        await self.store.audit(None, None, name, about, True, "")
        return came

    async def _think(self, part: Part) -> dict[int, Answer]:
        """The model says what a few movimentos of an extrato are. A run of its own, with no thread."""
        done, error = Settled(), None
        try:
            self._thinking = asyncio.ensure_future(settle(self.llm, part, done))
            await asyncio.wait([self._thinking])
            if self._thinking.cancelled():
                error = "not needed any more"
                return {}
            self._thinking.result()
        except asyncio.CancelledError:
            self._thinking.cancel()
            raise
        except OutOfCredits:
            error = "out of credits"
            raise
        except Exception as exc:
            error, self._failed = type(exc).__name__, self._failed + 1
            log.warning("the model did not say what the movimentos of an extrato are: %s", error)
            raise NoAnswer from exc
        finally:
            self._thinking = None
            await self.store.add_run(
                None,
                steps=done.steps,
                tool_calls=done.steps,
                prompt_tokens=done.prompt_tokens,
                completion_tokens=done.completion_tokens,
                error=error,
            )
        self._failed = 0
        # By number alone: what people have erased later must not be in here.
        numbers = {"movimentos": sorted(done.answers), "refused": done.refused}
        await self.store.audit(None, None, settling.NAME, numbers, True, "")
        return done.answers

    async def explain(
        self,
        doubt: int,
        words: str,
        person: User,
        *,
        alone: bool = False,
        then: Callable[[Answered], Awaitable[None]] | None = None,
    ) -> Answered | None:
        """Somebody answers a question of a conferência in their own words: the model says what they mean, and it is done. None: they
        are about something else, and nothing was. `then`: as in Reconciling.answer_in_words. Raises NotClear, OutOfCredits, whatever
        the model's client raises, and what Reconciling.answer does."""
        asks = await self.reconciling.asks(doubt, words, alone=alone)
        if asks.by_tap:
            raise NotClear
        done, error = Understood(), None
        try:
            await understand(self.llm, asks, person.name, words, done)
        except Exception as exc:
            error = "out of credits" if isinstance(exc, OutOfCredits) else type(exc).__name__
            raise
        finally:
            await self.store.add_run(
                None,
                steps=done.steps,
                tool_calls=done.steps,
                prompt_tokens=done.prompt_tokens,
                completion_tokens=done.completion_tokens,
                error=error,
            )
        shown = [one.id for one in asks.movimentos]
        numbers = {"movimentos": shown, "answers": None if done.said is None else len(done.said)}
        await self.store.audit(None, person.id, answering.NAME, numbers, bool(done.said), "")
        if done.said is None:
            return None
        if not done.said:
            raise NotClear
        return await self.reconciling.answer_in_words(
            doubt, done.said, person.id, shown=shown, alone=alone, then=then
        )

    # --- the queue -------------------------------------------------------------------------------

    async def _work_lines(self) -> None:
        """Work every person's line, all at the same time. Never raises."""
        try:
            people = await self.store.queued_users()
        except Exception:
            log.exception("could not read who is waiting in the queue")
            return
        await asyncio.gather(*(self._work_line(user_id) for user_id in people))

    async def _work_line(
        self, user_id: int, *, attempt: bool = False, only_first: bool = False
    ) -> None:
        """Work one person's events, oldest first, until none is left or the model has no
        credits. While the queue is held nothing is started, unless this is the `attempt` that
        finds out whether the model answers again. `only_first`: one event and no more. Never raises."""
        async with self._lines.setdefault(user_id, asyncio.Lock()):
            try:
                while not self._stopping and (attempt or not await self.held()):
                    job = await self.store.next_queued(user_id)
                    if job is None or not await self._work(job) or only_first:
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
            if await self.store.audio(job["message_id"]):
                await self.store.heard(job["message_id"], "failed")
                await self._tidy()
            if await self.router.calls(Inbound.from_queue(job)) or self.store.made(
                job["message_id"]
            ):
                await self._fail(job, MSG_NO_MODEL)
            else:
                await self.store.leave(job["id"], "no-model", self._deadline(), status="failed")
            return True
        if job["begun"] >= MOST_BEGUN:
            log.error("queued event %s ended nheww %s times: given up", job["id"], job["begun"])
            await self._fail(job, MSG_GIVEN_UP)
            return True
        # Before anything else, because it may be the last thing nheww does. Whatever leaves the
        # event in the queue without ending nheww takes it back.
        await self.store.begin(job["id"])
        try:
            try:
                # In a task of its own, which `withdraw` can end.
                self._at[job["message_id"]] = asyncio.create_task(self._process(job))
                await self._at[job["message_id"]]
            finally:
                del self._at[job["message_id"]]
                await self._working(job["user_id"], False)
        except _TryLater:
            await self.store.begin(job["id"], -1)
            return True
        except asyncio.CancelledError:
            mine = cast(asyncio.Task, asyncio.current_task())
            if job["message_id"] not in self._withdrawn or mine.cancelling():
                await self.store.begin(job["id"], -1)
                raise  # nheww is stopping
            await self._abandon(job)
            return True
        except _CutShort:
            await self._hold()
            return False
        except OutOfCredits:
            await self.store.begin(job["id"], -1)
            await self._hold()  # the event stays queued, with whatever stage it reached
            return False
        except PerceptionError as exc:
            await self._fail(job, str(exc))  # an attachment that cannot be read: say why
            return True
        except Exception:
            log.exception("could not process queued event %s", job["id"])
            await self._fail(job, MSG_ERROR)
            return True
        finally:
            self._withdrawn.discard(job["message_id"])
        await self.store.finish_queued(job["id"])
        return True

    async def _abandon(self, job: dict) -> None:
        """A message was deleted while nheww worked on it. What was recorded by then stays, and is
        shown; otherwise it is as if it had never been written. Never raises."""
        if job["thread_id"] is None:
            return
        try:
            async with self._alone_in(job["thread_id"]):
                with self.store.db.transaction():
                    recorded = await self.store.unshown_entries(job["thread_id"])
                    for entry in recorded:
                        await self.conversa.show_entry(
                            entry["id"],
                            "registrado",
                            person=job["user_id"],
                            thread_id=job["thread_id"],
                            whole=entry.get("installment") is None,
                        )
                    if not recorded and not self.store.made(job["message_id"]):
                        await self.store.reopen_answered_in(job["message_id"])
                    await self._settle(job)
        except Exception:
            log.exception("could not leave the work on a deleted message")

    async def _fail(self, job: dict, message: str) -> None:
        """An event that comes to nothing: people are told why, and shown what it had recorded."""
        thread_id, user_id = job["thread_id"], job["user_id"]
        async with self._ending(job, "failed"):
            await self.store.forget_pages(job["message_id"])
            place = None if job["routed_by"] == "button" else job["message_id"]
            await self._say(message, person=user_id, thread_id=thread_id, reply_to=place)
            if thread_id is not None:
                for entry in await self.store.unshown_entries(thread_id):
                    await self.conversa.show_entry(
                        entry["id"],
                        "registrado",
                        person=user_id,
                        thread_id=thread_id,
                        whole=entry.get("installment") is None,
                    )
                await self._settle(job)

    @asynccontextmanager
    async def _ending(self, job: dict, status: str = "done") -> AsyncIterator[None]:
        """What an event came to is said and its thread settled in here, and the event is finished
        with it: all of it or, if the program stops in the middle, none. Nothing in here may wait
        for anything but the database (see Database.transaction). `status` is "failed" whenever people are told
        to send the message again: the same file is a new message then (Store.came_again)."""
        with self.store.db.transaction():
            await self.store.finish_queued(job["id"], status)
            yield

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
            self.on_hold(await self._say(MSG_NO_CREDITS))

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
        self.compare()
        self.read()
        self.tell()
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

        ev = await self._hear(job, ev)
        glanced: dict[int, Reading | PerceptionError] = {}
        if job["thread_id"] is None and await self._extrato(job, ev, user, glanced):
            return

        # Known without the model, so that someone who called nheww sees at once that it noticed.
        called = await self.router.calls(ev)
        if called or job["thread_id"] is not None:
            await self._working(user.id, True)
        # An event that has its thread was stopped after the first step.
        stopped = job["thread_id"] is not None
        if not stopped:
            attempt = await self.held()
            # nheww waited for an answer until the message arrived, however long it was in the queue.
            route = await self.router.route(user, ev, job["message_id"], job["received_at"])
            if route.by == "model":
                self._told_unread = False
            if route.asked is not None:
                await self._working(user.id, True)
                if await self._answered(job, ev, user, route.asked, route.by, route.tokens):
                    if attempt:
                        await self._release()
                    return
                route = replace(
                    route, asked=None, by="reply-elsewhere" if route.by == "reply" else route.by
                )
            if route.quiet:
                await self.store.leave(job["id"], route.by, self._deadline(), route.tokens)
                log.info(
                    "event %s: left alone (%s) tokens=%s+%s", job["id"], route.by, *route.tokens
                )
                if attempt and route.by == "model":
                    await self._release()  # the model answered: whatever held the queue is over
                return
            with self.store.db.transaction():
                thread_id = route.thread_id
                if thread_id is None:
                    thread_id = await self.store.create_thread(user.id)
                else:
                    await self.store.resume_thread(thread_id)
                await self.store.set_route(job["id"], thread_id, route.flag, route.by, route.tokens)
            job.update(thread_id=thread_id, route=route.flag, routed_by=route.by)
            log.info(
                "event %s: %s thread %s (%s) tokens=%s+%s",
                job["id"], route.flag, thread_id, route.by, *route.tokens,
            )  # fmt: skip
            await self._working(user.id, True)
        async with self._alone_in(job["thread_id"]):
            if await self._too_late(job, user):
                return
            before = await self._recorded_before(job) if stopped else []
            hints, target = await self._read(job, ev, glanced)
            if before:
                hints.append(INTERRUPTED)
            await self._read_in_parts(job, ev, user, hints)
            await self._run(job, user, ev, hints=hints, called=called, before=before, target=target)

    async def _answered(
        self, job: dict, ev: Inbound, user: User, doubt: int, by: str, tokens: tuple[int, int]
    ) -> bool:
        """A message that answers a question of a conferência. What it comes to is written with the end of its event. -> False: it
        answers none, and goes on as any other. Raises OutOfCredits."""
        if await self.over_the_limit():
            return False  # the run that follows says so

        async def end(text: str, told: bool = False) -> None:
            await self._working(user.id, False)
            with self.store.db.transaction():
                await self.store.leave(job["id"], by, self._deadline(), tokens)
                if told:  # what it was for is done, and no phone rings for each answer
                    self.store.db.run("UPDATE inbox SET notified = 1 WHERE id = ?1", job["id"])
                await self.conversa.say(text, person=user.id, reply_to=job["message_id"])

        async def done(what: Answered) -> None:
            now = Asking(self.store).now(what.conferencia)
            await end(answer_taken(what, now[2] - now[1] + 1 if now else 0), told=True)

        try:
            return await self.explain(doubt, ev.text, user, then=done) is not None
        except NotClear:
            await end(MSG_NOT_CLEAR)
        except AnsweredBefore as exc:
            first = await self.store.person(exc.by) if exc.by else None
            await end(answered_first(user, first))
        except (Gone, NotOffered):
            await end(MSG_ASKED_NO_MORE)
        return True

    async def _extrato(
        self,
        job: dict,
        ev: Inbound,
        user: User,
        glanced: dict[int, Reading | PerceptionError],
    ) -> bool:
        """Each extrato goes into the conferência, unless the person only asks something about them, and every other file its own
        way. -> whether that was all of the message. `glanced` gets what was read of every other file, which has not to be read again."""
        files = await self.store.attachments(job["message_id"]) if ev.attachments else []
        new = [n for n, kept in enumerate(files) if kept["extracted"] is None]
        mine: list[tuple[dict, Seen, Reading]] = []
        contas = self.contas.all()
        for n in new:
            kept = files[n]
            if kept["taken_for"] is not None:  # it was seen to before a stop
                continue
            await self._working(user.id, True)
            try:
                reading = await self._perceived(kept, ev.attachments[n], glance=True)
            except PerceptionError as exc:
                if kept["format"] == "ofx" and len(files) == 1:
                    raise
                glanced[kept["id"]] = exc
                continue
            seen = Seen("extrato") if reading.extratos else Seen("other")
            if may_be_one(reading) if not reading.extratos else re.search(r"\w", ev.text):
                lines = _lines_of(reading)
                name = kept["name"] or ""
                seen = await recognise(self.llm, lines, name, ev.text, user.name, contas)
                if reading.extratos:  # only the words were in question
                    seen = replace(seen, what="extrato")
            if seen.what == "unsure" and not contas:
                seen = Seen("other")
            if seen.what == "other":
                if reading.whole:
                    glanced[kept["id"]] = reading
                self.store.take_for(kept["id"], "other")
                continue
            mine.append((kept, seen, reading))
        if not mine:
            return False
        if any(seen.asks for _, seen, _ in mine):
            for kept, seen, reading in mine:
                text = await self._to_ask_about(kept, seen, reading, ev)
                with self.store.db.transaction():
                    self.store.take_for(kept["id"], "question")
                    await self.store.keep_readings([(kept["id"], text, None)])
            return False
        alone = len(mine) == len(files)
        limit = await self.over_the_limit()
        # What was written is about all the files it came with, whatever was made of the words with each.
        leave_out = ev.text if any(seen.leaves_out for _, seen, _ in mine) else ""
        with self.store.db.transaction():
            wrong = []
            for kept, seen, reading in mine:
                if limit and (leave_out or not reading.extratos):
                    wrong.append(MSG_LIMIT)
                else:
                    several = len(mine) > 1
                    wrong.append(self._take(kept, seen, reading, job["message_id"], user, leave_out, several))  # fmt: skip
                if not self.store.db.value(
                    "SELECT extracted IS NOT NULL FROM attachments WHERE id = ?1", kept["id"]
                ):
                    self.store.db.run(
                        "UPDATE attachments SET extracted = ?2 WHERE id = ?1", kept["id"], COMPARED
                    )
            for says in dict.fromkeys(filter(None, wrong)):
                await self.conversa.say(
                    says, person=user.id, reply_to=job["message_id"], notice=not alone
                )
            if alone:
                await self.store.finish_queued(job["id"], "failed" if all(wrong) else "done")
        self.read()
        return alone

    def _take(
        self,
        kept: dict,
        seen: Seen,
        reading: Reading,
        message: int,
        user: User,
        leave_out: str,
        several: bool,
    ) -> str | None:
        """One file goes into the conferência. -> why not, for the person. `several`: it is one of the files of its message."""
        lines = _lines_of(reading)
        wrong = None
        for extrato in reading.extratos or [None]:
            contas: Sequence[Conta] = ()
            cartoes: Sequence[Cartao] = ()
            if extrato is not None:
                says = proposed_of(extrato)
                called = _called(says.bank, says.digits or extrato.ends)
            elif seen.what == "fatura":
                says = proposed_card(lines, seen.bank)
                called = _called(says.bank, says.digits)
            else:
                says = proposed(lines, seen.bank)
                called = _called(says.bank, last_four(says.number))
            if says.of == "cartao":
                digits = [says.digits] if says.digits else []
                if extrato is None:
                    digits = every_card(lines)
                cartoes = which_cartoes(
                    digits, says.bank, Cartoes(self.store).all(), self.contas.all()
                )
            if extrato is not None and extrato.currency != "BRL":
                name = html.escape(kept["name"] or "", quote=False)
                wrong = MSG_ABROAD.format(f"O arquivo {name}" if several and name else "Este arquivo")  # fmt: skip
                continue
            if says.of == "cartao":
                pass
            elif extrato is not None:
                contas = self.contas.of_extrato(extrato) or [
                    one for one in self.contas.of_bank(extrato) if not one.given.number
                ]
            else:
                every = self.contas.all()
                contas = which_contas(lines, seen, every)
                if not contas and not called:
                    contas = every  # nothing tells: people do
            self.readings.take(
                kept["id"],
                person=user.id,
                reply_to=message,
                may_be=[one.id for one in cartoes or contas],
                proposed=says,
                sure=seen.what != "unsure",
                called=called,
                leave_out=leave_out,
                extrato=extrato,
            )
        return wrong

    async def _to_ask_about(self, kept: dict, seen: Seen, reading: Reading, ev: Inbound) -> str:
        """An extrato as a run reads it that answers a question about it, added up by the program where that can be."""
        if reading.extratos:
            return f"{ASKED_ABOUT}\n{reading.text}"
        if not reading.whole:
            attachment = Attachment(kept["kind"], kept["file"], format=kept["format"])
            reading = await self._perceived(kept, attachment)
        found, contas = reading.document, self.contas.all()
        if found is not None and any(found.cells):
            rows = [
                Row(
                    n,
                    place,
                    hidden(text, contas),
                    tuple(hidden_in_cells(cells[1], contas)),
                    cells[0] or None,
                )
                for n, ((place, text), cells) in enumerate(
                    zip(found.lines, found.cells, strict=True), 1
                )
                if cells
            ]
            sent = self.store.db.today()
            read = await columns.read_table(self.llm, rows, Year(None, None, sent), Spent())
            if read is not None and read.found:
                extrato = columns.as_extrato(read, seen.bank)
                return f"{ASKED_ABOUT}\n{extrato.in_words()}"
        lines = "\n".join(hidden(line, contas) for line in _lines_of(reading))
        return f"{ASKED_ABOUT}\n{lines[:LONGEST_ASKED]}"

    async def _perceived(
        self, kept: dict, attachment: Attachment, *, glance: bool = False
    ) -> Reading:
        names = [user.name for user in await self.store.people()]
        before = ReadBefore(
            await self.store.pages_read(kept["id"]), partial(self.store.keep_page, kept["id"])
        )
        reading = await perceive(self.llm, self.files, attachment, names, before, glance=glance)
        if not reading.extratos:
            return reading
        contas = self.contas.all()
        extratos = [without_numbers(one, contas) for one in reading.extratos]
        text = "\n\n".join(one.in_words() for one in extratos)
        return replace(reading, text=text, extratos=extratos)

    # --- what a person says of an extrato that is being read ---

    def is_extrato(self, reading: int, yes: bool) -> None:
        """Somebody says whether a file is an extrato. Raises Gone, and Settled."""
        if yes:
            self.readings.is_one(reading)
            self.read()
            return
        person = self.readings.is_none(reading)
        task = asyncio.create_task(self._work_line(person))
        self._attending.add(task)
        task.add_done_callback(self._attending.discard)

    def is_of(self, reading: int, conta: int | None) -> None:
        """Somebody says which conta, or which cartão, it is of; None: of none of those. Raises Gone, and Settled."""
        self.readings.is_of(reading, conta)
        self.read()

    def proposed(self, reading: int) -> Proposed:
        """What the file says, for the form of a new conta or cartão. Raises Gone, and Settled."""
        return self.readings.proposed(reading)

    def registered(self, conta: int, reading: int | None = None) -> None:
        """As Readings.registered: in the transaction that registers the conta."""
        self.readings.registered(conta, reading)
        self.read()

    def card_registered(self, cartao: int, reading: int | None = None) -> None:
        self.readings.card_registered(cartao, reading)
        self.read()

    def discard_reading(self, reading: int, person: str) -> None:
        """Somebody does not want this file to be compared. Raises Gone."""
        self.conferencias.leave_reading(reading, conferencias.discarded(person))
        self.read()

    def discard_extrato(self, extrato: int, person: str) -> None:
        """Nor this one, that is read. Raises Gone, and Begun."""
        self.conferencias.leave_out(extrato, person)
        self._look_when()

    def go_on_with(self, extrato: int) -> None:
        """Compare this one in spite of its sum. Raises Gone."""
        self.conferencias.go_on_with(extrato)
        self._look_when()

    def _look_when(self) -> None:
        self.may_begin = True
        self.on_wait()

    async def begin_alone(self, now: datetime) -> datetime | None:
        """Begin the conferência that has got no other file for ten minutes, unless it waits for something else. -> when to look again;
        None: there is none, or whatever it waits for tells (`on_wait`)."""
        self.may_begin = False
        found = self.conferencias.due()
        if found is None:
            return None
        number, at = found
        if now < at:
            return at
        if await self.over_the_limit():
            tomorrow = now.astimezone(self.settings.tz).date() + timedelta(days=1)
            return datetime(tomorrow.year, tomorrow.month, tomorrow.day, tzinfo=self.settings.tz)
        try:
            self.conferencias.begin(number)
        except (Gone, Unread):  # it changed meanwhile
            pass
        return None

    async def _hear(self, job: dict, ev: Inbound) -> Inbound:
        """The message as if its audio had been written. Raises PerceptionError when it comes to
        nothing, and _TryLater."""
        message_id = job["message_id"]
        audio = await self.store.audio(message_id)
        if audio is None:
            return ev
        if audio["heard"] in (None, "later"):
            state, words = "heard", ""
            try:
                words = await hear(self.llm, self.files, audio["file"])
                state = "heard" if words else "nothing"
            except OutOfCredits:
                if audio["heard"] is None:
                    await self.store.heard(message_id, "later")
                raise
            except PerceptionError:
                state = "failed"
            except Exception as exc:
                log.warning("could not transcribe an audio: %r", exc)
                if job["tries"] < len(AUDIO_PAUSES):
                    with self.store.db.transaction():
                        await self.store.heard(message_id, "later")
                        await self.store.try_later(
                            job["id"], self.store.db.clock() + AUDIO_PAUSES[job["tries"]]
                        )
                    self.on_wait()
                    raise _TryLater from exc
                state = "failed"
            await self.store.heard(message_id, state, words or None)
            await self._tidy()
            audio.update(heard=state, words=words)
        if audio["heard"] != "heard":
            raise PerceptionError(NOT_HEARD if audio["heard"] == "nothing" else NOT_TRANSCRIBED)
        return replace(ev, text=audio["words"], attachments=[])

    async def _tidy(self) -> None:
        """What was listened to is not kept. If it cannot be erased now, the next `tidy` does."""
        try:
            await self.files.tidy()
        except Exception:
            log.exception("could not erase an audio")

    def _alone_in(self, thread_id: int) -> asyncio.Lock:
        return self._threads.setdefault(thread_id, asyncio.Lock())

    async def _recorded_before(self, job: dict) -> list[dict[str, Any]]:
        """What an attempt that was interrupted had recorded: it is not recorded again."""
        unshown = await self.store.unshown_entries(job["thread_id"])
        return unshown + await self.store.entries_settled_from(job["message_id"])

    async def _too_late(self, job: dict, user: User) -> bool:
        """The message answers a pending entry that someone else's answer settled after it was sent.
        The first one counts: this one changes nothing, and its person is told."""
        if job["route"] != "continuation":
            return False
        place, tapped = job["message_id"], job["routed_by"] == "button"
        pending = await self.store.pending_of(job["thread_id"])
        if tapped:
            pending = [one for one in pending if one["id"] == await self.store.answers(place)]
        if any(one["status"] == "open" or one["settled_from"] == place for one in pending):
            return False
        if not tapped and any(
            question["pending_id"] is None
            for question in await self.store.open_questions(job["thread_id"])
        ):
            return False
        settled = [one for one in pending if one["settled"] > place]
        if not settled:
            return False
        await self._working(user.id, False)
        last = max(settled, key=lambda one: one["settled"])
        await self._last_word(job, answered_before(user.name, last), None if tapped else place)
        return True

    async def _read(
        self, job: dict, ev: Inbound, glanced: Mapping[int, Reading | PerceptionError]
    ) -> tuple[list[str], int | None]:
        """Read the attachments of a message that were not read yet; returns notices for the
        run, and the pending entry the message answers, when that is certain. What was read is kept for all of them at once: if one cannot be read, the person
        is told why and can simply send the message again."""
        message_id = job["message_id"]
        attachments = await self.store.attachments(message_id) if ev.attachments else []
        if any(kept["extracted"] is None for kept in attachments):
            readings: list[tuple[int, str, dict | None]] = []
            for number, (kept, attachment) in enumerate(
                zip(attachments, ev.attachments, strict=True), start=1
            ):
                if kept["extracted"] is not None:  # the program takes care of it
                    continue
                try:
                    reading = glanced.get(kept["id"]) or await self._perceived(kept, attachment)
                    if isinstance(reading, PerceptionError):
                        raise reading
                except PerceptionError as exc:
                    if len(attachments) == 1:
                        raise
                    which = f"(Arquivo {number} de {len(attachments)}; não registrei nenhum deles.)"
                    raise PerceptionError(f"{exc} {which}") from exc
                document = reading.document and reading.document.kept()
                readings.append((kept["id"], reading.text, document))
            await self.store.keep_readings(readings)
            attachments = await self.store.attachments(message_id)

        hints: list[str] = []
        for kept in attachments:
            made = await self.store.transactions_for_file(
                kept["file"], message_id, kept["original"]
            )
            if made is None:
                continue
            more = f" and {len(made) - 30} more" if len(made) > 30 else ""
            entries = (
                "Entries already made from it: " + ", ".join(f"#{i}" for i in made[:30]) + more
                if made
                else "No entry stands from it now (none was made, or a person excluded it)"
            )
            hints.append(
                f"Attachment #{kept['id']} is a file that was already sent before. {entries}."
            )
        target = None
        if job["route"] == "continuation":
            # A new message in a thread answers (or supersedes) the question open in it.
            # What was read of a receipt is the model's, and is never shown as somebody's answer.
            # An answer without words is told as "Ana respondeu: com uma foto".
            answer = ev.text.strip() or " ".join(
                dict.fromkeys(
                    f"com {formats.one(kept['kind'], kept['format'])}" for kept in attachments
                )
            )
            target = await self.store.answer_in_words(message_id, answer)
        return hints, target

    async def _read_in_parts(
        self, job: dict, ev: Inbound, user: User, hints: Sequence[str]
    ) -> None:
        """Work through the long documents and the tables of a message, before it is answered: one run per part,
        until every line is accounted for (see documents.py). What was done is in the database
        line by line, so after a stop or a credit hold this goes on from where it was, and
        nothing is recorded twice. Raises OutOfCredits: the event waits, whatever was saved."""
        for document in await self.store.documents(message_id=job["message_id"]):
            if not document.open:
                continue
            if len(document.open) == len(document.lines):  # nothing done in it yet
                if await self.over_the_limit():
                    return  # the run that follows meets the same limit, and says so
                if not document.short:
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
                    await self._run_part(job, user, document, part, ev, hints)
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
        job: dict,
        user: User,
        document: Document,
        part: Sequence[Line],
        ev: Inbound,
        hints: Sequence[str],
    ) -> None:
        """One run on one part of a document. It only acts on the ledger: nothing is said."""
        thread_id = job["thread_id"]
        users = await self.store.people()
        moment = (ev.sent_at or job["received_at"]).astimezone(self.settings.tz)
        toolbox = Toolbox(
            self.store,
            self.settings,
            RunState(thread_id=thread_id, user=user, written_at=moment, document=document.id),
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
            cards=toolbox.cartoes.all(),
            contas=toolbox.contas.all(),
        )
        attempt = await self.held()
        result = await run_agent(
            self.llm,
            DOCUMENT_PROMPT + INSTRUCTIONS,
            context,
            toolbox,
            max_steps=self.settings.max_steps,
            saved=True,  # its reply is read by nobody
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

    async def _outcome(self, message_id: int | None) -> tuple[str, list[dict[str, Any]], str]:
        """What the documents of a message came to, from the database, so that it is said whole
        even when the work was done before a restart: what is said of them, the entries shown
        one by one instead (when they are few), and which were worked through in parts: "o PDF", or ""."""
        blocks: list[str] = []
        shown: list[dict[str, Any]] = []
        documents = (
            await self.store.documents(message_id=message_id) if message_id is not None else []
        )
        for number, document in enumerate(documents, start=1):
            found = [await self.store.as_recorded(i) for i in document.entries()]
            entries = [entry for entry in found if entry is not None]
            few = len(entries) <= FEW
            if few:
                shown += [entry | {"done": "registrado"} for entry in entries]
            which = number if len(documents) > 1 else None
            blocks.append(report(document, [] if few else entries, which))
        said = "\n\n".join(block for block in blocks if block)
        in_parts = [one.words.the for one in documents if len(one.open) < len(one.lines)]
        return said, shown, "os documentos" if len(in_parts) > 1 else "".join(in_parts)

    async def _button(self, job: dict, ev: Inbound, user: User) -> None:
        await self._working(user.id, True)
        async with self._alone_in(job["thread_id"]):
            if await self._too_late(job, user):
                return
            before = await self._recorded_before(job)
            hints = [INTERRUPTED] if before else []
            target = await self.store.answers(job["message_id"])
            await self._run(job, user, ev, hints=hints, before=before, target=target)

    # --- the run ---------------------------------------------------------------------------------

    async def _run(
        self,
        job: dict,
        user: User,
        ev: Inbound,
        *,
        hints: Sequence[str] = (),
        called: bool = True,
        before: Sequence[dict[str, Any]] = (),
        target: int | None = None,
    ) -> None:
        """One agent run on one thread, and the end of the event. Raises OutOfCredits when the
        model could not be paid for and nothing was saved (the caller keeps the event for later).
        `called`: the message gets an answer; otherwise the run may leave it alone. `before`: what
        an attempt that was interrupted had recorded. `target`: the pending entry it answers."""
        thread_id = job["thread_id"]
        # A tap is answered where its question is, and quotes nothing.
        tapped = ev.button is not None
        message_id = reply_to = None if tapped else job["message_id"]
        now = self.store.db.clock().astimezone(self.settings.tz)
        users = await self.store.people()
        about_documents, document_entries, in_parts = await self._outcome(message_id)
        made_before = self.store.made(job["message_id"])
        # A long document that was worked through is answered for, whatever its runs added up to.
        if not in_parts and not before and not made_before and await self.over_the_limit():
            await self._working(user.id, False)
            await self._last_word(job, MSG_LIMIT, reply_to, status="failed")
            return

        # The moment of the input: when the message was written or the option tapped, by what
        # the device says; when it arrived, if that is not known. It is what "hoje" and "ontem" are
        # counted from, and when whatever this run records happened, if nobody says, however long the
        # message waited on the phone or in the queue.
        moment = (ev.sent_at or job["received_at"]).astimezone(self.settings.tz)
        run = RunState(
            thread_id=thread_id, user=user, written_at=moment, called=called, before=list(before),
            awaited=not tapped and (called or job["route"] == "continuation"),
            answering=tapped or job["route"] == "continuation",
            message_id=job["message_id"], target=target,
            wordless=bool(ev.attachments) and not ev.text.strip() and not tapped and job["route"] != "continuation",
        )  # fmt: skip
        # An attempt that was interrupted had put these into metas, and shown it.
        run.moved_before = metas.told_in(self.store.db, job["message_id"])
        if run.moved_before and INTERRUPTED not in hints:
            hints = [*hints, INTERRUPTED]
        # What else it had changed (Toolbox._did) has still to be told.
        run.made_before = made_before
        if made_before:
            hints = [*hints, MADE_BEFORE.format("\n".join(f"- {one.line}" for one in made_before))]
        done_before = bool(before or run.moved_before or made_before)
        if ev.attachments:
            run.with_file = True
            run.about = entry_numbers(ev.text) | await self.store.entries_about(
                thread_id, ev.reply_to
            )
        toolbox = Toolbox(self.store, self.settings, run, users)
        toolbox.registered = {"conta": self.registered, "cartao": self.card_registered}
        transcript = await self.store.thread_transcript(thread_id)
        # What this message may be a follow-up of: the subjects settled in the last few minutes,
        # whoever they were with, and the one it replies to. Shown as background, apart from the
        # conversation being answered: what was said, and the entries it was about.
        earlier = []
        threads = await self.store.earlier_threads(thread_id, self.settings.thread_minutes)
        run.earlier = [thread["id"] for thread in threads]
        for thread in threads:
            earlier.append(
                {
                    "at": thread["began"].astimezone(self.settings.tz),
                    "unanswered": thread["status"] == "expired",
                    "messages": await self.store.thread_transcript(thread["id"], EARLIER_MESSAGES),
                    "entries": await self.store.thread_entries(thread["id"]),
                }
            )
        hints = [*hints, *self.relatorios.behind(thread["id"] for thread in threads)]
        # What else was said just before, most of which nheww stayed out of: "foi 45" may be the
        # answer to what the other person asked.
        talk = []
        if message_id is not None:
            shown = [thread_id, *(thread["id"] for thread in threads)]
            talk = [
                said | {"at": said["at"].astimezone(self.settings.tz)}
                for said in await self.store.talk(message_id, TALK, shown)
            ]
        said = said_by_people([*(m for one in earlier for m in one["messages"]), *transcript])
        said = " ".join([said, *(one["text"] or "" for one in talk if one["person"])])
        pending = await self.store.pending_entries()
        here = [one["id"] for one in pending if one["thread_id"] == thread_id]
        fresh = timedelta(minutes=self.settings.thread_minutes)
        own_words = said_by_people(transcript)
        # A tap is about what was tapped, and nothing else.
        run.answerable = (
            {target}
            if tapped and target
            else {
                one["id"]
                for one in pending
                if may_settle(one, written=moment, fresh=fresh, said=own_words)
            }.union(here)
        )
        first = {target} if target else run.answerable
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
            talk=talk,
            called=called,
            pending=listed(pending, first, PENDING_SHOWN),
            pending_count=len(pending),
            thread_id=thread_id,
            answers=target,
            tapped=tapped,
            fixos=previstos.told(self.store.db, moment.date()),
            metas=metas.metas(self.store.db, moment.date()),
            savings=metas.latest(self.store.db, SAVINGS_SHOWN),
            cards=toolbox.cartoes.all(),
            contas=toolbox.contas.all(),
            relatorios=[
                (one, comes and comes.astimezone(self.settings.tz).date())
                for one in self.relatorios.all()
                for comes in [self.relatorios.next(one)]
            ],
        )

        async def record(steps: int, prompt: int, completion: int, error: str | None) -> None:
            await self.store.add_run(
                thread_id,
                steps=steps,
                tool_calls=toolbox.calls,
                prompt_tokens=prompt,
                completion_tokens=completion,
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
                    self.llm, SYSTEM_PROMPT, context, toolbox, max_steps=self.settings.max_steps,
                    saved=done_before or bool(in_parts),
                )  # fmt: skip
            finally:
                await self._working(user.id, False)
        except OutOfCredits:
            if not run.changes and not done_before:
                raise  # nothing happened: the event waits and is run again when credits return
            # Something was saved before the credits ended. Running the event again would
            # save it twice, so it ends here and the person is told what was done.
            await record(0, 0, 0, "out of credits")
            await self._after_failure(
                job, run, MSG_CUT_SHORT, reply_to, about_documents, document_entries
            )
            raise _CutShort from None
        except Exception as exc:
            log.exception("agent run failed")
            await record(0, 0, 0, repr(exc)[:500])
            message = MSG_ERROR
            if (
                job["routed_by"] == "fallback"
                and not called
                and not run.changes
                and not done_before
            ):
                # Neither step was answered: nobody knows whether this was for nheww at all. A
                # number in it may be money, so that is always told; the rest only once.
                message = MSG_UNREAD
                if self._told_unread and not any(char.isdigit() for char in ev.text):
                    await self.store.leave(job["id"], "run", self._deadline(), status="failed")
                    return
                self._told_unread = True
            await self._after_failure(
                job, run, message, reply_to, about_documents, document_entries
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
            (self.store.db.clock() - now).total_seconds(),
        )
        if run.quiet:
            await self.store.leave(job["id"], "run", self._deadline())
            return
        # What was recorded before an interruption is shown now, also when the model said no more
        # of it.
        entries = [entry for entry in document_entries if entry["id"] not in run.entries]
        entries += (await self._recorded_and_changed(run)).values()
        text = to_html(result.text)
        changes = [*(one.change for one in made_before), *run.changes]
        if not run.awaited and not run.outbox and all(c.done == "registrado" for c in changes):
            text = _only_a_remark(text, run.entries.values()) if run.changes else text
        if result.exhausted:
            text = _with_changes(MSG_EMPTY, changes)
        elif not text and in_parts and not result.asked:
            text = MSG_DOCUMENT_READ.format(the=in_parts)
        elif not text and entries and not result.asked:
            # The line of a new entry says it all, unless they called and wait for a word. Whoever
            # tapped an answer sees what came of it on the line they tapped.
            seen = [tapped and await self.store.was_waiting(entry["id"]) for entry in entries]
            if (called and not all(seen)) or any(e["done"] != "registrado" for e in entries):
                text = _saved(entries)
        elif not text and called and any(c.shown for c in changes) and not result.asked:
            text = MSG_MOVED
        elif not text and run.discarded and not tapped:
            text = MSG_DISCARDED
        numbers = {entry["id"] for entry in entries if entry["done"] == "registrado"}
        if message_id is not None:
            for document in await self.store.documents(message_id=message_id):
                numbers.update(document.entries())
        expected = [Change(said_of(one)) for one in previstos.of_transactions(self.store.db, numbers)]  # fmt: skip
        async with self._ending(job, "failed" if result.exhausted else "done"):
            await self._deliver(
                run,
                text,
                reply_to,
                entries=entries,
                about_documents=about_documents,
                others=[*self._to_tell(job["message_id"]), *expected],
            )
            await self._settle(job)

    async def over_the_limit(self) -> bool:
        """Were all the runs of the day used up?"""
        now = self.store.db.clock().astimezone(self.settings.tz)
        midnight = now.replace(hour=0, minute=0, second=0, microsecond=0)
        return await self.store.runs_since(midnight) >= self.settings.daily_run_limit

    async def _after_failure(
        self,
        job: dict,
        run: RunState,
        message: str,
        reply_to: int | None,
        about_documents: str = "",
        document_entries: Sequence[Mapping[str, Any]] = (),
    ) -> None:
        # What was read of a document stays recorded, so it is shown even though the reply failed.
        async with self._ending(job, "failed"):
            await self._show(run, document_entries)
            if about_documents:
                await self._say(
                    about_documents,
                    person=run.user.id,
                    thread_id=run.thread_id,
                    reply_to=reply_to,
                    notice=True,
                )
            changes = [
                *(entry_change("registrado", entry) for entry in run.before),
                *(one.change for one in run.made_before),
                *run.changes,
            ]
            others = self._to_tell(job["message_id"])
            await self._say(
                _with_changes(message, changes),
                person=run.user.id,
                thread_id=run.thread_id,
                reply_to=reply_to,
            )
            await self._show(run, (await self._recorded_and_changed(run)).values())
            await self._tell_of(others, person=run.user.id, thread_id=run.thread_id)
            await self._settle(job)

    async def _recorded_and_changed(self, run: RunState) -> dict[int, dict[str, Any]]:
        """The entries that a message recorded or changed, by number, each with what was done to it: by this run, and by an
        attempt that was interrupted."""
        found = {entry["id"]: entry | {"done": "registrado"} for entry in run.before}
        for one in run.made_before:
            if one.what == "entry" and one.number not in found:
                entry = await self.store.get_transaction(one.number, whole=one.whole)
                if entry is not None:
                    found[one.number] = entry | {"done": one.done}
        for number, entry in run.entries.items():
            found[number] = entry | {"done": found.get(number, entry)["done"]}
        return found

    async def _last_word(
        self, job: dict, message: str, reply_to: int | None, *, status: str = "done"
    ) -> None:
        """An event ends on a fixed message instead of an answer."""
        async with self._ending(job, status):
            await self._say(
                message, person=job["user_id"], thread_id=job["thread_id"], reply_to=reply_to
            )
            await self._settle(job)

    def _deadline(self) -> datetime:
        """Until when a thread waits for its person, if it starts waiting now."""
        return self.store.db.clock() + timedelta(minutes=self.settings.thread_minutes)

    async def _settle(self, job: Mapping[str, Any]) -> None:
        """The work on a thread is over, and whatever an event changed in it that was not told yet is
        told. It is cleared for good, unless a question of nheww's is open in it: then it stays, and is
        forgotten if nobody answers in time, or, with an entry pending, never."""
        where = {"person": job["user_id"], "thread_id": job["thread_id"]}
        for one in self.store.made(job["message_id"]):
            if one.what == "entry":
                await self.conversa.show_entry(one.number, one.done, whole=one.whole, **where)
        await self._tell_of(self._to_tell(job["message_id"]), **where)
        if await self.store.rest_thread(job["thread_id"], self._deadline()):
            self.on_wait()

    def _to_tell(self, message_id: int) -> list[Change]:
        """What a message changed that has no line in the conversa yet. Whoever calls this tells it, in the same transaction."""
        made = self.store.take_made(message_id)
        return [one.change for one in made if one.what not in ("entry", "saving")]

    async def _tell_of(self, changes: Sequence[Change], **where: Any) -> None:
        """The lines of what changed. What has a form opens it, and the rest is said together."""
        if plain := [_marked(change) for change in changes if change.opens is None]:
            await self.conversa.say("\n".join(plain), **where, notice=True)
        for change in changes:
            if change.opens is not None:
                await self.conversa.show_change(_marked(change), change.opens, **where)

    async def _show(self, run: RunState, entries: Iterable[Mapping[str, Any]]) -> None:
        for entry in entries:
            if entry["done"] == "registrado" and await self.store.was_waiting(entry["id"]):
                continue  # its line is where it waited
            await self.conversa.show_entry(
                entry["id"],
                entry["done"],
                person=run.user.id,
                thread_id=run.thread_id,
                whole=entry.get("installment") is None,
            )

    async def _deliver(
        self,
        run: RunState,
        text: str,
        reply_to: int | None,
        *,
        entries: Sequence[Mapping[str, Any]] = (),
        about_documents: str = "",
        others: Sequence[Change] = (),
    ) -> None:
        """Say the answer, then show the `entries` the run saved, what became of the documents of
        the message, its `others` changes and the files, then what a person may exclude or merge, each with
        its button, and last ask the question.

        A question about an entry that is not among those (one that is not recorded yet, or one
        recorded earlier) shows that entry with it.
        """
        to = {"person": run.user.id, "thread_id": run.thread_id}
        files = [item for item in run.outbox if isinstance(item, OutFile)]
        questions = [item for item in run.outbox if isinstance(item, OutQuestion)]
        offers = [item for item in run.outbox if isinstance(item, OutExclusion)]
        if offers and not text:
            text = MSG_OFFERED
        merges = [item for item in run.outbox if isinstance(item, OutMerge)]
        if merges and not text:
            text = MSG_MERGE
        fixos = [item for item in run.outbox if isinstance(item, OutFixo)]
        if fixos and not text:
            text = MSG_FIXO
        removals = [item for item in run.outbox if isinstance(item, OutRemoval)]
        if removals and not text:
            text = MSG_REMOVAL
        forms = [item for item in run.outbox if isinstance(item, OutForm)]
        downloads = [item for item in run.outbox if isinstance(item, OutDownload)]
        moved = run.moved_before or any(change.shown for change in run.changes)
        if not (text or entries or others or about_documents or files or questions or downloads or removals or forms or run.discarded or moved):  # fmt: skip
            text = MSG_EMPTY
        if text:
            await self.conversa.say(text, **to, reply_to=reply_to)
        await self._show(run, entries)
        if about_documents:
            await self.conversa.say(
                about_documents, **to, reply_to=None if text else reply_to, notice=True
            )
        await self._tell_of(others, **to)
        for file in files:
            await self.conversa.show_file(
                file.attachment_id, html.escape(file.caption, quote=False), **to
            )
        await self._show(
            run,
            [
                {"id": o.transaction_id, "done": "a excluir", "installment": o.installment}
                for o in offers
            ],
        )
        for merge in merges:
            await self.conversa.offer_merge(merge.source, merge.target, **to)
        for offer in fixos:
            await self.conversa.offer_fixo(offer, **to)
        for removal in removals:
            await self.conversa.offer_removal(removal, **to)
        for form in forms:
            await self.conversa.show_form(form, **to)
        answered = bool(text or about_documents)
        for link in downloads:
            # Its words are the answer, when there are no others.
            await self.conversa.offer_download(link, **to, reply_to=None if answered else reply_to)
            answered = True
        shown = {entry["id"] for entry in entries} | {o.transaction_id for o in offers}
        said = bool(
            text
            or about_documents
            or files
            or offers
            or merges
            or fixos
            or removals
            or forms
            or downloads
        )
        for item in questions:
            await self.conversa.ask(
                to_html(item.text),
                item.options,
                **to,
                about=item.transaction_id,
                show=item.transaction_id not in shown,
                draft=item.entry,
                pending=item.pending,
                told_at=run.written_at,
                # Asked again of an entry whose line may be far above: seen under the answer too,
                # when that was written. Whoever tapped is looking at the line.
                reply_to=reply_to if item.pending or not said else None,
                new_category=item.new_category,
            )
            said = True

    # --- small helpers ---------------------------------------------------------------------------

    async def _say(self, text: str, **where: Any) -> int | None:
        """Say a fixed message. -> its place. Failures are logged, because this is already the
        fallback path."""
        try:
            return await self.conversa.say(text, **where)
        except Exception:
            log.exception("could not write in the conversa")
            return None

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
