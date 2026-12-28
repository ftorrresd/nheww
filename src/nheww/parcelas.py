"""How a purchase is divided into parcelas: how many cents each has, and on which day it counts.

The model passes on what was said (the whole amount or the one of each, how many, which one), and
the program divides. A purchase keeps the month it was made in and the day of that month, also when
a shorter month has no such day, so every parcela can be worked out from it at any time.
"""

from __future__ import annotations

from calendar import monthrange
from collections.abc import Collection
from dataclasses import dataclass
from datetime import date
from typing import Literal

MOST = 120

AmountIs = Literal["total", "each", "left"]


@dataclass(frozen=True)
class Parcela:
    number: int  # from 1: the 2 of "2 de 10"
    day: date
    cents: int


@dataclass(frozen=True)
class Plan:
    """The parcelas to record of a purchase of `count`: all of them, the last ones, or only one."""

    count: int
    month: str  # of the first parcela, recorded or not: "2026-08"
    day_of_month: int  # 1 to 31, whichever days the months have
    parcelas: tuple[Parcela, ...]

    @property
    def total(self) -> int:
        return sum(one.cents for one in self.parcelas)


def split(cents: int, count: int) -> list[int]:
    """Equal parts, the first of which takes the extra cents."""
    each, extra = divmod(cents, count)
    if each < 1:
        raise ValueError(f"the amount is too small for {count} installments")
    return [each + extra] + [each] * (count - 1)


def begun(day: date, number: int) -> tuple[str, int]:
    """The month and the day of the month of a purchase whose parcela `number` falls on a day."""
    months = day.year * 12 + day.month - 1 - (number - 1)
    return f"{months // 12:04d}-{months % 12 + 1:02d}", day.day


def day_of(month: str, day_of_month: int, number: int) -> date:
    """The day of a parcela. A month without such a day has it on its last one."""
    year, index = divmod(int(month[:4]) * 12 + int(month[5:]) - 1 + number - 1, 12)
    return date(year, index + 1, min(day_of_month, monthrange(year, index + 1)[1]))


def plan(
    cents: int,
    count: int,
    *,
    amount_is: AmountIs | None = None,
    which: int | None = None,
    left: int | None = None,
    day: date | None = None,
    bought_on: date | None = None,
) -> Plan:
    """`cents` is the whole purchase unless `amount_is` says otherwise; of one parcela (`which`) it
    is that one's. `left`: only so many are recorded, the last ones. `day` is the one of the first
    that is recorded, or `bought_on` the one of the purchase. Raises ValueError, in words for the
    model."""
    if which is not None and left is not None:
        raise ValueError("pass either installment or installments_left, not both")
    if max(which or 1, left or 1) > count:
        raise ValueError(f"there are only {count} installments")
    if which is not None and amount_is not in (None, "each"):
        raise ValueError("the amount of a single installment is its own: amount_is is each")
    if amount_is == "left" and left is None:
        raise ValueError("amount_is left needs installments_left")
    first = which or count - (left or count) + 1
    numbers = range(first, first + (1 if which else left or count))
    if which is not None or amount_is == "each":
        amounts = [cents] * len(numbers)
    elif amount_is == "left":
        amounts = split(cents, len(numbers))
    else:
        amounts = split(cents, count)[first - 1 :]
    if bought_on is not None:
        month, day_of_month = begun(bought_on, 1)
    elif day is not None:
        month, day_of_month = begun(day, first)
    else:
        raise ValueError("a day is needed")
    return Plan(
        count,
        month,
        day_of_month,
        tuple(
            Parcela(number, day_of(month, day_of_month, number), amount)
            for number, amount in zip(numbers, amounts, strict=True)
        ),
    )


def each_of(amounts: Collection[int]) -> int | None:
    """What each parcela is said to cost: the amount of all of them, but for the extra cents of the
    first. None when somebody changed one of them."""
    first, *others = amounts
    each = others[0] if others else first
    return each if set(others) <= {each} and 0 <= first - each <= len(others) else None
