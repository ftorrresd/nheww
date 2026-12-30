"""Which lançamento is each movimento of an extrato, when there is no doubt. Facts go in and pairs come out: no
database, no model, no clock.

**What fits.** The same amount, the same way, a conta it can be of, and a day that is the bank's or up to
SLOWEST days before it: what is paid on a Saturday is on the extrato on Monday. A lançamento told for a day after
the bank's does not fit, because a bank enters nothing before it happens.

**What is certain.** A movimento with one lançamento that fits it, and no other. Of several movimentos that all have
only that one, the nearest in days gets it, and the others are left without: they are purchases that nobody told.
A lançamento that has its movimento fits no other one, so what was in doubt between two may be certain after it.
With two that fit, however equal, nothing is certain.
"""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Iterable
from dataclasses import dataclass
from datetime import date, timedelta

SLOWEST = 3


@dataclass(frozen=True)
class Entered:
    """A movimento that has no lançamento yet."""

    id: int
    day: date
    cents: int  # below zero: it went out
    conta: int


@dataclass(frozen=True)
class Told:
    """A lançamento that may be one of them. A transferência is two: what went out of one conta, and what came into
    the other."""

    id: int
    day: date
    cents: int
    contas: (
        frozenset[int] | None
    )  # the ones it can be of: the one that was said, or several. None: any


def certain(entered: Iterable[Entered], told: Iterable[Told]) -> list[tuple[Entered, Told]]:
    """The pairs, in the order they became certain."""
    of_amount: dict[int, list[Told]] = defaultdict(list)
    for one in told:
        of_amount[one.cents].append(one)
    fitting = {
        movimento: {one for one in of_amount[movimento.cents] if _fits(movimento, one)}
        for movimento in sorted(entered, key=lambda one: (one.day, one.id))
    }
    pairs: list[tuple[Entered, Told]] = []
    while True:
        wanted: dict[Told, Entered] = {}
        for movimento, those in fitting.items():
            if len(those) == 1:
                [one] = those
                best = wanted.setdefault(one, movimento)
                if movimento.day - one.day < best.day - one.day:
                    wanted[one] = movimento
        if not wanted:
            return pairs
        for one, movimento in wanted.items():
            pairs.append((movimento, one))
            del fitting[movimento]
        for those in fitting.values():
            those.difference_update(wanted)


def _fits(movimento: Entered, one: Told) -> bool:
    late = movimento.day - one.day
    return (
        movimento.cents == one.cents
        and (one.contas is None or movimento.conta in one.contas)
        and timedelta(0) <= late <= timedelta(days=SLOWEST)
    )


def off(opening: int | None, movimentos: Iterable[int], closing: int | None) -> int | None:
    """How much the closing balance is above what the movimentos come to: 0 when the sum is right. None: one of the two
    balances is not known, and it cannot be checked."""
    if opening is None or closing is None:
        return None
    return closing - opening - sum(movimentos)
