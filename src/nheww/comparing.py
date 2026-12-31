"""Which lançamento is each movimento of an extrato, when there is no doubt. Facts go in and pairs come out: no
database, no model, no clock.

**What fits.** The same amount, the same way, a conta it can be of, and a day that is the bank's or up to
SLOWEST days before it: what is paid on a Saturday is on the extrato on Monday. A lançamento told for a day after
the bank's does not fit, because a bank enters nothing before it happens.

**The payment of a fatura** is entered by two banks, or by one twice, and either may be the slower: its day may be up to SLOWEST days off to both sides (`Told.either_way`).

**What is certain.** A movimento with one lançamento that fits it, and no other. Of several movimentos that all have
only that one, the nearest in days gets it, and the others are left without: they are purchases that nobody told.
A lançamento that has its movimento fits no other one, so what was in doubt between two may be certain after it.
With two that fit nothing is certain, unless they are `equal`: two coffees of one day, told twice, are as many
as the bank has, and which is which changes nothing.

**What may be right** (`near`, `like`, `the_one`): a lançamento told with another amount, or on another day. Somebody
else says that the two are the same purchase (settling.py): here is only how far apart they may be for that to count, and for
a new lançamento to be suspected of being there already.
"""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Iterable
from dataclasses import dataclass
from datetime import date, timedelta

SLOWEST = 3
AROUND = 5  # days between the two, at most, when people told the day wrong. Less than a week: many things are weekly


@dataclass(frozen=True)
class Entered:
    """A movimento that has no lançamento yet."""

    id: int
    day: date
    cents: int  # below zero: it went out
    conta: int  # below zero: a cartão (conferencias.py)
    called: str = ""  # what the bank calls the other side (bankwords.called)
    isnt: frozenset[int] = frozenset()  # the lançamentos that a person said it is not
    # Of what is on a fatura: its month, and which parcela it is ("3/10"), which inparcelas.py compares and not what is here.
    month: str | None = None
    parcela: tuple[int, int] | None = None

    @property
    def in_parcelas(self) -> bool:
        return self.parcela is not None and self.cents < 0 and self.conta < 0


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
    party: int = 0  # the number of the contraparte
    rest: str = ""  # all else that people see of it but the hour: two with the same one are equal
    either_way: bool = False  # the payment of a fatura


def certain(entered: Iterable[Entered], told: Iterable[Told]) -> list[tuple[Entered, Told]]:
    """The pairs, in the order they became certain."""
    of_amount: dict[int, list[Told]] = defaultdict(list)
    for one in told:
        of_amount[one.cents].append(one)
    fitting = {
        movimento: {one for one in of_amount[movimento.cents] if fits_exactly(movimento, one)}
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


def equal(entered: Iterable[Entered], told: Iterable[Told]) -> list[tuple[Entered, Told]]:
    """The pairs that are left when nothing but their number sets the lançamentos apart: the same contraparte and
    amount, for movimentos that the bank calls the same. As many as both have go in the order of their days. When fewer
    movimentos than lançamentos are there, the lançamentos have to be the same in all else too, because one stays out."""
    ours: dict[tuple[int, int, str], list[Entered]] = defaultdict(list)
    for movimento in sorted(entered, key=lambda one: (one.day, one.id)):
        ours[movimento.cents, movimento.conta, movimento.called].append(movimento)
    told, everyone = list(told), [one for those in ours.values() for one in those]
    pairs: list[tuple[Entered, Told]] = []
    for those in ours.values():
        fitting = sorted(
            (one for one in told if any(fits_exactly(each, one) for each in those)),
            key=lambda one: (one.day, one.id),
        )
        if len(fitting) < 2 or len({one.party for one in fitting}) > 1:
            continue
        if any(
            fits_exactly(other, one) for other in everyone if other not in those for one in fitting
        ):
            continue
        if (
            len(those) < len(fitting)
            and len({(one.day, one.contas, one.rest) for one in fitting}) > 1
        ):
            continue
        mine = list(zip(those, fitting, strict=False))
        if len(those) <= len(fitting) and all(fits_exactly(*pair) for pair in mine):
            pairs += mine
    return pairs


def fits_exactly(movimento: Entered, one: Told) -> bool:
    return (
        movimento.cents == one.cents
        and can_be_of(movimento, one)
        and (
            abs(movimento.day - one.day) <= timedelta(days=SLOWEST)
            if one.either_way
            else could_be_slow(movimento, one.day)
        )
    )


def could_be_slow(movimento: Entered, told: date) -> bool:
    """Is it the day of the bank, or one after which the bank may have taken until its own?"""
    return timedelta(0) <= movimento.day - told <= timedelta(days=SLOWEST)


def can_be_of(movimento: Entered, one: Told) -> bool:
    return one.id not in movimento.isnt and (one.contas is None or movimento.conta in one.contas)


def around(movimento: Entered, day: date) -> bool:
    return abs(movimento.day - day) <= timedelta(days=AROUND)


def near(bank: int, told: int) -> bool:
    """Is an amount told nearly right? A tenth of it off, or R$ 5,00, whichever is more."""
    return bank * told > 0 and abs(bank - told) <= max(500, abs(told) / 10)


def like(bank: int, told: int) -> bool:
    """Not right, but like enough to wonder: at most twice as much."""
    return near(bank, told) or (
        bank * told > 0 and max(abs(bank), abs(told)) <= 2 * min(abs(bank), abs(told))
    )


def the_one(movimento: Entered, those: Iterable[Told]) -> Told | None:
    """Of the lançamentos of one contraparte that are nearly right, the one it is. The exact amount decides, and then the
    day; when neither does, nobody knows."""
    those = [one for one in those if near(movimento.cents, one.cents)]
    exact = [one for one in those if one.cents == movimento.cents]
    same_day = [one for one in exact if one.day == movimento.day]
    for some in (same_day, exact, those):
        if some:
            return some[0] if len(some) == 1 else None
    return None


def happened(movimento: Entered, told: date) -> date:
    """The day of a lançamento that is this movimento. The one that was told stays while the bank may have been slow."""
    return told if could_be_slow(movimento, told) else movimento.day


def off(opening: int | None, movimentos: Iterable[int], closing: int | None) -> int | None:
    """How much the closing balance is above what the movimentos come to: 0 when the sum is right. None: one of the two
    balances is not known, and it cannot be checked."""
    if opening is None or closing is None:
        return None
    return closing - opening - sum(movimentos)
