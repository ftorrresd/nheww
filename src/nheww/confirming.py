"""What becomes of a previsto: it is put in the conversa on its day, somebody confirms it, which records
its lançamento, or says that there was none that month. An extrato on which it surely is confirms it as well
(reconciling.py): nobody did then.

One previsto comes to one lançamento, however it is told: by a tap of either person, by a message, a
receipt or another document, by an extrato, or by a message that was written without a connection and arrives after the tap.

- Two taps: whether it still waits is looked at in the transaction that records it. The second person is
  told who was first.
- What people tell is compared with what is expected (`match`) before it is recorded. One that is surely
  the previsto settles it. When it may be, and may not, nothing is recorded until a person said.
- What is told once the previsto is confirmed is compared with its lançamento, which has the day somebody
  tapped and so may be far from the day it is told to be of (`Match.recorded`). A movimento of an extrato is, by the same rules,
  what somebody had confirmed (`confirmed`), and never the previsto of another month (`of_another_month`).

A lançamento that is excluded leaves its previsto waiting again, and brought back it settles it again
(previstos.py). Its line in the conversa stays the one of the lançamento, where that can be undone; the
Painel is where the previsto waits then.
"""

from __future__ import annotations

import datetime as dt
import html
from collections.abc import Callable, Collection, Sequence
from dataclasses import dataclass, field
from decimal import Decimal
from typing import Any

from . import bankwords, filing, previstos
from .previstos import Previsto, month_of, months_after, sentence
from .store import Store, TooLate
from .text import normalize

NEAR = dt.timedelta(days=10)  # a payment this far from the day it was expected on may surely be it
AHEAD = dt.timedelta(days=15)  # how long before its day one can be meant by a message


ENDED = "Este fixo foi encerrado."


class NotExpected(Exception):
    """That fixo gives nothing in that month."""


class AmountMissing(Exception):
    """It varies, and nobody said how much it was."""


class NotAsSeen(Exception):
    """It is of another amount now than the person had before them."""


# --- in the conversa ------------------------------------------------------------------------------


def show_due(store: Store) -> dt.date | None:
    """Put in the conversa what is due by now and was never put there: once each, however long nheww
    was off. -> the next day on which there may be something to put; None: no fixo goes on."""
    today = store.db.today()
    with store.db.transaction():
        for one in previstos.waiting(store.db, today):
            if not one.shown:
                place = store.add_line(html.escape(sentence(one), quote=False))
                _keep(store, one.key, shown=1, message_id=place)
    # The rest of this month and the next has a day of every fixo that goes on, unless it begins later.
    days = [
        one.day
        for fixo in previstos.fixos(store.db)
        for month in {month_of(today), months_after(month_of(today), 1), fixo.first}
        for one in previstos.of_month(store.db, month, fixo.id)
        if one.day > today
    ]
    return min(days, default=None)


def reword(store: Store, fixo: int, ended: str = "") -> None:
    """The lines of a fixo that wait are as it is now. Of one that is not expected any more, because
    the fixo ended, the line says that: `ended`."""
    for row in store.db.rows(
        "SELECT month, message_id FROM previstos WHERE fixo_id = ?1 AND message_id IS NOT NULL",
        fixo,
    ):
        one = previstos.one(store.db, fixo, row["month"])
        if one is None:
            _keep(store, (fixo, row["month"]), message_id=None)
        said = html.escape(sentence(one) if one else ended, quote=False)
        store.say_instead(row["message_id"], said)


def _keep(store: Store, key: tuple[int, str], **columns: Any) -> None:
    store.db.run("INSERT OR IGNORE INTO previstos (fixo_id, month) VALUES (?1, ?2)", *key)
    given = ", ".join(f"{name} = ?{n}" for n, name in enumerate(columns, start=3))
    store.db.run(
        f"UPDATE previstos SET {given} WHERE fixo_id = ?1 AND month = ?2", *key, *columns.values()
    )


def take_due(store: Store, today: dt.date) -> list[Previsto]:
    """The expenses of today and tomorrow that wait and nobody was told of, marked as told."""
    with store.db.transaction():
        due = [
            one
            for one in previstos.waiting(store.db, today + dt.timedelta(days=1))
            if one.day >= today and one.kind == "expense" and not one.notified
        ]
        for one in due:
            _keep(store, one.key, notified=1)
    return due


# --- settling one ---------------------------------------------------------------------------------


def _waiting(store: Store, fixo: int, month: str, person: int) -> Previsto | None:
    """The previsto, if it waits; None when this same person settled it. Raises TooLate."""
    one = previstos.one(store.db, fixo, month)
    if one is None:
        raise NotExpected
    if one.status == "waiting":
        return one
    raise too_late(one, person)


def too_late(one: Previsto, person: int) -> TooLate:
    """It does not wait any more, in words for a person."""
    did = "já confirmou" if one.status == "confirmed" else "já disse que não teve"
    who = "Você" if one.by_id == person else (one.by or "Alguém")
    return TooLate(f"{who} {did}: {one.name}, {one.day:%d/%m}.")


async def confirm(
    store: Store,
    fixo: int,
    month: str,
    person: int,
    *,
    amount: Decimal | None = None,
    seen: int | None = None,
) -> dict[str, Any] | None:
    """A person says that it was paid, or received: its lançamento is recorded. `amount` is what it
    came to, which one that varies needs; otherwise it is the one expected, which has to be what they
    had before them (`seen`, in cents). -> None: they had confirmed it already, with the same tap.

    It happened when it was tapped, day and hour, however far from the day it was expected on: whoever
    paid it on another day says so, in the conversa or by editing it. It is the previsto of its own month
    that is settled. How it was paid is as it was last time, with the same cartão or the conta that was said, and so is who received an income; an expense is of
    whoever confirms it."""
    db = store.db
    with db.transaction():
        now = previstos.one(db, fixo, month)
        if now is not None and now.status == "confirmed" and now.by_id == person:
            return None
        one = _waiting(store, fixo, month, person)
        assert one is not None  # noqa: S101 - the rest raises
        if one.month > months_after(month_of(db.today()), 1):
            raise NotExpected
        if amount is None:
            if one.estimate:
                raise AmountMissing
            if seen != one.cents:
                raise NotAsSeen
            amount = Decimal(one.cents) / 100
        at = db.clock().astimezone(store.tz)
        before = db.row(
            "SELECT t.method, t.cartao_id, t.conta_id, t.conta_filled, t.user_id FROM previstos p JOIN transactions t"
            " ON t.id = p.transaction_id AND t.status = 'confirmed'"
            " WHERE p.fixo_id = ?1 ORDER BY p.month DESC LIMIT 1",
            fixo,
        )
        entry = await store.insert_transaction(  # it never gives way to another task
            kind=one.kind,
            amount=amount,
            currency="BRL",
            occurred_on=at.date(),
            hour=at.time(),
            description=one.name,
            counterparty=one.counterparty,
            method=before["method"] if before else "unknown",
            user_id=before["user_id"] if before and one.kind == "income" else person,
            category_ids=one.category_ids,
            created_by=person,
            **(
                {"cartao_id": before["cartao_id"]}
                if before and before["cartao_id"] in store.live_cartoes()
                else {}
            ),
            **(
                {"conta_id": before["conta_id"]}
                if before
                and not before["conta_filled"]
                and before["conta_id"] in store.live_contas()
                else {}
            ),
        )
        if not settle(store, one, entry["id"], person):
            await store.add_message(
                kind="entry", transaction_id=entry["id"], done="registrado", user_id=person
            )
        store.log(None, person, "confirm_previsto", {"fixo": fixo, "month": month}, True, "in the app")  # fmt: skip
    return entry


def settle(
    store: Store, one: Previsto, transaction_id: int, person: int | None, *, key: str | None = None
) -> bool:
    """A lançamento is what was expected: inside the transaction that records it. Its line, if it waits
    in the conversa, is the one of the lançamento from now on. `person`: None, an extrato had it. `key`: of the form it was added with, as
    in Store.add_message. -> was there one?"""
    _keep(
        store,
        one.key,
        transaction_id=transaction_id,
        dismissed=0,
        settled_by=person,
        message_id=None,
    )
    if one.place is not None:
        store.db.run(
            "UPDATE messages SET kind = 'entry', done = 'registrado', text = NULL,"
            " transaction_id = ?2, user_id = ?3, device_key = ?4 WHERE id = ?1",
            one.place,
            transaction_id,
            person,
            key,
        )
        store.items_changed([one.place])
    reword(store, one.fixo)  # what a later one is estimated at
    return one.place is not None


def wait_again(store: Store, transaction_id: int) -> None:
    """The lançamento that came of a previsto is being taken out for good, as if it had never been. Its line in the conversa, if it had
    one, is the one of the previsto again."""
    for row in store.db.rows(
        "SELECT fixo_id, month FROM previstos WHERE transaction_id = ?1", transaction_id
    ):
        place = store.db.value(
            "UPDATE messages SET kind = 'text', done = NULL, text = '', transaction_id = NULL, user_id = NULL,"
            " device_key = NULL WHERE id = (SELECT min(id) FROM messages WHERE transaction_id = ?1"
            " AND kind = 'entry' AND done = 'registrado') RETURNING id",
            transaction_id,
        )
        key = (row["fixo_id"], row["month"])
        _keep(store, key, transaction_id=None, settled_by=None, message_id=place)
        reword(store, row["fixo_id"], ENDED)


def dismiss(store: Store, fixo: int, month: str, person: int) -> Previsto:
    """There was none that month. The fixo goes on as it is."""
    with store.db.transaction():
        now = previstos.one(store.db, fixo, month)
        if now is None or now.status != "dismissed" or now.by_id != person:
            now = _waiting(store, fixo, month, person)
            _keep(store, (fixo, month), dismissed=1, transaction_id=None, settled_by=person)
            reword(store, fixo)
            store.log(None, person, "dismiss_previsto", {"fixo": fixo, "month": month}, True, "")
        found = previstos.one(store.db, fixo, month)
    assert found is not None  # noqa: S101 - it was there just before
    return found


def expect_again(store: Store, fixo: int, month: str, person: int) -> None:
    """Somebody said by mistake that there was none that month."""
    with store.db.transaction():
        one = previstos.one(store.db, fixo, month)
        if one is None:
            raise NotExpected
        if one.status == "dismissed":
            _keep(store, one.key, dismissed=0, settled_by=None)
            reword(store, fixo)
            store.log(None, person, "expect_again", {"fixo": fixo, "month": month}, True, "")


# --- what people tell, and what was expected --------------------------------------------------------


@dataclass(frozen=True)
class Match:
    """What a payment that somebody told of has to do with what was expected."""

    surely: Previsto | None = None
    perhaps: Sequence[Previsto] = field(default=())
    recorded: Sequence[int] = field(default=())  # lançamentos of previstos that it may be again


def match(
    store: Store,
    *,
    kind: str,
    cents: int,
    counterparty: str,
    categories: Collection[str],
    description: str,
    day: dt.date,
) -> Match:
    """It is surely the previsto when the same counterparty is expected to be paid (or to pay) once
    around that day, with that amount. Another amount, a day far from it, two that fit, or one that
    only resembles it leave a doubt."""
    party, about = normalize(counterparty), f" {normalize(description)} "

    def same_party(one: Previsto) -> bool:
        return normalize(one.counterparty) == party

    def resembles(one: Previsto) -> bool:
        if abs(one.day - day) > NEAR:
            return False
        # A payment that is told has the one that nheww chose, or more that somebody named, and so has the fixo.
        same = filing.same(one.categories, categories) or (
            bool(categories and one.categories) and filing.within(one.categories, categories)
        )
        same_amount = one.cents == cents and same
        return f" {normalize(one.name)} " in about or (same_amount and not one.estimate)

    expected = [one for one in previstos.waiting(store.db, day + AHEAD) if one.kind == kind]
    like = [one for one in expected if same_party(one)]
    if len(like) == 1 and _right_amount(like[0], cents) and abs(like[0].day - day) <= NEAR:
        return Match(surely=like[0])
    if like := like or [one for one in expected if resembles(one)]:
        return Match(perhaps=like)
    months = {month_of(day - NEAR), month_of(day), month_of(day + NEAR)}
    settled = [
        one.transaction_id
        for month in sorted(months)
        for one in previstos.of_month(store.db, month)
        if one.transaction_id is not None
        and (one.kind, one.cents) == (kind, cents)
        and same_party(one)
        and abs(one.day - day) <= NEAR
    ]
    # One that was confirmed late is far from its previsto's day, and may be near this one.
    settled += [
        row["id"]
        for row in store.db.rows(
            "SELECT t.id, c.name FROM previstos p JOIN transactions t ON t.id = p.transaction_id"
            " JOIN counterparties c ON c.id = t.counterparty_id WHERE t.status = 'confirmed'"
            " AND t.kind = ?1 AND t.amount_cents = ?2 AND t.occurred_on BETWEEN ?3 AND ?4",
            kind,
            cents,
            day - NEAR,
            day + NEAR,
        )
        if row["id"] not in settled and normalize(row["name"]) == party
    ]
    return Match(recorded=settled)


def said_of(one: Previsto) -> str:
    """In a notice, once a message settled it. How much it came to, its lançamento says: this stays
    when that is erased."""
    return f"Era o previsto do dia {one.day:%d/%m}: {one.name}."


def _right_amount(one: Previsto, cents: int) -> bool:
    if one.varies:
        return one.cents <= 2 * cents and cents <= 2 * one.cents
    return one.cents == cents


# --- what an extrato has, and what was expected --------------------------------------------------------


def confirmed(
    store: Store, *, kind: str, cents: int, day: dt.date, is_party: Callable[[str], bool]
) -> list[Previsto]:
    """Those that were expected around that day with that amount, by the rules of `match`, and that have their lançamento. It
    may be of any day, and of what somebody thought it would come to."""
    return [
        one
        for month in sorted({month_of(day - NEAR), month_of(day), month_of(day + NEAR)})
        for one in previstos.of_month(store.db, month)
        if one.transaction_id is not None
        and one.kind == kind
        and is_party(one.counterparty)
        and abs(one.day - day) <= NEAR
        and _right_amount(one, cents)
    ]


def named(store: Store, *, kind: str, cents: int, day: dt.date, text: str) -> list[Previsto]:
    """The ones that wait, or have their lançamento, whose contraparte the words of a bank name whole, with the right amount and around
    the right day. A single word says little ("Ronalda"), and an amount that varies too: never both."""

    def is_party(counterparty: str) -> bool:
        return bankwords.names(text, counterparty) > 0

    waiting = [
        one
        for one in previstos.waiting(store.db, day + NEAR, day - NEAR)
        if one.kind == kind and is_party(one.counterparty) and _right_amount(one, cents)
    ]
    found = waiting + confirmed(store, kind=kind, cents=cents, day=day, is_party=is_party)
    return [
        one for one in found if one.cents == cents or bankwords.names(text, one.counterparty) > 1
    ]


def of_another_month(store: Store, transaction_id: int, day: dt.date) -> bool:
    """Is a lançamento what a fixo came to in another month, while the previsto of this one waits? Confirmed late, it is near the day on
    which the next one is paid, and of the same amount."""
    for one in previstos.of_transactions(store.db, [transaction_id]):
        if abs(one.day - day) > NEAR and any(
            other.fixo == one.fixo for other in previstos.waiting(store.db, day + NEAR, day - NEAR)
        ):
            return True
    return False
