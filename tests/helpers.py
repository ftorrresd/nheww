"""Test doubles: a scripted model, a conversa that records what nheww writes, files in memory."""

from __future__ import annotations

import inspect
import itertools
import json
import re
from collections.abc import Awaitable, Callable
from datetime import UTC, datetime, timedelta, tzinfo
from decimal import Decimal
from typing import Any
from zoneinfo import ZoneInfo

from nheww import exclusion, printed
from nheww.contas import Contas, Given
from nheww.conversa import StoredConversa
from nheww.files import page_of
from nheww.llm import Balance, ToolCall, Turn
from nheww.models import Device, User
from nheww.recognising import INSTRUCTIONS as RECOGNISE
from nheww.store import Store
from nheww.text import entry_card

# The people of the test household, in the order the fixtures let them in.
ANA = User(1, "Ana")
BRUNO = User(2, "Bruno")
CARLA = User(3, "Carla")

_call_ids = itertools.count(1)


def ago(**delta: float) -> datetime:
    """A moment in the past, to put in a TIMESTAMP column: ago(seconds=1), ago(hours=2)."""
    return datetime.now(UTC) - timedelta(**delta)


def wall_clock(text: str, tz: tzinfo) -> datetime:
    """An entry's occurred_at, household time as stored, as an aware datetime."""
    return datetime.fromisoformat(text).replace(tzinfo=tz)


async def excluded(store: Store, number: int, by: User = ANA, *, whole: bool = False) -> dict:
    """An entry that a person excluded, from a device they are logged in with."""
    if await store.person(by.id) is None:
        await let_in(store, by)
    revision = (await store.marks([number]))[number]["revision"]
    now = datetime.now(UTC)
    exclusion.exclude(store, number, Device(1, by, "Chrome no Android", now, now), revision, whole=whole)
    entry = await store.get_transaction(number, whole=whole)
    assert entry is not None
    return entry


async def let_in(store: Store, person: User) -> User:
    added = await store.add_person(person.name)
    assert added == person
    return added


async def told(casa) -> str:
    """All that the conversa of a casa says."""
    return "\n".join(item["text"] or "" for item in await casa.store.conversa())


def say(text: str) -> Turn:
    """A model turn that just answers."""
    return Turn(content=text, tool_calls=[], message={"role": "assistant", "content": text})


def use(*calls: tuple[str, dict]) -> Turn:
    """A model turn that calls tools: use(("record_transaction", {...}), ...)."""
    tool_calls = [
        ToolCall(id=f"call_{next(_call_ids)}", name=name, arguments=json.dumps(args))
        for name, args in calls
    ]
    message = {
        "role": "assistant",
        "content": None,
        "reasoning_content": "pensando...",
        "tool_calls": [
            {"id": c.id, "type": "function", "function": {"name": c.name, "arguments": c.arguments}}
            for c in tool_calls
        ],
    }
    return Turn("", tool_calls, message, prompt_tokens=100, completion_tokens=20)


def left(*amounts: str, available: bool = True) -> Balance:
    """What is left in the account: left("0.80 USD", "3.00 CNY")."""
    parts = [amount.split() for amount in amounts]
    return Balance(available, {currency: Decimal(amount) for amount, currency in parts}, "https://provider.example/add")


def talking_to(messages: list[dict]) -> str:
    """Whose run this is: the name in the context block."""
    found = re.search(r"^You are talking to: (.+)$", messages[1]["content"], re.MULTILINE)
    return found.group(1) if found else ""


def said(messages: list[dict]) -> str:
    """The message being answered, as the context shows it: "[Ana] paguei 45 no almoço"."""
    lines = messages[1]["content"].split("# This conversation")[1].splitlines()
    marker = next(i for i, line in enumerate(lines) if "NEW MESSAGE" in line)
    head = next(i for i in range(marker, -1, -1) if lines[i].startswith("["))
    return " ".join([lines[head], *(line[2:] for line in lines[head:marker] if line.startswith("| "))])


def movimentos_in(context: str) -> dict[str, int]:
    """The movimentos that the model is asked about, by the last part of the bank's words: {"SABOR MINEIRO": 12}. Of two with the
    same words, the second is "SABOR MINEIRO 2"."""
    found: dict[str, int] = {}
    for number, text in re.findall(r'^M(\d+) \|.*\| "(.*)"$', context, re.MULTILINE):
        name = again = text.rpartition(" - ")[2]
        for times in itertools.count(2):
            if again not in found:
                break
            again = f"{name} {times}"
        found[again] = int(number)
    return found


def is_entry(movimento: int, entry: int) -> dict:
    return {"movimento": movimento, "result": "entry", "entry": entry}


def is_new(movimento: int, counterparty: str, category: str | None = None, **more: Any) -> dict:
    known = {"kind": "expense", "method": "debit_card", "description": counterparty} | more
    return {"movimento": movimento, "result": "new", "counterparty": counterparty, "category": category} | known


def is_doubt(movimento: int, why: str = "unclear", **more: Any) -> dict:
    return {"movimento": movimento, "result": "doubt", "why": why} | more


def mechanical(there: dict[int, str]) -> dict:
    """The lines of an extrato as a model reads them that knows no more than this: a line is a movimento when it begins with a
    day and has an amount, unless it is a balance."""
    movements, stated, nothing = [], [], []
    for number, text in there.items():
        day, amounts = printed.begins_with_day(text), printed.amounts(text)
        if day is None or not amounts or "SALDO" in text.upper():
            nothing.append(number)
            if amounts and "SALDO" in text.upper() and ("ANTERIOR" in text.upper() or "FINAL" in text.upper()):
                what = "opening" if "ANTERIOR" in text.upper() else "closing"
                stated.append({"what": what, "line": number, "value": text[amounts[0].start : amounts[0].end].strip()})
            continue
        said = text[amounts[0].start : amounts[0].end].strip()
        movements.append({"lines": str(number), "day": text[day.start : day.end], "amount": said, "way": "out" if amounts[0].way == "out" else "in"})
    return {"movements": movements, "nothing": ", ".join(map(str, nothing)) or None, "stated": stated}


def answers(**known: Any) -> Callable[[dict[str, int]], dict]:
    """The words mean this of all that was asked about: answers(result="leave")."""
    return lambda there: {"words": "answer", "answers": [{"movements": list(there.values())} | known]}


class FakeLLM:
    """Plays back scripted turns and records what the engine sent to the model.

    People are served at the same time, so with more than one person talking the order in
    which their runs reach the model is not fixed. `queue_for` scripts one person's runs;
    `respond` replaces the script with a function, for tests that need the model to be slow
    or to react to what it was sent.
    """

    def __init__(self) -> None:
        self.script: list[Turn | Exception] = []
        self.scripts: dict[str, list[Turn | Exception]] = {}
        self.respond: Callable[[list[dict]], Awaitable[Turn]] | None = None
        self.requests: list[list[dict]] = []
        self.tools: list[dict] = []
        # What somebody answers a conferência in their own words: scripted, each a function of the movimentos, and what it was told.
        self.answers: list[Callable[[dict[str, int]], dict] | BaseException] = []
        self.answered: list[list[dict]] = []
        # The first step: scripted answers, and what it was asked each time.
        self.routes: list[str | Exception] = []
        self.routed: list[str] = []
        # What a conferência asks: scripted answers, each a function of the movimentos (see settle), and what it was told.
        self.settles: list[Callable[[dict[str, int]], Any] | BaseException] = []
        self.settled: list[list[dict]] = []
        # What a file is, as a conferência needs it (recognise): scripted answers, over "it is no extrato"; and what it was shown.
        self.recognised: list[dict | str | Exception] = []
        self.shown: list[str] = []
        # How an extrato is read: what the columns of a table are, and what lines are (see read_lines). Without an answer
        # a table is read by its lines, and a line that begins with a day and has an amount is a movimento.
        self.columns: list[dict | Callable[[str], dict] | BaseException] = []
        self.lines: list[Callable[[dict[int, str]], Any] | BaseException] = []
        self.leaves: list[str | BaseException] = []  # the numbers of what is left out
        self.read: list[list[dict]] = []  # what it was asked for these three
        self.hard: list[bool] = []
        self.images: list[bytes] = []
        self.audio: list[bytes] = []
        self.reading = "TYPE: Pix receipt\nTOTAL AMOUNT: R$ 89,90\nPAID TO: Padaria Pão Quente"
        self.pages: list[str | BaseException] = []  # of a scanned document; `reading` after them
        self.looked: list[list[bytes]] = []  # what each reading was made from
        self.told: list[str] = []  # and what it was told to do
        self.transcript = "gastei trinta reais de uber hoje"
        self.perception_error: Exception | None = None
        # The account: what is left in it, or what goes wrong, and how often it was asked.
        self.account: Balance | Exception = left("10.00 USD")
        self.balance_reads = 0

    async def balance(self) -> Balance:
        self.balance_reads += 1
        if isinstance(self.account, Exception):
            raise self.account
        return self.account

    def queue(self, *turns: Turn | Exception) -> None:
        self.script.extend(turns)

    def queue_for(self, name: str, *turns: Turn | Exception) -> None:
        """Script the runs of one person, whatever the others are doing meanwhile."""
        self.scripts.setdefault(name, []).extend(turns)

    def route(self, *answers: str | Exception) -> None:
        self.routes.extend(answers)

    async def chat(self, messages: list[dict], tools: list[dict], *, hard: bool = False, patient: bool = False) -> Turn:
        name = tools[0]["function"]["name"] if len(tools) == 1 else ""
        if name in ("say_columns", "read_lines", "leave_out"):
            self.hard.append(hard)
            return await self.read_extrato(name, messages)
        if patient:
            return await self.settle(messages, tools)
        if [tool["function"]["name"] for tool in tools] == ["answer_question"]:
            return self.answer(messages)
        self.requests.append([dict(m) for m in messages])
        self.tools = tools
        if self.respond is not None:
            return await self.respond(messages)
        script = self.scripts.get(talking_to(messages)) or self.script
        if not script:
            raise AssertionError("FakeLLM has no scripted turn left")
        turn = script.pop(0)
        if isinstance(turn, Exception):
            raise turn
        return turn

    def answer(self, messages: list[dict]) -> Turn:
        """What the words of a person mean. Without a scripted answer they are not clear."""
        self.answered.append([dict(m) for m in messages])
        said = self.answers.pop(0) if self.answers else lambda there: {"words": "unclear"}
        if isinstance(said, BaseException):
            raise said
        there = {text.rpartition(" - ")[2] + f" {number}": int(number) for number, text in re.findall(r'^M(\d+) \|.*?\| "(.*?)" \|', messages[1]["content"], re.MULTILINE)}
        return use(("answer_question", said(there)))

    async def settle(self, messages: list[dict], tools: list[dict]) -> Turn:
        """A conferência asks what some movimentos are. The next of `settles` is given them, by the last words of the bank, and
        says it; without one, nobody but a person can tell."""
        assert [tool["function"]["name"] for tool in tools] == ["settle_movimentos"]
        self.settled.append([dict(m) for m in messages])
        there = movimentos_in(messages[1]["content"])
        answer = self.settles.pop(0) if self.settles else lambda there: [is_doubt(one) for one in there.values()]
        if isinstance(answer, BaseException):
            raise answer
        said = answer(there)
        if inspect.isawaitable(said):
            said = await said
        return said if isinstance(said, Turn) else use(("settle_movimentos", {"movimentos": said}))

    async def read_extrato(self, name: str, messages: list[dict]) -> Turn:
        self.read.append([dict(m) for m in messages])
        script: list[Any] = {"say_columns": self.columns, "read_lines": self.lines, "leave_out": self.leaves}[name]
        answer = script.pop(0) if script else None
        if isinstance(answer, BaseException):
            raise answer
        context = messages[1]["content"]
        if name == "say_columns":
            said = answer(context) if callable(answer) else answer or {"statement": True, "day": 0}
        elif name == "leave_out":
            said = {"movements": answer or ""}
        else:
            own = context.split("# Lines to read now")[1].split("\n\n")[0]
            there = {int(n): text for n, text in re.findall(r"^(\d+)\| (.*)$", own, re.MULTILINE)}
            said = (answer or mechanical)(there)
            if inspect.isawaitable(said):
                said = await said
        return said if isinstance(said, Turn) else use((name, said))

    async def classify(self, instructions: str, content: str) -> Turn:
        if instructions == RECOGNISE:
            self.shown.append(content)
            said = self.recognised.pop(0) if self.recognised else {"is": "other"}
            if isinstance(said, Exception):
                raise said
            answer = said if isinstance(said, str) else json.dumps({"asks": False, "leaves_out": False, "bank": "", "contas": [], **said})
            return Turn(answer, [], {"role": "assistant", "content": answer}, prompt_tokens=50, completion_tokens=5)
        self.routed.append(content)
        # Unless a test says otherwise, what reaches the first step's model is for nheww.
        answer = self.routes.pop(0) if self.routes else '{"kind": "money"}'
        if isinstance(answer, Exception):
            raise answer
        message = {"role": "assistant", "content": answer}
        return Turn(answer, [], message, prompt_tokens=50, completion_tokens=5)

    async def read_image(self, pieces: list[bytes], instructions: str, *, whole: bool = False) -> str:
        if self.perception_error is not None:
            raise self.perception_error
        self.images.extend(pieces)
        self.looked.append(pieces)
        self.told.append(instructions)
        reading = self.pages.pop(0) if self.pages else self.reading
        if isinstance(reading, BaseException):
            raise reading
        return reading

    async def transcribe(self, audio: bytes) -> str:
        if self.perception_error is not None:
            raise self.perception_error
        self.audio.append(audio)
        return self.transcript

    @property
    def last_context(self) -> str:
        """The context block of the most recent run (its first user message)."""
        return self.requests[-1][1]["content"]

    def tool_results(self, request: int = -1) -> list[dict]:
        """The tool results the model had seen by the given request."""
        return [json.loads(m["content"]) for m in self.requests[request] if m["role"] == "tool"]


THREAD_NOTICE = re.compile(r"^⚠️ Ninguém respondeu até ")
TEST_TZ = ZoneInfo("America/Sao_Paulo")  # the household's clock in the tests (conftest.py)


def rows_with(db, *words: str) -> list[str]:
    """The rows of the whole database with one of these words. The keys of devices and the names of
    files are left out: they are random, and now and then have the digits of an amount in them."""
    rows = (re.sub(r"[0-9a-f]{32,}", "", row) for row in db.conn.iterdump())
    return [row for row in rows if any(word in row for word in words)]


def card(party: str, amount: str, category: str, method: str, number: int | None = None, *, label: str = "Pago a", date: str | None = None) -> str:
    """The card of an entry (text.entry_card). `method` and `party` as shown; "" for one
    that is still to be given (or, for the method of a recorded entry, not given). `date` as
    shown ("01/12/2026"); left out, it is today's: the day of a message sent now."""
    missing = "a informar"
    paid = method or ("não informada" if number else missing)
    day = date or f"{datetime.now(TEST_TZ):%d/%m/%Y}"
    return "\n".join([
        f"• {label}: " + (party or missing),
        "• Valor: " + (amount or missing),
        f"• Data: {day}",
        "• Categoria: " + (category or missing),
        f"• Forma de pagamento: {paid}",
        "• Lançamento: " + (f"#{number}" if number else "ainda não registrado"),
    ])


class FakeFiles:
    """The files people sent, by name."""

    def __init__(self) -> None:
        self.kept: dict[str, bytes] = {}

    def __setitem__(self, file: str, data: bytes) -> None:
        self.kept[file] = data

    async def arrive(self, store: Store, file: str, data: bytes, kind: str = "image") -> None:
        """One that can also be shown again, which takes its row in the database."""
        self[file] = data
        await store.keep_file(file, kind, len(data), None, None)

    async def read(self, file: str) -> bytes:
        return self.kept[file]

    async def pieces(self, file: str) -> list[bytes]:
        return [self.kept[file]]

    async def page(self, file: str, number: int) -> list[bytes] | None:
        return await page_of(self.kept[file], number)

    async def tidy(self) -> None:
        """What is erased when: test_files.py and test_audio.py."""


class RecordingConversa(StoredConversa):
    """The real conversa, with a record of everything the engine wrote in it, in order.

    - `items` is every item, as it was written: its `id`, `kind`, `person`, `text`, and `answers`, the key of the message it replies to;
    - `sent` is what was said: all of them but the entries shown and the notice that a subject
      was forgotten;
    - `cards` is the entries shown, on their own or with a question, each as its card
      ("text") at that moment, with the item it is in ("in");
    - `notices` is the notices that a subject was forgotten.
    """

    def __init__(self, store: Store) -> None:
        super().__init__(store)
        self.items: list[dict] = []
        self.sent: list[dict] = []
        self.cards: list[dict] = []
        self.notices: list[dict] = []
        # Each time nheww was seen starting (True) or stopping (False) to work on what a person
        # sent, and how many items it had written by then.
        self.worked: list[tuple[int, bool, int]] = []

    async def _record(self, item_id: int, **item) -> int:
        replied = item.get("reply_to")
        key = await self.store.db.fetchval("SELECT device_key FROM messages WHERE id = ?1", replied) if replied else None
        item = {"id": item_id, "reply_to": None, "answers": int(key) if key else None, "options": None, **item}
        self.items.append(item)
        if item["kind"] == "entry":
            return item_id
        alone = THREAD_NOTICE.match(item["text"])
        (self.notices if alone else self.sent).append(item)
        return item_id

    def _card(self, entry: dict) -> None:
        item = self.items[-1]
        self.cards.append({"person": item["person"], "text": entry_card(entry), "done": item.get("done"), "in": item})

    async def say(self, text, *, notice=False, **where) -> int:
        item_id = await super().say(text, notice=notice, **where)
        return await self._record(item_id, kind="notice" if notice else "text", text=text, **{"person": None, **where})

    async def show_entry(self, entry_id, done, **where) -> int:
        item_id = await super().show_entry(entry_id, done, **where)
        entry = await self.store.get_transaction(entry_id, whole=where.pop("whole", True))
        await self._record(item_id, kind="entry", text="", entry=entry_id, done=done, **where)
        self._card(entry)
        return item_id

    async def ask(self, text, options, *, about=None, show=True, draft=None, pending=None, told_at=None, new_category=None, **where) -> int:
        item_id = await super().ask(
            text, options, about=about, show=show, draft=draft, pending=pending, told_at=told_at, new_category=new_category, **where
        )
        await self._record(item_id, kind="question", text=text, **where | {"options": options})
        if about is not None and show:
            self._card(await self.store.as_recorded(about))
        elif draft is not None and pending is None:
            self._card(draft)
        return item_id

    async def show_file(self, attachment_id, caption, **where) -> int:
        item_id = await super().show_file(attachment_id, caption, **where)
        return await self._record(item_id, kind="file", text=caption, attachment=attachment_id, **where)

    async def offer_merge(self, source, target, **where) -> int:
        item_id = await super().offer_merge(source, target, **where)
        text = (await self.store.conversa_item(item_id))["text"]
        return await self._record(item_id, kind="merge", text=text, **where)

    async def offer_fixo(self, offer, **where) -> int:
        item_id = await super().offer_fixo(offer, **where)
        return await self._record(item_id, kind="fixo", text=offer.said, **where)

    async def show_change(self, line, opens, **where) -> int:
        item_id = await super().show_change(line, opens, **where)
        return await self._record(item_id, kind="notice", text=line, opens=opens, **where)

    async def offer_removal(self, offer, **where) -> int:
        item_id = await super().offer_removal(offer, **where)
        return await self._record(item_id, kind="removal", text=offer.said, **where)

    async def working(self, person, on) -> None:
        await super().working(person, on)
        self.worked.append((person, on, len(self.items)))

    @property
    def texts(self) -> list[str]:
        return [m["text"] for m in self.sent]

    @property
    def done(self) -> list[tuple[int, str, int]]:
        """What people saw done to entries: (who did it, what, the entry's number)."""
        return [(m["person"], m["done"], m["entry"]) for m in self.items if m["kind"] == "entry"]

    def to(self, person: User) -> list[str]:
        """What was said to one person, or to everyone."""
        return [m["text"] for m in self.sent if m["person"] in (person.id, None)]


def a_conta(store) -> int:
    """The first conta of the casa, which is registered if there is none: every cartão has one."""
    contas = Contas(store)
    there = contas.all() or [contas.add(Given("Conta da casa", "Banco Lua", "checking", (1,)), 1)]
    return there[0].id
