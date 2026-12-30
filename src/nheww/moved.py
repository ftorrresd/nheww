"""Which contas the money of a lançamento left and reached: what is said of them, what nheww fills in, and what
stays when something else of it is corrected. Only the rule: store.py asks it for whatever records or corrects a
lançamento, and has the database.

A lançamento has one conta: what the money of a gasto left, or what that of a receita or an estorno reached. A
transferência has two, in and out, and either may be empty.

**Nobody is asked.** What was said counts, "none" too. Without it, the conta is the principal one of the
person (contas.py), and a transferência that paid a fatura left the one that pays the cartão. It reached the principal one of whoever
it went to, when that is somebody of the casa. One that nheww `filled` in goes on following the person; one
that was said stays, whoever paid.

**What touches no conta**: a purchase by credit card, which has its cartão, and what was paid in cash or with a vale. Of a
gasto nobody knows that until it is known how it was paid, so nothing is filled in before.
"""

from __future__ import annotations

from collections.abc import Callable, Mapping
from dataclasses import dataclass

NO_CONTA = ("cash", "voucher")


class SameConta(ValueError):
    """Both sides were said to be the same one."""


@dataclass(frozen=True)
class Side:
    conta: int | None = None
    filled: bool = False  # nheww filled it in: nobody said it


@dataclass(frozen=True)
class Sides:
    conta: Side = Side()  # of a transferência, the one it left
    to: Side = Side()  # only of a transferência


@dataclass(frozen=True)
class Facts:
    """What decides it."""

    kind: str
    method: str
    person: int | None  # who paid, or received
    receiver: int | None  # the person of the casa a transferência went to
    cartao: int | None  # whose fatura it paid

    @property
    def moves(self) -> bool:
        return self.kind == "transfer"

    @property
    def has_conta(self) -> bool:
        if self.moves:
            return True  # cash too: it may have come out of one
        by_card = self.method == "credit_card" and self.kind != "income"
        return not by_card and self.method not in NO_CONTA

    @property
    def is_filled_in(self) -> bool:
        known = self.method != "unknown" or self.kind in ("income", "transfer")
        return self.has_conta and known and self.method not in NO_CONTA


def settle(
    now: Facts,
    said: Mapping[str, int | None],
    was: tuple[Facts, Sides] | None,
    *,
    principal: Callable[[int | None], int | None],
    pays: Callable[[int], int | None],
) -> Sides:
    """`said`: "conta" and "to", each only if somebody said it, now. `was`: before a correction. `principal`: the
    principal conta of a person. `pays`: the conta that pays a cartão."""
    had_conta, had_to = _carried(now, was[1], was[0]) if was else (None, None)

    def side(name: str, had: Side | None, same: bool, fill: Callable[[], int | None]) -> Side:
        if name in said:
            return Side(said[name])
        if had is not None and (same or (had.conta is not None and not had.filled)):
            return had
        found = fill()
        return Side(found, found is not None)

    paid = now.cartao if now.moves else None

    def left() -> int | None:
        if paid is not None:
            return pays(paid)
        return principal(now.person) if now.is_filled_in else None

    def reached() -> int | None:
        return principal(now.receiver) if now.is_filled_in else None

    conta = to = Side()
    if now.has_conta:
        same = was is not None and _why(was[0]) == _why(now)
        conta = side("conta", had_conta, same, left)
    if now.moves and paid is None:
        same = was is not None and _why_to(was[0]) == _why_to(now)
        to = side("to", had_to, same, reached)
    if conta.conta is None or conta.conta != to.conta:
        return Sides(conta, to)
    if "conta" in said and "to" in said:
        raise SameConta
    # What was said now is right, and then what was ever said.
    if "conta" in said or (to.filled and "to" not in said):
        return Sides(conta)
    return Sides(to=to)


def _why(one: Facts) -> tuple[bool, int | None, int | None]:
    return one.is_filled_in, one.person, one.cartao if one.moves else None


def _why_to(one: Facts) -> tuple[bool, bool, int | None]:
    return one.is_filled_in, one.cartao is None, one.receiver


def _carried(now: Facts, sides: Sides, was: Facts) -> tuple[Side | None, Side | None]:
    """What it had, where that is after a change of its kind. None: it had no such side."""
    if was.moves == now.moves:
        return sides.conta, sides.to
    if now.moves:
        return (sides.conta, None) if was.kind == "expense" else (None, sides.conta)
    return (sides.conta if now.kind == "expense" else sides.to), None
