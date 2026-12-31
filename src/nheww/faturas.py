"""The faturas that people sent, as the bank has them. Each is an extrato of its cartão (conferencias.py) with a month, and what is on it is what its movimentos
are. So nothing of one is kept twice: undone, or taken out, it is not there, and cartoes.py works that fatura out again.

**The closed one counts.** Of a cartão and a month people may send the open fatura, once or more, and then the closed one. Only the closed one with the latest days
is there, or the open one while there is none. What another one had and that one has not is of that fatura no more (`LEFT`): the lançamento stays,
and is free to be on another fatura.

**Which month** a fatura is of is said by the day it is due, then by the day it closed, by the day in the name of its file, and by its purchases (`month_of`). It is worked out once, when the file comes.

**A payment on a fatura pays the one before it**, and on the ledger it is one transferência, whichever file has it.
"""

from __future__ import annotations

from collections import Counter
from collections.abc import Iterable
from dataclasses import dataclass
from datetime import date, timedelta
from sqlite3 import Row
from typing import TYPE_CHECKING

from . import cardwords, printed
from .db import Database
from .extrato import Extrato
from .previstos import month_of as month_in
from .previstos import months_after

if TYPE_CHECKING:
    from .cartoes import Cartao

# A fatura `e` with a better one of the same month. The one with the later days is better also when neither is known to be open: an open one that somebody sends after
# the closing may not say what it was.
OVER = (
    "(EXISTS (SELECT 1 FROM extratos n JOIN conferencias nf ON nf.id = n.conferencia_id"
    " WHERE n.cartao_id = e.cartao_id AND n.month = e.month AND n.id <> e.id AND NOT n.held AND nf.undone_at IS NULL"
    " AND nf.step <> 'collecting' AND (NOT n.is_open, n.last_day, n.id) > (NOT e.is_open, e.last_day, e.id)))"
)
# What such a one had (movimento `m` of `e`) that the later one does not have.
LEFT = (
    f"({OVER} AND NOT EXISTS (SELECT 1 FROM movimentos s WHERE s.same_as = m.id)"
    " AND NOT EXISTS (SELECT 1 FROM conciliacoes l WHERE l.by_twin = m.id))"
)
# What is on an extrato: `c.transaction_id` is there as the movimento `m` of `e`. For a FROM, which goes on with JOIN or WHERE.
LISTED = (
    "conciliacoes c JOIN movimentos m ON m.id = c.movimento_id"
    f" JOIN extratos e ON e.id = m.extrato_id AND NOT {LEFT}"
)


def is_listed(db: Database, entry: int) -> bool:
    """Is some movimento this lançamento? Of a transferência one side is enough."""
    return bool(db.value(f"SELECT 1 FROM {LISTED} WHERE c.transaction_id = ?1", entry))


@dataclass(frozen=True)
class Left:
    """What of a sent fatura is on it in no lançamento."""

    count: int = 0
    cents: int = 0  # above zero: it is spending


@dataclass(frozen=True)
class Sent:
    """A fatura as the bank has it."""

    extrato: int
    conferencia: int
    month: str
    open: bool
    total: int  # what is to be paid, in cents
    says_total: bool  # False: the file does not, and it is what its lines come to
    on_it: frozenset[int]  # lançamentos
    paid_on_it: frozenset[int]  # transferências that are listed on it: they pay the one before
    waits: Left
    checked: bool


_THERE = "e.cartao_id IS NOT NULL AND NOT e.held AND f.undone_at IS NULL AND f.step <> 'collecting'"


@dataclass(frozen=True)
class Days:
    """The two that the bank gives a fatura: None, the file does not say."""

    open: bool
    closes: date | None
    due: date | None
    last: date  # of what is on it


def days(db: Database) -> dict[int, dict[str, Days]]:
    """Of every fatura that was sent, by cartão and month."""
    found: dict[int, dict[str, Days]] = {}
    for row in db.rows(
        "SELECT e.cartao_id, e.month, e.is_open, e.closes, e.due, e.last_day FROM extratos e JOIN conferencias f ON f.id = e.conferencia_id"
        f" WHERE {_THERE} ORDER BY e.is_open DESC, e.last_day, e.id"
    ):
        found.setdefault(row["cartao_id"], {})[row["month"]] = Days(
            bool(row["is_open"]), row["closes"], row["due"], row["last_day"]
        )
    return found


def sent(db: Database, cartao: int, first: str, last: str) -> dict[str, Sent]:
    """The faturas of these months that were sent, by month."""
    there: dict[str, Row] = {}
    for row in db.rows(
        "SELECT e.*, f.step = 'finished' AS checked FROM extratos e JOIN conferencias f ON f.id = e.conferencia_id"
        f" WHERE {_THERE} AND e.cartao_id = ?1 AND e.month BETWEEN ?2 AND ?3 ORDER BY e.is_open DESC, e.last_day, e.id",
        cartao,
        first,
        last,
    ):
        there[row["month"]] = row
    return {month: _sent(db, row) for month, row in there.items()}


def _sent(db: Database, row: Row) -> Sent:
    on_it, paid = set(), set()
    waits: list[int] = []
    spent = 0
    for each in db.rows(
        "SELECT m.cents, m.text, c.movimento_id IS NOT NULL OR COALESCE(p.status = 'discarded', 0) AS settled,"
        " t.id AS entry, t.kind FROM movimentos m"
        " LEFT JOIN conciliacoes c ON c.movimento_id = COALESCE(m.same_as, m.id)"
        " LEFT JOIN pending_entries p ON p.movimento_id = COALESCE(m.same_as, m.id) AND p.asked_by IS NULL"
        " LEFT JOIN transactions t ON t.id = c.transaction_id AND t.status = 'confirmed' WHERE m.extrato_id = ?1",
        row["id"],
    ):
        pays = each["cents"] > 0 and cardwords.pays(each["text"])
        if not pays:
            spent -= each["cents"]
        if each["entry"] is not None:
            (paid if each["kind"] == "transfer" else on_it).add(each["entry"])
        elif not each["settled"]:
            waits.append(0 if pays else -each["cents"])
    total = None if row["closing_cents"] is None else -row["closing_cents"]
    return Sent(
        extrato=row["id"],
        conferencia=row["conferencia_id"],
        month=row["month"],
        open=bool(row["is_open"]),
        total=spent if total is None else total,
        says_total=total is not None,
        on_it=frozenset(on_it),
        paid_on_it=frozenset(paid),
        waits=Left(len(waits), sum(waits)),
        checked=bool(row["checked"]),
    )


def covers(cartao: Cartao, day: date) -> bool:
    """Would a purchase of this day be on a fatura that was sent? Its days are those between two closings; the open one has them up to its last purchase."""
    its = cartao.bank.get(cartao.month_of(day))
    return its is not None and (not its.open or day <= its.last)


def month_of(cartao: Cartao, one: Extrato, name: str) -> str:
    """The month that a fatura is called by. `name`: of its file."""
    known = one.due or one.closes or day_in_name(cartao, name)
    if known is not None:
        near = [months_after(month_in(known), n) for n in (-2, -1, 0, 1)]
        by = cartao.closing if one.due is None and one.closes is not None else cartao.due_day
        return min(near, key=lambda month: abs(by(month) - known))
    days = [each.day for each in one.movimentos if each.parcela is None and each.cents < 0]
    months = Counter(cartao.month_of(day) for day in days or [one.last])
    return max(months, key=lambda month: (months[month], month))


def day_in_name(cartao: Cartao, name: str) -> date | None:
    """ "Fatura_2026-04-15.csv" is due on that day, if this cartão may be."""
    said = [one for one in printed.days(name.replace("_", " ")) if one.year is not None]
    if len(said) != 1:
        return None
    day = date(said[0].year or 0, said[0].month, said[0].day)
    due = [cartao.due_day(months_after(month_in(day), n)) for n in (-1, 0)]
    return day if min(abs(one - day) for one in due) <= timedelta(days=5) else None


def checked_until(db: Database, cartoes: Iterable[Cartao]) -> dict[int, date]:
    """The last day of each cartão up to which the faturas that were compared follow each other, month by month, from the first of them."""
    by_number = {each.id: each for each in cartoes}
    until: dict[int, date] = {}
    last: dict[int, str] = {}
    for row in db.rows(
        "SELECT e.cartao_id, e.month, min(e.is_open) AS is_open, max(e.whole_until) AS until FROM extratos e JOIN conferencias f ON f.id = e.conferencia_id"
        " WHERE e.cartao_id IS NOT NULL AND e.compared AND f.undone_at IS NULL GROUP BY e.cartao_id, e.month ORDER BY e.month"
    ):
        cartao, month = row["cartao_id"], row["month"]
        if cartao not in by_number or (cartao in last and last[cartao] != months_after(month, -1)):
            continue
        # A closed one has all that was bought before the day it closed.
        closed = by_number[cartao].closing(month) - timedelta(days=1)
        last[cartao], until[cartao] = month, row["until"] if row["is_open"] else closed
    return until
