"""How a conferência compares an extrato with the ledger, so that what the bank has and what people told become one.

**What becomes of a movimento**, in this order:

1. an extrato of the same conta in an earlier conferência had it: it is what that one was (`_seen_before`). Of the extratos of one conferência that
   have it only the first one's is here at all (Conferencias._count);
   Next comes money for a meta (`_for_a_meta`), and money that only changed place, whatever people had told it as (transfers.py);
2. it is certainly a lançamento that people told (comparing.py), which only gets its conta;
3. the bank took it back itself (cancelled.py), or its words say that it is a yield, the payment of a fatura, or perhaps cash or somebody of the casa
   (bankwords.apart): where no rule knows it, a doubt;
4. the bank's words were seen before, and the program knows who that is and what it is always for (`_known`): it puts the lançamento right, or adds it;
5. the model says (settling.py), a few at a time: this lançamento, a new one, or a doubt.

A doubt is a pending lançamento (`pending_entries`), in no total, until a person says what it is: with a tap or in their own words, to the
question it is part of (questions.py, `answer` and `answer_in_words`), or with the form (`complete`). It may be that no lançamento is to be made.
People can also tell it, or correct what they had told: 2 comes again after every change of the ledger, for as long as something waits.

**It works apart from the messages.** `compare` takes a few movimentos at a time, each few in one transaction, and
gives way in between: people are answered meanwhile. Nothing is remembered outside the database, so after a stop it is
simply called again. Each time it looks at the ledger as it is then. That goes for the model as well: while it thinks people go on,
so what it said counts only for a movimento that has nothing new to be compared with (`_apply`). The others are asked anew.

**What it does to a lançamento**: it is the movimento from then on (`conciliacoes`), gets its conta and its amount, the day too unless the
bank may have been slow, and has the conferência in its history. What it was, its categoria and its notes stay. All of it goes through the
store, as a correction in the app does.

**What can be a movimento of a conta, or of a cartão,** is said here (`_told`): of a conta never what is on a credit card, was paid in cash or with
a vale, or is excluded. What only waits or is expected is no lançamento, and so is not even there.

**On the fatura of a cartão** (`_on_a_card`) there are purchases, which are of whoever uses that card, the payment of the fatura before (paying.py), what the bank charges
for itself, parcelas (inparcelas.py), and estornos (refunding.py). What people told as paid with a credit card can be on it, and nothing that a conta shows. Its day is always the bank's.
Movimentos of a conta go first, and a payment that both have is found by the second. An estorno waits until the purchases are settled.

**What people told and the extratos do not have** (absent.py) is listed last, when nothing else waits, and people keep, exclude or move each (`answer_absent`).

**What people took out stays out**: an excluded lançamento, also once it was erased, and a doubt that was thrown away. The movimento is `out`,
and nothing is made of it again, whichever extrato has it.
"""

from __future__ import annotations

import asyncio
import json
from collections import defaultdict
from collections.abc import Awaitable, Callable, Collection, Iterable, Mapping, Sequence
from dataclasses import dataclass, replace
from datetime import date, timedelta
from decimal import Decimal
from sqlite3 import Row
from typing import Any, Literal

from . import (
    bankwords,
    cancelled,
    cardwords,
    confirming,
    faturas,
    inparcelas,
    metas,
    paying,
    previstos,
    refunding,
    yields,
)
from .absent import Absent, Outcome, may_move
from .answering import Asked, Asks, Entry, Said
from .cartoes import Cartao, Cartoes
from .comparing import (
    AROUND,
    SLOWEST,
    Entered,
    Told,
    around,
    can_be_of,
    certain,
    could_be_slow,
    equal,
    fits_exactly,
    happened,
    like,
    near,
    the_one,
)
from .conferencias import (
    Conferencias,
    Seen,
    Step,
    Waiting,
    Why,
    absent,
    all_waiting,
    bank_of,
    cartao_of,
    movimentos,
    one,
    waiting,
)
from .db import Database
from .inparcelas import InParcelas, NeedsTap
from .moved import Facts
from .questions import LEAVE, OTHER, PLAIN, SAME, Asking, party_of
from .settling import (
    AT_A_TIME,
    FILED,
    Answer,
    Candidate,
    Doubt,
    Is,
    Item,
    Known,
    New,
    Part,
    same_party,
    suspects,
)
from .store import Store
from .text import normalize
from .transfers import Transfers

AT_ONCE = 20  # movimentos in one transaction
SaidBy = Literal["program", "model", "person"]
# Asks the model about a part (settling.settle). -> what it said, by movimento. It may leave some out.
Think = Callable[[Part], Awaitable[Mapping[int, Answer]]]
# Excludes lançamentos together for a conferência, as whoever tapped (exclusion.py): one that is the same as another one, or parcelas of a purchase.
Exclude = Callable[[Collection[int], int | None, int], None]


class Settled(Exception):
    """That doubt does not wait any more. `by`: the number of who answered it."""

    def __init__(self, by: int | None = None, discarded: bool = False) -> None:
        super().__init__(by)
        self.by, self.discarded = by, discarded


class NotOffered(Exception):
    """That answer is none of the ones that the question has now."""


@dataclass(frozen=True)
class Answered:
    """What an answer came to."""

    conferencia: int
    recorded: tuple[int, ...] = ()  # the lançamentos that were made, or are it
    left: int = 0  # movimentos that are to be none
    open: int = 0  # movimentos that something else is asked about now
    said: str = ""  # what was done, when it is no lançamento that was made


SAID: Mapping[str, Outcome] = {"keep": "kept", "exclude": "excluded", "move": "moved"}


@dataclass(frozen=True)
class AboutAbsent:
    """What an answer about lançamentos that the extratos do not have came to."""

    conferencia: int
    entries: tuple[int, ...]  # those it counted for
    # Of one that was moved: it is on the extrato of that conta, or that one does not have it either. None: nobody knows yet.
    there: Literal["found", "absent"] | None = None


class Reconciling:
    def __init__(self, store: Store) -> None:
        self._store, self._db, self._kept = store, store.db, Conferencias(store)
        self._transfers = Transfers(self)
        self._parcelas = InParcelas(store)
        self._absent = Absent(store)

    async def compare(self, think: Think | None = None, *, later: bool = False) -> None:
        """All there is to do now. `think`: None, there is no model, and what needs it waits for people. `later`: it cannot be
        asked now, and what needs it is left for the next time."""
        while True:
            going = True
            while going:
                going = self._compare_some(waits_for_model=think is not None or later)
                await asyncio.sleep(0)
            part = None if think is None or later else await self._part()
            if part is None:
                return
            answers = await think(part) if think is not None else {}
            # Whoever tells the same meanwhile is told that it is there, or it is found here: never both.
            async with self._store.recording:
                self._apply(part, answers)

    async def give_up(self) -> None:
        """The model could not be asked about the next part, time after time: people are."""
        part = await self._part()
        if part is not None:
            async with self._store.recording:
                self._apply(part, {one.entered.id: Doubt("unclear") for one in part.items})

    def end(self, number: int, person: int) -> None:
        """Somebody ends it with whatever is left (Conferencias.end). What nheww had not come to by then is asked about too, so that it stays as a
        lançamento pendente. Raises Gone."""
        with self._db.transaction():
            if one(self._db, number).step == "comparing":
                left = self.left(number)
                for each in (one for one in left if one.doubt is None):
                    leader = self._parcelas.leader(each, left)
                    self._wait(each, Doubt("unclear"), waits_for=leader.id if leader else None)
            self._kept.end(number, person)

    def _compare_some(self, *, waits_for_model: bool = False) -> bool:
        """Settle a few movimentos, without the model. -> whether to go on. When there is nothing more to do so the step
        is left in the same transaction: nothing that was told by then is missed."""
        db = self._db
        with db.transaction():
            row = db.row("SELECT id, step FROM conferencias WHERE step IN ('comparing', 'asking')")
            if row is None:
                return False
            number = row["id"]
            there = movimentos(db, number)
            left = [each for each in there if each.entry is None and each.saving is None]
            open_ones = [each for each in left if each.came == "waits" and each.doubt is None]
            done = self._seen_before(number)
            if not done:
                waits = [each for each in left if each.came == "waits"]
                ours = self._transfers.look(waits)
                done = self._for_a_meta(waits, ours.held) or self._transfers.settle(
                    number, waits, ours, most=AT_ONCE
                )
            if not done:
                open_ones = [each for each in open_ones if each.id not in ours.held]
                entered = [_entered(each) for each in left if each.id not in ours.held]
                done = self._of_told_purchases(number, entered)
            if not done:
                entered = [each for each in entered if not each.in_parcelas]
                told = self._told(entered)
                entered, pairs = self._certain(entered, told)
                # After what is certain was done: it may leave these alone with each other.
                sure = self._not_by_chance(pairs or equal(entered, told))
                for movimento, one_told in sure[:AT_ONCE]:
                    self._link(number, movimento, one_told, "program")
                    done += 1
                done = done or self._of_told_purchases(number, entered)
                if not done and row["step"] == "comparing":
                    done = self._by_itself(number, open_ones, told, left)
            if done:
                self._store.items_changed([one(db, number).place])
                return True
            if open_ones and waits_for_model and row["step"] == "comparing":
                return False
            self._parcelas.look_for_missing(number, there)
            now = one(db, number)
            waits = bool(now.came["waits"] or now.files_wait or now.not_come)
            # Last: an answer to anything else may find one of them.
            listed = self._absent.look(number, waits=waits)
            left = db.value("SELECT 1 FROM absent WHERE conferencia_id = ?1 AND said IS NULL LIMIT 1", number)  # fmt: skip
            step: Step = "asking" if waits or left else "finished"
            self._kept.go_on(number, step, {"comparing", "asking"} - {step})
            if listed:
                self._kept.asks_now(number)
            return False

    def _certain(
        self, entered: list[Entered], told: list[Told]
    ) -> tuple[list[Entered], list[tuple[Entered, Told]]]:
        """Without what a fixo came to in another month (confirming.of_another_month), unless that has the very same day."""
        while True:
            pairs = certain(entered, told)
            wrong = {
                movimento.id: one.id
                for movimento, one in pairs or equal(entered, told)
                if movimento.day != one.day
                and confirming.of_another_month(self._store, one.id, movimento.day)
            }
            if not wrong:
                return entered, pairs
            entered = [
                replace(each, isnt=each.isnt | {wrong[each.id]}) if each.id in wrong else each
                for each in entered
            ]

    def _not_by_chance(self, pairs: list[tuple[Entered, Told]]) -> list[tuple[Entered, Told]]:
        """Without those of another day whose names have nothing in common: two purchases may have the same amount in one week. The model looks at them, or people."""
        late = [one.id for movimento, one in pairs if movimento.day != one.day]
        if not late:
            return pairs
        said = {
            row["id"]: row["said"]
            for row in self._db.rows(
                "SELECT t.id, p.name || ' ' || COALESCE(t.description, '') || ' ' || COALESCE(t.notes, '') AS said FROM transactions t"
                " JOIN counterparties p ON p.id = t.counterparty_id WHERE t.id IN (SELECT value FROM json_each(?1)) AND t.kind != 'transfer'",
                json.dumps(late),
            )
        }
        return [
            (movimento, one)
            for movimento, one in pairs
            if movimento.day == one.day
            or not bankwords.share_nothing(movimento.called, said.get(one.id, ""))
        ]

    def _of_told_purchases(self, number: int, entered: Sequence[Entered]) -> int:
        """The parcelas of purchases that are in the ledger (inparcelas.py), and those that a person excluded. -> how many were settled."""
        ours = [each for each in entered if each.in_parcelas]
        pairs = self._parcelas.sure(ours)[:AT_ONCE]
        for movimento, fit in pairs:
            self._settle_parcela(number, movimento, self._parcelas.line(movimento), fit, "program")
        if pairs:
            return len(pairs)
        done = 0
        for each in ours:
            if (gone := self._parcelas.out(self._parcelas.line(each))) is not None:
                self._keep(each.id, gone, "program", None)
                done += 1
        for each in entered:
            if done == 0 and each.conta < 0 and not each.parcela and (found := self._parcelas.unnumbered(each)):  # fmt: skip
                self._settle_parcela(number, each, *found, "program")
                done += 1
        return done

    def _settle_parcela(
        self,
        number: int,
        movimento: Entered,
        line: inparcelas.Line,
        fit: inparcelas.Fit,
        said_by: SaidBy,
        by: int | None = None,
        exclude: Exclude | None = None,
    ) -> int:
        changes: dict[str, Any] = {"cartao_id": line.cartao.id, "method": "credit_card"}
        digits = self._db.value("SELECT digits FROM movimentos WHERE id = ?1", movimento.id)
        if (person := self._user_of(line.cartao.id, digits)) is not None:
            changes["user_id"] = person
        entry = self._parcelas.settle(number, line, fit, changes, by, _of_a_purchase(exclude))
        self._keep(movimento.id, entry, said_by, self._last_change(entry))
        return entry

    # --- 1. what an earlier extrato had ---

    def _seen_before(self, number: int) -> int:
        """Two extratos of a conta that cover the same day both list all of it, so a day has as many movimentos of one
        amount as the conferência that has the most of them. What one of the two came to, the other did as well, whichever was
        settled first. The words are not compared, nor is the bank's own name: both change from one file to the next. -> how
        many were settled."""
        ours, before = self._twins(number)
        done, places = 0, set()
        for key, new in ours.items():
            for old in before.get(key, {}).values():
                here, there = _unmatched(new, old)
                settled = [each for each in there if each["settled"]]
                open_there = [each for each in there if not each["settled"]]
                for each in here:
                    if not each["settled"] and settled:
                        # It is what that one was, with nothing done to it now.
                        twin = settled.pop()
                        self._keep(each["id"], twin["transaction_id"], twin["said_by"], None, twin["id"], adds_up=twin["adds_up"], saving=twin["saving_id"])  # fmt: skip
                    elif each["settled"] and open_there:
                        twin = open_there.pop(0)
                        self._ask_there(twin["id"], each["id"])
                        self._keep(twin["id"], each["transaction_id"], each["said_by"], each["change_id"], each["id"], adds_up=each["adds_up"], saving=each["saving_id"])  # fmt: skip
                        places.add(twin["message_id"])
                    elif open_there:
                        twin = open_there.pop(0)
                        if twin["status"] != "open" or each["status"] == "open":
                            continue
                        # People are asked here from now on: an answer to that one is an answer to this one.
                        self._db.run(
                            "UPDATE pending_entries SET movimento_id = ?2, round = NULL WHERE movimento_id = ?1 AND asked_by IS NULL",
                            twin["id"],
                            each["id"],
                        )
                        self._db.run(
                            "INSERT INTO pending_entries (movimento_id, why, may_be, not_these, draft, told_at, asked_by)"
                            " SELECT ?2, why, may_be, not_these, draft, told_at, ?1 FROM pending_entries WHERE movimento_id = ?1",
                            each["id"],
                            twin["id"],
                        )
                        places.add(twin["message_id"])
                    else:
                        continue
                    done += 1
                if done:
                    self._store.items_changed(places)
                    return done  # what they are has changed: look again
        return 0

    def _twins(self, number: int) -> tuple[dict[Any, list[Row]], dict[Any, dict[int, list[Row]]]]:
        """The movimentos of this conferência, and of each one before it, by conta, day and amount."""
        ours: dict[Any, list[Row]] = defaultdict(list)
        before: dict[Any, dict[int, list[Row]]] = defaultdict(lambda: defaultdict(list))
        for row in self._db.rows(
            "SELECT m.id, m.occurred_on, m.cents, m.parcela, e.month, COALESCE(e.conta_id, -e.cartao_id) AS whose, e.conferencia_id, f.message_id,"
            " c.transaction_id, c.saving_id, COALESCE(c.adds_up, 0) AS adds_up, COALESCE(c.said_by, 'person') AS said_by, c.change_id,"
            " CASE WHEN p.asked_by IS NULL THEN p.status END AS status,"
            " (c.movimento_id IS NOT NULL OR COALESCE(p.status = 'discarded', 0)) AS settled FROM movimentos m"
            " JOIN extratos e ON e.id = m.extrato_id JOIN conferencias f ON f.id = e.conferencia_id"
            " LEFT JOIN conciliacoes c ON c.movimento_id = m.id"
            " LEFT JOIN pending_entries p ON p.movimento_id = m.id"
            " WHERE m.same_as IS NULL AND NOT e.held AND (e.conferencia_id = ?1 OR (e.conferencia_id < ?1 AND f.undone_at IS NULL AND EXISTS (SELECT 1 FROM extratos o"
            " WHERE o.conferencia_id = ?1 AND NOT o.held AND (o.conta_id = e.conta_id"
            # A purchase is on one fatura: what another one has is another.
            " AND m.occurred_on BETWEEN o.first_day AND o.last_day OR o.cartao_id = e.cartao_id AND o.month = e.month)))) ORDER BY m.id",
            number,
        ):
            key = (row["whose"], row["month"], row["occurred_on"], row["cents"], row["parcela"])
            if row["conferencia_id"] == number:
                ours[key].append(row)
            else:
                before[key][row["conferencia_id"]].append(row)
        return ours, before

    # --- 2. what people told ---

    def _told(self, left: Sequence[Entered]) -> list[Told]:
        """The lançamentos that may be one of them: of about those days, and not a movimento already."""
        return [told for told, _ in self._free(left)]

    def _free(self, left: Sequence[Entered], *, elsewhere: bool = False) -> list[tuple[Told, Row]]:
        """`elsewhere`: also those that no conta can show, such as what was told as paid by credit card. They count as what they
        did to the money of the casa, and are of no conta."""
        if not left:
            return []
        days = [each.day for each in left]
        earliest, latest = (
            min(days) - timedelta(days=AROUND),
            max(days) + timedelta(days=AROUND),
        )
        owned: dict[int | None, set[int]] = defaultdict(set)
        for row in self._db.rows("SELECT user_id, conta_id FROM conta_owners"):
            owned[row["user_id"]].add(row["conta_id"])
        every = _Every(
            frozenset(row["id"] for row in self._db.rows("SELECT id FROM contas")),
            frozenset(-row["id"] for row in self._db.rows("SELECT id FROM cartoes")),
        )

        # A transferência has a side in each of two contas. What was told may be days from its movimento.
        taken = {
            (row["transaction_id"], bool(row["out"]))
            for row in self._db.rows(
                "SELECT c.transaction_id, m.cents < 0 AS out FROM conciliacoes c"
                " JOIN movimentos m ON m.id = c.movimento_id"
                " JOIN extratos e ON e.id = m.extrato_id"
                f" JOIN transactions t ON t.id = c.transaction_id WHERE t.occurred_on BETWEEN ?1 AND ?2 AND NOT {faturas.LEFT}",
                earliest,
                latest,
            )
        }
        found = []
        for row in self._db.rows(
            "SELECT t.*, p.name AS counterparty, c.name AS category, u.name AS person, COALESCE(q.parcelas, 1) AS parcelas FROM transactions t"
            " LEFT JOIN purchases q ON q.id = t.purchase_id"
            " JOIN counterparties p ON p.id = t.counterparty_id"
            " LEFT JOIN categories c ON c.id = t.category_id LEFT JOIN users u ON u.id = t.user_id"
            " WHERE t.status = 'confirmed' AND t.currency = 'BRL'"
            " AND t.occurred_on BETWEEN ?1 AND ?2 ORDER BY t.id",
            earliest,
            latest,
        ):
            sides = _sides(
                row, owned[row["user_id"]], lambda name: owned[self._store.called(name)], every
            )
            if elsewhere and (not sides or (row["kind"] == "transfer" and len(sides) < 2)):
                known = {one.cents < 0 for one in sides}
                ways = (
                    {-1, 1}
                    if row["kind"] == "transfer"
                    else {-1 if row["kind"] == "expense" else 1}
                )
                sides += [
                    _side(row, way * row["amount_cents"], frozenset())
                    for way in sorted(ways)
                    if (way < 0) not in known
                ]
            found += [(one, row) for one in sides if (one.id, one.cents < 0) not in taken]
        return found

    def _link(
        self,
        number: int,
        movimento: Entered,
        told: Told,
        said_by: SaidBy,
        by: int | None = None,
        exclude: Exclude | None = None,
    ) -> int:
        """This lançamento is this movimento: it is put right as a person would do it in the app. `by`: who said so. -> the lançamento, which of a purchase
        in parcelas is the one of this fatura."""
        if movimento.in_parcelas and not previstos.of_transactions(self._db, [told.id]):
            line = self._parcelas.line(movimento)
            fit = next((one for one in self._parcelas.fits(line) if one.entry == told.id), None)
            if fit is None:
                raise NotOffered
            try:
                return self._settle_parcela(number, movimento, line, fit, said_by, by, exclude)
            except NeedsTap as exc:
                raise NotOffered from exc
        row = self._db.row("SELECT * FROM transactions WHERE id = ?1", told.id)
        day = happened(movimento, row["occurred_on"])
        changes: dict[str, Any]
        if (cartao := cartao_of(movimento.conta)) is not None:
            changes, day = self._as_on_a_card(row, movimento, cartao)
        else:
            side = "to_conta" if row["kind"] == "transfer" and told.cents > 0 else "conta"
            # The bank says it: it is no guess of nheww's any more, that would follow whoever paid.
            changes = {f"{side}_id": movimento.conta}
            if told.either_way and self._is_settled(told.id):
                day = movimento.day  # until now it had the day that its fatura has
        if abs(movimento.cents) != row["amount_cents"]:
            changes["amount"] = _reais(movimento.cents)
        if (
            cartao is None
            and not Facts(row["kind"], row["method"], None, None, row["cartao_id"]).has_conta
        ):
            # Told as paid with a cartão or in cash, and a person says that it is this one all the same.
            text = self._db.value("SELECT text FROM movimentos WHERE id = ?1", movimento.id)
            changes |= {"method": bankwords.method(text) or "other"}
        moves = day != row["occurred_on"]
        self._store.correct(
            told.id,
            changes,
            day=day if moves else None,
            time="none" if moves else None,  # the hour was of the other day
            conferencia=number,
            by=by,
        )
        self._keep(movimento.id, told.id, said_by, self._last_change(told.id))
        return told.id

    def _as_on_a_card(
        self, row: Row, movimento: Entered, cartao: int
    ) -> tuple[dict[str, Any], date]:
        """-> what changes in a lançamento that is on this fatura, and its day."""
        if row["kind"] == "transfer":
            late = abs(movimento.day - row["occurred_on"]) > timedelta(days=SLOWEST)
            return {"cartao_id": cartao}, movimento.day if late else row["occurred_on"]
        its = self._db.row("SELECT text, digits FROM movimentos WHERE id = ?1", movimento.id)
        assert its is not None  # noqa: S101 - it is on the fatura
        changes = {"cartao_id": cartao, "method": "credit_card"}
        if (person := self._user_of(cartao, its["digits"])) is not None:
            changes["user_id"] = person
        if row["kind"] == "refund" and row["refund_of"] is None:
            of = refunding.find(
                self._db,
                cartao,
                movimento.day,
                movimento.cents,
                its["text"],
                self._last_of(cartao, movimento.month),
            )
            if of is not None and of.purchase is not None:
                changes["refund_of"] = of.purchase
        return changes, row["occurred_on"] if movimento.in_parcelas else movimento.day

    def _last_of(self, cartao: int, month: str | None) -> date | None:
        """The last day of a fatura."""
        return Cartoes(self._store).ever(cartao).closing(month) - timedelta(days=1) if month else None  # fmt: skip

    def _user_of(self, cartao: int, digits: str | None) -> int | None:
        """Who uses the card with these last digits."""
        return self._db.value(
            "SELECT user_id FROM cartao_digits WHERE cartao_id = ?1 AND digits = ?2", cartao, digits
        )

    def _last_change(self, entry: int) -> int:
        """Of it, or of all its purchase."""
        return self._db.value(
            "SELECT max(h.id) FROM transactions t JOIN entry_changes h ON h.transaction_id = t.id OR h.purchase_id = t.purchase_id WHERE t.id = ?1",
            entry,
        )

    def _keep(
        self,
        movimento: int,
        entry: int | None,
        said_by: SaidBy,
        change: int | None,
        twin: int | None = None,
        *,
        adds_up: bool | int = False,
        saving: int | None = None,
    ) -> None:
        """`twin`: the movimento of another extrato that it is as well, which says so. `adds_up`: it is one of the yields that the
        lançamento is. `saving`: it is this money of a meta, and no lançamento."""
        self._db.run(
            "INSERT INTO conciliacoes (movimento_id, transaction_id, said_by, change_id, by_twin, adds_up, saving_id)"
            " VALUES (?1, ?2, ?3, ?4, ?5, ?6, ?7)"
            # From one that was excluded meanwhile.
            " ON CONFLICT (movimento_id) DO UPDATE SET transaction_id = excluded.transaction_id,"
            " said_by = excluded.said_by, change_id = excluded.change_id, by_twin = excluded.by_twin,"
            " adds_up = excluded.adds_up, saving_id = excluded.saving_id",
            movimento,
            entry,
            said_by,
            change,
            twin,
            int(adds_up),
            saving,
        )
        # Nobody has to be asked any more. What a person did with one stays, and what is asked elsewhere waits behind that.
        self._db.run(
            "DELETE FROM pending_entries WHERE movimento_id = ?1 AND status <> 'recorded' AND asked_by IS NULL",
            movimento,
        )

    def _ask_there(self, twin: int, movimento: int) -> None:
        """What is asked about a movimento of an earlier extrato is settled with this one, for as long as this one is there."""
        self._db.run(
            "UPDATE pending_entries SET asked_by = ?2 WHERE movimento_id = ?1 AND status = 'open' AND asked_by IS NULL",
            twin,
            movimento,
        )

    # --- 3 and 4. what the bank's words say ---

    def _by_itself(
        self, number: int, open_ones: Sequence[Seen], told: list[Told], left: Sequence[Seen]
    ) -> int:
        """-> how many were settled, or left to people."""
        holders = self._holders()
        done, added_up = 0, set[int]()
        if gone := cancelled.pairs([each for each in open_ones if each.conta > 0]):
            for each in (one for pair in gone for one in pair):
                self._keep(each.id, None, "program", None)
            return len(gone)
        # The payment of a fatura last: what was done before may be the same one.
        for each in sorted(open_ones, key=lambda one: (one.conta < 0, paying.by_cartao(one))):
            if done == AT_ONCE or (done and paying.by_cartao(each)):
                break
            if each.id in added_up:
                continue
            entered = _entered(each)
            on_a_card = each.conta < 0
            if entered.in_parcelas and (leader := self._parcelas.leader(each, left)) is not None:
                # What is asked of that one settles this one as well.
                if leader.doubt is not None:
                    self._wait(each, Doubt("what_for"), waits_for=leader.id)
                    done += 1
                continue
            if on_a_card:
                came_to = self._on_a_card(number, each, open_ones)
                done += came_to == "done"
                if came_to != "":
                    continue
            what = None if on_a_card else _yields(each, holders)
            if what is not None:
                left = [one for one in open_ones if one.id not in added_up]
                added_up |= self._add_up(number, each, left, holders)
                if each.id in added_up:
                    done += 1
                    continue
                if what == "yield":
                    self._wait(each, Doubt("yield"))
                    done += 1
                    continue
            if not on_a_card and (again := self._as_before(each)) is not None:
                if not self._transfers.again(number, each, again):
                    self._add(number, each, again, "program")
                done += 1
                continue
            if done and entered.in_parcelas:
                break  # what was done may be the purchase of this one
            if not (on_a_card and each.cents > 0) and self._as_expected(number, each):
                done += 1
                continue
            apart = None if what == "tax" or on_a_card else bankwords.apart(each.text, holders)
            if apart == "fatura" and self._paid_a_fatura(number, each):
                done += 1
                continue
            if apart is None and not on_a_card and self._transfers.perhaps(each):
                apart = "ours"
            if apart in ("ours", "cash", "invested") and self._was_else(each):
                apart = None
            if apart is None and not on_a_card and cancelled.takes_back(each) and not cancelled.gives_back(each):  # fmt: skip
                self._wait(each, Doubt("unclear"))
                done += 1
                continue
            if apart is not None:
                self._wait(each, Doubt(apart))
                done += 1
                continue
            known = self._known(each)
            if known is None:
                if not on_a_card and self._transfers.is_own_salary(each) and self._is_news(each):
                    new = New("income", "Salário", None, bankwords.method(each.text) or "bank_transfer", "Salário")  # fmt: skip
                    self._add(number, each, new, "program")
                    done += 1
                continue
            item = self._item(entered, each.text, self._free([entered], elsewhere=True), {})
            fitting = [one for one in item.candidates if one.fits]
            same = [one for one in fitting if same_party(one, known["counterparty"])]
            chosen = the_one(entered, [one.told for one in same])
            # Two people may share a first name: only the very same contraparte needs nobody to look.
            its = {one.told for one in same if one.told.party == known["counterparty_id"]}
            if chosen is not None and chosen in its:
                self._link(number, entered, chosen, "program")
                done += 1
            elif not any(near(each.cents, one.told.cents) for one in fitting) and not suspects(
                item, known["counterparty"], set()
            ):
                category = self._always(known["counterparty_id"], each.cents, each.called)
                if category is not None and not (on_a_card and category["kind"] == "income"):
                    self._add(number, each, New(**category, counterparty=known["counterparty"], method=bankwords.method(each.text) or known["method"], description=known["description"]), "program")  # fmt: skip
                    done += 1
        return done

    def _is_news(self, each: Seen) -> bool:
        """Nobody told anything that this income may be, and the casa expects none about now."""
        if self._items([each])[0].candidates:
            return False
        about = previstos.waiting(self._db, each.day + confirming.AHEAD, each.day - confirming.AHEAD)  # fmt: skip
        return all(one.kind != "income" for one in about)

    def _on_a_card(
        self, number: int, each: Seen, open_ones: Sequence[Seen]
    ) -> Literal["done", "later", ""]:
        """What the words of a fatura say by themselves. "later": when more is known; "": nothing."""
        cartao = Cartoes(self._store).ever(-each.conta)
        if paying.by_cartao(each):
            self._pay(number, each, cartao)
            return "done"
        back = each.cents > 0
        if back and any(one.conta < 0 and one.cents < 0 for one in open_ones):
            return "later"
        if not back and (rest := self._parcelas.ahead(each)):
            self._wait(each, Doubt("ahead", tuple(one.rows[0].id for one in rest)))
            return "done"
        if (fee := cardwords.fee(each.text)) is not None:
            bank = bank_of(self._db, each.conta) or cartao.name
            category = self._charges(bank, fee)
            if category is None:
                return ""
            kind = "refund" if back else "expense"
            of = refunding.of_fee(self._db, cartao.id, each.day, each.cents, fee) if back else None
            self._add(number, each, New(kind, bank, category, "credit_card", fee, refund_of=of), "program")  # fmt: skip
            return "done"
        if not back:
            return ""
        found = refunding.find(
            self._db,
            cartao.id,
            each.day,
            each.cents,
            each.text,
            self._last_of(cartao.id, each.month),
        )
        if found is None:
            return ""
        new = New("refund", found.counterparty, found.category, "credit_card", found.description, refund_of=found.purchase)  # fmt: skip
        self._add(number, each, new, "program")
        return "done"

    def _charges(self, bank: str, what: str) -> str | None:
        """The categoria of what a bank charges for itself: the one that this had before, or Contas."""
        had = self._db.value(
            "SELECT c.name FROM transactions t JOIN counterparties p ON p.id = t.counterparty_id JOIN categories c ON c.id = t.category_id"
            " WHERE t.status = 'confirmed' AND p.slug = ?1 AND t.description = ?2 ORDER BY t.occurred_on DESC, t.id DESC LIMIT 1",
            normalize(bank),
            what,
        )
        contas = self._store.find_category("Contas")
        return had or (contas["name"] if contas else None)

    def _paid_a_fatura(self, number: int, each: Seen) -> bool:
        """The bank of a conta says that it paid a fatura. -> is it known which one?"""
        cartao = paying.which(self._store, each) if each.cents < 0 else None
        if cartao is not None:
            self._pay(number, each, cartao)
        return cartao is not None

    def _pay(self, number: int, each: Seen, cartao: Cartao) -> None:
        """A transferência to this cartão: the one that somebody told, with about that amount, or a new one."""
        entered = _entered(each)
        told = [
            one
            for one, row in self._free([entered])
            if one.either_way
            and can_be_of(entered, one)
            and row["cartao_id"] in (None, cartao.id)
            and around(entered, one.day)
            and near(each.cents, one.cents)
            and not self._is_settled(one.id)
        ]
        if len(told) > 1:
            self._wait(each, Doubt("which", tuple(one.id for one in told), cartao.name))
        elif told:
            self._link(number, entered, told[0], "program")
            if told and each.conta > 0:
                self._store.correct(told[0].id, {"cartao_id": cartao.id}, conferencia=number)
        else:
            method = bankwords.method(each.text) or "unknown"
            new = New("transfer", cartao.name, None, method, paying.DESCRIPTION, cartao=cartao.id)
            self._record(number, each, new, "program")

    def _for_a_meta(self, left: Sequence[Seen], ours: Collection[int] = ()) -> int:
        """Money that people told for a meta and the bank's words say went to another place of theirs: it is that, and no lançamento. The meta
        has it already. `ours`: the movimentos that went to another conta of theirs whatever the bank says. -> how many were."""
        holders = self._holders()
        left = [
            each
            for each in left
            if each.conta > 0
            and (
                bankwords.apart(each.text, holders) in ("invested", "ours")
                or (each.id in ours and not bankwords.is_cash(each.text, each.cents))
            )
        ]
        if not left:
            return 0
        days = [each.day for each in left]
        told = [one for one in metas.between(self._db, min(days) - timedelta(days=SLOWEST), max(days)) if not one.closing]  # fmt: skip
        # As a transferência, it may leave one conta and reach another.
        taken = {
            (row["saving_id"], bool(row["out"]))
            for row in self._db.rows(
                "SELECT c.saving_id, m.cents < 0 AS out FROM conciliacoes c JOIN movimentos m ON m.id = c.movimento_id"
                " WHERE c.saving_id IS NOT NULL"
            )
        }
        kinds = {row["id"]: row["kind"] for row in self._db.rows("SELECT id, kind FROM contas")}
        owners = {(row["conta_id"], row["user_id"]) for row in self._db.rows("SELECT * FROM conta_owners")}  # fmt: skip
        done = 0
        for each in left:
            # What is put in leaves the conta it is spent from, and reaches the one it is kept in.
            signed = -each.cents if kinds[each.conta] == "checking" else each.cents
            fitting = [
                one
                for one in told
                if one.signed == signed
                and (one.id, each.cents < 0) not in taken
                and timedelta(0) <= each.day - one.day <= timedelta(days=SLOWEST)
            ]
            if not fitting:
                continue
            one = min(fitting, key=lambda one: ((each.conta, one.person_id) not in owners, each.day - one.day, one.id))  # fmt: skip
            self._keep(each.id, None, "program", None, saving=one.id)
            taken.add((one.id, each.cents < 0))
            done += 1
        return done

    def _add_up(
        self, number: int, one_of: Seen, open_ones: Sequence[Seen], holders: list[str]
    ) -> set[int]:
        """All that this conta yielded in that month goes into one lançamento (yields.py). -> the movimentos that are in it now."""
        day, conta = one_of.day, one_of.conta
        those = [
            each
            for each in open_ones
            if (each.conta, previstos.month_of(each.day)) == (conta, previstos.month_of(day))
            and _yields(each, holders) is not None
        ]
        now = yields.month(self._db, conta, day)
        if now.out:
            for each in those:
                self._keep(each.id, None, "program", None, adds_up=True)
            return {each.id for each in those}
        those = yields.fitting(those, now.there.cents if now.there else 0)
        if not those:
            return set()
        entry = now.entry or self._told_yield(those)
        entry = yields.add_to(self._store, number, entry, now.there, those)
        change = self._last_change(entry)
        for each in those:
            self._keep(each.id, entry, "program", change, adds_up=True)
        return {each.id for each in those}

    def _told_yield(self, those: Sequence[Seen]) -> int | None:
        """What somebody told that this month yielded, by its words, with an amount that is like the sum."""
        cents, any_day = sum(each.cents for each in those), _entered(those[0])
        month = previstos.month_of(any_day.day)
        first = any_day.day.replace(day=1)
        days = [replace(any_day, day=first), replace(any_day, day=self._db.month_end(first))]
        found = [
            told.id
            for told, row in self._free(days)
            if row["kind"] == "income"
            and previstos.month_of(told.day) == month
            and can_be_of(any_day, told)
            and like(cents, told.cents)
            and bankwords.apart(row["description"], ()) == "yield"
        ]
        return found[0] if len(found) == 1 else None

    def _was_else(self, each: Seen) -> bool:
        """Did people say what these words of the bank are, and never that the money only changed place?"""
        rows = self._answers(each.called, each.cents) if each.called else []
        return bool(rows) and all(row["kind"] != "transfer" for row in rows)

    def _expects(self, each: Seen) -> bool:
        """Is it what the casa pays, or is paid, every month, as far as nobody said that it is not?"""
        if each.doubt is not None and waiting(self._db, each.doubt).draft.get("not_expected"):
            return False
        kind = "income" if each.cents > 0 else "expense"
        return bool(confirming.named(self._store, kind=kind, cents=abs(each.cents), day=each.day, text=each.text))  # fmt: skip

    def _as_expected(self, number: int, each: Seen) -> bool:
        """The bank names somebody whom the casa expects to pay, or to be paid by, about now, with that amount. -> was it settled, or
        left to people?"""
        kind = "income" if each.cents > 0 else "expense"
        found = confirming.named(self._store, kind=kind, cents=abs(each.cents), day=self._parcelas.day(each), text=each.text)  # fmt: skip
        if not found:
            return False
        one = found[0]
        entered = _entered(each)
        item = self._item(entered, each.text, self._free([entered], elsewhere=True), {})
        others = {p.transaction_id for p in previstos.of_transactions(self._db, [c.told.id for c in item.candidates]) if p.fixo != one.fixo}  # fmt: skip
        may_be = [c.told.id for c in suspects(item, one.counterparty, set()) if c.told.id not in others | {one.transaction_id}]  # fmt: skip
        if may_be:
            self._wait(each, Doubt("which", tuple(may_be), one.counterparty))
            return True
        method = bankwords.method(each.text) or "unknown"
        self._add(number, each, New(kind, one.counterparty, one.category, method, one.name), "program")  # fmt: skip
        return True

    def _known(self, each: Seen) -> Row | None:
        """The last lançamento with the same words of the bank, when they always meant the same contraparte. It is worked out
        from the lançamentos as they are now, so whoever corrects one corrects this too: what people said of these words
        counts alone. When they said two things, the words name nobody (a payment company)."""
        if not each.called:
            return None
        rows = self._db.rows(
            "SELECT t.*, p.name AS counterparty, c.said_by, EXISTS (SELECT 1 FROM entry_changes h, json_each(h.fields) f"
            " WHERE h.transaction_id = t.id AND h.user_id IS NOT NULL AND h.done = 'atualizado'"
            " AND json_extract(f.value, '$.field') = 'counterparty') AS corrected"
            " FROM movimentos m JOIN conciliacoes c ON c.movimento_id = COALESCE(m.same_as, m.id)"
            " JOIN transactions t ON t.id = c.transaction_id AND t.status = 'confirmed'"
            " JOIN counterparties p ON p.id = t.counterparty_id"
            " WHERE m.called = ?1 AND (m.cents < 0) = ?2 ORDER BY m.occurred_on, m.id",
            each.called,
            each.cents < 0,
        )
        said = [row for row in rows if row["corrected"] or row["said_by"] == "person"]
        # What was found by its amount alone may have been another purchase of the same amount.
        those = said or [
            row
            for row in rows
            if row["said_by"] == "model" or bankwords.resemble(each.called, row["counterparty"])
        ]
        return those[-1] if len({row["counterparty_id"] for row in those}) == 1 else None

    def _answers(self, called: str, cents: int) -> list[Row]:
        """The lançamentos that people said the movimentos with these words are, the latest first."""
        return self._db.rows(
            "SELECT t.*, p.name AS counterparty, c.name AS category FROM movimentos m"
            " JOIN conciliacoes l ON l.movimento_id = COALESCE(m.same_as, m.id) AND l.said_by = 'person'"
            " JOIN transactions t ON t.id = l.transaction_id AND t.status = 'confirmed'"
            " JOIN counterparties p ON p.id = t.counterparty_id"
            " LEFT JOIN categories c ON c.id = t.category_id"
            " WHERE m.called = ?1 AND (m.cents < 0) = ?2 ORDER BY m.occurred_on DESC, m.id DESC",
            called,
            cents < 0,
        )

    def _as_before(self, each: Seen) -> New | None:
        """Money that people said only changed place, and the bank writes the same again: it did the same."""
        rows = self._answers(each.called, each.cents) if each.called else []
        if not rows or (bankwords.apart(each.text, self._holders()) is None and not self._transfers.perhaps(each)):  # fmt: skip
            return None
        went = {(row["kind"], row["counterparty_id"], row["category_id"], row["cartao_id"], _other(row, each.cents)) for row in rows}  # fmt: skip
        last = rows[0]
        other = _other(last, each.cents)
        gone = (other is not None and other not in self._store.live_contas()) or (
            last["cartao_id"] is not None and last["cartao_id"] not in self._store.live_cartoes()
        )
        if len(went) > 1 or gone or other == each.conta:
            return None
        return New(last["kind"], last["counterparty"], last["category"], last["method"], last["description"], last["cartao_id"], other)  # fmt: skip

    def _holders(self) -> list[str]:
        return [row["name"] for row in self._db.rows("SELECT DISTINCT name FROM conta_holders")]

    def _always(self, counterparty: int, cents: int, called: str = "") -> dict[str, Any] | None:
        """The kind and the categoria that all of this contraparte had, going the same way; None when it had several. What people
        answered of the words `called` counts before the rest of it."""
        said = (
            {(row["kind"], row["category"]) for row in self._answers(called, cents)}
            if called
            else set()
        )
        if len(said) == 1:
            [(kind, category)] = said
            return None if kind == "transfer" else {"kind": kind, "category": category}
        rows = self._db.rows(
            "SELECT DISTINCT t.kind, c.name AS category FROM transactions t"
            " LEFT JOIN categories c ON c.id = t.category_id"
            " WHERE t.status = 'confirmed' AND t.counterparty_id = ?1"
            " AND (t.kind = 'transfer' OR (t.kind = 'expense') = ?2)",
            counterparty,
            cents < 0,
        )
        if len(rows) != 1 or rows[0]["kind"] == "transfer":
            return None
        if rows[0]["category"] is None and rows[0]["kind"] in FILED:
            return None
        return dict(rows[0])

    def _add(self, number: int, each: Seen, new: New, said_by: SaidBy) -> None:
        """Nobody told it. Its amount and its day are the bank's. It may be a previsto that waits, which it confirms, or that somebody
        confirmed, whose lançamento it puts right."""
        store, day = self._store, self._parcelas.day(each)
        expected = confirming.match(
            store,
            kind=new.kind,
            cents=abs(each.cents),
            counterparty=new.counterparty,
            category=new.category,
            description=new.description,
            day=day,
        )
        party = normalize(new.counterparty)
        had = [
            one.transaction_id
            for one in confirming.confirmed(
                store,
                kind=new.kind,
                cents=abs(each.cents),
                day=day,
                is_party=lambda name: normalize(name) == party,
            )  # fmt: skip
            if one.transaction_id not in each.isnt and not self._is_settled(one.transaction_id)
        ]
        if len(had) == 1 and not expected.surely:
            told = self._one_of(_entered(each), had[0])
            if told is not None and can_be_of(_entered(each), told):
                self._link(number, _entered(each), told, said_by)
                return
        if had:
            self._wait(each, Doubt("which", tuple(had), new.counterparty))
            return
        if (surely := expected.surely) is not None:
            # What it is called is what the casa calls it: only the bank told it.
            new = replace(new, category=surely.category, description=surely.name, counterparty=surely.counterparty)  # fmt: skip
            confirming.settle(store, surely, self._record(number, each, new, said_by, alone=True), None)  # fmt: skip
            return
        if expected.perhaps:
            self._wait(each, Doubt("expected", counterparty=new.counterparty))
            return
        # Confirmed with a tap on another day, a previsto is a lançamento that no days would bring here.
        there = [one for one in expected.recorded if not self._is_settled(one)]
        if there:
            self._wait(each, Doubt("which", tuple(there), new.counterparty))
            return
        self._record(number, each, new, said_by)

    def _record(
        self,
        number: int,
        each: Seen | Waiting,
        new: New,
        said_by: SaidBy,
        person: int | None = None,
        *,
        alone: bool = False,
    ) -> int:
        """-> the lançamento that this movimento becomes. `person`: who said what it is. It is of whoever has the conta, and of
        them when several do. A parcela brings those after it, unless it is `alone`: a fixo tells the next ones."""
        store = self._store
        movimento = each.movimento if isinstance(each, Waiting) else each.id
        cartao = cartao_of(each.conta)
        owners = self._db.rows(
            "SELECT user_id FROM conta_owners WHERE conta_id ="
            " COALESCE((SELECT conta_id FROM cartoes WHERE id = ?2), ?1)",
            each.conta,
            cartao,
        )
        of = owners[0]["user_id"] if len(owners) == 1 else person
        method = new.method
        if cartao is not None and new.kind != "transfer":
            method = "credit_card"
            of = self._user_of(cartao, each.digits) or self._holder(cartao) or of
        category = store.find_category(new.category) if new.category else None
        entered = _entered(each)
        divided = entered.in_parcelas and new.kind == "expense" and not alone
        # "Loja Azul 03/10" would be the name of the fourth one too.
        called = cardwords.without_parcela if divided else str
        entry = store.add(
            kind=new.kind,
            amount=_reais(each.cents),
            currency="BRL",
            occurred_on=self._parcelas.day(each),
            plan=self._parcelas.plan(self._parcelas.line(entered)) if divided else None,
            apart=True,
            description=called(new.description),
            counterparty=called(new.counterparty),
            method=method,
            user_id=of,
            category_id=category["id"] if category else None,
            created_by=person,
            refund_of=new.refund_of,
            **self._sides_of(each, new),
            conferencia=number,
        )
        if isinstance(each, Waiting):
            store.settle_pending(each.id, "recorded", person, None, entry["id"])
        self._keep(movimento, entry["id"], said_by, self._last_change(entry["id"]))
        return entry["id"]

    def _holder(self, cartao: int) -> int | None:
        """Whose cartão it is, when its cards say so."""
        rows = self._db.rows(
            "SELECT DISTINCT user_id FROM cartao_digits WHERE cartao_id = ?1 AND use = 'holder' AND user_id IS NOT NULL",
            cartao,
        )
        return rows[0]["user_id"] if len(rows) == 1 else None

    @staticmethod
    def _sides_of(each: Seen | Waiting, new: New) -> dict[str, int | None]:
        if (cartao := cartao_of(each.conta)) is not None:
            return {
                "cartao_id": cartao
            }  # what paid it left the conta that pays it, as far as is known
        if new.kind != "transfer":
            return {"conta_id": each.conta}
        left, reached = (new.other, each.conta) if each.cents > 0 else (each.conta, new.other)
        return {"conta_id": left, "to_conta_id": reached, "cartao_id": new.cartao}

    def _is_settled(self, entry: int) -> bool:
        return bool(
            self._db.value(
                "SELECT 1 FROM conciliacoes c JOIN movimentos m ON m.id = c.movimento_id JOIN extratos e ON e.id = m.extrato_id"
                f" WHERE c.transaction_id = ?1 AND NOT {faturas.LEFT}",
                entry,
            )
        )

    def _wait(self, each: Seen, doubt: Doubt, waits_for: int | None = None) -> None:
        ask(self._db, each, doubt, waits_for=waits_for)

    # --- 5. what the model says ---

    async def _part(self) -> Part | None:
        """The next movimentos that nobody could settle; None when there are none."""
        row = self._db.row("SELECT id FROM conferencias WHERE step = 'comparing'")
        if row is None:
            return None
        left = [
            each
            for each in movimentos(self._db, row["id"])
            if each.came == "waits" and each.doubt is None
        ]
        if not left:
            return None
        # An estorno on a fatura gives back one of the purchases, which come first.
        left = [each for each in left if self._parcelas.leader(each, left) is None]
        bought = [each for each in left if each.conta > 0 or each.cents < 0]
        left = (bought or left)[:AT_A_TIME]
        items = self._items(left)
        names = [each.text for each in left] + [
            one.counterparty for item in items for one in item.candidates
        ]
        known = await self._what_is_known(" ".join(names))
        days = [each.day for each in left]
        expected = previstos.waiting(self._db, max(days) + confirming.AHEAD, min(days) - confirming.AHEAD)  # fmt: skip
        parties = tuple(dict.fromkeys((one.counterparty, one.name) for one in expected))
        return Part(items=tuple(items), known=replace(known, expected=parties))

    async def _what_is_known(self, words: str) -> Known:
        store = self._store
        return Known(
            bank={row["id"]: row["bank"] for row in self._db.rows("SELECT id, bank FROM contas")}
            | {
                -row["id"]: row["bank"]
                for row in self._db.rows(
                    "SELECT k.id, COALESCE(c.bank, k.name) AS bank FROM cartoes k LEFT JOIN contas c ON c.id = k.conta_id"
                )
            },
            categories=await store.list_categories(),
            people=[person.name for person in await store.people()],
            habits=await store.counterparty_habits(words),
            notes=[one["text"] for one in await store.list_notes()],
        )

    def _items(self, left: Sequence[Seen]) -> list[Item]:
        free = self._free([_entered(each) for each in left], elsewhere=True)
        seen = self._store.revisions({told.id for told, _ in free})
        return [self._item(_entered(each), each.text, free, seen) for each in left]

    def _item(
        self,
        entered: Entered,
        text: str,
        free: Sequence[tuple[Told, Row]],
        seen: Mapping[int, int | None],
    ) -> Item:
        """With the lançamentos of about its day that went the same way and are at all like it. Of a parcela they are purchases."""
        if entered.in_parcelas:
            return Item(entered, text, self._parcelas.candidates(entered))

        # A transferência that this same conta has on its extrato has its other side elsewhere: a tarifa of the day may have the same amount.
        here = self._on_the_extrato_of(entered.conta, [told.id for told, _ in free])

        def is_covered(told: Told) -> bool:
            return self._is_covered(entered.conta, told.day)

        def mistaken(told: Told) -> bool:
            # Of a day that no extrato of the conta has it is another purchase of the same place, unless only one of the two was told wrong.
            return told.cents == entered.cents or could_be_slow(entered, told.day)

        return Item(
            entered,
            text,
            tuple(
                Candidate(
                    told=told,
                    kind=row["kind"],
                    counterparty=row["counterparty"],
                    description=row["description"],
                    category=row["category"],
                    method=row["method"],
                    person=row["person"],
                    revision=seen.get(told.id),
                    fits=can_be_of(entered, told)
                    and (fits_exactly(entered, told) or is_covered(told)),
                )
                for told, row in free
                if told.id not in entered.isnt
                and told.id not in here
                and not (entered.conta < 0 and row["kind"] == "income")
                and around(entered, told.day)
                and (like if can_be_of(entered, told) else near)(entered.cents, told.cents)
                and (mistaken(told) or is_covered(told))
            ),
        )

    def _on_the_extrato_of(self, conta: int, entries: Sequence[int]) -> set[int]:
        """Which of these lançamentos are a movimento of this conta, or of this cartão, already."""
        return {
            row["transaction_id"]
            for row in self._db.rows(
                "SELECT DISTINCT c.transaction_id FROM conciliacoes c JOIN movimentos m ON m.id = c.movimento_id JOIN extratos e ON e.id = m.extrato_id"
                f" WHERE COALESCE(e.conta_id, -e.cartao_id) = ?1 AND c.transaction_id IN (SELECT value FROM json_each(?2)) AND NOT {faturas.LEFT}",
                conta,
                json.dumps(list(entries)),
            )
        }

    def _is_covered(self, conta: int, day: date) -> bool:
        """Is there an extrato of the conta with that day, or a fatura of the cartão? Then a purchase of that day is on it, and what is left over was told wrong."""
        if (cartao := cartao_of(conta)) is not None:
            return faturas.covers(Cartoes(self._store).ever(cartao), day)
        return bool(
            self._db.value(
                "SELECT 1 FROM extratos e JOIN conferencias f ON f.id = e.conferencia_id WHERE e.conta_id = ?1"
                " AND NOT e.held AND f.undone_at IS NULL AND ?2 BETWEEN e.first_day AND e.last_day LIMIT 1",
                conta,
                day,
            )
        )

    def _apply(self, part: Part, answers: Mapping[int, Answer]) -> None:
        """Do what the model said, in one transaction, as far as nothing it did not see came up while it thought."""
        with self._db.transaction():
            while self._compare_some(waits_for_model=True):
                pass
            row = self._db.row("SELECT id, message_id FROM conferencias WHERE step = 'comparing'")
            if row is None:
                return  # it was ended, or nothing waits any more
            asked = {item.entered.id: item for item in part.items}
            left = {
                each.id: each
                for each in movimentos(self._db, row["id"])
                if each.id in asked and each.came == "waits" and each.doubt is None
            }
            now = {item.entered.id: item for item in self._items(list(left.values()))}
            done = 0
            for number, answer in answers.items():
                if number not in left:
                    continue
                shown = {(one.told, one.revision) for one in asked[number].candidates}
                there = {(one.told, one.revision) for one in now[number].candidates}
                if not there <= shown:
                    continue
                if isinstance(answer, Is):
                    its = next((one for one in now[number].candidates if one.told == answer.told), None)  # fmt: skip
                    if its is None:
                        continue
                    if its.asks:
                        self._wait(left[number], Doubt("which", (its.told.id,)))
                    else:
                        self._link(row["id"], _entered(left[number]), answer.told, "model")
                elif isinstance(answer, New):
                    self._add(row["id"], left[number], answer, "model")
                else:
                    self._wait(left[number], answer)
                done += 1
            if done:
                self._store.items_changed([row["message_id"]])

    # --- what people do with what the extratos do not have (absent.py) ----------------------------------------

    async def answer_absent(
        self,
        number: int,
        what: Literal["keep", "exclude", "move"],
        entries: Sequence[int],
        person: int,
        *,
        to: int | None = None,
        exclude: Exclude | None = None,
    ) -> AboutAbsent:
        """Keep these lançamentos, or exclude or move the only one: `to` another conta, or a cartão below zero. `exclude`: as in `answer`. Of several, those that are not
        listed any more are passed over. Raises Gone, Settled when somebody said something else of it before, and NotOffered when it is not listed, or
        not to go there."""
        async with self._store.recording:
            with self._db.transaction():
                self._look_again(number)
                listed = {one.entry: one for one in absent(self._db, number) if one.said is None}
                those = [entry for entry in dict.fromkeys(entries) if entry in listed]
                said = SAID[what]
                if not those:
                    before = [self._absent.first_said(number, entry) for entry in entries]
                    first = next((one for one in before if one is not None), None)
                    if first == (said, person) and what != "move":
                        return AboutAbsent(number, tuple(entries))  # sent twice
                    if first is not None and first[1] != person:
                        raise Settled(first[1])
                    raise NotOffered
                if what != "keep" and len(entries) != 1:
                    raise NotOffered
                there: Literal["found", "absent"] | None = None
                for entry in those:
                    if what == "exclude":
                        if exclude is None:
                            raise NotOffered
                        exclude([entry], None, number)
                    self._absent.answered(number, entry, said, person)
                    if what == "move":
                        if to is None or to not in may_move(self._store, entry, listed[entry].contas):  # fmt: skip
                            raise NotOffered
                        self._move(number, entry, listed[entry].contas, to, person)
                        self._in_place_of_added(number, entry, to, exclude)
                self._after(number)
                if what == "move":
                    [entry] = those
                    if self._is_settled(entry):
                        there = "found"
                    elif self._absent.again(number, entry):
                        there = "absent"
                        self._after(number)
                return AboutAbsent(number, tuple(those), there)

    def _move(self, number: int, entry: int, contas: Sequence[int], to: int, person: int) -> None:
        row = self._db.row(
            "SELECT kind, method, to_conta_id FROM transactions WHERE id = ?1", entry
        )
        assert row is not None  # noqa: S101 - it is listed
        changes: dict[str, Any]
        if (cartao := cartao_of(to)) is not None:
            changes = {"cartao_id": cartao, "method": "credit_card"}
        elif row["kind"] == "transfer":
            # The side that its extrato does not have.
            side = "to_conta_id" if contas[0] == row["to_conta_id"] else "conta_id"
            changes = {side: to}
        else:
            changes = {"conta_id": to}
            if row["method"] == "credit_card":  # how it was paid from there nobody said
                changes |= {"method": "unknown", "cartao_id": None}
        self._store.correct(entry, changes, by=person, conferencia=number)

    def _in_place_of_added(self, number: int, entry: int, to: int, exclude: Exclude | None) -> None:
        """What was moved may be on the extrato of that conta, where nobody had told it, and so another one was added for it. That one goes, and the one that people told stays
        with what they wrote. Only when there is no doubt which: otherwise it is listed again, and people see both."""
        ours = [each for each in movimentos(self._db, number) if each.came == "added" and each.conta == to and not each.adds_up and each.parcela is None]  # fmt: skip
        told = self._one_of(_entered(ours[0]), entry) if ours else None
        if told is None or exclude is None:
            return
        added = {
            row["id"]: row
            for row in self._db.rows(
                "SELECT t.* FROM transactions t WHERE t.id IN (SELECT value FROM json_each(?1))"
                " AND EXISTS (SELECT 1 FROM entry_changes h WHERE h.transaction_id = t.id AND h.done = 'registrado' AND h.conferencia_id = ?2)"
                # What somebody made of it since is theirs, and a previsto that it came to has it.
                " AND NOT EXISTS (SELECT 1 FROM entry_changes h WHERE h.transaction_id = t.id AND h.conferencia_id IS NULL)"
                " AND (SELECT count(*) FROM conciliacoes c WHERE c.transaction_id = t.id AND c.by_twin IS NULL) = 1",
                [each.entry for each in ours],
                number,
            )
        }
        kind = self._db.value("SELECT kind FROM transactions WHERE id = ?1", entry)
        ours = [
            each
            for each in ours
            if each.entry in added
            and added[each.entry]["kind"] == kind
            and not previstos.of_transactions(self._db, [each.entry])
        ]
        found = [each for each in ours if fits_exactly(_entered(each), told)]
        same = [each for each in found if added[each.entry]["counterparty_id"] == told.party]
        if not found:
            same = [
                each
                for each in ours
                if added[each.entry]["counterparty_id"] == told.party
                and near(each.cents, told.cents)
                and around(_entered(each), told.day)
            ]
        found = same or found
        if not found or len({(each.cents, each.called) for each in found}) > 1:
            return
        its = min(found, key=lambda each: (abs(each.day - told.day), each.id))
        gone = its.entry
        assert gone is not None  # noqa: S101 - it was added
        exclude([gone], entry, number)
        for row in self._db.rows("SELECT id FROM transactions WHERE refund_of = ?1 AND status = 'confirmed'", gone):  # fmt: skip
            self._store.correct(row["id"], {"refund_of": entry}, conferencia=number)
        self._db.run("UPDATE pending_entries SET transaction_id = ?2 WHERE transaction_id = ?1", gone, entry)  # fmt: skip
        self._link(number, _entered(its), told, "person", self._db.value("SELECT said_by FROM absent WHERE conferencia_id = ?1 AND transaction_id = ?2", number, entry))  # fmt: skip
        self._db.run("UPDATE conciliacoes SET transaction_id = ?2 WHERE transaction_id = ?1", gone, entry)  # fmt: skip

    # --- what people do with a doubt ----------------------------------------------------------------------

    async def answer(
        self, number: int, code: str, person: int, *, alone: bool = False, exclude: Exclude | None = None
    ) -> Answered:  # fmt: skip
        """A tap on an answer (questions.Option.code) to the question that this doubt belongs to, or about it `alone`. It counts for all that the
        question has by now. `exclude`: how that person excludes a lançamento, which is nothing that nheww can do. Raises Gone when that doubt is none any more, Settled when somebody answered it before, and NotOffered."""
        async with self._store.recording:
            with self._db.transaction():
                first = self._still_open(number)
                question = Asking(self._store).with_doubt(first, alone=alone)
                if (option := question.option(code)) is None:
                    raise NotOffered
                what: New | Told | str = option.gives or option.code
                if option.entry is not None:
                    what = self._told_as(first, option.entry)
                return self._do(
                    first.conferencia, [(one, what) for one in question.doubts], person, exclude
                )

    async def asks(self, number: int, words: str, *, alone: bool = False) -> Asks:
        """The question that this doubt belongs to, for answering.py. Raises Gone and Settled."""
        first = waiting(self._db, number)
        if first.status != "open":
            raise Settled(first.by, first.status == "discarded")
        question = Asking(self._store).with_doubt(first, alone=alone)
        may_be = {option.entry for option in question.options} - {None}
        around = self._free([_entered(first)], elsewhere=True)
        return Asks(
            said=question.said,
            options=[option.label for option in question.options],
            movimentos=[
                Asked(
                    one.movimento,
                    one.day,
                    one.cents,
                    one.text,
                    party_of(one),
                    one.method,
                    one.conta,
                )
                for one in question.doubts
            ],
            entries=[
                Entry(told, row["counterparty"], row["description"])
                for told, row in around
                if told.id in may_be and told.cents * first.cents > 0
            ],
            known=await self._what_is_known(f"{first.text} {words}"),
            contas=self._store.live_contas(),
            cartoes={one.id: one.name for one in Cartoes(self._store).all()},
            by_tap=question.by_tap,
            today=self._db.today(),
        )

    async def answer_in_words(
        self,
        number: int,
        said: Sequence[Said],
        person: int,
        *,
        shown: Collection[int],
        alone: bool = False,
        then: Callable[[Answered], Awaitable[None]] | None = None,
    ) -> Answered:
        """What somebody wrote of that question, as answering.py understood it. `shown`: the movimentos that it had then. What came up
        for it since is the same, when one thing was said of all of them. `then`: what else is written in the same transaction,
        which may wait for nothing but the database. Raises as `answer`."""
        async with self._store.recording:
            with self._db.transaction():
                first = self._still_open(number)
                question = Asking(self._store).with_doubt(first, alone=alone)
                each: list[tuple[Waiting, New | Told | str]] = []
                for one_open in question.doubts:
                    of_it = [one.what for one in said if one_open.movimento in one.movimentos]
                    if one_open.movimento not in shown and len(said) == 1:
                        of_it = [said[0].what] if said[0].movimentos >= set(shown) else []
                    each += [(one_open, what) for what in of_it[:1]]
                if any(isinstance(what, Told) and what.id in one.isnt for one, what in each):
                    raise NotOffered
                done = self._do(first.conferencia, each, person)
                if then is not None:
                    await then(done)
                return done

    def _still_open(self, number: int) -> Waiting:
        """After looking at what was told until now: it may be there."""
        before = waiting(self._db, number)
        self._look_again(before.conferencia)
        now = waiting(self._db, number)
        if now.status != "open":
            raise Settled(now.by, now.status == "discarded")
        return now

    def _look_again(self, number: int) -> None:
        if self._db.value("SELECT step = 'asking' FROM conferencias WHERE id = ?1", number):
            while self._compare_some():
                pass

    def _told_as(self, one_open: Waiting, entry: int) -> Told:
        """A lançamento as something that this movimento may be. Raises NotOffered when it is taken, or not there any more."""
        found = self._one_of(_entered(one_open), entry)
        if found is None:
            raise NotOffered
        return found

    def _one_of(self, movimento: Entered, entry: int) -> Told | None:
        """A lançamento, however far its day is, as this movimento would be it. None: it is another one already, or gone."""
        day = self._db.value("SELECT occurred_on FROM transactions WHERE id = ?1", entry)
        if day is None:
            return None
        if movimento.in_parcelas:
            return next((one.told for one in self._parcelas.candidates(movimento) if one.told.id == entry), None)  # fmt: skip
        there = self._free([replace(movimento, day=day)], elsewhere=True)
        ways = [told for told, _ in there if told.id == entry]
        return next((told for told in ways if told.cents * movimento.cents > 0), next(iter(ways), None))  # fmt: skip

    def _do(
        self,
        number: int,
        each: Sequence[tuple[Waiting, New | Told | str]],
        person: int,
        exclude: Exclude | None = None,
    ) -> Answered:
        recorded, left, still = [], 0, 0
        together = _of_a_purchase(exclude)
        # The first parcela of a purchase brings the others.
        for doubt, what in sorted(each, key=lambda one: one[0].parcela or (0, 0)):
            made: int | None = None
            if doubt.why == "not_come":
                if what == LEAVE:
                    raise NotOffered
                try:
                    said = self._parcelas.did_not_come(number, doubt, str(what), person, together)
                except NeedsTap as exc:
                    raise NotOffered from exc
                self._after(number)
                return Answered(number, open=int(said is None), said=said or "")
            if what == LEAVE:
                left += self._leave(number, doubt, person)
                continue
            if isinstance(what, Told):
                made = self._is(number, doubt, what, person, exclude)
            elif doubt.why == "ahead" and isinstance(what, str) and what != OTHER:
                made = self._pay_ahead(number, doubt, int(what.removeprefix("ahead:")), person, exclude)  # fmt: skip
            elif isinstance(what, New) and (of_it := self._found_since(doubt)) is not None:
                made = self._is(number, doubt, of_it, person)
            elif doubt.why == "twice" and what in (SAME, OTHER):
                made = self._told_twice(number, doubt, what == SAME, person, exclude)
            elif what == OTHER:
                made = self._something_else(number, doubt, person)
            else:
                assert isinstance(what, New)  # noqa: S101 - there is nothing else
                made = self._as_said(number, doubt, what, person)
            if made is None:
                still += 1
            else:
                recorded.append(made)
        self._after(number)
        return Answered(number, tuple(recorded), left, still)

    def _is(
        self, number: int, doubt: Waiting, told: Told, person: int, exclude: Exclude | None = None
    ) -> int:
        self._store.settle_pending(doubt.id, "recorded", person, None, told.id)
        made = self._link(number, _entered(doubt), told, "person", person, exclude)
        if made != told.id:  # another parcela of that purchase
            self._db.run("UPDATE pending_entries SET transaction_id = ?2 WHERE id = ?1", doubt.id, made)  # fmt: skip
        return made

    def _leave(self, number: int, doubt: Waiting, person: int) -> int:
        """No lançamento is to be made, and none of the later parcelas of the same purchase either."""
        those = [doubt.id]
        if doubt.parcela is not None:
            those += [
                each.id
                for each in all_waiting(self._db, number)
                if each.draft.get("waits_for") == doubt.movimento
            ]
        for each in those:
            self._store.settle_pending(each, "discarded", person)
        return 1

    def _found_since(self, doubt: Waiting) -> Told | None:
        """The purchase that an answer to another parcela just recorded."""
        entered = _entered(doubt)
        if not entered.in_parcelas:
            return None
        found = self._parcelas.sure([entered])
        return self._one_of(entered, found[0][1].entry) if found else None

    def _pay_ahead(
        self, number: int, doubt: Waiting, entry: int, person: int, exclude: Exclude | None
    ) -> int:
        cartao = cartao_of(doubt.conta)
        changes = {"cartao_id": cartao, "method": "credit_card"}
        try:
            made = self._parcelas.pay_ahead(number, doubt, entry, changes, person, _of_a_purchase(exclude))  # fmt: skip
        except NeedsTap as exc:
            raise NotOffered from exc
        if made is None:
            raise NotOffered
        self._store.settle_pending(doubt.id, "recorded", person, None, made)
        self._keep(doubt.movimento, made, "person", self._last_change(made))
        return made

    def _told_twice(
        self, number: int, doubt: Waiting, same: bool, person: int, exclude: Exclude | None
    ) -> int | None:
        """Two lançamentos that may be one transferência. They are: the second goes. They are not: this movimento is the second, if that went
        the same way, and otherwise only not that one."""
        first, second = doubt.may_be
        if same:
            if exclude is None:
                raise NotOffered
            exclude([second], first, number)
        elif "to_or_from" in doubt.draft:
            self._transfers.refuse(doubt.movimento, second, self.left(number))
        elif (told := self._one_of(_entered(doubt), second)) and told.cents == doubt.cents:
            self._transfers.refuse(doubt.movimento, second, self.left(number))
            self._store.settle_pending(doubt.id, "recorded", person, None, second)
            self._link(number, _entered(doubt), told, "person", person)
            return second
        else:
            self._transfers.refuse(doubt.movimento, second, self.left(number))
        if (other := doubt.draft.get("to_or_from")) is not None:  # they had said which conta it was
            again = waiting(self._db, doubt.id)
            new = New(
                "transfer", doubt.counterparty or "", None, doubt.method, "", other=other or None
            )
            return self._transfers.said(number, again, new, person)
        left = self.left(number)
        self._store.settle_pending(doubt.id, "recorded", person, None, first)
        self._transfers.settle_now(number, left)
        entry = self._db.value("SELECT transaction_id FROM conciliacoes WHERE movimento_id = ?1", doubt.movimento)  # fmt: skip
        return entry or first

    def left(self, number: int) -> list[Seen]:
        """What an answer may still settle here. What a later conferência asks about is settled there, and comes from there (`_seen_before`)."""
        return [each for each in movimentos(self._db, number) if each.came == "waits" and not each.asked_there]  # fmt: skip

    def _something_else(self, number: int, doubt: Waiting, person: int) -> int | None:
        """It is none of what was offered. With what is known of it that may be all; otherwise it is asked what it was."""
        draft = dict(doubt.draft)
        isnt = doubt.isnt | set(doubt.may_be)
        if doubt.why == "expected":
            draft["not_expected"] = True
        if doubt.why == "ours":
            draft["not_ours"] = True
        if doubt.why in MOVES or doubt.why == "yield":
            draft["kind"] = (
                "expense" if doubt.cents < 0 else "refund" if doubt.conta < 0 else "income"
            )
        now = replace(doubt, why="what_for", may_be=(), isnt=frozenset(isnt), draft=draft)
        self._ask_instead(now)
        if doubt.why not in PLAIN and (known := self._complete(now)) is not None:
            return self._as_said(number, now, known, person)
        return None

    def _complete(self, doubt: Waiting) -> New | None:
        """The lançamento that is known already: somebody had said what it was before the last question, or it is always the same."""
        draft, party = doubt.draft, doubt.counterparty
        if party is None:
            return None
        if draft.get("description"):
            return New(draft["kind"], party, draft.get("category"), doubt.method, draft["description"])  # fmt: skip
        last = self._db.row(
            "SELECT t.counterparty_id, t.description FROM transactions t JOIN counterparties p"
            " ON p.id = t.counterparty_id WHERE p.slug = ?1 AND t.status = 'confirmed'"
            " ORDER BY t.occurred_on DESC, t.id DESC LIMIT 1",
            normalize(party),
        )
        always = self._always(last["counterparty_id"], doubt.cents) if last else None
        if last is None or always is None:
            return None
        return New(**always, counterparty=party, method=doubt.method, description=last["description"])  # fmt: skip

    def _ask_instead(self, now: Waiting) -> None:
        self._db.run(
            "UPDATE pending_entries SET why = ?2, may_be = ?3, not_these = ?4, draft = ?5 WHERE id = ?1",
            now.id,
            now.why,
            list(now.may_be),
            sorted(now.isnt),
            {name: value for name, value in now.draft.items() if value is not None},
        )

    def _as_said(self, number: int, doubt: Waiting, new: New, person: int) -> int | None:
        """The new lançamento that a person says it is. None: there is one it may be, or a previsto, and they are asked about that, once,
        with what they said kept for the answer "É outro"."""
        draft = doubt.draft | {"kind": new.kind, "counterparty": new.counterparty, "category": new.category, "description": new.description, "method": new.method}  # fmt: skip
        entered = _entered(doubt)
        said = replace(doubt, draft=draft)
        surely = None
        if new.kind == "transfer":
            made = self._transfers.said(number, doubt, new, person)
            if made is not None:
                return made or None
        if new.kind != "transfer":
            free = self._free([entered], elsewhere=True)
            item = self._item(entered, doubt.text, free, {})
            may_be = [one.told.id for one in suspects(item, new.counterparty, set())]
            expected = confirming.match(
                self._store,
                kind=new.kind,
                cents=abs(doubt.cents),
                counterparty=new.counterparty,
                category=new.category,
                description=new.description,
                day=self._parcelas.day(doubt),
            )
            may_be += [
                one
                for one in expected.recorded
                if one not in may_be and one not in doubt.isnt and not self._is_settled(one)
            ]
            if may_be:
                self._ask_instead(replace(said, why="which", may_be=tuple(may_be)))
                return None
            surely = None if doubt.draft.get("not_expected") else expected.surely
            if doubt.why == "expected" and not doubt.draft.get("not_expected"):
                # They said which one it is, or something else of it.
                named = [one for one in expected.perhaps if one.name == new.description]
                surely = surely or next(iter(named), None)
            elif expected.perhaps and not doubt.draft.get("not_expected"):
                self._ask_instead(replace(said, why="expected"))
                return None
        entry = self._record(number, doubt, new, "person", person, alone=surely is not None)
        if surely is not None:
            confirming.settle(self._store, surely, entry, person)
        return entry

    def complete(self, number: int, entry: int, person: int, *, alike: bool = False) -> None:
        """A person said what it is with the form, and that lançamento was recorded, in the transaction this is in. `alike`: the others of its
        question were the same. Raises Settled."""
        doubt = waiting(self._db, number)
        if doubt.status != "open":
            raise Settled(doubt.by)
        others = Asking(self._store).with_doubt(doubt).doubts if alike else ()
        self._store.settle_pending(number, "recorded", person, None, entry)
        self._keep(doubt.movimento, entry, "person", self._last_change(entry))
        row = self._db.row(
            "SELECT t.*, p.name AS counterparty, c.name AS category FROM transactions t"
            " JOIN counterparties p ON p.id = t.counterparty_id"
            " LEFT JOIN categories c ON c.id = t.category_id WHERE t.id = ?1",
            entry,
        )
        new = New(row["kind"], row["counterparty"], row["category"], row["method"], row["description"], row["cartao_id"], _other(row, doubt.cents))  # fmt: skip
        self._do(doubt.conferencia, [(one, new) for one in others if one.id != number], person)

    def _after(self, number: int) -> None:
        self._kept.touched(number)
        while self._seen_before(number):
            pass
        self._look_again(number)
        self._transfers.settle_now(number, self.left(number))  # also of one that is over
        self._store.items_changed([one(self._db, number).place])


def _other(row: Mapping[str, Any], cents: int) -> int | None:
    """The conta on the other side of a transferência."""
    if row["kind"] != "transfer":
        return None
    return row["conta_id"] if cents > 0 else row["to_conta_id"]


def ask(db: Database, each: Seen, doubt: Doubt, *, waits_for: int | None = None) -> None:
    """Of people. It is a pending lançamento, in no total. `waits_for`: a movimento whose question comes first, because its answer may
    settle this one as well (questions.grouped)."""
    came_in = "refund" if each.conta < 0 else "income"
    kind = None if doubt.why in MOVES else came_in if each.cents > 0 else "expense"
    draft = {
        "kind": kind,
        "amount": str(_reais(each.cents)),
        "currency": "BRL",
        "date": str(each.day),
        "counterparty": doubt.counterparty,
        "method": "credit_card" if each.conta < 0 else bankwords.method(each.text) or "unknown",
        "waits_for": waits_for,
    }
    db.run(
        "INSERT INTO pending_entries (movimento_id, why, may_be, draft, told_at) VALUES (?1, ?2, ?3, ?4, now())",
        each.id,
        doubt.why,
        list(doubt.may_be),
        {name: value for name, value in draft.items() if value is not None},
    )


def _yields(each: Seen, holders: Iterable[str]) -> Literal["yield", "tax"] | None:
    """Is it something that a balance yields, or what is taken from that?"""
    if each.cents < 0 and bankwords.taxed(each.text):
        return "tax"
    return "yield" if bankwords.apart(each.text, holders) == "yield" else None


# These are no gasto and no receita.
MOVES: tuple[Why, ...] = ("fatura", "cash", "ours", "twice")


def _unmatched(new: Iterable[Row], old: Iterable[Row]) -> tuple[list[Row], list[Row]]:
    """What is left of both without the pairs that came to the same already."""
    here, there = list(new), list(old)
    for each in [each for each in here if each["settled"]]:
        for twin in there:
            if twin["settled"] and all(
                twin[of] == each[of] for of in ("transaction_id", "saving_id")
            ):
                here.remove(each)
                there.remove(twin)
                break
    return here, there


def _reais(cents: int) -> Decimal:
    return Decimal(abs(cents)) / 100


def _entered(each: Seen | Waiting) -> Entered:
    number = each.movimento if isinstance(each, Waiting) else each.id
    return Entered(number, each.day, each.cents, each.conta, each.called, each.isnt, each.month, each.parcela)  # fmt: skip


def _of_a_purchase(exclude: Exclude | None) -> inparcelas.Exclude | None:
    """Parcelas are excluded because of what happened to their purchase, and not for being another lançamento."""
    return None if exclude is None else lambda those, number: exclude(those, None, number)


@dataclass(frozen=True)
class _Every:
    """All that something may be of when nobody said which."""

    contas: frozenset[int]
    cartoes: frozenset[int]  # below zero


def _side(
    row: Mapping[str, Any], cents: int, contas: frozenset[int] | None, *, either_way: bool = False
) -> Told:
    rest = [row[name] for name in ("kind", "description", "category_id", "method", "user_id", "notes", "purchase_id", "attachment_id")]  # fmt: skip
    return Told(
        row["id"],
        row["occurred_on"],
        cents,
        contas,
        row["counterparty_id"],
        json.dumps(rest),
        either_way,
    )


def _sides(
    row: Mapping[str, Any],
    payers: set[int],
    receivers: Callable[[str], set[int]],
    every: _Every,
) -> list[Told]:
    """What a lançamento does to the contas, as a bank would enter it. A conta that a person said is the one. One that
    nheww filled in is a guess, and any other of the same person's may be right. Of a transferência only the sides that
    are known: with one, nobody can say that the other is this conta. `payers`: the contas of whoever paid or received;
    `receivers`: those of whoever a transferência went to.
    What was bought by credit card is on a fatura. The parcelas of a purchase are compared by their number (inparcelas.py), and not here. Of the payment of a
    fatura both sides are known, whoever told it."""
    facts = Facts(row["kind"], row["method"], None, None, row["cartao_id"])
    if row["method"] == "credit_card" and row["kind"] in FILED and row["parcelas"] == 1:
        its = frozenset({-row["cartao_id"]}) if row["cartao_id"] else every.cartoes
        return [_side(row, (-1 if row["kind"] == "expense" else 1) * row["amount_cents"], its)]
    if not facts.has_conta:
        return []

    def side(way: int, name: str, theirs: set[int], other: int | None) -> Told:
        # How it was paid may be all that nobody said.
        anywhere = row["method"] == "unknown" and row["kind"] in FILED and row["parcelas"] == 1
        contas = None if anywhere else every.contas
        if (conta := row[f"{name}_id"]) is not None:
            guess = theirs if row[f"{name}_filled"] else set()
            contas = frozenset(({conta} | guess) - {other})  # it does not go to where it came from
            if anywhere and row[f"{name}_filled"]:
                contas |= every.cartoes
        return _side(row, way * row["amount_cents"], contas)

    if not facts.moves:
        return [side(-1 if row["kind"] == "expense" else 1, "conta", payers, None)]
    left, reached = row["conta_id"], row["to_conta_id"]
    if row["cartao_id"] is not None or paying.told_so(row):
        cents = row["amount_cents"]
        paid_from = (
            frozenset({left}) if left is not None and not row["conta_filled"] else every.contas
        )
        its = frozenset({-row["cartao_id"]}) if row["cartao_id"] else every.cartoes
        return [
            _side(row, -cents, paid_from, either_way=True),
            _side(row, cents, its, either_way=True),
        ]
    sides = []
    if left is not None:
        sides.append(side(-1, "conta", payers, reached))
    if reached is not None:
        sides.append(side(1, "to_conta", receivers(row["counterparty"]), left))
    return sides
