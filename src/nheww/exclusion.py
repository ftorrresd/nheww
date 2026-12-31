"""Excluding a lançamento, which only a person does, and what becomes of it.

nheww has no way in here. `exclude` asks for the device a person is logged in with, the HTTP
interface (web/entries.py) is the only one that calls it, and nothing a run of the model can reach
imports this module: a test looks. What nheww can do is to put a button in the conversa
(tools.OfferExclusion), which is only an item there until somebody presses it and confirms.

An excluded lançamento is out of every total and answer, and can be brought back as it was
(Store.restore_transaction) until the end of the 30th day after, or for as long as the conferência that asked about it can be
undone (undoing.py). Then it is erased, by the scheduler: the lançamento, its history and its receipt. What pointed at it goes on
working and says so.

Money put into a meta or taken out of it (metas.py) is excluded in the same way, and for as long.
Removing a meta is here too, because it is also only for a person; it is not undone.
"""

from __future__ import annotations

import json
import re
from collections.abc import Collection
from dataclasses import dataclass
from datetime import date, datetime, timedelta, tzinfo
from sqlite3 import Row

from . import metas
from .db import parse_utc
from .deletion import forget_attachment
from .metas import AlreadyOut, Changed, Metas
from .models import Device, Opens
from .store import Store

DAYS = 30

ERASED = "O lançamento que estava aqui foi excluído e apagado de vez."
SAVING_ERASED = "O valor da meta que estava aqui foi excluído e apagado de vez."
RECEIPT_ERASED = "O comprovante que estava aqui foi apagado com o lançamento."


@dataclass(frozen=True)
class Words:
    """What is said where one was that is gone for good."""

    entry: str  # its line
    listed: str  # where nheww had listed it, after its number


EXCLUDED = Words(ERASED, "excluído e apagado")


def exclude(
    store: Store,
    number: int,
    device: Device,
    revision: int,
    *,
    whole: bool = False,
    only: Collection[int] = (),
    conferencia: int | None = None,
    same_as: int | None = None,
) -> None:
    """What the person of this device confirmed, seeing the entry as of `revision`; `whole`: with
    every other parcela of its purchase, which can only be brought back together, or with `only` these. Raises
    store.Outdated if somebody changed it meanwhile. `conferencia`: the one that asked them about it, with which it is undone, and `same_as` the lançamento that it was as well. One that is excluded already stays so, and
    whoever did it first is who did it."""
    db = store.db
    with db.transaction():
        live = [
            row["id"]
            for row in db.rows(
                "SELECT id FROM transactions WHERE status = 'confirmed' AND (id = ?1 OR ((?2 OR id IN (SELECT value FROM json_each(?3))) AND"
                " purchase_id = (SELECT purchase_id FROM transactions WHERE id = ?1)))",
                number,
                whole,
                list(only),
            )
        ]
        if not live:
            return
        store.refuse_outdated(number, revision)
        were = {} if conferencia is None else store.rows_of(number)
        change = store.keep_change(live[0], "excluído", device.person.id, whole=len(live) > 1, conferencia=conferencia)  # fmt: skip
        for one in live:
            db.run(
                "UPDATE transactions SET status = 'void', excluded_at = now(), excluded_in = ?2,"
                " updated_at = now() WHERE id = ?1",
                one,
                change,
            )
        if conferencia is not None:
            touched = [one | {"same_as": same_as} for one in store.differences(were, number)]
            db.run("UPDATE entry_changes SET touched = ?2 WHERE id = ?1", change, touched)
        # The buttons nheww had put in the conversa for it have been answered.
        for one in live:
            db.run(
                "UPDATE messages SET done = 'excluído' WHERE transaction_id = ?1 AND done = 'a excluir'"
                " AND (NOT whole OR NOT EXISTS (SELECT 1 FROM transactions t WHERE t.status = 'confirmed'"
                " AND t.purchase_id = (SELECT purchase_id FROM transactions WHERE id = ?1)))",
                one,
            )
        store.entries_changed("id = ?1", number)


def exclude_saving(kept: Metas, store: Store, number: int, revision: int, by: int) -> None:
    """One that is excluded already stays so. Raises what Metas.correct does."""
    with store.db.transaction():
        now = kept.open_one(number, None)
        if now.excluded_at is not None:
            return
        if now.revision != revision:
            raise Changed
        before = kept.saved_in(now.meta)
        if before - now.signed < 0:
            raise AlreadyOut
        store.db.run("UPDATE savings SET excluded_at = now() WHERE id = ?1", number)
        kept.keep(number, "excluído", by)
        kept.reword(number)
        kept.weigh(now.meta, before, "excluído")


def remove_meta(kept: Metas, store: Store, number: int, revision: int, saved: int, by: int) -> None:
    """`saved`: what the person was told is in it, in cents, which is free again from now on. Raises
    metas.Gone, and metas.Changed when that is not what there is any more."""
    db = store.db
    with db.transaction():
        now = kept.current(number, revision)
        if now.saved != saved:
            raise Changed
        if now.saved:
            at = db.clock().astimezone(db.tz)
            kept.insert(number, -now.saved, at.date(), at.time(), by, by, closing=1)
        db.run("UPDATE metas SET removed_at = now(), changed_by = ?2 WHERE id = ?1", number, by)
        who = db.value("SELECT name FROM users WHERE id = ?1", by)
        store.close_removals(Opens("meta", number), f"{who} removeu a meta {now.name}.")
        for row in db.rows("SELECT id FROM savings WHERE meta_id = ?1", number):
            kept.reword(row["id"])  # its details do not offer to change it any more


def last_day(excluded_at: datetime, tz: tzinfo) -> date:
    """The last day, in the casa's time zone, on which it can be brought back."""
    return excluded_at.astimezone(tz).date() + timedelta(days=DAYS)


def restorable_until(store: Store, excluded_at: datetime, excluded_in: int | None) -> date:
    """As `last_day`, of what the change `excluded_in` excluded. What a conferência asked about stays for as long as that one can be undone, which
    brings it back: while it is open, and for as many days after."""
    last = last_day(excluded_at, store.tz)
    row = store.db.row(
        "SELECT COALESCE(f.ended_at, now()) AS ended FROM entry_changes h JOIN conferencias f ON f.id = h.conferencia_id"
        " WHERE h.id = ?1 AND f.undone_at IS NULL",
        excluded_in,
    )
    return last if row is None else max(last, last_day(parse_utc(row["ended"]), store.tz))


def erase_final(store: Store, now: datetime) -> datetime | None:
    """Erase for good what was excluded too long ago to be brought back. -> when the next one is
    due; None when nothing is excluded."""
    due: list[datetime] = []
    # What was excluded together goes together: nobody finds half of a purchase to bring back.
    for row in store.db.rows(
        "SELECT json_group_array(id) AS ids, CAST(min(excluded_at) AS TEXT) AS at, min(excluded_in) AS excluded_in FROM"
        " (SELECT * FROM transactions WHERE status = 'void' ORDER BY id)"
        " GROUP BY COALESCE(-excluded_in, id) ORDER BY min(id)"
    ):
        last = restorable_until(store, parse_utc(row["at"]), row["excluded_in"])
        if now.astimezone(store.tz).date() > last:
            with store.db.transaction():
                for number in json.loads(row["ids"]):
                    _erase(store, number)
        else:
            after = last + timedelta(days=1)
            due.append(datetime(after.year, after.month, after.day, tzinfo=store.tz))
    for one in metas.excluded(store.db):
        assert one.excluded_at is not None  # noqa: S101 - they all are
        last = last_day(one.excluded_at, store.tz)
        if now.astimezone(store.tz).date() > last:
            _erase_saving(store, one)
        else:
            after = last + timedelta(days=1)
            due.append(datetime(after.year, after.month, after.day, tzinfo=store.tz))
    return min(due, default=None)


def _erase_saving(store: Store, one: metas.Saving) -> None:
    db = store.db
    with db.transaction():
        # What the model was told of it, and told: by its number, or refused before it had one.
        db.run(
            "UPDATE audit_log SET args = '{}', result = NULL WHERE result LIKE ?1"
            " OR json_extract(args, '$.saving') = ?2 OR (ok = 0 AND thread_id IN"
            " (SELECT thread_id FROM saving_changes WHERE saving_id = ?3)"
            " AND tool IN ('move_meta_money', 'correct_meta_money'))",
            f'%"S{one.id}"%',
            f"S{one.id}",
            one.id,
        )
        db.run(
            "UPDATE audit_log SET result = NULL WHERE tool = 'get_figures' AND created_at <= ?1",
            one.excluded_at,
        )
        if one.place is not None:
            store.say_instead(one.place, SAVING_ERASED)
        db.run("DELETE FROM savings WHERE id = ?1", one.id)  # and its changes


def erase_undone(store: Store, number: int, words: Words) -> None:
    """A lançamento that a conferência had added, which was undone (undoing.py): it is gone at once."""
    _erase(store, number, words)


def _erase(store: Store, number: int, words: Words = EXCLUDED) -> None:
    """All of it, or nothing."""
    db = store.db
    with db.transaction():
        entry = db.row(
            "SELECT attachment_id, counterparty_id, purchase_id, excluded_at FROM transactions"
            " WHERE id = ?1",
            number,
        )
        until = entry["excluded_at"] or db.clock()  # it may be in what was looked up by then
        numbers = [number]
        if entry["purchase_id"] is not None:
            stays = db.value(
                "SELECT id FROM transactions WHERE purchase_id = ?1 AND id <> ?2 ORDER BY parcela",
                entry["purchase_id"],
                number,
            )
            if stays is not None:
                _erase_parcela(store, number, entry, stays, until, words)
                return
            former = "SELECT former FROM purchases WHERE id = ?1"
            numbers += json.loads(
                db.value(f"SELECT CAST(({former}) AS TEXT)", entry["purchase_id"])
            )
        # Its lines in the conversa keep their place, and quotes of them too. A question about it
        # keeps its words.
        for row in db.rows(
            "UPDATE messages SET transaction_id = NULL, done = NULL,"
            " kind = CASE kind WHEN 'entry' THEN 'notice' ELSE kind END,"
            " text = CASE kind WHEN 'entry' THEN ?2 ELSE text END"
            " WHERE transaction_id = ?1 RETURNING id",
            number,
            words.entry,
        ):
            store.items_changed([row["id"]])
        for one in numbers:
            _erase_mentions(store, one, until, words)
        _erase_pending(store, number)
        db.run("UPDATE questions SET transaction_id = NULL WHERE transaction_id = ?1", number)
        _erase_lines(store, number)
        db.run("DELETE FROM transactions WHERE id = ?1", number)  # and its history with it
        db.run("DELETE FROM purchases WHERE id = ?1", entry["purchase_id"])
        _erase_unused(store, entry)


def _erase_parcela(
    store: Store, number: int, entry: Row, stays: int, until: datetime, words: Words
) -> None:
    """One parcela, of a purchase that has others. What says something of the whole purchase stays:
    the receipt, and the items that show it, which refer to one that `stays`."""
    db = store.db
    for row in db.rows(
        "UPDATE messages SET kind = 'notice', text = ?2, transaction_id = NULL, done = NULL"
        " WHERE transaction_id = ?1 AND kind = 'entry' AND NOT whole RETURNING id",
        number,
        words.entry,
    ):
        store.items_changed([row["id"]])
    for table in ("messages", "questions", "pending_entries", "previstos"):
        db.run(f"UPDATE {table} SET transaction_id = ?2 WHERE transaction_id = ?1", number, stays)
    _erase_lines(store, number)
    _erase_from_lists(store, number, words)
    _erase_from_log(store, number, until)
    # What a conferência did to the whole purchase has how this one was.
    db.run(
        "UPDATE entry_changes SET touched = (SELECT json_group_array(json(value)) FROM json_each(touched)"
        " WHERE json_extract(value, '$.table') <> 'transactions' OR json_extract(value, '$.id') <> ?2)"
        " WHERE purchase_id = ?1 AND touched IS NOT NULL",
        entry["purchase_id"],
        number,
    )
    store.remember_former(entry["purchase_id"], number)
    db.run("DELETE FROM transactions WHERE id = ?1", number)
    _erase_unused(store, entry)
    store.entries_changed("id = ?1", stays)


def forget_party(store: Store, counterparty: int) -> None:
    """A contraparte that nothing has any more."""
    store.db.run(
        "DELETE FROM counterparties WHERE id = ?1 AND NOT EXISTS"
        " (SELECT 1 FROM transactions WHERE counterparty_id = ?1) AND NOT EXISTS"
        " (SELECT 1 FROM fixo_terms WHERE counterparty_id = ?1) AND NOT EXISTS"
        # Undoing a conferência puts it back.
        " (SELECT 1 FROM entry_changes h, json_each(h.touched) j WHERE json_extract(j.value, '$.before.counterparty_id') = ?1)",
        counterparty,
    )


def _erase_unused(store: Store, entry: Row) -> None:
    forget_party(store, entry["counterparty_id"])
    if entry["attachment_id"] is not None:
        _erase_receipt(store, entry["attachment_id"])


def _erase_mentions(store: Store, number: int, until: datetime, words: Words) -> None:
    # The receipt shown again names the lançamento in its caption (tools._send_receipt).
    for row in store.db.rows(
        "UPDATE messages SET kind = 'notice', text = ?2, attachment_id = NULL"
        " WHERE kind = 'file' AND text LIKE ?1 RETURNING id",
        f"Comprovante do lançamento #{number}:%",
        RECEIPT_ERASED,
    ):
        store.items_changed([row["id"]])
    _erase_from_lists(store, number, words)
    _erase_from_log(store, number, until)


def _erase_lines(store: Store, number: int) -> None:
    store.db.run(
        "UPDATE document_lines SET outcome = 'erased', transaction_id = NULL, text = '',"
        " note = NULL WHERE transaction_id = ?1",
        number,
    )


def _erase_pending(store: Store, number: int) -> None:
    """What was known of it while it was pending, and what nheww asked then, wherever it asked. Its
    line keeps its place, like the others, and so does a question asked again. One asked again on
    the line only (web/conversa._visible) stays unseen: it has no words left."""
    db = store.db
    for row in db.rows(
        "SELECT id, message_id, thread_id FROM pending_entries WHERE transaction_id = ?1", number
    ):
        db.run(
            "UPDATE messages SET kind = 'notice', text = ?2, transaction_id = NULL WHERE id = ?1",
            row["message_id"],
            ERASED,
        )
        for asked in db.rows(
            "UPDATE messages SET text = CASE WHEN reply_to IS NULL THEN NULL ELSE ?2 END"
            " WHERE id IN (SELECT message_id FROM questions WHERE pending_id = ?1) AND id <> ?3"
            " RETURNING id",
            row["id"],
            ERASED,
            row["message_id"],
        ):
            store.items_changed([asked["id"]])
        # Every time nheww asked about it, or tried to record it and was refused.
        db.run(
            "UPDATE audit_log SET args = '{}', result = NULL"
            " WHERE (thread_id = ?1"
            " AND (tool = 'ask_question' OR (tool = 'record_transaction' AND ok = 0)))"
            " OR CAST(ltrim(json_extract(args, '$.pending'), 'Pp ') AS INTEGER) = ?2",
            row["thread_id"],
            row["id"],
        )
        db.run("DELETE FROM questions WHERE pending_id = ?1", row["id"])
        db.run("DELETE FROM pending_entries WHERE id = ?1", row["id"])
        store.items_changed([row["message_id"]])


def _erase_receipt(store: Store, attachment_id: int) -> None:
    """The one place where a receipt is erased: with the last lançamento it documents, an excluded
    one that can still be brought back included. The message it came with stays, and so do the
    hashes by which the same file sent again is recognised.

    From here on nobody can open it. The file itself goes after the transaction this is in has
    ended, because it does not come back with a rollback, and only if no other attachment that is
    not erased has it (a photo can be sent twice): files.KeptFiles.tidy, which the scheduler calls."""
    db = store.db
    if db.value("SELECT 1 FROM transactions WHERE attachment_id = ?1", attachment_id):
        return
    db.run("DELETE FROM documents WHERE attachment_id = ?1", attachment_id)  # its lines go with it
    message_id = db.value(
        "UPDATE attachments SET extracted = NULL, name = NULL, erased_at = now() WHERE id = ?1"
        " RETURNING message_id",
        attachment_id,
    )
    # Entries it was given as the receipt of, and that were refused then.
    db.run(
        "UPDATE audit_log SET args = '{}', result = NULL"
        " WHERE CAST(json_extract(args, '$.receipt') AS INTEGER) = ?1",
        attachment_id,
    )
    shown_again = db.rows("SELECT id FROM messages WHERE attachment_id = ?1", attachment_id)
    store.items_changed([message_id, *(row["id"] for row in shown_again)])
    # Another message may have the same file, perhaps for less time now.
    store.file_changed(db.value("SELECT file FROM attachments WHERE id = ?1", attachment_id))
    # Its message was deleted, and the lançamento was all that still had it.
    if db.value("SELECT deleted_at FROM messages WHERE id = ?1", message_id):
        forget_attachment(store, attachment_id)


def _erase_from_lists(store: Store, number: int, words: Words) -> None:
    """The lists the program writes have one line for each entry: the report of a long document
    (documents.entry_line), and what was done before something failed (engine._with_changes)."""
    listed = re.compile(rf"^• (?:<b>#{number}</b> |Lançamento #{number} ).*$", re.M)
    for row in store.db.rows(
        "SELECT id, text FROM messages WHERE direction = 'out' AND text LIKE ?1",
        f"%• %#{number}%",
    ):
        text = listed.sub(f"• <b>#{number}</b> {words.listed}", row["text"])
        if text != row["text"]:
            store.db.run("UPDATE messages SET text = ?2 WHERE id = ?1", row["id"], text)
            store.items_changed([row["id"]])


def _erase_from_log(store: Store, number: int, excluded_at: datetime) -> None:
    """The audit log keeps that a tool was called, and nothing of what this entry was. What a
    query of the ledger found, or a figure, does not say of which entries it is: until this one was
    excluded, it may have been one of them."""
    db = store.db
    db.run(
        "UPDATE audit_log SET args = '{}', result = NULL"
        " WHERE json_extract(args, '$.transaction_id') = ?1 OR json_extract(args, '$.entry') = ?1"
        " OR (tool = 'record_transaction' AND (result LIKE ?2 OR result LIKE ?3 OR (ok = 0"
        # Refused before it was recorded, until somebody said whether it is a previsto (tools.PERHAPS).
        " AND thread_id = (SELECT thread_id FROM transactions WHERE id = ?1))))",
        number,
        f'%"id": {number},%',  # recorded, or refused for being the same as this one
        f'{{"ok": true, "entry": {number},%',
    )
    db.run(
        "UPDATE audit_log SET result = NULL WHERE result LIKE ?1 OR (tool IN ('query_ledger', 'get_figures') AND"
        " created_at <= ?2)",
        f'%"id": {number},%',
        excluded_at,
    )
