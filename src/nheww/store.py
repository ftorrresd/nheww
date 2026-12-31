"""Everything nheww reads and writes, as plain SQL. One method per question the
program asks.

Every method runs its statements without awaiting anything in between (see db.py), so each is
atomic with respect to the rest of the program; the ones that change several rows also wrap
them in a transaction, so that a crash leaves all of it or none of it.
"""

from __future__ import annotations

import asyncio
import html
import json
import re
import sqlite3
import unicodedata
from collections.abc import Callable, Collection, Iterable, Iterator, Mapping, Sequence
from contextlib import suppress
from datetime import UTC, date, datetime, timedelta
from datetime import time as dt_time
from decimal import ROUND_HALF_UP, Decimal
from math import inf
from typing import Any, Literal, NamedTuple

from . import conferencias, filing, keeping, metas, moved, previstos
from .db import Database, jsonable, parse_utc
from .documents import Document, Line
from .filing import IN_CATEGORIES
from .models import Activity, Atalho, Device, Inbound, Made, Opens, User
from .parcelas import Plan, begun, day_of, each_of, plan, split
from .places import Place
from .removing import draft_left
from .text import entry_card, normalize, shortened, to_plain

# The shape of a transaction everywhere outside this module (tool results, prompts). The two
# timestamps leave here in local time: occurred_at as "time" (None when it is not known), recorded_at as one string.
#
# One in parcelas is the parcela `installment` of `installments`, with an amount and a day of its own.
# Where a purchase is shown or changed as one thing (`whole`: Store._whole) the amount is that of all
# its parcelas and the day the first one's; `each` is what a parcela costs, `recorded` which ones there
# are, and `installment` is None.
_TX_SELECT = f"""
SELECT t.id, t.kind, t.amount_cents AS amount, t.currency, t.occurred_on AS date, t.occurred_at,
       t.description, p.name AS counterparty, t.method, k.name AS card, t.cartao_id,
       a.name AS account, t.conta_id, b.name AS to_account, t.to_conta_id, u.name AS person,
       {filing.names()},
       CASE WHEN q.parcelas > 1 THEN q.parcelas END AS installments,
       CASE WHEN q.parcelas > 1 THEN t.parcela END AS installment, t.purchase_id AS purchase,
       t.notes, t.status, t.attachment_id AS receipt, t.recorded_at
FROM transactions t
LEFT JOIN purchases q ON q.id = t.purchase_id
LEFT JOIN users u ON u.id = t.user_id
LEFT JOIN counterparties p ON p.id = t.counterparty_id
LEFT JOIN cartoes k ON k.id = t.cartao_id
LEFT JOIN contas a ON a.id = t.conta_id
LEFT JOIN contas b ON b.id = t.to_conta_id
"""

# What says of a lançamento that it is excluded, which goes together.
OUT = frozenset(("status", "excluded_at", "excluded_in"))

# Columns update_transaction may set directly. When an entry happened is changed through its
# `day` and `time` arguments instead, which keep occurred_at and occurred_on in step, and its
# counterparty and categorias through `counterparty` and `categories`, names, which are looked up or
# created, or the latter through `category_ids`.
_TX_COLUMNS = (
    "kind",
    "amount",
    "currency",
    "description",
    "method",
    "user_id",
    "category_ids",
    "notes",
    "attachment_id",
    "cartao_id",
    "conta_id",
    "to_conta_id",
    "refund_of",
)


# What a correction may change of an entry (the shape of _TX_SELECT), in the order it is told.
_TOLD = (
    "kind",
    "amount",
    "date",
    "time",
    "description",
    "counterparty",
    "categories",
    "method",
    "card",
    "account",
    "to_account",
    "installments",
    "person",
    "notes",
    "receipt",
)

_DEVICE_SELECT = """
SELECT d.id, d.name, d.logged_in_at, d.last_used_at, u.id AS user_id, u.name AS person
FROM devices d JOIN users u ON u.id = d.user_id
"""

_ATALHO_SELECT = """
SELECT a.id, a.made_at, a.last_used_at, u.id AS user_id, u.name AS person
FROM atalhos a JOIN users u ON u.id = a.user_id
"""


def _device(row: sqlite3.Row) -> Device:
    person = User(row["user_id"], row["person"])
    return Device(row["id"], person, row["name"], row["logged_in_at"], row["last_used_at"])


def _atalho(row: sqlite3.Row) -> Atalho:
    person = User(row["user_id"], row["person"])
    return Atalho(row["id"], person, row["made_at"], row["last_used_at"])


class StoreError(Exception):
    """A request that cannot be fulfilled; the message is written for the model, in English."""


class CategoryTaken(StoreError):
    """Another categoria has that name."""

    def __init__(self, name: str) -> None:
        super().__init__(f"Category {name!r} already exists. Two can be merged: offer_removal.")
        self.name = name


class TooLate(Exception):
    """A tap that no longer counts: somebody was there before. The message is for the person."""


def _moment(day: date, hour: dt_time | None) -> str | None:
    """`occurred_at` of an entry: None when only its day is known."""
    return f"{day} {hour:%H:%M:%S}" if hour is not None else None


def _hour(occurred_at: str | None) -> dt_time | None:
    return dt_time.fromisoformat(occurred_at[11:]) if occurred_at else None


def _said(row: sqlite3.Row) -> dict[str, Any]:
    """All that a correction can change in a row of transactions."""
    apart = ("updated_at", "conta_filled", "to_conta_filled")
    return {name: row[name] for name in row.keys() if name not in apart}  # noqa: SIM118


class NeedsCategory(StoreError):
    """An expense or an estorno has a categoria at least."""

    def __init__(self, kind: str) -> None:
        super().__init__(f"Nothing was saved: this {kind} needs a category.")


class NotDivisible(StoreError):
    """The number of parcelas of a lançamento cannot be corrected."""


class KindStays(StoreError):
    """The kind of a lançamento cannot be corrected."""


class TooSmall(StoreError):
    """There is not a cent for each parcela."""


class SameConta(StoreError):
    """A transferência was said to leave and to reach the same conta."""


class Outdated(Exception):
    """The entry is not any more as the person saw it when they decided to change it."""


def _search_text(description: str, counterparty: str | None, notes: str | None) -> str:
    return normalize(" ".join(part for part in (description, counterparty, notes) if part))


def _words(text: str) -> str:
    """ "Paguei no AÇOUGUE do Zé, ltda." -> " paguei no acougue do ze ltda ": the words of a
    text, so that a name can be looked for in it as whole words."""
    return f" {' '.join(re.findall(r'[^\W_]+', normalize(text)))} "


def _name(text: str) -> str:
    """A person's name with single spaces, and "é" always the same bytes, however it was typed."""
    return unicodedata.normalize("NFC", " ".join(text.split()))


def name_key(text: str) -> str:
    """The same for every way of typing one name: "ÁGATA" and "Ágata" are one person."""
    return _name(text).casefold()


def _cents(amount: Decimal | int | float | str) -> int:
    """R$ 45,90 -> 4590. Amounts are kept in whole cents."""
    return int((Decimal(str(amount)) * 100).to_integral_value(rounding=ROUND_HALF_UP))


# What was said longer ago than this is no part of the talk a message comes in.
TALK_HOURS = 12


def _called(names: Iterable[str], slug: str, new: str) -> list[str]:
    """These categorias, with the `new` name in the place of the one that is `slug`, and none twice."""
    return list(dict.fromkeys(new if normalize(one) == slug else one for one in names))


def _reais(cents: int) -> str:
    """4590 -> "45.90": the amount as every caller has always seen it."""
    return f"{cents // 100}.{cents % 100:02d}"


def _json(value: Any) -> Any:
    """A JSON column read through an expression comes back as text: parse it."""
    return json.loads(value) if isinstance(value, str | bytes) else value


class Queued(NamedTuple):
    id: int  # its row in the queue
    message_id: int  # its place in the conversa


# Of what was recorded together, the parcelas of a purchase are one: the first stands for it. A line of
# a later fatura was recorded apart, and is a parcela of its own.
_FIRST = """(t.purchase_id IS NULL OR NOT EXISTS (
    SELECT 1 FROM transactions e WHERE e.purchase_id = t.purchase_id
    AND e.thread_id IS t.thread_id AND e.parcela < t.parcela))"""
# How often something was used, by purchases and not by parcelas.
_USES = "count(DISTINCT CASE WHEN t.status = 'confirmed' THEN COALESCE(-t.purchase_id, t.id) END)"

_MONTH = 31  # days between a parcela and the same one with another day, at most

# Values for `IN (SELECT value FROM json_each(?n))`: a list of ids, passed as one JSON array.
_IN_LIST = "IN (SELECT value FROM json_each(?{n}))"


# A device says again and again that its person is writing (EVERY in web/src/doing.ts): one that
# stopped, or lost its connection, is not writing any more after this long.
STILL_AT_IT = timedelta(seconds=6)


# The events the queue has now: not one that waits for another try.
_DUE = "status = 'queued' AND (not_before IS NULL OR not_before <= now())"

LONG_AGO = datetime(2000, 1, 1, tzinfo=UTC)


class News:
    """Tells whoever waits that something happened. It may be told for nothing, and never says
    what: look again."""

    def __init__(self, clock: Callable[[], datetime]) -> None:
        self._clock = clock
        self._next = asyncio.Event()
        # Whose messages nheww is working on at this moment. Only in memory: it is true for as
        # long as the program is at it.
        self.at_work: set[int] = set()
        # What each person is doing in the conversa, and until when that is believed. The same.
        self._doing: dict[int, tuple[Activity, datetime]] = {}

    def working(self, person: int, on: bool) -> None:
        (self.at_work.add if on else self.at_work.discard)(person)
        self.tell()

    def does(self, person: int, what: Activity) -> None:
        """A person's device says so, now."""
        was = self.doing().get(person)
        self._doing[person] = what, self._clock() + STILL_AT_IT
        if was != what:
            self.tell()

    def stopped(self, person: int) -> None:
        """What they were writing is there."""
        if self._doing.pop(person, None):
            self.tell()

    def doing(self) -> dict[int, Activity]:
        """What each person is doing at this moment."""
        now = self._clock()
        self._doing = {who: (what, end) for who, (what, end) in self._doing.items() if end > now}
        return {who: what for who, (what, _) in self._doing.items()}

    def next_end(self) -> float:
        """The seconds until somebody of `doing` has stopped, if they say nothing more. It is not
        told: look again then."""
        now = self._clock()
        return min(((end - now).total_seconds() for _, end in self._doing.values()), default=inf)

    def tell(self) -> None:
        self._next.set()
        self._next = asyncio.Event()

    async def wait(self, seconds: float) -> None:
        """Until the next `tell`, or for `seconds`. Whoever looked just before, without awaiting
        in between, misses nothing."""
        with suppress(TimeoutError):
            await asyncio.wait_for(self._next.wait(), seconds)


class Store:
    def __init__(self, db: Database) -> None:
        self.db = db
        self.tz = db.tz  # the household's time zone: what "the day" of an entry means
        # People are served in parallel, so two runs can record at the same moment. "Is there
        # an equal entry already?" and the insert that follows are done by one run at a time:
        # otherwise two people reporting the same purchase together would both be saved. (The
        # check and the insert are separate calls from the tools, with the model in between.)
        self.recording = asyncio.Lock()
        # Of the conversa, at every number its sequence gives out, and of the ledger.
        self.news = News(db.clock)
        db.on_ledger.append(self.news.tell)
        # A fixo is another one: the scheduler looks again at when the next previsto is due.
        self.on_fixos: Callable[[], None] = lambda: None
        # Likewise a relatório, and when the next one comes.
        self.on_relatorios: Callable[[], None] = lambda: None

    def _local(self, moment: datetime) -> str:
        """A moment as the household's wall clock: '2026-12-02 19:30:00'."""
        return f"{moment.astimezone(self.tz):%Y-%m-%d %H:%M:%S}"

    def _tx(self, record: sqlite3.Row) -> dict:
        out: dict[str, Any] = {}
        for key in record.keys():  # a Row iterates over its values, not its names
            value = record[key]
            if key == "amount":
                out[key] = _reais(value)
            elif key == "occurred_at":
                out["time"] = value and value[11:16]
            elif key == "recorded_at":
                out[key] = self._local(value)[:16]
            else:
                out[key] = jsonable(value)
        return out

    # --- people ----------------------------------------------------------------------------------

    async def add_person(self, name: str) -> User:
        """Let a person into the casa. Raises StoreError when the name cannot be used: it is
        how people and the model tell one person from another."""
        name = _name(name)
        if not any(char.isalpha() for char in name) or len(name) > 40:
            raise StoreError("A name has letters, and at most 40 characters.")
        person = self.db.value(
            "INSERT INTO users (name, name_key) VALUES (?1, ?2)"
            " ON CONFLICT (name_key) DO NOTHING RETURNING id",
            name,
            name_key(name),
        )
        if person is None:
            raise StoreError(f"There is already a person called {name}.")
        return User(person, name)

    async def person(self, user_id: int) -> User | None:
        row = self.db.row("SELECT id, name FROM users WHERE id = ?1", user_id)
        return User(**dict(row)) if row is not None else None

    async def people(self) -> list[User]:
        return [User(**dict(r)) for r in self.db.rows("SELECT id, name FROM users ORDER BY id")]

    # --- logins and devices (the rules are in identity.py) ---------------------------------------

    async def login(self, name: str) -> tuple[User, str | None] | None:
        """The person of that name, and their password's hash if they were given one."""
        sql = "SELECT id, name, password FROM users WHERE name_key = ?1"
        row = self.db.row(sql, name_key(name))
        return (User(row["id"], row["name"]), row["password"]) if row is not None else None

    async def set_password(self, user_id: int, password: str, *, log_out: bool = False) -> int:
        """`password` is its hash. `log_out`: from their atalho too. -> how many devices were logged out."""
        with self.db.transaction():
            self.db.run("UPDATE users SET password = ?2 WHERE id = ?1", user_id, password)
            if not log_out:
                return 0
            self.db.run("DELETE FROM atalhos WHERE user_id = ?1", user_id)
            return self.db.run("DELETE FROM devices WHERE user_id = ?1", user_id)

    async def add_device(self, user_id: int, token: str, name: str, now: datetime) -> Device:
        """`token` is its hash."""
        self.db.run(
            "INSERT INTO devices (user_id, token, name, logged_in_at, last_used_at)"
            " VALUES (?1, ?2, ?3, ?4, ?4)",
            user_id,
            token,
            name,
            now,
        )
        device = await self.device(token)
        assert device is not None  # noqa: S101 - it was added on the line above
        return device

    async def device(self, token: str) -> Device | None:
        row = self.db.row(f"{_DEVICE_SELECT} WHERE d.token = ?1", token)
        return _device(row) if row is not None else None

    async def devices(self, user_id: int) -> list[Device]:
        """A person's devices, the one used last first."""
        rows = self.db.rows(
            f"{_DEVICE_SELECT} WHERE d.user_id = ?1 ORDER BY d.last_used_at DESC, d.id DESC",
            user_id,
        )
        return [_device(row) for row in rows]

    async def device_used(self, device_id: int, now: datetime) -> None:
        self.db.run("UPDATE devices SET last_used_at = ?2 WHERE id = ?1", device_id, now)

    async def remove_device(self, user_id: int, device_id: int) -> bool:
        """False when that person has no such device."""
        sql = "DELETE FROM devices WHERE id = ?1 AND user_id = ?2"
        self.news.tell()  # a live feed it has open ends now
        return self.db.run(sql, device_id, user_id) > 0

    async def remove_devices_unused_since(self, moment: datetime) -> None:
        self.db.run("DELETE FROM devices WHERE last_used_at <= ?1", moment)

    # --- atalhos ---------------------------------------------------------------------------------

    async def make_atalho(self, user_id: int, code: str) -> None:
        """`code` is its hash. The one the person had is gone."""
        with self.db.transaction():
            self.db.run("DELETE FROM atalhos WHERE user_id = ?1", user_id)
            self.db.run(
                "INSERT INTO atalhos (user_id, code, made_at) VALUES (?1, ?2, now())", user_id, code
            )

    async def atalho_of(self, user_id: int) -> Atalho | None:
        row = self.db.row(f"{_ATALHO_SELECT} WHERE a.user_id = ?1", user_id)
        return _atalho(row) if row is not None else None

    async def atalho(self, code: str) -> Atalho | None:
        row = self.db.row(f"{_ATALHO_SELECT} WHERE a.code = ?1", code)
        return _atalho(row) if row is not None else None

    async def atalho_used(self, atalho_id: int) -> None:
        self.db.run("UPDATE atalhos SET last_used_at = now() WHERE id = ?1", atalho_id)

    async def remove_atalho(self, user_id: int) -> bool:
        """False when that person has none."""
        return self.db.run("DELETE FROM atalhos WHERE user_id = ?1", user_id) > 0

    async def came_through(self, atalho_id: int, since: datetime) -> int:
        """How many messages did, those that were deleted since included."""
        return self.db.value(
            "SELECT count(*) FROM messages WHERE atalho = ?1 AND created_at >= ?2",
            atalho_id,
            since,
        )

    # A message through this person's atalho that the same file could be a repetition of. One that failed is
    # none: they were told to send it again.
    _CAME = (
        "SELECT 1 FROM messages m JOIN attachments a ON a.message_id = m.id"
        " JOIN inbox i ON i.message_id = m.id AND i.status <> 'failed'"
        " WHERE m.user_id = ?1 AND m.created_at >= ?2 AND m.atalho IS NOT NULL AND m.deleted_at IS NULL"
        # Nor is an extrato whose conferência was undone: it is sent again to be compared again.
        " AND NOT EXISTS (SELECT 1 FROM extratos e JOIN conferencias f ON f.id = e.conferencia_id"
        " WHERE e.attachment_id = a.id AND f.undone_at IS NOT NULL)"
    )

    async def may_come_again(self, user_id: int, since: datetime) -> bool:
        """Is there anything that a file, not read yet, could be a repetition of?"""
        return bool(self.db.value(f"{self._CAME} LIMIT 1", user_id, since))

    async def came_again(
        self, user_id: int, original: str | None, text: str, since: datetime
    ) -> bool:
        """Did this file come through this person's atalho with these words, and is it waiting, being worked on
        or handled?"""
        return bool(
            self.db.value(
                f"{self._CAME} AND a.original = ?3 AND COALESCE(m.text, '') = ?4 LIMIT 1",
                user_id,
                since,
                original,
                text.strip(),
            )
        )

    # --- categories ------------------------------------------------------------------------------

    async def list_categories(self) -> list[dict]:
        return self.categories()

    def categories(self) -> list[dict]:
        """The categorias of the casa, the most used first, and before anything is used in the
        order they were made. Of each its `id`, `name` and `description`, how many lançamentos
        it has (`uses`), how many `others` have it that count nowhere (the excluded ones, which
        can come back, and the pending ones), how many `fixos` have or had it, and what it was
        called before (`formerly`).
        A purchase in parcelas counts once."""
        rows = self.db.rows(
            f"""
            SELECT c.id, c.name, c.slug, c.description, COALESCE(t.uses, 0) AS uses,
                   COALESCE(t.excluded, 0) + (
                       SELECT count(*) FROM pending_entries p WHERE p.status = 'open'
                       AND EXISTS (SELECT 1 FROM json_each(p.draft, '$.categories') WHERE normalize(value) = c.slug)
                   ) AS others,
                   (SELECT count(DISTINCT fixo_id) FROM fixo_categories x
                    WHERE x.category_id = c.id) AS fixos,
                   (SELECT json_group_array(slug) FROM former_categories f
                    WHERE f.category_id = c.id) AS formerly
            FROM categories c
            LEFT JOIN (
                SELECT x.category_id, {_USES} AS uses,
                       count(DISTINCT COALESCE(-t.purchase_id, t.id)) - {_USES} AS excluded
                FROM transactions t JOIN transaction_categories x ON x.transaction_id = t.id
                GROUP BY x.category_id
            ) t ON t.category_id = c.id
            ORDER BY uses DESC, c.id
            """
        )
        return [dict(r) | {"formerly": json.loads(r["formerly"])} for r in rows]

    def find_category(self, name: str) -> dict | None:
        """The categoria with this name, whatever its accents and capitals: the one that has it, or
        the one its lançamentos went to when it was renamed or merged."""
        row = self.db.row(
            "SELECT id, name, slug FROM categories WHERE slug = ?1 UNION ALL"
            " SELECT c.id, c.name, c.slug FROM former_categories f"
            " JOIN categories c ON c.id = f.category_id WHERE f.slug = ?1",
            normalize(name),
        )
        return dict(row) if row else None

    async def resolve_category(
        self, name: str, description: str | None = None
    ) -> tuple[int, str, bool]:
        """Find a category by name or create it. -> (id, name, created). Creating one is a
        person's decision: what the model may name is up to tools.Toolbox."""
        return self._category(name, description)

    def _category(self, name: str, description: str | None = None) -> tuple[int, str, bool]:
        if found := self.find_category(name):
            return found["id"], found["name"], False
        return self.add_category(name, description), " ".join(name.split()), True

    def add_category(self, name: str, description: str | None = None) -> int:
        """-> its id. CategoryTaken when the list has that name."""
        name, slug = " ".join(name.split()), normalize(name)
        if not slug:
            raise StoreError("The category name cannot be empty.")
        with self.db.transaction():
            self._free_name(slug)
            return self.db.value(
                "INSERT INTO categories (name, slug, description) VALUES (?1, ?2, ?3) RETURNING id",
                name,
                slug,
                description,
            )

    def _free_name(self, slug: str, than: int | None = None) -> None:
        """No categoria other `than` this one has the name, and from now on it leads to no other."""
        taken = self.db.value(
            "SELECT name FROM categories WHERE slug = ?1 AND id IS NOT ?2", slug, than
        )
        if taken:
            raise CategoryTaken(taken)
        self.db.run("DELETE FROM former_categories WHERE slug = ?1", slug)

    async def rename_category(self, current: str, new: str, description: str | None) -> dict:
        found = self.find_category(current)
        if found is None:
            raise StoreError(f"Category {current!r} does not exist.")
        return {"name": self.change_category(found["id"], new, description)}

    def change_category(self, category_id: int, name: str, description: str | None) -> str:
        """Give it another name, and another description unless that is None. Its lançamentos, the
        pending ones and the history show the new name. -> the name."""
        name, slug = " ".join(name.split()), normalize(name)
        if not slug:
            raise StoreError("The category name cannot be empty.")
        with self.db.transaction():
            was = self.db.row("SELECT name, slug FROM categories WHERE id = ?1", category_id)
            if was is None:
                raise StoreError("This category does not exist any more.")
            self._free_name(slug, than=category_id)
            self.db.run(
                "UPDATE categories SET name = ?2, slug = ?3, description = COALESCE(?4, description)"
                " WHERE id = ?1",
                category_id,
                name,
                slug,
                description,
            )
            if slug != was["slug"]:
                self.lead_to(was["slug"], category_id)
            if name != was["name"]:
                self.entries_changed(filing.has("category_id = ?1", "id"), category_id)
                self.category_now_called(was["name"], name)
                self._word_merge_offers(category_id)
        return name

    def lead_to(self, former: str, category_id: int) -> None:
        self.db.run(
            "INSERT OR REPLACE INTO former_categories (slug, category_id) VALUES (?1, ?2)",
            former,
            category_id,
        )

    def category_now_called(self, old: str, new: str) -> None:
        """What holds the name of a categoria, and not its id, says the new one: pending entries,
        the options of their questions, and the history of lançamentos."""
        same = normalize(old)
        self._drafts_say(same, lambda draft: _called(draft["categories"], same, new))
        self._options_say(same, new)
        self._history_says(same, new)

    def category_left(self, old: str, new: str | None, moved: Collection[int]) -> None:
        """The same when `old` leaves the list: a pending entry loses it, and one that needs another has `new`. So
        do the options of the questions, if there is a `new`, and the history of the lançamentos that `moved` there.
        That of the others goes on saying what they had."""
        same = normalize(old)

        def without(draft: dict[str, Any]) -> list[str]:
            left, needs = draft_left(draft, same)
            return [new] if needs and new is not None else left

        self._drafts_say(same, without)
        if new is not None:
            self._options_say(same, new)
            self._history_says(same, new, moved)

    def _drafts_say(self, slug: str, now: Callable[[dict[str, Any]], list[str]]) -> None:
        for row in self.db.rows(
            "SELECT id, message_id, draft FROM pending_entries"
            " WHERE EXISTS (SELECT 1 FROM json_each(draft, '$.categories') WHERE normalize(value) = ?1)",
            slug,
        ):
            self.db.run(
                "UPDATE pending_entries SET draft = ?2 WHERE id = ?1",
                row["id"],
                row["draft"] | {"categories": now(row["draft"])},
            )
            if row["message_id"] is not None:
                self._changed(row["message_id"])

    def _options_say(self, slug: str, new: str) -> None:
        for row in self.db.rows(
            "SELECT id, options FROM questions WHERE status = 'open' AND pending_id IS NOT NULL"
        ):
            # Each one keeps its place: a tap says the number of the option.
            options = [new if normalize(one) == slug else one for one in row["options"]]
            if options != row["options"]:
                self.db.run("UPDATE questions SET options = ?2 WHERE id = ?1", row["id"], options)
                self._question_changed(row["id"])

    def _history_says(self, slug: str, new: str, of: Collection[int] | None = None) -> None:
        """`of`: only that of these lançamentos and their purchases."""
        for row in self.db.rows(
            "SELECT id, fields FROM entry_changes WHERE instr(fields, ?1) AND (?2 IS NULL"
            " OR transaction_id IN (SELECT value FROM json_each(?2)) OR purchase_id IN"
            " (SELECT purchase_id FROM transactions WHERE id IN (SELECT value FROM json_each(?2))))",
            json.dumps("categories"),
            None if of is None else list(of),
        ):
            fields = []
            for one in row["fields"]:
                if one["field"] == "categories":
                    names = {side: _called(one[side], slug, new) for side in ("before", "after")}
                    if names["before"] == names["after"]:
                        continue  # from one to the other, and now they are the same
                    one = one | names
                fields.append(one)
            if fields != row["fields"]:
                self.db.run("UPDATE entry_changes SET fields = ?2 WHERE id = ?1", row["id"], fields)

    # --- the button that merges two (what it does is in categories.py) ---

    async def offer_merge(
        self, source: int, target: int, *, user_id: int, thread_id: int | None = None
    ) -> int:
        """Put the button in the conversa, for a person to press and confirm. -> its place."""
        with self.db.transaction():
            place = self._add_message(
                direction="out", kind="text", text="", user_id=user_id, thread_id=thread_id
            )
            self.db.run(
                "INSERT INTO merge_offers (message_id, source_id, target_id) VALUES (?1, ?2, ?3)",
                place,
                source,
                target,
            )
            self._word_merge_offers(source)
        return place

    def _word_merge_offers(self, category_id: int) -> None:
        """The buttons that wait say what the two are called now."""
        for row in self.db.rows(
            "SELECT o.message_id, s.name AS source, t.name AS target FROM merge_offers o"
            " JOIN categories s ON s.id = o.source_id JOIN categories t ON t.id = o.target_id"
            " WHERE ?1 IN (o.source_id, o.target_id)",
            category_id,
        ):
            source, target = row["source"], row["target"]
            text = html.escape(f"Juntar {source} com {target}? Fica tudo em {target}.", quote=False)
            self.say_instead(row["message_id"], text)

    def close_merge_offers(self, category_id: int, said: str) -> None:
        """One of the two is about to leave the list: instead of the button there is what happened,
        as light HTML."""
        for row in self.db.rows(
            "DELETE FROM merge_offers WHERE ?1 IN (source_id, target_id) RETURNING message_id",
            category_id,
        ):
            self.say_instead(row["message_id"], said)

    def say_instead(self, message_id: int, text: str) -> None:
        """An item of nheww's says something else from now on, as light HTML."""
        self.db.run("UPDATE messages SET text = ?2 WHERE id = ?1", message_id, text)
        self._changed(message_id)

    # --- the button that creates, changes or ends a fixo (what it does is in fixos.py) ---

    async def offer_fixo(
        self,
        what: str,
        month: str,
        said: str,
        *,
        fixo: int | None = None,
        terms: dict[str, Any] | None = None,
        user_id: int,
        thread_id: int | None = None,
    ) -> int:
        """Put the button in the conversa, for a person to press. `terms`: all of a new fixo, or what
        is to change of one; `said`: what the button does, in words. -> its place."""
        with self.db.transaction():
            place = self.add_line(
                html.escape(said, quote=False), user_id=user_id, thread_id=thread_id
            )
            self.db.run(
                "INSERT INTO fixo_offers (message_id, what, fixo_id, month, terms)"
                " VALUES (?1, ?2, ?3, ?4, ?5)",
                place,
                what,
                fixo,
                month,
                terms,
            )
        return place

    # --- what an item opens the form of ---

    def add_opening(self, text: str, of: Opens, *, removing: bool = False, **columns: Any) -> int:
        """A line about something of the casa's (light HTML), which opens the form of it, or with `removing` the step
        that removes it. -> its place."""
        with self.db.transaction():
            place = self.add_line(text, **columns)
            self.db.run(
                "INSERT INTO opens (message_id, what, number, removing) VALUES (?1, ?2, ?3, ?4)",
                place,
                of.what,
                of.number,
                int(removing),
            )
        return place

    def removed_by(self, by: int, of: Opens, called: str) -> None:
        """Somebody removed it: the buttons that were to do it say who. `called`: "a cota Lazer"."""
        who = self.db.value("SELECT name FROM users WHERE id = ?1", by)
        self.close_removals(of, f"{who} removeu {called}.")

    def close_removals(self, of: Opens, said: str) -> None:
        """It is gone: the buttons that were to remove it say so."""
        for row in self.db.rows(
            "DELETE FROM opens WHERE removing = 1 AND what = ?1 AND number = ?2 RETURNING message_id",
            of.what,
            of.number,
        ):
            self.say_instead(row["message_id"], html.escape(said, quote=False))

    # --- what a message has changed, until people are told ---

    def add_made(self, message_id: int, made: Made) -> None:
        """In the transaction of the change."""
        self.db.run(
            "INSERT INTO changes_made (message_id, tool, what, number, fields, done, whole, line)"
            " VALUES (?1, ?2, ?3, ?4, ?5, ?6, ?7, ?8)",
            message_id,
            made.tool,
            made.what,
            made.number,
            None if made.fields is None else list(made.fields),
            made.done,
            int(made.whole),
            made.line,
        )

    def made(self, message_id: int) -> list[Made]:
        rows = self.db.rows(
            "SELECT tool, what, number, line, fields, done, whole FROM changes_made WHERE message_id = ?1"
            " ORDER BY id",
            message_id,
        )
        return [
            Made(
                **{
                    **row,
                    "fields": None if row["fields"] is None else tuple(row["fields"]),
                    "whole": bool(row["whole"]),
                }
            )
            for row in map(dict, rows)
        ]

    def take_made(self, message_id: int) -> list[Made]:
        """The same, of which people are told in the transaction this is called in."""
        made = self.made(message_id)
        self.db.run("DELETE FROM changes_made WHERE message_id = ?1", message_id)
        return made

    def left_untold(self) -> list[dict]:
        """The events that are over, and what they changed was not told: their message was deleted, and
        nheww stopped just then."""
        return [
            dict(row)
            for row in self.db.rows(
                "SELECT id, message_id, user_id, thread_id FROM inbox WHERE status <> 'queued'"
                " AND message_id IN (SELECT message_id FROM changes_made) ORDER BY id"
            )
        ]

    # --- the link that downloads lançamentos (downloading.py) ---

    def add_download(self, said: str, asked: dict[str, Any], **columns: Any) -> int:
        """Put the link in the conversa, with what it gives in words. -> its place."""
        with self.db.transaction():
            place = self.add_line(html.escape(said, quote=False), **columns)
            self.db.run("INSERT INTO downloads (message_id, asked) VALUES (?1, ?2)", place, asked)
        return place

    def _downloads_follow(self, source: int, target: int) -> None:
        """One categoria was merged into another: the links that had it go on finding its lançamentos."""
        for row in self.db.rows("SELECT message_id, asked FROM downloads"):
            asked = row["asked"]
            if str(source) in asked["categories"]:
                its = (str(target) if one == str(source) else one for one in asked["categories"])
                asked["categories"] = list(dict.fromkeys(its))
                self.db.run(
                    "UPDATE downloads SET asked = ?2 WHERE message_id = ?1",
                    row["message_id"],
                    asked,
                )
                self._changed(row["message_id"])

    # --- counterparties --------------------------------------------------------------------------

    def counterparty(self, name: str) -> int:
        """The number of the one of that name, known or new."""
        number, _ = self._counterparty(name)
        if number is None:
            raise StoreError("A counterparty needs a name.")
        return number

    def _counterparty(self, name: str | None) -> tuple[int | None, str | None]:
        """Find a counterparty by name (case and accents ignored) or create it. -> (id, name),
        or (None, None) when no name was given.

        The name it was first given is the one kept, so every entry with the same shop, company
        or person carries the same name and they add up to one history."""
        name = " ".join((name or "").split())
        slug = normalize(name)
        if not slug:
            return None, None
        # Looked up first: an insert that finds the name taken would still use up an id.
        found = self.db.row("SELECT id, name FROM counterparties WHERE slug = ?1", slug)
        if found is None:
            found = self.db.row(
                "INSERT INTO counterparties (name, slug) VALUES (?1, ?2) RETURNING id, name",
                name,
                slug,
            )
        return found["id"], found["name"]

    async def counterparty_habits(self, mentioned_in: str = "", limit: int = 40) -> list[dict]:
        """What the entries with each known counterparty have been, the most used first: the
        hint for filing the next entry with one of them.

        The `limit` most used are listed, and besides them every one whose name appears, as
        whole words, in `mentioned_in` (what the person wrote or sent), however seldom it was
        used. Only confirmed entries count: a deleted entry is nobody's history.
        -> [{"name", "entries", "uses": [{"kind", "categories", "entries"}, ...]}, ...]
        """
        # Every entry has a counterparty, so this count is one pass over the confirmed entries: in the
        # order they are in, because an index leads to one at a time and takes twice as long.
        rows = self.db.rows(
            f"""
            SELECT p.id, p.name, p.slug, used.kind, used.filed, used.entries, used.latest
            FROM (
                SELECT t.counterparty_id, t.kind, {filing.listed()} AS filed, max(t.id) AS latest,
                       count(DISTINCT COALESCE(-t.purchase_id, t.id)) AS entries
                FROM transactions t NOT INDEXED
                WHERE t.status = 'confirmed'
                GROUP BY t.counterparty_id, t.kind, filed
            ) used
            JOIN counterparties p ON p.id = used.counterparty_id
            ORDER BY p.id, used.entries DESC
            """
        )
        names = {
            str(row["id"]): row["name"] for row in self.db.rows("SELECT id, name FROM categories")
        }
        habits: dict[int, dict] = {}
        for row in rows:
            habit = habits.setdefault(
                row["id"],
                {"name": row["name"], "slug": row["slug"], "entries": 0, "latest": 0, "uses": {}},
            )
            habit["entries"] += row["entries"]
            habit["latest"] = max(habit["latest"], row["latest"])
            its = row["filed"].split(",") if row["filed"] else []
            # The same categorias in another order are the same use.
            use = habit["uses"].setdefault(
                (row["kind"], frozenset(its)),
                {"kind": row["kind"], "categories": [names[one] for one in its], "entries": 0},
            )
            use["entries"] += row["entries"]
        for habit in habits.values():
            habit["uses"] = sorted(
                habit["uses"].values(), key=lambda use: (-use["entries"], use["categories"])
            )
        ranked = sorted(habits.values(), key=lambda h: (-h["entries"], -h["latest"]))
        said = _words(mentioned_in)

        def named(slug: str) -> bool:
            words = _words(slug)
            return len(words.strip()) >= 2 and words in said

        return [
            {"name": h["name"], "entries": h["entries"], "uses": h["uses"]}
            for position, h in enumerate(ranked)
            if position < limit or named(h["slug"])
        ]

    # --- transactions ----------------------------------------------------------------------------

    async def insert_transaction(self, **f: Any) -> dict:
        return self.add(**f)

    def add(self, **f: Any) -> dict:
        """Add an entry. `occurred_at` is when it happened, and its day the household's calendar
        day of it; or else `occurred_on` is the day, and `hour` the household's, None when it is not
        known. When it was recorded is this moment, by the clock: nobody gives it.
        `category_ids`: its categorias, in their order. An expense or an estorno has one at least, and
        otherwise it raises NeedsCategory.
        `counterparty` is a name: the known counterparty of that name, or a new one. Every
        entry has one. `document_lines` are the lines of the document `attachment_id` it was
        made from: they are marked as recorded in the same transaction. So is the `pending`
        entry this one was until now, which `settled_from` (a message) settled.

        A `plan` divides it into parcelas, all of them recorded here, with the hour of
        the purchase and the days and amounts of the plan. (`installments` alone divides the
        `amount` into so many.) Parcelas that a purchase of the ledger lacks join that purchase: the
        line of a fatura after the one of the month before. They take its moment of recording too: a
        purchase has one. `apart`: never, because it is known to be another purchase.

        `cartao_id` is which credit card it was paid with, or None for one that is not registered;
        left out, nobody said (see _cartao). So `conta_id`, the conta the money left or reached,
        and `to_conta_id`, the one a transfer reached (see _contas). `guessed`: which of the two ("conta", "to_conta") nobody
        said, though they are given. `refund_of`: the purchase that an estorno gives back. `conferencia`: the one that recorded it."""
        if (moment := f.get("occurred_at")) is not None:
            moment = moment.astimezone(self.tz)
            f |= {"occurred_on": moment.date(), "hour": moment.time()}
        first_day, hour = f["occurred_on"], f.get("hour")
        divided: Plan | None = f.get("plan")
        if divided is None and (f.get("installments") or 1) > 1:
            divided = plan(_cents(f["amount"]), f["installments"], day=first_day)
        if divided is not None and divided.count == 1:
            f["amount"], divided = Decimal(divided.total) / 100, None
        with self.db.transaction():
            counterparty_id, counterparty = self._counterparty(f.get("counterparty"))
            if counterparty_id is None:
                raise StoreError(
                    "An entry needs a counterparty: who was paid, or who paid. If it is not "
                    "known, ask the person before recording."
                )
            columns = {
                "kind": f["kind"],
                "currency": f["currency"],
                "recorded_at": self.db.clock(),
                "description": f["description"],
                "counterparty_id": counterparty_id,
                "method": f["method"],
                "user_id": f.get("user_id"),
                "category_ids": f.get("category_ids") or (),
                "notes": f.get("notes"),
                "search": _search_text(f["description"], counterparty, f.get("notes")),
                "thread_id": f.get("thread_id"),
                "attachment_id": f.get("attachment_id"),
                "created_by": f.get("created_by"),
                "refund_of": f.get("refund_of"),
            } | self._of_which(f, counterparty)
            if divided is None:
                tx_id = self._add_row(
                    columns
                    | {
                        "amount_cents": _cents(f["amount"]),
                        "occurred_at": _moment(first_day, hour),
                        "occurred_on": first_day,
                    }
                )
            else:
                joined = None if f.get("apart") else self._lacking(divided, f["kind"], counterparty_id, f.get("cartao_id"))  # fmt: skip
                if joined is not None:
                    there = self.db.row(
                        "SELECT recorded_at, occurred_at FROM transactions WHERE purchase_id = ?1"
                        " ORDER BY parcela LIMIT 1",
                        joined,
                    )
                    columns["recorded_at"] = there["recorded_at"]
                    hour = hour or _hour(there["occurred_at"])
                purchase = joined or self.db.value(
                    "INSERT INTO purchases (parcelas, month, day_of_month) VALUES (?1, ?2, ?3)"
                    " RETURNING id",
                    divided.count,
                    divided.month,
                    divided.day_of_month,
                )
                columns["purchase_id"] = purchase
                if "cartao_id" not in f and (
                    its := self.db.value(
                        "SELECT max(cartao_id) FROM transactions WHERE purchase_id = ?1", joined
                    )
                ):
                    f["cartao_id"] = its
                if "conta_id" not in f and (
                    its := self.db.value(
                        "SELECT max(conta_id) FROM transactions WHERE purchase_id = ?1"
                        " AND NOT conta_filled",
                        joined,
                    )
                ):
                    f["conta_id"] = its
                columns |= self._of_which(f, counterparty)
                tx_id, *others = [
                    self._add_row(
                        columns
                        | {
                            "parcela": one.number,
                            "amount_cents": one.cents,
                            "occurred_at": _moment(one.day, hour),
                            "occurred_on": one.day,
                        }
                    )
                    for one in divided.parcelas
                ]
            whole = divided is not None and bool(others)
            if f.get("document_lines"):
                self._settle_lines(f["attachment_id"], f["document_lines"], "recorded", tx_id)
            if f.get("pending"):
                self.settle_pending(
                    f["pending"], "recorded", f.get("settled_by"), f.get("settled_from"), tx_id
                )
                self.db.run(
                    "UPDATE messages SET whole = ?2 WHERE transaction_id = ?1", tx_id, whole
                )
            self.keep_change(
                tx_id,
                "registrado",
                f.get("created_by"),
                f.get("thread_id"),
                whole=whole,
                conferencia=f.get("conferencia"),
                touched=[
                    {"table": "transactions", "id": one, "before": None}
                    for one in ([tx_id] if divided is None else [tx_id, *others])
                ],
            )
            if divided is not None:
                self.entries_changed("id = ?1", tx_id)  # a purchase it joined is shown somewhere
            saved = self._transaction(tx_id, whole=whole)
        assert saved is not None  # noqa: S101 - it was added above
        return saved

    def live_cartoes(self) -> dict[int, str]:
        """The credit cards of the casa, by number (what is worked out of them is in cartoes.py)."""
        rows = self.db.rows("SELECT id, name FROM cartoes WHERE removed_at IS NULL ORDER BY id")
        return {row["id"]: row["name"] for row in rows}

    @staticmethod
    def _on_a_card(kind: str, method: str) -> bool:
        return kind in IN_CATEGORIES and method == "credit_card"

    def _cartao(self, kind: str, method: str, said: Mapping[str, Any]) -> int | None:
        """The cartão of an entry. An expense or an estorno by credit card, and nothing else that was
        spent, is of the one that was `said`; when nobody said, of the only one there is. A transfer
        is of the one whose fatura it is said to have paid."""
        if kind == "transfer":
            return said.get("cartao_id")
        if not self._on_a_card(kind, method):
            return None
        if "cartao_id" in said:
            return said["cartao_id"]
        there = list(self.live_cartoes())
        return there[0] if len(there) == 1 else None

    def _of_which(self, f: Mapping[str, Any], counterparty: str | None) -> dict[str, Any]:
        """The cartão and the contas of an entry that is being recorded."""
        cartao = self._cartao(f["kind"], f["method"], f)
        now = f | {"cartao_id": cartao, "user_id": f.get("user_id"), "counterparty": counterparty}
        guessed = {f"{name}_filled": True for name in f.get("guessed", ())}
        return {"cartao_id": cartao} | self._contas(now, f) | guessed

    def live_contas(self) -> dict[int, str]:
        """The contas of the casa, by number (contas.py has the rest of them)."""
        rows = self.db.rows("SELECT id, name FROM contas WHERE removed_at IS NULL ORDER BY id")
        return {row["id"]: row["name"] for row in rows}

    def principal_conta(self, person: int | None) -> int | None:
        """The one that counts for this person when nobody says which (contas.py)."""
        return self.db.value(
            "SELECT conta_id FROM conta_owners WHERE user_id = ?1 AND principal", person
        )

    def called(self, name: str | None) -> int | None:
        """The person of the casa with this name, or the only one with this first name."""
        wanted = normalize(name or "")
        people = [
            (row["id"], normalize(row["name"])) for row in self.db.rows("SELECT * FROM users")
        ]
        found = [number for number, one in people if one == wanted] or [
            number for number, one in people if one.split()[:1] == [wanted]
        ]
        return found[0] if len(found) == 1 else None

    def _contas(
        self, now: Mapping[str, Any], said: Mapping[str, Any], was: sqlite3.Row | None = None
    ) -> dict[str, Any]:
        """The contas of an entry, as moved.py settles them. `now` has the name of its `counterparty`;
        `was`: its row before it was corrected."""

        def facts(one: Mapping[str, Any] | sqlite3.Row, counterparty: str | None) -> moved.Facts:
            receiver = self.called(counterparty) if one["kind"] == "transfer" else None
            return moved.Facts(
                one["kind"], one["method"], one["user_id"], receiver, one["cartao_id"]
            )

        before = None
        if was is not None:
            party = self.db.value(
                "SELECT name FROM counterparties WHERE id = ?1", was["counterparty_id"]
            )
            before = (
                facts(was, party),
                moved.Sides(
                    moved.Side(was["conta_id"], bool(was["conta_filled"])),
                    moved.Side(was["to_conta_id"], bool(was["to_conta_filled"])),
                ),
            )
        names = {"conta_id": "conta", "to_conta_id": "to"}
        try:
            sides = moved.settle(
                facts(now, now["counterparty"]),
                {names[column]: said[column] for column in names if column in said},
                before,
                principal=self.principal_conta,
                pays=lambda cartao: self.db.value(
                    "SELECT c.id FROM cartoes k JOIN contas c ON c.id = k.conta_id"
                    " WHERE k.id = ?1 AND c.removed_at IS NULL",
                    cartao,
                ),
            )
        except moved.SameConta as exc:
            raise SameConta(
                "Nothing was saved: a transfer goes from one account to another, and these two are "
                "the same one."
            ) from exc
        return {
            "conta_id": sides.conta.conta,
            "conta_filled": sides.conta.filled,
            "to_conta_id": sides.to.conta,
            "to_conta_filled": sides.to.filled,
        }

    def contas_filled(self, tx_id: int) -> tuple[bool, bool]:
        """Did nheww fill in the conta of an entry, and the one it went to? Nobody said them then."""
        row = self.db.row("SELECT * FROM transactions WHERE id = ?1", tx_id)
        return bool(row["conta_filled"]), bool(row["to_conta_filled"])

    def _add_row(self, columns: Mapping[str, Any]) -> int:
        """One of _ROW_SELECT: what is in the table, and its `category_ids`."""
        its = {name: value for name, value in columns.items() if name != "category_ids"}
        self._refuse_unfiled(columns)
        places = ", ".join(f"?{i}" for i in range(1, len(its) + 1))
        added = self.db.value(
            f"INSERT INTO transactions ({', '.join(its)}) VALUES ({places}) RETURNING id",
            *its.values(),
        )
        filing.file(self.db, added, columns["category_ids"])
        return added

    @staticmethod
    def _refuse_unfiled(row: Mapping[str, Any]) -> None:
        if row["kind"] in IN_CATEGORIES and not row["category_ids"]:
            raise NeedsCategory(row["kind"])

    def _lacking(
        self, divided: Plan, kind: str, counterparty_id: int, cartao: int | None = None
    ) -> int | None:
        """The purchase these parcelas belong to: with the same counterparty, in as many parcelas of
        the same amount, begun in the same month (or the one next to it: a fatura may have a day
        of its own), on the same cartão as far as is known, and without any of them. The oldest, when
        two are alike."""
        first = divided.parcelas[0]
        for row in self.db.rows(
            "SELECT DISTINCT q.id, q.month, q.day_of_month FROM purchases q"
            " JOIN transactions t ON t.purchase_id = q.id"
            " WHERE q.parcelas = ?1 AND t.status = 'confirmed' AND t.kind = ?2"
            " AND (?6 IS NULL OR COALESCE(t.cartao_id, ?6) = ?6)"
            " AND t.counterparty_id = ?3 AND abs(t.amount_cents - ?4) < q.parcelas"
            f" AND NOT EXISTS (SELECT 1 FROM transactions e WHERE e.purchase_id = q.id AND e.parcela {_IN_LIST.format(n=5)})"
            " ORDER BY q.id",
            divided.count,
            kind,
            counterparty_id,
            divided.parcelas[-1].cents,
            [one.number for one in divided.parcelas],
            cartao,
        ):
            expected = day_of(row["month"], row["day_of_month"], first.number)
            if abs((expected - first.day).days) <= _MONTH:
                return row["id"]
        return None

    async def get_transaction(self, tx_id: int, *, whole: bool = False) -> dict | None:
        """`whole`: of a purchase in parcelas, all of it."""
        return self._transaction(tx_id, whole=whole)

    async def as_recorded(self, tx_id: int) -> dict | None:
        """The whole purchase, when the entry stands for what was recorded with it."""
        return self._transaction(tx_id, whole=self.stands_for_all(tx_id))

    def stands_for_all(self, tx_id: int) -> bool:
        """Is it the first of several parcelas that were recorded together?"""
        return bool(
            self.db.value(
                "SELECT 1 FROM transactions t JOIN transactions e ON e.purchase_id = t.purchase_id"
                f" WHERE t.id = ?1 AND e.id <> t.id AND e.thread_id IS t.thread_id AND {_FIRST}",
                tx_id,
            )
        )

    def _told(self, rows: Iterable[sqlite3.Row]) -> list[dict]:
        """Rows of _TX_SELECT, each as what was recorded with it."""
        return [
            self._whole(row["purchase"])
            if row["purchase"] is not None and self.stands_for_all(row["id"])
            else self._tx(row)
            for row in rows
        ]

    def _transaction(self, tx_id: int, *, whole: bool = False) -> dict | None:
        row = self.db.row(_TX_SELECT + " WHERE t.id = ?1", tx_id)
        if row is None:
            return None
        return self._whole(row["purchase"]) if whole and row["purchase"] else self._tx(row)

    def _whole(self, purchase: int) -> dict:
        """A purchase as one entry, with the number of its first parcela. The excluded ones are in
        none of its values, unless all of them are."""
        rows = self.db.rows(
            _TX_SELECT + " WHERE t.purchase_id = ?1 ORDER BY t.parcela, t.id", purchase
        )
        if len(rows) == 1:
            return self._tx(rows[0])
        live = [row for row in rows if row["status"] == "confirmed"] or rows
        amounts = [row["amount"] for row in live]
        each = each_of(amounts)
        return self._tx(live[0]) | {
            "id": rows[0]["id"],
            "amount": _reais(sum(amounts)),
            "installment": None,
            "each": _reais(each) if each is not None else None,
            "recorded": [row["installment"] for row in live],
            "whole": True,
        }

    async def parcelas(self, tx_id: int) -> list[dict]:
        """Every parcela there is of the purchase of an entry, in order; none, when it is not in
        parcelas."""
        rows = self.db.rows(
            _TX_SELECT + " WHERE q.parcelas > 1 AND t.purchase_id ="
            " (SELECT purchase_id FROM transactions WHERE id = ?1) ORDER BY t.parcela",
            tx_id,
        )
        return [self._tx(row) for row in rows]

    def entries(self, ids: Collection[int]) -> list[dict]:
        """These entries, the latest day first, and of one day the last recorded."""
        rows = self.db.rows(
            _TX_SELECT
            + f" WHERE t.id {_IN_LIST.format(n=1)} ORDER BY t.occurred_on DESC, t.id DESC",
            json.dumps(list(ids)),
        )
        return [self._tx(r) for r in rows]

    def refuse_deleted(self, tx_id: int) -> None:
        """Raise StoreError if the entry is deleted. A deleted entry is not corrected: it would
        stay out of every total while the person is told it was updated."""
        if self.db.value("SELECT status FROM transactions WHERE id = ?1", tx_id) == "void":
            raise StoreError(
                f"Entry #{tx_id} is deleted, so it cannot be corrected. Nothing was changed. Tell "
                "the person so and offer to restore it, in one ask_question with this "
                'transaction_id ("O lançamento #31 está excluído. Posso restaurar e já corrigir para '
                'R$ 54,00?"). If they accept, call restore_transaction and then make the correction.'
            )

    async def update_transaction(
        self, tx_id: int, changes: dict[str, Any], **how: Any
    ) -> dict | None:
        return self.correct(tx_id, changes, **how)

    def correct(
        self,
        tx_id: int,
        changes: dict[str, Any],
        *,
        day: date | None = None,
        time: dt_time | Literal["none"] | None = None,
        by: int | None = None,
        thread_id: int | None = None,
        revision: int | None = None,
        whole: bool = False,
        guessed: Collection[str] = (),
        conferencia: int | None = None,
    ) -> dict | None:
        """Change an entry; a deleted one is refused (see refuse_deleted). Every correction, by
        nheww or in the app, is made here. `by` is who made it, or asked nheww for it in
        `thread_id`. With the `revision` (see marks) the entry had when the person began, it
        raises Outdated if somebody changed it meanwhile.

        `day` and `time` (local) move when it happened; the one not given is kept, so "foi
        ontem" keeps the hour and "foi às 20h" keeps the day. A `time` of "none" says that the hour is
        not known.
        `counterparty` among the changes is a name, looked up or created; it can be changed but not taken
        away. `categories` are the names of all it has from now on, in their order (one that is created gets
        the `category_description`), and `category_ids` the same by number. An expense or an estorno that
        would have none raises NeedsCategory.

        `whole`: of a purchase in parcelas, every one is corrected, also those of months that are
        over (months_over says which), but for the excluded ones. The `amount` is then the one of
        the whole purchase, which is divided again (or `each`, that of every parcela), and `day`
        the one of the first parcela, which the others follow. `installments` divides it into
        another number of them: also an entry that was not in parcelas. One that has a categoria of
        its own keeps it, unless that is what is taken away (filing.after).

        `guessed`: as in `add`. `conferencia`: the one that found it on an extrato, which is in its history also when nothing changed."""
        changes = dict(changes)
        each = changes.pop("each", None)
        categories = changes.pop("categories", None)
        category_description = changes.pop("category_description", None)
        renamed = "counterparty" in changes
        new_counterparty = changes.pop("counterparty", None)
        count = changes.pop("installments", 0)  # 0: as it is
        unknown = set(changes) - set(_TX_COLUMNS)
        if unknown:
            raise ValueError(f"unknown transaction columns: {sorted(unknown)}")
        amount = changes.pop("amount", None)
        with self.db.transaction():
            if revision is not None:
                self.refuse_outdated(tx_id, revision)
            before = self._transaction(tx_id)
            if before is None:
                return None
            again = count != 0 and (count or 1) != (before["installments"] or 1)
            whole = whole or again
            before = self._transaction(tx_id, whole=whole)
            assert before is not None  # noqa: S101 - as just above
            were = {} if conferencia is None else self.rows_of(tx_id)
            if before["status"] == "void":
                self.refuse_deleted(tx_id)
            if changes.get("kind", before["kind"]) != before["kind"] and self.kind_stays(tx_id):
                raise KindStays(
                    f"Nothing was changed: the kind of #{tx_id} stays, because it is in installments or is "
                    "what a fixo came to. A person can exclude it in the app, and then it is recorded again."
                )
            if categories is not None:
                changes["category_ids"] = [
                    self._category(one, category_description)[0] for one in categories
                ]
            if renamed:
                changes["counterparty_id"], _ = self._counterparty(new_counterparty)
                if changes["counterparty_id"] is None:
                    raise StoreError(
                        "An entry cannot be left without a counterparty. Give the new one."
                    )
            rows = self._corrected(tx_id, whole)
            if again:
                kind = changes.get("kind", before["kind"])
                rows = self._redivide(tx_id, rows, count or 1, kind)
            amounts = [row["amount_cents"] for row in rows]
            total = _cents(before["amount"] if amount is None else amount)
            if each is not None:
                amounts = [_cents(each)] * len(rows)
            elif again or total != sum(amounts):
                amounts = self._split(total, len(rows))
            days = self._days(rows, day, again=again)
            seen = [one["id"] for one in map(self.find_category, before["categories"]) if one]
            for row, amount, on in zip(rows, amounts, days, strict=True):
                its = changes | {"amount_cents": amount}
                if "category_ids" in its:
                    its["category_ids"] = filing.after(row["category_ids"], seen, its["category_ids"])  # fmt: skip
                self._correct_row(row, its, on, time, guessed)
            after = self._transaction(tx_id, whole=whole)
            assert after is not None  # noqa: S101 - nothing takes away the first one
            fields = [
                {"field": name, "before": before[name], "after": after[name]}
                for name in _TOLD
                if before[name] != after[name]
            ]
            # A parcela that had a value of its own may change when the purchase as a whole does not. What categorias
            # it lost by that is told.
            own = {one for row in rows for one in row["category_ids"]} - set(seen)
            if own and "category_ids" in changes and set(before["categories"]) == set(after["categories"]):  # fmt: skip
                left = {one for row in self._corrected(tx_id, whole) for one in row["category_ids"]}
                if gone := [one["name"] for one in self.categories() if one["id"] in own - left]:
                    had = [*before["categories"], *gone]
                    fields.append({"field": "categories", "before": had, "after": after["categories"]})  # fmt: skip
            now = {row["id"]: _said(row) for row in self._corrected(tx_id, whole)}
            if (
                conferencia is not None
                or fields
                or any(now[row["id"]] != _said(row) for row in rows)
            ):
                self.keep_change(
                    tx_id,
                    "atualizado" if conferencia is None else "conferido",
                    by,
                    thread_id,
                    fields,
                    whole=whole and len(rows) > 1,
                    conferencia=conferencia,
                    touched=self.differences(were, tx_id),
                )
                self.entries_changed("id = ?1", tx_id)
        return after

    def arrange(
        self,
        tx_id: int,
        parcelas: Mapping[int, tuple[date, int | None]],
        changes: dict[str, Any],
        *,
        conferencia: int,
        by: int | None = None,
        plan: tuple[int, str, int] | None = None,
        number: int | None = None,
        whole: bool = False,
        always: bool = True,
        done: str = "conferido",
    ) -> None:
        """Put the purchase of an entry as a fatura says it is (inparcelas.py): each of these `parcelas` on its day, with its cents unless they stay. One that is not there is added, like the
        entry. No other is touched, and none is taken away. `changes`: columns of all of them.

        `plan`: into how many it was divided, and the month and the day of the month it began. `number`: which parcela the entry becomes, when it was in none.
        `whole`: it is told as done to the purchase, and otherwise to the entry. `always`: also when nothing changed."""
        with self.db.transaction():
            were = self.rows_of(tx_id)
            before = self._transaction(tx_id, whole=whole)
            assert before is not None  # noqa: S101 - it was found just now
            if plan is not None:
                its = self.db.value("SELECT purchase_id FROM transactions WHERE id = ?1", tx_id)
                if its is None:
                    its = self.db.value(
                        "INSERT INTO purchases (parcelas, month, day_of_month) VALUES (?1, ?2, ?3) RETURNING id",
                        *plan,
                    )
                else:
                    self.db.run(
                        "UPDATE purchases SET parcelas = ?2, month = ?3, day_of_month = ?4 WHERE id = ?1",
                        its,
                        *plan,
                    )
                if number is not None:
                    self.db.run(
                        "UPDATE transactions SET purchase_id = ?2, parcela = ?3 WHERE id = ?1",
                        tx_id,
                        its,
                        number,
                    )
            like = self.db.row(self._ROW_SELECT + " WHERE t.id = ?1", tx_id)
            assert like is not None  # noqa: S101 - as above
            there = {row["parcela"]: row for row in self._corrected(tx_id, True)}
            new = []
            for which, (day, cents) in sorted(parcelas.items()):
                row = there.get(which)
                if row is None:
                    one = self._add_row({**dict(like), "id": None, "parcela": which})
                    row = self.db.row(self._ROW_SELECT + " WHERE t.id = ?1", one)
                    assert row is not None  # noqa: S101 - it was added above
                    new.append(one)
                wanted = changes | {"amount_cents": row["amount_cents"] if cents is None else cents}
                if day != row["occurred_on"] or any(row[name] != to for name, to in wanted.items()):
                    self._correct_row(row, wanted, day, "none" if day != row["occurred_on"] else None)  # fmt: skip
            touched = self.differences(were, tx_id)
            if not touched and not always:
                return
            after = self._transaction(tx_id, whole=whole)
            assert after is not None  # noqa: S101 - as above
            added = done == "registrado"
            fields = [
                {"field": name, "before": before[name], "after": after[name]}
                for name in _TOLD
                if before[name] != after[name] and not added
            ]
            self.keep_change(
                new[0] if added else tx_id,
                done,
                by,
                None,
                fields,
                whole=len(new) > 1 if added else whole,
                conferencia=conferencia,
                touched=touched,
            )
            self.entries_changed("id = ?1", tx_id)

    @staticmethod
    def _split(cents: int, count: int) -> list[int]:
        try:
            return split(cents, count)
        except ValueError as exc:
            raise TooSmall(f"Nothing was changed: {exc}.") from exc

    _ROW_SELECT = f"SELECT t.*, {filing.ids()} FROM transactions t"

    def _corrected(self, tx_id: int, whole: bool) -> list[sqlite3.Row]:
        """What a correction of an entry corrects, in the order of the parcelas."""
        rows = self.db.rows(
            self._ROW_SELECT + " WHERE t.status = 'confirmed' AND t.purchase_id ="
            " (SELECT purchase_id FROM transactions WHERE id = ?1) ORDER BY t.parcela",
            tx_id,
        )
        return (
            rows if whole and rows else self.db.rows(self._ROW_SELECT + " WHERE t.id = ?1", tx_id)
        )

    def divisible(self, tx_id: int) -> bool:
        """Can the number of its parcelas be corrected? Of a purchase that is not all there (some were
        paid before it was told, or are excluded) nobody knows what there is to divide."""
        row = self.db.row(
            "SELECT q.parcelas, (SELECT count(*) FROM transactions WHERE purchase_id = q.id"
            " AND status = 'confirmed') AS there FROM purchases q"
            " JOIN transactions t ON t.purchase_id = q.id WHERE t.id = ?1",
            tx_id,
        )
        return row is None or row["parcelas"] == row["there"]

    def gives_back(self, tx_id: int) -> list[int]:
        """The purchase that this estorno gives back, when it is known and there."""
        return self._linked("SELECT refund_of FROM transactions WHERE id = ?1", tx_id)

    def given_back(self, tx_id: int) -> list[int]:
        """The estornos of this purchase."""
        return self._linked("SELECT id FROM transactions WHERE refund_of = ?1", tx_id)

    def _linked(self, which: str, tx_id: int) -> list[int]:
        rows = self.db.rows(
            f"SELECT id FROM transactions WHERE status = 'confirmed' AND id IN ({which}) ORDER BY occurred_on, id",
            tx_id,
        )
        return [row["id"] for row in rows]

    def kind_stays(self, tx_id: int) -> bool:
        """Is its kind what it has to be? Only an expense is in parcelas, and what a fixo came to is of
        the kind of the fixo."""
        return bool(
            self.db.value(
                "SELECT COALESCE(q.parcelas, 1) > 1"
                " OR EXISTS (SELECT 1 FROM previstos WHERE transaction_id = t.id)"
                " FROM transactions t LEFT JOIN purchases q ON q.id = t.purchase_id WHERE t.id = ?1",
                tx_id,
            )
        )

    def excluded_together(self, tx_id: int, *, whole: bool = False) -> int:
        """How many lançamentos restore_transaction would bring back."""
        return self.db.value(
            "SELECT count(*) FROM transactions WHERE status = 'void' AND (id = ?1 OR excluded_in ="
            " (SELECT excluded_in FROM transactions WHERE status = 'void' AND (id = ?1 OR (?2 AND"
            " purchase_id = (SELECT purchase_id FROM transactions WHERE id = ?1)))"
            " ORDER BY excluded_at DESC, excluded_in DESC LIMIT 1))",
            tx_id,
            whole,
        )

    def _redivide(
        self, tx_id: int, rows: list[sqlite3.Row], count: int, kind: str
    ) -> list[sqlite3.Row]:
        """Give a purchase another number of parcelas. New ones are like the first, and what pointed
        at one that is gone points at the first from now on."""
        if not self.divisible(tx_id):
            raise NotDivisible(
                "The number of installments of this purchase cannot be changed, because not all of "
                "them are in the ledger. Nothing was changed. A person can exclude the purchase in "
                "the app, and then it is recorded again."
            )
        if count > 1 and kind != "expense":
            raise NotDivisible("Only an expense is divided into installments. Nothing was changed.")
        first = dict(rows[0])
        purchase = first["purchase_id"]
        if purchase is None:
            purchase = self.db.value(
                "INSERT INTO purchases (parcelas, month, day_of_month) VALUES (1, ?1, ?2)"
                " RETURNING id",
                *begun(first["occurred_on"], 1),
            )
            self.db.run(
                "UPDATE transactions SET purchase_id = ?2, parcela = 1 WHERE id = ?1",
                first["id"],
                purchase,
            )
        if len(rows) == 1:  # what was done to it until now was done to all there was
            self.db.run(
                "UPDATE entry_changes SET transaction_id = NULL, purchase_id = ?2"
                " WHERE transaction_id = ?1",
                first["id"],
                purchase,
            )
        for row in rows[count:]:
            self._take_away(row, first["id"])
        self.db.run("UPDATE purchases SET parcelas = ?2 WHERE id = ?1", purchase, count)
        for number in range(len(rows) + 1, count + 1):
            self._add_row({**first, "id": None, "purchase_id": purchase, "parcela": number})
        return self._corrected(first["id"], True)

    def _take_away(self, row: sqlite3.Row, instead: int) -> None:
        for table in (
            "messages",
            "questions",
            "pending_entries",
            "previstos",
            "document_lines",
            "conciliacoes",
        ):
            self.db.run(
                f"UPDATE {table} SET transaction_id = ?2 WHERE transaction_id = ?1",
                row["id"],
                instead,
            )
        self.db.run(
            "UPDATE entry_changes SET transaction_id = NULL, purchase_id = ?2, parcela = ?3"
            " WHERE transaction_id = ?1",
            row["id"],
            row["purchase_id"],
            row["parcela"],
        )
        self.remember_former(row["purchase_id"], row["id"])
        self.db.run("DELETE FROM transactions WHERE id = ?1", row["id"])

    def remember_former(self, purchase: int, tx_id: int) -> None:
        self.db.run(
            "UPDATE purchases SET former = json_insert(former, '$[#]', ?2) WHERE id = ?1",
            purchase,
            tx_id,
        )

    def _days(self, rows: list[sqlite3.Row], day: date | None, *, again: bool) -> list[date]:
        """When each of the rows happens, once the first of them does on `day`."""
        was = [row["occurred_on"] for row in rows]
        purchase = self.db.row("SELECT * FROM purchases WHERE id = ?1", rows[0]["purchase_id"])
        if purchase is None:
            return [day or was[0]]
        month, day_of_month = purchase["month"], purchase["day_of_month"]
        # One parcela that is moved by itself leaves the purchase when it was.
        if day is not None and day != was[0] and (len(rows) > 1 or purchase["parcelas"] == 1):
            month, day_of_month = begun(day, rows[0]["parcela"])
            self.db.run(
                "UPDATE purchases SET month = ?2, day_of_month = ?3 WHERE id = ?1",
                purchase["id"],
                month,
                day_of_month,
            )
            again = True
        if not again or len(rows) == 1:
            return [day or was[0], *was[1:]]
        return [day_of(month, day_of_month, row["parcela"]) for row in rows]

    def _correct_row(
        self,
        row: sqlite3.Row,
        changes: dict[str, Any],
        day: date,
        time: dt_time | Literal["none"] | None,
        guessed: Collection[str] = (),
    ) -> None:
        hour = _hour(row["occurred_at"]) if time is None else None if time == "none" else time
        now = {**dict(row), **changes}
        if changes.keys() & {"kind", "category_ids"}:
            self._refuse_unfiled(now)
        if changes.get("to_conta_id") and "cartao_id" not in changes:
            now["cartao_id"] = None  # it went to a conta, and so paid no fatura
        counterparty = self.db.value(
            "SELECT name FROM counterparties WHERE id = ?1", now["counterparty_id"]
        )
        # What it was of stays, unless it is said, or it only now is something by credit card.
        was = (row["kind"] == "transfer", self._on_a_card(row["kind"], row["method"]))
        same = was == (now["kind"] == "transfer", self._on_a_card(now["kind"], now["method"]))
        said = {"cartao_id": now["cartao_id"]} if same or "cartao_id" in changes else {}
        now["cartao_id"] = self._cartao(now["kind"], now["method"], said)
        contas = self._contas(now | {"counterparty": counterparty}, changes, row)
        columns = changes | contas | {f"{name}_filled": True for name in guessed}
        columns |= {
            "cartao_id": now["cartao_id"],
            "occurred_at": _moment(day, hour),
            "occurred_on": day,
            "search": _search_text(now["description"], counterparty, now["notes"]),
            # Of the purchase it gave back, for as long as it is an estorno.
            "refund_of": now["refund_of"] if now["kind"] == "refund" else None,
        }
        if (categories := columns.pop("category_ids", None)) is not None:
            if list(categories) != row["category_ids"]:
                filing.file(self.db, row["id"], categories)
        assignments = ", ".join(f"{column} = ?{i}" for i, column in enumerate(columns, start=2))
        self.db.run(
            f"UPDATE transactions SET updated_at = now(), {assignments} WHERE id = ?1",
            row["id"],
            *columns.values(),
        )

    async def months_over(
        self,
        tx_id: int,
        *,
        day: date | None = None,
        installments: int | None = 0,
        each: Decimal | None = None,
    ) -> list[str]:
        """The months before this one ("2026-08") whose figures a correction of a whole purchase
        changes: where its parcelas are, and where the day and the number of them would put them. When
        the last ones are taken off and the others go on costing what they did (`each`), only where those
        were: a shop that took a purchase back does not charge the rest of it."""
        rows = self._corrected(tx_id, True)
        stay = rows[: installments or 0]
        if (
            0 < len(stay) < len(rows)
            and day is None
            and all(row["amount_cents"] == _cents(each or 0) for row in stay)
        ):
            rows, installments = rows[len(stay) :], 0
        days = {row["occurred_on"] for row in rows}
        count = (installments or 1) if installments != 0 else len(rows)
        if rows and (day is not None or count != len(rows)):
            number = rows[0]["parcela"] or 1
            month, day_of_month = begun(day or rows[0]["occurred_on"], number)
            days |= {day_of(month, day_of_month, number + n) for n in range(count)}
        this_month = f"{self.db.today():%Y-%m}"
        return sorted({f"{one:%Y-%m}" for one in days if f"{one:%Y-%m}" < this_month})

    async def restore_transaction(
        self,
        tx_id: int,
        by: int | None = None,
        thread_id: int | None = None,
        *,
        whole: bool = False,
    ) -> dict | None:
        """Bring an excluded entry back, as it was, with the parcelas that were excluded together
        with it; `whole`: with those that were excluded last of its purchase. One that is not
        excluded stays as it is.
        (There is no opposite here: only a person excludes, and exclusion.py is how.)"""
        with self.db.transaction():
            row = self.db.row(
                "SELECT t.id, t.excluded_in FROM transactions t WHERE t.status = 'void' AND (t.id = ?1"
                " OR (?2 AND t.purchase_id = (SELECT purchase_id FROM transactions WHERE id = ?1)))"
                " ORDER BY t.excluded_at DESC, t.excluded_in DESC LIMIT 1",
                tx_id,
                whole,
            )
            if row is not None:
                back = self.db.run(
                    "UPDATE transactions SET status = 'confirmed', excluded_at = NULL,"
                    " excluded_in = NULL, updated_at = now()"
                    " WHERE status = 'void' AND (id = ?1 OR excluded_in = ?2)",
                    row["id"],
                    row["excluded_in"],
                )
                self.keep_change(row["id"], "restaurado", by, thread_id, whole=back > 1)
                self.entries_changed("id = ?1", tx_id)
                whole = whole or back > 1
        return self._transaction(tx_id, whole=whole)

    # --- what happened to each entry -------------------------------------------------------------

    def keep_change(
        self,
        tx_id: int,
        done: str,
        by: int | None,
        thread_id: int | None = None,
        fields: Sequence[dict[str, Any]] = (),
        *,
        whole: bool = False,
        conferencia: int | None = None,
        touched: Sequence[dict[str, Any]] | None = None,
    ) -> int:
        """-> its number. `whole`: it was done to the purchase the entry is a parcela of. `conferencia`: which
        one did it. People are not notified of those: there may be hundreds. `touched`: of one of those, the rows it wrote,
        as `differences` tells them, by which it can be undone."""
        return self.db.value(
            "INSERT INTO entry_changes"
            " (transaction_id, purchase_id, done, user_id, thread_id, fields, at, conferencia_id, notified, touched)"
            " SELECT CASE WHEN ?6 THEN NULL ELSE id END, CASE WHEN ?6 THEN purchase_id END,"
            " ?2, ?3, ?4, ?5, now(), ?7, ?7 IS NOT NULL, ?8 FROM transactions WHERE id = ?1 RETURNING id",
            tx_id,
            done,
            by,
            thread_id,
            list(fields),
            whole,
            conferencia,
            list(touched) if conferencia is not None and touched is not None else None,
        )

    # --- the rows that a conferência writes, as they are in their tables --------------------------

    _KEPT = ("transactions", "purchases")  # whose rows are put back

    def rows_of(self, tx_id: int) -> dict[tuple[str, int], dict[str, Any]]:
        """The row of an entry, with the numbers of its categorias (`category_ids`); of a purchase in parcelas all of
        them, and its own."""
        found = {}
        for table, which in (
            (
                "transactions",
                "id = ?1 OR purchase_id = (SELECT purchase_id FROM transactions WHERE id = ?1)",
            ),
            ("purchases", "id = (SELECT purchase_id FROM transactions WHERE id = ?1)"),
        ):
            for row in self.db.rows(f"SELECT {self._raw(table)} AS it FROM {table} WHERE {which}", tx_id):  # fmt: skip
                it = json.loads(row["it"])
                if table == "transactions":
                    it["category_ids"] = filing.of_entry(self.db, it["id"])
                found[table, it["id"]] = it
        return found

    def _raw(self, table: str) -> str:
        """All that is in a row, as SQLite has it."""
        names = [row["name"] for row in self.db.rows(f"SELECT name FROM pragma_table_info('{table}')")]  # fmt: skip
        return f"json_object({', '.join(f"'{name}', {name}" for name in names)})"

    def differences(
        self, were: Mapping[tuple[str, int], dict[str, Any]], tx_id: int
    ) -> list[dict[str, Any]]:
        """What became of those rows since `were` (rows_of), as entry_changes.touched has it."""
        touched = []
        for (table, number), now in self.rows_of(tx_id).items():
            was = were.get((table, number))
            columns = [c for c in now if c != "updated_at" and was is not None and was[c] != now[c]]
            if was is None or columns:
                one: dict[str, Any] = {"table": table, "id": number, "before": None}
                if was is not None:
                    one["before"] = {c: was[c] for c in columns}
                    one["after"] = {c: now[c] for c in columns}
                touched.append(one)
        return touched

    def put_back(
        self,
        tx_id: int,
        touched: Iterable[Mapping[str, Any]],
        by: int,
        conferencia: int,
        *,
        whole: bool = False,
    ) -> None:
        """Undo what a conferência did to an entry and the rows that belong to it, the last of it first. What something else has changed since then
        stays, and so does what referred to a categoria, for instance, that is gone."""
        before = self._transaction(tx_id, whole=whole)
        assert before is not None  # noqa: S101 - its change goes with it
        for one in touched:
            table = one["table"]
            assert table in self._KEPT  # noqa: S101
            row = self.db.row(f"SELECT {self._raw(table)} AS it FROM {table} WHERE id = ?1", one["id"])  # fmt: skip
            if row is None or one["before"] is None:
                continue
            now = json.loads(row["it"])
            if table == "transactions":
                now["category_ids"] = filing.of_entry(self.db, one["id"])
            refers = {
                fk["from"]: fk["table"]
                for fk in self.db.rows(f"SELECT * FROM pragma_foreign_key_list('{table}')")
            }
            back = {
                c: was
                for c, was in one["before"].items()
                if now[c] == one["after"][c]
                and (
                    was is None
                    or c not in refers
                    or self.db.value(f"SELECT 1 FROM {refers[c]} WHERE id = ?1", was)
                )
            }
            if had := back.get("category_ids"):
                there = {row["id"] for row in self.db.rows("SELECT id FROM categories")}
                back["category_ids"] = [number for number in had if number in there]
                kind = back.get("kind", now.get("kind"))
                if not back["category_ids"] and now["category_ids"] and kind in IN_CATEGORIES:
                    del back["category_ids"]  # a gasto keeps the ones it has
            back = self._not_since(one, back)
            if not back.keys() >= (OUT & one["before"].keys()):
                # Brought back since, and perhaps excluded again: that is one thing, and stays whole.
                back = {c: was for c, was in back.items() if c not in OUT}
            if (categories := back.pop("category_ids", None)) is not None:
                filing.file(self.db, one["id"], categories)
            if back:
                assignments = ", ".join(f"{c} = ?{n}" for n, c in enumerate(back, start=2))
                self.db.run(f"UPDATE {table} SET {assignments} WHERE id = ?1", one["id"], *back.values())  # fmt: skip
        self.db.run("UPDATE transactions SET updated_at = now() WHERE id = ?1", tx_id)
        after = self._transaction(tx_id, whole=whole)
        assert after is not None  # noqa: S101
        fields = [
            {"field": name, "before": before[name], "after": after[name]}
            for name in _TOLD
            if before[name] != after[name]
        ]
        self.keep_change(tx_id, "desfeito", by, None, fields, whole=whole, conferencia=conferencia)
        self.entries_changed("id = ?1", tx_id)

    def _not_since(self, one: Mapping[str, Any], back: dict[str, Any]) -> dict[str, Any]:
        """What of a row goes back now. A later conferência may have written the same columns: that stays, and it goes back to this when that one is undone too."""
        for row in self.db.rows(
            "SELECT id, touched FROM entry_changes WHERE id > ?1 AND touched IS NOT NULL AND conferencia_id <>"
            " (SELECT conferencia_id FROM entry_changes WHERE id = ?1) AND EXISTS (SELECT 1 FROM json_each(touched) j"
            " WHERE j.value ->> 'table' = ?2 AND j.value ->> 'id' = ?3) ORDER BY id",
            one["change"],
            one["table"],
            one["id"],
        ):
            for later in row["touched"]:
                if (later["table"], later["id"]) != (one["table"], one["id"]) or not later["before"]:  # fmt: skip
                    continue
                both = later["before"].keys() & one["before"].keys()
                theirs = {c for c in both if later["before"][c] == one["after"][c]}
                later["before"] |= {c: one["before"][c] for c in theirs}
                back = {c: was for c, was in back.items() if c not in both}
                if theirs:
                    self.db.run("UPDATE entry_changes SET touched = ?2 WHERE id = ?1", row["id"], row["touched"])  # fmt: skip
        return back

    def category_moved(self, source: int, target: int) -> None:
        """What a conferência took from a categoria goes back to the one that has the others now, and what a link in the
        conversa downloads is of that one too."""
        for one, sides in self._touched_with(source):
            for side in sides:
                moved = (target if each == source else each for each in one[side]["category_ids"])
                one[side]["category_ids"] = list(dict.fromkeys(moved))
        self._downloads_follow(source, target)

    def category_dropped(self, source: int, target: int | None) -> None:
        """The same when `source` leaves the list: what goes back goes back without it, and a gasto or an estorno
        that had no other to `target`. Without one, its categorias stay as they are then."""
        for one, sides in self._touched_with(source):
            now = self.db.value("SELECT kind FROM transactions WHERE id = ?1", one["id"])
            for side in sides:
                left = [each for each in one[side]["category_ids"] if each != source]
                if not left and one[side].get("kind", now) in IN_CATEGORIES:
                    if target is None:
                        for both in ("before", "after"):
                            one[both].pop("category_ids", None)
                        break
                    left = [target]
                one[side]["category_ids"] = left

    def _touched_with(self, category_id: int) -> Iterator[tuple[dict[str, Any], list[str]]]:
        """What conferências wrote to lançamentos that had this categoria, and on which sides it is. What is done to each
        is kept."""
        for row in self.db.rows(
            "SELECT id, touched FROM entry_changes WHERE touched LIKE '%\"category_ids\"%'"
        ):
            touched, found = row["touched"], False
            for one in touched:
                sides = [
                    side
                    for side in ("before", "after")
                    if category_id in (one.get(side) or {}).get("category_ids", ())
                ]
                if sides:
                    found = True
                    yield one, sides
            if found:
                self.db.run("UPDATE entry_changes SET touched = ?2 WHERE id = ?1", row["id"], touched)  # fmt: skip

    # The changes of the entries `t`, those of their purchases included.
    _CHANGES = """(h.transaction_id = t.id OR h.purchase_id = t.purchase_id
                   OR h.transaction_id IN (SELECT id FROM transactions WHERE purchase_id = t.purchase_id))"""

    def refuse_outdated(self, tx_id: int, revision: int) -> None:
        if self._marks([tx_id])[tx_id]["revision"] not in (None, revision):
            raise Outdated

    async def history(self, tx_id: int, *, whole: bool = False) -> list[dict]:
        """Everything done to an entry, oldest first: `id`, what was `done`, the `person`, whether
        nheww did it for them (`by_nheww`), the `conferencia` that did it, if one did, `at`, and for a correction its `fields`, each with
        what it was `before` and `after` (as in get_transaction). What was done to all of its
        purchase is part of it. `whole`: also what was done to each `parcela`."""
        return [
            dict(r) | {"by_nheww": bool(r["by_nheww"])}
            for r in self.db.rows(
                "SELECT h.id, h.done, u.name AS person, h.thread_id IS NOT NULL AS by_nheww,"
                " h.conferencia_id AS conferencia,"
                " h.fields, h.at, CASE WHEN q.parcelas > 1 THEN COALESCE(h.parcela, own.parcela) END"
                " AS parcela FROM transactions t"
                f" JOIN entry_changes h ON {self._CHANGES}"
                " LEFT JOIN transactions own ON own.id = h.transaction_id"
                " LEFT JOIN purchases q ON q.id = t.purchase_id"
                " LEFT JOIN users u ON u.id = h.user_id"
                " WHERE t.id = ?1 AND (?2 OR h.transaction_id = t.id"
                " OR (h.transaction_id IS NULL AND h.parcela IS NULL)) ORDER BY h.id",
                tx_id,
                whole,
            )
        ]

    async def marks(self, tx_ids: Collection[int], *, whole: bool = False) -> dict[int, dict]:
        """What the app shows of entries besides what they are, by number. `revision`: the number
        of the latest change, which changes with every other one, and with any to another parcela of
        its purchase. `edited`: a person corrected it in the app, which has no item of its own in the
        conversa. `excluded_at`, and `excluded_in` which change. `recorded_at`: the moment itself. `parcelas`: how many of its purchase count. `coming`: it counts in a
        month that did not begin. `whole`: of the purchases they are parcelas of."""
        return self._marks(tx_ids, whole=whole)

    def revisions(self, tx_ids: Collection[int]) -> dict[int, int]:
        """The `revision` of each (see marks)."""
        return {number: mark["revision"] for number, mark in self._marks(tx_ids).items()}

    def _marks(self, tx_ids: Collection[int], *, whole: bool = False) -> dict[int, dict]:
        ids, end = json.dumps(list(tx_ids)), self.db.month_end()
        edited = "max(COALESCE(h.done = 'atualizado' AND h.thread_id IS NULL, 0))"
        found = {
            r["id"]: {
                "revision": r["revision"],
                "edited": bool(r["edited"]),
                "excluded_at": r["excluded_at"],
                "excluded_in": r["excluded_in"],
                "recorded_at": r["recorded_at"],
                "purchase": r["purchase_id"],
                "parcelas": 0,
                "coming": r["occurred_on"] > end,
            }
            for r in self.db.rows(
                f"SELECT t.id, t.excluded_at, t.excluded_in, t.recorded_at, t.purchase_id, t.occurred_on, max(h.id) AS revision,"
                f" {edited} AS edited FROM transactions t"
                " LEFT JOIN entry_changes h ON h.transaction_id = t.id"
                f" WHERE t.id {_IN_LIST.format(n=1)} GROUP BY t.id",
                ids,
            )
        }
        purchases = json.dumps(sorted({one["purchase"] for one in found.values()} - {None}))
        if purchases == "[]":
            return found
        of = {
            r["id"]: r
            for r in self.db.rows(
                "SELECT q.id, q.parcelas, max(h.id) AS revision,"
                " max(h.done = 'atualizado' AND h.thread_id IS NULL) AS any_edited,"
                " max(h.done = 'atualizado' AND h.thread_id IS NULL AND h.purchase_id IS NOT NULL"
                " AND h.parcela IS NULL) AS edited,"
                " (SELECT count(*) FROM transactions WHERE purchase_id = q.id AND status = 'confirmed')"
                " AS there,"
                " (SELECT CAST(max(excluded_at) AS TEXT) FROM transactions WHERE purchase_id = q.id)"
                " AS excluded_at,"
                " (SELECT excluded_in FROM transactions WHERE purchase_id = q.id ORDER BY excluded_at DESC, excluded_in DESC LIMIT 1) AS excluded_in"
                " FROM purchases q JOIN entry_changes h ON h.purchase_id = q.id OR h.transaction_id IN"
                " (SELECT id FROM transactions WHERE purchase_id = q.id)"
                f" WHERE q.id {_IN_LIST.format(n=1)} GROUP BY q.id",
                purchases,
            )
        }
        for one in found.values():
            row = of.get(one["purchase"])
            if row is None:
                continue
            one["revision"] = row["revision"]
            one["edited"] = one["edited"] or bool(row["any_edited"] if whole else row["edited"])
            if row["parcelas"] > 1:
                one["parcelas"] = row["there"]
            if whole:
                gone = row["excluded_at"] if not row["there"] else None
                one["excluded_at"] = parse_utc(gone) if gone else None
                one["excluded_in"] = row["excluded_in"]
        return found

    async def counterparties(self) -> list[str]:
        """The ones that have entries, the most used first."""
        return [
            r["name"]
            for r in self.db.rows(
                "SELECT p.name FROM ("
                f" SELECT t.counterparty_id AS id, {_USES} AS uses FROM transactions t NOT INDEXED"
                " WHERE t.status = 'confirmed' GROUP BY t.counterparty_id"
                ") used JOIN counterparties p ON p.id = used.id ORDER BY used.uses DESC, p.name"
            )
        ]

    async def find_duplicates(
        self,
        kind: str,
        amount: Decimal,
        occurred_on: date,
        document: int | None = None,
        divided: Plan | None = None,
    ) -> list[dict]:
        """Entries of the same kind and amount, a day around `occurred_on`. For an entry read
        from a `document`, the ones that other lines of it already account for are not
        candidates: a statement lists each purchase once, and two equal lines are two.

        A purchase in parcelas is compared by its whole amount as well: one of the two may have
        been told without saying that it was in parcelas. And of one that is `divided`, the ledger may
        have the same parcela (3 of 10, of that amount) on another day of about that month: a fatura
        has the day of the purchase, or its own."""
        cents, near = _cents(amount), timedelta(days=1)
        not_there = (
            " AND NOT EXISTS (SELECT 1 FROM document_lines l"
            "                 WHERE l.attachment_id = ?1 AND l.transaction_id = t.id)"
        )
        found = {
            r["id"]: self._tx(r)
            for r in self.db.rows(
                _TX_SELECT + " WHERE t.status = 'confirmed' AND t.kind = ?2 AND t.amount_cents = ?3"
                " AND t.occurred_on BETWEEN ?4 AND ?5" + not_there + " ORDER BY t.id DESC LIMIT 5",
                document,
                kind,
                cents,
                occurred_on - near,
                occurred_on + near,
            )
        }
        for r in self.db.rows(
            "SELECT t.id, t.purchase_id FROM transactions t WHERE t.purchase_id IS NOT NULL"
            " AND t.status = 'confirmed' AND t.kind = ?2 AND t.occurred_on BETWEEN ?4 AND ?5"
            " AND ?3 = (SELECT sum(e.amount_cents) FROM transactions e"
            "           WHERE e.purchase_id = t.purchase_id AND e.status = 'confirmed')"
            + not_there
            + f" AND {_FIRST} ORDER BY t.id DESC LIMIT 5",
            document,
            kind,
            cents,
            occurred_on - near,
            occurred_on + near,
        ):
            found[r["id"]] = self._whole(r["purchase_id"])
        for one in divided.parcelas if divided is not None and not found else ():
            for r in self.db.rows(
                _TX_SELECT + " WHERE t.status = 'confirmed' AND t.kind = ?2 AND t.parcela = ?3"
                " AND q.parcelas = ?4 AND abs(t.amount_cents - ?5) < q.parcelas"
                " AND t.occurred_on BETWEEN ?6 AND ?7" + not_there + " ORDER BY t.id DESC LIMIT 5",
                document,
                kind,
                one.number,
                divided.count,
                one.cents,
                one.day - timedelta(days=_MONTH),
                one.day + timedelta(days=_MONTH),
            ):
                found[r["id"]] = self._tx(r)
            if found:
                break
        return list(found.values())[:5]

    async def find_transactions(
        self,
        *,
        text: str | None = None,
        date_from: date | None = None,
        date_to: date | None = None,
        categories: Sequence[str] = (),
        user_id: int | None = None,
        kind: str | None = None,
        method: str | None = None,
        include_void: bool = False,
        limit: int = 20,
        today: date | None = None,
    ) -> list[dict]:
        """The latest first. `categories`: it has all of these. Of a purchase in parcelas only one that fits: the latest that counts by
        now (or by another `today`), or else the next one."""
        where: list[str] = []
        args: list[Any] = []

        def add(clause: str, value: Any) -> None:
            args.append(value)
            where.append(clause.format(n=len(args)))

        if not include_void:
            where.append("t.status = 'confirmed'")
        if text:
            add(
                "(t.search LIKE '%' || ?{n} || '%' ESCAPE '\\' OR EXISTS (SELECT 1 FROM contas o"
                " WHERE o.id IN (t.conta_id, t.to_conta_id)"
                " AND o.slug LIKE '%' || ?{n} || '%' ESCAPE '\\'))",
                normalize(text).replace("\\", "\\\\").replace("%", r"\%").replace("_", r"\_"),
            )
        if date_from:
            add("t.occurred_on >= ?{n}", date_from)
        if date_to:
            add("t.occurred_on <= ?{n}", date_to)
        for one in categories:
            named = filing.has("category_id = (SELECT id FROM categories WHERE slug = ?{n})")
            add(named, normalize(one))
        if user_id is not None:
            add("t.user_id = ?{n}", user_id)
        if kind:
            add("t.kind = ?{n}", kind)
        if method:
            add("t.method = ?{n}", method)
        args += [limit, self.db.month_end(today)]
        coming = f"t.occurred_on > ?{len(args)}"
        rows = self.db.rows(
            "WITH found AS (SELECT t.id, row_number() OVER (PARTITION BY COALESCE(-t.purchase_id, t.id)"
            f" ORDER BY {coming}, CASE WHEN {coming} THEN t.parcela ELSE -t.parcela END) AS place"
            " FROM transactions t"
            + (" WHERE " + " AND ".join(where) if where else "")
            + f") {_TX_SELECT} WHERE t.id IN (SELECT id FROM found WHERE place = 1)"
            f" ORDER BY t.occurred_on DESC, t.occurred_at DESC, t.id DESC LIMIT ?{len(args) - 1}",
            *args,
        )
        return [self._tx(r) for r in rows]

    async def latest_transactions(self, limit: int = 5) -> list[dict]:
        """The entries reported most recently, newest first. They stand in for the memory of
        closed threads: "foi 54, não 45" sent a minute later still finds its entry."""
        rows = self.db.rows(
            _TX_SELECT + f" WHERE t.status = 'confirmed' AND {_FIRST} ORDER BY t.id DESC LIMIT ?1",
            limit,
        )
        return self._told(rows)

    async def thread_transactions(self, thread_id: int) -> list[dict]:
        rows = self.db.rows(
            _TX_SELECT + f" WHERE t.thread_id = ?1 AND {_FIRST} ORDER BY t.id", thread_id
        )
        return self._told(rows)

    async def unshown_entries(self, thread_id: int) -> list[dict]:
        """The entries recorded in a thread that the conversa does not show: the program stopped
        between recording them and saying so. (Those of a long document are told of in its report.)"""
        rows = self.db.rows(
            _TX_SELECT + f" WHERE t.thread_id = ?1 AND t.status = 'confirmed' AND {_FIRST}"
            " AND NOT EXISTS (SELECT 1 FROM messages m"
            # The line of its previsto, which it took over, is no answer to the message.
            "                 WHERE m.transaction_id = t.id AND m.kind = 'entry'"
            "                 AND m.thread_id IS NOT NULL)"
            " AND NOT EXISTS (SELECT 1 FROM document_lines l WHERE l.transaction_id = t.id)"
            " AND NOT EXISTS (SELECT 1 FROM pending_entries p WHERE p.transaction_id = t.id)"
            " ORDER BY t.id",
            thread_id,
        )
        return self._told(rows)

    async def entries_settled_from(self, message_id: int | None) -> list[dict]:
        """The pending entries that a message settled and that are recorded now."""
        rows = self.db.rows(
            _TX_SELECT + " WHERE t.id IN"
            " (SELECT transaction_id FROM pending_entries WHERE settled_from = ?1) ORDER BY t.id",
            message_id,
        )
        return self._told(rows)

    async def was_waiting(self, tx_id: int) -> bool:
        """Is the entry shown where it was pending, or where its previsto was?"""
        sql = (
            "SELECT 1 FROM pending_entries WHERE transaction_id = ?1 UNION SELECT 1 FROM messages"
            " WHERE transaction_id = ?1 AND kind = 'entry' AND done = 'registrado'"
            " AND thread_id IS NULL"
        )
        return self.db.value(sql, tx_id) is not None

    async def thread_entries(self, thread_id: int) -> list[dict]:
        """The entries a thread was about, as they are now: the ones recorded in it and the
        ones it changed, restored or offered to exclude (the audit log knows which)."""
        rows = self.db.rows(
            _TX_SELECT + f" WHERE (t.thread_id = ?1 AND {_FIRST}) OR t.id IN ("
            "SELECT json_extract(args, '$.transaction_id') FROM audit_log"
            " WHERE thread_id = ?1 AND ok = 1 AND tool IN"
            " ('update_transaction', 'restore_transaction', 'offer_exclusion'))"
            " ORDER BY t.id",
            thread_id,
        )
        return self._told(rows)

    async def entries_about(self, thread_id: int, quoted: int | None) -> set[int]:
        """The numbers of the entries a message is about, whatever it says: those of its thread and
        those of the item of the conversa it quotes. Every parcela of a purchase counts."""
        item = self.db.row("SELECT thread_id, transaction_id FROM messages WHERE id = ?1", quoted)
        threads = {thread_id, item["thread_id"] if item and not item["transaction_id"] else None}
        found = {entry["id"] for t in threads if t for entry in await self.thread_entries(t)}
        if item and item["transaction_id"]:
            found.add(item["transaction_id"])
        rows = self.db.rows(
            "SELECT id FROM transactions WHERE id IN (SELECT value FROM json_each(?1)) OR purchase_id IN"
            " (SELECT purchase_id FROM transactions WHERE id IN (SELECT value FROM json_each(?1)))",
            sorted(found),
        )
        return {row["id"] for row in rows}

    # --- the queue -------------------------------------------------------------------------------

    async def receive(self, ev: Inbound) -> Queued | None:
        """Take in what a person sent: a message goes into the conversa, where everyone sees it,
        and into the queue. None if this message was already received.

        A tap counts at once or not at all: of two at the same moment the first answers the
        question, and the other raises TooLate."""
        if ev.button is not None:
            return self._take_tap(ev)
        with self.db.transaction():
            if ev.key is not None and await self.place_of(ev) is not None:
                return None
            message_id = self._write(ev)
            inbox_id = self.db.value(
                "INSERT INTO inbox (user_id, message_id, payload, received_at)"
                " VALUES (?1, ?2, ?3, now()) RETURNING id",
                ev.user_id,
                message_id,
                ev.payload(),
            )
        return Queued(inbox_id, message_id)

    async def place_of(self, ev: Inbound) -> int | None:
        """Where a message that was already received is in the conversa; of a tap, the item it is
        on."""
        if ev.button is not None:
            return self.db.value(
                "SELECT COALESCE(p.message_id, q.message_id) FROM questions q"
                " LEFT JOIN pending_entries p ON p.id = q.pending_id WHERE q.id = ?1",
                ev.button[0],
            )
        return self.db.value(
            "SELECT id FROM messages WHERE user_id = ?1 AND device_key = ?2", ev.user_id, ev.key
        )

    def _write(self, ev: Inbound) -> int:
        message_id = self._add_message(
            direction="in",
            kind="media" if ev.attachments else "text",
            user_id=ev.user_id,
            text=ev.text.strip() or None,
            reply_to=self.db.value("SELECT id FROM messages WHERE id = ?1", ev.reply_to),
            device_key=ev.key,
            atalho=ev.atalho,
        )
        for attachment in ev.attachments:
            self.db.run(
                "INSERT INTO attachments (message_id, kind, file, name, original, seconds, format, sent_at)"
                # Never before what was sent earlier: a clock that is behind must not make it old.
                " VALUES (?1, ?2, ?3, ?4, ?5, ?6, ?7, (SELECT max(created_at) FROM messages))",
                message_id,
                attachment.kind,
                attachment.file,
                attachment.name,
                attachment.original,
                attachment.duration,
                attachment.format,
            )
            # The other messages with the same file have it for as long as this one.
            others = "file = ?1 AND message_id <> ?2 AND erased_at IS NULL"
            if self.db.value(
                f"SELECT 1 FROM attachments WHERE {others}", attachment.file, message_id
            ):
                self.db.run(
                    f"UPDATE attachments SET expired_at = NULL WHERE {others}",
                    attachment.file,
                    message_id,
                )
                self.file_changed(attachment.file)
        return message_id

    async def next_queued(self, user_id: int | None = None) -> dict | None:
        """The oldest queued event: of one person, or of anyone when no person is given. One that
        waits for another try (`try_later`) is not in the queue until its time has come."""
        row = self.db.row(
            "SELECT id, user_id, message_id, payload, thread_id, route, routed_by, received_at,"
            f" tries, begun FROM inbox WHERE {_DUE} AND (?1 IS NULL OR user_id = ?1)"
            " ORDER BY id LIMIT 1",
            user_id,
        )
        return dict(row) if row else None

    async def queued_users(self) -> list[int]:
        """The people with events in the queue, the one who has waited longest first."""
        rows = self.db.rows(
            f"SELECT user_id FROM inbox WHERE {_DUE} GROUP BY user_id ORDER BY min(id)"
        )
        return [r["user_id"] for r in rows]

    async def interrupted_users(self) -> list[int]:
        """The people with an event that nheww was ended in the middle of, the oldest first."""
        rows = self.db.rows(
            f"SELECT user_id FROM inbox WHERE {_DUE} AND begun > 0 GROUP BY user_id ORDER BY min(id)"
        )
        return [r["user_id"] for r in rows]

    async def begin(self, inbox_id: int, times: int = 1) -> None:
        """nheww begins to work on an event, or, with -1, leaves it as if it had not."""
        self.db.run("UPDATE inbox SET begun = begun + ?2 WHERE id = ?1", inbox_id, times)

    async def queued_count(self) -> int:
        return self.db.value(f"SELECT count(*) FROM inbox WHERE {_DUE}")

    async def try_later(self, inbox_id: int, at: datetime) -> None:
        self.db.run(
            "UPDATE inbox SET not_before = ?2, tries = tries + 1 WHERE id = ?1", inbox_id, at
        )

    async def next_try(self) -> datetime | None:
        """When the next event that waits for another try is due, or was."""
        at = self.db.value("SELECT min(not_before) FROM inbox WHERE status = 'queued'")
        return parse_utc(at) if at is not None else None

    async def set_route(
        self,
        inbox_id: int,
        thread_id: int,
        route: str,
        routed_by: str,
        tokens: tuple[int, int] = (0, 0),
    ) -> None:
        """The event belongs to this thread, and so does its message, which now takes its turn
        there: after whatever was said in the thread while it waited in the queue. `tokens`: what
        the first step read and wrote."""
        with self.db.transaction():
            message_id = self.db.value(
                "UPDATE inbox SET thread_id = ?2, route = ?3, routed_by = ?4,"
                " prompt_tokens = ?5, completion_tokens = ?6 WHERE id = ?1 RETURNING message_id",
                inbox_id,
                thread_id,
                route,
                routed_by,
                *tokens,
            )
            if message_id is not None:
                self.db.run(
                    "UPDATE messages SET thread_id = ?2, turn = ?3 WHERE id = ?1",
                    message_id,
                    thread_id,
                    self._next_number(),
                )

    async def leave(
        self,
        inbox_id: int,
        by: str,
        until: datetime,
        tokens: tuple[int, int] = (0, 0),
        *,
        status: str = "done",
    ) -> None:
        """nheww stays out of a message, and is done with it. When it was already being worked on
        in a thread, it is as if it had never been: a new thread is over, and one that waited goes
        on waiting for its answer, `until` then. `status`: "failed" when nheww could not look at it."""
        with self.db.transaction():
            row = self.db.row(
                "SELECT message_id, thread_id, route FROM inbox WHERE id = ?1",
                inbox_id,
            )
            self.db.run(
                "UPDATE inbox SET thread_id = NULL, route = 'quiet', routed_by = ?2,"
                " prompt_tokens = prompt_tokens + ?3, completion_tokens = completion_tokens + ?4,"
                " status = ?5, finished_at = now() WHERE id = ?1",
                inbox_id,
                by,
                *tokens,
                status,
            )
            self.news.tell()  # as in finish_queued
            thread_id = row["thread_id"]
            if thread_id is None:
                return
            self.db.run("UPDATE messages SET thread_id = NULL WHERE id = ?1", row["message_id"])
            if row["route"] == "new":
                await self.clear_thread(thread_id)
                return
            await self.reopen_answered_in(row["message_id"])
            await self.rest_thread(thread_id, until)

    def _take_tap(self, ev: Inbound) -> Queued | None:
        """A person tapped an option: the question is answered, the option goes into its thread as
        theirs, and into the queue. None when it is the same tap again (its answer was lost on the
        way). StoreError when there is no such option."""
        question_id, option = ev.button or (0, 0)
        with self.db.transaction():
            question = self.db.row(self._QUESTION_SELECT + " WHERE q.id = ?1", question_id)
            if question is None or not 0 <= option < len(question["options"]):
                raise StoreError("There is no such option.")
            answer, thread_id = question["options"][option], question["thread_id"]
            if question["status"] != "open":
                if question["answered_by"] == ev.user_id and question["answer"] == answer:
                    return None
                raise TooLate(self._too_late(question, ev.user_id))
            message_id = self._add_message(
                direction="in", kind="button", user_id=ev.user_id, thread_id=thread_id, text=answer
            )
            self._answer(question_id, answer, message_id)
            self._resume(thread_id)
            inbox_id = self.db.value(
                "INSERT INTO inbox (user_id, message_id, payload, received_at, thread_id, route,"
                " routed_by) VALUES (?1, ?2, ?3, now(), ?4, 'continuation', 'button') RETURNING id",
                ev.user_id,
                message_id,
                ev.payload(),
                thread_id,
            )
        return Queued(inbox_id, message_id)

    def _too_late(self, question: sqlite3.Row, user_id: int) -> str:
        """Why a question takes no answer any more, for whoever has just tapped one."""
        if question["pending_status"] == "discarded":
            by, did = question["settled_by"], "descartou este lançamento"
        elif question["pending_status"] == "recorded" and question["answer"] is None:
            by, did = question["settled_by"], "resolveu este lançamento"
        elif question["answer"] is not None:
            by, did = question["answered_by"], f"respondeu: {shortened(question['answer'])}"
        else:
            return "Esta pergunta não espera mais resposta."
        name = self.db.value("SELECT name FROM users WHERE id = ?1", by)
        return f"{'Você' if by == user_id else name} já {did.rstrip('.')}."

    async def finish_queued(self, inbox_id: int, status: str = "done") -> None:
        self.db.run(
            "UPDATE inbox SET status = ?2, finished_at = now() WHERE id = ?1 AND status = 'queued'",
            inbox_id,
            status,
        )
        self.news.tell()  # notifications.py waits for what a message comes to

    # --- threads ---------------------------------------------------------------------------------

    async def create_thread(self, user_id: int) -> int:
        return self.db.value(
            "INSERT INTO threads (user_id, created_at) VALUES (?1, now()) RETURNING id", user_id
        )

    # A thread a message can continue: nheww asked something in it and the waiting time was not
    # over at `at` (when the message arrived, however long it then sat in the queue). A pending
    # entry waits without a time limit, and goes on as far as a message is concerned that was sent
    # before it was settled: whoever wrote it has to be told.
    _WAITING = "t.status = 'open' AND t.waiting_until > {at}"
    _PENDING_THEN = "(p.status = 'open' OR p.settled > {message})"

    async def waiting_thread_of(self, place: int, at: datetime, message_id: int) -> int | None:
        """The thread an item of the conversa belongs to, if nheww still waited for an answer in
        it when the message `message_id` arrived, `at`."""
        return self.db.value(
            "SELECT t.id FROM messages m JOIN threads t ON t.id = m.thread_id"
            " WHERE m.id = ?1 AND ("
            + self._WAITING.format(at="?2")
            + " OR EXISTS (SELECT 1 FROM pending_entries p WHERE p.thread_id = t.id AND "
            + self._PENDING_THEN.format(message="?3")
            + "))",
            place,
            at,
            message_id,
        )

    async def waiting_threads(self, at: datetime) -> list[dict]:
        """The threads in which nheww waits for the answer to a question that expires, oldest first,
        each with how it started and the question, in plain text and with the entry it is about when
        that is shown with it. (Pending entries: see waiting_pending.)"""
        rows = self.db.rows(
            """
            SELECT t.id, q.text AS question, q.options, asked.transaction_id AS entry, asked.whole,
                   u.name AS person, q.asked_at, """
            + self._SUBJECT
            + """ AS subject
            FROM threads t
            LEFT JOIN users u ON u.id = t.user_id
            LEFT JOIN questions q ON q.id = (SELECT max(id) FROM questions WHERE thread_id = t.id
                                             AND status = 'open' AND pending_id IS NULL)
            LEFT JOIN messages asked ON asked.id = q.message_id
            WHERE """
            + self._WAITING.format(at="?1")
            + " ORDER BY t.id",
            at,
        )
        waiting = []
        for r in rows:
            entry = self._transaction(r["entry"], whole=bool(r["whole"])) if r["entry"] else None
            parts = [entry_card(entry)] if entry else []
            question = "\n\n".join([*parts, to_plain(r["question"])]) if r["question"] else None
            waiting.append(dict(r) | {"question": question})
        return waiting

    async def wait_on_thread(self, thread_id: int, until: datetime) -> None:
        self.db.run(
            "UPDATE threads SET status = 'open', waiting_until = ?2, closed_at = NULL WHERE id = ?1",
            thread_id,
            until,
        )

    async def resume_thread(self, thread_id: int) -> None:
        """The person came back: the thread is being worked on again and cannot expire now."""
        self._resume(thread_id)

    def _resume(self, thread_id: int) -> None:
        self.db.run(
            "UPDATE threads SET waiting_until = NULL WHERE id = ?1 AND status = 'open'", thread_id
        )

    async def rest_thread(self, thread_id: int, until: datetime) -> bool:
        """The work on a thread is over for now. It waits, without a time limit, while an entry is
        pending in it; `until` then, if a question about anything else is open (True); and is
        cleared for good when nothing is.

        An entry that is still pending has its question open again, whatever happened to the
        answer: it failed, it was not one, or it did not say enough."""
        with self.db.transaction():
            for question in self.db.rows(
                "SELECT max(q.id) AS id FROM pending_entries p JOIN questions q ON q.pending_id = p.id"
                " WHERE p.thread_id = ?1 AND p.status = 'open' GROUP BY p.id",
                thread_id,
            ):
                self._reopen(question["id"])
            if self.db.value(
                "SELECT 1 FROM questions WHERE thread_id = ?1 AND status = 'open'"
                " AND pending_id IS NULL",
                thread_id,
            ):
                await self.wait_on_thread(thread_id, until)
                return True
            if self._is_pending(thread_id):
                self.db.run(
                    "UPDATE threads SET status = 'open', waiting_until = NULL, closed_at = NULL"
                    " WHERE id = ?1",
                    thread_id,
                )
            else:
                await self.clear_thread(thread_id)
        return False

    def _is_pending(self, thread_id: int) -> bool:
        sql = "SELECT 1 FROM pending_entries WHERE thread_id = ?1 AND status = 'open'"
        return self.db.value(sql, thread_id) is not None

    async def clear_thread(self, thread_id: int) -> bool:
        """The subject is settled. The thread is never read again. False if it was not open."""
        closed = self.db.value(
            "UPDATE threads SET status = 'cleared', waiting_until = NULL, closed_at = now()"
            " WHERE id = ?1 AND status = 'open' RETURNING id",
            thread_id,
        )
        return closed is not None

    async def expire_threads(self, now: datetime) -> list[dict]:
        """Forget every thread whose waiting time is over, with its question. Returns one row
        per forgotten thread, oldest first: the thread, its person (`user_id`), until when it
        waited (`until`), and the item of the last question that went unanswered (`question`).
        Where an entry is pending only the question is forgotten, and the thread goes on.

        Nothing is forgotten while anyone has a message in the queue: that message may be the
        answer, sent in time and still waiting for its turn (a long queue, or no credits)."""
        with self.db.transaction():
            expired = {
                r["id"]: {
                    "thread_id": r["id"],
                    "user_id": r["user_id"],
                    "until": r["waiting_until"],
                    "question": None,
                }
                for r in self.db.rows(
                    "SELECT id, user_id, waiting_until FROM threads"
                    " WHERE status = 'open' AND waiting_until <= ?1"
                    " AND NOT EXISTS (SELECT 1 FROM inbox WHERE status = 'queued')",
                    now,
                )
            }
            for thread_id in expired:
                over = not self._is_pending(thread_id)
                change = "status = 'expired', closed_at = now()" if over else "waiting_until = NULL"
                self.db.run(f"UPDATE threads SET {change} WHERE id = ?1", thread_id)
            for r in self.db.rows(
                "SELECT id, thread_id, message_id FROM questions"
                f" WHERE thread_id {_IN_LIST.format(n=1)} AND status = 'open'"
                " AND pending_id IS NULL ORDER BY id",
                sorted(expired),
            ):
                self.db.run("UPDATE questions SET status = 'expired' WHERE id = ?1", r["id"])
                self._changed(r["message_id"])
                expired[r["thread_id"]]["question"] = r["message_id"]
        return [expired[thread_id] for thread_id in sorted(expired)]

    async def next_expiry(self) -> datetime | None:
        """When the next waiting thread is due to be forgotten; None when none is waiting."""
        ends = self.db.value("SELECT min(waiting_until) FROM threads WHERE status = 'open'")
        return parse_utc(ends) if ends is not None else None

    # --- the conversa ----------------------------------------------------------------------------

    def _next_number(self) -> int:
        """The next number of the conversa's sequence, for a new item or for a change to one.
        Whoever waits for news looks only after the transaction this is part of: nothing awaits
        inside one."""
        self.news.tell()
        return self.db.value("SELECT COALESCE(max(changed), 0) + 1 FROM messages")

    def items_changed(self, message_ids: Iterable[int]) -> None:
        """These items of the conversa are not as they were: every device gets them again."""
        for message_id in message_ids:
            self._changed(message_id)

    def _changed(self, message_id: int | None) -> int:
        number = self._next_number()
        self.db.run("UPDATE messages SET changed = ?2 WHERE id = ?1", message_id, number)
        return number

    def entries_changed(self, which: str, value: Any) -> None:
        """Entries were changed (`which`: a condition on transactions): so was every item of
        the conversa that shows one of them, or the purchase it is a parcela of."""
        for row in self.db.rows(
            f"WITH these AS (SELECT id, purchase_id FROM transactions WHERE {which})"
            " SELECT id FROM messages WHERE transaction_id IN (SELECT id FROM these UNION"
            " SELECT id FROM transactions WHERE purchase_id IN (SELECT purchase_id FROM these))"
            " ORDER BY id",
            value,
        ):
            self._changed(row["id"])

    def _add_message(self, **columns: Any) -> int:
        number = self._next_number()
        at = self.db.clock()
        columns = {"id": number, "changed": number, "turn": number, "created_at": at, **columns}
        places = ", ".join(f"?{i}" for i in range(1, len(columns) + 1))
        self.db.run(
            f"INSERT INTO messages ({', '.join(columns)}) VALUES ({places})", *columns.values()
        )
        return number

    def add_line(self, text: str, *, kind: str = "text", **columns: Any) -> int:
        """Something the program puts in the conversa by itself, as light HTML. -> its place."""
        return self._add_message(direction="out", kind=kind, text=text, **columns)

    async def add_message(
        self,
        *,
        kind: str,
        direction: str = "out",
        user_id: int | None = None,
        thread_id: int | None = None,
        text: str | None = None,
        reply_to: int | None = None,
        transaction_id: int | None = None,
        whole: bool = True,
        done: str | None = None,
        attachment_id: int | None = None,
        key: str | None = None,
    ) -> int:
        """Put an item at the end of the conversa. -> its place. `whole`: it shows all of the purchase
        that `transaction_id` is a parcela of. `key`: of the form that `user_id` added the entry with
        in the app; no line that nheww shows has one."""
        with self.db.transaction():
            return self._add_message(
                kind=kind,
                direction=direction,
                user_id=user_id,
                thread_id=thread_id,
                text=text,
                reply_to=reply_to,
                transaction_id=transaction_id,
                whole=whole,
                done=done,
                attachment_id=attachment_id,
                device_key=key,
            )

    def added_with(self, user_id: int, key: str) -> tuple[int | None, bool] | None:
        """The entry a person added with this form, and whether it is a whole purchase; None for the
        entry when it was erased since. None: the form was never sent."""
        row = self.db.row(
            "SELECT transaction_id, whole FROM messages WHERE user_id = ?1 AND device_key = ?2",
            user_id,
            key,
        )
        return (row["transaction_id"], bool(row["whole"])) if row else None

    async def conversa(self, after: int = 0) -> list[dict]:
        """What happened in the conversa after a number of its sequence: the items added or
        changed since, in the order of their latest change (`changed`), each as it is now.
        An item's place is its `id`. An entry is read from the ledger, never copied."""
        return await self._items("m.changed > ?1 ORDER BY m.changed", after)

    async def conversa_item(self, message_id: int) -> dict:
        [item] = await self._items("m.id = ?1", message_id)
        return item

    async def conversa_page(
        self, *, before: int | None = None, since: int | None = None, size: int, most: int
    ) -> tuple[list[dict], bool]:
        """The last items of the conversa, or the last ones placed `before` one of them, by
        place: `size` of them, or as many as it takes to have every one `since` a place, up to
        `most`. -> the items, and whether there are older ones."""
        places = [
            row["id"]
            for row in self.db.rows(
                "SELECT id FROM messages WHERE ?1 IS NULL OR id < ?1 ORDER BY id DESC LIMIT ?2",
                before,
                most + 1,
            )
        ]
        wanted = [
            place
            for n, place in enumerate(places[:most])
            if n < size or (since is not None and place >= since)
        ]
        if not wanted:
            return [], False
        items = await self._items("m.id BETWEEN ?1 AND ?2 ORDER BY m.id", wanted[-1], wanted[0])
        return items, len(places) > len(wanted)

    async def conversa_next(self, after: int, size: int) -> tuple[list[dict], bool]:
        """The `size` items placed right after a place. -> them, and whether there are newer."""
        items = await self._items("m.id > ?1 ORDER BY m.id LIMIT ?2", after, size + 1)
        return items[:size], len(items) > size

    async def written_by(self, user_id: int, before: int, size: int) -> tuple[list[dict], bool]:
        """The last `size` messages with words that a person sent, placed before a place, by place.
        -> the `id` and `text` of each, and whether there are older ones."""
        rows = self.db.rows(
            "SELECT id, text FROM messages WHERE user_id = ?1 AND direction = 'in'"
            " AND kind IN ('text', 'media') AND deleted_at IS NULL AND trim(text) <> ''"
            " AND id < ?2 ORDER BY id DESC LIMIT ?3",
            user_id,
            before,
            size + 1,
        )
        return [dict(row) for row in reversed(rows[:size])], len(rows) > size

    async def conversa_items(self, places: Collection[int]) -> list[dict]:
        """The items at these places."""
        if not places:
            return []
        return await self._items(
            f"m.id {_IN_LIST.format(n=1)} ORDER BY m.id", json.dumps(list(places))
        )

    async def conversa_end(self) -> int:
        """The number of the latest change; 0 when nothing was ever said."""
        return self.db.value("SELECT COALESCE(max(changed), 0) FROM messages")

    async def reach(self, user_id: int, *, delivered: int, read: int) -> None:
        """One of a person's devices has the conversa up to a place, and showed it up to another.
        Neither goes back: another device may have been further."""
        end = self.db.value("SELECT COALESCE(max(id), 0) FROM messages")
        read = min(read, end)
        delivered = max(min(delivered, end), read)
        if self.db.run(
            "UPDATE users SET delivered = max(delivered, ?2), read = max(read, ?3)"
            " WHERE id = ?1 AND (delivered < ?2 OR read < ?3)",
            user_id,
            delivered,
            read,
        ):
            self.news.tell()

    async def reached(self) -> list[dict]:
        """How far each person has the conversa: whoever ever had some of it."""
        rows = self.db.rows(
            "SELECT id AS person, delivered, read FROM users WHERE delivered > 0 ORDER BY id"
        )
        return [dict(row) for row in rows]

    async def _items(self, which: str, *args: Any) -> list[dict]:
        """Items of the conversa. `which`: a condition on messages `m`, and their order.

        `interrupted`: between an item and the one it replies to there is something else, which is
        anything but more of the same answer.

        `pending`: the item is the line of a pending entry, until that is recorded; from then on it
        shows the entry. Its question is the last one asked. `again`: it asks again about a pending
        entry, whose line shows the question too. `merge`: the two categorias, by their ids, that its
        button merges. `previsto`: the one whose line it is, until it is confirmed. `fixo`: what its
        button does to a fixo ("create", "change" or "end"). `saving`: the money put into a meta or taken
        out of it, whose line it is. `opens`: what the form it opens is of, its number, and whether that is to remove it. `download`: what its link downloads. `titled`: it is a relatório, and begins with its name. `conferencia`: the one whose item it is. `message_at`: when the message it came
        from was sent, which is the last one of its thread before it; its own moment when there is
        none."""
        rows = self.db.rows(
            f"""
            SELECT m.id, m.changed, m.direction, m.user_id AS person_id, u.name AS person, m.kind,
                   m.text, m.reply_to, m.transaction_id, m.whole, m.done, m.attachment_id,
                   m.device_key AS key, m.created_at, m.deleted_at IS NOT NULL AS deleted,
                   came.created_at AS message_at,
                   EXISTS (
                       SELECT 1 FROM messages b WHERE b.id > m.reply_to AND b.id < m.id
                       AND NOT (b.direction = 'out' AND b.thread_id IS NOT NULL
                                AND b.thread_id IS m.thread_id
                                AND COALESCE(b.reply_to, m.reply_to) = m.reply_to)
                   ) AS interrupted,
                   p.id AS pending_id, p.draft, p.status AS pending_status, told.name AS told_by,
                   settled.name AS settled_by,
                   q.id AS question_id, q.text AS question, q.options, q.status, q.answer,
                   q.pending_id AS asked_about, who.name AS answered_by,
                   o.source_id, o.target_id, v.fixo_id, v.month, f.what,
                   s.id AS saving_id, w.what AS opens, w.number, w.removing, l.asked AS download,
                   EXISTS (SELECT 1 FROM relatorios_told WHERE message_id = m.id) AS titled
            FROM messages m
            LEFT JOIN users u ON u.id = m.user_id
            LEFT JOIN pending_entries p ON p.message_id = m.id
            LEFT JOIN users told ON told.id = p.told_by
            LEFT JOIN users settled ON settled.id = p.settled_by
            LEFT JOIN questions q ON q.id = CASE WHEN p.id IS NULL
                THEN (SELECT id FROM questions WHERE message_id = m.id)
                ELSE (SELECT max(id) FROM questions WHERE pending_id = p.id) END
            LEFT JOIN messages answered ON answered.id = q.answered_in
            LEFT JOIN users who ON who.id = answered.user_id
            LEFT JOIN merge_offers o ON o.message_id = m.id
            LEFT JOIN previstos v ON v.message_id = m.id
            LEFT JOIN fixo_offers f ON f.message_id = m.id
            LEFT JOIN savings s ON s.message_id = m.id
            LEFT JOIN opens w ON w.message_id = m.id
            LEFT JOIN downloads l ON l.message_id = m.id
            LEFT JOIN messages came ON m.direction = 'out' AND came.id = (
                SELECT id FROM messages WHERE thread_id = m.thread_id AND (turn, id) < (m.turn, m.id)
                AND direction = 'in' ORDER BY turn DESC, id DESC LIMIT 1)
            WHERE {which}
            """,
            *args,
        )
        marks = {
            whole: await self.marks(
                {row["transaction_id"] for row in rows if row["whole"] == whole} - {None},
                whole=bool(whole),
            )
            for whole in (0, 1)
        }
        items = []
        for row in rows:
            item = {
                key: row[key]
                for key in ("id", "changed", "direction", "person_id", "person", "kind", "text",
                            "reply_to", "interrupted", "done", "key", "created_at", "deleted", "titled")
            }  # fmt: skip
            item["entry"] = (
                self._transaction(row["transaction_id"], whole=bool(row["whole"]))
                if row["transaction_id"] is not None
                else None
            )
            item["message_at"] = row["message_at"] or row["created_at"]
            is_line = row["pending_id"] is not None
            if is_line:
                item["text"] = row["question"] if row["pending_status"] == "open" else ""
                item["done"] = "registrado" if row["pending_status"] == "recorded" else None
            item["pending"] = (
                {
                    "id": row["pending_id"],
                    "draft": row["draft"],
                    "status": row["pending_status"],
                    "person": row["draft"].get("person") or row["told_by"],
                    "settled_by": row["settled_by"],
                }
                if is_line and row["pending_status"] != "recorded"
                else None
            )
            item["merge"] = (row["source_id"], row["target_id"]) if row["source_id"] else None
            item["previsto"] = (
                previstos.one(self.db, row["fixo_id"], row["month"]) if row["fixo_id"] else None
            )
            item["fixo"] = row["what"]
            item["opens"] = (
                (row["opens"], row["number"], bool(row["removing"])) if row["opens"] else None
            )
            item["download"] = row["download"]
            item["saving"] = metas.saving(self.db, row["saving_id"]) if row["saving_id"] else None
            item["conferencia"] = (
                conferencias.shown_at(self.db, row["id"]) if row["kind"] == "notice" else None
            )
            item["again"] = row["asked_about"] is not None and not is_line
            item["marks"] = marks[row["whole"]].get(row["transaction_id"])
            item["question"] = (
                {
                    "id": row["question_id"],
                    "options": row["options"],
                    "status": row["status"],
                    "answer": row["answer"],
                    "by": row["answered_by"],
                }
                if row["question_id"] is not None
                else None
            )
            # A receipt that a lançamento has is seen there alone once its message is deleted.
            item["files"] = [] if row["deleted"] else self._files(
                "a.message_id = ?1 OR a.id = ?2 ORDER BY a.id", row["id"], row["attachment_id"]
            )  # fmt: skip
            item["receipt"] = await self.receipt(item["entry"]) if item["entry"] else None
            item["reactions"] = [
                dict(reaction)
                for reaction in self.db.rows(
                    "SELECT r.user_id AS person_id, u.name AS person, r.emoji FROM reactions r"
                    " JOIN users u ON u.id = r.user_id"
                    " WHERE r.message_id = ?1 AND r.emoji IS NOT NULL ORDER BY r.id",
                    row["id"],
                )
            ]
            items.append(item)
        return items

    async def reopen_answered_in(self, message_id: int) -> None:
        """A message came to nothing: the questions it was taken for the answer of wait again."""
        with self.db.transaction():
            for question in self.db.rows(
                "SELECT id FROM questions WHERE answered_in = ?1 AND status = 'answered'",
                message_id,
            ):
                self._reopen(question["id"])

    async def talk(self, message_id: int, limit: int, without: Collection[int] = ()) -> list[dict]:
        """What had been said in the conversa when a message was written, in the TALK_HOURS before, by
        people and by nheww: the last `limit` messages, oldest first, leaving out the threads in `without`.
        `at` is when each was written. What others said while a message waited on a phone is not among
        them: whoever wrote it had not read that. nheww's answers to those messages are, even if they
        came after this one, which was waiting then.

        An entry that a person added with the form of the app is among them, as something they said
        when they added it: its line may be older, if it was the one of a previsto.

        `state` is what became of a person's message: "waiting" (nheww has yet to get to it, or is
        at it now), "handled" (also when it failed after saving something), "failed", or None when nheww
        stayed out of it."""
        written = parse_utc(
            self.db.value(
                "SELECT written(i.payload, m.created_at) FROM messages m"
                " LEFT JOIN inbox i ON i.message_id = m.id WHERE m.id = ?1",
                message_id,
            )
        )
        rows = self.db.rows(
            f"""
            SELECT * FROM (
                SELECT m.id, m.direction, m.text, COALESCE(h.at, written(i.payload, m.created_at)) AS at,
                       COALESCE(h.at, m.created_at) AS came, u.name AS person,
                       i.route, m.transaction_id, CASE WHEN i.status = 'failed' AND EXISTS (
                           SELECT 1 FROM (SELECT thread_id, at FROM entry_changes
                               UNION ALL SELECT thread_id, at FROM saving_changes) saved
                           WHERE saved.thread_id = i.thread_id AND saved.at BETWEEN i.received_at AND i.finished_at)
                           THEN 'done' ELSE i.status END AS status, m.whole, m.kind = 'entry' AS added
                FROM messages m
                LEFT JOIN users u ON u.id = m.user_id
                LEFT JOIN inbox i ON i.message_id = m.id
                LEFT JOIN entry_changes h ON m.kind = 'entry' AND h.id = (
                    SELECT min(id) FROM entry_changes WHERE transaction_id = m.transaction_id)
                WHERE (m.kind IN ('text', 'media', 'question')
                       OR (m.kind = 'entry' AND m.device_key IS NOT NULL)) AND m.id <> ?1
                  AND m.deleted_at IS NULL
                  AND COALESCE(h.at, m.created_at) >= ?4
                  AND ((m.id < ?1 AND COALESCE(h.at, written(i.payload, m.created_at)) <= ?5)
                       OR (m.direction = 'out' AND EXISTS (
                      SELECT 1 FROM messages b LEFT JOIN inbox j ON j.message_id = b.id
                      WHERE b.thread_id = m.thread_id AND b.direction = 'in' AND b.id < ?1
                        AND written(j.payload, b.created_at) <= ?5)))
                  AND (m.thread_id IS NULL OR m.thread_id NOT {_IN_LIST.format(n=3)})
                ORDER BY came DESC, m.id DESC LIMIT ?2
            ) recent ORDER BY came, id
            """,
            message_id,
            limit,
            json.dumps(list(without)),
            written - timedelta(hours=TALK_HOURS),
            written,
        )
        states = {"queued": "waiting", "done": "handled", "failed": "failed"}
        return [
            {
                "person": r["person"],
                "text": self._as_said(r["transaction_id"], whole=bool(r["whole"])),
                "at": parse_utc(r["at"]),
                "state": "handled",
            }
            if r["added"]
            else {
                "person": r["person"] if r["direction"] == "in" else None,
                "text": to_plain(r["text"] or "") if r["direction"] == "out" else r["text"],
                "at": parse_utc(r["at"]),
                "state": None if r["route"] == "quiet" else states.get(r["status"]),
            }
            for r in rows
        ]

    def _as_said(self, tx_id: int, *, whole: bool) -> str:
        """An entry added in the app, as its person would tell of it: it is in the ledger."""
        entry = self._transaction(tx_id, whole=whole)
        assert entry is not None  # noqa: S101 - its line refers to it
        done = "e depois foi excluído" if entry["status"] == "void" else "e já está registrado"
        return (
            f"Adicionei o lançamento #{tx_id} pelo formulário do Painel, {done}: {entry['description']}\n"
            + entry_card(entry)
        )

    async def quote(self, message_id: int) -> dict | None:
        """An item of the conversa as a reply to it quotes it: whether nheww wrote it (`out`), its
        `kind`, the `person` and what it says now. None: it was deleted."""
        row = self.db.row(
            "SELECT m.direction, u.name AS person,"
            # What was put into a meta is talked about as a lançamento is.
            " CASE WHEN p.status = 'recorded' OR s.id IS NOT NULL THEN 'entry' ELSE m.kind END AS kind"
            " FROM messages m LEFT JOIN pending_entries p ON p.message_id = m.id"
            " LEFT JOIN savings s ON s.message_id = m.id"
            " LEFT JOIN users u ON u.id = m.user_id WHERE m.id = ?1 AND m.deleted_at IS NULL",
            message_id,
        )
        if row is None:
            return None
        said = await self._quote(message_id)
        return {
            "out": row["direction"] == "out",
            "kind": row["kind"],
            "person": row["person"],
            "text": said,
        }

    # --- attachments -----------------------------------------------------------------------------

    async def attachments(self, message_id: int) -> list[dict]:
        """The attachments of a message, each with what was read of it (`extracted`; None
        while it was not read, and once it was erased, at `erased_at`)."""
        return [
            dict(r)
            for r in self.db.rows(
                "SELECT id, kind, format, file, original, name, extracted, erased_at, taken_for FROM attachments"
                " WHERE message_id = ?1"
                " ORDER BY id",
                message_id,
            )
        ]

    async def keep_readings(self, readings: Sequence[tuple[int, str, dict | None]]) -> None:
        """Keep what was read of the attachments of a message, all of them or none: (its
        number, the text, and for a document how many `pages` it has, the ones that gave nothing (`beyond`,
        `blank`, `unread`, `skipped`: see Document), the place from which nothing was read (`stopped`), how many `pictures`
        in it were not, of a spreadsheet its `hidden` sheets and the places of its `unsolved` formulas, and its `lines`
        (Place, text) when it is worked through line by line: then each one is accounted for)."""
        with self.db.transaction():
            for attachment_id, extracted, read in readings:
                self.db.run(
                    "UPDATE attachments SET extracted = ?2 WHERE id = ?1", attachment_id, extracted
                )
                self.db.run("DELETE FROM pages_read WHERE attachment_id = ?1", attachment_id)
                if read is None:
                    continue
                self.db.run(
                    "INSERT INTO documents (attachment_id, pages, beyond, blank, unread, skipped, stopped, pictures,"
                    " hidden, unsolved) VALUES (?1, ?2, ?3, ?4, ?5, ?6, ?7, ?8, ?9, ?10)",
                    attachment_id,
                    read["pages"],
                    list(read["beyond"]),
                    list(read["blank"]),
                    list(read["unread"]),
                    list(read["skipped"]),
                    read["stopped"] and read["stopped"].kept(),
                    read["pictures"],
                    list(read["hidden"]),
                    [place.kept() for place in read["unsolved"]],
                )
                for number, (place, text) in enumerate(read["lines"], start=1):
                    self.db.run(
                        "INSERT INTO document_lines (attachment_id, line, place, text)"
                        " VALUES (?1, ?2, ?3, ?4)",
                        attachment_id,
                        number,
                        place.kept(),
                        text,
                    )

    def take_for(self, attachment_id: int, what: Literal["other", "question"]) -> None:
        """What a file is taken for that opens no conferência (see the schema)."""
        self.db.run("UPDATE attachments SET taken_for = ?2 WHERE id = ?1", attachment_id, what)

    def work_again(self, attachment_id: int) -> int:
        """The message of this attachment is worked on once more, as if it had just come. -> whose it is."""
        person = self.db.value(
            "UPDATE inbox SET status = 'queued', finished_at = NULL, begun = 0, tries = 0"
            " WHERE message_id = (SELECT message_id FROM attachments WHERE id = ?1) RETURNING user_id",
            attachment_id,
        )
        self.db.run(
            "UPDATE attachments SET extracted = NULL WHERE id = ?1 AND taken_for = 'other'",
            attachment_id,
        )
        return person

    async def pages_read(self, attachment_id: int) -> dict[int, str | None]:
        """What the model read so far of the scanned pages of a PDF that is not read whole yet."""
        return {
            row["page"]: row["text"]
            for row in self.db.rows(
                "SELECT page, text FROM pages_read WHERE attachment_id = ?1", attachment_id
            )
        }

    async def keep_page(self, attachment_id: int, page: int, text: str | None) -> None:
        self.db.run(
            "INSERT INTO pages_read (attachment_id, page, text) VALUES (?1, ?2, ?3)",
            attachment_id,
            page,
            text,
        )

    async def forget_pages(self, message_id: int) -> None:
        """Its files were read, or will not be."""
        self.db.run(
            "DELETE FROM pages_read WHERE attachment_id IN"
            " (SELECT id FROM attachments WHERE message_id = ?1)",
            message_id,
        )

    async def heard(self, message_id: int, state: str, words: str | None = None) -> None:
        """What became of the audio of a message (attachments.heard). Its `words` are what the
        person said from now on, as if they had written it. Unless it is tried again, nobody has
        the audio any more: its file goes with the next `tidy`."""
        with self.db.transaction():
            self.db.run(
                "UPDATE attachments SET heard = ?2,"
                " erased_at = CASE WHEN ?2 <> 'later' THEN now() END"
                " WHERE message_id = ?1 AND kind = 'voice'",
                message_id,
                state,
            )
            self.db.run(
                "UPDATE messages SET text = COALESCE(?2, text) WHERE id = ?1", message_id, words
            )
            self.items_changed([message_id])

    async def audio(self, message_id: int) -> dict | None:
        """The audio of a message: its `file`, what became of it (`heard`) and its `words`."""
        row = self.db.row(
            "SELECT a.file, a.heard, m.text AS words FROM attachments a"
            " JOIN messages m ON m.id = a.message_id WHERE m.id = ?1 AND a.kind = 'voice'",
            message_id,
        )
        return dict(row) if row else None

    async def get_attachment(self, attachment_id: int) -> dict | None:
        row = self.db.row(
            "SELECT a.id, a.kind, a.format, a.file, a.name, a.erased_at, a.expired_at, a.taken_for, m.thread_id,"
            " f.file IS NOT NULL AS there FROM attachments a JOIN messages m ON m.id = a.message_id"
            " LEFT JOIN files f ON f.file = a.file WHERE a.id = ?1",
            attachment_id,
        )
        return dict(row) if row else None

    async def answered_by(self, message_id: int | None) -> list[dict]:
        """The questions a message was taken for the answer of: their options, and what it said."""
        rows = self.db.rows(
            "SELECT options, answer FROM questions WHERE answered_in = ?1", message_id
        )
        return [{"options": _json(row["options"]) or [], "answer": row["answer"]} for row in rows]

    async def came_with(self, thread_id: int, attachment_id: int | None = None) -> datetime | None:
        """When the message with a file was written: with this one, or else with the last of a thread."""
        moment = self.db.value(
            "SELECT written(i.payload, m.created_at) FROM attachments a"
            " JOIN messages m ON m.id = a.message_id LEFT JOIN inbox i ON i.message_id = m.id"
            " WHERE a.kind <> 'voice' AND CASE WHEN ?2 IS NULL THEN m.thread_id = ?1 ELSE a.id = ?2 END"
            " ORDER BY a.id DESC LIMIT 1",
            thread_id,
            attachment_id,
        )
        return parse_utc(moment) if moment else None

    async def receipt(self, entry: Mapping[str, Any]) -> dict | None:
        """What an entry was read from, as the conversa shows it."""
        return next(iter(self._files("a.id = ?1", entry["receipt"])), None)

    def _files(self, which: str, *args: Any) -> list[dict]:
        """Attachments as the conversa shows them. `which`: a condition on attachments `a`.
        `kept`: can it be opened, and `until` which day? None: it is over, and nheww has
        yet to read it. Why not: `expired`, its 6 months were over (also if its lançamento was erased
        after that), or `erased`, it went with its lançamento, or else it was lost. Its file may still
        be on the disk, because it was sent twice or is about to go, and it is not shown any more."""
        found = []
        for r in self.db.rows(
            "SELECT a.id, a.kind, a.format, a.file, a.name, a.seconds, a.heard, f.size, f.width, f.height,"
            " f.file IS NOT NULL AS kept, a.expired_at IS NOT NULL AS expired,"
            " a.erased_at IS NOT NULL AND a.expired_at IS NULL AS erased,"
            " (SELECT CAST(max(b.sent_at) AS TEXT) FROM attachments b WHERE b.file = f.file AND b.erased_at IS NULL"
            "  AND b.expired_at IS NULL) AS sent"
            " FROM attachments a LEFT JOIN files f ON f.file = a.file AND a.erased_at IS NULL"
            f" AND a.expired_at IS NULL WHERE {which}",
            *args,
        ):
            until = keeping.last_day(parse_utc(r["sent"]), self.tz) if r["sent"] else None
            found.append(
                dict(r)
                | {name: bool(r[name]) for name in ("kept", "expired", "erased")}
                | {"until": until.isoformat() if until and until >= self.db.today() else None}
            )
        return found

    # --- the files on the disk: only files.py changes them, and these rows with them ---------------

    async def keep_file(
        self,
        file: str,
        kind: str,
        size: int,
        format: str | None = None,
        width: int | None = None,
        height: int | None = None,
        seconds: int | None = None,
    ) -> None:
        self.db.run(
            "INSERT INTO files (file, kind, size, format, width, height, seconds, kept_at)"
            " VALUES (?1, ?2, ?3, ?4, ?5, ?6, ?7, now())"
            " ON CONFLICT (file) DO UPDATE SET kept_at = excluded.kept_at",
            file,
            kind,
            size,
            format,
            width,
            height,
            seconds,
        )

    async def file(self, file: str) -> dict | None:
        """Its `kind`, the `format` of a document and the `seconds` of an audio. None: there is no such file."""
        row = self.db.row("SELECT kind, format, seconds FROM files WHERE file = ?1", file)
        return dict(row) if row else None

    async def files(self) -> list[str]:
        """The files that stay, which the copy on a person's computer has too. An audio only waits for its words, and
        would live on in the copies after it was erased here."""
        rows = self.db.rows("SELECT file FROM files WHERE kind <> 'voice' ORDER BY file")
        return [row["file"] for row in rows]

    async def unwanted_files(self) -> dict[str, datetime]:
        """The files that no message has any more, or only as one that was erased with its
        lançamento or whose months are over, and when each last arrived. An audio that was listened to is not waited for: it arrived long ago."""
        rows = self.db.rows(
            "SELECT file, kept_at, kind = 'voice' AND EXISTS"
            " (SELECT 1 FROM attachments a WHERE a.file = f.file) AS heard FROM files f WHERE NOT EXISTS"
            " (SELECT 1 FROM attachments a WHERE a.file = f.file AND a.erased_at IS NULL"
            " AND a.expired_at IS NULL)"
        )
        return {row["file"]: LONG_AGO if row["heard"] else row["kept_at"] for row in rows}

    def sent_files(self) -> list[keeping.Sent]:
        """Every picture and document that can be opened, and until when."""
        return keeping.sent_files(self.db.rows(keeping.SENT), self.tz)

    def expire_files(self, today: date) -> None:
        """From here on nobody can open the ones whose months are over, and what shows them says
        why. The files themselves are `unwanted_files` now, and go from the disk after this."""
        due = [one.file for one in self.sent_files() if one.over(today) and not one.unread]
        with self.db.transaction():
            for file in due:
                self.db.run(
                    "UPDATE attachments SET expired_at = now()"
                    " WHERE file = ?1 AND erased_at IS NULL AND expired_at IS NULL",
                    file,
                )
                self.file_changed(file)

    async def forget_file(self, file: str) -> None:
        """It is gone from the disk. What shows it says so from now on."""
        with self.db.transaction():
            self.db.run("DELETE FROM files WHERE file = ?1", file)
            self.file_changed(file)

    def file_changed(self, file: str) -> None:
        """Whether it can be opened, or until when: every item that shows it is another one."""
        self.items_changed(
            row["id"]
            for row in self.db.rows(
                "SELECT message_id AS id FROM attachments WHERE file = ?1"
                " UNION SELECT m.id FROM attachments a JOIN messages m ON m.attachment_id = a.id"
                " WHERE a.file = ?1"
                " UNION SELECT m.id FROM attachments a JOIN transactions t ON t.attachment_id = a.id"
                " JOIN messages m ON m.transaction_id = t.id WHERE a.file = ?1 ORDER BY 1",
                file,
            )
        )

    # --- documents, and the lines of the long ones ------------------------------------------------

    async def documents(
        self, *, message_id: int | None = None, thread_id: int | None = None
    ) -> list[Document]:
        """The documents of a message, or of a whole thread, oldest first."""
        return [
            Document(
                id=r["attachment_id"],
                pages=r["pages"],
                format=r["format"],
                beyond=r["beyond"],
                blank=r["blank"],
                unread=r["unread"],
                skipped=r["skipped"],
                stopped=r["stopped"] and Place(**r["stopped"]),
                pictures=r["pictures"],
                hidden=r["hidden"],
                unsolved=[Place(**place) for place in r["unsolved"]],
                lines=[
                    Line(**dict(line) | {"place": Place(**line["place"])})
                    for line in self.db.rows(
                        "SELECT line AS number, place, text, outcome, transaction_id AS entry, note"
                        " FROM document_lines WHERE attachment_id = ?1 ORDER BY line",
                        r["attachment_id"],
                    )
                ],
            )
            for r in self.db.rows(
                "SELECT d.*, a.format FROM documents d JOIN attachments a ON a.id = d.attachment_id"
                " JOIN messages m ON m.id = a.message_id"
                " WHERE m.id = ?1 OR m.thread_id = ?2 ORDER BY d.attachment_id",
                message_id,
                thread_id,
            )
        ]

    async def settle_lines(
        self,
        attachment_id: int,
        lines: Sequence[int],
        outcome: str,
        *,
        entry: int | None = None,
        note: str | None = None,
    ) -> None:
        with self.db.transaction():
            self._settle_lines(attachment_id, lines, outcome, entry, note)

    def _settle_lines(
        self,
        attachment_id: int,
        lines: Sequence[int],
        outcome: str,
        entry: int | None,
        note: str | None = None,
    ) -> None:
        """All of the lines, or none: a line that already belongs to an entry keeps it."""
        found = {
            r["line"]: r["transaction_id"]
            for r in self.db.rows(
                "SELECT line, transaction_id FROM document_lines WHERE attachment_id = ?1"
                f" AND line {_IN_LIST.format(n=2)}",
                attachment_id,
                list(lines),
            )
        }
        unknown = sorted(set(lines) - set(found))
        if unknown:
            raise StoreError(f"Attachment #{attachment_id} has no numbered lines {unknown}.")
        taken = {line: made for line, made in found.items() if made is not None}
        if taken:
            which = ", ".join(f"line {line} is entry #{made}" for line, made in taken.items())
            raise StoreError(f"Nothing was saved: {which} already. Leave those lines out.")
        self.db.run(
            "UPDATE document_lines SET outcome = ?3, transaction_id = ?4, note = ?5"
            f" WHERE attachment_id = ?1 AND line {_IN_LIST.format(n=2)}",
            attachment_id,
            list(lines),
            outcome,
            entry,
            note,
        )

    async def transactions_for_file(
        self, file: str, message_id: int, original: str | None = None
    ) -> list[int] | None:
        """The live transactions made from this exact file, or from the same `original` reduced
        by another device, when it was sent in a message other than this one; None if it never
        was (or could not be read then). A receipt that was erased with its entry is known by the
        name of its file, and by its `original`, and has none."""
        rows = self.db.rows(
            f"""
            SELECT t.id
            FROM attachments a
            JOIN messages m ON m.id = a.message_id
            LEFT JOIN transactions t ON t.thread_id = m.thread_id AND t.status = 'confirmed' AND {_FIRST}
            WHERE (a.file = ?1 OR a.original = ?3) AND a.message_id < ?2
              AND (a.extracted IS NOT NULL OR a.erased_at IS NOT NULL OR m.deleted_at IS NOT NULL)
            """,
            file,
            message_id,
            original,
        )
        if not rows:
            return None
        return sorted({r["id"] for r in rows if r["id"] is not None})

    async def thread_transcript(self, thread_id: int, limit: int = 30) -> list[dict]:
        """The last messages of a thread, oldest first, with when each was `written`, attachments and
        question details.
        Notices and the entries shown are not part of what was said.

        A message that replies to something outside its thread (a settled subject, an entry
        someone else recorded) carries it along as `quoted`: what it says now."""
        messages = self.db.rows(
            """
            SELECT * FROM (
                SELECT msg.id, msg.turn, msg.direction, msg.kind, msg.text, u.name AS person,
                       written(i.payload, msg.created_at) AS written, other.id AS replied, q.options, q.transaction_id AS about,
                       q.status AS question_status, p.id AS pending, p.status AS pending_status,
                       p.transaction_id AS recorded, answered.pending_id AS answers
                FROM messages msg
                LEFT JOIN users u ON u.id = msg.user_id
                LEFT JOIN inbox i ON i.message_id = msg.id
                LEFT JOIN questions q ON q.message_id = msg.id
                LEFT JOIN pending_entries p ON p.id = q.pending_id
                LEFT JOIN questions answered ON answered.answered_in = msg.id
                      AND answered.pending_id IS NOT NULL
                LEFT JOIN messages other
                       ON other.id = msg.reply_to AND other.thread_id IS NOT msg.thread_id
                WHERE msg.thread_id = ?1 AND msg.kind NOT IN ('notice', 'entry')
                  AND msg.deleted_at IS NULL
                ORDER BY msg.turn DESC, msg.id DESC
                LIMIT ?2
            ) recent ORDER BY turn, id
            """,
            thread_id,
            limit,
        )
        attachments = self.db.rows(
            "SELECT a.id, a.message_id, a.kind, a.format, a.extracted, a.erased_at, a.expired_at"
            " FROM attachments a JOIN messages m ON m.id = a.message_id"
            " WHERE m.thread_id = ?1 ORDER BY a.id",
            thread_id,
        )
        # The words of an audio are the text of its message.
        spoken = {a["message_id"] for a in attachments if a["kind"] == "voice"}
        attachments = [a for a in attachments if a["kind"] != "voice"]
        documents = {
            document.id: document for document in await self.documents(thread_id=thread_id)
        }
        by_message: dict[int, list[dict]] = {}
        for a in attachments:
            by_message.setdefault(a["message_id"], []).append(
                dict(a) | {"document": documents.get(a["id"])}
            )
        return [
            dict(m)
            | {
                "text": html.unescape(m["text"] or "") if m["direction"] == "out" else m["text"],
                "written": parse_utc(m["written"]),
                "options": _json(m["options"]),
                "quoted": await self._quote(m["replied"]) if m["direction"] == "in" else None,
                "attachments": by_message.get(m["id"], []),
                "spoken": m["id"] in spoken,
            }
            for m in messages
        ]

    async def _quote(self, message_id: int | None) -> str | None:
        """What an item of the conversa says, in plain text."""
        row = self.db.row(
            "SELECT m.direction, m.text, m.transaction_id, m.whole, p.status, p.draft FROM messages m"
            " LEFT JOIN pending_entries p ON p.message_id = m.id"
            " WHERE m.id = ?1 AND m.deleted_at IS NULL",
            message_id,
        )
        if row is None:
            return None
        said = to_plain(row["text"] or "") if row["direction"] == "out" else row["text"]
        if row["status"] is not None:  # it is a lançamento by now, or never will be one
            said = "" if row["status"] == "recorded" else entry_card(row["draft"])
        parts = [said, *(a["extracted"] for a in await self.attachments(message_id))]
        if row["transaction_id"] is not None:
            entry = self._transaction(row["transaction_id"], whole=bool(row["whole"]))
            parts.append(entry_card(entry))
        if (saving := metas.shown_at(self.db, message_id or 0)) is not None:
            parts.append(f"(S{saving.id})")  # how the model names it
        return "\n".join(part for part in parts if part) or None

    async def earlier_threads(self, thread_id: int, minutes: int, limit: int = 3) -> list[dict]:
        """The subjects a thread may be the follow-up of, oldest first, each with its `id`,
        its `status` and when it began (`began`: when its first message was written). They are over, and the model would
        otherwise know nothing of them:

        - the subject of the message this thread's first message was a reply to,
          however old and however it ended (a reply to a message of a waiting subject
          continues that subject, and never gets here);
        - the subjects that were settled up to `minutes` before that first message was written, or since
          then if they had begun before it, the `limit` most recent of them, whoever they were with:
          everyone read them, and anyone may go on from there. Only settled ones, in which nheww said
          or showed something: nobody pointed at one that was forgotten for lack of an answer."""
        thread = self.db.row("SELECT created_at FROM threads WHERE id = ?1", thread_id)
        if thread is None:
            return []
        first = self.db.row(
            "SELECT m.reply_to, written(i.payload, i.received_at) AS written FROM inbox i"
            " LEFT JOIN messages m ON m.id = i.message_id"
            " WHERE i.thread_id = ?1 ORDER BY i.id LIMIT 1",
            thread_id,
        )
        began = (
            "COALESCE((SELECT written(i.payload, i.received_at) FROM inbox i"
            " WHERE i.thread_id = t.id ORDER BY i.id LIMIT 1), t.created_at)"
        )
        found: dict[int, dict] = {}
        replied = first["reply_to"] if first else None
        if replied is not None:
            for row in self.db.rows(
                f"SELECT t.id, t.status, {began} AS began FROM messages m"
                " JOIN threads t ON t.id = m.thread_id"
                " WHERE m.id = ?1 AND t.id <> ?2 AND t.status <> 'open'",
                replied,
                thread_id,
            ):
                found[row["id"]] = dict(row) | {"began": parse_utc(row["began"])}
        written = parse_utc(first["written"]) if first else thread["created_at"]
        for row in self.db.rows(
            f"SELECT t.id, t.status, {began} AS began FROM threads t WHERE t.id < ?1"
            " AND t.status = 'cleared' AND t.closed_at >= ?2 AND began <= ?4"
            " AND EXISTS (SELECT 1 FROM messages m"
            " WHERE m.thread_id = t.id AND m.direction = 'out') ORDER BY t.id DESC LIMIT ?3",
            thread_id,
            written - timedelta(minutes=minutes),
            limit,
            written,
        ):
            found[row["id"]] = dict(row) | {"began": parse_utc(row["began"])}
        return [found[key] for key in sorted(found)]

    # --- questions -------------------------------------------------------------------------------

    _QUESTION_SELECT = """
        SELECT q.id, q.thread_id, q.message_id, q.text, q.options, q.status, q.answer,
               q.transaction_id, q.asked_at, t.user_id, t.status AS thread_status,
               t.waiting_until, q.pending_id, p.draft, p.status AS pending_status, p.settled_by,
               answered.user_id AS answered_by
        FROM questions q
        JOIN threads t ON t.id = q.thread_id
        LEFT JOIN pending_entries p ON p.id = q.pending_id
        LEFT JOIN messages answered ON answered.id = q.answered_in
    """

    async def add_question(
        self,
        thread_id: int,
        text: str,
        options: list[str],
        *,
        user_id: int,
        about: int | None = None,
        show: bool = True,
        draft: dict[str, Any] | None = None,
        pending: int | None = None,
        told_at: datetime | None = None,
        reply_to: int | None = None,
        new_category: str | None = None,
    ) -> int:
        """Put a question in the conversa (see Conversa.ask). -> its place there."""
        if draft is not None:
            draft = json.loads(json.dumps(draft, default=str))
        with self.db.transaction():
            line = None
            if pending is not None:
                known = self.db.row(
                    "SELECT thread_id, message_id, draft FROM pending_entries"
                    " WHERE id = ?1 AND status = 'open'",
                    pending,
                )
                if known is None:
                    raise StoreError(f"P{pending} does not wait any more.")
                # The rest of what is said of it goes where it was told.
                thread_id, line = known["thread_id"], known["message_id"]
                self.db.run(
                    "UPDATE questions SET status = 'expired' WHERE pending_id = ?1"
                    " AND status = 'open'",
                    pending,
                )
                news = {name: value for name, value in (draft or {}).items() if value is not None}
                self.db.run(
                    "UPDATE pending_entries SET draft = ?2 WHERE id = ?1",
                    pending,
                    known["draft"] | news,
                )
            message_id = self._add_message(
                direction="out",
                kind="question",
                user_id=user_id,
                thread_id=thread_id,
                text=text,
                reply_to=reply_to,
                transaction_id=about if show and draft is None and pending is None else None,
                whole=self.stands_for_all(about) if about is not None else True,
            )
            if draft is not None and pending is None:
                pending = self.db.value(
                    "INSERT INTO pending_entries (message_id, thread_id, draft, told_by, told_at)"
                    " VALUES (?1, ?2, ?3, ?4, ?5) RETURNING id",
                    message_id,
                    thread_id,
                    draft,
                    user_id,
                    told_at or self.db.clock(),
                )
            self.db.run(
                "INSERT INTO questions (thread_id, message_id, transaction_id, text, options,"
                " pending_id, new_category, asked_at) VALUES (?1, ?2, ?3, ?4, ?5, ?6, ?7, now())",
                thread_id,
                message_id,
                about,
                text,
                list(options),
                pending,
                new_category,
            )
            if line is not None:
                self._changed(line)
        return message_id

    async def get_question(self, question_id: int) -> dict | None:
        row = self.db.row(self._QUESTION_SELECT + " WHERE q.id = ?1", question_id)
        return dict(row) if row else None

    async def open_questions(self, thread_id: int | None = None) -> list[dict]:
        rows = self.db.rows(
            self._QUESTION_SELECT
            + " WHERE q.status = 'open' AND (?1 IS NULL OR q.thread_id = ?1) ORDER BY q.id",
            thread_id,
        )
        return [dict(r) for r in rows]

    def said_in(self, message_id: int | None) -> str:
        """What a person wrote or spoke in this message alone."""
        return self.db.value(
            "SELECT COALESCE(m.text, '') || ' ' || COALESCE((SELECT group_concat(a.extracted, ' ')"
            " FROM attachments a WHERE a.message_id = m.id AND a.kind = 'voice'), '')"
            " FROM messages m WHERE m.id = ?1 AND m.direction = 'in'",
            message_id,
        ) or ""  # fmt: skip

    def said_by_people(
        self,
        threads: Collection[int],
        message_id: int | None,
        pending: Collection[int],
        *,
        notes: bool = True,
    ) -> str:
        """What may name a categoria: what people wrote or spoke in these threads, in the threads of these pending entries and in
        the message this one replies to, the answers they gave there, and the memórias unless `notes` is False. Not what was read of a file. A question
        that was answered with a yes was said too."""
        here = json.dumps(list(threads)), json.dumps(list(pending)), message_id
        parts = [
            row["text"]
            for row in self.db.rows(
                "SELECT m.text FROM messages m WHERE m.direction = 'in' AND m.deleted_at IS NULL AND (m.id = ?3"
                " OR m.id = (SELECT reply_to FROM messages WHERE id = ?3)"
                f" OR m.thread_id {_IN_LIST.format(n=1)}"
                f" OR m.thread_id IN (SELECT thread_id FROM pending_entries WHERE id {_IN_LIST.format(n=2)}))"
                " UNION ALL SELECT a.extracted FROM attachments a JOIN messages m ON m.id = a.message_id"
                " WHERE a.kind = 'voice' AND m.deleted_at IS NULL"
                f" AND (m.id = ?3 OR m.thread_id {_IN_LIST.format(n=1)})"
                + (" UNION ALL SELECT text FROM notes" if notes else ""),
                *here,
            )
        ]
        for row in self.db.rows(
            "SELECT text, answer FROM questions WHERE answer IS NOT NULL"
            f" AND (thread_id {_IN_LIST.format(n=1)} OR pending_id {_IN_LIST.format(n=2)})",
            *here[:2],
        ):
            parts.append(row["answer"])
            if re.match(r"(sim|isso|os dois|as duas|pode( ser| sim)?$|claro|ok|beleza)\b", normalize(row["answer"])):  # fmt: skip
                parts.append(row["text"])
        return "\n".join(filter(None, parts))

    def may_create_category(
        self, name: str, thread_id: int, pending: Collection[int], message_id: int | None
    ) -> bool:
        """Did a person decide that there is a new categoria with this name? They did when a question
        of this thread, or about one of these pending entries, offered it; and when they said the
        name themselves, in a message that speaks of a categoria or answers such a question."""
        wanted = normalize(name)
        offered = [
            row["new_category"]
            for row in self.db.rows(
                "SELECT new_category FROM questions WHERE new_category IS NOT NULL"
                f" AND (thread_id = ?1 OR pending_id {_IN_LIST.format(n=2)})",
                thread_id,
                json.dumps(list(pending)),
            )
        ]
        if wanted in map(normalize, offered):
            return True
        said = _words(self.said_in(message_id))
        chose = re.search(" categorias? ", said) or self.db.value(
            "SELECT 1 FROM questions WHERE answered_in = ?1 AND new_category IS NOT NULL",
            message_id,
        )
        return bool(chose) and bool(_words(wanted).strip()) and _words(wanted) in said

    async def answer_in_words(self, message_id: int, answer: str) -> int | None:
        """A message was written in a thread that waits, and is taken for the answer: its question
        cannot be tapped any more. With several pending entries there it is the one the message
        replies to; without a reply nobody knows yet, and all of them go on waiting.
        -> the pending entry it answers."""
        with self.db.transaction():
            row = self.db.row("SELECT thread_id, reply_to FROM messages WHERE id = ?1", message_id)
            open_now = await self.open_questions(row["thread_id"])
            asked = [one for one in open_now if one["pending_id"] is not None]
            if len(asked) > 1:
                replied = self.db.value(
                    "SELECT COALESCE((SELECT id FROM pending_entries WHERE message_id = ?1),"
                    " (SELECT pending_id FROM questions WHERE message_id = ?1))",
                    row["reply_to"],
                )
                asked = [one for one in asked if one["pending_id"] == replied]
            for question in [*asked, *(one for one in open_now if one["pending_id"] is None)]:
                self._answer(question["id"], answer, message_id)
        return asked[0]["pending_id"] if asked else None

    def _answer(self, question_id: int, answer: str, message_id: int | None = None) -> None:
        self.db.run(
            "UPDATE questions SET status = 'answered', answer = ?2, answered_in = ?3,"
            " answered_at = now() WHERE id = ?1",
            question_id,
            answer,
            message_id,
        )
        self._question_changed(question_id)

    def _reopen(self, question_id: int) -> None:
        """It waits again, unless it does, or its answer is still in the queue."""
        if self.db.run(
            "UPDATE questions SET status = 'open', answer = NULL, answered_at = NULL,"
            " answered_in = NULL WHERE id = ?1 AND status <> 'open' AND NOT EXISTS"
            " (SELECT 1 FROM inbox i WHERE i.message_id = answered_in AND i.status = 'queued')",
            question_id,
        ):
            self._question_changed(question_id)

    def questions_changed(self, question_ids: Iterable[int]) -> None:
        for question_id in question_ids:
            self._question_changed(question_id)

    def _question_changed(self, question_id: int) -> None:
        """So did every item that shows it."""
        for row in self.db.rows(
            "SELECT message_id FROM questions WHERE id = ?1 UNION SELECT p.message_id"
            " FROM questions q JOIN pending_entries p ON p.id = q.pending_id WHERE q.id = ?1",
            question_id,
        ):
            self._changed(row["message_id"])

    # --- pending entries (what may settle one is in pending.py) ------------------------------------

    # How a thread started.
    _SUBJECT = """(SELECT CASE WHEN m.deleted_at IS NULL THEN m.text
                               ELSE 'a message that was deleted' END
                    FROM messages m WHERE m.thread_id = t.id AND m.direction = 'in'
                    ORDER BY m.turn, m.id LIMIT 1)"""

    _PENDING_SELECT = (
        """
        SELECT p.id, p.message_id, p.thread_id, p.draft, p.status, p.transaction_id, p.told_by,
               told.name AS person, p.told_at, p.settled, p.settled_from,
               settled.name AS settled_by, q.text AS question, q.options, q.asked_at, """
        + _SUBJECT
        + """ AS subject
        FROM pending_entries p
        JOIN threads t ON t.id = p.thread_id
        JOIN questions q ON q.id = (SELECT max(id) FROM questions WHERE pending_id = p.id)
        LEFT JOIN users told ON told.id = p.told_by
        LEFT JOIN users settled ON settled.id = p.settled_by
    """
    )

    def _pending(self, which: str, *args: Any) -> list[dict]:
        rows = self.db.rows(f"{self._PENDING_SELECT} WHERE {which} ORDER BY p.id", *args)
        return [dict(row) | {"question": to_plain(row["question"])} for row in rows]

    async def pending_entries(self) -> list[dict]:
        """Every entry that somebody told and that waits for a detail, oldest first. The ones of an extrato have no
        question yet, and are none of these (conferencias.py)."""
        return self._pending("p.status = 'open'")

    async def pending_settled_from(self, message_id: int | None) -> list[dict]:
        """The ones a message settled, before the work on it was interrupted."""
        return self._pending("p.settled_from = ?1", message_id)

    async def pending_entry(self, pending_id: int) -> dict | None:
        found = self._pending("p.id = ?1", pending_id)
        return found[0] if found else None

    async def receipt_of_pending(self, pending_id: int) -> int | None:
        """The attachment a pending entry was told with: the only one its conversation had when it
        began to wait. None when there was none, or several."""
        found = self.db.rows(
            "SELECT a.id FROM pending_entries p JOIN messages m ON m.thread_id = p.thread_id"
            " AND m.id < p.message_id JOIN attachments a ON a.message_id = m.id"
            " WHERE p.id = ?1 AND a.kind <> 'voice' AND a.erased_at IS NULL LIMIT 2",
            pending_id,
        )
        return found[0]["id"] if len(found) == 1 else None

    async def pending_of(self, thread_id: int) -> list[dict]:
        """The pending entries of a thread, also the ones that were settled."""
        return self._pending("p.thread_id = ?1", thread_id)

    async def waiting_pending(self, message_id: int) -> list[dict]:
        """The entries that were pending for whoever sent this message."""
        return self._pending(self._PENDING_THEN.format(message="?1"), message_id)

    async def answers(self, message_id: int) -> int | None:
        """The pending entry whose question a message answered."""
        return self.db.value(
            "SELECT pending_id FROM questions WHERE answered_in = ?1 AND pending_id IS NOT NULL",
            message_id,
        )

    async def pending_at(self, place: int) -> dict | None:
        """The pending entry whose line is at a place of the conversa."""
        found = self._pending("p.message_id = ?1", place)
        return found[0] if found else None

    async def discard_pending(
        self, pending_id: int, by: int, settled_from: int | None = None
    ) -> None:
        """It is given up. Nothing had been recorded, so there is nothing to undo."""
        with self.db.transaction():
            self.settle_pending(pending_id, "discarded", by, settled_from)

    async def discard_at(self, place: int, by: int) -> None:
        """A person discards the pending entry of a line. Raises TooLate when it was settled, or
        somebody has just answered."""
        with self.db.transaction():
            pending = await self.pending_at(place)
            if pending is None:
                raise StoreError("There is no pending entry there.")
            me = self.db.value("SELECT name FROM users WHERE id = ?1", by)
            if pending["status"] == "discarded" and pending["settled_by"] == me:
                return  # the same tap again
            question = self.db.row(
                self._QUESTION_SELECT + " WHERE q.pending_id = ?1 ORDER BY q.id DESC LIMIT 1",
                pending["id"],
            )
            if pending["status"] != "open" or question["status"] != "open":
                raise TooLate(self._too_late(question, by))
            self.settle_pending(pending["id"], "discarded", by)
            await self.audit(pending["thread_id"], by, "discard_pending", {"pending": pending["id"]}, True, "from its line")  # fmt: skip

    def settle_pending(
        self,
        pending_id: int,
        status: str,
        by: int | None,
        settled_from: int | None = None,
        transaction_id: int | None = None,
    ) -> None:
        """The first one to settle it counts. Whoever comes later gets StoreError."""
        pending = self.db.row(
            "SELECT message_id, thread_id FROM pending_entries WHERE id = ?1 AND status = 'open'",
            pending_id,
        )
        if pending is None:
            raise StoreError(f"P{pending_id} does not wait any more. Nothing was saved.")
        for question in self.db.rows(
            "SELECT id FROM questions WHERE pending_id = ?1 AND status = 'open'", pending_id
        ):
            self.db.run("UPDATE questions SET status = 'expired' WHERE id = ?1", question["id"])
            self._question_changed(question["id"])
        self.db.run(
            "UPDATE messages SET transaction_id = ?2 WHERE id = ?1",
            pending["message_id"],
            transaction_id,
        )
        self.db.run(
            "UPDATE pending_entries SET status = ?2, settled_by = ?3, settled_from = ?4,"
            " transaction_id = ?5, settled = ?6 WHERE id = ?1",
            pending_id,
            status,
            by,
            settled_from,
            transaction_id,
            self._changed(pending["message_id"]),
        )
        # Nothing is left to say in its thread, unless a message is being worked on there.
        self.db.run(
            "UPDATE threads SET status = 'cleared', closed_at = now()"
            " WHERE id = ?1 AND status = 'open' AND waiting_until IS NULL AND NOT EXISTS"
            " (SELECT 1 FROM pending_entries WHERE thread_id = ?1 AND status = 'open')"
            " AND NOT EXISTS (SELECT 1 FROM inbox WHERE thread_id = ?1 AND status = 'queued')",
            pending["thread_id"],
        )

    # --- notes (the household's standing instructions) -------------------------------------------

    async def list_notes(self) -> list[dict]:
        return [dict(r) for r in self.db.rows("SELECT id, text FROM notes ORDER BY id")]

    async def add_note(self, text: str, user_id: int | None) -> int:
        """-> its number; the one it has, when the very same note is there already."""
        if there := self.db.value("SELECT id FROM notes WHERE text = ?1", text):
            return there
        return self.db.value(
            "INSERT INTO notes (text, created_by) VALUES (?1, ?2) RETURNING id", text, user_id
        )

    async def standing_notes(self) -> list[dict]:
        """The same for people: who asked for each one (`by`) and when, the newest first."""
        return [
            dict(row)
            for row in self.db.rows(
                "SELECT n.id, n.text, u.name AS by, n.created_at AS at FROM notes n"
                " LEFT JOIN users u ON u.id = n.created_by ORDER BY n.id DESC"
            )
        ]

    async def delete_note(self, note_id: int) -> bool:
        """False: it was not there any more."""
        return self.db.run("DELETE FROM notes WHERE id = ?1", note_id) > 0

    # --- audit, usage, jobs ----------------------------------------------------------------------

    async def audit(
        self,
        thread_id: int | None,
        user_id: int | None,
        tool: str,
        args: Any,
        ok: bool,
        result: str,
    ) -> None:
        self.log(thread_id, user_id, tool, args, ok, result)

    def log(
        self,
        thread_id: int | None,
        user_id: int | None,
        tool: str,
        args: Any,
        ok: bool,
        result: str,
    ) -> None:
        self.db.run(
            "INSERT INTO audit_log (thread_id, user_id, tool, args, ok, result, created_at)"
            " VALUES (?1, ?2, ?3, ?4, ?5, ?6, now())",
            thread_id,
            user_id,
            tool,
            json.dumps(args, ensure_ascii=False, default=str),
            int(ok),
            result[:2000],
        )

    async def add_run(
        self,
        thread_id: int | None,
        *,
        steps: int,
        tool_calls: int,
        prompt_tokens: int,
        completion_tokens: int,
        error: str | None,
        relatorio: bool = False,
    ) -> None:
        self.db.run(
            "INSERT INTO runs (thread_id, steps, tool_calls, prompt_tokens, completion_tokens, error,"
            " relatorio, started_at) VALUES (?1, ?2, ?3, ?4, ?5, ?6, ?7, now())",
            thread_id,
            steps,
            tool_calls,
            prompt_tokens,
            completion_tokens,
            error,
            int(relatorio),
        )

    async def runs_since(self, since: datetime) -> int:
        """The runs for what people wrote, their relatórios too. Those of a conferência have no thread, and one extrato may need a hundred: they
        take none of the day's away from people."""
        return self.db.value(
            "SELECT count(*) FROM runs WHERE started_at >= ?1 AND (thread_id IS NOT NULL OR relatorio)",
            since,
        )

    async def job_key(self, name: str) -> str | None:
        return self.db.value("SELECT last_key FROM jobs WHERE name = ?1", name)

    async def set_job_key(self, name: str, key: str) -> None:
        self.db.run(
            "INSERT INTO jobs (name, last_key) VALUES (?1, ?2)"
            " ON CONFLICT (name) DO UPDATE SET last_key = excluded.last_key, ran_at = now()",
            name,
            key,
        )
