"""Undoing a conferência: the ledger is as if its extratos had never been sent. Only a person does it, logged in, after confirming,
while it is open and for 30 days after it ended.

nheww has no way in here, as with exclusion.py: `undo` asks for the device a person is logged in with, only the HTTP interface
(web/conferencias.py) calls it, and nothing a run of the model can reach imports this module: a test looks.

**There is no list of what a conferência can do.** Every write of one to the ledger is a row of `entry_changes` with its number, and with
the rows it wrote (`touched`), as they were and as they became. Undoing puts those back, the last one first. What is new goes. **Whatever
else a conferência comes to do** is undone as well if it

- writes to a lançamento or its purchase through Store.add and Store.correct with `conferencia=`, or keeps its change itself with
  `touched=Store.differences(...)`;
- never deletes a row of one (excluding is no deleting);
- says which lançamento a movimento is in `conciliacoes`, and what it asks in `pending_entries`, by the movimento;
- keeps anything else in a table that follows from these, or is taken back in `_forget`. A lançamento that adds up what several extratos
  have is added up again (`_add_up_again`).

What was learned from its answers needs nothing: it is read from the conciliações, which go.

**What stays** (`_plan` decides, and the confirmation counts the same):

- A lançamento that a person corrected after the conferência had written to it, in the app or by asking nheww, whatever they corrected. It
  stays as it is, all of it. What was done in one go stays or goes in one go: the parcelas that one movimento added, for instance.
- One that a person excluded stays excluded. If it is brought back it is as it was before the conferência; one that the conferência had
  added is brought back as it was excluded, until its 30 days are over.
- One that another conferência has too, by a movimento that was settled after this one had done its part. That extrato says the same, so
  the lançamento stays as both have it, and what was done to it is from then on what that conferência did. Undone in its turn, it takes that back.
  The other way round nothing has to stay: what an earlier one had found before is not touched, and what it only got from an answer
  given here is asked there again.
"""

from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass, field, replace
from datetime import date
from sqlite3 import Row
from typing import Any, Literal

from . import bankwords, conferencias, confirming, exclusion, yields
from .conferencias import Conferencia, Conferencias
from .db import Database
from .models import Device
from .reconciling import ask
from .settling import Doubt
from .store import Store

Why = Literal["changed", "elsewhere"]

GONE = exclusion.Words(
    entry="O lançamento que estava aqui veio de uma conferência que foi desfeita.",
    listed="saiu com a conferência desfeita",
)


class TooLate(Exception):
    """It ended more than 30 days ago."""


@dataclass(frozen=True)
class Undoing:
    """What undoing a conferência comes to: numbers of lançamentos, one for a purchase in parcelas."""

    back: tuple[int, ...]  # are again as they were
    out: tuple[int, ...]  # were added, and go
    stays: tuple[tuple[int, Why], ...]
    until: date | None  # the last day on which it can be done; None: it is not over yet
    less: frozenset[int] = (
        frozenset()
    )  # of those that stay, the yields of a month that get another sum


@dataclass
class _Plan:
    undone: list[Row] = field(default_factory=list)  # its changes, the last one first
    passed: dict[int, int] = field(default_factory=dict)  # those of another conferência from now on
    kept: dict[int, Why] = field(default_factory=dict)  # lançamentos
    excluded: set[int] = field(default_factory=set)  # added, and excluded by a person: left so
    added: set[int] = field(default_factory=set)
    replaced: set[int] = field(default_factory=set)  # of `added`, what it took out itself since
    back: set[int] = field(default_factory=set)
    of: dict[int, int] = field(default_factory=dict)  # the purchase of one, below zero, or itself


def would(store: Store, one: Conferencia) -> Undoing | None:
    """What undoing it now comes to. None: it cannot be undone, or there is nothing to undo."""
    if one.undone_at is not None or one.step == "collecting":
        return None
    until = _until(store, one)
    if until is not None and store.db.today() > until:
        return None
    found = _comes_to(_plan(store.db, one.id), until)
    elsewhere = {entry for entry, why in found.stays if why == "elsewhere"}
    less = {
        each.entry
        for each in yields.of_conferencia(store.db, one.id)
        if each.amount
        and each.entry in elsewhere
        and (there := yields.of_entry(store.db, each.entry)) is not None
        and yields.without(store.db, each.entry, one.id) != there.cents
    }
    return replace(found, less=frozenset(less))


def _comes_to(plan: _Plan, until: date | None) -> Undoing:
    def once(those: set[int]) -> tuple[int, ...]:
        by_purchase: dict[int, int] = {}
        for number in sorted(those):
            by_purchase.setdefault(plan.of[number], number)
        return tuple(by_purchase.values())

    stays = once(set(plan.kept))
    # Of a purchase of which some parcelas go and others stay, or are again one lançamento, it is told that it stays.
    others = {plan.of[number] for number in plan.kept.keys() | plan.back}
    gone = {number for number in plan.added - plan.replaced if plan.of[number] not in others}
    return Undoing(once(plan.back), once(gone), tuple((n, plan.kept[n]) for n in stays), until)


def stayed(db: Database, number: int) -> list[tuple[int, Why]]:
    """The lançamentos that an undone one left, and why. One that was excluded since is no more to be seen to."""
    return [
        (row["id"], row["why"])
        for row in db.rows(
            "SELECT t.id, s.why FROM stayed s JOIN transactions t ON t.id = s.transaction_id"
            " WHERE s.conferencia_id = ?1 AND t.status = 'confirmed' ORDER BY t.occurred_on, t.id",
            number,
        )
    ]


def undo(store: Store, number: int, device: Device) -> None:
    """All of it, or nothing. The caller holds Store.recording. Of two people, the first did it. Raises conferencias.Gone and TooLate."""
    db, person = store.db, device.person.id
    with db.transaction():
        one = conferencias.one(db, number)
        if one.undone_at is not None:
            return
        until = _until(store, one)
        if until is not None and db.today() > until:
            raise TooLate
        plan = _plan(db, number)
        added_up = yields.of_conferencia(db, number)
        sides = _sides(db, plan, number)
        _hand_over(db, number)
        for change, to in plan.passed.items():
            db.run("UPDATE entry_changes SET conferencia_id = ?2 WHERE id = ?1", change, to)
        _forget(store, number)
        writes: dict[tuple[int, bool], list[dict[str, Any]]] = defaultdict(list)
        for change in plan.undone:
            its = _entries_of(db, change)
            if not (plan.added | plan.excluded).issuperset(its):
                writes[its[0], change["purchase_id"] is not None] += [one | {"change": change["id"]} for one in change["touched"]]  # fmt: skip
        for (entry, whole), touched in writes.items():
            store.put_back(entry, touched, person, number, whole=whole)
        for entry in sorted(plan.added):
            confirming.wait_again(store, entry)
            exclusion.erase_undone(store, entry, GONE)
        for entry in sorted(plan.kept.keys() | plan.excluded):
            store.keep_change(entry, "mantido", person, conferencia=number)
            store.entries_changed("id = ?1", entry)
        for entry, why in _comes_to(plan, until).stays:
            db.run("INSERT INTO stayed (conferencia_id, transaction_id, why) VALUES (?1, ?2, ?3)", number, entry, why)  # fmt: skip
        for side in sides:
            _open_again(store, side)
        for entry in added_up:
            _add_up_again(store, entry)
        # Undone once: what is left of its changes is only told.
        db.run("UPDATE entry_changes SET touched = NULL WHERE conferencia_id = ?1", number)
        for touched in writes.values():
            for one in touched:  # a contraparte that came with it
                if (party := (one.get("after") or {}).get("counterparty_id")) is not None:
                    exclusion.forget_party(store, party)
        Conferencias(store).undone(number, person)


@dataclass(frozen=True)
class _SideOf:
    """The side of a transferência that this conferência had from the bank, when another one has the lançamento too."""

    entry: int
    name: Literal["conta", "to_conta"]
    conta: int | None  # what was there before
    filled: bool
    to: int  # the conferência that has it from now on


def _sides(db: Database, plan: _Plan, number: int) -> list[_SideOf]:
    found = []
    for entry in (one for one, why in plan.kept.items() if why == "elsewhere"):
        if db.value("SELECT kind FROM transactions WHERE id = ?1", entry) != "transfer":
            continue
        first = next((change for change in sorted(plan.passed) if _wrote(db, change, entry)), None)
        if first is None:
            continue
        # As it was before that change: what the first one that came to a column found there, or what is there now.
        was: dict[str, Any] | None = dict(
            db.row("SELECT * FROM transactions WHERE id = ?1", entry) or {}
        )
        since = [
            one
            for row in db.rows("SELECT id FROM entry_changes WHERE id >= ?1 AND transaction_id = ?2 AND touched IS NOT NULL ORDER BY id DESC", first, entry)
            for one in _wrote(db, row["id"], entry)
        ]  # fmt: skip
        for one in since:
            was = None if one["before"] is None else (was or {}) | one["before"]
        for name in ("conta", "to_conta"):
            sign = "<" if name == "conta" else ">"
            if not db.value(
                "SELECT 1 FROM conciliacoes c JOIN movimentos m ON m.id = c.movimento_id JOIN extratos e ON e.id = m.extrato_id"
                f" WHERE c.transaction_id = ?1 AND e.conferencia_id = ?2 AND m.cents {sign} 0",
                entry,
                number,
            ):
                continue
            conta, filled = None, False
            if was is not None:
                had: str | None = name
                if was["kind"] != "transfer":
                    # A gasto has only the conta it left, and a receita the one it reached.
                    had = "conta" if (was["kind"] == "income") == (name == "to_conta") else None
                if had is not None:
                    conta, filled = was[f"{had}_id"], bool(was[f"{had}_filled"])
            found.append(_SideOf(entry, name, conta, filled and conta is not None, plan.passed[first]))  # type: ignore[arg-type]  # fmt: skip
    return found


def _wrote(db: Database, change: int, entry: int) -> list[dict[str, Any]]:
    """What a change did to this lançamento."""
    touched = db.value("SELECT touched FROM entry_changes WHERE id = ?1", change)
    return [one for one in touched or () if one["table"] == "transactions" and one["id"] == entry]


def _open_again(store: Store, one: _SideOf) -> None:
    """The extrato that said it is gone, so that side is again as it was before: another extrato, or a person, may say it."""
    sign = "<" if one.name == "conta" else ">"
    if store.db.value(
        "SELECT 1 FROM conciliacoes c JOIN movimentos m ON m.id = c.movimento_id"
        f" WHERE c.transaction_id = ?1 AND m.cents {sign} 0",
        one.entry,
    ):
        return
    store.correct(
        one.entry,
        {f"{one.name}_id": one.conta},
        guessed={one.name} if one.filled else (),
        conferencia=one.to,
    )


def _add_up_again(store: Store, one: yields.Before) -> None:
    """What another conferência has of the yields of a month is their sum from now on. When that would be of less than nothing, people are asked
    what was taken."""
    left = yields.add_up_again(store, one)
    if left is None:
        return
    db = store.db
    for number in {row["conferencia_id"] for row in db.rows("SELECT e.conferencia_id FROM movimentos m JOIN extratos e ON e.id = m.extrato_id JOIN json_each(?1) j ON j.value = m.id", left)}:  # fmt: skip
        for each in conferencias.movimentos(db, number):
            if each.id in left:
                db.run("DELETE FROM conciliacoes WHERE movimento_id = ?1 OR by_twin = ?1", each.id)
                ask(db, each, Doubt("unclear" if bankwords.taxed(each.text) else "yield"))
        store.items_changed([conferencias.one(db, number).place])
    exclusion.erase_undone(store, one.entry, GONE)


def _until(store: Store, one: Conferencia) -> date | None:
    return None if one.ended_at is None else exclusion.last_day(one.ended_at, store.tz)


# --- what is to be done ------------------------------------------------------------------------------------


def _entries_of(db: Database, change: Row) -> list[int]:
    """The lançamentos that a change was done to. One that had nothing to put right wrote no row."""
    wrote = [each["id"] for each in change["touched"] if each["table"] == "transactions"]
    if wrote or change["transaction_id"] is not None:
        return wrote or [change["transaction_id"]]
    rows = db.rows("SELECT id FROM transactions WHERE purchase_id = ?1", change["purchase_id"])
    return [row["id"] for row in rows]


def _plan(db: Database, number: int) -> _Plan:
    plan = _Plan()
    changes = db.rows(
        "SELECT id, done, transaction_id, purchase_id, touched FROM entry_changes"
        " WHERE conferencia_id = ?1 AND touched IS NOT NULL ORDER BY id",
        number,
    )
    entries = {change["id"]: _entries_of(db, change) for change in changes}
    first: dict[int, int] = {}
    for change in changes:
        for entry in entries[change["id"]]:
            first.setdefault(entry, change["id"])
    row = {entry: db.row("SELECT id, status, purchase_id, excluded_in FROM transactions WHERE id = ?1", entry) for entry in first}  # fmt: skip
    first = {entry: change for entry, change in first.items() if row[entry] is not None}
    entries = {change: [one for one in those if one in first] for change, those in entries.items()}
    plan.of = {one: -(row[one]["purchase_id"] or 0) or one for one in first}

    others = _others(db, number)
    changed = {entry for entry, change in first.items() if _changed_since(db, row[entry], change)}
    # What was done in one go stays in one go, and with it all else that was done to the same ones.
    grew = True
    while grew:
        grew = False
        for those in entries.values():
            if changed.intersection(those) and not changed.issuperset(those):
                changed.update(those)
                grew = True
    plan.kept = dict.fromkeys((one for one in changed if row[one]["status"] == "confirmed"), "changed")  # fmt: skip
    for change in reversed(changes):
        its = entries[change["id"]]
        after = [conferencia for one in its for conferencia, seen in others[one] if seen >= change["id"]]  # fmt: skip
        after += _with_its_purchase(db, number, change)
        if after:
            plan.passed[change["id"]] = min(after)
            before = _before(db, number, change)  # parcelas that no other conferência would have
            for one in its:
                if row[one]["status"] != "confirmed":
                    continue
                if one in before and one not in changed:
                    plan.added.add(one)
                else:
                    plan.kept.setdefault(one, "elsewhere")
        elif its and not changed.intersection(its):
            plan.undone.append(change)
            new = {each["id"] for each in change["touched"] if each["table"] == "transactions" and each["before"] is None}  # fmt: skip
            # One that this conferência itself took out again, for another that it is as well, goes like the rest of what it added.
            void = {one for one in new.intersection(its) if row[one]["status"] == "void"}
            plan.replaced |= {one for one in void if row[one]["excluded_in"] in entries}
            gone = void - plan.replaced
            plan.excluded |= gone
            plan.added |= new.intersection(its) - gone
            wrote = {each["id"]: each["before"] for each in change["touched"] if each["table"] == "transactions" and each["before"]}  # fmt: skip
            plan.back |= {one for one, was in wrote.items() if one in first and (row[one]["status"] == "confirmed" or "status" in was)}  # fmt: skip
    plan.back -= plan.added | plan.excluded | plan.kept.keys()
    return plan


def _new_parcelas(db: Database, change: Row) -> dict[int, int]:
    """The parcelas that a change added to the ledger with one purchase: their numbers, by lançamento."""
    if change["done"] != "registrado":
        return {}
    new = [each["id"] for each in change["touched"] if each["table"] == "transactions" and each["before"] is None]  # fmt: skip
    rows = db.rows("SELECT id, parcela FROM transactions WHERE parcela IS NOT NULL AND id IN (SELECT value FROM json_each(?1))", new)  # fmt: skip
    return {row["id"]: row["parcela"] for row in rows}


def _elsewhere(db: Database, number: int, change: Row) -> list[Row]:
    """The parcelas of that purchase that another conferência has on a fatura."""
    return db.rows(
        "SELECT t.parcela, e.conferencia_id FROM transactions t JOIN conciliacoes c ON c.transaction_id = t.id"
        " JOIN movimentos m ON m.id = c.movimento_id JOIN extratos e ON e.id = m.extrato_id"
        " WHERE e.conferencia_id <> ?1 AND m.cents < 0 AND t.purchase_id IN (SELECT purchase_id FROM transactions WHERE id IN (SELECT value FROM json_each(?2)))"
        " AND NOT EXISTS (SELECT 1 FROM movimentos sm JOIN extratos s ON s.id = sm.extrato_id WHERE sm.id = c.by_twin AND s.conferencia_id = ?1 AND e.conferencia_id < ?1)",
        number,
        list(_new_parcelas(db, change)),
    )


def _with_its_purchase(db: Database, number: int, change: Row) -> list[int]:
    """The conferências that would have recorded some of the parcelas that this change added: a fatura brings those that follow it."""
    if not (new := _new_parcelas(db, change)):
        return []
    return [row["conferencia_id"] for row in _elsewhere(db, number, change) if row["parcela"] <= max(new.values())]  # fmt: skip


def _before(db: Database, number: int, change: Row) -> set[int]:
    """Of the parcelas that this change added, those before all that other conferências have."""
    first = min((row["parcela"] for row in _elsewhere(db, number, change)), default=None)
    return {one for one, which in _new_parcelas(db, change).items() if first is not None and which < first}  # fmt: skip


def _changed_since(db: Database, entry: Row, change: int) -> bool:
    """Did a person correct it after that change? A conferência's own corrections are of nobody, also where an answer made them."""
    return bool(
        db.value(
            "SELECT 1 FROM entry_changes WHERE id > ?3 AND done = 'atualizado' AND conferencia_id IS NULL"
            " AND (transaction_id = ?1 OR purchase_id = ?2) LIMIT 1",
            entry["id"],
            entry["purchase_id"],
            change,
        )
    )


def _others(db: Database, number: int) -> dict[int, list[tuple[int, int]]]:
    """Of each lançamento of this one, the other conferências that have it as well: up to which change they had seen."""
    found: dict[int, list[tuple[int, int]]] = defaultdict(list)
    for row in db.rows(
        "SELECT c.transaction_id, e.conferencia_id, COALESCE(c.change_id, src.change_id, 0) AS seen,"
        " s.conferencia_id = ?1 AS from_here"
        " FROM conciliacoes c JOIN movimentos m ON m.id = c.movimento_id JOIN extratos e ON e.id = m.extrato_id"
        " LEFT JOIN conciliacoes src ON src.movimento_id = c.by_twin"
        " LEFT JOIN movimentos sm ON sm.id = c.by_twin LEFT JOIN extratos s ON s.id = sm.extrato_id"
        " WHERE e.conferencia_id <> ?1 AND c.transaction_id IS NOT NULL",
        number,
    ):
        # What an earlier one got from here goes from there.
        if not (row["from_here"] and row["conferencia_id"] < number):
            found[row["transaction_id"]].append((row["conferencia_id"], row["seen"]))
    # Two told the same transferência, and a person said so: the one that went stays out where the other one is.
    for row in db.rows(
        "SELECT touched FROM entry_changes WHERE conferencia_id = ?1 AND done = 'excluído' AND touched IS NOT NULL",
        number,
    ):
        for each in row["touched"]:
            if (stays := each.get("same_as")) is not None:
                found[each["id"]] += found.get(stays, [])
    return found


# --- its movimentos, and those of other extratos that are the same -------------------------------------------


def _hand_over(db: Database, number: int) -> None:
    """A later extrato that took over what a movimento is says so by itself from now on. An earlier one that got it from here has
    nothing again, and what it asked is asked there."""
    for row in db.rows(
        "SELECT m.id, c.by_twin, c.change_id, p.asked_by FROM movimentos m JOIN extratos e ON e.id = m.extrato_id"
        " LEFT JOIN conciliacoes c ON c.movimento_id = m.id"
        " LEFT JOIN pending_entries p ON p.movimento_id = m.id WHERE e.conferencia_id = ?1 ORDER BY m.id",
        number,
    ):
        twins = db.rows(
            "SELECT c.movimento_id AS id, e.conferencia_id FROM conciliacoes c JOIN movimentos m ON m.id = c.movimento_id"
            " JOIN extratos e ON e.id = m.extrato_id WHERE c.by_twin = ?1 ORDER BY e.conferencia_id, m.id",
            row["id"],
        )
        heir = row["by_twin"] or row["asked_by"]
        if heir is None:
            heir = next((one["id"] for one in twins if one["conferencia_id"] > number), None)
            if heir is not None:
                db.run(
                    "UPDATE conciliacoes SET by_twin = NULL, change_id = ?2 WHERE movimento_id = ?1",
                    heir,
                    row["change_id"],
                )
        if heir is None:
            db.run("DELETE FROM conciliacoes WHERE by_twin = ?1", row["id"])
        else:
            db.run("UPDATE conciliacoes SET by_twin = ?2 WHERE by_twin = ?1", row["id"], heir)
        db.run("UPDATE pending_entries SET asked_by = ?2 WHERE asked_by = ?1", row["id"], heir)


def _forget(store: Store, number: int) -> None:
    """Which lançamentos its movimentos are, and what was asked and answered of them, those that were to be left out too."""
    of_it = (
        "(SELECT m.id FROM movimentos m JOIN extratos e ON e.id = m.extrato_id"
        " WHERE e.conferencia_id = ?1)"
    )
    for table in ("conciliacoes", "pending_entries"):
        store.db.run(f"DELETE FROM {table} WHERE movimento_id IN {of_it}", number)
    store.db.run("DELETE FROM not_come WHERE extrato_id IN (SELECT id FROM extratos WHERE conferencia_id = ?1)", number)  # fmt: skip
    store.db.run("DELETE FROM absent WHERE conferencia_id = ?1", number)
    # Of a file that is still being read. Whoever reads it looks whether it is there before writing anything.
    Conferencias(store).forget_waiting(number)
