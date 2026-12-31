"""Money that only changed place inside the casa: a movimento, or the two that it is on two extratos, becomes one transferência, with the conta it
left and the one it reached. It is neither spending nor income.

Three things are one, and need nobody:

- **two sides** that go together (sides.py), both here, or one of them on an extrato that was compared before;
- **one side** whose words name somebody with a conta in the register, or say that it was cash, or an investment (`_alone`);
- a lançamento that people told of it, as a transferência, a gasto or a receita (`_told`). It stays the one they told: description, notes and
  who told it do not change. As a transferência it has no categoria; undoing brings that back.

**The conta on the other side**, with one side only, is the one that whoever is named has. When they have several, it is empty, unless the bank wrote
at which bank it is. It is nheww's guess (`transactions.*_filled`), which the extrato of the right one overrules. One whose own extrato covers
those days and has nothing of it is not it.

**People are asked** when a movimento may go with several, when the two are of different days and the one that is named may have sent it from another conta, of
which no extrato is here, when the name may be somebody else's ("ours"), when something else was told with that amount ("which"),
and when two of them told the same transferência, each their side ("twice"): one of the two goes, and only a person excludes.

It runs before anything else is compared (Reconciling._compare_some), and what it is still at (`held`) is taken for nothing else. An answer about one side
settles the other, because it is looked at again after every answer.
"""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Collection, Iterable, Mapping, Sequence
from dataclasses import dataclass, field, replace
from datetime import date, timedelta
from decimal import Decimal
from sqlite3 import Row
from typing import TYPE_CHECKING, Any, Literal

from . import bankdays, banks, bankwords, filing, paying, sides
from .comparing import AROUND, SLOWEST, Entered, happened, near
from .conferencias import Seen, Waiting, all_waiting, waiting
from .moved import Facts
from .settling import Doubt, New
from .sides import Conta, Side
from .text import normalize

if TYPE_CHECKING:
    from .reconciling import Reconciling, SaidBy

BETWEEN = "Transferência entre contas"
CASH = "Dinheiro"
SOMEWHERE = "Outra conta"
ASKS = 0
SAID = 10  # the points of what people said themselves
What = Literal["ours", "cash", "invested"]


@dataclass(frozen=True)
class _Half:
    """A lançamento that has one of its two sides already, or money of a meta that has."""

    side: Side
    entry: Row | None  # of `transactions`
    saving: int | None
    by_person: bool  # who said that this movimento is it


@dataclass(frozen=True)
class _Move:
    what: What
    out: Side | None  # with one of the two empty, the other side is not known
    into: Side | None
    half: _Half | None = None  # one of the two is this one's
    points: int = 0  # how much spoke for the two being one
    others: frozenset[int] = frozenset()  # with one side: the contas that the other one may be
    guess: int | None = None  # and the one it is, as far as nheww can say
    equal: int = 1  # how many like it are there
    isnt: frozenset[int] = frozenset()  # the lançamentos that a person said it is not

    @property
    def new(self) -> list[Side]:
        """What is no lançamento yet."""
        had = self.half.side.id if self.half else None
        return [one for one in (self.out, self.into) if one is not None and one.id != had]


@dataclass
class Found:
    moves: list[_Move] = field(default_factory=list)
    # May go with several, or be somebody else's; and the one whose answer may settle it as well.
    unsure: dict[int, int | None] = field(default_factory=dict)

    @property
    def held(self) -> set[int]:
        """The movimentos that are nothing else until this is done with them."""
        return self.unsure.keys() | {one.id for move in self.moves for one in move.new}


class Transfers:
    def __init__(self, reconciling: Reconciling) -> None:
        self._r, self._store, self._db = reconciling, reconciling._store, reconciling._db

    # --- what there is --------------------------------------------------------------------------------------

    def contas(self) -> dict[int, Conta]:
        db = self._db
        people = {row["id"]: row["name"] for row in db.rows("SELECT id, name FROM users")}
        owners: dict[int, set[int]] = defaultdict(set)
        holders: dict[int, list[str]] = defaultdict(list)
        for row in db.rows("SELECT conta_id, user_id FROM conta_owners"):
            owners[row["conta_id"]].add(row["user_id"])
        for row in db.rows("SELECT conta_id, name FROM conta_holders ORDER BY conta_id, place"):
            holders[row["conta_id"]].append(row["name"])

        def names(conta: int) -> list[str]:
            """As people wrote them, or as they wrote those of the same people elsewhere."""
            if holders[conta]:
                return holders[conta]
            found = [people[one] for one in sorted(owners[conta])]
            first = {_first(one) for one in found}
            theirs = [
                name
                for other, its in list(holders.items())
                if owners[other] & owners[conta]
                for name in its
                if _first(name) in first
            ]
            return list(dict.fromkeys([*theirs, *found]))

        return {
            row["id"]: Conta(
                row["id"],
                row["name"],
                row["bank"],
                row["kind"],
                frozenset(owners[row["id"]]),
                tuple(names(row["id"])),
                bool(holders.get(row["id"])),
                row["removed_at"] is None,
            )
            for row in db.rows("SELECT * FROM contas ORDER BY id")
        }

    def look(self, left: Sequence[Seen]) -> Found:
        """`left`: the movimentos of a conferência that are nothing yet, also those that people are asked about."""
        found = Found()
        if not left:
            return found
        contas = self.contas()
        not_ours = {
            row["movimento_id"]
            for row in self._db.rows(
                "SELECT movimento_id FROM pending_entries WHERE movimento_id IS NOT NULL AND json_extract(draft, '$.not_ours')"
            )
        }
        left = [each for each in left if each.conta > 0 and each.id not in not_ours and not bankwords.taxed(each.text)]  # fmt: skip
        # What people said that these words are, when it was no transferência, they are again.
        open_ones = {each.id: each for each in left if not self._r._was_else(each)}
        halves = {half.side.id: half for half in self._halves(list(open_ones.values()))}
        there = [_side(each) for each in open_ones.values()] + [one.side for one in halves.values()]

        def points(out: Side, into: Side) -> int | None:
            return self._points(out, into, contas, open_ones, halves)

        pairs, unsure = sides.pairs([s for s in there if s.cents < 0], [s for s in there if s.cents > 0], points)  # fmt: skip
        for pair in [
            one for one in pairs if one[2] < SAID and self._perhaps_of_another(*one[:2], contas)
        ]:
            pairs.remove(pair)
            # The question is about the one of which the bank does not say who the other is.
            silent, named = sorted(pair[:2], key=lambda side: not sides.names_nobody(side.text))
            if silent.id in open_ones:
                found.unsure[silent.id] = None
            if named.id in open_ones:
                found.unsure[named.id] = silent.id if silent.id in open_ones else None
        alike: dict[tuple[int, int, int], list[date]] = defaultdict(list)
        for out, into, _ in pairs:
            alike[out.conta, into.conta, into.cents].append(out.day)
        for out, into, much in pairs:
            invested = "invested" in (bankwords.apart(out.text, ()), bankwords.apart(into.text, ()))
            isnt = [open_ones[one.id].isnt for one in (out, into) if one.id in open_ones]
            found.moves.append(
                _Move(
                    what="invested" if invested else "ours",
                    out=out,
                    into=into,
                    half=halves.get(out.id) or halves.get(into.id),
                    points=much,
                    equal=sum(
                        abs((out.day - day).days) <= SLOWEST
                        for day in alike[out.conta, into.conta, into.cents]
                    ),
                    isnt=frozenset[int]().union(*isnt),
                )
            )
        for one in unsure:
            # One question for those that may be a pair: about what went out, if nheww does not know that yet.
            with_it = [o for o in unsure if one.cents > 0 and o.id in open_ones and points(o, one) is not None]  # fmt: skip
            if one.id in open_ones:
                found.unsure[one.id] = min((o.id for o in with_it), default=None)
        done = {one.id for out, into, _ in pairs for one in (out, into)} | found.unsure.keys()
        for each in open_ones.values():
            if each.id in done:
                continue
            move = self._alone(each, contas)
            if move is not None:
                found.moves.append(move)
            elif self._told_as_ours(each, contas):
                found.unsure[each.id] = None
        # Two equal ones that only have one side each are two as well.
        same: dict[Any, int] = defaultdict(int)
        for move in found.moves:
            if len(move.new) == 1 and move.half is None:
                same[_kind_of(move)] += 1
        found.moves = [
            replace(move, equal=same[_kind_of(move)])
            if len(move.new) == 1 and move.half is None
            else move
            for move in found.moves
        ]
        return found

    def _perhaps_of_another(self, out: Side, into: Side, contas: Mapping[int, Conta]) -> bool:
        """Two of different days, where the bank names somebody on one side only: may that one be of another conta that they have, and that no extrato
        shows on those days?"""
        silent = [one for one in (out, into) if sides.names_nobody(one.text)]
        if out.day == into.day or len(silent) != 1 or bankwords.apart(silent[0].text, ()):
            return False
        one = into if silent[0] is out else out
        named = sides.whose(one.text, contas[one.conta], contas.values())
        if named is None:
            return False
        there = [contas[number] for number in named.contas if contas[number].live]
        at = sides.at_bank(one.text, there)
        return any(
            conta.id not in (out.conta, into.conta)
            and not self._shows(conta.id, (out.day, into.day))
            for conta in (there if at is None else at)
        )

    def _shows(self, conta: int, days: Iterable[date]) -> bool:
        """Was an extrato of that conta compared, or is one being, for each of these days? The day on which it was made is one of them: when all of
        them are sent, nobody is asked."""
        return all(
            self._db.value(
                "SELECT 1 FROM extratos e JOIN conferencias f ON f.id = e.conferencia_id WHERE e.conta_id = ?1 AND NOT e.held"
                " AND f.undone_at IS NULL AND f.step <> 'collecting' AND ?2 BETWEEN e.first_day AND e.last_day LIMIT 1",
                conta,
                day,
            )
            for day in days
        )

    def _halves(self, left: Sequence[Seen | Waiting]) -> list[_Half]:
        """What has only one movimento, of about those days. Of the same one on several extratos the first counts."""
        if not left:
            return []
        far = timedelta(days=sides.FARTHEST)
        rows = self._db.rows(
            "SELECT m.id, m.occurred_on, m.cents, m.text, e.conta_id, c.transaction_id, c.saving_id, c.said_by FROM conciliacoes c"
            " JOIN movimentos m ON m.id = c.movimento_id JOIN extratos e ON e.id = m.extrato_id"
            " WHERE NOT c.adds_up AND e.conta_id IS NOT NULL AND (c.transaction_id IS NOT NULL OR c.saving_id IS NOT NULL)"
            " AND m.occurred_on BETWEEN ?1 AND ?2 AND abs(m.cents) IN (SELECT value FROM json_each(?3)) ORDER BY m.id",
            min(each.day for each in left) - far,
            max(each.day for each in left) + far,
            sorted({abs(each.cents) for each in left}),
        )
        found = []
        for row in rows:
            entry = saving = None
            if row["saving_id"] is not None:
                saving = row["saving_id"]
                way, both = "c.saving_id = ?1", saving
                if self._db.value("SELECT excluded_at IS NOT NULL FROM savings WHERE id = ?1", saving):  # fmt: skip
                    continue
                alike: Any = ("saving", saving)
            else:
                entry = self._row(row["transaction_id"])
                way, both = "c.transaction_id = ?1", row["transaction_id"]
                if entry is None or entry["kind"] == "refund" or entry["cartao_id"] is not None or entry["method"] == "cash":  # fmt: skip
                    continue
                other = _other_side(entry, row["cents"])
                alike = ("transfer", other) if entry["kind"] == "transfer" else ("told", entry["id"])  # fmt: skip
            its = self._db.rows(
                f"SELECT m.id, m.cents FROM conciliacoes c JOIN movimentos m ON m.id = c.movimento_id WHERE {way} ORDER BY m.id",
                both,
            )
            if len({one["cents"] < 0 for one in its}) > 1 or its[0]["id"] != row["id"]:
                continue
            side = Side(row["id"], row["occurred_on"], row["cents"], row["conta_id"], row["text"], alike)  # fmt: skip
            found.append(_Half(side, entry, saving, row["said_by"] == "person"))
        return found

    def _row(self, entry: int) -> Row | None:
        return self._db.row(
            f"SELECT t.*, p.name AS counterparty, {filing.ids()} FROM transactions t JOIN counterparties p ON p.id = t.counterparty_id"
            " WHERE t.id = ?1 AND t.status = 'confirmed'",
            entry,
        )

    def _points(
        self,
        out: Side,
        into: Side,
        contas: Mapping[int, Conta],
        open_ones: Mapping[int, Seen],
        halves: Mapping[int, _Half],
    ) -> int | None:
        """sides.score, with what is known of the one that is a lançamento already."""
        both = [halves.get(out.id), halves.get(into.id)]
        half = both[0] or both[1]
        if all(both):
            return None
        if half and half.entry and half.entry["kind"] == "transfer":
            # People said both contas, so whatever the bank calls it, it is on both extratos. But a purchase with the card is never it.
            it, side = half.entry, half.side.cents
            other = into if half is both[0] else out
            if _other_side(it, side) == other.conta and not _is_filled(it, side) and sides.fit(out, into) and bankwords.method(other.text) != "debit_card":  # fmt: skip
                return None if it["id"] in open_ones[other.id].isnt else SAID
        if (points := sides.score(out, into, contas)) is None:
            return None
        if half is None:
            return points
        other = into if half is both[0] else out
        if half.entry is None:
            return points
        if half.entry["id"] in open_ones[other.id].isnt:
            return None
        if half.entry["kind"] == "transfer":
            there, filled = _other_side(half.entry, half.side.cents), _is_filled(half.entry, half.side.cents)  # fmt: skip
            if there is None or (filled and there != other.conta):
                return points
            if there == other.conta:
                return points + SAID
            return points - 5 if points > 0 else None  # they said another conta, and the bank knows
        if _is_about(half.entry, [contas[other.conta]]):
            return points + 1
        return points if points > 0 and not half.by_person else None

    # --- one side -----------------------------------------------------------------------------------------------

    def is_own_salary(self, each: Seen) -> bool:
        """A salary, and the bank names only who gets it: nothing says who paid."""
        contas = self.contas()
        return _is_salary(each) and each.conta in contas and sides.whose(each.text, contas[each.conta], contas.values()) is not None  # fmt: skip

    def perhaps(self, each: Seen) -> bool:
        """May it be of the casa, by a name that is not all there?"""
        contas = self.contas()
        if each.conta not in contas:
            return False
        named = sides.whose(each.text, contas[each.conta], contas.values())
        return named is not None and not _is_salary(each)

    def _alone(self, each: Seen, contas: Mapping[int, Conta]) -> _Move | None:
        """What the bank's words say by themselves, when there is no doubt."""
        own, side = contas[each.conta], _side(each)
        out, into = (side, None) if each.cents < 0 else (None, side)
        if bankwords.is_cash(each.text, each.cents):
            return _Move("cash", out, into, isnt=each.isnt)
        what: What = "ours"
        if bankwords.apart(each.text, ()) == "invested":
            what, others = "invested", frozenset(_kept_at(own, each.text, contas.values()))
            there = [contas[number] for number in others]
        else:
            named = sides.whose(each.text, own, contas.values())
            if named is None or not named.sure or not sides.may_be_side(each.text):
                return None
            if not sides.is_whole(each.text, contas.values()) and self._is_somebody(each.text):
                return None
            others = named.contas
            if _is_salary(each) or (into and others <= {own.id} and bankwords.apart(each.text, ()) != "ours"):  # fmt: skip
                # In their own name, and from no conta that is here: an employer may write that as well.
                return None
            there = [contas[number] for number in others]
            at = sides.at_bank(each.text, there)
            there = there if at is None else at
        live = [one for one in there if one.live]
        guess = live[0].id if len(live) == 1 and live[0].id != own.id else None
        if guess is not None and self._has_none(guess, each.day):
            guess = None
        return _Move(what, out, into, others=others, guess=guess, isnt=each.isnt)

    def _is_somebody(self, text: str) -> bool:
        """Does the casa pay somebody with this very name, who is not of it?"""
        return bool(
            self._db.value(
                "SELECT 1 FROM counterparties p JOIN transactions t ON t.counterparty_id = p.id AND t.status = 'confirmed'"
                " WHERE p.slug = ?1 AND t.kind <> 'transfer' LIMIT 1",
                normalize(bankwords.name(text) or ""),
            )
        )

    def _has_none(self, conta: int, day: date) -> bool:
        """Was an extrato of that conta compared that has the days on which the other side would be? It would have been found."""
        until = day + timedelta(days=1)
        while bankdays.between(day, until) < sides.APART:
            until += timedelta(days=1)
        return bool(
            self._db.value(
                "SELECT 1 FROM extratos e JOIN conferencias f ON f.id = e.conferencia_id WHERE e.conta_id = ?1 AND NOT e.held"
                " AND f.undone_at IS NULL AND f.step <> 'collecting' AND e.first_day <= ?2 AND e.whole_until >= ?3 LIMIT 1",
                conta,
                day,
                until,
            )
        )

    def _told_as_ours(self, each: Seen, contas: Mapping[int, Conta]) -> bool:
        """The bank does not say who it was, or not all of the name, and people told a gasto or a receita with somebody of the casa."""
        own = contas[each.conta]
        named = sides.whose(each.text, own, contas.values())
        if not sides.may_be_side(each.text) or (named is None and not sides.names_nobody(each.text)):  # fmt: skip
            return False
        if _is_salary(each):
            return False
        side = _side(each)
        out, into = (side, None) if each.cents < 0 else (None, side)
        others = frozenset(n for n, one in contas.items() if one.live and one.owners != own.owners)
        move = _Move("ours", out, into, others=others, isnt=each.isnt)
        people = [name for one in others for name in contas[one].names]
        return any(
            row["kind"] != "transfer"
            and any(bankwords.resemble(row["counterparty"], name) for name in people)
            for row in self._told(move, contas)[0]
        )

    # --- what people told ------------------------------------------------------------------------------------------

    def _told(self, move: _Move, contas: Mapping[int, Conta]) -> tuple[list[Row], list[Row]]:
        """The lançamentos that it is, and those that only have its amount and its day. None of them has a movimento."""
        there = [one for one in (move.out, move.into) if one is not None]
        first, last = min(one.day for one in there), max(one.day for one in there)
        cents = abs(there[0].cents)
        outs = {move.out.conta} if move.out else set(move.others)
        into = {move.into.conta} if move.into else set(move.others)
        rows = self._db.rows(
            f"SELECT t.*, p.name AS counterparty, {filing.ids()} FROM transactions t JOIN counterparties p ON p.id = t.counterparty_id"
            " WHERE t.status = 'confirmed' AND t.currency = 'BRL' AND t.kind IN ('expense', 'income', 'transfer') AND t.cartao_id IS NULL"
            " AND t.occurred_on BETWEEN ?1 AND ?2 AND NOT EXISTS (SELECT 1 FROM conciliacoes c WHERE c.transaction_id = t.id)"
            " ORDER BY t.id",
            first - timedelta(days=AROUND),
            last + timedelta(days=AROUND),
        )
        its, only_alike = [], []
        for row in rows:
            if row["id"] in move.isnt or not near(cents, row["amount_cents"]):
                continue
            exact = row["amount_cents"] == cents and first - timedelta(days=SLOWEST) <= row["occurred_on"] <= last  # fmt: skip
            fits = self._fits(row, move, outs, into, contas)
            if fits and not exact and not any(self._r._is_covered(one.conta, row["occurred_on"]) for one in there):  # fmt: skip
                # No extrato would show it, so it is another one, unless only its amount or its day was told wrong (Reconciling._item).
                if row["amount_cents"] == cents or first - timedelta(days=SLOWEST) <= row["occurred_on"] <= last:  # fmt: skip
                    only_alike.append(row)
            elif fits:
                # Of cash and of an investment nothing says whose it is, so another amount is only like it.
                (its if exact or move.what == "ours" else only_alike).append(row)
            elif fits is None and exact and move.what != "cash":
                only_alike.append(row)
        return its, only_alike

    def _fits(
        self, row: Row, move: _Move, outs: set[int], into: set[int], contas: Mapping[int, Conta]
    ) -> bool | None:
        """Is it this one? None: it may be, and nothing says so but its amount."""
        in_cash = row["method"] == "cash"
        about_cash = "cash" in (bankwords.apart(row["description"], ()), bankwords.apart(row["counterparty"], ())) or normalize(row["counterparty"]) == "dinheiro"  # fmt: skip

        def may_be(name: str, those: set[int]) -> bool:
            """The conta that a person said has to be one of those. One that nheww filled in is of the same person as one."""
            conta = row[f"{name}_id"]
            if conta is None or not those or conta in those:
                return True
            whose = contas[conta].owners
            return bool(row[f"{name}_filled"]) and any(whose & contas[one].owners for one in those)

        if paying.told_so(row):
            return False
        if row["kind"] == "transfer":
            if (move.what == "cash") != (in_cash or about_cash):
                return False
            if move.what == "invested" and self._store.called(row["counterparty"]) is not None:
                return False
            if move.what != "ours":
                return may_be("conta", outs) and may_be("to_conta", into)
            known = row["conta_id"] is not None or row["to_conta_id"] is not None
            if known or _is_about(row, [contas[one] for one in into]):
                # The bank knows better than who told it, but it may be another one too.
                return (may_be("conta", outs) and may_be("to_conta", into)) or None
            return None
        if in_cash or not Facts(row["kind"], row["method"], None, None, None).has_conta:
            return False  # what is told as paid in cash is on no extrato
        if row["purchase_id"] is not None and self._store.kind_stays(row["id"]):
            return False  # in parcelas
        mine, theirs = (outs, into) if row["kind"] == "expense" else (into, outs)
        if not may_be("conta", mine):
            return False
        if move.what == "cash":
            return about_cash and (row["kind"] == "expense") == (move.out is not None)
        if move.what == "invested" and (
            bankwords.apart(row["description"], ()) == "invested"
            or bankwords.apart(row["counterparty"], ()) == "invested"
        ):
            return (row["kind"] == "expense") == (move.out is not None)
        if move.what == "ours" and _is_about(row, [contas[one] for one in theirs]):
            return True
        # Another movimento may be it all the same, so only one that went the same way.
        here = move.out if row["kind"] == "expense" else move.into
        if here is None or (move.points > 0 and move.out and move.into):
            return False
        how = bankwords.method(here.text)
        if row["method"] == "debit_card" or (how and row["method"] in ("pix", "ted", "boleto") and row["method"] != how):  # fmt: skip
            return False
        return None

    # --- doing it ---------------------------------------------------------------------------------------------------

    def settle(self, number: int, left: Sequence[Seen], found: Found, *, most: int) -> int:
        """-> how many movimentos were settled, or are asked about from now on."""
        contas = self.contas()
        by_id = {each.id: each for each in left}
        done = 0
        for move in found.moves:
            if done >= most:
                return done
            if self._settle(number, move, by_id, contas, found):
                # One that people told is of one movimento, so the next is looked at anew.
                return done + 1
        for one in sorted(found.unsure):
            done += self._ask(by_id[one], Doubt("ours"), found.unsure[one])
        return done

    def settle_now(self, number: int, left: Sequence[Seen]) -> None:
        """What an answer decided for the other side too. Each of them is asked about already, so this asks nothing new."""
        while left and self.settle(number, left, self.look(left), most=1):
            left = self._r.left(number)

    def _ask(self, each: Seen, doubt: Doubt, waits_for: int | None = None) -> bool:
        """`waits_for`: the movimento whose question has to be answered first. -> was it not asked yet?"""
        if each.doubt is not None:
            return False
        self._r._wait(each, doubt, waits_for)
        return True

    def _settle(
        self,
        number: int,
        move: _Move,
        by_id: Mapping[int, Seen],
        contas: Mapping[int, Conta],
        found: Found,
    ) -> bool:
        new = [by_id[one.id] for one in move.new]
        if move.half is not None and move.half.entry is None:
            for one in new:
                self._r._keep(one.id, None, "program", None, saving=move.half.saving)
            return True
        its, only_alike = self._told(move, contas)
        of_half = move.half.entry if move.half else None
        entry = of_half
        many = len(its) + (of_half is not None)
        if len({row["kind"] for row in [*its, *([of_half] if of_half else [])]}) > 1 and many > move.equal:  # fmt: skip
            return self._twice(move, [*([of_half] if of_half else []), *its], by_id)
        if entry is None and its:
            entry = _nearest(its, move)
            if entry is None:
                bank = contas[new[0].conta].bank if move.what == "invested" else None
                return self._which(new, its, bank)
        if entry is None:
            only_alike = [row for row in only_alike if move.what == "invested" or not self._is_of_another(row, new, by_id)]  # fmt: skip
            others = {row["id"] for other in found.moves if other is not move for row in self._told(other, contas)[0]} if only_alike else set()  # fmt: skip
            only_alike = [row for row in only_alike if row["id"] not in others]
            entry = _with_one_wrong_conta(only_alike, move)
            if only_alike and entry is None:
                bank = contas[new[0].conta].bank if move.what == "invested" else None
                return self._which(new, only_alike, bank)
            if entry is None and move.what != "cash" and (one := next((one for one in new if self._r._expects(one)), None)):  # fmt: skip
                return self._as_the_casa_counts_it(number, one, [each for each in new if each is not one])  # fmt: skip
            if entry is None:
                again = self._r._as_before(new[0]) if len(new) == 1 else None
                if again is not None and move.what != "invested":
                    self._r._add(number, new[0], again, "program")
                else:
                    self._record(number, move, new, contas)
                return True
        self._put_right(number, move, new, entry, contas)
        return True

    def _as_the_casa_counts_it(self, number: int, one: Seen, others: Sequence[Seen]) -> bool:
        """It is a gasto or a receita that they expect every month, and so it stays."""
        done = one.doubt is None and self._r._as_expected(number, one)
        made = self._db.value("SELECT transaction_id FROM conciliacoes WHERE movimento_id = ?1", one.id)  # fmt: skip
        for other in others:
            if made is None:
                done = self._ask(other, Doubt("ours"), one.id) or done
            else:
                self._r._keep(other.id, made, "program", None)
        return done

    def _which(self, new: Sequence[Seen], may_be: Sequence[Row], party: str | None) -> bool:
        """People say whether it is one of these. The other side waits for that."""
        doubt = Doubt("which", tuple(row["id"] for row in may_be), party)
        return self._ask_about(new, doubt)

    def _ask_about(self, new: Sequence[Seen], doubt: Doubt) -> bool:
        """One question about the sides of a transferência: of the one that is asked about already, or of the first. The others wait for it."""
        there = [each for each in new if each.doubt and waiting(self._db, each.doubt).why == doubt.why]  # fmt: skip
        asked = (there or new)[0]
        done = self._ask(asked, doubt)
        for other in new:
            if other is not asked:
                done = self._ask(other, Doubt("ours"), asked.id) or done
        return done

    def _is_of_another(self, row: Row, new: Sequence[Seen], by_id: Mapping[int, Seen]) -> bool:
        """Is there another movimento that it may be just as well?"""
        ours = {one.id for one in new}
        way = -1 if row["kind"] == "expense" else 1
        return any(
            each.id not in ours
            and each.cents == way * row["amount_cents"]
            and timedelta(0) <= each.day - row["occurred_on"] <= timedelta(days=SLOWEST)
            and row["id"] not in each.isnt
            and (bankwords.resemble(each.text, row["counterparty"]) or not self._names_ours(each))
            for each in by_id.values()
        )

    def _names_ours(self, each: Seen) -> bool:
        contas = self.contas()
        return sides.whose(each.text, contas[each.conta], contas.values()) is not None

    def _twice(self, move: _Move, told: Sequence[Row], by_id: Mapping[int, Seen]) -> bool:
        """Two people told it, each their side. The one it is to be is the first in the question."""
        new = [by_id[one.id] for one in move.new]
        told = sorted(told, key=lambda row: (not (move.half and row["id"] == move.half.entry["id"]), row["kind"] != "transfer", row["kind"] != "expense", row["id"]))  # type: ignore[index]  # fmt: skip
        doubt = Doubt("twice", tuple(row["id"] for row in told[:2]))
        return self._ask_about(new[::-1], doubt)  # the one that came in, when both are here

    def refuse(self, movimento: int, entry: int, left: Sequence[Seen]) -> None:
        """A person says that this lançamento is another one: neither side of that transferência is it."""
        its = {movimento}
        for move in self.look(left).moves:
            if movimento in (new := {one.id for one in move.new}):
                its = new
        self._db.run(
            "UPDATE pending_entries SET not_these = (SELECT json_group_array(value) FROM"
            " (SELECT value FROM json_each(not_these) UNION SELECT ?2)) WHERE movimento_id IN (SELECT value FROM json_each(?1))",
            sorted(its),
            entry,
        )

    # --- what is written ------------------------------------------------------------------------------------------------

    def again(self, number: int, each: Seen, new: New) -> bool:
        """People said of these words of the bank before that it is that. -> had somebody told this one, or does another extrato have it?"""
        if new.kind != "transfer" or new.cartao is not None:
            return False
        with self._db.transaction():
            self._r._wait(each, Doubt("ours"))
            doubt = next(one for one in all_waiting(self._db, number) if one.movimento == each.id)
            if self.said(number, doubt, new, None) is not None:
                return True
            self._db.run("DELETE FROM pending_entries WHERE id = ?1", doubt.id)
            return False

    def said(self, number: int, doubt: Waiting, new: New, person: int | None) -> int | None:
        """A person says that it went to, or came from, another conta. -> the lançamento that somebody had told of it, now that; None: nobody had; ASKS: two had, and people are asked about that now."""
        if new.cartao is not None:
            return None
        contas = self.contas()
        side = Side(doubt.movimento, doubt.day, doubt.cents, doubt.conta, doubt.text)
        out, into = (side, None) if doubt.cents < 0 else (None, side)
        what: What = "cash" if new.method == "cash" else "ours"
        others = frozenset({new.other} if new.other else {n for n, c in contas.items() if c.live and n != doubt.conta})  # fmt: skip
        move = _Move(what, out, into, others=others, guess=new.other, isnt=doubt.isnt)
        its, _ = self._told(move, contas)
        if len({row["kind"] for row in its}) > 1:
            two = sorted(its, key=lambda row: (row["kind"] != "transfer", row["kind"] != "expense", row["id"]))[:2]  # fmt: skip
            draft = doubt.draft | {"to_or_from": new.other or 0}
            self._r._ask_instead(replace(doubt, why="twice", may_be=tuple(row["id"] for row in two), draft=draft))  # fmt: skip
            return ASKS
        if (entry := _nearest(its, move)) is None:
            half = self._half_at(side, new.other, doubt) if new.other else None
            if half is None:
                return None
            entry = half.entry
            assert entry is not None  # noqa: S101 - it is a transferência
            move = replace(move, half=half, out=out or half.side, into=into or half.side)
        self._store.settle_pending(doubt.id, "recorded", person, None, entry["id"])
        self._correct(number, move, entry, contas, person, said=new.other is not None)
        by: SaidBy = "program" if person is None else "person"
        self._r._keep(doubt.movimento, entry["id"], by, self._r._last_change(entry["id"]))
        return entry["id"]

    def _half_at(self, side: Side, other: int, doubt: Waiting) -> _Half | None:
        """The transferência that only the extrato of that other conta has yet, and that may be this one."""
        fitting = [
            half
            for half in self._halves([doubt])
            if half.entry is not None
            and half.entry["kind"] == "transfer"
            and half.side.conta == other
            and half.entry["id"] not in doubt.isnt
            and (sides.fit(side, half.side) if side.cents < 0 else sides.fit(half.side, side))
            and (
                _other_side(half.entry, half.side.cents) in (None, side.conta)
                or _is_filled(half.entry, half.side.cents)
            )
        ]
        return min(
            fitting,
            key=lambda half: (abs((half.side.day - side.day).days), half.side.id),
            default=None,
        )

    def _record(self, number: int, move: _Move, new: Sequence[Seen], contas: Mapping[int, Conta]) -> None:  # fmt: skip
        """Nobody told it."""
        there = move.out or move.into
        assert there is not None  # noqa: S101 - it has a side
        out = contas[move.out.conta] if move.out else None
        into = contas[move.into.conta] if move.into else None
        guess = contas[move.guess] if move.guess is not None else None
        text = there.text
        method = next((how for one in (move.out, move.into) if one and (how := bankwords.method(one.text))), "unknown")  # fmt: skip
        if move.what == "cash":
            party, method = CASH, "cash"
            what = "Saque" if move.out else "Depósito em dinheiro"
        elif move.what == "invested":
            own = contas[there.conta]
            party, what = own.bank, _invested(text, there.cents, own)
        else:
            party, what = self._receiver(move, out or guess, into or guess, text), BETWEEN
        named = {one for n in move.others for one in contas[n].owners if contas[n].owners}
        payers = out.owners if out else guess.owners if guess else frozenset(named)
        if move.what != "ours":
            payers = contas[there.conta].owners
        entry = self._store.add(
            kind="transfer",
            amount=Decimal(abs(there.cents)) / 100,
            currency="BRL",
            occurred_on=there.day,
            description=what,
            counterparty=party,
            method=method,
            user_id=next(iter(payers)) if len(payers) == 1 else None,
            conta_id=(out or (guess if into else None)) and (out or guess).id,  # type: ignore[union-attr]
            to_conta_id=(into or (guess if out else None)) and (into or guess).id,  # type: ignore[union-attr]
            guessed=set() if guess is None else {"conta" if into else "to_conta"},
            conferencia=number,
        )
        change = self._r._last_change(entry["id"])
        for each in new:
            self._r._keep(each.id, entry["id"], "program", change)

    def _receiver(self, move: _Move, out: Conta | None, into: Conta | None, text: str) -> str:
        """Where the money went, as people call that: Bruno, or the name of a conta. The names of holders are for people alone, so what
        the bank wrote stands for somebody without a login."""
        if into is not None:
            [person, *others] = [self._db.value("SELECT name FROM users WHERE id = ?1", one) for one in sorted(into.owners)]  # fmt: skip
            theirs = not into.registered or any(_first(name) == _first(person) for name in into.names)  # fmt: skip
            if not others and theirs and (out is None or not out.owners & into.owners):
                return person
            return into.name
        name = bankwords.name(text)
        if name is None or bankwords.apart(text, ()) == "ours":
            return SOMEWHERE
        person = self._store.called(normalize(name).split()[0])
        return self._db.value("SELECT name FROM users WHERE id = ?1", person) if person else name

    def _put_right(
        self, number: int, move: _Move, new: Sequence[Seen], entry: Row, contas: Mapping[int, Conta]
    ) -> None:
        if entry["kind"] != "transfer" and self._store.kind_stays(entry["id"]):
            # It is in parcelas, or what a fixo came to: people made it that, and only the movimentos are linked to it.
            for each in new:
                [told] = [one for one in [self._r._one_of(_entered(_side(each)), entry["id"])] if one] or [None]  # fmt: skip
                if told is not None and told.cents * each.cents > 0:
                    self._r._link(number, _entered(_side(each)), told, "program")
                else:
                    self._r._keep(each.id, entry["id"], "program", None)
            return
        self._correct(number, move, entry, contas, None)
        change = self._r._last_change(entry["id"])
        for each in new:
            self._r._keep(each.id, entry["id"], "program", change)

    def _correct(
        self, number: int, move: _Move, entry: Row, contas: Mapping[int, Conta], by: int | None, *, said: bool = False
    ) -> None:  # fmt: skip
        out, into = move.out, move.into
        changes: dict[str, Any] = {}
        guessed = set()
        told_as = entry["kind"]
        if told_as != "transfer":
            changes |= {"kind": "transfer", "category_ids": []}
            if move.what == "cash":
                changes["method"] = "cash"
        for side, name in ((out, "conta"), (into, "to_conta")):
            # Of a gasto the conta it left is there, and of a receita the one it reached.
            had = entry["conta_id"] if (told_as == "income") == (name == "to_conta") else None
            filled = bool(entry["conta_filled"])
            if told_as == "transfer":
                had, filled = entry[f"{name}_id"], bool(entry[f"{name}_filled"])
            if side is not None:
                changes[f"{name}_id"] = side.conta
            elif said or (had is None or filled):
                if move.guess is not None:
                    changes[f"{name}_id"] = move.guess
                    if not said:
                        guessed.add(name)
                elif told_as != "transfer" or move.others:
                    changes[f"{name}_id"] = had if had in move.others else None
                    guessed |= {name} if had in move.others else set()
            elif told_as != "transfer":
                changes[f"{name}_id"] = had
        if changes.get("conta_id") is not None and changes.get("conta_id") == changes.get("to_conta_id"):  # fmt: skip
            changes["conta_id" if out is None else "to_conta_id"] = None
        there = out or into
        assert there is not None  # noqa: S101 - it has a side
        if abs(there.cents) != entry["amount_cents"]:
            changes["amount"] = Decimal(abs(there.cents)) / 100
        left = contas[changes["conta_id"]] if changes.get("conta_id") else None
        if told_as == "income":
            reached = contas[changes["to_conta_id"]] if changes.get("to_conta_id") else None
            if move.what == "ours":
                changes["counterparty"] = self._receiver(move, left, reached, there.text)
            elif move.what == "cash":
                changes["counterparty"] = CASH
        if left is not None and move.what == "ours" and entry["user_id"] not in left.owners and len(left.owners) == 1:  # fmt: skip
            changes["user_id"] = next(iter(left.owners))
        day = self._day(move, entry)
        moves = day != entry["occurred_on"]
        self._store.correct(
            entry["id"],
            changes,
            day=day if moves else None,
            time="none" if moves else None,  # the hour was of the other day
            guessed=guessed,
            conferencia=number,
            by=by,
        )

    def _day(self, move: _Move, entry: Row) -> date:
        """The day it left, by the bank, or the one that was told when the bank may have been slow."""
        told: date = entry["occurred_on"]
        if move.out is None:
            assert move.into is not None  # noqa: S101 - it has a side
            return happened(_entered(move.into), told)
        if move.half is not None and move.half.side.id == move.out.id:
            return told  # it was put right then
        only_banks = self._db.value(
            "SELECT NOT EXISTS (SELECT 1 FROM entry_changes WHERE transaction_id = ?1"
            " AND ((done = 'registrado' AND conferencia_id IS NULL) OR done = 'atualizado'))",
            entry["id"],
        )
        return move.out.day if only_banks else happened(_entered(move.out), told)


# --- small things ------------------------------------------------------------------------------------------------------


def _first(name: str) -> str:
    return (normalize(name).split() or [""])[0]


def _is_salary(each: Seen) -> bool:
    return each.cents > 0 and bankwords.salary(each.text)


def _side(each: Seen) -> Side:
    return Side(each.id, each.day, each.cents, each.conta, each.text)


def _entered(side: Side) -> Entered:
    return Entered(side.id, side.day, side.cents, side.conta)


def _kind_of(move: _Move) -> tuple[Any, ...]:
    [one] = move.new
    return move.what, one.conta, one.cents, one.day, move.others


def _other_side(entry: Mapping[str, Any], cents: int) -> int | None:
    """Of a transferência whose movimento has these cents: the conta on the other side."""
    return entry["to_conta_id"] if cents < 0 else entry["conta_id"]


def _is_filled(entry: Mapping[str, Any], cents: int) -> bool:
    return bool(entry["to_conta_filled"] if cents < 0 else entry["conta_filled"])


def _is_about(entry: Mapping[str, Any], contas: Iterable[Conta]) -> bool:
    """Is its contraparte whoever has one of these contas, or the conta itself?"""
    party = set(bankwords.words(entry["counterparty"])) - bankwords.COMMON
    return any(
        any(bankwords.resemble(entry["counterparty"], name) for name in conta.names)
        or (party and party <= set(bankwords.words(conta.name)))
        for conta in contas
    )


def _nearest(told: Collection[Row], move: _Move) -> Row | None:
    """The one with the very amount, and then the very day. None: there is none, or two that are not the same."""
    there = move.out or move.into
    assert there is not None  # noqa: S101 - it has a side
    exact = [row for row in told if row["amount_cents"] == abs(there.cents)]
    for some in (exact, list(told)):
        if not some:
            continue
        # As many as there are movimentos: which is which changes nothing.
        gap = {row["id"]: abs((there.day - row["occurred_on"]).days) for row in some}
        nearest = [row for row in some if gap[row["id"]] == min(gap.values())]
        same = len({(row["kind"], row["counterparty_id"], row["description"], frozenset(row["category_ids"]), row["user_id"], row["notes"]) for row in nearest}) == 1  # fmt: skip
        return nearest[0] if same or len(some) <= move.equal else None
    return None


def _with_one_wrong_conta(told: Sequence[Row], move: _Move) -> Row | None:
    """A transferência that was told with one of the two contas that the bank has, and with another one for the other. The extrato of the first has
    only this movimento for it, so it is the same."""
    if not (move.out and move.into and move.points > 0 and move.equal == 1 and len(told) == 1):
        return None
    [row] = told
    right = [row["conta_id"] == move.out.conta, row["to_conta_id"] == move.into.conta]
    return row if row["kind"] == "transfer" and any(right) else None


def _kept_at(own: Conta, text: str, contas: Iterable[Conta]) -> set[int]:
    """The contas at the same bank, of the same people, that money for an investment goes to, or comes from."""
    said = bankwords.words(text)
    there = [
        one
        for one in contas
        if one.id != own.id
        and one.live
        and banks.same(one.bank, own.bank)
        and one.owners & own.owners
        and (one.kind == "checking") == (own.kind != "checking")
    ]
    kind = "savings" if "poupanca" in said else "investment"
    return {one.id for one in there if one.kind == kind} or {one.id for one in there}


def _invested(text: str, cents: int, own: Conta) -> str:
    said = " ".join(bankwords.words(text))
    if "resg" in said or "retirad" in said:
        return "Resgate"
    if "aplic" in said or "guardad" in said or "reservad" in said:
        return "Aplicação"
    return "Resgate" if (cents > 0) == (own.kind == "checking") else "Aplicação"
