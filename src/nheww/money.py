"""What came in, what went out and what is left: the one calculation of the casa's money.

The Painel, the line at the top of the conversa and nheww's answers (the tool `get_figures`) all ask
here, so they cannot disagree. What a lançamento counts for is decided in db.py (COUNTS, SPENT,
RECEIVED), which the queries the model writes use as well. A new kind of lançamento changes those
three lines, and every figure follows.

An estorno is spending taken back, so what was spent in a period, on a categoria, by a person or with a
method can be less than nothing. The figures give it as it is, and whoever shows them says it in words.

A lançamento may have several categorias, and its whole amount counts in each. So the categorias are added up apart, and
everything else (the totals, the people, the methods) is added up without them, each lançamento once.

Amounts are whole cents from the table to the text that is shown. A period is made of days, and
the day of a lançamento is already the casa's: only what day it is today needs the time zone.

A parcela belongs to its month, whichever the day: it counts from the first of that month. What is
on a day of a later month is known, and not spent yet. A period that has not begun shows it, as what
is already committed. One that has begun and goes on after this month, such as the year, leaves it out
of its figures and says apart how much is `coming`.

All of this is of lançamentos. What the casa expects besides them is added in ahead.py, which is what
the Painel and `get_figures` ask for the figures of a period.
"""

from __future__ import annotations

import json
import re
from collections import defaultdict
from collections.abc import Callable, Collection, Mapping, Sequence
from dataclasses import dataclass
from datetime import date, timedelta
from typing import Any, Literal

from . import filing
from .db import COUNTS, RECEIVED, SPENT
from .metas import Saving
from .previstos import Previsto
from .store import Store
from .text import METHOD_NAMES, normalize

FIRST_YEAR, LAST_YEAR = 1900, 2199
# The columns of the Painel. More than that is a year typed wrong.
MONTHS_BACK, MONTHS_AHEAD, FEWEST_MONTHS = 119, 12, 12

_COUNTED = f"""
    SELECT id, occurred_on, user_id AS person, method,
           {SPENT.format(amount="amount_cents")} AS spent,
           {RECEIVED.format(amount="amount_cents")} AS received
    FROM transactions
    WHERE status = 'confirmed' AND {COUNTS} AND occurred_on BETWEEN ?1 AND ?2"""

By = Literal["category", "person", "method"]


class NoSuchFigure(LookupError):
    """There is no figure of that name, or no longer."""


@dataclass(frozen=True)
class Period:
    """Some days in a row, both ends included. Its `text` is how it is asked for:
    "2026-03", "2026", "week:2026-03-08", "2026-03-07..2026-03-15", "2026-03-15"."""

    kind: Literal["month", "week", "year", "dates"]
    first: date
    last: date

    @classmethod
    def month(cls, day: date) -> Period:
        first = day.replace(day=1)
        return cls("month", first, _months_on(first, 1) - timedelta(days=1))

    @classmethod
    def week(cls, day: date) -> Period:
        """From Sunday to Saturday, as calendars in Brazil have it."""
        first = day - timedelta(days=day.isoweekday() % 7)
        return cls("week", first, first + timedelta(days=6))

    @classmethod
    def year(cls, day: date) -> Period:
        return cls("year", date(day.year, 1, 1), date(day.year, 12, 31))

    @classmethod
    def parse(cls, text: str) -> Period:
        """Raises ValueError for what is no period."""
        day = r"\d{4}-\d{2}-\d{2}"
        if not re.fullmatch(rf"\d{{4}}(-\d{{2}})?|week:{day}|{day}(\.\.{day})?", text, re.ASCII):
            raise ValueError(f"not a period: {text!r}")
        if text.startswith("week:"):
            period = cls.week(date.fromisoformat(text.removeprefix("week:")))
        elif len(text) == len("2026"):
            period = cls.year(date(int(text), 1, 1))
        elif len(text) == len("2026-03"):
            period = cls.month(date.fromisoformat(f"{text}-01"))
        else:
            first, _, last = text.partition("..")
            period = cls("dates", date.fromisoformat(first), date.fromisoformat(last or first))
        if period.last < period.first:
            raise ValueError("the first day comes after the last")
        if not FIRST_YEAR <= period.first.year <= period.last.year <= LAST_YEAR:
            raise ValueError("no such year")
        return period

    @property
    def text(self) -> str:
        if self.kind == "month":
            return f"{self.first:%Y-%m}"
        if self.kind == "year":
            return f"{self.first:%Y}"
        if self.kind == "week":
            return f"week:{self.first}"
        return f"{self.first}..{self.last}" if self.first != self.last else f"{self.first}"

    @property
    def earlier(self) -> Period:
        """The one right before it, of the same kind or as long."""
        before = self.first - timedelta(days=1)
        if self.kind == "dates":
            return Period("dates", before - (self.last - self.first), before)
        return getattr(Period, self.kind)(before)

    @property
    def later(self) -> Period:
        after = self.last + timedelta(days=1)
        if self.kind == "dates":
            return Period("dates", after, after + (self.last - self.first))
        return getattr(Period, self.kind)(after)

    def state(self, today: date) -> Literal["over", "running", "coming"]:
        if self.last < today:
            return "over"
        return "coming" if self.first > today else "running"

    def day_in(self, today: date) -> date:
        """Where to go from here to another kind of period: today, if it is in this one."""
        return today if self.first <= today <= self.last else self.first


@dataclass(frozen=True)
class Part:
    """What was spent in one categoria, by one person or with one payment method."""

    by: By
    key: int | str | None  # the id, or the method; None: it was not said
    name: str | None
    spending: int
    entries: int
    # In a period that has not begun: how many previstos are in it, and is one of them an estimate?
    previstos: int = 0
    estimate: bool = False


@dataclass(frozen=True)
class Filed:
    """What was spent on the lançamentos that have these categorias, all of them and no other. Each lançamento is in one
    of these only, so any of them can be added up."""

    categories: frozenset[int]  # none: it has none
    spending: int
    entries: int


@dataclass(frozen=True)
class Figures:
    """In cents. The people and the methods add up to `spending` each; the categorias do too, but for a lançamento
    that has several, which is in each of them. Largest first; the ones that got back more than was spent
    are below zero, and last."""

    income: int
    spending: int
    entries: int
    categories: list[Part]
    people: list[Part]
    methods: list[Part]
    several: bool  # is there a lançamento in more than one of `categories`?
    coming: int = 0  # spending of the months after this one, in none of the others

    @property
    def left(self) -> int:
        return self.income - self.spending


@dataclass(frozen=True)
class Month:
    period: Period
    income: int
    spending: int

    @property
    def left(self) -> int:
        return self.income - self.spending


@dataclass(frozen=True)
class Listed:
    """The lançamentos behind one figure, the latest first: `entries` may be only the first of
    them, `count` is how many there are and `amount` what all of them come to."""

    name: str | None  # of the categoria, the person or the method
    amount: int
    count: int
    entries: list[dict[str, Any]]
    previstos: Sequence[Previsto] = ()  # all that are in the amount, by day (ahead.py)
    savings: Sequence[
        Saving
    ] = ()  # likewise: what was put into metas or taken out, the latest first


@dataclass(frozen=True)
class Wanted:
    """What of the ledger is looked for, everything that is said here at once. `when`: "coming" is
    what is after this month, and None is any day. `person` is an id, or "none", and so is each of
    `categories`, of which a lançamento has all."""

    when: Period | Literal["coming"] | None = None
    words: str = ""  # each of them is in the description, the counterparty or the notes
    kind: str | None = None
    categories: Sequence[str] = ()
    person: str | None = None
    method: str | None = None


@dataclass(frozen=True)
class Totals:
    """In cents, and None when there is no lançamento of the sort. What is after this month is in the
    last three alone: known, and not spent yet."""

    spent: int | None
    received: int | None
    moved: int | None  # transfers, which are neither
    to_pay: int | None
    to_receive: int | None
    to_move: int | None


@dataclass(frozen=True)
class Found:
    """`entries` may be only the first of them; the others are of all there are."""

    totals: Totals
    count: int
    entries: list[dict[str, Any]]


class Money:
    def __init__(self, store: Store) -> None:
        self._store = store
        self._db = store.db
        self._all_months: tuple[tuple[Any, ...], list[Month]] = ((), [])

    def figures(self, period: Period, today: date | None = None, **only: Any) -> Figures:
        """`today`: as of another day than this one, which decides what is still coming. `only`: of one
        `person` or `method`, by its key, or of what has all of some `categories`, by theirs."""
        which, values = _only(only)
        last = self._counts_until(period, today or self._db.today())
        rows = self._db.rows(
            "SELECT person, method, sum(spent) AS spent, sum(received) AS received,"
            " count(*) AS entries, count(*) FILTER (WHERE spent <> 0) AS spendings"
            f" FROM ({_COUNTED}){which} GROUP BY 1, 2",
            period.first,
            last,
            *values,
        )
        by_category = self._db.rows(
            "SELECT x.category_id AS category, sum(spent) AS spent, count(*) AS spendings"
            f" FROM (SELECT * FROM ({_COUNTED}){which}) t"
            " LEFT JOIN transaction_categories x ON x.transaction_id = t.id"
            " WHERE spent <> 0 GROUP BY 1",
            period.first,
            last,
            *values,
        )

        def parts(by: By, rows: Sequence[Any]) -> list[Part]:
            sums: dict[Any, list[int]] = defaultdict(lambda: [0, 0])
            for row in rows:
                if row["spendings"]:
                    sums[row[by]][0] += row["spent"]
                    sums[row[by]][1] += row["spendings"]
            name = self._names(by)
            found = [Part(by, key, name(key), *both) for key, both in sums.items()]
            return sorted(found, key=lambda part: (-part.spending, normalize(part.name or "")))

        return Figures(
            income=sum(row["received"] for row in rows),
            spending=sum(row["spent"] for row in rows),
            entries=sum(row["entries"] for row in rows),
            categories=parts("category", by_category),
            people=parts("person", rows),
            methods=parts("method", rows),
            several=sum(row["spendings"] for row in by_category)
            > sum(row["spendings"] for row in rows),
            coming=self._db.value(
                f"SELECT COALESCE(sum(spent), 0) FROM ({_COUNTED}){which}",
                last + timedelta(days=1),
                period.last,
                *values,
            )
            if last < period.last
            else 0,
        )

    def filed(self, period: Period, today: date | None = None) -> list[Filed]:
        """The spending of a period by the categorias that each lançamento has together, for what is made of several
        categorias and has each lançamento once (cotas.py). `today`: as in `figures`."""
        rows = self._db.rows(
            f"SELECT {filing.listed()} AS filed, sum(spent) AS spent, count(*) AS entries"
            f" FROM ({_COUNTED}) t WHERE spent <> 0 GROUP BY 1",
            period.first,
            self._counts_until(period, today or self._db.today()),
        )
        return [
            Filed(
                frozenset(int(one) for one in (row["filed"] or "").split(",") if one),
                row["spent"],
                row["entries"],
            )
            for row in rows
        ]

    def _counts_until(self, period: Period, today: date) -> date:
        """The last day of a period that is in its figures."""
        if period.state(today) == "coming":
            return period.last
        return min(period.last, self._db.month_end(today))

    def _names(self, by: By) -> Callable[[Any], str | None]:
        if by == "method":
            return lambda key: METHOD_NAMES.get(key)
        table = {"category": "categories", "person": "users"}[by]
        return {
            row["id"]: row["name"] for row in self._db.rows(f"SELECT id, name FROM {table}")
        }.get

    def months(self, first: date, last: date, **only: Any) -> list[Month]:
        """Every month from the one of `first` to the one of `last`, whole, the empty ones too."""
        which, values = _only(only)
        end = Period.month(last)
        sums = {
            row["month"]: row
            for row in self._db.rows(
                "SELECT substr(occurred_on, 1, 7) AS month, sum(spent) AS spent,"
                f" sum(received) AS received FROM ({_COUNTED}){which} GROUP BY 1",
                first.replace(day=1),
                end.last,
                *values,
            )
        }
        months, month = [], Period.month(first)
        while month.first <= end.first:
            row = sums.get(month.text)
            months.append(
                Month(month, row["received"], row["spent"]) if row else Month(month, 0, 0)
            )
            month = month.later
        return months

    def all_months(self) -> list[Month]:
        """From the first lançamento to now, or to the last if some are of coming months: a year
        at the least, and within MONTHS_BACK and MONTHS_AHEAD.

        Every device asks for them after every change, so they are kept until the next one, by
        nheww or by another process (data_version)."""
        today = self._db.today()
        state = (self._db.ledger, self._db.value("PRAGMA data_version"), today)
        if self._all_months[0] != state:
            self._all_months = (state, self._read_all_months(today))
        return self._all_months[1]

    def _read_all_months(self, today: date) -> list[Month]:
        row = self._db.row(
            f"SELECT min(occurred_on) AS first, max(occurred_on) AS last FROM ({_COUNTED})",
            _months_on(today, -MONTHS_BACK),
            Period.month(_months_on(today, MONTHS_AHEAD)).last,
        )
        first = date.fromisoformat(str(row["first"])) if row["first"] else today
        last = date.fromisoformat(str(row["last"])) if row["last"] else today
        return self.months(min(first, _months_on(today, 1 - FEWEST_MONTHS)), max(last, today))

    def behind(
        self,
        period: Period,
        of: str,
        size: int,
        *,
        within: Collection[int] | None = None,
        without: Collection[int] | None = None,
    ) -> Listed:
        """The lançamentos a figure is made of. `of`: "income", "spending", "left", "coming", or a part:
        "category:3", "person:1", "method:pix", "category:none". `within`: only what has any of these
        categorias, each once; `without`: only what has none of them (cotas.py). Raises NoSuchFigure."""
        by, _, key = of.partition(":")
        name, only = None, {}
        if by in ("category", "person", "method") and key:
            its = self._key(by, key)
            only = {"categories": [its]} if by == "category" else {by: its}
            name = self._names(by)(its)
            if name is None and key not in ("none", "unknown"):
                raise NoSuchFigure(of)
        elif of not in ("income", "spending", "left", "coming"):
            raise NoSuchFigure(of)
        which, values = _only(only)
        amount = {"income": "received", "left": "received - spent"}.get(of, "spent")
        counted = f"({_COUNTED}){which} {'AND' if which else 'WHERE'} ({amount}) <> 0"
        for some, whether in ((within, ""), (without, "NOT ")):
            if some is not None:
                values = [*values, json.dumps(sorted(some))]
                any_of = f"category_id IN (SELECT value FROM json_each(?{len(values) + 2}))"
                counted += f" AND {whether}{filing.has_any(any_of, 'id')}"
        first, last = period.first, self._counts_until(period, self._db.today())
        if of == "coming":
            first, last = last + timedelta(days=1), period.last
        args = (first, last, *values)
        total = self._db.row(
            f"SELECT COALESCE(sum({amount}), 0) AS amount, count(*) AS n FROM {counted}", *args
        )
        ids = self._db.rows(
            f"SELECT id FROM {counted} ORDER BY occurred_on DESC, id DESC LIMIT ?{len(args) + 1}",
            *args,
            size,
        )
        entries = self._store.entries([row["id"] for row in ids])
        return Listed(name, total["amount"], total["n"], entries)

    def where(self, wanted: Wanted) -> tuple[str, list[Any]]:
        """Which lançamentos are what is wanted: a condition on `transactions t`, and its values. The first of these is the last day of
        this month, for whoever puts more into the query. Raises NoSuchFigure when there is no such categoria or person."""
        args: list[Any] = [self._db.month_end()]
        where = ["t.status = 'confirmed'"]

        def add(clause: str, value: Any) -> None:
            args.append(value)
            where.append(clause.format(n=len(args)))

        if isinstance(wanted.when, Period):
            add("t.occurred_on >= ?{n}", wanted.when.first)
            add("t.occurred_on <= ?{n}", wanted.when.last)
        elif wanted.when == "coming":
            where.append("t.occurred_on > ?1")

        def known(by: By, value: str) -> int | str | None:
            key = self._key(by, value)
            if key is not None and self._names(by)(key) is None:
                raise NoSuchFigure(f"{by}:{value}")
            return key

        for value in wanted.categories:
            if (key := known("category", value)) is None:
                where.append(filing.has_none())
            else:
                add(filing.has("category_id = ?{n}"), key)
        if wanted.person is not None:
            add("t.user_id IS ?{n}", known("person", wanted.person))
        if wanted.kind is not None:
            add("t.kind = ?{n}", wanted.kind)
        if wanted.method is not None:
            add("t.method = ?{n}", wanted.method)
        contas = self._db.rows("SELECT id, slug FROM contas")
        for word in normalize(wanted.words).split():
            clause = "instr(t.search, ?{n}) > 0"
            if ids := ", ".join(str(one["id"]) for one in contas if word in one["slug"]):
                clause = f"({clause} OR t.conta_id IN ({ids}) OR t.to_conta_id IN ({ids}))"
            add(clause, word)
        return " AND ".join(where), args

    def search(self, wanted: Wanted, size: int) -> Found:
        """The entries that are what is wanted: those that count by now, the latest first, and then
        those of the months to come, the nearest first. Raises NoSuchFigure as `where` does."""
        where, args = self.where(wanted)
        # Over the whole ledger the rows are read in their order. An index of all of them leads to one
        # at a time, eight times slower; those of a period or of a categoria are few.
        whole = wanted.when is None and not wanted.categories
        which = f"FROM transactions t{' NOT INDEXED' if whole else ''} WHERE {where}"
        amounts = {
            "spent": f"CASE WHEN {COUNTS} THEN {SPENT.format(amount='amount_cents')} ELSE 0 END",
            "received": f"CASE WHEN {COUNTS} THEN {RECEIVED.format(amount='amount_cents')} ELSE 0 END",
            "moved": "CASE kind WHEN 'transfer' THEN amount_cents ELSE 0 END",
        }
        sums = [
            f"sum({amount}) FILTER (WHERE occurred_on {when} ?1 AND ({amount}) <> 0)"
            for when in ("<=", ">")
            for amount in amounts.values()
        ]
        count, *total = self._db.row(f"SELECT count(*), {', '.join(sums)} {which}", *args)
        ids = [
            row["id"]
            for row in self._db.rows(
                f"SELECT t.id {which} ORDER BY t.occurred_on > ?1,"
                " CASE WHEN t.occurred_on > ?1 THEN t.occurred_on END,"
                f" t.occurred_on DESC, t.id DESC LIMIT ?{len(args) + 1}",
                *args,
                size,
            )
        ]
        entries = {entry["id"]: entry for entry in self._store.entries(ids)}
        return Found(Totals(*total), count, [entries[one] for one in ids])

    def may_be(self, pending: Mapping[str, Any], wanted: Wanted) -> bool:
        """Could a pending entry be one of those, once it is complete? What is not known of it yet
        does not say no."""
        draft = pending["draft"]
        either = [one["date"] for one in draft.get("days") or ()] or [draft["date"]]
        days = [date.fromisoformat(one) for one in either]
        if isinstance(wanted.when, Period) and not any(
            wanted.when.first <= day <= wanted.when.last for day in days
        ):
            return False
        if wanted.when == "coming" and max(days) <= self._db.month_end():
            return False
        parts = ("description", "counterparty", "account", "to_account")
        said = " ".join(normalize(draft.get(one) or "") for one in parts)
        if any(word not in said for word in normalize(wanted.words).split()):
            return False
        for value, known in (
            (wanted.kind, draft.get("kind")),
            (wanted.method, draft.get("method")),
            (self._called("person", wanted.person), draft.get("person") or pending["person"]),
        ):
            if value is not None and known and normalize(known) != normalize(value):
                return False
        has = {normalize(one) for one in draft.get("categories") or ()}
        its = {normalize(self._called("category", one) or "") for one in wanted.categories}
        return not has or its <= has

    def _called(self, by: By, key: str | None) -> str | None:
        """The name of what is wanted; "" for the ones without any."""
        return None if key is None else self._names(by)(self._key(by, key)) or ""

    @staticmethod
    def _key(by: str, key: str) -> int | str | None:
        if by == "method":
            return key
        if key == "none":
            return None
        if not re.fullmatch(r"\d{1,15}", key, re.ASCII):
            raise NoSuchFigure(f"{by}:{key}")
        return int(key)


def _only(only: Mapping[str, Any]) -> tuple[str, list[int | str | None]]:
    """-> a WHERE on what is counted, and its values, which come after the two of _COUNTED."""
    where, values = [], []
    for column, wanted in only.items():
        for one in wanted if column == "categories" else (wanted,):
            if column == "categories" and one is None:
                where.append(filing.has_none("id"))
                continue
            values.append(one)
            n = len(values) + 2
            where.append(
                filing.has(f"category_id = ?{n}", "id")
                if column == "categories"
                else f"{column} IS ?{n}"
            )
    return (f" WHERE {' AND '.join(where)}" if where else ""), values


def _months_on(day: date, months: int) -> date:
    """The first day of the month so many after (or before) the one of `day`."""
    year, month = divmod(day.year * 12 + day.month - 1 + months, 12)
    return date(year, month + 1, 1)
