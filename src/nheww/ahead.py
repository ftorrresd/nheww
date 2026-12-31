"""What the coming months already hold, and what this one still expects: the figures of money.py, which
are of lançamentos, together with the previstos that wait (previstos.py).

The Painel and nheww's answers (the tool `get_figures`) both ask here, so they cannot disagree.

- A period that has not begun shows what is expected in, what is **committed** and what is **free**.
  Committed is what is recorded for it (parcelas and whatever else has a day in it, less the estornos)
  and the previstos that wait. Free is what is expected in, less what is committed.
- A month that runs shows what happened, as money.py says, and apart from it what it `still` expects
  until its end, with what is then left. What is late from the months before is expected in this one, and
  no longer in its own.
- A longer period that runs, such as the year, says apart what the months after this one hold (`coming`).

Nothing is counted twice, because each amount is in one place at a time. A previsto that was confirmed
no longer waits, and its lançamento counts in the month it happened, which may be another one. A
fatura is never asked for here: its purchases count by themselves, each on its own day, and paying it is
a transfer. A cota is a limit, and commits nothing.

`Outlook.left` is the only place that says what is free: what the casa puts into a meta (#29) comes out
of it there, and in `Still.left`.
"""

from __future__ import annotations

from collections.abc import Iterable, Sequence
from dataclasses import dataclass, replace
from datetime import date, timedelta
from typing import Any

from . import metas, previstos
from .money import MONTHS_AHEAD, Figures, Listed, Money, NoSuchFigure, Part, Period
from .previstos import Previsto, month_of, months_after
from .store import Store
from .text import normalize

# The columns of coming months that there are because of the fixos alone, which may go on forever.
FIXOS_AHEAD = 3

# What a month that runs still expects, as a figure to look behind.
STILL = {"still-income": "income", "still-spending": "spending", "still-left": "left"}


@dataclass(frozen=True)
class Sum:
    """In cents. `estimate`: an amount that nobody knows yet is in it."""

    cents: int = 0
    estimate: bool = False

    def __add__(self, other: Sum) -> Sum:
        return Sum(self.cents + other.cents, self.estimate or other.estimate)

    def __sub__(self, other: Sum) -> Sum:
        return Sum(self.cents - other.cents, self.estimate or other.estimate)


@dataclass(frozen=True)
class Still:
    """What a month that runs expects from now until its end."""

    income: Sum
    spending: Sum
    left: Sum  # at its end, with what happened
    previstos: Sequence[Previsto]


@dataclass(frozen=True)
class Outlook:
    """A period as it is shown. In one that has not begun, `income` is what is expected in, `spending`
    what is committed and `left` what is free; in any other they are what happened."""

    recorded: Figures  # of the lançamentos alone
    income: Sum
    spending: Sum
    categories: list[Part]  # they add up to `spending`, or to more when there are `several`
    several: bool  # is something of them in more than one?
    previstos: Sequence[Previsto]  # the ones in `income` and `spending`
    still: Still | None  # None: this is not the month that runs, or it expects nothing more
    coming: Sum  # what the months after this one have committed, in none of the others
    saved: int = 0  # cents that went into metas, less what came out of them

    @property
    def left(self) -> Sum:
        return self.income - self.spending - Sum(self.saved)


@dataclass(frozen=True)
class Column:
    """A month beside the others. `spending` is as in Outlook, and `still` is only of this month."""

    period: Period
    spending: Sum
    still: Sum


@dataclass(frozen=True)
class InMonth:
    """What a month comes to, as in Outlook."""

    period: Period
    income: Sum
    spending: Sum
    saved: int = 0

    @property
    def left(self) -> Sum:
        return self.income - self.spending - Sum(self.saved)


class Ahead:
    def __init__(self, store: Store) -> None:
        self._db = store.db
        self._money = Money(store)
        self._columns: tuple[tuple[Any, ...], list[Column]] = ((), [])

    def of(self, period: Period, today: date | None = None, **only: Any) -> Outlook:
        """`today` and `only` as in Money.figures. A previsto has a categoria, and neither a person nor
        a payment method: nobody knows yet who will pay it, or how."""
        today = today or self._db.today()
        recorded = self._money.figures(period, today, **only)
        income, spending = Sum(recorded.income), Sum(recorded.spending)
        state, found = period.state(today), self._waiting(period, today, only)
        if state == "coming":
            return Outlook(
                recorded=recorded,
                income=income + _sum(found, "income"),
                spending=spending + _sum(found, "expense"),
                categories=_with(recorded.categories, found),
                several=recorded.several
                or any(one.kind == "expense" and len(one.categories) > 1 for one in found),
                previstos=found,
                still=None,
                coming=Sum(),
            )
        still, saved = None, self._saved(period.first, period.last, only)
        if found and period.kind == "month":
            more, less = _sum(found, "income"), _sum(found, "expense")
            still = Still(more, less, income - spending - Sum(saved) + more - less, found)
        after = found if state == "running" and period.kind != "month" else []
        return Outlook(
            recorded=recorded,
            income=income,
            spending=spending,
            categories=recorded.categories,
            several=recorded.several,
            previstos=[],
            still=still,
            coming=Sum(recorded.coming) + _sum(after, "expense"),
            saved=saved,
        )

    def _saved(self, first: date, last: date, only: dict[str, Any]) -> int:
        """What was put into metas has a person, and neither a categoria nor a payment method."""
        if only.keys() & {"categories", "method"}:
            return 0
        person = only.get("person")
        return metas.net(self._db, first, last, int(person) if person is not None else None)

    def _waiting(self, period: Period, today: date, only: dict[str, Any]) -> list[Previsto]:
        """The previstos that count in a period: of one that has not begun, all it expects; of this month,
        what is late too; of a longer one that runs, those of the months after this one."""
        state = period.state(today)
        if state == "over" or only.keys() & {"person", "method"}:
            return []
        since: date | None = period.first
        if state == "running":
            after = self._db.month_end(today) + timedelta(days=1)
            since = None if period.kind == "month" else after
        found = previstos.waiting(self._db, period.last, since)
        if "categories" in only:
            found = [
                one for one in found if one.kind == "expense" and _has(one, only["categories"])
            ]
        return found

    def columns(self) -> list[Column]:
        """The months of Money.all_months, and up to FIXOS_AHEAD more in which something is expected.
        Kept until the next change, as those are."""
        today = self._db.today()
        state = (self._db.ledger, self._db.value("PRAGMA data_version"), today)
        if self._columns[0] != state:
            self._columns = (state, self._read_columns(today))
        return self._columns[1]

    def _read_columns(self, today: date) -> list[Column]:
        months, this = self._money.all_months(), month_of(today)
        last = months[-1].period
        reach = Period.parse(max(months_after(this, FIXOS_AHEAD), last.text))
        by_month: dict[str, list[Previsto]] = {}
        for one in previstos.waiting(self._db, reach.last):
            if one.kind == "expense":
                by_month.setdefault(max(one.month, this), []).append(one)
        if by_month and (furthest := Period.parse(max(by_month))).last > last.last:
            months = [*months, *self._money.months(last.later.first, furthest.first)]
        columns = []
        for month in months:
            spent, expected = Sum(month.spending), _sum(by_month.get(month.period.text, ()))
            running = month.period.text == this
            columns.append(
                Column(
                    month.period,
                    spent if running else spent + expected,
                    expected if running else Sum(),
                )
            )
        return columns

    def by_month(self, first: date, last: date, today: date, **only: Any) -> list[InMonth]:
        """Each month of some, for nheww: those that have not begun only when there is something in them,
        and no further than a year from now, because a fixo has no end."""
        month = Period.month(first)
        furthest = Period.parse(months_after(month_of(today), MONTHS_AHEAD))
        found = []
        if month.state(today) != "coming":
            begun = self._money.months(first, min(last, self._db.month_end(today)), **only)
            found = [
                InMonth(
                    one.period,
                    Sum(one.income),
                    Sum(one.spending),
                    self._saved(max(first, one.period.first), min(last, one.period.last), only),
                )
                for one in begun
            ]
            month = begun[-1].period.later
        while month.first <= min(last, furthest.last):
            seen = self.of(month, today, **only)
            if seen.recorded.entries or seen.previstos:
                found.append(InMonth(month, seen.income, seen.spending))
            month = month.later
        return found

    def behind(self, period: Period, of: str, size: int) -> Listed:
        """What a figure is made of: Money.behind, with the previstos that are in it. Of this month also
        the ones in STILL. What is left has what was put into metas too, and "saved" is that alone.
        Raises NoSuchFigure."""
        today = self._db.today()
        savings: list[metas.Saving] = []
        if of in ("left", "still-left", "saved"):
            savings = metas.between(self._db, period.first, period.last)
        saved = sum(one.signed for one in savings)
        if of == "saved":
            return Listed(None, saved, 0, [], savings=savings)
        state, waiting = period.state(today), self._waiting(period, today, {})
        if of in STILL:
            if state != "running" or period.kind != "month":
                raise NoSuchFigure(of)
            found = _of(waiting, STILL[of])
            if of != "still-left":
                return Listed(None, _signed(found, STILL[of]), 0, [], found)
            listed = self._money.behind(period, "left", size)
        else:
            listed = self._money.behind(period, of, size)
            found = []
            if state == "coming" or (of == "coming" and period.kind != "month"):
                found = _of(waiting, "spending" if of == "coming" else of)
        amount = listed.amount - saved + _signed(found, STILL.get(of, of))
        return replace(listed, amount=amount, previstos=found, savings=savings)


def _sum(found: Iterable[Previsto], kind: str | None = None) -> Sum:
    which = [one for one in found if kind in (None, one.kind)]
    return Sum(sum(one.cents for one in which), any(one.estimate for one in which))


def _of(found: Sequence[Previsto], of: str) -> list[Previsto]:
    """The ones in a figure."""
    if of == "left":
        return list(found)
    if of == "income":
        return [one for one in found if one.kind == "income"]
    by, _, key = of.partition(":")
    category = int(key) if key.isdecimal() else None
    if by not in ("spending", "category"):  # a person or a method has none
        return []
    return [one for one in found if one.kind == "expense" and (not key or _has(one, [category]))]


def _has(one: Previsto, categories: Iterable[int | None]) -> bool:
    """All of these; None: it has none."""
    return all(each in (one.category_ids or (None,)) for each in categories)


def _signed(found: Sequence[Previsto], of: str) -> int:
    """What they add to a figure."""
    if of == "left":
        return (_sum(found, "income") - _sum(found, "expense")).cents
    return _sum(found).cents


def _with(parts: Sequence[Part], found: Sequence[Previsto]) -> list[Part]:
    """The spending by categoria, with what is expected of each, the largest first."""
    all_of_them = {part.key: part for part in parts}
    for one in found:
        if one.kind == "expense":
            of: Iterable[tuple[int | None, str | None]] = zip(
                one.category_ids, one.categories, strict=True
            )
            for key, name in list(of) or [(None, None)]:
                part = all_of_them.get(key) or Part("category", key, name, 0, 0)
                all_of_them[key] = replace(
                    part,
                    spending=part.spending + one.cents,
                    previstos=part.previstos + 1,
                    estimate=part.estimate or one.estimate,
                )
    return sorted(
        all_of_them.values(), key=lambda part: (-part.spending, normalize(part.name or ""))
    )
