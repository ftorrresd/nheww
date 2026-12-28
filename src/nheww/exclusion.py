"""Excluding a lançamento, which only a person does, and what becomes of it.

nheww has no way in here. `exclude` asks for the device a person is logged in with, the HTTP
interface (web/entries.py) is the only one that calls it, and nothing a run of the model can reach
imports this module: a test looks. What nheww can do is to put a button in the conversa
(tools.OfferExclusion), which is only an item there until somebody presses it and confirms.

An excluded lançamento is out of every total and answer, and can be brought back as it was
(Store.restore_transaction) until the end of the 30th day after. Then it is erased, by the scheduler:
the lançamento, its history and its receipt. What pointed at it goes on working and says so.
"""

from __future__ import annotations

import re
from datetime import date, datetime, timedelta, tzinfo

from .db import parse_utc
from .deletion import forget_attachment
from .models import Device
from .store import Store

DAYS = 30

ERASED = "O lançamento que estava aqui foi excluído e apagado de vez."
RECEIPT_ERASED = "O comprovante que estava aqui foi apagado com o lançamento."


def exclude(store: Store, number: int, device: Device, revision: int) -> None:
    """What the person of this device confirmed, seeing the entry as of `revision`. Raises
    store.Outdated if somebody changed it meanwhile. One that is excluded already stays so, and
    whoever did it first is who did it."""
    db = store.db
    with db.transaction():
        if db.value("SELECT status FROM transactions WHERE id = ?1", number) != "confirmed":
            return
        store.refuse_outdated(number, revision)
        db.run(
            "UPDATE transactions SET status = 'void', excluded_at = now(), updated_at = now()"
            " WHERE id = ?1",
            number,
        )
        store.keep_change(number, "excluído", device.person.id)
        # The buttons nheww had put in the conversa for it have been answered.
        db.run(
            "UPDATE messages SET done = 'excluído' WHERE transaction_id = ?1 AND done = 'a excluir'",
            number,
        )
        store.entries_changed("id = ?1", number)


def last_day(excluded_at: datetime, tz: tzinfo) -> date:
    """The last day, in the casa's time zone, on which it can be brought back."""
    return excluded_at.astimezone(tz).date() + timedelta(days=DAYS)


def erase_final(store: Store, now: datetime) -> datetime | None:
    """Erase for good what was excluded too long ago to be brought back. -> when the next one is
    due; None when nothing is excluded."""
    due: list[datetime] = []
    for row in store.db.rows(
        "SELECT id, CAST(excluded_at AS TEXT) AS at FROM transactions WHERE status = 'void'"
        " ORDER BY id"
    ):
        last = last_day(parse_utc(row["at"]), store.tz)
        if now.astimezone(store.tz).date() > last:
            _erase(store, row["id"])
        else:
            after = last + timedelta(days=1)
            due.append(datetime(after.year, after.month, after.day, tzinfo=store.tz))
    return min(due, default=None)


def _erase(store: Store, number: int) -> None:
    """All of it, or nothing."""
    db = store.db
    with db.transaction():
        entry = db.row(
            "SELECT attachment_id, counterparty_id FROM transactions WHERE id = ?1", number
        )
        # Its lines in the conversa keep their place, and quotes of them too. A question about it
        # keeps its words.
        for row in db.rows(
            "UPDATE messages SET transaction_id = NULL, done = NULL,"
            " kind = CASE kind WHEN 'entry' THEN 'notice' ELSE kind END,"
            " text = CASE kind WHEN 'entry' THEN ?2 ELSE text END"
            " WHERE transaction_id = ?1 RETURNING id",
            number,
            ERASED,
        ):
            store.items_changed([row["id"]])
        # The receipt shown again names the lançamento in its caption (tools._send_receipt).
        for row in db.rows(
            "UPDATE messages SET kind = 'notice', text = ?2, attachment_id = NULL"
            " WHERE kind = 'file' AND text LIKE ?1 RETURNING id",
            f"Comprovante do lançamento #{number}:%",
            RECEIPT_ERASED,
        ):
            store.items_changed([row["id"]])
        _erase_from_lists(store, number)
        _erase_pending(store, number)
        db.run("UPDATE questions SET transaction_id = NULL WHERE transaction_id = ?1", number)
        db.run(
            "UPDATE document_lines SET outcome = 'erased', transaction_id = NULL, text = '',"
            " note = NULL WHERE transaction_id = ?1",
            number,
        )
        _erase_from_log(store, number)
        db.run("DELETE FROM transactions WHERE id = ?1", number)  # and its history with it
        db.run(
            "DELETE FROM counterparties WHERE id = ?1 AND NOT EXISTS"
            " (SELECT 1 FROM transactions WHERE counterparty_id = ?1)",
            entry["counterparty_id"],
        )
        if entry["attachment_id"] is not None:
            _erase_receipt(store, entry["attachment_id"])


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
    # Its message was deleted, and the lançamento was all that still had it.
    if db.value("SELECT deleted_at FROM messages WHERE id = ?1", message_id):
        forget_attachment(store, attachment_id)


def _erase_from_lists(store: Store, number: int) -> None:
    """The lists the program writes have one line for each entry: the report of a long PDF
    (documents.entry_line), and what was done before something failed (engine._with_changes)."""
    listed = re.compile(rf"^• (?:<b>#{number}</b> |Lançamento #{number} ).*$", re.M)
    for row in store.db.rows(
        "SELECT id, text FROM messages WHERE direction = 'out' AND text LIKE ?1",
        f"%• %#{number}%",
    ):
        text = listed.sub(f"• <b>#{number}</b> excluído e apagado", row["text"])
        if text != row["text"]:
            store.db.run("UPDATE messages SET text = ?2 WHERE id = ?1", row["id"], text)
            store.items_changed([row["id"]])


def _erase_from_log(store: Store, number: int) -> None:
    """The audit log keeps that a tool was called, and nothing of what this entry was. What a
    query of the ledger found, or a figure, does not say of which entries it is: until this one was
    excluded, it may have been one of them."""
    db = store.db
    db.run(
        "UPDATE audit_log SET args = '{}', result = NULL"
        " WHERE json_extract(args, '$.transaction_id') = ?1 OR json_extract(args, '$.entry') = ?1"
        " OR (tool = 'record_transaction' AND (result LIKE ?2 OR result LIKE ?3))",
        number,
        f'%"id": {number},%',  # recorded, or refused for being the same as this one
        f'{{"ok": true, "entry": {number},%',
    )
    db.run(
        "UPDATE audit_log SET result = NULL WHERE result LIKE ?1 OR (tool IN ('query_ledger', 'get_figures') AND"
        " created_at <= (SELECT excluded_at FROM transactions WHERE id = ?2))",
        f'%"id": {number},%',
        number,
    )
