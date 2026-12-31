"""What is different about a file that is the fatura of a cartão, once its lines are read (reading.py) or were an OFX: which way its amounts go, with
which card each purchase was made, what it closed with, and on which days. Facts go in and an `Extrato` comes out: no database, no model.

**The signs** are those of extrato.py: what is owed is below zero. A file has them one way or the other, and seldom says which (`turned`).

**What it was owed before** is what the sum is checked with, and faturas say it in several ways, or not at all: the total of the one before, with its payment
among the lines or only in the summary, or what was left after that. `balances` takes the one that makes the sum right. The total that an OFX gives is not always one: when nothing makes it right, it is not known.
"""

from __future__ import annotations

from collections.abc import Collection, Iterable, Sequence
from dataclasses import replace
from datetime import date, timedelta
from itertools import chain, combinations
from typing import Protocol

from . import cardwords, printed
from .extrato import Extrato, Movimento
from .parcelas import begun, day_of

PAID_WITH = 4  # payments of which some may be of the fatura before


class _Signed(Protocol):
    @property
    def cents(self) -> int: ...
    @property
    def text(self) -> str: ...


def turned(those: Collection[_Signed]) -> bool:
    """Is a purchase above zero there? The payments and the estornos say so; without one, what most of it is."""
    known = [
        one.cents for one in those if cardwords.pays(one.text) or cardwords.gives_back(one.text)
    ]
    if known:
        return sum(1 if cents < 0 else -1 for cents in known) > 0
    return sum(1 if one.cents > 0 else -1 for one in those) > 0


def balances(
    openings: Sequence[int], closings: Sequence[int], movimentos: Sequence[Movimento]
) -> tuple[int | None, int | None]:
    """What was owed before, and the total: the two that make the sum right, or the ones that the file says first."""
    total = sum(one.cents for one in movimentos)
    paid = [one.cents for one in movimentos if cardwords.pays(one.text)]
    can = dict.fromkeys(
        [
            *openings,
            *(before - sum(paid) for before in openings),  # it says what was left of it
            -sum(paid),
            0,
            *(-sum(some) for some in _some(paid)),
        ]
    )
    for closing in closings:
        for before in can:
            if closing - before == total:
                return before, closing
    return next(iter(openings), -sum(paid)), next(iter(closings), None)


def _some(paid: Sequence[int]) -> Iterable[tuple[int, ...]]:
    few = paid[:PAID_WITH]
    return chain.from_iterable(combinations(few, n) for n in range(1, len(few)))


def with_cards(
    movimentos: Sequence[Movimento], lines: dict[int, str], closes: date | None = None
) -> tuple[Movimento, ...]:
    """Each with its card and its parcela. The card stands in one of its own lines, or in the last heading above them. `closes`: about when the fatura
    does, if it says so."""
    found = []
    years = {(day.day, day.month): day.year for text in lines.values() for day in printed.days(text) if day.year}  # fmt: skip
    named = {
        number: digits for number, text in lines.items() if (digits := cardwords.digits_in(text))
    }
    headings = [number for number in sorted(named) if cardwords.is_heading(lines[number])]
    taken = {number for one in movimentos for number in one.lines}
    for one in movimentos:
        # "PGTO DEBITO CONTA •••2345" names the conta that paid, and no card.
        own = (
            None
            if cardwords.pays(one.text)
            else next((named[number] for number in one.lines if number in named), None)
        )
        above = [n for n in headings if n not in taken and one.lines and n < one.lines[0]]
        printed_days = [
            (day.day, day.month)
            for number in one.lines
            for day in printed.days(lines.get(number, ""))[:1]
        ]
        found.append(
            replace(
                one,
                digits=own or (named[above[-1]] if above else None),
                parcela=cardwords.parcela(one.text, printed_days or [(one.day.day, one.day.month)])
                or _old(one, closes),
            )
        )
    if not lines:  # an OFX has whole days
        return tuple(found)
    closes = closes or max((one.day for one in found if one.parcela is None), default=None)
    return tuple(
        one
        if one.parcela is None or closes is None or (one.day.day, one.day.month) in years
        else replace(one, day=_bought(one.day, one.parcela[0], closes))
        for one in found
    )


def _old(one: Movimento, closes: date | None) -> tuple[int, int] | None:
    """The "04/06" of a purchase of the 4th of June may be its day or its fourth parcela. On a fatura that closes months later it is the parcela."""
    found = cardwords.parcela(one.text)
    if found is None or closes is None or closes - one.day < timedelta(days=45):
        return None
    month, day = begun(one.day, 1)
    return found if abs(day_of(month, day, found[0]) - closes) < timedelta(days=45) else None


def _bought(day: date, number: int, closes: date) -> date:
    """The day of a parcela that is printed without its year. Most banks print the one of the purchase, so many months before; some that of the parcela itself."""
    if number == 1:
        return day
    cycle = timedelta(days=35)

    def far(on: date) -> timedelta:
        """Outside the days before the closing."""
        return max(on - closes - timedelta(days=5), closes - cycle - on, timedelta(0))

    year = int(begun(closes, number)[0][:4])
    ways = [(far(day), 1, day)]
    for one in (year - 1, year, year + 1):
        month = f"{one}-{day.month:02d}"
        ways.append((far(day_of(month, day.day, number)), 0, day_of(month, day.day, 1)))
    return min(ways)[2]


def every_card(lines: Iterable[str]) -> list[str]:
    """The last digits of all the cards that a file names, in their order."""
    return list(dict.fromkeys(digits for line in lines if (digits := cardwords.digits_in(line))))


def period(movimentos: Sequence[Movimento]) -> tuple[date, date]:
    """The days it is of: a parcela may have the day of a purchase of months ago."""
    days = [one.day for one in movimentos if one.parcela is None] or [one.day for one in movimentos]
    return min(days), max(days)


def of_ofx(one: Extrato) -> Extrato:
    """An OFX has the words of each movimento and one balance, which some banks write with another sign, and some of another day. Without what makes the sum right, whoever knows
    the fatura before may (Conferencias.opening_of)."""
    movimentos = one.movimentos
    if turned(movimentos):
        movimentos = tuple(replace(each, cents=-each.cents) for each in movimentos)
    movimentos = with_cards(movimentos, {}, one.last)
    said = [one.closing, -one.closing] if one.closing is not None else []
    before = [one.opening] if one.opening is not None else []
    opening, closing = balances(before, said, movimentos)
    if closing is None or closing - (opening or 0) != sum(each.cents for each in movimentos):
        opening, closing = None, next(iter(said), None)
    first, last = period(movimentos)
    if all(each.parcela is not None for each in movimentos if each.cents < 0):
        last = max(last, one.last)  # their days are of months before
    return replace(
        one, movimentos=movimentos, opening=opening, closing=closing, first=first, last=last
    )
