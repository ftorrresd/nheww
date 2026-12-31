"""Cartões and their faturas: on which fatura a purchase falls, what each comes to and when it is due.

A cartão is registered by hand, with the conta that pays it (contas.py), the day its fatura closes, the day it is
due, and the last digits of each card that buys on it. A fatura is called by the month it closes in ("2026-12"). Which one a
lançamento is on is worked out here, for any month, also to come (`Cartoes.fatura`), and nowhere stored.

**One that was sent** (faturas.py) is as the bank has it: its days, its total, and what is on it, whatever its day. The two days of the cartão
say only on which of the others the rest is. What was told, and is not on the closed fatura of its day, is on the next one, unless that was sent too: then
it stays, and the page says that the bank does not have it. A parcela stays where its number puts it. While the fatura that was sent is still open its total is worked out.

**The rule.** What is bought before the closing day is on the fatura that closes then. What is bought on
that day or later is on the one after it. A month without the closing day, or the due day, has it on its
last one. The due day is the first of its number after the closing.

**Parcelas** go one to a fatura: the first by the day of the purchase, and each of the others on the one
that follows. By the days alone it comes to the same, but for the months that lack one: with the closing on
30, a purchase of the 29th would have its parcelas of February and of March on the same fatura. One that
was moved by itself to another day is on the fatura of that day.

**When the days change** (`change`), what is on a fatura that closed stays on it. The new days count from the
month after the last closed one that has anything, and so for all of them while there is none: whoever
corrects the days they have just typed has them right everywhere.

**What it comes to** is the spending on it, with the rule of db.py: an estorno lowers it. Purchases are
spending on the day they were made (money.py), and never again when the fatura is paid: paying it is a
transfer, which counts nowhere. A transfer that says which cartão it paid (`cartao_id`) pays the fatura that
had closed last by then, or the one before the fatura that lists it, and that one is not told of any more. What was paid above the total that the bank gave
goes to the next one, until that one is sent: its total has it.

**Which cartão** a purchase is of is in `transactions.cartao_id`. The store fills it in (Store._cartao): with one
cartão it is that one, and with several it is nobody's until somebody says.
"""

from __future__ import annotations

import re
from collections.abc import Collection, Iterable, Mapping, Sequence
from dataclasses import dataclass, field, replace
from datetime import date, timedelta
from typing import Any, Literal

from . import contas, faturas
from .conferencias import Conferencias
from .db import SPENT
from .models import Opens
from .parcelas import day_of
from .previstos import month_of, months_after
from .store import Store
from .text import called, normalize

State = Literal["closed", "open", "coming"]
Use = Literal["holder", "additional", "virtual"]
SINCE_EVER = "1900-01"


def is_month(text: str) -> bool:
    """One that a calendar has, and the one beside it too."""
    return re.fullmatch(r"(19|2[01])\d\d-(0[1-9]|1[0-2])", text, re.ASCII) is not None


class Gone(LookupError):
    """There is no such cartão, or not any more."""


class Changed(Exception):
    """Somebody changed it since the person looked. Nothing was done."""


class SameDay(ValueError):
    """It would close and be due on the same day: on that day nobody could say which fatura is due."""


class NameTaken(ValueError):
    """Another cartão has that name."""


class DigitsTaken(ValueError):
    """Another cartão has these last digits, or this one has them twice."""

    def __init__(self, digits: str, cartao: str | None) -> None:
        super().__init__(digits)
        self.digits = digits
        self.cartao = cartao  # None: the same one


@dataclass(frozen=True)
class Terms:
    month: str  # of the closing of the first fatura that has them
    closes: int
    due: int

    def closing(self, month: str) -> date:
        return day_of(month, self.closes, 1)

    def due_day(self, month: str) -> date:
        due = day_of(month, self.due, 1 if self.due > self.closes else 2)
        # In a short month both may be its last day.
        return max(due, self.closing(month) + timedelta(days=1))


@dataclass(frozen=True)
class Digits:
    """The last four of one of the cards that buy on a cartão."""

    digits: str
    use: Use
    person: int | None = None  # who uses it; None: somebody without a login
    name: str | None = None  # theirs


@dataclass(frozen=True)
class Cartao:
    id: int
    name: str
    revision: int
    changed_by: str | None
    terms: tuple[Terms, ...]  # the first month first
    conta: int  # the one that pays it
    conta_name: str
    digits: tuple[Digits, ...] = ()
    bank: Mapping[str, faturas.Days] = field(
        default_factory=dict
    )  # of the faturas that were sent, by month

    @property
    def now(self) -> Terms:
        return self.terms[-1]

    def in_month(self, month: str) -> Terms:
        return next((one for one in reversed(self.terms) if one.month <= month), self.terms[0])

    def closing(self, month: str) -> date:
        its = self.bank.get(month)
        return (its and its.closes) or self.in_month(month).closing(month)

    def due_day(self, month: str) -> date:
        its = self.bank.get(month)
        return (its and its.due) or self.in_month(month).due_day(month)

    def month_of(self, day: date) -> str:
        """The fatura on which a purchase of a day falls."""
        # The bank may have closed one a few days off, in the month beside its own.
        near = [months_after(month_of(day), n) for n in (-1, 0, 1)]
        return next(
            (month for month in near if day < self.closing(month)), months_after(near[-1], 1)
        )

    def was_sent(self, month: str) -> bool:
        """The closed one."""
        return month in self.bank and not self.bank[month].open


@dataclass(frozen=True)
class Fatura:
    cartao: Cartao
    month: str  # in which it closes
    first: date  # the days a purchase falls on it, both included
    last: date
    closes: date
    due: date
    state: State  # "open": the one that what is bought today goes on
    total: int  # cents; less than nothing when more came back in estornos
    paid: int  # by transfers that say so
    entries: tuple[int, ...]  # the numbers of its lançamentos
    sent: faturas.Sent | None = None  # as the bank has it, when somebody sent it
    not_there: frozenset[int] = frozenset()  # of `entries`, what the bank does not have on it

    @property
    def is_the_banks(self) -> bool:
        """Is the total the bank's, and not only what people told?"""
        return self.sent is not None and not self.sent.open

    @property
    def left(self) -> int:
        """What is still to be paid, as far as anybody said."""
        return max(0, self.total - self.paid)


@dataclass(frozen=True)
class _Row:
    id: int
    day: date
    spent: int
    first: date | None  # of a parcela on its own day, the day of the purchase
    parcela: int

    def month(self, cartao: Cartao) -> str:
        if self.first is None:
            return cartao.month_of(self.day)
        return months_after(cartao.month_of(self.first), self.parcela - 1)


class Cartoes:
    def __init__(self, store: Store) -> None:
        self._store, self._db = store, store.db

    # --- what they are ---------------------------------------------------------------------------

    def all(self) -> list[Cartao]:
        """In the order they were registered, without the removed ones."""
        return self._those(removed=False)

    def ever(self, number: int) -> Cartao:
        """Also a removed one: a fatura of it may have been sent."""
        return next(one for one in self._those(removed=True) if one.id == number)

    def _those(self, *, removed: bool) -> list[Cartao]:
        terms: dict[int, list[Terms]] = {}
        for row in self._db.rows("SELECT * FROM cartao_terms ORDER BY month"):
            terms.setdefault(row["cartao_id"], []).append(
                Terms(row["month"], row["closes"], row["due"])
            )
        bank = faturas.days(self._db)
        digits: dict[int, list[Digits]] = {}
        for row in self._db.rows(
            "SELECT d.*, u.name FROM cartao_digits d LEFT JOIN users u ON u.id = d.user_id"
            " ORDER BY d.place"
        ):
            digits.setdefault(row["cartao_id"], []).append(
                Digits(row["digits"], row["use"], row["user_id"], row["name"])
            )
        return [
            Cartao(
                row["id"],
                row["name"],
                row["revision"],
                row["person"],
                tuple(terms[row["id"]]),
                row["conta_id"],
                row["conta"],
                tuple(digits.get(row["id"], ())),
                bank.get(row["id"], {}),
            )
            for row in self._db.rows(
                "SELECT k.*, c.name AS conta, u.name AS person FROM cartoes k"
                " JOIN contas c ON c.id = k.conta_id LEFT JOIN users u ON u.id = k.changed_by"
                " WHERE k.removed_at IS NULL OR ?1 ORDER BY k.id",
                removed,
            )
        ]

    def one(self, number: int) -> Cartao:
        for cartao in self.all():
            if cartao.id == number:
                return cartao
        raise Gone

    def named(self, name: str) -> Cartao | None:
        """ "o cartão Lua Azul" is "Lua Azul", if it is the only one that can be meant."""
        words = normalize(name).split()
        found = [one for one in self.all() if normalize(one.name).split() == words]
        if not found:
            found = [one for one in self.all() if _in(normalize(one.name).split(), words)]
        if not found:
            found = [one for one in self.all() if _in(words, normalize(one.name).split())]
        return found[0] if len(found) == 1 else None

    # --- their faturas ---------------------------------------------------------------------------

    def fatura(self, cartao: Cartao, month: str, today: date | None = None) -> Fatura:
        """The one that closes in a month, past or to come. `today`: as of another day than this one."""
        return self.faturas(cartao, [month], today)[0]

    def faturas(
        self, cartao: Cartao, months: Sequence[str], today: date | None = None
    ) -> list[Fatura]:
        """`months` follow each other."""
        today = today or self._db.today()
        on: dict[str, list[_Row]] = {month: [] for month in months}
        sent = self._sent(cartao, months)
        # The one a lançamento is on closes in its month or in the next, or the bank says which.
        for row in self._rows(cartao, months_after(months[0], -2), months[-1], pinned=sent):
            if (month := _on(row, cartao, sent)) in on:
                on[month].append(row)
        paid = self._paid(cartao, months, sent)
        open_now = cartao.month_of(today)
        found = []
        for month in months:
            closes, its = cartao.closing(month), sent.get(month)
            found.append(
                Fatura(
                    cartao=cartao,
                    month=month,
                    first=cartao.closing(months_after(month, -1)),
                    last=closes - timedelta(days=1),
                    closes=closes,
                    due=cartao.due_day(month),
                    state="closed"
                    if month < open_now
                    else "open"
                    if month == open_now
                    else "coming",
                    total=its.total
                    if its and not its.open
                    else sum(row.spent for row in on[month]),
                    paid=paid.get(month, 0),
                    entries=tuple(row.id for row in on[month]),
                    sent=its,
                    not_there=frozenset(
                        row.id
                        for row in on[month]
                        if its and not its.open and row.id not in its.on_it
                    ),
                )
            )
        return found

    def _sent(self, cartao: Cartao, months: Sequence[str]) -> dict[str, faturas.Sent]:
        """Those of these months, and of the ones around them that may have what falls on these by its day."""
        first, last = months_after(months[0], -2), months_after(months[-1], 2)
        return faturas.sent(self._db, cartao.id, first, last) if cartao.bank else {}

    def _paid(
        self, cartao: Cartao, months: Sequence[str], sent: Mapping[str, faturas.Sent]
    ) -> dict[str, int]:
        """What was paid of each, and with what was left of the one before."""
        first = months_after(months[0], -1)
        its: dict[str, int] = {}
        for row in self._db.rows(
            "SELECT id, amount_cents, occurred_on FROM transactions WHERE cartao_id = ?1 AND kind = 'transfer'"
            " AND status = 'confirmed' AND occurred_on >= ?2 AND occurred_on < ?3",
            cartao.id,
            cartao.closing(first) - timedelta(days=31),
            cartao.closing(months_after(months[-1], 1)) + timedelta(days=31),
        ):
            month = self._pays(cartao, row["id"], row["occurred_on"], sent)
            its[month] = its.get(month, 0) + row["amount_cents"]
        for month in months:
            before = sent.get(months_after(month, -1))
            if before and not before.open and month not in sent:
                its[month] = its.get(month, 0) + max(
                    0, its.get(before.month, 0) - max(0, before.total)
                )
        return its

    @staticmethod
    def _pays(cartao: Cartao, number: int, day: date, sent: Mapping[str, faturas.Sent]) -> str:
        """The fatura that a transferência paid."""
        listed = next((one.month for one in sent.values() if number in one.paid_on_it), None)
        return months_after(listed or cartao.month_of(day), -1)

    def paid_by(self, cartao: Cartao, number: int) -> str | None:
        """The month of the fatura that this transferência paid."""
        day = self._db.value("SELECT occurred_on FROM transactions WHERE id = ?1", number)
        if day is None:
            return None
        return self._pays(cartao, number, day, self._sent(cartao, [cartao.month_of(day)]))

    def current(self, cartao: Cartao, today: date | None = None) -> list[Fatura]:
        """The one that is to be paid, if it has anything, until its due day; the open one; and the
        next."""
        today = today or self._db.today()
        now = cartao.month_of(today)
        closed, *others = self.faturas(cartao, [months_after(now, n) for n in (-1, 0, 1)], today)
        there = closed.entries or (closed.sent and closed.total)
        return [closed, *others] if there and today <= closed.due else others

    def of_entry(self, number: int) -> tuple[Cartao, str] | None:
        """The fatura of a lançamento: its cartão and its month. None: it is on none, or its cartão was
        removed."""
        row = self._db.row(
            f"{_ROWS} WHERE t.id = ?1 AND t.cartao_id IS NOT NULL AND t.kind <> 'transfer'", number
        )
        if row is None:
            return None
        try:
            cartao = self.one(row["cartao_id"])
        except Gone:
            return None
        its = _row(row)
        sent = self._sent(cartao, [its.month(cartao)])
        return cartao, _on(its, cartao, sent)

    def loose(self) -> int:
        """How many purchases by credit card are of no cartão. One in parcelas is one."""
        # NOT INDEXED: an index leads to most of the ledger one row at a time, eight times slower.
        return self._db.value(
            "SELECT count(DISTINCT COALESCE(-purchase_id, id)) FROM transactions NOT INDEXED"
            f" WHERE {_LOOSE} AND status = 'confirmed'"
        )

    def _rows(
        self,
        cartao: Cartao,
        first: str,
        last: str,
        *,
        excluded: bool = False,
        pinned: Mapping[str, faturas.Sent] | None = None,
    ) -> Iterable[_Row]:
        """What was bought with it in the months from `first` to `last`, by day, and what is on the faturas that are `pinned`."""
        return map(
            _row,
            self._db.rows(
                f"{_ROWS} WHERE t.cartao_id = ?1 AND t.kind <> 'transfer'"
                " AND (?4 OR t.status = 'confirmed') AND (t.occurred_on BETWEEN ?2 AND ?3"
                " OR t.id IN (SELECT value FROM json_each(?5)))"
                " ORDER BY t.occurred_on, t.id",
                cartao.id,
                f"{first}-01",
                f"{last}-31",
                excluded,
                sorted({number for one in (pinned or {}).values() for number in one.on_it}),
            ),
        )

    # --- what a person does to them --------------------------------------------------------------

    def add(
        self,
        name: str,
        closes: int,
        due: int,
        by: int,
        *,
        conta: int,
        digits: Sequence[Digits] = (),
        take: bool = False,
    ) -> Cartao:
        """`take`: the purchases by credit card that are of none are of this one from now on.
        Raises contas.Gone when that conta is not there."""
        if closes == due:
            raise SameDay
        with self._db.transaction():
            self._free(name)
            number = self._db.value(
                "INSERT INTO cartoes (name, slug, conta_id, changed_by) VALUES (?1, ?2, ?3, ?4)"
                " RETURNING id",
                name,
                normalize(name),
                contas.Contas(self._store).one(conta).id,
                by,
            )
            self._write(number, SINCE_EVER, closes, due)
            self._write_digits(number, digits)
            if take:
                self._store.entries_changed(f"cartao_id IS ?1 AND {_LOOSE}", None)
                self._db.run(
                    f"UPDATE transactions SET cartao_id = ?1, updated_at = now() WHERE {_LOOSE}",
                    number,
                )
            self._log(by, "add_cartao", number, {"name": name, "closes": closes, "due": due})
            return self.one(number)

    def change(
        self,
        number: int,
        revision: int,
        by: int,
        *,
        name: str | None = None,
        closes: int | None = None,
        due: int | None = None,
        conta: int | None = None,
        digits: Sequence[Digits] | None = None,
    ) -> None:
        """What is None stays as it is. `digits` are all of them."""
        with self._db.transaction():
            was = self._current(number, revision)
            if name is not None:
                self._free(name, but=number)
            now = replace(was.now, closes=closes or was.now.closes, due=due or was.now.due)
            if now != was.now:
                if now.closes == now.due:
                    raise SameDay
                since = self._not_settled(was)
                self._db.run(
                    "DELETE FROM cartao_terms WHERE cartao_id = ?1 AND month >= ?2", number, since
                )
                self._write(number, since, now.closes, now.due)
            if digits is not None:
                self._write_digits(number, digits)
            if conta is not None:
                contas.Contas(self._store).one(conta)
            name = name or was.name
            self._db.run(
                "UPDATE cartoes SET name = ?2, slug = ?3, revision = revision + 1, changed_by = ?4,"
                " conta_id = ?5 WHERE id = ?1",
                number,
                name,
                normalize(name),
                by,
                conta or was.conta,
            )
            if name != was.name:
                Conferencias(self._store).renamed(-number)
            self._log(
                by, "change_cartao", number, {"name": name, "closes": now.closes, "due": now.due}
            )

    def remove(self, number: int, revision: int, by: int) -> None:
        """Its lançamentos stay, and go on saying that they are of it."""
        with self._db.transaction():
            was = self._current(number, revision)
            who = self._db.value("SELECT name FROM users WHERE id = ?1", by)
            self._store.close_removals(
                Opens("cartao", number), f"{who} removeu o {called('cartão', was.name)}."
            )
            self._db.run(
                "UPDATE cartoes SET removed_at = now(), revision = revision + 1, changed_by = ?2"
                " WHERE id = ?1",
                number,
                by,
            )
            self._log(by, "remove_cartao", number, {"name": was.name})

    def _not_settled(self, cartao: Cartao) -> str:
        """The month of the first fatura that new days may change: after the last closed one that has
        something, also something excluded, which can come back."""
        open_now = cartao.month_of(self._db.today())
        closed = {
            month
            for row in self._rows(cartao, SINCE_EVER, open_now, excluded=True)
            if (month := row.month(cartao)) < open_now
        } | {month for month in cartao.bank if cartao.was_sent(month)}
        return months_after(max(closed), 1) if closed else SINCE_EVER

    def _current(self, number: int, revision: int) -> Cartao:
        found = self.one(number)
        if found.revision != revision:
            raise Changed
        return found

    def _free(self, name: str, but: int | None = None) -> None:
        slug = normalize(name)
        if any(normalize(one.name) == slug and one.id != but for one in self.all()):
            raise NameTaken(name)

    def _write_digits(self, number: int, digits: Sequence[Digits]) -> None:
        taken = {
            one.digits: cartao.name
            for cartao in self.all()
            if cartao.id != number
            for one in cartao.digits
        }
        self._db.run("DELETE FROM cartao_digits WHERE cartao_id = ?1", number)
        seen: set[str] = set()
        for place, one in enumerate(digits, 1):
            if one.digits in taken or one.digits in seen:
                raise DigitsTaken(one.digits, taken.get(one.digits))
            seen.add(one.digits)
            self._db.run(
                "INSERT INTO cartao_digits (cartao_id, place, digits, use, user_id)"
                " VALUES (?1, ?2, ?3, ?4, ?5)",
                number,
                place,
                one.digits,
                one.use,
                one.person,
            )

    def _write(self, number: int, month: str, closes: int, due: int) -> None:
        self._db.run(
            "INSERT INTO cartao_terms (cartao_id, month, closes, due) VALUES (?1, ?2, ?3, ?4)",
            number,
            month,
            closes,
            due,
        )

    def _log(self, by: int, what: str, number: int, how: dict[str, Any]) -> None:
        self._store.log(None, by, what, {"cartao": number, **how}, True, "in the app")

    # --- who is told -----------------------------------------------------------------------------

    def take_due(self, today: date) -> list[Fatura]:
        """The faturas due today or tomorrow with something to pay that nobody was told of, marked as
        told."""
        with self._db.transaction():
            told = {
                (row["cartao_id"], row["month"])
                for row in self._db.rows("SELECT cartao_id, month FROM fatura_notices")
            }
            due = [
                one
                for cartao in self.all()
                for one in self.current(cartao, today)
                if one.state == "closed"
                and one.due - today <= timedelta(days=1)
                and one.left
                and (cartao.id, one.month) not in told
            ]
            for one in due:
                self._db.run(
                    "INSERT INTO fatura_notices (cartao_id, month) VALUES (?1, ?2)",
                    one.cartao.id,
                    one.month,
                )
        return due


# A purchase by credit card of which nobody knows the cartão.
_LOOSE = "cartao_id IS NULL AND method = 'credit_card' AND kind IN ('expense', 'refund')"

_ROWS = (
    f"SELECT t.id, t.cartao_id, t.occurred_on, t.parcela, {SPENT.format(amount='t.amount_cents')} AS spent,"
    " q.month, q.day_of_month FROM transactions t LEFT JOIN purchases q ON q.id = t.purchase_id"
)


def _on(row: _Row, cartao: Cartao, sent: Mapping[str, faturas.Sent]) -> str:
    """The month of the fatura it is on."""
    for one in sent.values():
        if row.id in one.on_it:
            return one.month
    month = row.month(cartao)
    after = months_after(month, 1)
    # Bought in its days, and not on it: the bank had it later. A parcela has its own number.
    late = row.first is None and cartao.was_sent(month) and not cartao.was_sent(after)
    return after if late else month


def _row(row: Any) -> _Row:
    first = None
    if row["parcela"] is not None and row["occurred_on"] == day_of(
        row["month"], row["day_of_month"], row["parcela"]
    ):
        first = day_of(row["month"], row["day_of_month"], 1)
    return _Row(row["id"], row["occurred_on"], row["spent"], first, row["parcela"] or 1)


def _in(some: Collection[str], words: Collection[str]) -> bool:
    return bool(some) and set(some) <= set(words)
