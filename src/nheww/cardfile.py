"""What is different about a file that is the fatura of a cartão, once its lines are read (reading.py) or were an OFX: which way its amounts go, with
which card each purchase was made, what it closed with, and on which days. Facts go in and an `Extrato` comes out: no database, no model.

**The signs** are those of extrato.py: what is owed is below zero. A file has them one way or the other, and seldom says which (`turned`).

**What it was owed before** is what the sum is checked with, and faturas say it in several ways, or not at all: the total of the one before, with its payment
among the lines or only in the summary, or what was left after that. `balances` takes the one that makes the sum right. The total that an OFX gives is not always one: when nothing makes it right, it is not known.
"""

from __future__ import annotations

from collections.abc import Collection, Iterable, Sequence
from dataclasses import replace
from datetime import date
from itertools import chain, combinations
from typing import Protocol

from . import cardwords, printed
from .extrato import Extrato, Movimento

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


def with_cards(movimentos: Iterable[Movimento], lines: dict[int, str]) -> tuple[Movimento, ...]:
    """Each with its card and its parcela. The card stands in one of its own lines, or in the last heading above them."""
    found = []
    named = {
        number: digits for number, text in lines.items() if (digits := cardwords.digits_in(text))
    }
    headings = [number for number in sorted(named) if cardwords.is_heading(lines[number])]
    taken = {number for one in movimentos for number in one.lines}
    for one in movimentos:
        own = next((named[number] for number in one.lines if number in named), None)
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
                parcela=cardwords.parcela(one.text, printed_days or [(one.day.day, one.day.month)]),
            )
        )
    return tuple(found)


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
    movimentos = with_cards(movimentos, {})
    said = [one.closing, -one.closing] if one.closing is not None else []
    before = [one.opening] if one.opening is not None else []
    opening, closing = balances(before, said, movimentos)
    if closing is None or closing - (opening or 0) != sum(each.cents for each in movimentos):
        opening, closing = None, next(iter(said), None)
    first, last = period(movimentos)
    return replace(
        one, movimentos=movimentos, opening=opening, closing=closing, first=first, last=last
    )
