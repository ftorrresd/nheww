"""What a conta yields: every movimento of it in a month is part of one lançamento, "Rendimento de novembro", with their sum. A tax on them
that the bank gives on a line of its own is part of it, and so is a yield that the bank takes back.

**What is in the sum** is what the conciliações say (`adds_up`), and nothing else is kept. A movimento that another extrato has too is
in it once (`by_twin`). So a file that is sent twice, or that overlaps another, adds only what was not there, and undoing one of two
conferências leaves the sum of the other (`add_up_again`).

**Its day** is that of the last yield in it, and so is always in its month.

**What a person made of it stays.** While its amount is the sum of what is in it, nobody changed it, and it goes on being added up. When it is
not, somebody did: what comes later is in it, and its amount is left alone. The same goes for its day. One that a person excluded does
not come back, and neither does what else that month yields.

**No lançamento is of less than nothing.** What was taken from a month is in the sum for as long as something is left (`fitting`). The rest is
for people, or the model, to say.
"""

from __future__ import annotations

from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from sqlite3 import Row
from typing import Any

from .conferencias import Seen
from .db import Database
from .previstos import month_of
from .store import Store
from .text import MONTHS


@dataclass(frozen=True)
class Sum:
    """What a lançamento adds up, of all extratos."""

    cents: int
    first: date
    last: date
    count: int


def _sum(rows: Sequence[Row]) -> Sum | None:
    if not rows:
        return None
    days = [row["occurred_on"] for row in rows]
    return Sum(sum(row["cents"] for row in rows), min(days), max(days), len(rows))


_COUNTED = (
    "SELECT m.id, m.cents, m.occurred_on, c.transaction_id, e.conferencia_id FROM conciliacoes c"
    " JOIN movimentos m ON m.id = c.movimento_id JOIN extratos e ON e.id = m.extrato_id"
    " WHERE c.adds_up AND c.by_twin IS NULL AND "
)


def of_entry(db: Database, entry: int) -> Sum | None:
    """None: it is no lançamento of yields."""
    return _sum(_in(db, entry))


def _in(db: Database, entry: int) -> list[Row]:
    return db.rows(f"{_COUNTED} c.transaction_id = ?1 ORDER BY m.occurred_on, m.id", entry)


@dataclass(frozen=True)
class Month:
    """What is known of a month of a conta so far."""

    entry: int | None = None
    there: Sum | None = None
    out: bool = False  # a person took it out


def month(db: Database, conta: int, day: date) -> Month:
    rows = db.rows(
        f"{_COUNTED} e.conta_id = ?1 AND substr(m.occurred_on, 1, 7) = ?2", conta, month_of(day)
    )
    for number in {row["transaction_id"] for row in rows} - {None}:
        if db.value("SELECT status = 'confirmed' FROM transactions WHERE id = ?1", number):
            return Month(number, of_entry(db, number))
    return Month(out=bool(rows))


def fitting(those: Iterable[Seen], there: int) -> list[Seen]:
    """The ones that can be in the sum, which was `there` without them."""
    found = []
    for each in sorted(those, key=lambda one: (-one.cents, one.day, one.id)):  # what came in first
        if there + each.cents > 0:
            there += each.cents
            found.append(each)
    return found


def name(day: date) -> str:
    return f"Rendimento de {MONTHS[day.month - 1]}"


def add_to(
    store: Store, number: int, entry: int | None, there: Sum | None, those: Sequence[Seen]
) -> int:
    """These are in it as well, by the conferência `number`. `entry`: None, there is no lançamento of them yet; without a `there`, it is one
    that people told, which gets the sum and keeps its day. -> the lançamento."""
    cents, last = sum(each.cents for each in those), max(each.day for each in those)
    if entry is None:
        conta = those[0].conta
        owners = store.db.rows("SELECT user_id FROM conta_owners WHERE conta_id = ?1", conta)
        return store.add(
            kind="income",
            amount=Decimal(cents) / 100,
            currency="BRL",
            occurred_on=last,
            description=name(last),
            counterparty=store.db.value("SELECT bank FROM contas WHERE id = ?1", conta),
            method="unknown",
            user_id=owners[0]["user_id"] if len(owners) == 1 else None,
            category_id=None,
            created_by=None,
            conta_id=conta,
            conferencia=number,
        )["id"]
    if there is None:
        _correct(store, number, entry, {"amount": Decimal(cents) / 100, "conta_id": those[0].conta})
        return entry
    amount, day = _is_added_up(store.db, entry, there)
    _correct(
        store,
        number,
        entry,
        {"amount": Decimal(there.cents + cents) / 100} if amount else {},
        max(there.last, last) if day else None,
    )
    return entry


def _is_added_up(db: Database, entry: int, there: Sum) -> tuple[bool, bool]:
    """Are its amount and its day what they were made? Otherwise a person changed them."""
    row = db.row("SELECT amount_cents, occurred_on FROM transactions WHERE id = ?1", entry)
    return row["amount_cents"] == there.cents, row["occurred_on"] == there.last


def _correct(
    store: Store, number: int, entry: int, changes: dict[str, Any], day: date | None = None
) -> None:
    store.correct(entry, changes, day=day, conferencia=number)


# --- undoing one of the conferências that it is of --------------------------------------------------------


@dataclass(frozen=True)
class Before:
    """A lançamento of yields before a conferência is undone."""

    entry: int
    amount: bool  # is it the sum still?
    day: bool


def of_conferencia(db: Database, number: int) -> list[Before]:
    found = []
    for row in db.rows(
        "SELECT DISTINCT c.transaction_id AS id FROM conciliacoes c JOIN movimentos m ON m.id = c.movimento_id"
        " JOIN extratos e ON e.id = m.extrato_id JOIN transactions t ON t.id = c.transaction_id"
        " WHERE c.adds_up AND e.conferencia_id = ?1 AND t.status = 'confirmed' ORDER BY 1",
        number,
    ):
        there = of_entry(db, row["id"])
        if there is not None:
            found.append(Before(row["id"], *_is_added_up(db, row["id"], there)))
    return found


def without(db: Database, entry: int, number: int) -> int:
    """What is left of the sum when that conferência is undone. A later one that has the same movimento counts it from then on."""
    return db.value(
        "SELECT COALESCE(sum(m.cents), 0) FROM conciliacoes c JOIN movimentos m ON m.id = c.movimento_id"
        " JOIN extratos e ON e.id = m.extrato_id WHERE c.adds_up AND c.transaction_id = ?1 AND e.conferencia_id <> ?2"
        " AND (c.by_twin IS NULL OR c.movimento_id = (SELECT o.movimento_id FROM conciliacoes o"
        "  JOIN movimentos n ON n.id = o.movimento_id JOIN extratos x ON x.id = n.extrato_id"
        "  JOIN movimentos w ON w.id = o.by_twin JOIN extratos y ON y.id = w.extrato_id"
        "  WHERE o.by_twin = c.by_twin AND y.conferencia_id = ?2 AND x.conferencia_id > ?2 ORDER BY x.conferencia_id, n.id LIMIT 1))",
        entry,
        number,
    )


def add_up_again(store: Store, one: Before) -> list[int] | None:
    """Without the ones that are gone. -> the movimentos that are in no sum any more, because nothing came in that they could be taken from;
    None: the lançamento is as it has to be, and with a list it is to go."""
    db = store.db
    if not db.value("SELECT 1 FROM transactions WHERE id = ?1 AND status = 'confirmed'", one.entry):
        return None
    rows = _in(db, one.entry)
    left = _sum(rows)
    if left is None:
        return None
    if left.cents <= 0:
        return [row["id"] for row in rows] if one.amount else None
    amount, day = _is_added_up(db, one.entry, left)
    changes = {"amount": Decimal(left.cents) / 100} if one.amount and not amount else {}
    moved = left.last if one.day and not day else None
    if changes or moved:
        _correct(store, max(row["conferencia_id"] for row in rows), one.entry, changes, moved)
    return None
