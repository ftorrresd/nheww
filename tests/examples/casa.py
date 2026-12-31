"""The way into nheww for an example: the only file that knows how a message reaches it and where
to look for what came of it. That is the engine itself, as in the tests, on a database made for the
one conversa."""

from __future__ import annotations

from collections.abc import AsyncIterator, Mapping
from contextlib import asynccontextmanager
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
from decimal import Decimal
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Any

from nheww import previstos
from nheww.cartoes import Cartoes
from nheww.config import Settings
from nheww.contas import Contas
from nheww.contas import Given as Holding
from nheww.conversa import StoredConversa
from nheww.cotas import Cotas
from nheww.db import Database
from nheww.engine import Engine
from nheww.fixos import Given, create
from nheww.llm import LLM
from nheww.metas import Metas
from nheww.models import Attachment, Inbound
from nheww.money import Money, Period, Wanted
from nheww.parcelas import plan
from nheww.relatorios import Relatorios
from nheww.router import names_nheww
from nheww.store import _FIRST, Store
from nheww.text import normalize, to_plain
from tests.examples.example import NO_CONTA, NO_HOUR, Conta, Entry, Example, Message
from tests.helpers import ANA, BRUNO, FakeFiles, excluded, let_in


def _in_one(entry: Mapping[str, Any]) -> dict[str, Any]:
    """An entry, a draft or the terms of a fixo, with its categorias as the examples say them: "Restaurantes"."""
    rest = {name: value for name, value in entry.items() if name != "categories"}
    return rest | ({"category": ", ".join(entry["categories"]) or None} if "categories" in entry else {})


@dataclass
class Seen:
    """What came of one message."""

    sender: str
    said: str  # what they typed
    waits: bool  # for an answer from nheww
    answered: bool  # a question was open, whose entry may be far above
    day: str  # when the message was written, "2026-03-18"
    before: dict[int, dict[str, Any]]  # the ledger, by number, the excluded entries too
    after: dict[int, dict[str, Any]]
    replies: list[str] = field(default_factory=list)  # plain text, without the program's notices
    shown: list[dict[str, Any]] = field(default_factory=list)  # entries shown under the reply
    offered: list[int] = field(default_factory=list)  # entries shown with the button that excludes them
    merges: list[str] = field(default_factory=list)  # the buttons that merge two categories, as they read
    # What the buttons do, and what became of the previstos of the month: name -> status.
    fixos: list[dict[str, Any]] = field(default_factory=list)
    downloads: list[dict[str, Any]] = field(default_factory=list)  # what the links download, with names, and how many `entries`
    settled: dict[str, str] = field(default_factory=dict)
    # The metas by id: name, amount, until, saved; before and after.
    metas: tuple[dict[int, dict[str, Any]], dict[int, dict[str, Any]]] = field(default=({}, {}))
    # Likewise the cotas (name, limit) and the fixos (name, amount, day, kind, counterparty, category), those that go on.
    cotas: tuple[dict[int, dict[str, Any]], dict[int, dict[str, Any]]] = field(default=({}, {}))
    kept_fixos: tuple[dict[int, dict[str, Any]], dict[int, dict[str, Any]]] = field(default=({}, {}))
    accounts: tuple[dict[int, dict[str, Any]], dict[int, dict[str, Any]]] = field(default=({}, {}))
    cards: tuple[dict[int, dict[str, Any]], dict[int, dict[str, Any]]] = field(default=({}, {}))
    forms: list[str] = field(default_factory=list)  # the lines that only open a form
    # And the relatórios: name, asks, every, day, time, paused.
    relatorios: tuple[dict[int, dict[str, Any]], dict[int, dict[str, Any]]] = field(default=({}, {}))
    removals: list[str] = field(default_factory=list)  # the buttons that remove something, as they read
    receipts: list[str] = field(default_factory=list)  # files shown again, by name
    # text, options, about (an entry's number), draft (of the pending entry it is about)
    questions: list[dict[str, Any]] = field(default_factory=list)
    discarded: int = 0  # pending entries given up
    notes: list[str] = field(default_factory=list)  # new in the memory
    categories: tuple[set[str], set[str]] = field(default=(set(), set()))  # before, after
    files: dict[int, str] = field(default_factory=dict)  # attachment -> name of the file

    @property
    def new(self) -> list[dict[str, Any]]:
        return [entry for number, entry in self.after.items() if number not in self.before]


class Casa:
    def __init__(self, settings: Settings, store: Store, llm: LLM, clock: list[datetime]) -> None:
        self.store = store
        self.tz = settings.tz
        self.files = FakeFiles()
        self.engine = Engine(settings, store, llm, StoredConversa(store), self.files)
        self._clock = clock
        self._sent = 0
        self._places: dict[int | str, int] = {}  # what a message can reply to -> its item

    @classmethod
    @asynccontextmanager
    async def of(cls, example: Example, settings: Settings, llm: LLM) -> AsyncIterator[Casa]:
        """A casa of Ana and Bruno, on a database of its own, with what the example says it has."""
        with TemporaryDirectory(prefix="nheww-example-") as folder:
            path = Path(folder) / "nheww.db"
            settings = settings.model_copy(
                update={
                    "database": path, "timezone": example.clock, "currency": "BRL", "backup": False,
                    "thread_minutes": 10, "daily_run_limit": 100_000,
                }
            )
            settings.__dict__.pop("tz", None)  # it is worked out once and copied along
            clock = [datetime.fromisoformat(example.now).replace(tzinfo=settings.tz)]
            db = Database(path, example.clock, clock=lambda: clock[0])
            await db.connect()
            try:
                await db.initialize()
                casa = cls(settings, Store(db), llm, clock)
                await casa._prepare(example)
                yield casa
                await casa.engine.stop(0)  # it may still be reading an extrato
            finally:
                await db.close()

    async def _prepare(self, example: Example) -> None:
        people = {person.name: (await let_in(self.store, person)).id for person in (ANA, BRUNO)}
        contas = example.contas or ([Conta("Conta da casa", "Banco Lua", (ANA.name, BRUNO.name))] if example.cartoes else [])
        for at, conta in enumerate(contas):
            owners = tuple(people[name] for name in conta.owners)
            Contas(self.store).add(Holding(conta.name, conta.bank, "checking", owners, "0417", f"8326{at + 1}-5"), ANA.id)
        for cartao in example.cartoes:
            Cartoes(self.store).add(cartao.name, cartao.closes, cartao.due, ANA.id, conta=1)
        for entry in example.ledger:
            await self._insert(entry, people)
        for cota in example.cotas:
            of = [(await self.store.resolve_category(name))[0] for name in cota.categories]
            Cotas(self.store).add(cota.limit * 100, of, ANA.id)
        for meta in example.metas:
            made = Metas(self.store).create(meta.name, meta.amount * 100, date.fromisoformat(meta.until) if meta.until else None, ANA.id)
            if meta.saved:
                day = self._clock[0].date() - timedelta(days=1)
                Metas(self.store).put(made.id, meta.saved * 100, day, None, person=people[ANA.name], by=people[ANA.name])
        for note in example.memory:
            await self.store.add_note(note, ANA.id)
        now = self._clock[0]
        for one in example.fixos:
            given = Given(one.name, one.counterparty, (one.category,) if one.category else (), one.day, int(Decimal(str(one.amount)) * 100), one.varies)
            create(self.store, ANA, one.kind, f"{now:%Y-%m}", given)
        if example.before is not None:
            self._places["before"] = await self.store.add_message(
                kind="text", direction="in", user_id=ANA.id, text=example.before
            )

    async def _insert(self, entry: Entry, people: Mapping[str, int]) -> None:
        now = self._clock[0]
        known = entry.time != NO_HOUR
        when = datetime.fromisoformat(f"{entry.date or now.date()} {(known and entry.time) or '12:00'}")
        names = entry.category if isinstance(entry.category, tuple) else [entry.category] if entry.category else []
        category = [(await self.store.resolve_category(name))[0] for name in names]
        person = people[entry.person or ANA.name]
        # When it was recorded is the clock's to say: as a rule, when it happened.
        recorded = when if entry.recorded is None else datetime.fromisoformat(f"{entry.recorded} 12:00")
        contas = {name: number for number, name in self.store.live_contas().items()}
        said = {"conta_id": entry.account, "to_conta_id": entry.to_account}
        self._clock[0] = min(recorded.replace(tzinfo=self.tz), now)
        saved = await self.store.insert_transaction(
            kind=entry.kind, amount=entry.amount, currency="BRL",
            occurred_on=when.date(), hour=when.time() if known else None,
            description=entry.description or entry.counterparty, counterparty=entry.counterparty,
            method=entry.method, user_id=person, category_ids=category,
            installments=None if entry.installment else entry.installments,
            plan=plan(int(entry.amount * 100), entry.installments, which=entry.installment, day=when.date()) if entry.installment else None,
            notes=entry.notes, created_by=person,
            **{side: None if name == NO_CONTA else contas[name] for side, name in said.items() if name},
            **({"cartao_id": Cartoes(self.store).named(entry.card).id} if entry.card else {}),
        )
        self._clock[0] = now
        self._places[saved["id"]] = await self.store.add_message(
            kind="entry", transaction_id=saved["id"], whole=not entry.installment, done="registrado", user_id=person
        )
        if entry.deleted:
            await excluded(self.store, saved["id"], whole=True)

    async def send(self, message: Message) -> Seen:
        """One message, `later` than the one before it, and what came of it."""
        if self._sent:
            self._clock[0] += timedelta(minutes=message.later)
        elif message.later != 1:
            raise ValueError("the first message comes at the time the example begins")
        self._sent += 1
        written = self._clock[0]
        if message.written is not None:
            written = datetime.fromisoformat(message.written).replace(tzinfo=self.tz)
            if written > self._clock[0]:
                raise ValueError("a message is written before it comes")
        await self.engine.sweep()
        before, notes, categories, last = await self._state()
        waited, metas = self._waiting(written), self._metas()
        cotas, fixos, relatorios = self._cotas(), self._fixos(), self._relatorios()
        accounts, cards = self._accounts(), self._cards()
        awaited = bool(await self.store.open_questions())
        await self.engine.handle(await self._inbound(message, written))
        after, all_notes, all_categories, _ = await self._state()
        seen = Seen(
            sender=message.sender.name,
            said=message.text or "",
            # Whoever answered nheww, called it or sent it a file waits for a word from it.
            answered=awaited,
            waits=awaited or bool(message.files or message.reply_to or names_nheww(message.text or "")),
            day=f"{written:%Y-%m-%d}",
            before=before,
            after=after,
            notes=all_notes[len(notes) :],
            categories=(categories, all_categories),
            metas=(metas, self._metas()),
            cotas=(cotas, self._cotas()),
            kept_fixos=(fixos, self._fixos()),
            accounts=(accounts, self._accounts()),
            cards=(cards, self._cards()),
            relatorios=(relatorios, self._relatorios()),
        )
        for one in previstos.of_month(self.store.db, seen.day[:7]):
            if one.name in waited and one.status != "waiting":
                seen.settled[one.name] = one.status
        for item in await self.store.conversa(last):
            if item["id"] > last and item["direction"] == "out":
                await self._look(item, seen)
            elif item["pending"] and item["pending"]["status"] == "discarded":
                seen.discarded += 1
            elif item["kind"] == "question" and item["entry"] and item["entry"]["id"] not in before:
                seen.shown.append(_in_one(item["entry"]))  # it was pending, and is recorded in its place
                self._places[item["entry"]["id"]] = item["id"]
        for entry in seen.after.values():
            if entry["receipt"] and (kept := await self.store.get_attachment(entry["receipt"])):
                seen.files[entry["receipt"]] = kept["file"]
        return seen

    async def _look(self, item: dict[str, Any], seen: Seen) -> None:
        if item["merge"]:
            seen.merges.append(to_plain(item["text"]))
        elif item["opens"]:
            if item["opens"][2]:
                seen.removals.append(to_plain(item["text"]))
            elif not item["text"].startswith("✅"):
                seen.forms.append(to_plain(item["text"]))
        elif item["fixo"]:
            offer = self.store.db.row("SELECT * FROM fixo_offers WHERE message_id = ?1", item["id"])
            terms = offer["terms"] or {}
            amount = {"amount": f"{Decimal(terms['cents']) / 100:.2f}"} if "cents" in terms else {}
            seen.fixos.append({"what": offer["what"], "month": offer["month"]} | _in_one(terms) | amount)
        elif item["download"]:
            seen.downloads.append(await self._download(item["download"]))
        elif item["kind"] == "text" or (item["text"] or "").startswith("Conferência de extratos"):
            seen.replies.append(to_plain(item["text"]))
        elif item["kind"] == "entry":
            seen.shown.append(_in_one(item["entry"]))
            if item["done"] == "a excluir":
                seen.offered.append(item["entry"]["id"])
            self._places[item["entry"]["id"]] = item["id"]
        elif item["kind"] == "file":
            seen.receipts += [file["file"] for file in item["files"]]
        elif item["kind"] == "question":
            asked = await self.store.get_question(item["question"]["id"])
            seen.questions.append(
                {
                    "text": to_plain(item["text"]), "options": asked["options"],
                    "about": asked["transaction_id"], "draft": _in_one(asked["draft"] or {}),
                }
            )
        if item["kind"] in ("text", "question"):
            self._places["last"] = item["id"]

    async def _download(self, asked: dict[str, Any]) -> dict[str, Any]:
        """What it asks for, with names, and how many lançamentos that finds."""
        people, called = ({str(row["id"]): row["name"] for row in self.store.db.rows(f"SELECT id, name FROM {table}")} for table in ("users", "categories"))
        when = asked["period"] if asked["period"] in ("", "coming") else Period.parse(asked["period"])
        wanted = Wanted(when or None, asked["words"], asked["kind"], asked["categories"], asked["person"], asked["method"])
        names = {"categories": [called[one] for one in asked["categories"]], "person": people.get(asked["person"])}
        return asked | names | {"entries": Money(self.store).search(wanted, 1).count}

    def _metas(self) -> dict[int, dict[str, Any]]:
        def reais(cents: int) -> str:
            return f"{Decimal(cents) / 100:.2f}"

        return {
            one.id: {"name": one.name, "amount": reais(one.amount), "until": str(one.until) if one.until else None, "saved": reais(one.saved)}
            for one in Metas(self.store).all()
        }

    def _cotas(self) -> dict[int, dict[str, Any]]:
        return {one.id: {"name": one.name, "limit": f"{Decimal(one.limit) / 100:.2f}"} for one in Cotas(self.store).terms()}

    def _accounts(self) -> dict[int, dict[str, Any]]:
        return {
            one.id: {
                "name": one.name, "bank": one.bank, "kind": one.given.kind, "owners": ", ".join(who.name for who in one.owners),
                "agency": one.given.agency, "number": one.given.number,
            }
            for one in Contas(self.store).all()
        }

    def _cards(self) -> dict[int, dict[str, Any]]:
        return {
            one.id: {
                "name": one.name, "closes": one.now.closes, "due": one.now.due, "account": one.conta_name,
                "digits": ", ".join(each.digits for each in one.digits),
            }
            for one in Cartoes(self.store).all()
        }

    def _fixos(self) -> dict[int, dict[str, Any]]:
        last = {one.id: (one.kind, one.terms[-1]) for one in previstos.fixos(self.store.db) if one.last is None}
        return {
            number: {
                "name": terms.name, "amount": f"{Decimal(terms.cents) / 100:.2f}", "day": terms.day, "kind": kind,
                "counterparty": terms.counterparty, "category": ", ".join(terms.categories) or None,
            }
            for number, (kind, terms) in last.items()
        }

    def _relatorios(self) -> dict[int, dict[str, Any]]:
        return {
            one.id: {"name": one.name, "asks": one.asks, "every": one.when.every, "day": one.when.day, "time": one.when.hour, "paused": one.paused}
            for one in Relatorios(self.store).all()
        }

    def _waiting(self, written: datetime) -> set[str]:
        month = f"{written:%Y-%m}"
        return {one.name for one in previstos.of_month(self.store.db, month) if one.status == "waiting"}

    async def _state(self) -> tuple[dict[int, dict], list[str], set[str], int]:
        # What was recorded together is one, as the example says it.
        numbers = self.store.db.rows(f"SELECT t.id FROM transactions t WHERE {_FIRST} ORDER BY t.id")
        entries = [await self.store.as_recorded(row["id"]) for row in numbers]
        conversa = await self.store.conversa()
        return (
            {entry["id"]: _in_one(entry) for entry in entries},
            [note["text"] for note in await self.store.list_notes()],
            {category["name"] for category in await self.store.list_categories()},
            max((item["changed"] for item in conversa), default=0),
        )

    async def _inbound(self, message: Message, written: datetime) -> Inbound:
        sent = {"user_id": message.sender.id, "sent_at": written}
        if message.tap:
            for question in await self.store.open_questions():
                for number, option in enumerate(question["options"]):
                    if normalize(message.text) in normalize(option):
                        return Inbound(**sent, button=(question["id"], number))
        attachments = []
        for file in message.files:
            await self.files.arrive(self.store, file.name, file.data, file.kind)
            attachments.append(Attachment(file.kind, file.name, format=file.format))
        reply_to = None if message.reply_to is None else self._places[message.reply_to]
        return Inbound(
            **sent, key=str(self._sent), text=message.text, attachments=attachments,
            reply_to=reply_to,
        )
