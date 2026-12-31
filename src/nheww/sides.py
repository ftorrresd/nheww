"""The two sides of money that only changed place inside the casa: which movimento that went out is which one that came in, and whose
conta the words of a bank name. Facts go in and pairs come out: no database, no model, no clock.

**What can be a pair** (`score`): the same amount, out of one conta of the casa and into another, with at most one working day from one to
the other (bankdays.py), whichever the bank entered first. What a bank says of the other side has to agree with the conta that it is: a Pix
to Ronalda is not the 80 that Bruno got on that day. The more both say, the higher the score.

**What is certain** (`pairs`): the best scores first, a pair that every way to pair as many of them as possible has. Where several are left that nothing sets
apart (two of 500 between the same contas on one day) any way gives the same lançamentos, and the nearest days go together. The
others are `unsure`, and people are asked.

**Whose name it is** (`whose`): banks cut names, leave out what is in the middle, and put other words around them. The whole name is sure, and so are
two words of it, when no other name goes on after them: "Maria Souza Lima" is not Maria Souza. One word and the beginning of the next
("BRUNO L") may be somebody else. When several people of the casa may be meant, all of their contas are named.
"""

from __future__ import annotations

import re
from collections import defaultdict
from collections.abc import Callable, Collection, Hashable, Iterable, Mapping, Sequence
from dataclasses import dataclass
from datetime import date

from . import bankdays, banks, bankwords

APART = 1  # working days between the two sides, at most
FARTHEST = 8  # calendar days that one working day can be, with a weekend and holidays


@dataclass(frozen=True)
class Conta:
    id: int
    name: str
    bank: str
    kind: str
    owners: frozenset[int]
    names: tuple[str, ...]  # of whoever has it, as a bank may write them
    registered: bool  # are these the holders as people wrote them, or only what their other contas and logins say?
    live: bool = True


@dataclass(frozen=True)
class Side:
    """A movimento that may be one of the two."""

    id: int
    day: date
    cents: int
    conta: int
    text: str
    alike: Hashable = (
        None  # two with the same one come to the same: None, nobody knows yet what it is
    )


@dataclass(frozen=True)
class Named:
    contas: frozenset[int]  # of whoever is named, also the conta that says so
    sure: bool


# --- names ---------------------------------------------------------------------------------------------------------

# Of the very same person, at another bank.
_SAME_HOLDER = re.compile(r"\b(mobilepag tit|(mesma|mma) titularidade|entre contas proprias)\b")
_BETWEEN = re.compile(r"\bentre contas\b")  # also those of two people at one bank
_BANKS = frozenset(
    word
    for names in (*banks.BANKS.values(), *banks.BRANDS.values())
    for one in names
    for word in bankwords.words(one)
)

_NO_NAME = bankwords.COMMON | {"entre", "proprias"}


def _parts(text: str) -> list[list[str]]:
    """The words that may be a name, in pieces that a bank parts with " - "."""
    return [
        [word for word in bankwords.words(part) if not word.isdigit() and word not in _NO_NAME]
        for part in text.split(" - ")
    ]  # fmt: skip


def _level(name: str, parts: Sequence[Sequence[str]]) -> int:
    """How surely this is the name there: 3, all of it; 2, two words of it; 1, perhaps; 0, no."""
    wanted = [word for word in bankwords.words(name) if word not in bankwords.COMMON]
    if len(wanted) < 2:
        return 0
    best = 0
    for part in parts:
        for start, word in enumerate(part):
            if word != wanted[0]:
                continue
            whole, at, n, cut = 1, 1, start + 1, False
            while n < len(part):
                later = range(at, len(wanted))
                same = next((k for k in later if wanted[k] == part[n]), None)
                begun = next((k for k in later if wanted[k].startswith(part[n])), None)
                if same is None and begun is None:
                    break
                whole, cut = whole + (same is not None), cut or same is None
                at = (begun if same is None else same) + 1  # type: ignore[operator]
                n += 1
            other = n < len(part) and part[n] not in _BANKS
            if whole >= 2 and not other:
                best = max(best, 3 if whole == len(wanted) and not cut else 2)
            elif whole >= 2 or (cut and not other):
                best = max(best, 1)
    return best


def _level_of(text: str, conta: Conta) -> int:
    parts = _parts(text)
    return max((_level(name, parts) for name in conta.names), default=0)


def whose(text: str, own: Conta, contas: Iterable[Conta]) -> Named | None:
    """Who of the casa is on the other side of a movimento of the conta `own`, by the words of the bank. None: nobody of it."""
    contas = list(contas)
    said = " ".join(bankwords.words(text))
    if _SAME_HOLDER.search(said):
        return Named(frozenset(one.id for one in contas if one.owners & own.owners), True)
    levels = {one.id: _level_of(text, one) for one in contas}
    if surely := {number for number, level in levels.items() if level >= 2}:
        # A company has a conta of its own, which may be nobody's here.
        return Named(frozenset(surely), not bankwords.of_company(text))
    perhaps = {number for number, level in levels.items() if level == 1}
    if perhaps or (_BETWEEN.search(said) and not any(_parts(text))):
        return Named(frozenset(perhaps), False)
    return None


def is_whole(text: str, contas: Iterable[Conta]) -> bool:
    """Is all of the name of a holder there?"""
    return any(_level_of(text, one) == 3 for one in contas)


def at_bank(text: str, contas: Iterable[Conta]) -> list[Conta] | None:
    """The ones at the bank that the words name. None: they name no bank."""
    said = f" {' '.join(bankwords.words(text))} "
    contas = list(contas)

    def there(bank: str) -> bool:
        bare = " ".join(w for w in bankwords.words(bank) if w not in ("banco", "bco"))
        return bool(bare) and f" {bare} " in said

    found = [one for one in contas if there(one.bank)]
    # "TED 102 0001 00012345678909 ANA SOUZA": the code of the bank, the agência and whose it is.
    if not found and (
        code := re.search(r"(?<!\d)(\d{3})\s+\d{4}\s+(?:[•*]{3}\.|\d{11,14}\b)", text)
    ):
        if banks_of := banks.of_code(code[1]):
            return [one for one in contas if any(banks.same(one.bank, name) for name in banks_of)]
    known = [names for names in banks.BANKS.values() if any(len(n) > 2 and there(n) for n in names)]
    if not found and not known:
        return None
    return found or [one for one in contas if any(banks.same(one.bank, n[0]) for n in known)]


def names_nobody(text: str) -> bool:
    return not any(word not in _BANKS for part in _parts(text) for word in part)


def agrees(text: str, own: Conta, other: Conta) -> int:
    """Does what the bank says of the other side fit this conta? Above 0: it names it, the more the surer. 0: it says nothing. -1: it
    names somebody else."""
    said = " ".join(bankwords.words(text))
    if _SAME_HOLDER.search(said):
        return 1 if own.owners & other.owners else -1
    if bankwords.apart(text, ()) == "invested":
        return 0
    if level := _level_of(text, other):
        return level
    there = [word for part in _parts(text) for word in part if word not in _BANKS]
    if not there:
        return 0
    if set(there) <= set(bankwords.words(other.name)):
        return 1
    # A name of one word is all that is known of somebody whose holder nobody wrote.
    first = {bankwords.words(name)[0] for name in other.names if bankwords.words(name)}
    return 1 if not other.registered and there[0] in first else -1


# --- pairs ---------------------------------------------------------------------------------------------------------

_NO_SIDE = ("fatura", "cash", "yield")
_PAID = ("debit_card", "direct_debit")


def may_be_side(text: str) -> bool:
    return bankwords.apart(text, ()) not in _NO_SIDE and bankwords.method(text) not in _PAID


def fit(out: Side, into: Side) -> bool:
    """The same amount, on two contas, with at most one working day between them."""
    return (
        out.conta != into.conta
        and out.cents < 0
        and out.cents + into.cents == 0
        and abs((out.day - into.day).days) <= FARTHEST
        and bankdays.between(out.day, into.day) <= APART
    )


def score(out: Side, into: Side, contas: Mapping[int, Conta]) -> int | None:
    """How much speaks for the two being one. None: they cannot be."""
    if not fit(out, into):
        return None
    if not may_be_side(out.text) or not may_be_side(into.text):
        return None
    how = {bankwords.method(one.text) for one in (out, into)} - {None}
    left, reached = contas[out.conta], contas[into.conta]
    if len(how) > 1:
        return None
    if "invested" in (bankwords.apart(out.text, ()), bankwords.apart(into.text, ())) and (
        left.kind == reached.kind == "checking" or not left.owners & reached.owners
    ):
        return None
    if bankwords.salary(into.text) and agrees(out.text, left, reached) <= 0:
        return None  # its other side is on the extrato of whoever pays it
    there, back = agrees(out.text, left, reached), agrees(into.text, reached, left)
    # The holder of a conta may not be written in its form.
    if there < 0 and (reached.registered or back <= 0):
        return None
    if back < 0 and (left.registered or there <= 0):
        return None
    return there + back


Pair = tuple[Side, Side]


def pairs(
    outs: Iterable[Side], into: Iterable[Side], how: Callable[[Side, Side], int | None]
) -> tuple[list[tuple[Side, Side, int]], set[Side]]:
    """-> the certain ones, with their scores, and all that may be a pair in more than one way. `how`: as `score`."""
    by_cents: dict[int, list[Side]] = defaultdict(list)
    for one in into:
        by_cents[one.cents].append(one)
    scores = {
        (one, other): points
        for one in outs
        for other in by_cents[-one.cents]
        if (points := how(one, other)) is not None
    }
    found: list[tuple[Side, Side, int]] = []
    done, unsure = set[Side](), set[Side]()
    for tier in sorted(set(scores.values()), reverse=True):
        left = {
            pair
            for pair, points in scores.items()
            if points >= tier and not (done | unsure).intersection(pair)
        }
        for some in _connected(left):
            while (pair := _certain(some)) is not None:
                found.append((*pair, scores[pair]))
                done |= set(pair)
                some = {other for other in some if not set(other) & set(pair)}
            unsure |= {one for pair in some for one in pair}
    return found, unsure


def _connected(those: Collection[Pair]) -> list[set[Pair]]:
    by_side: dict[Side, list[Pair]] = defaultdict(list)
    for pair in those:
        for one in pair:
            by_side[one].append(pair)
    groups, left = [], set(those)
    while left:
        group, next_ones = set[Pair](), [left.pop()]
        while next_ones:
            pair = next_ones.pop()
            if pair in group:
                continue
            group.add(pair)
            left.discard(pair)
            next_ones += [other for one in pair for other in by_side[one] if other not in group]
        groups.append(group)
    return groups


def _certain(those: set[Pair]) -> Pair | None:
    """One that is there whichever way as many as possible are paired. All between the same two contas count as the same one."""
    if not those:
        return None
    most = _most(those)
    kinds: dict[Hashable, set[Pair]] = defaultdict(set)
    for out, into in those:
        kinds[(out.conta, out.alike), (into.conta, into.alike)].add((out, into))
    sure = [
        pair
        for same in kinds.values()
        if len(kinds) == 1 or _most(those - same) < most
        for pair in same
    ]
    sure.sort(key=lambda pair: (abs((pair[0].day - pair[1].day).days), pair[0].day, pair[0].id, pair[1].id))  # fmt: skip
    for pair in sure:
        if _most({other for other in those if not set(other) & set(pair)}) == most - 1:
            return pair
    return None


def _most(those: Collection[Pair]) -> int:
    """How many can be paired at once."""
    partners: dict[Side, list[Side]] = defaultdict(list)
    for out, into in those:
        partners[out].append(into)
    taken: dict[Side, Side] = {}

    def finds(out: Side, tried: set[Side]) -> bool:
        for one in partners[out]:
            if one not in tried:
                tried.add(one)
                if one not in taken or finds(taken[one], tried):
                    taken[one] = out
                    return True
        return False

    return sum(finds(out, set()) for out in list(partners))
