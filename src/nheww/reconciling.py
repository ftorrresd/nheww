"""How a conferência compares an extrato with the ledger, so that what the bank has and what people told become one.

**What becomes of a movimento**, in this order:

1. an extrato of the same conta that came before had it: it is what that one was (`_seen_before`);
2. it is certainly a lançamento that people told (comparing.py), which only gets its conta;
3. the bank's words say that money only changed place, or that it is a yield (bankwords.apart): a doubt, until there are rules for each;
4. the bank's words were seen before, and the program knows who that is and what it is always for (`_known`): it puts the lançamento right, or adds it;
5. the model says (settling.py), a few at a time: this lançamento, a new one, or a doubt.

A doubt is a pending lançamento (`pending_entries`), in no total, until a person completes it (`complete`) or throws it away (`discard`).
People can also tell it, or correct what they had told: 2 comes again after every change of the ledger, for as long as something waits.

**It works apart from the messages.** `compare` takes a few movimentos at a time, each few in one transaction, and
gives way in between: people are answered meanwhile. Nothing is remembered outside the database, so after a stop it is
simply called again. Each time it looks at the ledger as it is then. That goes for the model as well: while it thinks people go on,
so what it said counts only for a movimento that has nothing new to be compared with (`_apply`). The others are asked anew.

**What it does to a lançamento**: it is the movimento from then on (`conciliacoes`), gets its conta and its amount, the day too unless the
bank may have been slow, and has the conferência in its history. What it was, its categoria and its notes stay. All of it goes through the
store, as a correction in the app does.

**What can be a movimento of a conta** is said here (`_told`): never what is on a credit card, was paid in cash or with
a vale, or is excluded. What only waits or is expected is no lançamento, and so is not even there.

**What people took out stays out**: an excluded lançamento, also once it was erased, and a doubt that was thrown away. The movimento is `out`,
and nothing is made of it again, whichever extrato has it.
"""

from __future__ import annotations

import asyncio
import json
from collections import defaultdict
from collections.abc import Awaitable, Callable, Iterable, Mapping, Sequence
from datetime import timedelta
from decimal import Decimal
from sqlite3 import Row
from typing import Any, Literal

from . import bankwords, confirming
from .comparing import (
    AROUND,
    Entered,
    Told,
    around,
    can_be_of,
    certain,
    equal,
    happened,
    like,
    near,
    the_one,
)
from .conferencias import Conferencias, Seen, Step, Why, movimentos, one, waiting
from .moved import Facts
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

AT_ONCE = 20  # movimentos in one transaction
SaidBy = Literal["program", "model", "person"]
# Asks the model about a part (settling.settle). -> what it said, by movimento. It may leave some out.
Think = Callable[[Part], Awaitable[Mapping[int, Answer]]]


class Settled(Exception):
    """That doubt does not wait any more."""


class Reconciling:
    def __init__(self, store: Store) -> None:
        self._store, self._db, self._kept = store, store.db, Conferencias(store)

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
            left = [each for each in there if each.entry is None]
            open_ones = [each for each in left if each.came == "waits" and each.doubt is None]
            done = self._seen_before(number)
            if not done:
                entered = [_entered(each) for each in left]
                told = self._told(entered)
                pairs = certain(entered, told)
                # After what is certain was done: it may leave these alone with each other.
                for movimento, one_told in (pairs or equal(entered, told))[:AT_ONCE]:
                    self._link(number, movimento, one_told, "program")
                    done += 1
                if not done and row["step"] == "comparing":
                    done = self._by_itself(number, open_ones, told)
            if done:
                self._store.items_changed([one(db, number).place])
                return True
            if open_ones and waits_for_model and row["step"] == "comparing":
                return False
            step: Step = "asking" if any(each.came == "waits" for each in left) else "finished"
            self._kept.go_on(number, step, {"comparing", "asking"} - {step})
            return False

    # --- 1. what an earlier extrato had ---

    def _seen_before(self, number: int) -> int:
        """Two extratos of a conta that cover the same day both list all of it, so a day has as many movimentos of one
        amount as the extrato that has the most of them. What one of the two came to, the other did as well, whichever was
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
                        self._keep(each["id"], twin["transaction_id"], twin["said_by"], None)
                    elif each["settled"] and open_there:
                        twin = open_there.pop(0)
                        self._keep(twin["id"], each["transaction_id"], each["said_by"], each["change_id"])  # fmt: skip
                        places.add(twin["message_id"])
                    elif open_there:
                        twin = open_there.pop(0)
                        if twin["status"] != "open" or each["status"] == "open":
                            continue
                        # People are asked here from now on.
                        self._db.run(
                            "UPDATE pending_entries SET movimento_id = ?2 WHERE movimento_id = ?1",
                            twin["id"],
                            each["id"],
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
        """The movimentos of this conferência, and of the ones before it by extrato, by conta, day and amount."""
        ours: dict[Any, list[Row]] = defaultdict(list)
        before: dict[Any, dict[int, list[Row]]] = defaultdict(lambda: defaultdict(list))
        for row in self._db.rows(
            "SELECT m.id, m.extrato_id, m.occurred_on, m.cents, e.conta_id, e.conferencia_id, f.message_id,"
            " c.transaction_id, COALESCE(c.said_by, 'person') AS said_by, c.change_id, p.status,"
            " (c.movimento_id IS NOT NULL OR COALESCE(p.status = 'discarded', 0)) AS settled FROM movimentos m"
            " JOIN extratos e ON e.id = m.extrato_id JOIN conferencias f ON f.id = e.conferencia_id"
            " LEFT JOIN conciliacoes c ON c.movimento_id = m.id"
            " LEFT JOIN pending_entries p ON p.movimento_id = m.id"
            " WHERE e.conferencia_id = ?1 OR (e.conferencia_id < ?1 AND EXISTS (SELECT 1 FROM extratos o"
            " WHERE o.conferencia_id = ?1 AND o.conta_id = e.conta_id"
            " AND m.occurred_on BETWEEN o.first_day AND o.last_day)) ORDER BY m.id",
            number,
        ):
            key = (row["conta_id"], row["occurred_on"], row["cents"])
            if row["conferencia_id"] == number:
                ours[key].append(row)
            else:
                before[key][row["extrato_id"]].append(row)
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

        # A transferência has a side in each of two contas. What was told may be days from its movimento.
        taken = {
            (row["transaction_id"], bool(row["out"]))
            for row in self._db.rows(
                "SELECT c.transaction_id, m.cents < 0 AS out FROM conciliacoes c"
                " JOIN movimentos m ON m.id = c.movimento_id"
                " JOIN transactions t ON t.id = c.transaction_id WHERE t.occurred_on BETWEEN ?1 AND ?2",
                earliest,
                latest,
            )
        }
        found = []
        for row in self._db.rows(
            "SELECT t.*, p.name AS counterparty, c.name AS category, u.name AS person FROM transactions t"
            " JOIN counterparties p ON p.id = t.counterparty_id"
            " LEFT JOIN categories c ON c.id = t.category_id LEFT JOIN users u ON u.id = t.user_id"
            " WHERE t.status = 'confirmed' AND t.currency = 'BRL'"
            " AND t.occurred_on BETWEEN ?1 AND ?2 ORDER BY t.id",
            earliest,
            latest,
        ):
            sides = _sides(row, owned[row["user_id"]], lambda name: owned[self._store.called(name)])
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

    def _link(self, number: int, movimento: Entered, told: Told, said_by: SaidBy) -> None:
        """This lançamento is this movimento: it is put right as a person would do it in the app."""
        row = self._db.row("SELECT * FROM transactions WHERE id = ?1", told.id)
        side = "to_conta" if row["kind"] == "transfer" and told.cents > 0 else "conta"
        # The bank says it: it is no guess of nheww's any more, that would follow whoever paid.
        changes: dict[str, Any] = {f"{side}_id": movimento.conta}
        if abs(movimento.cents) != row["amount_cents"]:
            changes["amount"] = _reais(movimento.cents)
        day = happened(movimento, row["occurred_on"])
        moves = day != row["occurred_on"]
        self._store.correct(
            told.id,
            changes,
            day=day if moves else None,
            time="none" if moves else None,  # the hour was of the other day
            conferencia=number,
        )
        self._keep(movimento.id, told.id, said_by, self._last_change(told.id))

    def _last_change(self, entry: int) -> int:
        return self._db.value("SELECT max(id) FROM entry_changes WHERE transaction_id = ?1", entry)

    def _keep(self, movimento: int, entry: int | None, said_by: SaidBy, change: int | None) -> None:
        self._db.run(
            "INSERT INTO conciliacoes (movimento_id, transaction_id, said_by, change_id) VALUES (?1, ?2, ?3, ?4)"
            # From one that was excluded meanwhile.
            " ON CONFLICT (movimento_id) DO UPDATE SET transaction_id = excluded.transaction_id,"
            " said_by = excluded.said_by, change_id = excluded.change_id",
            movimento,
            entry,
            said_by,
            change,
        )
        # Nobody has to be asked any more. What a person did with one stays.
        self._db.run(
            "DELETE FROM pending_entries WHERE movimento_id = ?1 AND status <> 'recorded'",
            movimento,
        )

    # --- 3 and 4. what the bank's words say ---

    def _by_itself(self, number: int, open_ones: Sequence[Seen], told: list[Told]) -> int:
        """-> how many were settled, or left to people."""
        holders = [row["name"] for row in self._db.rows("SELECT DISTINCT name FROM conta_holders")]
        done = 0
        for each in open_ones:
            if done == AT_ONCE:
                break
            entered = _entered(each)
            if (apart := bankwords.apart(each.text, holders)) is not None:
                self._wait(each, Doubt(apart))
                done += 1
                continue
            known = self._known(each)
            if known is None:
                continue
            item = self._item(each, self._free([entered], elsewhere=True), {})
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
                category = self._always(known["counterparty_id"], each.cents)
                if category is not None:
                    self._add(number, each, New(**category, counterparty=known["counterparty"], method=bankwords.method(each.text) or known["method"], description=known["description"]), "program")  # fmt: skip
                    done += 1
        return done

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
            " FROM movimentos m JOIN conciliacoes c ON c.movimento_id = m.id"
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

    def _always(self, counterparty: int, cents: int) -> dict[str, Any] | None:
        """The kind and the categoria that all of this contraparte had, going the same way; None when it had several."""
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
        """Nobody told it. Its amount and its day are the bank's."""
        store = self._store
        expected = confirming.match(
            store,
            kind=new.kind,
            cents=abs(each.cents),
            counterparty=new.counterparty,
            category=new.category,
            description=new.description,
            day=each.day,
        )
        if expected.surely or expected.perhaps:
            self._wait(each, Doubt("expected", counterparty=new.counterparty))
            return
        # Confirmed with a tap on another day, a previsto is a lançamento that no days would bring here.
        there = [one for one in expected.recorded if not self._is_settled(one)]
        if there:
            self._wait(each, Doubt("which", tuple(there), new.counterparty))
            return
        owners = self._db.rows("SELECT user_id FROM conta_owners WHERE conta_id = ?1", each.conta)
        category = store.find_category(new.category) if new.category else None
        entry = store.add(
            kind=new.kind,
            amount=_reais(each.cents),
            currency="BRL",
            occurred_on=each.day,
            description=new.description,
            counterparty=new.counterparty,
            method=new.method,
            user_id=owners[0]["user_id"] if len(owners) == 1 else None,
            category_id=category["id"] if category else None,
            conta_id=each.conta,
            conferencia=number,
        )
        self._keep(each.id, entry["id"], said_by, self._last_change(entry["id"]))

    def _is_settled(self, entry: int) -> bool:
        return bool(self._db.value("SELECT 1 FROM conciliacoes WHERE transaction_id = ?1", entry))

    def _wait(self, each: Seen, doubt: Doubt) -> None:
        """It is a pending lançamento, in no total."""
        kind = None if doubt.why in MOVES else "income" if each.cents > 0 else "expense"
        draft = {
            "kind": kind,
            "amount": str(_reais(each.cents)),
            "currency": "BRL",
            "date": str(each.day),
            "counterparty": doubt.counterparty,
            "method": bankwords.method(each.text) or "unknown",
        }
        self._db.run(
            "INSERT INTO pending_entries (movimento_id, why, may_be, draft, told_at) VALUES (?1, ?2, ?3, ?4, now())",
            each.id,
            doubt.why,
            list(doubt.may_be),
            {name: value for name, value in draft.items() if value is not None},
        )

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
        ][:AT_A_TIME]
        if not left:
            return None
        items = self._items(left)
        names = [each.text for each in left] + [
            one.counterparty for item in items for one in item.candidates
        ]
        store = self._store
        return Part(
            items=tuple(items),
            known=Known(
                bank={
                    row["id"]: row["bank"] for row in self._db.rows("SELECT id, bank FROM contas")
                },
                categories=await store.list_categories(),
                people=[person.name for person in await store.people()],
                habits=await store.counterparty_habits(" ".join(names)),
                notes=[one["text"] for one in await store.list_notes()],
            ),
        )

    def _items(self, left: Sequence[Seen]) -> list[Item]:
        free = self._free([_entered(each) for each in left], elsewhere=True)
        seen = self._store.revisions({told.id for told, _ in free})
        return [self._item(each, free, seen) for each in left]

    def _item(
        self, each: Seen, free: Sequence[tuple[Told, Row]], seen: Mapping[int, int | None]
    ) -> Item:
        """With the lançamentos of about its day that went the same way and are at all like it."""
        entered = _entered(each)
        return Item(
            entered,
            each.text,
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
                    fits=can_be_of(entered, told),
                )
                for told, row in free
                if around(entered, told.day)
                and (like if can_be_of(entered, told) else near)(each.cents, told.cents)
            ),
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
                    if answer.told not in {told for told, _ in there}:
                        continue
                    self._link(row["id"], _entered(left[number]), answer.told, "model")
                elif isinstance(answer, New):
                    self._add(row["id"], left[number], answer, "model")
                else:
                    self._wait(left[number], answer)
                done += 1
            if done:
                self._store.items_changed([row["message_id"]])

    # --- what people do with a doubt ----------------------------------------------------------------------

    def complete(self, number: int, entry: int, person: int) -> None:
        """A person said what it is, and that lançamento was recorded, in the transaction this is in. Raises Settled."""
        one_waiting = waiting(self._db, number)
        if one_waiting.status != "open":
            raise Settled
        self._store.settle_pending(number, "recorded", person, None, entry)
        self._keep(one_waiting.movimento, entry, "person", self._last_change(entry))
        self._after(one_waiting.conferencia)

    def discard(self, number: int, person: int) -> None:
        """It is to be no lançamento. Of two people the first counts. Raises Gone, and Settled when it became one."""
        with self._db.transaction():
            one_waiting = waiting(self._db, number)
            if one_waiting.status == "discarded":
                return
            if one_waiting.status == "recorded":
                raise Settled
            self._store.settle_pending(number, "discarded", person)
            self._after(one_waiting.conferencia)

    def _after(self, number: int) -> None:
        while self._seen_before(number):
            pass
        self._store.items_changed([one(self._db, number).place])


# These are no gasto and no receita.
MOVES: tuple[Why, ...] = ("fatura", "cash", "invested", "ours")


def _unmatched(new: Iterable[Row], old: Iterable[Row]) -> tuple[list[Row], list[Row]]:
    """What is left of both without the pairs that came to the same already."""
    here, there = list(new), list(old)
    for each in [each for each in here if each["settled"]]:
        for twin in there:
            if twin["settled"] and twin["transaction_id"] == each["transaction_id"]:
                here.remove(each)
                there.remove(twin)
                break
    return here, there


def _reais(cents: int) -> Decimal:
    return Decimal(abs(cents)) / 100


def _entered(each: Seen) -> Entered:
    return Entered(each.id, each.day, each.cents, each.conta, each.called)


def _side(row: Mapping[str, Any], cents: int, contas: frozenset[int] | None) -> Told:
    rest = [row[name] for name in ("kind", "description", "category_id", "method", "user_id", "notes", "purchase_id", "attachment_id")]  # fmt: skip
    return Told(
        row["id"], row["occurred_on"], cents, contas, row["counterparty_id"], json.dumps(rest)
    )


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
        return _side(row, way * row["amount_cents"], contas)

    if not facts.moves:
        return [side(-1 if row["kind"] == "expense" else 1, "conta", payers, None)]
    left, reached = row["conta_id"], row["to_conta_id"]
    sides = []
    if left is not None:
        sides.append(side(-1, "conta", payers, reached))
    if reached is not None:
        sides.append(side(1, "to_conta", receivers(row["counterparty"]), left))
    return sides
