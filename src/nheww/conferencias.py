"""A conferência: an extrato of the casa is compared with the ledger, so that what the bank has and what people told
become one.

**Its life** is one row and its step (the schema lists them). An extrato opens one (`open_with`), a person says
"Pode conferir" (`begin`), `compare` does what there is to do, and it ends when nothing is left or a person says so
(`end`). One that waits is taken away with the message it came in (`withdraw`). The casa has one at a time.

**It works apart from the messages.** `compare` takes a few movimentos at a time, each few in one transaction, and
gives way in between: people are answered meanwhile. Nothing is remembered outside the database, so after a stop it is
simply called again. And each time it looks at the ledger as it is then. So what people tell while it works
is found, and what they tell after it, as long as something is left to settle: whoever keeps it (engine.py) calls it
after every change to the ledger.

**What it does to a lançamento**: it is the movimento from then on (`conciliacoes`), gets its conta when it had none,
and has the conferência in its history. The amount, the day, the categoria and all else stay as they were told. Which
one is which is decided in comparing.py, that knows only days and amounts.

**What can be a movimento of a conta** is said here (`_told`): never what is on a credit card, was paid in cash or with
a vale, or is excluded. What only waits or is expected is no lançamento, and so is not even there.
"""

from __future__ import annotations

import asyncio
import html
from collections import defaultdict
from collections.abc import Callable, Iterable, Mapping
from dataclasses import dataclass
from datetime import date, timedelta
from typing import TYPE_CHECKING, Any, Literal

from .comparing import SLOWEST, Entered, Told, certain, off
from .db import Database
from .extrato import Extrato
from .moved import Facts

if TYPE_CHECKING:
    from .store import Store

AT_ONCE = 20  # movimentos in one transaction

Step = Literal["collecting", "comparing", "asking", "finished"]

WITHDRAWN = "A mensagem com o extrato foi apagada, e a conferência também."


class Gone(LookupError):
    """There is no such conferência, or not any more."""


class Unfinished(Exception):
    """The casa has one that did not end yet."""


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


@dataclass(frozen=True)
class Conferencia:
    id: int
    place: int  # of its item in the conversa
    step: Step
    ended_by: str | None
    extratos: tuple[OfConta, ...]
    count: int  # movimentos
    right: int  # the ones that are a lançamento


@dataclass(frozen=True)
class Seen:
    """A movimento, on the page."""

    id: int
    day: date
    cents: int
    text: str
    conta: int
    entry: int | None  # the lançamento it is; None: still to be settled


# --- what there is ----------------------------------------------------------------------------------------

# A lançamento that is excluded stands for nothing, until it is brought back.
_RIGHT = """(SELECT c.movimento_id, c.transaction_id FROM conciliacoes c
             JOIN transactions t ON t.id = c.transaction_id AND t.status = 'confirmed') c"""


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
        Seen(r["id"], r["occurred_on"], r["cents"], r["text"], r["conta_id"], r["entry"])
        for r in db.rows(
            "SELECT m.*, e.conta_id, c.transaction_id AS entry FROM movimentos m"
            f" JOIN extratos e ON e.id = m.extrato_id LEFT JOIN {_RIGHT} ON c.movimento_id = m.id"
            " WHERE e.conferencia_id = ?1 ORDER BY m.occurred_on, m.id",
            number,
        )
    ]


def _find(db: Database, which: str, value: int) -> Conferencia | None:
    row = db.row(
        "SELECT f.id, f.message_id, f.step, u.name AS ended_by,"
        " (SELECT count(*) FROM extratos e JOIN movimentos m ON m.extrato_id = e.id"
        f" JOIN {_RIGHT} ON c.movimento_id = m.id WHERE e.conferencia_id = f.id) AS settled"
        f" FROM conferencias f LEFT JOIN users u ON u.id = f.ended_by WHERE {which}",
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
        )
        for r in db.rows(
            "SELECT e.*, a.name, count(m.id) AS there, sum(m.cents) AS total FROM extratos e"
            " JOIN contas a ON a.id = e.conta_id JOIN movimentos m ON m.extrato_id = e.id"
            " WHERE e.conferencia_id = ?1 GROUP BY e.id ORDER BY e.id",
            row["id"],
        )
    )
    return Conferencia(
        id=row["id"],
        place=row["message_id"],
        step=row["step"],
        ended_by=row["ended_by"],
        extratos=of,
        count=sum(each.count for each in of),
        right=row["settled"],
    )


def _in_words(one: Conferencia) -> str:
    """What its item says where only words fit: quoted in a reply, found in a search, in a notification."""
    of = "; ".join(
        f"{each.name}, de {each.first:%d/%m} a {each.last:%d/%m}" for each in one.extratos
    )
    count = "1 movimentação" if one.count == 1 else f"{one.count} movimentações"
    return html.escape(f"Conferência de extratos: {of}, {count}.", quote=False)


# --- what is done to one ----------------------------------------------------------------------------------


class Conferencias:
    def __init__(self, store: Store) -> None:
        self._store, self._db = store, store.db

    def is_unfinished(self) -> bool:
        return bool(self._db.value("SELECT 1 FROM conferencias WHERE step <> 'finished'"))

    def open_with(
        self, extrato: Extrato, conta: int, attachment: int, *, person: int, reply_to: int
    ) -> Conferencia:
        """An extrato of a conta arrived, in a message. Raises Unfinished."""
        db = self._db
        with db.transaction():
            if self.is_unfinished():
                raise Unfinished
            place = self._store.add_line("", kind="notice", user_id=person, reply_to=reply_to)
            number = db.value(
                "INSERT INTO conferencias (message_id) VALUES (?1) RETURNING id", place
            )
            within = db.value(
                "INSERT INTO extratos (conferencia_id, attachment_id, conta_id, first_day, last_day,"
                " opening_cents, closing_cents, unread) VALUES (?1, ?2, ?3, ?4, ?5, ?6, ?7, ?8)"
                " RETURNING id",
                number,
                attachment,
                conta,
                extrato.first,
                extrato.last,
                extrato.opening
                if extrato.opening is not None
                else self._closed_before(conta, extrato.first),
                extrato.closing,
                extrato.unread,
            )
            for each in extrato.movimentos:
                db.run(
                    "INSERT INTO movimentos (extrato_id, occurred_on, cents, text, bank_key)"
                    " VALUES (?1, ?2, ?3, ?4, ?5)",
                    within,
                    each.day,
                    each.cents,
                    each.text,
                    each.key,
                )
            opened = one(db, number)
            self._store.say_instead(place, _in_words(opened))
            return opened

    def _closed_before(self, conta: int, first: date) -> int | None:
        """What the extrato that ends on the day before closed with."""
        return self._db.value(
            "SELECT closing_cents FROM extratos WHERE conta_id = ?1 AND last_day = ?2"
            " AND closing_cents IS NOT NULL ORDER BY id DESC LIMIT 1",
            conta,
            first - timedelta(days=1),
        )

    def begin(self, number: int) -> None:
        """Somebody said "Pode conferir". Said again, it changes nothing. Raises Gone."""
        self._go_on(number, "comparing", ("collecting",))

    def end(self, number: int, person: int) -> None:
        """Somebody ends it with whatever is left. Of two people, the first did. Raises Gone."""
        self._go_on(number, "finished", ("collecting", "comparing", "asking"), person)

    def _go_on(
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
                self._store.items_changed([now.place])

    async def compare(self) -> None:
        """All there is to do now."""
        more = True
        while more:
            more = self._compare_some()
            await asyncio.sleep(0)

    def _compare_some(self) -> bool:
        """Settle a few movimentos. -> whether to go on. When nothing more is certain the step is left in the same
        transaction: so nothing that was told by then is missed."""
        db = self._db
        with db.transaction():
            row = db.row("SELECT id, step FROM conferencias WHERE step IN ('comparing', 'asking')")
            if row is None:
                return False
            number = row["id"]
            left = self._entered(number)
            pairs = certain(left, self._told(left))
            for movimento, told in pairs[:AT_ONCE]:
                self._settle(number, movimento, told)
            if pairs:
                self._store.items_changed([one(db, number).place])
            if len(pairs) > AT_ONCE:
                return True
            step = "asking" if len(pairs) < len(left) else "finished"
            self._go_on(number, step, {"comparing", "asking"} - {step})
            return False

    def _entered(self, number: int) -> list[Entered]:
        """Its movimentos that are no lançamento yet."""
        return [
            Entered(each.id, each.day, each.cents, each.conta)
            for each in movimentos(self._db, number)
            if each.entry is None
        ]

    def _told(self, left: list[Entered]) -> list[Told]:
        """The lançamentos that may be one of them: of those days, and not a movimento already."""
        if not left:
            return []
        days = [each.day for each in left]
        earliest = min(days) - timedelta(days=SLOWEST)
        owned: dict[int | None, set[int]] = defaultdict(set)
        for row in self._db.rows("SELECT user_id, conta_id FROM conta_owners"):
            owned[row["user_id"]].add(row["conta_id"])

        taken = {
            (row["transaction_id"], bool(row["out"]))
            for row in self._db.rows(
                "SELECT c.transaction_id, m.cents < 0 AS out FROM conciliacoes c"
                " JOIN movimentos m ON m.id = c.movimento_id WHERE m.occurred_on >= ?1",
                earliest,
            )
        }
        return [
            told
            for row in self._db.rows(
                "SELECT t.*, p.name AS counterparty FROM transactions t"
                " JOIN counterparties p ON p.id = t.counterparty_id"
                " WHERE t.status = 'confirmed' AND t.currency = 'BRL'"
                " AND t.occurred_on BETWEEN ?1 AND ?2 ORDER BY t.id",
                earliest,
                max(days),
            )
            for told in _sides(
                row, owned[row["user_id"]], lambda name: owned[self._store.called(name)]
            )
            if (told.id, told.cents < 0) not in taken
        ]

    def _settle(self, number: int, movimento: Entered, told: Told) -> None:
        """This lançamento is this movimento."""
        db = self._db
        db.run(
            "INSERT INTO conciliacoes (movimento_id, transaction_id) VALUES (?1, ?2)"
            # From one that was excluded meanwhile.
            " ON CONFLICT (movimento_id) DO UPDATE SET transaction_id = excluded.transaction_id",
            movimento.id,
            told.id,
        )
        row = db.row("SELECT * FROM transactions WHERE id = ?1", told.id)
        side = "to_conta" if row["kind"] == "transfer" and told.cents > 0 else "conta"
        fields = []
        if row[f"{side}_id"] != movimento.conta:

            def name(conta: int | None) -> str | None:
                return db.value("SELECT name FROM contas WHERE id = ?1", conta)

            field = "to_account" if side == "to_conta" else "account"
            before, after = name(row[f"{side}_id"]), name(movimento.conta)
            fields.append({"field": field, "before": before, "after": after})
        # The bank says it: it is no guess of nheww's any more, that would follow whoever paid.
        db.run(
            f"UPDATE transactions SET {side}_id = ?2, {side}_filled = 0, updated_at = now()"
            " WHERE id = ?1",
            told.id,
            movimento.conta,
        )
        self._store.keep_change(told.id, "conferido", None, fields=fields, conferencia=number)
        self._store.entries_changed("id = ?1", told.id)

    # --- when something else changes ---------------------------------------------------------------------

    def withdraw(self, message: int) -> None:
        """The message is being deleted. What nobody told nheww to compare yet goes with it; what was compared
        stays, as all that was recorded does."""
        row = self._db.row(
            "SELECT f.id, f.message_id FROM conferencias f JOIN extratos e ON e.conferencia_id = f.id"
            " JOIN attachments a ON a.id = e.attachment_id"
            " WHERE a.message_id = ?1 AND f.step = 'collecting'",
            message,
        )
        if row is not None:
            self._db.run("DELETE FROM conferencias WHERE id = ?1", row["id"])  # and all of it
            self._store.say_instead(row["message_id"], WITHDRAWN)

    def renamed(self, conta: int) -> None:
        """A conta is called something else."""
        for row in self._db.rows(
            "SELECT DISTINCT conferencia_id FROM extratos WHERE conta_id = ?1 ORDER BY 1", conta
        ):
            now = one(self._db, row["conferencia_id"])
            self._store.say_instead(now.place, _in_words(now))


def _sides(
    row: Mapping[str, Any], payers: set[int], receivers: Callable[[str], set[int]]
) -> list[Told]:
    """What a lançamento does to the contas, as a bank would enter it. A conta that a person said is the one. One that
    nheww filled in is a guess, and any other of the same person's may be right. Of a transferência only the sides that
    are known: with one, nobody can say that the other is this conta. `payers`: the contas of whoever paid or received;
    `receivers`: those of whoever a transferência went to."""
    facts = Facts(row["kind"], row["method"], None, None, row["cartao_id"])
    if not facts.has_conta:
        return []

    def side(way: int, name: str, theirs: set[int], other: int | None) -> Told:
        contas = None
        if (conta := row[f"{name}_id"]) is not None:
            guess = theirs if row[f"{name}_filled"] else set()
            contas = frozenset(({conta} | guess) - {other})  # it does not go to where it came from
        return Told(row["id"], row["occurred_on"], way * row["amount_cents"], contas)

    if not facts.moves:
        return [side(-1 if row["kind"] == "expense" else 1, "conta", payers, None)]
    left, reached = row["conta_id"], row["to_conta_id"]
    sides = []
    if left is not None:
        sides.append(side(-1, "conta", payers, reached))
    if reached is not None:
        sides.append(side(1, "to_conta", receivers(row["counterparty"]), left))
    return sides
