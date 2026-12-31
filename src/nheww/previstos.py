"""What the casa expects: the previstos that its fixos give, month by month.

A fixo gives one previsto in each month from its first to its last. This module only reads, and works
them out for any month, past or to come, without a row for each: `of_month` is what a month expects,
with what became of each, and `waiting` everything that is not settled up to a day. None of it is in
any total of what was spent or received (money.py): it has not happened. What waits is in what a month
to come has committed, and in what this one still expects (ahead.py).

What is done to one is in confirming.py, and to a fixo in fixos.py.

- The day is the one that was said. A month without it has the previsto on its last day, as the
  parcelas do.
- The amount of one that varies is what the last one that was paid came to, as an estimate; before any
  was paid since somebody last said an amount, it is that one. Another day, name or categoria changes nothing in it.
- One is late from the day after its own, for as long as nobody says what became of it: also once the
  month is over, and once the fixo ended after that month.
"""

from __future__ import annotations

import json
from collections.abc import Iterable, Iterator, Sequence
from dataclasses import dataclass, replace
from datetime import date, timedelta
from typing import Literal

from . import filing
from .db import Database
from .parcelas import day_of
from .text import MONTHS, fmt_cents, normalize

Status = Literal["waiting", "confirmed", "dismissed"]


def month_of(day: date) -> str:
    return f"{day:%Y-%m}"


def months_after(month: str, count: int) -> str:
    return month_of(day_of(month, 1, count + 1))


def _months(first: str, last: str) -> Iterator[str]:
    """From one to the other. Without a date for each: a fixo of ten years has 120 of them."""
    at, end = (int(month[:4]) * 12 + int(month[5:]) - 1 for month in (first, last))
    for number in range(at, end + 1):
        yield f"{number // 12:04}-{number % 12 + 1:02}"


@dataclass(frozen=True)
class Terms:
    """What a fixo is from a month on."""

    month: str
    name: str
    counterparty: str
    categories: tuple[str, ...]  # in their order
    category_ids: tuple[int, ...]
    day: int
    cents: int  # as it was said: of one that varies, `about` knows better
    varies: bool
    said_in: str = ""  # the month from which that amount was said


@dataclass(frozen=True)
class Fixo:
    id: int
    kind: Literal["expense", "income"]
    first: str
    last: str | None
    terms: tuple[Terms, ...]  # the first month first

    def in_month(self, month: str) -> Terms:
        """The first terms stand for the months before them too."""
        return next((one for one in reversed(self.terms) if one.month <= month), self.terms[0])

    def gives(self, month: str) -> bool:
        return self.first <= month and (self.last is None or month <= self.last)


@dataclass(frozen=True)
class Previsto:
    fixo: int
    month: str
    kind: Literal["expense", "income"]
    name: str
    counterparty: str
    categories: tuple[str, ...]
    category_ids: tuple[int, ...]
    day: date
    cents: int  # what it came to, once it is confirmed
    estimate: bool  # nobody knows the amount before it is paid
    status: Status
    by: str | None  # who settled it
    by_id: int | None
    transaction_id: int | None  # its lançamento, while that counts
    place: int | None  # of the line where it waits in the conversa
    shown: bool
    notified: bool
    varies: bool = False  # also once it is confirmed

    @property
    def key(self) -> tuple[int, str]:
        return self.fixo, self.month

    def late(self, today: date) -> bool:
        return self.status == "waiting" and self.day < today


def fixos(db: Database, which: int | None = None) -> list[Fixo]:
    """All of them, the ones that ended too, by the day of the month."""
    terms: dict[int, list[Terms]] = {}
    for row in db.rows(
        f"SELECT t.*, p.name AS counterparty, {filing.of_terms()} FROM fixo_terms t"
        " JOIN counterparties p ON p.id = t.counterparty_id"
        " WHERE ?1 IS NULL OR t.fixo_id = ?1 ORDER BY t.month",
        which,
    ):
        terms.setdefault(row["fixo_id"], []).append(
            Terms(
                row["month"],
                row["name"],
                row["counterparty"],
                tuple(row["categories"]),
                tuple(row["category_ids"]),
                row["day"],
                row["amount_cents"],
                bool(row["varies"]),
                row["said_in"] or row["month"],
            )
        )
    found = [
        Fixo(row["id"], row["kind"], row["first"], row["last"], tuple(terms[row["id"]]))
        for row in db.rows("SELECT * FROM fixos WHERE ?1 IS NULL OR id = ?1", which)
        if row["id"] in terms  # not while it is being created
    ]
    return sorted(found, key=lambda one: (one.terms[-1].day, one.id))


def of_month(db: Database, month: str, which: int | None = None) -> list[Previsto]:
    """What a month expects or expected, by day."""
    return _worked_out(db, [(fixo, month) for fixo in fixos(db, which)])


def one(db: Database, fixo: int, month: str) -> Previsto | None:
    return next(iter(of_month(db, month, fixo)), None)


def waiting(db: Database, until: date, since: date | None = None) -> list[Previsto]:
    """What is not settled, of every month so far (or only from a day on) and up to a day, by day."""
    end, begin = month_of(until), month_of(since) if since else ""
    # Of ten years of fixos nearly all is settled, and this is asked at every turn: those are passed over.
    settled = {
        (row["fixo_id"], row["month"])
        for row in db.rows(
            "SELECT p.fixo_id, p.month FROM previstos p LEFT JOIN transactions t"
            " ON t.id = p.transaction_id"
            " WHERE p.month BETWEEN ?1 AND ?2 AND (p.dismissed OR t.status = 'confirmed')",
            begin,
            end,
        )
    }
    found = _worked_out(
        db,
        [
            (fixo, month)
            for fixo in fixos(db)
            for month in _months(max(fixo.first, begin), min(end, fixo.last or end))
            if (fixo.id, month) not in settled
        ],
    )
    return [one for one in found if (since is None or since <= one.day) and one.day <= until]


def of_transactions(db: Database, numbers: Iterable[int]) -> list[Previsto]:
    """The previstos that these lançamentos settled."""
    wanted = set(numbers)
    rows = db.rows("SELECT fixo_id, month, transaction_id FROM previstos ORDER BY month, fixo_id")
    keys = [(row["fixo_id"], row["month"]) for row in rows if row["transaction_id"] in wanted]
    return [found for key in keys if (found := one(db, *key))]


def _worked_out(db: Database, of: Sequence[tuple[Fixo, str]]) -> list[Previsto]:
    rows = {
        (row["fixo_id"], row["month"]): row
        for row in db.rows(
            "SELECT p.*, u.name AS person, t.amount_cents, t.status FROM json_each(?1) wanted"
            " JOIN previstos p ON p.fixo_id = wanted.value ->> 0 AND p.month = wanted.value ->> 1"
            " LEFT JOIN users u ON u.id = p.settled_by"
            " LEFT JOIN transactions t ON t.id = p.transaction_id",
            json.dumps([(fixo.id, month) for fixo, month in of]),
        )
    }
    found = []
    for fixo, month in of:
        row = rows.get((fixo.id, month))
        counts = row is not None and row["status"] == "confirmed"
        # What was settled stays so, also when the fixo was ended from that month on.
        if not fixo.gives(month) and not counts:
            continue
        terms = fixo.in_month(month)
        cents = terms.cents
        if terms.varies:
            cents = _last_paid(db, fixo.id, terms.said_in, months_after(month, -1)) or cents
        status: Status = "waiting"
        if counts:
            status, cents = "confirmed", row["amount_cents"]
        elif row is not None and row["dismissed"]:
            status = "dismissed"
        settled = row is not None and status != "waiting"
        found.append(
            Previsto(
                fixo=fixo.id,
                month=month,
                kind=fixo.kind,
                name=terms.name,
                counterparty=terms.counterparty,
                categories=terms.categories,
                category_ids=terms.category_ids,
                day=day_of(month, terms.day, 1),
                cents=cents,
                estimate=terms.varies and status != "confirmed",
                status=status,
                by=row["person"] if settled else None,
                by_id=row["settled_by"] if settled else None,
                transaction_id=row["transaction_id"] if counts else None,
                place=row["message_id"] if row is not None else None,
                shown=row is not None and bool(row["shown"]),
                notified=row is not None and bool(row["notified"]),
                varies=terms.varies,
            )
        )
    return sorted(found, key=lambda one: (one.day, one.fixo))


def about(db: Database, fixo: Fixo, month: str) -> Terms:
    """What it is in a month, for whoever is about to change it: of one that varies, with what the last
    one came to."""
    terms = fixo.in_month(month)
    if not terms.varies:
        return terms
    return replace(terms, cents=_last_paid(db, fixo.id, terms.said_in, month) or terms.cents)


def _last_paid(db: Database, fixo: int, since: str, until: str) -> int | None:
    return db.value(
        "SELECT t.amount_cents FROM previstos p JOIN transactions t ON t.id = p.transaction_id"
        " WHERE p.fixo_id = ?1 AND p.month >= ?2 AND p.month <= ?3 AND t.status = 'confirmed'"
        " ORDER BY p.month DESC LIMIT 1",
        fixo,
        since,
        until,
    )


def amount_said(one: Previsto) -> str:
    return f"{'cerca de ' if one.estimate else ''}R$ {fmt_cents(one.cents)}"


def sentence(one: Previsto) -> str:
    """What its line says, wherever only text can be: "Aluguel, R$ 2.400,00, previsto para 05/12"."""
    if one.status == "dismissed":
        return f"{one.name}, previsto para {one.day:%d/%m}: não teve em {MONTHS[one.day.month - 1]}"
    return f"{one.name}, {amount_said(one)}, previsto para {one.day:%d/%m}"


@dataclass(frozen=True)
class Told:
    """A fixo as the model is told of it."""

    fixo: Fixo
    month: str  # this one
    terms: Terms  # as it is this month, or in its first
    waiting: tuple[tuple[Previsto, bool], ...]  # and is it late?


SOON = timedelta(days=15)


def told(db: Database, today: date) -> list[Told]:
    """The fixos that go on, or that still expect something, with what waits up to two weeks from
    now."""
    month, expected = month_of(today), waiting(db, today + SOON)
    found = []
    for fixo in fixos(db):
        mine = tuple((one, one.late(today)) for one in expected if one.fixo == fixo.id)
        if mine or fixo.last is None or fixo.last >= max(month, fixo.first):
            found.append(Told(fixo, month, about(db, fixo, max(month, fixo.first)), mine))
    return found


# --- a fixo in words ------------------------------------------------------------------------------


def month_said(month: str) -> str:
    return f"{MONTHS[int(month[5:]) - 1]} de {month[:4]}"


def fixo_said(kind: str, terms: Terms, month: str) -> str:
    """ "R$ 2.400,00 todo dia 5 para Imobiliária Sol, em Casa, a partir de janeiro de 2027". Whom it is paid to
    is left out when that is what the fixo is called."""
    about = "cerca de " if terms.varies else ""
    party = f" {'de' if kind == 'income' else 'para'} {terms.counterparty}"
    if normalize(terms.counterparty) == normalize(terms.name):
        party = ""
    where = f", em {filing.said(terms.categories)}" if terms.categories else ""
    return (
        f"{about}R$ {fmt_cents(terms.cents)} todo dia {terms.day}{party}{where},"
        f" a partir de {month_said(month)}"
    )


OFFERED = {
    "create": "Criar o fixo {name}? {said}.",
    "change": "Mudar o fixo {name}? Fica assim: {said}.",
    "end": "Encerrar o fixo {name}? Não conto mais com ele a partir de {month}.",
}


def offer_said(what: str, kind: str, terms: Terms, month: str) -> str:
    said = fixo_said(kind, terms, month)
    if what == "create":
        said = said[0].upper() + said[1:]
    return OFFERED[what].format(name=terms.name, said=said, month=month_said(month))
