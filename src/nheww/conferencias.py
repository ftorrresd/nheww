"""A conferência: an extrato of the casa is compared with the ledger, so that what the bank has and what people told
become one.

**Its life** is one row and its step (the schema lists them). A file that is an extrato opens one (`open`), and is in it once it
is read (`put_in`); one that is being read, or that nheww asks something about, is one of its `readings` until then (reading.py). A person says
"Pode conferir" (`begin`), which counts once nothing is being read, reconciling.py does what there is to do, and it ends when nothing waits or a person says so
(`end`). One that waits is taken away with the message it came in (`withdraw`), or when a person says so (`discard`). The casa has one at a time.
All that one did can be undone (undoing.py), and then it is as if it had never been: only its movimentos are left, and who undid it.

**What a movimento came to** (`Came`) is worked out of what was written of it: the lançamento it is (`conciliacoes`), with the change
that was made to that one then, or the pending lançamento that people are to complete (`pending_entries`).
"""

from __future__ import annotations

import html
from collections.abc import Collection, Iterable, Mapping, Sequence
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from sqlite3 import Row
from typing import TYPE_CHECKING, Any, Literal, get_args

from . import bankwords
from .comparing import off
from .db import Database
from .extrato import Extrato

if TYPE_CHECKING:
    from .store import Store


Step = Literal["collecting", "comparing", "asking", "finished"]
# What a movimento came to. "right": people had told it so; "corrected": with another amount or day; "added": nobody had, or a
# person completed it since; "waits"; "out": people took it out; "undone": nothing any more, as all of its conferência.
Came = Literal["right", "corrected", "added", "waits", "out", "undone"]
# Why a person has to say what one is. The first four the program tells by itself, from the bank's words (bankwords.Apart).
Why = Literal["fatura", "cash", "yield", "ours", "expected", "which", "what_for", "unclear"]

SILENCE = timedelta(days=3)  # without an answer, and it ends by itself

WITHDRAWN = "A mensagem com o extrato foi apagada, e a conferência também."
DISCARDED = "descartou esta conferência. Nada mudou nos lançamentos."


class Gone(LookupError):
    """There is no such conferência, or not any more."""


class Unfinished(Exception):
    """The casa has one that did not end yet."""


class Unread(Exception):
    """An extrato of it is still being read, or waits for a person to say something about it."""


class Begun(Exception):
    """It is not only waiting any more."""


@dataclass(frozen=True)
class BeingRead:
    """An extrato that is not in it yet."""

    attachment: int
    name: str  # of the file, "" when nobody gave it one
    kind: str  # an AttachmentKind
    format: str | None
    sure: bool  # False: a person is asked whether it is an extrato
    may_be: tuple[
        tuple[int, str], ...
    ]  # contas by number and name: a person is asked which. (): it is known
    conta: str | None  # its name
    again: bool  # the sum was wrong, and it is read a second time
    lines: int  # 0: it was not opened yet
    done: int  # lines that are accounted for
    read: bool  # it only waits for what is asked


@dataclass(frozen=True)
class OfConta:
    """One of its extratos."""

    conta: int
    name: str  # of the conta, as it is called now
    first: date
    last: date
    count: int  # movimentos
    closing: int | None
    off: int | None  # comparing.off: 0 when the sum is right, None when it could not be checked
    unread: int
    opening: int | None
    missed: tuple[Mapping[str, Any], ...]  # {"says", "lines"}: what of the file was not read


@dataclass(frozen=True)
class Conferencia:
    id: int
    place: int  # of its item in the conversa
    step: Step
    ended_by: str | None
    extratos: tuple[OfConta, ...]
    readings: tuple[BeingRead, ...]
    count: int  # movimentos
    came: Mapping[Came, int]  # how many came to what
    waits: tuple[int, ...]  # the cents of each that waits
    ended_at: datetime | None = None
    undone_by: str | None = None
    undone_at: datetime | None = None  # None: it was not

    @property
    def right(self) -> int:
        return self.came["right"]


@dataclass(frozen=True)
class Waiting:
    """What a person has to say what it is: a pending lançamento."""

    id: int
    movimento: int
    conferencia: int
    conta: int
    day: date  # these two are the movimento's
    cents: int
    text: str
    called: str
    why: Why
    may_be: tuple[int, ...]  # lançamentos
    isnt: frozenset[int]  # and the ones that somebody said it is not
    draft: Mapping[str, Any]  # what is known of it
    status: Literal["open", "recorded", "discarded"]
    entry: int | None  # the lançamento it became
    by: int | None  # who said so

    @property
    def counterparty(self) -> str | None:
        return self.draft.get("counterparty")

    @property
    def method(self) -> str:
        return self.draft["method"]


@dataclass(frozen=True)
class Seen:
    """A movimento, on the page."""

    id: int
    day: date
    cents: int
    text: str
    called: str
    conta: int
    entry: int | None  # the lançamento it is
    came: Came
    before: Mapping[str, str]  # of a corrected one, what was not right: "amount", "date"
    after: Mapping[str, str]
    doubt: int | None  # the pending lançamento, while it waits for a person
    left_out: bool  # what was written with the extrato said to leave it out
    isnt: frozenset[int] = frozenset()  # as in Waiting
    adds_up: bool = False  # one of the yields that its lançamento is (yields.py)
    saving: int | None = None  # the money of a meta that it is, when it is no lançamento


# --- what there is ----------------------------------------------------------------------------------------

PUT_RIGHT = ("amount", "date")


def one(db: Database, number: int) -> Conferencia:
    found = _find(db, "f.id = ?1", number)
    if found is None:
        raise Gone
    return found


def shown_at(db: Database, place: int) -> Conferencia | None:
    """The one whose item is at this place of the conversa."""
    return _find(db, "f.message_id = ?1", place)


def movimentos(db: Database, number: int) -> list[Seen]:
    """All of its extratos, in the order of their days."""
    return [
        _seen(row)
        for row in db.rows(
            "SELECT m.*, e.conta_id, c.movimento_id AS settled, t.id AS entry, h.done, h.fields,"
            " p.id AS pending, p.status AS pending_status, p.not_these, f.undone_at, s.id AS saving, COALESCE(c.adds_up, 0) AS adds_up,"
            " c.adds_up AND EXISTS (SELECT 1 FROM entry_changes r WHERE r.transaction_id = t.id AND r.done = 'registrado'"
            " AND r.conferencia_id IS NOT NULL) AS nobody_told FROM movimentos m"
            " JOIN extratos e ON e.id = m.extrato_id JOIN conferencias f ON f.id = e.conferencia_id"
            " LEFT JOIN conciliacoes c ON c.movimento_id = m.id"
            # One that is excluded stands for nothing, until it is brought back.
            " LEFT JOIN transactions t ON t.id = c.transaction_id AND t.status = 'confirmed'"
            " LEFT JOIN savings s ON s.id = c.saving_id AND s.excluded_at IS NULL"
            " LEFT JOIN entry_changes h ON h.id = c.change_id"
            " LEFT JOIN pending_entries p ON p.movimento_id = m.id AND p.asked_by IS NULL"
            " WHERE e.conferencia_id = ?1 ORDER BY m.occurred_on, m.id",
            number,
        )
    ]


def _seen(row: Row) -> Seen:
    fields = [one for one in row["fields"] or () if one["field"] in PUT_RIGHT]
    came: Came
    if row["undone_at"] is not None:
        came = "undone"
    elif row["entry"] is not None:
        # The yields of a month that an extrato added: more of them is no correction.
        added = row["done"] == "registrado" or (row["nobody_told"] and bool(fields))
        came = "added" if added else "corrected" if fields else "right"
    elif row["saving"] is not None:
        came = "right"
    elif row["settled"] is not None or row["pending_status"] == "discarded":
        came = "out"
    else:
        came = "waits"
    return Seen(
        id=row["id"],
        day=row["occurred_on"],
        cents=row["cents"],
        text=row["text"],
        called=row["called"],
        conta=row["conta_id"],
        entry=row["entry"],
        came=came,
        before={one["field"]: one["before"] for one in fields} if came == "corrected" else {},
        after={one["field"]: one["after"] for one in fields} if came == "corrected" else {},
        doubt=row["pending"] if row["pending_status"] == "open" else None,
        left_out=bool(row["left_out"]) and came == "out",
        isnt=frozenset(row["not_these"] or ()),
        adds_up=bool(row["adds_up"]),
        saving=row["saving"],
    )


def of_sums(there: Iterable[Seen]) -> dict[int, Came]:
    """What the lançamentos that add up several movimentos of a conferência came to in it. What was there already says nothing of what else came."""
    found: dict[int, Came] = {}
    for each in there:
        if each.adds_up and each.entry is not None and found.get(each.entry, "right") == "right":
            found[each.entry] = each.came
    return found


def waiting(db: Database, number: int) -> Waiting:
    """The pending lançamento with this number, whatever became of it. Raises Gone when an extrato told no such one."""
    found = _waiting(db, "p.id = ?1 AND p.asked_by IS NULL", number)
    if not found:
        raise Gone
    return found[0]


def bank_says(db: Database, entry: int) -> list[tuple[date, int]]:
    """The day and the amount of each movimento that a lançamento is."""
    return [
        (row["occurred_on"], row["cents"])
        for row in db.rows(
            "SELECT DISTINCT m.occurred_on, m.cents FROM conciliacoes c JOIN movimentos m ON m.id = c.movimento_id"
            " WHERE c.transaction_id = ?1 ORDER BY m.occurred_on, m.id",
            entry,
        )
    ]


def asking(db: Database) -> tuple[int, int, datetime] | None:
    """The one that asks people now, the place of its item, and since when its question of now is there; None: none does."""
    row = db.row("SELECT id, message_id, active_at FROM conferencias WHERE step = 'asking'")
    return (row["id"], row["message_id"], row["active_at"]) if row else None


def all_waiting(db: Database, number: int) -> list[Waiting]:
    """What waits for people in a conferência."""
    return _waiting(
        db, "e.conferencia_id = ?1 AND p.status = 'open' AND p.asked_by IS NULL", number
    )


def answered(db: Database, number: int) -> list[Waiting]:
    """What people answered in a conferência."""
    return _waiting(
        db, "e.conferencia_id = ?1 AND p.status <> 'open' AND p.settled_by IS NOT NULL", number
    )


def _waiting(db: Database, which: str, value: int) -> list[Waiting]:
    return [
        Waiting(
            id=row["id"],
            movimento=row["movimento_id"],
            conferencia=row["conferencia_id"],
            conta=row["conta_id"],
            day=row["occurred_on"],
            cents=row["cents"],
            text=row["text"],
            called=row["called"],
            why=row["why"],
            may_be=tuple(row["may_be"]),
            isnt=frozenset(row["not_these"]),
            draft=row["draft"],
            status=row["status"],
            entry=row["transaction_id"],
            by=row["settled_by"],
        )
        for row in db.rows(
            "SELECT p.*, m.occurred_on, m.cents, m.text, m.called, e.conta_id, e.conferencia_id FROM pending_entries p"
            " JOIN movimentos m ON m.id = p.movimento_id JOIN extratos e ON e.id = m.extrato_id"
            f" WHERE {which} ORDER BY m.occurred_on, m.id",
            value,
        )
    ]


def _find(db: Database, which: str, value: int) -> Conferencia | None:
    row = db.row(
        "SELECT f.id, f.message_id, f.step, f.ended_at, f.undone_at, u.name AS ended_by, w.name AS undone_by"
        " FROM conferencias f LEFT JOIN users u ON u.id = f.ended_by"
        f" LEFT JOIN users w ON w.id = f.undone_by WHERE {which}",
        value,
    )
    if row is None:
        return None
    of = tuple(
        OfConta(
            conta=r["conta_id"],
            name=r["name"],
            first=r["first_day"],
            last=r["last_day"],
            count=r["there"],
            closing=r["closing_cents"],
            off=off(r["opening_cents"], [r["total"]], r["closing_cents"]),
            unread=r["unread"],
            opening=r["opening_cents"],
            missed=tuple(r["missed"]),
        )
        for r in db.rows(
            "SELECT e.*, a.name, count(m.id) AS there, sum(m.cents) AS total FROM extratos e"
            " JOIN contas a ON a.id = e.conta_id JOIN movimentos m ON m.extrato_id = e.id"
            " WHERE e.conferencia_id = ?1 GROUP BY e.id ORDER BY e.id",
            row["id"],
        )
    )
    came: dict[Came, int] = {one: 0 for one in get_args(Came)}
    waits = []
    there = movimentos(db, row["id"])
    sums = of_sums(there)
    for of_sum in sums.values():
        came[of_sum] += 1  # thirty yields are one lançamento
    for each in there:
        if each.adds_up and each.entry in sums:
            continue
        came[each.came] += 1
        if each.came == "waits":
            waits.append(each.cents)
    return Conferencia(
        id=row["id"],
        place=row["message_id"],
        step=row["step"],
        ended_by=row["ended_by"],
        extratos=of,
        readings=_readings(db, row["id"]),
        count=sum(each.count for each in of),
        came=came,
        waits=tuple(waits),
        ended_at=row["ended_at"],
        undone_by=row["undone_by"],
        undone_at=row["undone_at"],
    )


def _readings(db: Database, number: int) -> tuple[BeingRead, ...]:
    names: dict[int, str] = {}
    rows = db.rows(
        "SELECT r.*, a.name, a.kind, a.format, c.name AS conta,"
        " (SELECT count(*) FROM reading_lines l WHERE l.attachment_id = r.attachment_id) AS lines,"
        " (SELECT count(*) FROM reading_lines l WHERE l.attachment_id = r.attachment_id"
        "   AND l.outcome IS NOT NULL) AS done"
        " FROM readings r JOIN attachments a ON a.id = r.attachment_id"
        " LEFT JOIN contas c ON c.id = r.conta_id WHERE r.conferencia_id = ?1 ORDER BY r.attachment_id",
        number,
    )
    if any(row["may_be"] for row in rows):
        names = {
            row["id"]: row["name"]
            for row in db.rows("SELECT id, name FROM contas WHERE removed_at IS NULL")
        }
    return tuple(
        BeingRead(
            attachment=row["attachment_id"],
            name=row["name"] or "",
            kind=row["kind"],
            format=row["format"],
            sure=bool(row["sure"]),
            may_be=tuple((n, names[n]) for n in row["may_be"] if n in names)
            if row["conta"] is None
            else (),
            conta=row["conta"],
            again=row["time"] == 2,
            lines=row["lines"],
            done=row["done"],
            read=row["extrato"] is not None,
        )
        for row in rows
    )


def _in_words(one: Conferencia) -> str:
    """What its item says where only words fit: quoted in a reply, found in a search, in a notification."""
    undone = f"Desfeita por {one.undone_by}." if one.undone_at is not None else ""
    if not one.extratos:
        return html.escape(f"Conferência de extratos: {undone or 'lendo o arquivo.'}", quote=False)
    of = "; ".join(
        f"{each.name}, de {each.first:%d/%m} a {each.last:%d/%m}" for each in one.extratos
    )
    count = "1 movimentação" if one.count == 1 else f"{one.count} movimentações"
    return html.escape(f"Conferência de extratos: {of}, {count}. {undone}".rstrip(), quote=False)


# --- what is done to one ----------------------------------------------------------------------------------


class Conferencias:
    def __init__(self, store: Store) -> None:
        self._store, self._db = store, store.db

    def is_unfinished(self) -> bool:
        return bool(self._db.value("SELECT 1 FROM conferencias WHERE step <> 'finished'"))

    def open(self, *, person: int, reply_to: int) -> int:
        """An extrato arrived, in a message. -> the number of the conferência. Raises Unfinished."""
        db = self._db
        with db.transaction():
            if self.is_unfinished():
                raise Unfinished
            place = self._store.add_line("", kind="notice", user_id=person, reply_to=reply_to)
            number = db.value(
                "INSERT INTO conferencias (message_id, active_at) VALUES (?1, now()) RETURNING id",
                place,
            )
            self._store.say_instead(place, _in_words(one(db, number)))
            return number

    def put_in(
        self,
        number: int,
        extrato: Extrato,
        conta: int,
        attachment: int,
        *,
        missed: Sequence[Mapping[str, Any]] = (),
        left_out: Collection[int] = (),
    ) -> None:
        """An extrato that was read, of a conta. `left_out`: the movimentos of it, counted from 0, that whoever sent it said
        to leave out."""
        db = self._db
        with db.transaction():
            within = db.value(
                "INSERT INTO extratos (conferencia_id, attachment_id, conta_id, first_day, last_day,"
                " opening_cents, closing_cents, unread, missed)"
                " VALUES (?1, ?2, ?3, ?4, ?5, ?6, ?7, ?8, ?9) RETURNING id",
                number,
                attachment,
                conta,
                extrato.first,
                extrato.last,
                self.opening_of(extrato, conta),
                extrato.closing,
                extrato.unread,
                list(missed),
            )
            for n, each in enumerate(extrato.movimentos):
                movimento = db.value(
                    "INSERT INTO movimentos (extrato_id, occurred_on, cents, text, bank_key, called, left_out)"
                    " VALUES (?1, ?2, ?3, ?4, ?5, ?6, ?7) RETURNING id",
                    within,
                    each.day,
                    each.cents,
                    each.text,
                    each.key,
                    bankwords.called(each.text),
                    n in left_out,
                )
                if n in left_out:
                    db.run(
                        "INSERT INTO conciliacoes (movimento_id, said_by) VALUES (?1, 'person')",
                        movimento,
                    )
            now = one(db, number)
            self._store.say_instead(now.place, _in_words(now))

    def opening_of(self, extrato: Extrato, conta: int) -> int | None:
        """The balance before its first movimento. When it does not say, what the extrato that ends on the day before closed with."""
        if extrato.opening is not None:
            return extrato.opening
        return self._closed_before(conta, extrato.first)

    def _closed_before(self, conta: int, first: date) -> int | None:
        """What the extrato that ends on the day before closed with."""
        return self._db.value(
            "SELECT e.closing_cents FROM extratos e JOIN conferencias f ON f.id = e.conferencia_id"
            " WHERE e.conta_id = ?1 AND e.last_day = ?2 AND e.closing_cents IS NOT NULL AND f.undone_at IS NULL"
            " ORDER BY e.id DESC LIMIT 1",
            conta,
            first - timedelta(days=1),
        )

    def begin(self, number: int) -> None:
        """Somebody said "Pode conferir". Said again, it changes nothing. Raises Gone, and Unread."""
        with self._db.transaction():
            now = one(self._db, number)
            if now.step == "collecting" and (now.readings or not now.extratos):
                raise Unread
            self.go_on(number, "comparing", ("collecting",))

    def discard(self, number: int, person: str) -> None:
        """Somebody does not want it, before it began: it is as if the extratos had never come. Raises Gone, and Begun."""
        with self._db.transaction():
            if one(self._db, number).step != "collecting":
                raise Begun
            self.take_away(number, f"{html.escape(person, quote=False)} {DISCARDED}")

    def take_away(self, number: int, says: str) -> None:
        """One that did not begin, with all of it. `says`: what its item says from now on, as light HTML."""
        with self._db.transaction():
            place = one(self._db, number).place
            self._db.run("DELETE FROM conferencias WHERE id = ?1", number)
            self._store.say_instead(place, says)

    def end(self, number: int, person: int) -> None:
        """Somebody ends it with whatever is left. Of two people, the first did. Raises Gone."""
        with self._db.transaction():
            if one(self._db, number).step == "collecting":  # nothing came of it, and nobody is told
                self._db.run("UPDATE conferencias SET told = 2 WHERE id = ?1", number)
            self.go_on(number, "finished", ("collecting", "comparing", "asking"), person)

    def end_silent(self, now: datetime) -> datetime | None:
        """End the one that nobody answered for so long. What was left can be answered on its page. -> when to look again;
        None: none asks."""
        row = self._db.row("SELECT id, active_at FROM conferencias WHERE step = 'asking'")
        if row is None:
            return None
        if now < (due := row["active_at"] + SILENCE):
            return due
        self.go_on(row["id"], "finished", ("asking",))
        return None

    def touched(self, number: int) -> None:
        """Somebody answered."""
        self._db.run("UPDATE conferencias SET active_at = now() WHERE id = ?1", number)

    def go_on(
        self, number: int, step: Step, from_steps: Iterable[Step], by: int | None = None
    ) -> None:
        with self._db.transaction():
            now = one(self._db, number)
            if now.step in from_steps:
                self._db.run(
                    "UPDATE conferencias SET step = ?2, ended_by = ?3 WHERE id = ?1",
                    number,
                    step,
                    by,
                )
                if step == "asking":
                    self.touched(number)
                    if all_waiting(self._db, number):
                        self._db.run(
                            "UPDATE conferencias SET asked_at = COALESCE(asked_at, now()) WHERE id = ?1",
                            number,
                        )
                if step == "finished":
                    self._db.run("UPDATE conferencias SET ended_at = now() WHERE id = ?1", number)
                self._store.items_changed([now.place])

    def undone(self, number: int, person: int) -> None:
        """It is nothing any more: undoing.py took back what it did, in the transaction this is in."""
        self._db.run(
            "UPDATE conferencias SET step = 'finished', ended_at = COALESCE(ended_at, now()), told = 2,"
            " undone_by = ?2, undone_at = now() WHERE id = ?1",
            number,
            person,
        )
        now = one(self._db, number)
        self._store.say_instead(now.place, _in_words(now))

    # --- when something else changes ---------------------------------------------------------------------

    def withdraw(self, message: int) -> None:
        """The message is being deleted. What nobody told nheww to compare yet goes with it; what was compared
        stays, as all that was recorded does."""
        row = self._db.row(
            "SELECT f.id FROM conferencias f WHERE f.step = 'collecting' AND f.id IN ("
            " SELECT e.conferencia_id FROM extratos e JOIN attachments a ON a.id = e.attachment_id"
            "  WHERE a.message_id = ?1"
            " UNION SELECT r.conferencia_id FROM readings r JOIN attachments a ON a.id = r.attachment_id"
            "  WHERE a.message_id = ?1)",
            message,
        )
        if row is not None:
            self.take_away(row["id"], WITHDRAWN)

    def renamed(self, conta: int) -> None:
        """A conta is called something else."""
        for row in self._db.rows(
            "SELECT DISTINCT conferencia_id FROM extratos WHERE conta_id = ?1 ORDER BY 1", conta
        ):
            now = one(self._db, row["conferencia_id"])
            self._store.say_instead(now.place, _in_words(now))
