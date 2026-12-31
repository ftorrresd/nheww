"""What people told and the extrato does not have (#86): which lançamentos are listed under "Não estão no extrato", and when. Only a person takes one out:
nothing here, or in what uses this, can exclude.

**Better none than a wrong one.** Whoever reads the list may exclude what is on it, so a lançamento is there only when the bank would surely have it by now:

- it was paid in a way that leaves a mark at the bank (`MARKS`). Cash, a vale and "outro" never are, and neither is what nobody said how it was paid, unless
  somebody said the conta: it may have been cash;
- every conta or cartão that it can be of (`_whose`) has its day and the days after it, in which the bank may still enter it (`_until`), on extratos that
  nheww read whole. One with lines that were not read, or whose sum is wrong, says nothing of what is missing (`SURE`). Neither does an open fatura;
- no movimento is it, and none that somebody left out or excluded could be (`_may_be_there`).

**Never listed**: an estorno, which takes weeks; a purchase in parcelas, whose parcelas inparcelas.py asks about; what a conta yields; what is not in reais; and a transferência of which
the bank has one side already.

**When.** After all else that the conferência asks is settled, because an answer may find the lançamento. From then on the list is made again after every change (`look`), so one
that was corrected or excluded elsewhere, or that another extrato has, leaves it by itself.

**Once.** What was listed in a conferência is not listed by a later one for the same conta, whatever was answered, and also when nothing was: then it stays. One that a person
moved to another conta is looked for there, and may be listed again.
"""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Collection, Mapping
from datetime import date, timedelta
from functools import cached_property
from sqlite3 import Row
from typing import Literal

from . import bankdays, bankwords, faturas, paying
from .cartoes import Cartao, Cartoes
from .comparing import AROUND, SLOWEST
from .store import Store

Outcome = Literal["kept", "excluded", "moved"]

MARKS = ("pix", "ted", "bank_transfer", "debit_card", "direct_debit", "boleto", "credit_card")

NEAR_CLOSING = 7  # days without a purchase before a fatura closed

# An extrato `e` of a conferência `f` of which it is sure that what is not there did not happen. ?1: the conferência that looks, which marks its own as compared
# only when it is through.
SURE = (
    "NOT e.held AND f.undone_at IS NULL AND (e.compared OR e.conferencia_id = ?1) AND e.unread = 0 AND e.missed = '[]'"
    " AND (e.opening_cents IS NULL OR e.closing_cents IS NULL OR e.closing_cents - e.opening_cents = (SELECT COALESCE(sum(cents), 0) FROM movimentos WHERE extrato_id = e.id))"
)


class Absent:
    def __init__(self, store: Store) -> None:
        self._store, self._db = store, store.db

    def look(self, number: int, *, waits: bool = False) -> bool:
        """Make the list of a conferência as it is now. `waits`: people are asked something else first. -> whether it changed."""
        db = self._db
        now = {} if waits else self._missing(number)
        open_ones = {
            row["transaction_id"]: row["contas"]
            for row in db.rows("SELECT transaction_id, contas FROM absent WHERE conferencia_id = ?1 AND said IS NULL", number)
        }  # fmt: skip
        if now == open_ones:
            return False
        for entry in open_ones.keys() - now.keys():
            db.run("DELETE FROM absent WHERE conferencia_id = ?1 AND transaction_id = ?2", number, entry)  # fmt: skip
        for entry, contas in now.items():
            self._list(number, entry, contas)
        return True

    def again(self, number: int, entry: int) -> bool:
        """After a person moved it to another conta, also in a conferência that is over. -> whether it is not there either."""
        found = _Looking(self._store, number).whose(entry)
        if found is not None:
            self._list(number, entry, found)
        return found is not None

    def answered(self, number: int, entry: int, said: Outcome, person: int) -> None:
        self._db.run(
            "UPDATE absent SET said = ?3, said_by = ?4 WHERE conferencia_id = ?1 AND transaction_id = ?2",
            number,
            entry,
            said,
            person,
        )

    def first_said(self, number: int, entry: int) -> tuple[Outcome, int] | None:
        """What was answered of one, and by whom. None: nothing, or it was never listed."""
        row = self._db.row(
            "SELECT said, said_by FROM absent WHERE conferencia_id = ?1 AND transaction_id = ?2 AND said IS NOT NULL",
            number,
            entry,
        )
        return (row["said"], row["said_by"]) if row else None

    def _list(self, number: int, entry: int, contas: list[int]) -> None:
        self._db.run(
            "INSERT INTO absent (conferencia_id, transaction_id, contas) VALUES (?1, ?2, ?3)"
            " ON CONFLICT (conferencia_id, transaction_id) DO UPDATE SET contas = excluded.contas, said = NULL, said_by = NULL",
            number,
            entry,
            contas,
        )

    def _missing(self, number: int) -> dict[int, list[int]]:
        """The lançamentos, with the contas that each could be of."""
        looking = _Looking(self._store, number)
        return {one: contas for one in looking.candidates() if (contas := looking.whose(one)) is not None}  # fmt: skip


class _Looking:
    """One look, at one moment."""

    def __init__(self, store: Store, number: int) -> None:
        self._store, self._db, self._number = store, store.db, number

    def candidates(self) -> list[int]:
        """Those of the days that this conferência has, and those that were moved in it."""
        days = self._db.row(
            "SELECT min(first_day) AS first, max(last_day) AS last FROM extratos WHERE conferencia_id = ?1",
            self._number,
        )
        assert days is not None  # noqa: S101 - it adds up
        if days["first"] is None:
            return []
        first, last = map(date.fromisoformat, days)
        return [
            row["id"]
            for row in self._db.rows(
                "SELECT t.id FROM transactions t LEFT JOIN absent a ON a.transaction_id = t.id AND a.conferencia_id = ?1"
                " WHERE t.status = 'confirmed' AND (a.said IS NULL OR a.said = 'moved')"
                " AND (t.occurred_on BETWEEN ?2 AND ?3 OR a.said = 'moved') ORDER BY t.occurred_on, t.id",
                self._number,
                first - timedelta(days=AROUND),
                last,
            )
        ]

    def whose(self, entry: int) -> list[int] | None:
        """The contas that it could be of, none of which has it (below zero: a cartão). None: it may be there, or nobody can say."""
        row = self._db.row(
            "SELECT t.*, COALESCE(q.parcelas, 1) AS parcelas FROM transactions t LEFT JOIN purchases q ON q.id = t.purchase_id"
            " WHERE t.id = ?1 AND t.status = 'confirmed' AND t.kind <> 'refund' AND t.currency = 'BRL'",
            entry,
        )
        if row is None or row["parcelas"] > 1 or self._is_there(row):
            return None
        whose = self._whose(row)
        if not whose or not all(self._has_all_of(conta, row["occurred_on"]) for conta in whose):
            return None
        if self._was_listed(entry, whose) or not self._is_of_this(entry, whose, row["occurred_on"]):
            return None
        if self._may_be_there(row, whose):
            return None
        return sorted(whose)

    # --- whose it is ---

    def _whose(self, row: Row) -> set[int]:
        """Empty: nobody can say, or it leaves no mark at a bank."""
        if row["method"] not in (*MARKS, "unknown"):
            return set()
        if bankwords.apart(row["description"], ()) == "yield":
            return set()
        said = None if row["conta_filled"] else row["conta_id"]
        if row["kind"] == "transfer":
            # One side is enough: without it that money did not move.
            reached = None if row["to_conta_filled"] else row["to_conta_id"]
            paid = row["cartao_id"] is not None or paying.told_so(row)
            return {side for side in (said, None if paid else reached) if side is not None and self._has_all_of(side, row["occurred_on"])}  # fmt: skip
        if row["method"] == "credit_card" and row["kind"] == "expense":
            if row["cartao_id"] is not None:
                return {-row["cartao_id"]}
            return {-each.id for each in self._cartoes.values() if self._may_use(each, row["user_id"])}  # fmt: skip
        if said is not None:
            return {said}
        if row["method"] == "unknown":
            return set()
        return self._contas_of(row["user_id"], row["occurred_on"])

    @cached_property
    def _cartoes(self) -> dict[int, Cartao]:
        kept = Cartoes(self._store)
        return {row["id"]: kept.ever(row["id"]) for row in self._db.rows("SELECT id FROM cartoes")}

    def _may_use(self, cartao: Cartao, person: int | None) -> bool:
        """Not when all that is known of it says that it is somebody else's."""
        users = {one.person for one in cartao.digits}
        owns = person in self._owners[cartao.conta]
        return person is None or owns or not users or bool(users & {person, None})

    @cached_property
    def _owners(self) -> dict[int, set[int]]:
        found: dict[int, set[int]] = defaultdict(set)
        for row in self._db.rows("SELECT conta_id, user_id FROM conta_owners"):
            found[row["conta_id"]].add(row["user_id"])
        return found

    def _contas_of(self, person: int | None, day: date) -> set[int]:
        """All that this person could have paid from on that day. Nobody pays from an investment."""
        return {
            row["id"]
            for row in self._db.rows("SELECT id, removed_at FROM contas WHERE kind <> 'investment'")
            if (person is None or person in self._owners[row["id"]])
            and (
                row["removed_at"] is None
                or row["removed_at"].astimezone(self._store.tz).date() > day
            )  # fmt: skip
        }

    # --- what the extratos have ---

    def _has_all_of(self, conta: int, day: date) -> bool:
        """Is that day on the extratos of this conta, and every one on which the bank could still have entered it?"""
        days = [day + timedelta(days=n) for n in range((_until(day) - day).days + 1)]
        if conta > 0:
            return all(any(first <= each <= last for first, last in self._days[conta]) for each in days)  # fmt: skip
        cartao, sent = self._cartoes[-conta], self._faturas[-conta]
        # The bank may have closed the one before a day or two later than the cartão says.
        days += [day - timedelta(days=n) for n in (1, 2)]
        return all(each <= sent.get(cartao.month_of(each), date.min) for each in days)

    @cached_property
    def _days(self) -> Mapping[int, list[tuple[date, date]]]:
        """Of each conta, the first and the last day of each extrato."""
        found: dict[int, list[tuple[date, date]]] = defaultdict(list)
        for row in self._db.rows(
            "SELECT e.conta_id, e.first_day, e.whole_until FROM extratos e JOIN conferencias f ON f.id = e.conferencia_id"
            f" WHERE e.conta_id IS NOT NULL AND {SURE}",
            self._number,
        ):
            found[row["conta_id"]].append((row["first_day"], row["whole_until"]))
        return found

    @cached_property
    def _faturas(self) -> Mapping[int, dict[str, date]]:
        """Of each cartão, the closed faturas that are there, by month, each with the last day it has. One that somebody sent after the closing may have been
        made before it, and not say so: its last purchase is long before."""
        found: dict[int, dict[str, date]] = defaultdict(dict)
        for row in self._db.rows(
            "SELECT e.cartao_id, e.month, e.closes, e.last_day FROM extratos e JOIN conferencias f ON f.id = e.conferencia_id"
            f" WHERE e.cartao_id IS NOT NULL AND NOT e.is_open AND NOT {faturas.OVER} AND {SURE}",
            self._number,
        ):
            closes = self._cartoes[row["cartao_id"]].closing(row["month"])
            whole = row["closes"] or closes - row["last_day"] <= timedelta(days=NEAR_CLOSING)
            found[row["cartao_id"]][row["month"]] = closes - timedelta(days=1) if whole else row["last_day"]  # fmt: skip
        return found

    def _is_of_this(self, entry: int, whose: Collection[int], day: date) -> bool:
        """Has an extrato of this conferência any of those days? Another one looked already where it has none. What was moved here is looked at anyway."""
        if self._db.value("SELECT 1 FROM absent WHERE conferencia_id = ?1 AND transaction_id = ?2", self._number, entry):  # fmt: skip
            return True
        until = _until(day)
        for row in self._db.rows("SELECT * FROM extratos WHERE conferencia_id = ?1 AND NOT held", self._number):  # fmt: skip
            if row["conta_id"] in whose and row["first_day"] <= until and row["whole_until"] >= day:
                return True
            if row["cartao_id"] is not None and -row["cartao_id"] in whose:
                its = self._cartoes[row["cartao_id"]]
                if its.month_of(day) <= row["month"] <= its.month_of(until):
                    return True
        return False

    # --- what is known of it ---

    def _is_there(self, row: Row) -> bool:
        """Is some movimento this lançamento? Of a transferência one side is enough."""
        return bool(
            self._db.value(
                "SELECT 1 FROM conciliacoes c JOIN movimentos m ON m.id = c.movimento_id JOIN extratos e ON e.id = m.extrato_id"
                f" WHERE c.transaction_id = ?1 AND NOT {faturas.LEFT}",
                row["id"],
            )
        )

    def _was_listed(self, entry: int, whose: Collection[int]) -> bool:
        """In another conferência, for one of these contas. One that was moved since is of another."""
        return any(
            set(row["contas"]) & set(whose)
            for row in self._db.rows(
                "SELECT contas FROM absent WHERE transaction_id = ?1 AND conferencia_id <> ?2 AND said IS NOT 'moved'",
                entry,
                self._number,
            )
        )

    def _may_be_there(self, row: Row, whose: Collection[int]) -> bool:
        """Is there a movimento of that amount, of about that day, that is no lançamento? It waits, or somebody left it out, or excluded what it was. What
        the bank cancelled itself is none."""
        signs = {"expense": (-1,), "income": (1,)}.get(row["kind"], (-1, 1))
        day = row["occurred_on"]
        for each in self._db.rows(
            "SELECT m.id, m.extrato_id, m.cents, c.said_by, c.change_id FROM movimentos m JOIN extratos e ON e.id = m.extrato_id"
            " JOIN conferencias f ON f.id = e.conferencia_id LEFT JOIN conciliacoes c ON c.movimento_id = m.id"
            " LEFT JOIN transactions t ON t.id = c.transaction_id AND t.status = 'confirmed'"
            " WHERE m.same_as IS NULL AND f.undone_at IS NULL AND NOT e.held AND abs(m.cents) = ?1 AND m.occurred_on BETWEEN ?2 AND ?3"
            " AND COALESCE(e.conta_id, -e.cartao_id) IN (SELECT value FROM json_each(?4)) AND t.id IS NULL AND c.saving_id IS NULL",
            row["amount_cents"],
            day - timedelta(days=AROUND),
            day + timedelta(days=AROUND),
            list(whose),
        ):
            if (1 if each["cents"] > 0 else -1) in signs and not self._was_cancelled(each):
                return True
        return False

    def _was_cancelled(self, movimento: Row) -> bool:
        """Both what was taken back and what took it back are nothing, and nobody said so (cancelled.py)."""
        return movimento["said_by"] == "program" and bool(
            self._db.value(
                "SELECT 1 FROM movimentos m JOIN conciliacoes c ON c.movimento_id = m.id WHERE m.extrato_id = ?1 AND m.cents = ?2"
                " AND c.transaction_id IS NULL AND c.saving_id IS NULL AND c.said_by = 'program'",
                movimento["extrato_id"],
                -movimento["cents"],
            )
        )


def may_move(store: Store, entry: int, contas: Collection[int]) -> list[int]:
    """The contas, and below zero the cartões, that a lançamento may be of when it is of none of `contas`. A receita reaches a conta, and so does a transferência."""
    row = store.db.row("SELECT kind, conta_id, to_conta_id FROM transactions WHERE id = ?1", entry)
    assert row is not None  # noqa: S101 - it is on the list
    those = [*store.live_contas()]
    if row["kind"] == "expense":
        those += [-each.id for each in Cartoes(store).all()]
    if row["kind"] == "transfer":  # it does not go to where it came from
        contas = {*contas, row["conta_id"], row["to_conta_id"]}
    return [one for one in those if one not in contas]


def _until(day: date) -> date:
    """The last day on which the bank would enter what happened on this one: three days after it, or the next working day when that is later."""
    after = day + timedelta(days=1)
    while not bankdays.is_working(after):
        after += timedelta(days=1)
    return max(after, day + timedelta(days=SLOWEST))
