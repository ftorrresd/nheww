"""Parcelas on the fatura of a cartão: which purchase each is of, what is recorded when nobody told it, and what is asked of one that did not come.

**What a line says.** "LOJA LUA 3/10" with an amount is one parcela, and its amount is that one's. The day printed is the one of the purchase, months before, with
most banks, and the one of the parcela itself with some (`Line.bought`). The fatura it is on says the month it counts in: the first parcela was on the fatura
so many months before, and every day is worked out from there (`begins`).

**Which purchase it is of** (`_fit`). One in as many parcelas, of that cartão as far as anybody said, of which that parcela is on no fatura yet, and which has it on this fatura or on
the one beside it. It surely is with the same shop and nearly the same amount. With another shop, only when the amount is the same but for the cents that do not divide, the fatura is the
expected one, the day is about the same, and there is no other. Each parcela is one line at most, so two equal purchases stay two. What is not sure goes to the model and to people,
like anything else that may be told already (`candidates`).

What was told without parcelas may be the whole purchase ("3.000 na Loja Lua"), and is divided then. It may be one parcela of it, or a purchase in another number of them: only a person says that.

**When nobody told it**, that parcela and those after it are recorded, each with the amount on the fatura. The earlier ones come with their own faturas, if somebody sends them.
Of a purchase on several faturas of one conferência only the earliest is asked about (`leader`): the others are found in it.

**One that is not there** (`look_for_missing`): a closed fatura that was read whole should have the parcelas of its month. People say of each that is not on it whether it is still to come,
was paid before, or will not come because the purchase was cancelled. Until they do nothing changes.

Everything is written through the store with the number of the conferência, by which it is undone (undoing.py).
"""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Callable, Collection, Iterable, Sequence
from dataclasses import dataclass, field
from datetime import date, timedelta
from decimal import Decimal
from functools import cached_property
from statistics import median_low
from typing import Any, Literal

from . import bankwords, cardwords, faturas
from .cartoes import Cartao, Cartoes
from .comparing import AROUND, SLOWEST, Entered, Told, like, near
from .conferencias import NOT_COME, Seen, Waiting, cartao_of
from .conferencias import one as conferencia
from .parcelas import Parcela, Plan, begun, day_of
from .previstos import months_after
from .settling import Candidate
from .store import Store

MOST_MONTHS = 6  # faturas offered as the one on which a parcela was paid before
PART = 0.6  # what is paid ahead costs at least so much of what was left

How = Literal["parcela", "whole", "one", "other"]
# Excludes parcelas together for a conferência, as whoever tapped (exclusion.py).
Exclude = Callable[[Collection[int], int], None]


class NeedsTap(Exception):
    """Something is to be excluded, which nobody does but with a tap."""


@dataclass(frozen=True)
class Line:
    """A parcela on a fatura."""

    id: int  # the movimento
    number: int
    count: int
    cents: int  # above zero
    day: date
    month: str  # of the fatura
    cartao: Cartao
    called: str
    isnt: frozenset[int] = frozenset()

    @property
    def bought(self) -> bool:
        """Is its day the one of the purchase? It is, when it is before the days of this fatura."""
        return self.number == 1 or self.day < self.cartao.closing(months_after(self.month, -1))

    @property
    def begins(self) -> tuple[str, int]:
        return begins(self.cartao, self.month, self.number, self.day, bought=self.bought)

    @property
    def begins_on(self) -> date:
        return day_of(*self.begins, 1)

    def far(self, told: date) -> int:
        """How many days the purchase that was told is from the one the bank has. Where the bank does not say its day, the fatura of the first parcela has to be the same."""
        first = months_after(self.month, 1 - self.number)
        if not self.bought and self.cartao.month_of(told) == first:
            return 0
        return abs(told - self.begins_on).days


def begins(cartao: Cartao, month: str, number: int, day: date, *, bought: bool) -> tuple[str, int]:
    """The month and the day of the month of the first parcela, when parcela `number` is on the fatura of `month`: the day that the bank says, if with it
    the first one falls on the right fatura, and otherwise the same day in the month beside it."""
    first = months_after(month, 1 - number)
    said = begun(day, 1 if bought else number)
    for step in (0, -1, 1, -2, 2):
        there = months_after(said[0], step)
        if cartao.month_of(day_of(there, said[1], 1)) == first:
            return there, said[1]
    return begun(cartao.closing(first) - timedelta(days=1), 1)


@dataclass(frozen=True)
class Row:
    id: int
    number: int
    cents: int
    day: date
    out: bool  # excluded
    settled: bool  # a fatura has it


@dataclass(frozen=True)
class Purchase:
    """One in parcelas, as the ledger has it."""

    id: int
    count: int
    month: str
    day_of_month: int
    rows: tuple[Row, ...]
    party: str
    description: str
    category: str | None
    method: str
    person: str | None
    cartao: int | None
    had_more: bool  # some of its parcelas were erased
    called: frozenset[str] = frozenset()  # what the bank calls it
    days: frozenset[date] = frozenset()  # the day of the purchase, as the bank says it
    on: frozenset[str] = frozenset()  # the faturas that have one of its parcelas

    def row(self, number: int) -> Row | None:
        those = [one for one in self.rows if one.number == number]
        return min(those, key=lambda one: one.out, default=None)

    @cached_property
    def there(self) -> tuple[Row, ...]:
        return tuple(one for one in self.rows if not one.out)

    @property
    def begun(self) -> date:
        return day_of(self.month, self.day_of_month, 1)

    def on_fatura(self, cartao: Cartao, number: int) -> str:
        """The month of the fatura that should have this parcela. One that is not recorded goes by the nearest that is."""
        near_it = min(self.rows, key=lambda one: abs(one.number - number))
        planned = day_of(self.month, self.day_of_month, near_it.number)
        month = (
            months_after(cartao.month_of(self.begun), near_it.number - 1)
            if near_it.day == planned
            else cartao.month_of(near_it.day)
        )
        return months_after(month, number - near_it.number)


@dataclass(frozen=True)
class Fit:
    """What a line may be, and how."""

    how: How
    entry: int  # the parcela, or another one of a purchase that does not have it; or the lançamento
    cents: int  # what one parcela of it comes to
    day: date
    sure: bool
    rank: tuple[Any, ...] = ()
    purchase: Purchase | None = None
    row: Row | None = None
    same_shop: bool = False
    surplus: tuple[int, ...] = ()  # the parcelas it has too many


@dataclass(frozen=True)
class Ahead:
    """What is left of a purchase, which a line may pay at once."""

    purchase: Purchase
    rows: tuple[Row, ...]


@dataclass(frozen=True)
class _Plain:
    """A lançamento without parcelas."""

    id: int
    cents: int
    day: date
    party: str
    raw: Any = field(compare=False)


class InParcelas:
    def __init__(self, store: Store) -> None:
        self._store, self._db = store, store.db

    # --- the lines, and what the ledger has ---------------------------------------------------------------

    def _cartao(self, number: int) -> Cartao:
        return Cartoes(self._store).ever(number)

    def line(self, one: Entered) -> Line:
        cartao, parcela = cartao_of(one.conta), one.parcela
        assert cartao is not None and parcela is not None and one.month is not None  # noqa: S101, PT018 - is_one
        return Line(one.id, *parcela, abs(one.cents), one.day, one.month, self._cartao(cartao), one.called, one.isnt)  # fmt: skip

    def day(self, each: Seen | Waiting) -> date:
        """When it counts: of a parcela, its own day and not the one of the purchase."""
        cartao = cartao_of(each.conta)
        if each.parcela is None or cartao is None or each.month is None:
            return each.day
        its = self._cartao(cartao)
        bought = each.parcela[0] == 1 or each.day < its.closing(months_after(each.month, -1))
        return day_of(*begins(its, each.month, each.parcela[0], each.day, bought=bought), each.parcela[0])  # fmt: skip

    def _purchases(self, cartao: Cartao, count: int | None = None) -> list[Purchase]:
        """Those that may be on this cartão."""
        rows: dict[int, list[Any]] = defaultdict(list)
        for row in self._db.rows(
            "SELECT t.*, q.parcelas, q.month, q.day_of_month, q.former, p.name AS party, c.name AS category, u.name AS person FROM transactions t"
            " JOIN purchases q ON q.id = t.purchase_id JOIN counterparties p ON p.id = t.counterparty_id"
            " LEFT JOIN categories c ON c.id = t.category_id LEFT JOIN users u ON u.id = t.user_id"
            " WHERE q.parcelas > 1 AND (?2 IS NULL OR q.parcelas = ?2) AND t.kind = 'expense' AND t.currency = 'BRL'"
            " AND (t.cartao_id = ?1 OR (t.cartao_id IS NULL AND t.method IN ('credit_card', 'unknown'))) ORDER BY q.id, t.parcela, t.id",
            cartao.id,
            count,
        ):
            rows[row["purchase_id"]].append(row)
        seen: dict[int, list[Any]] = defaultdict(list)
        for row in self._db.rows(
            "SELECT t.purchase_id, t.id, m.occurred_on, m.called, m.parcela, e.month FROM transactions t JOIN conciliacoes c ON c.transaction_id = t.id"
            " JOIN movimentos m ON m.id = c.movimento_id JOIN extratos e ON e.id = m.extrato_id"
            f" WHERE t.purchase_id IS NOT NULL AND m.cents < 0 AND e.month IS NOT NULL AND NOT {faturas.LEFT}"
        ):
            seen[row["purchase_id"]].append(row)
        found = []
        for number, its in rows.items():
            bank, first = seen[number], its[0]
            settled = {one["id"] for one in bank}
            said = next((one for one in its if one["status"] == "confirmed"), first)
            found.append(
                Purchase(
                    id=number,
                    count=first["parcelas"],
                    month=first["month"],
                    day_of_month=first["day_of_month"],
                    rows=tuple(
                        Row(r["id"], r["parcela"], r["amount_cents"], r["occurred_on"], r["status"] != "confirmed", r["id"] in settled)
                        for r in its
                    ),  # fmt: skip
                    party=said["party"],
                    description=said["description"],
                    category=said["category"],
                    method=said["method"],
                    person=said["person"],
                    cartao=said["cartao_id"],
                    had_more=bool(first["former"]),
                    called=frozenset(one["called"] for one in bank if one["called"]),
                    days=frozenset(
                        one["occurred_on"]
                        for one in bank
                        if one["parcela"] is not None
                        and (one["parcela"] == 1 or one["occurred_on"] < cartao.closing(months_after(one["month"], -1)))
                    ),
                    on=frozenset(one["month"] for one in bank),
                )
            )  # fmt: skip
        return found

    def _plain(self, line: Line) -> list[_Plain]:
        """What was told without parcelas, is on no fatura, and is of about the days of this purchase or of this parcela."""
        first = line.begins_on
        cycle = months_after(line.month, 1 - line.number)
        since, until = (first, first) if line.bought else (line.cartao.closing(months_after(cycle, -1)), line.cartao.closing(cycle))  # fmt: skip
        own = day_of(*line.begins, line.number)
        return [
            _Plain(row["id"], row["amount_cents"], row["occurred_on"], row["party"], row)
            for row in self._db.rows(
                "SELECT t.*, p.name AS party, c.name AS category, u.name AS person FROM transactions t JOIN counterparties p ON p.id = t.counterparty_id"
                " LEFT JOIN purchases q ON q.id = t.purchase_id LEFT JOIN categories c ON c.id = t.category_id LEFT JOIN users u ON u.id = t.user_id"
                " WHERE t.status = 'confirmed' AND t.kind = 'expense' AND t.currency = 'BRL' AND COALESCE(q.parcelas, 1) = 1"
                " AND t.method IN ('credit_card', 'unknown') AND (t.cartao_id IS NULL OR t.cartao_id = ?1)"
                " AND (t.occurred_on BETWEEN ?2 AND ?3 OR t.occurred_on BETWEEN ?4 AND ?5)"
                " AND NOT EXISTS (SELECT 1 FROM conciliacoes c JOIN movimentos m ON m.id = c.movimento_id JOIN extratos e ON e.id = m.extrato_id"
                f" WHERE c.transaction_id = t.id AND NOT {faturas.LEFT}) ORDER BY t.id",
                line.cartao.id,
                since - timedelta(days=AROUND),
                until + timedelta(days=AROUND),
                min(own, line.cartao.closing(months_after(line.month, -1)))
                - timedelta(days=AROUND),  # fmt: skip
                max(own, line.cartao.closing(line.month)),
            )
            if row["id"] not in line.isnt
        ]

    # --- which purchase it is of ----------------------------------------------------------------------------

    def fits(self, line: Line) -> list[Fit]:
        """All that it may be, the likeliest first."""
        purchases = self._purchases(line.cartao)
        found = [fit for one in purchases if one.count == line.count and (fit := _fit(line, one))]
        found += [fit for one in purchases if one.count != line.count and (fit := _other(line, one))]  # fmt: skip
        found += [fit for one in self._plain(line) if (fit := _told_plain(line, one))]
        return sorted(found, key=lambda one: one.rank)

    def out(self, line: Line) -> int | None:
        """The parcela that this one is and that a person excluded."""
        for one in self._purchases(line.cartao, line.count):
            row = one.row(line.number)
            if (
                row is not None
                and row.out
                and not row.settled
                and _is_shop(line.called, one)
                and near(line.cents, row.cents)
                and _apart(one.on_fatura(line.cartao, line.number), line.month) <= 1
            ):
                return row.id
        return None

    def sure(self, lines: Iterable[Entered]) -> list[tuple[Entered, Fit]]:
        """Each with the purchase that it surely is of: one line to a purchase. What is found may settle more, so it is asked again after."""
        ways: list[tuple[tuple[Any, ...], int, Entered, Fit]] = []
        by_shop: set[int] = set()
        others: dict[int, list[Fit]] = {}
        wanted: dict[int, int] = defaultdict(int)
        there = {one.id: one for one in lines}
        for one in there.values():
            found = self.fits(self.line(one))
            sure = [fit for fit in found if fit.sure]
            same = [fit for fit in sure if fit.same_shop]
            if same:
                by_shop.add(one.id)
                exact = [fit for fit in same if fit.rank[0] == 0]
                # Several, and of none the right amount: nobody knows which.
                if exact or len(same) == 1:
                    ways += [(fit.rank, one.id, one, fit) for fit in exact or same]
            else:
                others[one.id] = sure
                for fit in sure:
                    wanted[fit.entry] += 1
        for number, sure in others.items():
            if len(sure) == 1 and wanted[sure[0].entry] == 1:
                # After those whose shop says it.
                ways.append(((9, *sure[0].rank[1:]), number, there[number], sure[0]))
        pairs, taken, done = [], set(), set()
        for _, number, one, fit in sorted(ways, key=lambda way: way[:2]):
            its = fit.purchase.id if fit.purchase else -fit.entry
            if number not in done and its not in taken:
                pairs.append((one, fit))
                done.add(number)
                taken.add(its)
        return pairs

    def unnumbered(self, one: Entered) -> tuple[Line, Fit] | None:
        """A line of which the bank does not say that it is a parcela: the one that was told for this fatura, at the same shop, with that very amount."""
        cartao = cartao_of(one.conta)
        if cartao is None or one.cents > 0 or one.month is None or not one.called:
            return None
        its = self._cartao(cartao)
        found = []
        for each in self._purchases(its):
            for row in each.there:
                if (
                    not row.settled
                    and row.cents == -one.cents
                    and row.id not in one.isnt
                    and each.on_fatura(its, row.number) == one.month
                    and _is_shop(one.called, each)
                ):
                    line = Line(one.id, row.number, each.count, row.cents, row.day, one.month, its, one.called)  # fmt: skip
                    found.append((line, Fit("parcela", row.id, row.cents, row.day, True, (), each, row, True)))  # fmt: skip
        return found[0] if found else None

    def candidates(self, one: Entered) -> tuple[Candidate, ...]:
        """For the model, and for what is asked of people. Each stands for one parcela, and says what it was told as."""
        found = self.fits(self.line(one))
        seen = self._store.revisions({fit.entry for fit in found})
        return tuple(self._candidate(one, fit, seen.get(fit.entry)) for fit in found)

    def _candidate(self, one: Entered, fit: Fit, revision: int | None) -> Candidate:
        number = one.parcela[0] if one.parcela else 1
        if (its := fit.purchase) is not None:
            told_as = (
                f"installment {number} of {its.count}"
                if fit.how == "parcela"
                else f"told as a purchase in {its.count} installments"
            )
            facts = (its.party, its.description, its.category, its.method, its.person)
            party = 0
        else:
            row = self._db.row(
                "SELECT t.*, p.name AS party, c.name AS category, u.name AS person FROM transactions t JOIN counterparties p ON p.id = t.counterparty_id"
                " LEFT JOIN categories c ON c.id = t.category_id LEFT JOIN users u ON u.id = t.user_id WHERE t.id = ?1",
                fit.entry,
            )
            assert row is not None  # noqa: S101 - it was read just now
            told_as = f"told without installments, {row['amount_cents'] / 100:.2f}"
            told_as += " in all" if fit.how == "whole" else ""
            facts = (row["party"], row["description"], row["category"], row["method"], row["person"])  # fmt: skip
            party = row["counterparty_id"]
        party = party or self._db.value("SELECT counterparty_id FROM transactions WHERE id = ?1", fit.entry)  # fmt: skip
        counterparty, description, category, method, person = facts
        return Candidate(
            told=Told(fit.entry, fit.day, -fit.cents, frozenset({one.conta}), party, told_as),
            kind="expense",
            counterparty=counterparty,
            description=description,
            category=category,
            method=method,
            person=person,
            revision=revision,
            told_as=told_as,
            # That one parcela was told, or another number of them, only a person says.
            asks=fit.how in ("one", "other"),
        )

    # --- it is that one ----------------------------------------------------------------------------------------

    def settle(
        self,
        conferencia: int,
        line: Line,
        fit: Fit,
        changes: dict[str, Any],
        by: int | None = None,
        exclude: Exclude | None = None,
    ) -> int:
        """Put the purchase right, as far as this fatura says it. `changes`: the cartão and who uses it. -> the lançamento that is this parcela."""
        store = self._store
        if fit.how == "parcela":
            return self._settle_parcela(conferencia, line, fit, changes, by)
        # The day that was told stays, when the bank does not say another one.
        told = fit.how != "one" and not line.bought and not line.far(fit.day)
        begin = begun(fit.day, 1) if told else line.begins
        first = line.number if fit.how == "one" else 1
        if fit.surplus and exclude is None:
            raise NeedsTap
        if fit.surplus and exclude is not None:
            exclude(fit.surplus, conferencia)
        store.arrange(
            fit.entry,
            {
                number: (day_of(*begin, number), line.cents)
                for number in range(first, line.count + 1)
            },
            changes,
            plan=(line.count, *begin),
            number=first if fit.how != "other" else None,
            conferencia=conferencia,
            by=by,
        )
        return self._db.value(
            "SELECT id FROM transactions WHERE status = 'confirmed' AND parcela = ?2"
            " AND purchase_id = (SELECT purchase_id FROM transactions WHERE id = ?1)",
            fit.entry,
            line.number,
        )

    def _settle_parcela(
        self, conferencia: int, line: Line, fit: Fit, changes: dict[str, Any], by: int | None
    ) -> int:
        store, its = self._store, fit.purchase
        assert its is not None  # noqa: S101 - a parcela is of one
        begin, moved = self._moved(line, its)
        day = moved.get(line.number) or day_of(*begin, line.number)
        if line.number not in moved and fit.row is not None:
            day = fit.row.day
        # The others first, so that the last change is the one of this parcela.
        others = {n: (on, None) for n, on in moved.items() if n != line.number}
        others |= {
            one.number: (one.day, None)
            for one in its.there
            if one.number not in others and one.number != line.number and not one.settled
        }
        if others:
            store.arrange(
                fit.entry,
                others,
                changes,
                plan=(its.count, *begin),
                conferencia=conferencia,
                by=by,
                whole=True,
                always=False,
            )
        lacks = [
            number
            for number in range(line.number, line.count + 1)
            if its.row(number) is None and (number == line.number or not its.had_more)
        ]
        if lacks:
            shift = _apart_in_months(day_of(*begin, line.number), day)
            store.arrange(
                fit.entry,
                {number: (day_of(*begin, number + shift), line.cents) for number in lacks},
                changes,
                conferencia=conferencia,
                by=by,
                done="registrado",
            )
            if line.number in lacks:
                return self._db.value(
                    "SELECT id FROM transactions WHERE purchase_id = ?1 AND parcela = ?2 AND status = 'confirmed'",
                    its.id,
                    line.number,
                )
        assert fit.row is not None  # noqa: S101 - it does not lack
        if fit.row.cents != line.cents:
            changes = changes | {"amount": _reais(line.cents)}
        moves = day != fit.row.day
        store.correct(fit.row.id, changes, day=day if moves else None, time="none" if moves else None, conferencia=conferencia, by=by)  # fmt: skip
        return fit.row.id

    @staticmethod
    def _moved(line: Line, its: Purchase) -> tuple[tuple[str, int], dict[int, date]]:
        """When the purchase begins from now on, and the parcelas that get another day."""
        as_it_was = (its.month, its.day_of_month)
        expected = its.on_fatura(line.cartao, line.number)
        settled = [one for one in its.rows if one.settled]
        if not settled:
            slow = timedelta(0) <= line.day - its.begun <= timedelta(days=SLOWEST)
            if expected == line.month and (not line.bought or slow):
                return as_it_was, {}
            begin = line.begins
            return begin, {one.number: day_of(*begin, one.number) for one in its.there}
        by = _months(line.month) - _months(expected)
        if not by:
            return as_it_was, {}
        moved = {}
        for one in its.there:
            if one.number >= line.number and not one.settled:
                shift = _apart_in_months(day_of(*as_it_was, one.number), one.day) + by
                moved[one.number] = day_of(*as_it_was, one.number + shift)
        return as_it_was, moved

    # --- nobody told it -----------------------------------------------------------------------------------------

    def plan(self, line: Line) -> Plan:
        """This parcela and those after it, each with this amount."""
        begin = line.begins
        return Plan(
            line.count,
            *begin,
            tuple(
                Parcela(number, day_of(*begin, number), line.cents)
                for number in range(line.number, line.count + 1)
            ),
        )

    @staticmethod
    def leader(one: Seen, there: Sequence[Seen]) -> Seen | None:
        """The earliest parcela of the same purchase in this conferência that nobody settled: this one waits until that one is."""
        if one.parcela is None or one.month is None:
            return None
        number, count = one.parcela
        earlier = [
            each
            for each in there
            if each.parcela is not None
            and each.month is not None
            and each.parcela[1] == count
            and each.parcela[0] < number
            and (each.conta, each.called) == (one.conta, one.called)
            and near(each.cents, one.cents)
            and _months(one.month) - _months(each.month) == number - each.parcela[0]
        ]
        return min(earlier, key=lambda each: (each.parcela, each.id), default=None)

    def plan_of(self, one: Waiting) -> Plan | None:
        """What is to be recorded when a person says with the form what a parcela is; None: it is none."""
        if one.parcela is None or one.cents > 0 or one.conta > 0:
            return None
        return self.plan(self.line(Entered(one.movimento, one.day, one.cents, one.conta, one.called, one.isnt, one.month, one.parcela)))  # fmt: skip

    def unknown(self, entry: int) -> list[int]:
        """The first parcelas of a purchase that nobody told, and that came with the fatura of a later one."""
        first = self._db.value(
            "SELECT min(t.parcela) FROM transactions t WHERE t.purchase_id = (SELECT purchase_id FROM transactions WHERE id = ?1) AND NOT EXISTS"
            " (SELECT 1 FROM entry_changes h JOIN transactions o ON h.transaction_id = o.id OR h.purchase_id = o.purchase_id"
            " WHERE o.purchase_id = t.purchase_id AND h.done = 'registrado' AND h.conferencia_id IS NULL)",
            entry,
        )
        return list(range(1, first or 1))

    # --- paid at once ---------------------------------------------------------------------------------------------

    def ahead(self, each: Seen | Waiting) -> list[Ahead]:
        """The purchases of which this line may pay all that was left, those of the shop that it names first."""
        cartao = cartao_of(each.conta)
        if cartao is None or each.month is None or not cardwords.paid_ahead(each.text):
            return []
        its, cents = self._cartao(cartao), abs(each.cents)
        found = []
        for one in self._purchases(its):
            rows = tuple(r for r in one.there if not r.settled and one.on_fatura(its, r.number) >= each.month)  # fmt: skip
            rest = sum(r.cents for r in rows)
            if rows and PART * rest <= cents <= rest + one.count and rows[0].id not in each.isnt:
                found.append(Ahead(one, rows))
        same = [one for one in found if _is_shop(each.called, one.purchase)]
        return same or found

    def pay_ahead(
        self,
        conferencia: int,
        each: Waiting,
        entry: int,
        changes: dict[str, Any],
        by: int,
        exclude: Exclude | None,
    ) -> int | None:
        """The first of those that were left is this line, and the others will not come. None: it is not so any more."""
        one = next((a for a in self.ahead(each) if a.rows[0].id == entry), None)
        if one is None:
            return None
        if exclude is None:
            raise NeedsTap
        if len(one.rows) > 1:
            exclude([row.id for row in one.rows[1:]], conferencia)
        self._store.correct(
            entry,
            changes | {"amount": _reais(each.cents)},
            day=each.day,
            time="none",
            conferencia=conferencia,
            by=by,
        )
        return entry

    # --- those that did not come -----------------------------------------------------------------------------------

    def look_for_missing(self, number: int, there: Sequence[Seen]) -> None:
        """Ask about the parcelas that should be on the closed faturas of this conferência and are not."""
        for one in conferencia(self._db, number).extratos:
            cartao = cartao_of(one.conta)
            if cartao is None or one.fatura is None or one.fatura.open:
                continue
            if one.held or one.off or one.unread or one.missed:
                continue
            better = self._db.value(f"SELECT 1 FROM extratos e WHERE e.id = ?1 AND {faturas.OVER}", one.id)  # fmt: skip
            if better:
                continue
            its, month = self._cartao(cartao), one.fatura.month
            # What still waits for an answer may be one of them.
            if any(each.came == "waits" and (each.conta, each.month) == (one.conta, month) for each in there):  # fmt: skip
                continue
            for purchase in self._purchases(its):
                for row in purchase.there:
                    if (
                        row.settled
                        or purchase.cartao != its.id
                        or month in purchase.on
                        or purchase.on_fatura(its, row.number) != month
                    ):
                        continue
                    # Bought just before it closed, it may be on the next one.
                    if row.number == 1 and its.closing(month) - row.day <= timedelta(days=SLOWEST):
                        continue
                    self._db.run(
                        "INSERT INTO not_come (extrato_id, transaction_id) VALUES (?1, ?2) ON CONFLICT DO NOTHING",
                        one.id,
                        row.id,
                    )

    def rest(self, one: Waiting) -> tuple[Purchase, tuple[Row, ...]]:
        """The purchase of a parcela that did not come, and what is left of it: that one and those after it."""
        cartao = cartao_of(one.conta)
        assert cartao is not None  # noqa: S101 - it is asked about a fatura
        [entry] = one.may_be
        its = next(p for p in self._purchases(self._cartao(cartao)) if any(r.id == entry for r in p.rows))  # fmt: skip
        first = next(r.number for r in its.rows if r.id == entry)
        return its, tuple(r for r in its.there if r.number >= first and not r.settled)

    def before(self, one: Waiting) -> list[str]:
        """The faturas on which it may have been paid ahead, the latest first."""
        its, _ = self.rest(one)
        cartao = self._cartao(cartao_of(one.conta) or 0)
        month, first = one.month or "", cartao.month_of(its.begun)
        every = [months_after(month, -n) for n in range(MOST_MONTHS)]
        return [each for each in every if each >= first]

    def did_not_come(
        self, number: int, one: Waiting, code: str, person: int, exclude: Exclude | None
    ) -> str | None:
        """What somebody said of it. -> what was done, in words; None: there is one more thing to ask."""
        its, rows = self.rest(one)
        ahead = one.draft.get("ahead")
        said: str
        if code == "ahead" and len(rows) > 1:
            self._note(one, "ahead = 'asked'")
            return None
        if code in ("ahead", "ahead:one", "ahead:rest"):
            self._note(one, f"ahead = '{'rest' if code == 'ahead:rest' else 'one'}'")
            return None
        # Before it is written: a parcela that is excluded, or moved, is asked about no more.
        self._db.run(
            "UPDATE not_come SET said = ?2, said_by = ?3 WHERE id = ?1",
            _own(one),
            "ahead" if code.startswith("paid:") else code,
            person,
        )
        if code == "later":
            self._move(number, its, rows, 1, person)
            return _many(rows, "Passei a parcela {} para a próxima fatura.", "Passei as parcelas {} a {} um mês para a frente.")  # fmt: skip
        if code.startswith("paid:"):
            rows = rows if ahead == "rest" else rows[:1]
            month = code.removeprefix("paid:")
            cartao = self._cartao(cartao_of(one.conta) or 0)
            if not cartao.was_sent(month):
                day = cartao.closing(month) - timedelta(days=1)
                self._store.arrange(rows[0].id, {r.number: (day, None) for r in rows}, {}, conferencia=number, by=person, whole=True)  # fmt: skip
                return _many(rows, "Passei a parcela {} para aquela fatura.", "Passei as parcelas {} a {} para aquela fatura.")  # fmt: skip
        if exclude is None:
            raise NeedsTap
        exclude([row.id for row in rows], number)
        said = _many(rows, "Excluí a parcela {}.", "Excluí as parcelas {} a {}.")
        return said

    def _move(self, number: int, its: Purchase, rows: Sequence[Row], by: int, person: int) -> None:
        begin = (its.month, its.day_of_month)
        days = {
            row.number: (
                day_of(*begin, row.number + by + _apart_in_months(day_of(*begin, row.number), row.day)),
                None,
            )
            for row in rows
        }  # fmt: skip
        self._store.arrange(rows[0].id, days, {}, conferencia=number, by=person, whole=True)

    def _note(self, one: Waiting, what: str) -> None:
        self._db.run(f"UPDATE not_come SET {what} WHERE id = ?1", _own(one))


def _own(one: Waiting) -> int:
    """Its number in `not_come`."""
    return one.id - NOT_COME


def _many(rows: Sequence[Row], one: str, several: str) -> str:
    first, last = rows[0].number, rows[-1].number
    return one.format(first) if first == last else several.format(first, last)


# --- how far apart -----------------------------------------------------------------------------------------------


def _months(month: str) -> int:
    return int(month[:4]) * 12 + int(month[5:])


def _apart(one: str, other: str) -> int:
    return abs(_months(one) - _months(other))


def _apart_in_months(one: date, other: date) -> int:
    return (other.year - one.year) * 12 + other.month - one.month


def _is_shop(called: str, its: Purchase) -> bool:
    return called in its.called or same_shop(called, its.party)


def same_shop(called: str, party: str) -> bool:
    return bankwords.resemble(called, party) and bool(
        bankwords.names(called, party) or bankwords.names(party, called)
    )


def _fit(line: Line, its: Purchase) -> Fit | None:
    """A purchase in as many parcelas."""
    if not its.there or line.isnt & {one.id for one in its.rows}:
        return None
    row = its.row(line.number)
    if row is not None and (row.out or row.settled):
        return None
    same_day = line.bought and line.day in its.days
    if line.bought and its.days and not same_day:
        return None  # the bank has another day for that one
    gap = _apart(its.on_fatura(line.cartao, line.number), line.month)
    if (gap > 1 or line.month in its.on) and not same_day:
        return None
    cents = row.cents if row else median_low(one.cents for one in its.there)
    off, shop = abs(line.cents - cents), _is_shop(line.called, its)
    exact = off < its.count
    days = abs(line.day - its.begun).days if line.bought else 0
    if not (near(line.cents, cents) or (shop and like(line.cents, cents))):
        return None
    sure = near(line.cents, cents) if shop else exact and not gap and days <= SLOWEST and not its.called  # fmt: skip
    entry = row or min(its.there, key=lambda one: abs(one.number - line.number))
    return Fit(
        "parcela",
        entry.id,
        cents,
        row.day if row else day_of(*line.begins, line.number),
        sure,
        (0 if exact else 1, 0 if shop else 1, gap, days, off, entry.id),
        its,
        row,
        shop,
    )


def _other(line: Line, its: Purchase) -> Fit | None:
    """One that was told in another number of parcelas, and is on no fatura yet."""
    if not its.there or any(one.settled for one in its.rows) or line.isnt & {one.id for one in its.rows}:  # fmt: skip
        return None
    if [one.number for one in its.there] != list(range(1, its.count + 1)):
        return None
    if not _is_shop(line.called, its) or abs(line.begins_on - its.begun).days > 31:
        return None
    whole, each = sum(one.cents for one in its.there), its.there[-1].cents
    if not (near(line.cents * line.count, whole) or abs(line.cents - each) < its.count):
        return None
    surplus = tuple(one.id for one in its.there if one.number > line.count)
    first = its.there[0]
    return Fit("other", first.id, line.cents, first.day, False, (2, 0, 0, 0, 0, first.id), its, None, True, surplus)  # fmt: skip


def _told_plain(line: Line, one: _Plain) -> Fit | None:
    shop = same_shop(line.called, one.party)
    days = line.far(one.day)
    whole = line.cents * line.count
    if days <= AROUND and near(whole, one.cents):
        exact = abs(whole - one.cents) < line.count
        return Fit(
            "whole",
            one.id,
            round(one.cents / line.count),
            one.day,
            shop and days <= SLOWEST,
            (0 if exact else 1, 0 if shop else 1, 0, days, abs(whole - one.cents), one.id),
            same_shop=shop,
        )
    if near(line.cents, one.cents):
        return Fit("one", one.id, one.cents, one.day, False, (3, 0 if shop else 1, 0, days, 0, one.id), same_shop=shop)  # fmt: skip
    return None


def _reais(cents: int) -> Decimal:
    return Decimal(abs(cents)) / 100
