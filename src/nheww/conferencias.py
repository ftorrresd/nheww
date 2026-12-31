"""A conferência: the extratos of the casa are compared with the ledger, so that what the banks have and what people told
become one.

**Its life** is one row and its step (the schema lists them). A file that is an extrato opens one, or joins the one there is (`open`), and is in
it once it is read (`put_in`); one that is being read, or that nheww asks something about, is one of its `readings` until then (reading.py). A person says
"Pode conferir" (`begin`), or ten minutes pass without another file (`due`), reconciling.py does what there is to do, and it ends when nothing waits or a person says so
(`end`). The casa has one at a time. All that one did can be undone (undoing.py), and then it is as if it had never been: only its movimentos are left, and who undid it.

**What waits for a person holds up nobody else.** A file that nheww asks something about, and an extrato with a wrong sum (`held`), stay apart, and the others go
on without them. Once somebody says what is asked they join like any extrato that comes late: at any step, and one that asks compares again. What still waits when it ends is
left out, and people are told. One that was not compared goes with its message (`withdraw`), or when a person says so (`leave_out`; `discard` for all of them).

**A movimento in several of its extratos is one** (`_count`): of a conta and a day there are as many of one amount as the extrato has that has the most of them.
The first is compared, asked about and shown, and the others only point to it (`movimentos.same_as`).

**What a movimento came to** (`Came`) is worked out of what was written of it: the lançamento it is (`conciliacoes`), with the change
that was made to that one then, or the pending lançamento that people are to complete (`pending_entries`).

**The fatura of a cartão goes the same way** (faturas.py says what else it is). Wherever a number says whose an extrato is, one above zero is a conta, and one below zero is
the cartão of that number (`cartao_of`). A parcela that
should be on it and is not is asked about too, though it is no movimento (`not_come`; inparcelas.py has the rest).
"""

from __future__ import annotations

import html
from collections import defaultdict
from collections.abc import Collection, Iterable, Mapping, Sequence
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from sqlite3 import Row
from typing import TYPE_CHECKING, Any, Literal, get_args

from . import bankwords, cardwords, faturas, places
from .comparing import off
from .db import Database
from .extrato import Extrato
from .formats import FORMATS

if TYPE_CHECKING:
    from .store import Store


Step = Literal["collecting", "comparing", "asking", "finished"]
# What a movimento came to. "right": people had told it so; "corrected": with another amount or day; "added": nobody had, or a
# person completed it since; "waits"; "out": people took it out; "undone": nothing any more, as all of its conferência.
Came = Literal["right", "corrected", "added", "waits", "out", "undone"]
# Why a person has to say what one is. The first four the program tells by itself, from the bank's words (bankwords.Apart).
# "ahead": it seems to pay what was left of a purchase; "not_come": it is no movimento, but a parcela that is not there.
Why = Literal[
    "fatura", "cash", "yield", "ours", "expected", "which", "twice", "what_for", "unclear", "ahead", "not_come"
]  # fmt: skip

SILENCE = timedelta(days=3)  # without an answer, and it ends by itself
PATIENCE = timedelta(minutes=10)  # without another file, and it begins by itself

WITHDRAWN = "A mensagem com o arquivo foi apagada, e a conferência também."
DISCARDED = "descartou esta conferência. Nada mudou nos lançamentos."
JOINED = "✅ Este arquivo entrou na conferência que já está aberta."
SILENT = "Ninguém respondeu em três dias, e deixei este arquivo de lado. Se ainda quiser conferir, envie de novo."
LEFT = "⚠️ A conferência terminou sem {}, que {}. Se quiser conferir esse arquivo, envie de novo."
STILL_READ, STILL_ASKED = "eu ainda estava lendo", "ainda esperava uma resposta de vocês"


class Gone(LookupError):
    """There is no such conferência, or not any more."""


class Unread(Exception):
    """An extrato of it is still being read, or there is none yet that could be compared."""


class Begun(Exception):
    """It is not only waiting any more."""


# What a person is asked about a file: whether it is an extrato, which conta or cartão it is of, or to register the conta or the cartão.
AsksOfFile = Literal["is_one", "conta", "cartao", "new_conta", "new_cartao"]


@dataclass(frozen=True)
class BeingRead:
    """An extrato that is not in it yet."""

    id: int
    file: str  # what people call it: "extrato.csv", or "a foto"
    called: str  # the bank and the last digits, as far as the file says them
    asks: AsksOfFile | None
    may_be: tuple[tuple[int, str], ...]  # contas, or cartões, by number and name, to choose from
    conta: str | None  # its name, or that of its cartão
    fatura: bool  # it is of a cartão
    again: bool  # the sum was wrong, and it is read a second time
    lines: int  # 0: it was not opened yet
    done: int  # lines that are accounted for
    read: bool  # it only waits for what is asked
    working: bool  # nheww has something to do with it, whatever is asked


@dataclass(frozen=True)
class OfFatura:
    """What only a fatura has."""

    month: str
    open: bool
    closes: date | None
    due: date
    total: int | None  # None: the file does not say it
    unknown: tuple[str, ...]  # the last digits on it that nobody registered


@dataclass(frozen=True)
class OfConta:
    """One of its extratos."""

    id: int
    conta: int  # below zero: a cartão
    name: str  # of the conta, as it is called now
    first: date
    last: date
    count: int  # movimentos
    closing: int | None
    off: int | None  # comparing.off: 0 when the sum is right, None when it could not be checked
    unread: int
    opening: int | None
    missed: tuple[Mapping[str, Any], ...]  # {"says", "lines"}: what of the file was not read
    new: int  # movimentos that no extrato before it in this conferência has
    held: bool  # its sum is wrong, and nobody said yet to go on with it
    fatura: OfFatura | None = None


@dataclass(frozen=True)
class Conferencia:
    id: int
    place: int  # of its item in the conversa
    step: Step
    ended_by: str | None
    extratos: tuple[OfConta, ...]
    readings: tuple[BeingRead, ...]
    count: int  # movimentos, each once, without those of an extrato that is held while the others go on
    came: Mapping[Came, int]  # how many of these came to what
    waits: tuple[int, ...]  # the cents of each that waits
    not_come: int = 0  # parcelas that people are asked about, because they are not on their fatura
    absent: int = (
        0  # lançamentos that the extratos do not have, and nobody said yet what to do with
    )
    ended_at: datetime | None = None
    undone_by: str | None = None
    undone_at: datetime | None = None  # None: it was not

    @property
    def right(self) -> int:
        return self.came["right"]

    @property
    def files_wait(self) -> bool:
        """Is there an extrato that is not compared with the others, and still may be?"""
        return bool(self.readings) or any(each.held for each in self.extratos)

    @property
    def ready(self) -> bool:
        """Is there one that can be compared, and none that nheww is still reading?"""
        return any(not each.held for each in self.extratos) and not self.is_reading

    @property
    def is_reading(self) -> bool:
        return any(each.working for each in self.readings)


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
    digits: str | None  # of the card it was made with
    entry: int | None  # the lançamento it became
    by: int | None  # who said so
    # In which round people were first asked about it. None: it is only found while nheww still compares.
    round: int | None = None
    parcela: tuple[int, int] | None = None  # as in Seen
    month: str | None = None  # of the fatura it is on

    @property
    def asked(self) -> bool:
        return self.round is not None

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
    asked_there: bool  # a later conferência has it as well, and asks about it in place of this one
    left_out: bool  # what was written with the extrato said to leave it out
    isnt: frozenset[int] = frozenset()  # as in Waiting
    held: bool = False  # its extrato is
    adds_up: bool = False  # one of the yields that its lançamento is (yields.py)
    saving: int | None = None  # the money of a meta that it is, when it is no lançamento
    digits: str | None = None  # of the card it was made with
    parcela: tuple[int, int] | None = None  # 3 of 10
    month: str | None = None  # of the fatura it is on
    follow: int = 0  # the parcelas after it that were recorded with it


# Whose an extrato `e` is.
WHOSE = "COALESCE(e.conta_id, -e.cartao_id) AS whose"


def cartao_of(conta: int) -> int | None:
    """The cartão that this number of an extrato's stands for; None: it is a conta."""
    return -conta if conta < 0 else None


def bank_of(db: Database, conta: int) -> str:
    """Of a cartão, the bank of the conta that pays it."""
    return db.value(
        "SELECT bank FROM contas WHERE id = COALESCE((SELECT conta_id FROM cartoes WHERE id = -?1), ?1)",
        conta,
    )


# --- what there is ----------------------------------------------------------------------------------------

PUT_RIGHT = ("kind", "amount", "date")


def one(db: Database, number: int) -> Conferencia:
    found = _find(db, "f.id = ?1", number)
    if found is None:
        raise Gone
    return found


def shown_at(db: Database, place: int) -> Conferencia | None:
    """The one whose item is at this place of the conversa."""
    return _find(db, "f.message_id = ?1", place)


def movimentos(db: Database, number: int, *, held: bool = False) -> list[Seen]:
    """All of its extratos, each once, in the order of their days. `held`: also of the ones that are not to be compared yet."""
    return [
        _seen(row)
        for row in db.rows(
            f"SELECT m.*, {WHOSE}, e.held, e.month, c.movimento_id AS settled, t.id AS entry, h.done, h.fields,"
            " CASE WHEN h.done = 'registrado' AND h.purchase_id IS NOT NULL THEN json_array_length(h.touched) - 1 ELSE 0 END AS follow,"
            " p.id AS pending, p.status AS pending_status, p.not_these, a.id IS NOT NULL AS asked_there, f.undone_at, s.id AS saving, COALESCE(c.adds_up, 0) AS adds_up,"
            " c.adds_up AND EXISTS (SELECT 1 FROM entry_changes r WHERE r.transaction_id = t.id AND r.done = 'registrado'"
            " AND r.conferencia_id IS NOT NULL) AS nobody_told FROM movimentos m"
            " JOIN extratos e ON e.id = m.extrato_id JOIN conferencias f ON f.id = e.conferencia_id"
            " LEFT JOIN conciliacoes c ON c.movimento_id = m.id"
            # One that is excluded stands for nothing, until it is brought back.
            " LEFT JOIN transactions t ON t.id = c.transaction_id AND t.status = 'confirmed'"
            " LEFT JOIN savings s ON s.id = c.saving_id AND s.excluded_at IS NULL"
            " LEFT JOIN entry_changes h ON h.id = c.change_id"
            " LEFT JOIN pending_entries p ON p.movimento_id = m.id AND p.asked_by IS NULL"
            " LEFT JOIN pending_entries a ON a.movimento_id = m.id AND a.asked_by IS NOT NULL"
            " WHERE e.conferencia_id = ?1 AND m.same_as IS NULL AND e.held <= ?2"
            # What a later fatura of the same month has not, and nobody made anything of.
            f" AND NOT ({faturas.LEFT} AND c.movimento_id IS NULL) ORDER BY m.occurred_on, m.id",
            number,
            held,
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
        conta=row["whose"],
        entry=row["entry"],
        came=came,
        before={one["field"]: one["before"] for one in fields} if came == "corrected" else {},
        after={one["field"]: one["after"] for one in fields} if came == "corrected" else {},
        doubt=row["pending"] if row["pending_status"] == "open" else None,
        asked_there=bool(row["asked_there"]),
        left_out=bool(row["left_out"]) and came == "out",
        isnt=frozenset(row["not_these"] or ()),
        held=bool(row["held"]),
        adds_up=bool(row["adds_up"]),
        saving=row["saving"],
        digits=row["digits"],
        parcela=(row["parcela"], row["parcelas"]) if row["parcela"] is not None else None,
        month=row["month"],
        follow=row["follow"] or 0 if came == "added" else 0,
    )


def of_sums(there: Iterable[Seen]) -> dict[int, Came]:
    """What the lançamentos of a conferência came to in it, those of several movimentos once: the yields of a month, and a transferência with both its
    sides. What was there already says nothing of what else came."""
    found: dict[int, Came] = {}
    for each in there:
        if each.entry is not None and found.get(each.entry, "right") == "right":
            found[each.entry] = each.came
    return found


def waiting(db: Database, number: int) -> Waiting:
    """The pending lançamento with this number, whatever became of it. Raises Gone when an extrato told no such one."""
    found = (
        _not_come(db, "n.id = ?1", number - NOT_COME)
        if number > NOT_COME
        else _waiting(db, "p.id = ?1 AND p.asked_by IS NULL", number)
    )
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
    row = db.row(
        "SELECT id, message_id, active_at FROM conferencias WHERE step = 'asking'"
        # What was asked can be answered while an extrato that joined is compared.
        " OR (step = 'comparing' AND asked_at IS NOT NULL)"
    )
    return (row["id"], row["message_id"], row["active_at"]) if row else None


def all_waiting(db: Database, number: int) -> list[Waiting]:
    """What waits for people in a conferência."""
    there = _waiting(
        db, "e.conferencia_id = ?1 AND p.status = 'open' AND p.asked_by IS NULL", number
    ) + _not_come(db, "e.conferencia_id = ?1 AND n.said IS NULL", number)
    return sorted(there, key=lambda one: (one.round is None, one.round or 0))


def answered(db: Database, number: int) -> list[Waiting]:
    """What people answered in a conferência."""
    return _waiting(
        db, "e.conferencia_id = ?1 AND p.status <> 'open' AND p.settled_by IS NOT NULL", number
    ) + _not_come(db, "e.conferencia_id = ?1 AND n.said IS NOT NULL", number)


# From here on the number of a doubt is one of `not_come`, and not of a pending lançamento.
NOT_COME = 10**12


def _not_come(db: Database, which: str, value: int) -> list[Waiting]:
    """The parcelas that did not come. One that is excluded, or came on a fatura since, waits no more, and neither does what a better fatura of that month replaced."""
    return [
        Waiting(
            id=NOT_COME + row["id"],
            movimento=-row["transaction_id"],
            conferencia=row["conferencia_id"],
            conta=-row["cartao_id"],
            day=row["occurred_on"],
            cents=-row["amount_cents"],
            text="",
            called="",
            why="not_come",
            may_be=(row["transaction_id"],),
            isnt=frozenset(),
            draft={"counterparty": row["party"], "method": "credit_card", "ahead": row["ahead"]},
            status="open" if row["said"] is None else "recorded",
            digits=None,
            entry=None,
            by=row["said_by"],
            round=row["round"],
            parcela=(row["parcela"], row["parcelas"]),
            month=row["month"],
        )
        for row in db.rows(
            "SELECT n.*, t.occurred_on, t.amount_cents, t.parcela, q.parcelas, p.name AS party, e.conferencia_id, e.cartao_id, e.month FROM not_come n"
            " JOIN extratos e ON e.id = n.extrato_id JOIN transactions t ON t.id = n.transaction_id"
            " JOIN purchases q ON q.id = t.purchase_id JOIN counterparties p ON p.id = t.counterparty_id"
            f" WHERE {which} AND (n.said IS NOT NULL OR (t.status = 'confirmed' AND NOT {faturas.OVER} AND NOT EXISTS (SELECT 1 FROM conciliacoes c"
            " WHERE c.transaction_id = t.id))) ORDER BY n.round IS NULL, n.round, t.occurred_on, t.id",
            value,
        )
    ]


@dataclass(frozen=True)
class Absent:
    """A lançamento that the extratos should have and have not (absent.py)."""

    entry: int
    contas: tuple[int, ...]  # the ones it could be of; below zero: a cartão
    said: Literal["kept", "excluded"] | None  # None: nobody answered
    by: str | None  # who said so


def absent(db: Database, number: int) -> list[Absent]:
    """The list of a conferência, by day. While it compares there is none: it may still find them. One leaves it when it is excluded, is a movimento, or is of
    another conta since, and one that was excluded here when somebody brings it back."""
    return [
        Absent(row["transaction_id"], tuple(row["contas"]), row["said"], row["name"])
        for row in db.rows(
            "SELECT a.transaction_id, a.contas, a.said, u.name FROM absent a JOIN conferencias f ON f.id = a.conferencia_id"
            " JOIN transactions t ON t.id = a.transaction_id LEFT JOIN users u ON u.id = a.said_by"
            " WHERE a.conferencia_id = ?1 AND f.step IN ('asking', 'finished') AND a.said IS NOT 'moved'"
            " AND t.status = CASE a.said WHEN 'excluded' THEN 'void' ELSE 'confirmed' END"
            f" AND (a.said = 'excluded' OR (NOT EXISTS (SELECT 1 FROM {faturas.LISTED} WHERE c.transaction_id = t.id)"
            " AND t.method NOT IN ('cash', 'voucher')"
            " AND (NOT EXISTS (SELECT 1 FROM json_each(json_array(iif(t.conta_filled, NULL, t.conta_id), iif(t.to_conta_filled, NULL, t.to_conta_id), -t.cartao_id)) j WHERE j.value IS NOT NULL)"
            " OR EXISTS (SELECT 1 FROM json_each(a.contas) j WHERE j.value IN (t.conta_id, t.to_conta_id, -t.cartao_id)))))"
            " ORDER BY t.occurred_on, t.id",
            number,
        )
    ]


def _waiting(db: Database, which: str, value: int) -> list[Waiting]:
    return [
        Waiting(
            id=row["id"],
            movimento=row["movimento_id"],
            conferencia=row["conferencia_id"],
            conta=row["whose"],
            day=row["occurred_on"],
            cents=row["cents"],
            text=row["text"],
            called=row["called"],
            why=row["why"],
            may_be=tuple(row["may_be"]),
            isnt=frozenset(row["not_these"]),
            draft=row["draft"],
            status=row["status"],
            digits=row["digits"],
            entry=row["transaction_id"],
            by=row["settled_by"],
            round=row["round"],
            parcela=(row["parcela"], row["parcelas"]) if row["parcela"] is not None else None,
            month=row["month"],
        )
        for row in db.rows(
            f"SELECT p.*, m.occurred_on, m.cents, m.text, m.called, m.digits, m.parcela, m.parcelas, {WHOSE}, e.month, e.conferencia_id FROM pending_entries p"
            " JOIN movimentos m ON m.id = p.movimento_id JOIN extratos e ON e.id = m.extrato_id"
            f" WHERE {which} ORDER BY p.round IS NULL, p.round, m.occurred_on, m.id",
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
            id=r["id"],
            conta=r["whose"],
            name=r["name"],
            first=r["first_day"],
            last=r["last_day"],
            count=r["there"],
            closing=r["closing_cents"],
            off=off(r["opening_cents"], [r["total"]], r["closing_cents"]),
            unread=r["unread"],
            opening=r["opening_cents"],
            missed=tuple(r["missed"]),
            new=r["new"],
            held=bool(r["held"]),
            fatura=_of_fatura(db, r) if r["cartao_id"] else None,
        )
        for r in db.rows(
            f"SELECT e.*, {WHOSE}, COALESCE(a.name, k.name) AS name, count(m.id) AS there, sum(m.cents) AS total, sum(m.same_as IS NULL) AS new FROM extratos e"
            " LEFT JOIN contas a ON a.id = e.conta_id LEFT JOIN cartoes k ON k.id = e.cartao_id JOIN movimentos m ON m.extrato_id = e.id"
            " WHERE e.conferencia_id = ?1 GROUP BY e.id ORDER BY e.id",
            row["id"],
        )
    )
    came: dict[Came, int] = {one: 0 for one in get_args(Came)}
    waits = []
    whole = row["step"] == "collecting"
    there = movimentos(db, row["id"], held=whole)
    sums = of_sums(there)
    for of_sum in sums.values():
        came[of_sum] += 1
    for each in there:
        if each.entry in sums:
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
        count=len(there),
        came=came,
        waits=tuple(waits),
        not_come=len(_not_come(db, "e.conferencia_id = ?1 AND n.said IS NULL", row["id"])),
        absent=sum(each.said is None for each in absent(db, row["id"])),
        ended_at=row["ended_at"],
        undone_by=row["undone_by"],
        undone_at=row["undone_at"],
    )


def _of_fatura(db: Database, row: Row) -> OfFatura:
    unknown = db.rows(
        "SELECT DISTINCT digits FROM movimentos WHERE extrato_id = ?1 AND digits IS NOT NULL"
        " AND digits NOT IN (SELECT d.digits FROM cartao_digits d JOIN cartoes k ON k.id = d.cartao_id WHERE k.removed_at IS NULL) ORDER BY digits",
        row["id"],
    )
    return OfFatura(
        month=row["month"],
        open=bool(row["is_open"]),
        closes=row["closes"],
        due=row["due"],
        total=None if row["closing_cents"] is None else -row["closing_cents"],
        unknown=tuple(one["digits"] for one in unknown),
    )


def _readings(db: Database, number: int) -> tuple[BeingRead, ...]:
    rows = db.rows(
        "SELECT r.*, a.name, a.kind, a.format, COALESCE(c.name, k.name) AS conta,"
        " (SELECT count(*) FROM reading_lines l WHERE l.reading_id = r.id) AS lines,"
        " (SELECT count(*) FROM reading_lines l WHERE l.reading_id = r.id"
        "   AND l.outcome IS NOT NULL) AS done"
        " FROM readings r JOIN attachments a ON a.id = r.attachment_id"
        " LEFT JOIN contas c ON c.id = r.conta_id LEFT JOIN cartoes k ON k.id = r.cartao_id WHERE r.conferencia_id = ?1 ORDER BY r.id",
        number,
    )
    every: dict[str, dict[int, str]] = {"conta": {}, "cartao": {}}
    if any(row["conta"] is None for row in rows):
        for of, table in (("conta", "contas"), ("cartao", "cartoes")):
            there = db.rows(f"SELECT id, name FROM {table} WHERE removed_at IS NULL ORDER BY id")
            every[of] = {row["id"]: row["name"] for row in there}
    return tuple(
        BeingRead(
            id=row["id"],
            file=file_name(row),
            called=row["called"],
            asks=(asks := _asks(row, names := every[row["proposed"]["of"]])),
            # Of one that seems to be of a new conta: all there are, because it may be registered already with something else in it.
            may_be=tuple(
                (n, names[n])
                for n in (row["may_be"] if asks in ("conta", "cartao") else names)
                if n in names
            )
            if asks not in (None, "is_one")
            else (),
            conta=row["conta"],
            fatura=row["proposed"]["of"] == "cartao",
            again=row["time"] == 2,
            lines=row["lines"],
            done=row["done"],
            read=row["extrato"] is not None,
            working=bool(row["sure"]) and row["left_out"] is None,
        )
        for row in rows
    )


def _asks(row: Row, there: Collection[int]) -> AsksOfFile | None:
    """`there`: the contas, or the cartões, that it could be of."""
    if not row["sure"]:
        return "is_one"
    if row["conta"] is not None:
        return None
    which = any(n in there for n in row["may_be"])
    if row["proposed"]["of"] == "cartao":
        return "cartao" if which else "new_cartao"
    return "conta" if which else "new_conta"


def file_name(row: Row) -> str:
    """Of an attachment, or a reading with it: "extrato.csv", or "a foto" when nobody gave it a name."""
    return row["name"] or (FORMATS[row["format"]].the if row["format"] else "a foto")


def checked_until(db: Database) -> dict[int, date]:
    """Up to which day the extratos of each conta that were compared cover it, without a hole after the first of them. (Of a cartão: faturas.checked_until.)"""
    until: dict[int, date] = {}
    done = set()
    for row in db.rows(
        "SELECT e.conta_id, e.first_day, e.whole_until FROM extratos e JOIN conferencias f ON f.id = e.conferencia_id"
        " WHERE e.conta_id IS NOT NULL AND e.compared AND f.undone_at IS NULL AND e.whole_until >= e.first_day ORDER BY e.conta_id, e.first_day"
    ):
        conta = row["conta_id"]
        before = until.get(conta)
        if before is not None and row["first_day"] > before + timedelta(days=1):
            done.add(conta)
        if conta not in done:
            until[conta] = max(before or row["whole_until"], row["whole_until"])
    return until


def _in_words(one: Conferencia) -> str:
    """What its item says where only words fit: quoted in a reply, found in a search, in a notification."""
    undone = f"Desfeita por {one.undone_by}." if one.undone_at is not None else ""
    still = len(one.readings)
    if not one.extratos:
        files = "o arquivo" if still <= 1 else f"{still} arquivos"
        return html.escape(f"Conferência de extratos: {undone or f'lendo {files}.'}", quote=False)
    of = "; ".join(
        f"{each.name}, fatura que vence em {each.fatura.due:%d/%m}"
        if each.fatura
        else f"{each.name}, de {each.first:%d/%m} a {each.last:%d/%m}"
        for each in one.extratos
    )
    count = "1 movimentação" if one.count == 1 else f"{one.count} movimentações"
    more = (
        f" {'Falta' if still == 1 else 'Faltam'} {places.count(still, 'arquivo', 'arquivos')}."
        if still
        else ""
    )
    return html.escape(
        f"Conferência de extratos: {of}, {count}.{more} {undone}".rstrip(), quote=False
    )


# --- what is done to one ----------------------------------------------------------------------------------


class Conferencias:
    def __init__(self, store: Store) -> None:
        self._store, self._db = store, store.db

    def open(self, *, person: int, reply_to: int) -> int:
        """An extrato arrived, in a message. -> the number of the conferência it goes into: the one there is, whatever step it is
        at, or a new one."""
        db = self._db
        with db.transaction():
            row = db.row("SELECT id, message_id FROM conferencias WHERE step <> 'finished'")
            if row is not None:
                self.touched(row["id"])
                if self._is_far(row["message_id"], reply_to):
                    self._store.add_line(JOINED, kind="notice", user_id=person, reply_to=reply_to)
                return row["id"]
            place = self._store.add_line("", kind="notice", user_id=person, reply_to=reply_to)
            number = db.value(
                "INSERT INTO conferencias (message_id, active_at) VALUES (?1, now()) RETURNING id",
                place,
            )
            self.say_anew(number)
            return number

    def _is_far(self, item: int, message: int) -> bool:
        """Did people talk of anything else between its item and this message? Then nobody sees there that the file went into it."""
        return bool(
            self._db.value(
                "SELECT 1 FROM messages m WHERE m.id > ?1 AND m.id < ?2 AND NOT EXISTS"
                " (SELECT 1 FROM attachments a WHERE a.message_id = m.id) LIMIT 1",
                item,
                message,
            )
        ) and not self._db.value(
            "SELECT 1 FROM messages WHERE reply_to = ?1 AND kind = 'notice' AND text = ?2",
            message,
            JOINED,  # of another file of the same message
        )

    def say_anew(self, number: int) -> None:
        """What its item says in words."""
        now = one(self._db, number)
        self._store.say_instead(now.place, _in_words(now))

    def put_in(
        self,
        number: int,
        extrato: Extrato,
        conta: int,
        attachment: int,
        *,
        month: str | None = None,
        missed: Sequence[Mapping[str, Any]] = (),
        left_out: Collection[int] = (),
    ) -> None:
        """An extrato that was read, of a conta, or of a cartão below zero, with the `month` of its fatura. `left_out`: the movimentos of it, counted from 0, that
        whoever sent it said to leave out."""
        db = self._db
        with db.transaction():
            opening, closing = self.opening_of(extrato, conta), extrato.closing
            if opening is None and cartao_of(conta) is not None:
                closing = None  # what an OFX gives as the balance of a cartão is not always the total: nothing says that it is
            sent = db.value("SELECT sent_at FROM attachments WHERE id = ?1", attachment)
            made = min(extrato.made or date.max, sent.astimezone(self._store.tz).date())
            within = db.value(
                "INSERT INTO extratos (conferencia_id, attachment_id, conta_id, first_day, last_day,"
                " opening_cents, closing_cents, unread, missed, whole_until, held, cartao_id, month, closes, due, is_open)"
                " VALUES (?1, ?2, ?3, ?4, ?5, ?6, ?7, ?8, ?9, ?10, ?11, ?12, ?13, ?14, ?15, ?16) RETURNING id",
                number,
                attachment,
                conta if cartao_of(conta) is None else None,
                extrato.first,
                extrato.last,
                opening,
                closing,
                extrato.unread,
                list(missed),
                min(extrato.last, made - timedelta(days=1)),
                bool(off(opening, [each.cents for each in extrato.movimentos], closing)),
                cartao_of(conta),
                month,
                extrato.closes,
                extrato.due,
                extrato.open,
            )
            for n, each in enumerate(extrato.movimentos):
                movimento = db.value(
                    "INSERT INTO movimentos (extrato_id, occurred_on, cents, text, bank_key, called, left_out, digits, parcela, parcelas)"
                    " VALUES (?1, ?2, ?3, ?4, ?5, ?6, ?7, ?8, ?9, ?10) RETURNING id",
                    within,
                    each.day,
                    each.cents,
                    each.text,
                    each.key,
                    bankwords.called(
                        cardwords.without_parcela(each.text) if each.parcela else each.text
                    ),
                    n in left_out,
                    each.digits,
                    *(each.parcela or (None, None)),
                )
                if n in left_out:
                    db.run(
                        "INSERT INTO conciliacoes (movimento_id, said_by) VALUES (?1, 'person')",
                        movimento,
                    )
            if one(db, number).step == "collecting" and cartao_of(conta) is None:
                self._open_the_next(number, conta, extrato)
            self._count(within)
            self._compare_anew(number)

    def _open_the_next(self, number: int, conta: int, extrato: Extrato) -> None:
        """The extratos of a conta may be sent in any order: the one that begins where this one ends may not have said its opening balance."""
        row = self._db.row(
            "SELECT id, closing_cents FROM extratos WHERE conferencia_id = ?1 AND conta_id = ?2 AND first_day = ?3"
            " AND opening_cents IS NULL",
            number,
            conta,
            extrato.last + timedelta(days=1),
        )
        if row is None or extrato.closing is None:
            return
        cents = self._db.rows("SELECT cents FROM movimentos WHERE extrato_id = ?1", row["id"])
        wrong = off(extrato.closing, [each["cents"] for each in cents], row["closing_cents"])
        self._db.run(
            "UPDATE extratos SET opening_cents = ?2, held = ?3 WHERE id = ?1",
            row["id"],
            extrato.closing,
            bool(wrong),
        )
        if wrong:
            self._count_all(number)

    def _count(self, extrato: int, until: int | None = None) -> None:
        """`until`: only what came up to this extrato is there. Which movimentos of this one the others of its conferência have already. Two extratos of a conta both list all that
        happened on a day they cover, or at least all until the file was made. So the second of two equal ones here is the second one
        there, and what is left over is new. Neither the words nor the bank's own name for each is compared."""
        db = self._db
        there: dict[Any, list[int]] = defaultdict(list)
        ours: dict[Any, list[int]] = defaultdict(list)
        for row in db.rows(
            "SELECT m.id, m.occurred_on, m.cents, m.parcela, m.extrato_id FROM movimentos m JOIN extratos e ON e.id = m.extrato_id"
            " JOIN extratos this ON this.id = ?1 AND this.conferencia_id = e.conferencia_id AND this.conta_id IS e.conta_id"
            # A purchase is on one fatura. Two of them with the same day and amount are two.
            " AND this.cartao_id IS e.cartao_id AND this.month IS e.month"
            " WHERE NOT e.held AND m.same_as IS NULL AND (?2 IS NULL OR e.id <= ?2) ORDER BY m.id",
            extrato,
            until,
        ):
            into = ours if row["extrato_id"] == extrato else there
            into[row["occurred_on"], row["cents"], row["parcela"]].append(row["id"])
        for key, mine in ours.items():
            for movimento, same in zip(mine, there[key], strict=False):
                db.run("UPDATE movimentos SET same_as = ?2 WHERE id = ?1", movimento, same)
        if until is None:
            self._ask_no_more(extrato)

    def _ask_no_more(self, extrato: int) -> None:
        """What an open fatura has, and the one after it has not. All of them are counted by now."""
        self._db.run(
            "DELETE FROM pending_entries WHERE status = 'open' AND movimento_id IN (SELECT m.id FROM movimentos m"
            " JOIN extratos e ON e.id = m.extrato_id JOIN extratos this ON this.id = ?1 AND this.conferencia_id = e.conferencia_id"
            f" WHERE e.cartao_id IS NOT NULL AND e.id <> ?1 AND {faturas.LEFT})",
            extrato,
        )

    def _count_all(self, number: int) -> None:
        """Anew, because one of them is not there any more."""
        rows = self._db.rows(
            "SELECT id FROM extratos WHERE conferencia_id = ?1 ORDER BY id", number
        )
        self._db.run(
            "UPDATE movimentos SET same_as = NULL WHERE same_as IS NOT NULL"
            " AND extrato_id IN (SELECT id FROM extratos WHERE conferencia_id = ?1)",
            number,
        )
        for row in rows:  # each finds only the ones before it
            self._count(row["id"], until=row["id"])
        for row in rows:
            self._ask_no_more(row["id"])

    def _compare_anew(self, number: int) -> None:
        """An extrato came into it. If it had gone through the others already it does so again."""
        self.go_on(number, "comparing", ("asking",))
        self.say_anew(number)

    def opening_of(self, extrato: Extrato, conta: int) -> int | None:
        """The balance before its first movimento. When it does not say, what the extrato that ends on the day before closed with."""
        if (cartao := cartao_of(conta)) is not None:
            return self._owed_before(extrato, cartao)
        if extrato.opening is not None:
            return extrato.opening
        return self._closed_before(conta, extrato.first)

    def _owed_before(self, one: Extrato, cartao: int) -> int | None:
        """What the fatura says of it, or the total of the last one, when only that makes the sum right."""
        cents = [each.cents for each in one.movimentos]
        if one.closing is None or off(one.opening, cents, one.closing) == 0:
            return one.opening
        for row in self._db.rows(
            "SELECT e.closing_cents FROM extratos e JOIN conferencias f ON f.id = e.conferencia_id WHERE e.cartao_id = ?1"
            " AND e.closing_cents IS NOT NULL AND NOT e.is_open AND f.undone_at IS NULL AND NOT e.held AND e.last_day < ?2"
            " ORDER BY e.month DESC, e.id DESC LIMIT 1",
            cartao,
            one.last,
        ):
            if off(row["closing_cents"], cents, one.closing) == 0:
                return row["closing_cents"]
        return one.opening

    def _closed_before(self, conta: int, first: date) -> int | None:
        """What the extrato that ends on the day before closed with."""
        return self._db.value(
            "SELECT e.closing_cents FROM extratos e JOIN conferencias f ON f.id = e.conferencia_id"
            " WHERE e.conta_id = ?1 AND e.last_day = ?2 AND e.closing_cents IS NOT NULL AND f.undone_at IS NULL AND NOT e.held"
            " ORDER BY e.id DESC LIMIT 1",
            conta,
            first - timedelta(days=1),
        )

    def due(self) -> tuple[int, datetime] | None:
        """The one that begins by itself, and when. None: there is none, nheww is still reading, or a person has to say something first."""
        row = self._db.row("SELECT id, active_at FROM conferencias WHERE step = 'collecting'")
        if row is None or not one(self._db, row["id"]).ready:
            return None
        return row["id"], row["active_at"] + PATIENCE

    def begin(self, number: int) -> None:
        """Somebody said "Pode conferir", or its time has come. Said again, it changes nothing. What waits for a person stays behind. When
        the only extratos there are have a wrong sum, this is to go on in spite of it. Raises Gone, and Unread."""
        with self._db.transaction():
            now = one(self._db, number)
            if now.step == "collecting":
                if now.is_reading or not now.extratos:
                    raise Unread
                if all(each.held for each in now.extratos):
                    for each in now.extratos:
                        self._no_more_held(each.id)
            self.go_on(number, "comparing", ("collecting",))

    def go_on_with(self, extrato: int) -> None:
        """Somebody says to compare it in spite of its sum. Said again, it changes nothing. Raises Gone."""
        with self._db.transaction():
            row = self._extrato(extrato)
            if row["held"]:
                self._no_more_held(extrato)
                self.touched(row["conferencia_id"])
                self._compare_anew(row["conferencia_id"])

    def _no_more_held(self, extrato: int) -> None:
        self._db.run("UPDATE extratos SET held = 0 WHERE id = ?1", extrato)
        self._count(extrato)

    def _extrato(self, extrato: int) -> Row:
        row = self._db.row(
            "SELECT e.*, f.step FROM extratos e JOIN conferencias f ON f.id = e.conferencia_id"
            " WHERE e.id = ?1 AND f.undone_at IS NULL",
            extrato,
        )
        if row is None:
            raise Gone
        return row

    # --- what is taken out of it ---

    def discard(self, number: int, person: str) -> None:
        """Somebody does not want it, before it began: it is as if the extratos had never come. Raises Gone, and Begun."""
        with self._db.transaction():
            if one(self._db, number).step != "collecting":
                raise Begun
            self.take_away(number, discarded(person))

    def leave_out(self, extrato: int, person: str) -> None:
        """Somebody does not want this one, before it was compared. Raises Gone, and Begun."""
        with self._db.transaction():
            row = self._extrato(extrato)
            if row["step"] != "collecting" and not row["held"]:
                raise Begun
            self._drop("extratos", [extrato])
            self._without(row["conferencia_id"], discarded(person))

    def leave_reading(self, reading: int, says: str, *, told: bool = False) -> None:
        """This file goes into no conferência. `says`: why, which the item says when nothing else was in it, as light HTML; otherwise
        it is an answer to the message of the file, if people are to be `told`. Raises Gone."""
        with self._db.transaction():
            row = self._db.row(
                "SELECT r.conferencia_id, a.message_id FROM readings r JOIN attachments a ON a.id = r.attachment_id WHERE r.id = ?1",
                reading,
            )
            if row is None:
                raise Gone
            self._drop("readings", [reading])
            if not self._without(row["conferencia_id"], says) and told:
                self._store.add_line(says, kind="notice", reply_to=row["message_id"])

    def _drop(self, table: Literal["extratos", "readings"], numbers: Collection[int]) -> None:
        for number in numbers:
            attachment = self._db.value(f"SELECT attachment_id FROM {table} WHERE id = ?1", number)
            self._may_come_again(attachment)
            self._db.run(f"DELETE FROM {table} WHERE id = ?1", number)

    def _may_come_again(self, attachment: int | None) -> None:
        """Nothing came of its message, so the same file through an atalho is no repetition (Store.came_again)."""
        self._db.run(
            "UPDATE inbox SET status = 'failed' WHERE status = 'done'"
            " AND message_id = (SELECT message_id FROM attachments WHERE id = ?1)",
            attachment,
        )

    def _without(self, number: int, says: str) -> bool:
        """One of its files was taken out. -> whether it was the last one: then the conferência goes too, and its item `says` so."""
        now = one(self._db, number)
        if not now.extratos and not now.readings:
            self.take_away(number, says)
            return True
        if now.step == "collecting":
            self._count_all(number)
        elif now.step != "finished":
            self.touched(number)  # nothing else may have waited: it is looked at again
        self.say_anew(number)
        return False

    def take_away(self, number: int, says: str) -> None:
        """One that did not begin, with all of it. `says`: what its item says from now on, as light HTML."""
        with self._db.transaction():
            place = one(self._db, number).place
            for table in ("extratos", "readings"):
                for row in self._db.rows(
                    f"SELECT attachment_id FROM {table} WHERE conferencia_id = ?1", number
                ):
                    self._may_come_again(row["attachment_id"])
            self._db.run("DELETE FROM conferencias WHERE id = ?1", number)
            self._store.say_instead(place, says)

    def _leave_what_waits(self, number: int) -> None:
        """It ends: what was not compared by now is not going to be, and its message has the answer that says so."""
        read = {each.id for each in one(self._db, number).readings if each.working}
        for table, which in (("readings", "TRUE"), ("extratos", "t.held")):
            rows = self._db.rows(
                f"SELECT t.id, a.name, a.kind, a.format, a.message_id FROM {table} t"
                f" JOIN attachments a ON a.id = t.attachment_id WHERE t.conferencia_id = ?1 AND {which}",
                number,
            )
            self._drop(table, [row["id"] for row in rows])  # type: ignore[arg-type]
            for row in rows:
                why = STILL_READ if table == "readings" and row["id"] in read else STILL_ASKED
                says = LEFT.format(html.escape(file_name(row), quote=False), why)
                self._store.add_line(says, kind="notice", reply_to=row["message_id"])

    # --- its end ---

    def end(self, number: int, person: int) -> None:
        """Somebody ends it with whatever is left (Reconciling.end asks about that first). Of two people, the first did. Raises Gone."""
        with self._db.transaction():
            step = one(self._db, number).step
            if step == "collecting":  # nothing came of it, and nobody is told
                self._db.run("UPDATE conferencias SET told = 2 WHERE id = ?1", number)
            if step != "finished":
                self._leave_what_waits(number)
            self.go_on(number, "finished", ("collecting", "comparing", "asking"), person)
            self.say_anew(number)

    def end_silent(self, now: datetime) -> datetime | None:
        """End the one that nobody answered for so long. What was left can be answered on its page. One that did not even begin, because
        all of it waits for people, goes. -> when to look again; None: none waits for anybody."""
        row = self._db.row(
            "SELECT id, step, active_at FROM conferencias WHERE step IN ('collecting', 'asking')"
        )
        if row is None:
            return None
        there = one(self._db, row["id"])
        if there.is_reading or there.step == "collecting" and there.ready:
            return now + timedelta(hours=1)
        if now < (due := row["active_at"] + SILENCE):
            return due
        with self._db.transaction():
            if there.step == "collecting":
                self.take_away(row["id"], SILENT)
            else:
                self._leave_what_waits(row["id"])
                self.go_on(row["id"], "finished", ("asking",))
                self.say_anew(row["id"])
        return None

    def touched(self, number: int) -> None:
        """Somebody answered, or sent another extrato."""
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
                if now.step == "comparing" and by is None:
                    self._db.run(
                        "UPDATE extratos SET compared = 1 WHERE conferencia_id = ?1 AND NOT held",
                        number,
                    )
                if step == "asking":
                    self.touched(number)
                    self._ask_all(number)
                if step == "finished":
                    self._db.run("UPDATE conferencias SET ended_at = now() WHERE id = ?1", number)
                self._store.items_changed([now.place])

    def asks_now(self, number: int) -> None:
        """What it lists as absent changed, with nothing else to ask any more."""
        now = one(self._db, number)
        if now.step == "asking":
            self._ask_all(number)
        self._store.items_changed([now.place])

    def _ask_all(self, number: int) -> None:
        """What was found since people were last asked is asked after what was asked then."""
        if not all_waiting(self._db, number) and not one(self._db, number).absent:
            return
        # Until they were notified, it is what they are notified of.
        self._db.run(
            "UPDATE conferencias SET asked_at = CASE WHEN told = 0 THEN now() ELSE asked_at END WHERE id = ?1",
            number,
        )
        of_it = (
            "movimento_id IN (SELECT m.id FROM movimentos m JOIN extratos e ON e.id = m.extrato_id"
            " WHERE e.conferencia_id = ?1)"
        )
        of_fatura = "extrato_id IN (SELECT id FROM extratos WHERE conferencia_id = ?1)"
        next_one = self._db.value(
            f"SELECT 1 + max(COALESCE((SELECT max(round) FROM pending_entries WHERE {of_it}), 0),"
            f" COALESCE((SELECT max(round) FROM not_come WHERE {of_fatura}), 0))",
            number,
        )
        for table, which in (("pending_entries", f"status = 'open' AND {of_it}"), ("not_come", of_fatura)):  # fmt: skip
            self._db.run(f"UPDATE {table} SET round = ?2 WHERE round IS NULL AND {which}", number, next_one)  # fmt: skip

    def forget_waiting(self, number: int) -> None:
        """It is being undone: nobody is asked about its files any more, and each can be sent again."""
        rows = self._db.rows("SELECT id FROM readings WHERE conferencia_id = ?1", number)
        self._drop("readings", [row["id"] for row in rows])
        for each in one(self._db, number).extratos:
            if each.held:
                self._no_more_held(each.id)

    def undone(self, number: int, person: int) -> None:
        """It is nothing any more: undoing.py took back what it did, in the transaction this is in."""
        self._db.run(
            "UPDATE conferencias SET step = 'finished', ended_at = COALESCE(ended_at, now()), told = 2,"
            " undone_by = ?2, undone_at = now() WHERE id = ?1",
            number,
            person,
        )
        self.say_anew(number)

    # --- when something else changes ---------------------------------------------------------------------

    def withdraw(self, message: int) -> None:
        """The message is being deleted. What of its files was not compared yet goes with it; what was compared
        stays, as all that was recorded does."""
        found = None
        for table, which in (
            ("readings", "TRUE"),
            ("extratos", "(f.step = 'collecting' OR t.held)"),
        ):
            rows = self._db.rows(
                f"SELECT t.id, t.conferencia_id FROM {table} t JOIN conferencias f ON f.id = t.conferencia_id"
                f" JOIN attachments a ON a.id = t.attachment_id WHERE a.message_id = ?1 AND f.undone_at IS NULL AND {which}",
                message,
            )
            self._drop(table, [row["id"] for row in rows])  # type: ignore[arg-type]
            found = next((row["conferencia_id"] for row in rows), found)
        if found is not None:
            self._without(found, WITHDRAWN)

    def renamed(self, conta: int) -> None:
        """A conta is called something else, or a cartão (below zero)."""
        for row in self._db.rows(
            "SELECT DISTINCT conferencia_id FROM extratos WHERE ?1 IN (conta_id, -cartao_id) ORDER BY 1",
            conta,
        ):
            self.say_anew(row["conferencia_id"])


def discarded(person: str) -> str:
    return f"{html.escape(person, quote=False)} {DISCARDED}"
