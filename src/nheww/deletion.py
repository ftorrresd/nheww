"""Deleting a message for everyone, which only the person who wrote it does, and for good.

nheww has no way in here: Engine.withdraw calls it for the device a person is logged in with, after
they confirmed. It is not `exclusion`, which is of a lançamento: what a message had become in the
ledger stays there, with its receipt, and so does the line of a pending entry.

What stays of a message is its row, without a word: who wrote it, when, its place in the conversa,
by which it is known how far people have read, and the key its device gave it, so that the device
adds nothing by sending it again. Every other table that had its words or its files is gone through
in `delete`. **Whatever else comes to copy a message has to be erased there too.**

What nheww itself wrote in the conversa stays, though it may repeat something: a person sees it
there. So do its notes, and what was recorded: a person said those are to be kept. And so do the movimentos of an
extrato, once somebody said "Pode conferir".
"""

from __future__ import annotations

from datetime import datetime, timedelta

from . import metas
from .conferencias import Conferencias
from .store import Store, StoreError

OFFER_GONE = "A mensagem foi apagada, e a minha sugestão sobre o fixo também."
REMOVAL_GONE = "A mensagem foi apagada, e o botão que ela pediu também."

# When the event of a message ended or, while nheww is at it, now.
_WHILE_AT_IT = "BETWEEN i.received_at AND COALESCE(i.finished_at, now())"


class NotTheirs(Exception):
    """Somebody else wrote it."""


def came_of(store: Store, place: int, person: int) -> tuple[int, int, int]:
    """What stays when this message is deleted: how many lançamentos were recorded from it, not
    counting excluded ones and a purchase in parcelas as one, how many pending entries it began
    that still wait, and how many times money was put into a meta or taken out."""
    db = store.db
    _own(store, place, person)
    entries = db.value(
        "SELECT count(DISTINCT COALESCE(-t.purchase_id, t.id)) FROM transactions t WHERE t.status = 'confirmed' AND ("
        " t.attachment_id IN (SELECT id FROM attachments WHERE message_id = ?1)"
        " OR EXISTS (SELECT 1 FROM entry_changes h JOIN inbox i ON i.thread_id = h.thread_id"
        "   WHERE i.message_id = ?1 AND (h.transaction_id = t.id OR h.purchase_id = t.purchase_id)"
        "   AND h.done = 'registrado'"
        f"  AND h.at {_WHILE_AT_IT}))",
        place,
    )
    pending = db.value(
        "SELECT count(*) FROM pending_entries p JOIN messages line ON line.id = p.message_id"
        " JOIN inbox i ON i.thread_id = p.thread_id AND i.message_id = ?1"
        f" WHERE p.status = 'open' AND line.created_at {_WHILE_AT_IT}",
        place,
    )
    return entries, pending, len(metas.told_in(db, place))


def delete(store: Store, place: int, person: int) -> dict | None:
    """-> its event, if nheww had not finished with it (`id`, `message_id`, `user_id`,
    `thread_id`): it is over now, and Engine.withdraw does the rest. Raises StoreError when there
    is no such message, and NotTheirs."""
    db = store.db
    with db.transaction():
        if _own(store, place, person):
            return None  # deleted before
        event = db.row(
            "SELECT id, message_id, user_id, thread_id, status, notified, received_at, finished_at"
            " FROM inbox WHERE message_id = ?1",
            place,
        )
        db.run(
            "UPDATE messages SET text = NULL, reply_to = NULL, deleted_at = now() WHERE id = ?1",
            place,
        )
        db.run("DELETE FROM reactions WHERE message_id = ?1", place)
        Conferencias(store).withdraw(place)  # by its files, which go now
        _erase_files(store, place)
        # The answer somebody gave in their own words, where it was copied to.
        answered = db.rows("SELECT id FROM questions WHERE answered_in = ?1", place)
        db.run("UPDATE questions SET answer = NULL WHERE answered_in = ?1", place)
        if event is not None:
            _erase_event(store, event)
        store.items_changed(
            [
                place,
                *(
                    row["id"]
                    for row in db.rows("SELECT id FROM messages WHERE reply_to = ?1", place)
                ),
            ]
        )
        store.questions_changed([row["id"] for row in answered])
        if event is None or event["status"] != "queued":
            if event is not None and event["thread_id"] is not None:
                _close_if_empty(store, event["thread_id"])
            return None
        return {key: event[key] for key in ("id", "message_id", "user_id", "thread_id")}


def _own(store: Store, place: int, person: int) -> bool:
    """Is it deleted already? Raises when it is not a message of theirs."""
    row = store.db.row(
        "SELECT direction, kind, user_id, deleted_at FROM messages WHERE id = ?1", place
    )
    if row is None or row["kind"] == "button":  # a tap is on what was tapped
        raise StoreError("There is no such message.")
    if row["direction"] != "in" or row["user_id"] != person:
        raise NotTheirs
    return row["deleted_at"] is not None


def _erase_files(store: Store, place: int) -> None:
    """What nheww read of them goes always. The files too, but for a receipt that a lançamento
    has, an excluded one that can still be brought back included: that one goes with it
    (exclusion._erase_receipt). They leave the disk after the transaction, at once
    (files.KeptFiles.tidy, which the scheduler calls), if no other message has them."""
    db = store.db
    for row in db.rows(
        "SELECT a.id, a.file, EXISTS (SELECT 1 FROM transactions WHERE attachment_id = a.id) AS used"
        " FROM attachments a WHERE a.message_id = ?1",
        place,
    ):
        db.run("DELETE FROM documents WHERE attachment_id = ?1", row["id"])  # and its lines
        if row["used"]:
            db.run("UPDATE attachments SET extracted = NULL WHERE id = ?1", row["id"])
            continue
        forget_attachment(store, row["id"])
        # A file that arrived again since may belong to a message that is on its way, and has the
        # day that such files have.
        db.run(
            "UPDATE files SET kept_at = ?2 WHERE file = ?1"
            " AND kept_at <= (SELECT created_at FROM messages WHERE id = ?3)",
            row["file"],
            db.clock() - timedelta(days=365),
            place,
        )
        store.file_changed(row["file"])  # another message has it, perhaps for less time now


def forget_attachment(store: Store, attachment_id: int) -> None:
    """Not even the hash stays, by which the same file sent again would be recognised."""
    store.db.run("UPDATE messages SET attachment_id = NULL WHERE attachment_id = ?1", attachment_id)
    store.db.run("DELETE FROM attachments WHERE id = ?1", attachment_id)


def _erase_event(store: Store, event: dict) -> None:
    db = store.db
    db.run(
        "UPDATE inbox SET payload = '{}', recall = ?2, status = CASE status WHEN 'queued' THEN 'done'"
        " ELSE status END, finished_at = COALESCE(finished_at, now()) WHERE id = ?1",
        event["id"],
        int(_told_as_message(store, event)),
    )
    # What the model looked up and wrote down in that subject, where it had the message before
    # it. Which lançamentos it changed there is still known (Store.thread_entries).
    db.run(
        "UPDATE audit_log SET result = NULL,"
        " args = CASE WHEN json_extract(args, '$.transaction_id') IS NULL THEN '{}'"
        " ELSE json_object('transaction_id', json_extract(args, '$.transaction_id')) END"
        " WHERE thread_id = ?1",
        event["thread_id"],
    )
    # An error may quote what it stumbled on. Its kind stays.
    db.run(
        "UPDATE runs SET error = substr(error, 1, instr(error, '(') - 1)"
        " WHERE thread_id = ?1 AND instr(error, '(') > 0",
        event["thread_id"],
    )


def _told_as_message(store: Store, event: dict) -> bool:
    """Did a notification say its words? One that came to lançamentos told of those instead."""
    if not event["notified"]:
        return False
    ended: datetime | None = event["finished_at"]
    return not store.db.value(
        "SELECT 1 FROM (SELECT thread_id, at FROM entry_changes UNION ALL"
        " SELECT thread_id, at FROM saving_changes) WHERE thread_id = ?1 AND at BETWEEN ?2 AND ?3",
        event["thread_id"],
        event["received_at"],
        ended or store.db.clock(),
    )


def _close_if_empty(store: Store, thread_id: int) -> None:
    """A question nheww asked about what people wrote, all of which is deleted: an answer to it
    would be about nothing. A pending entry says by itself what it is about, and waits."""
    db = store.db
    if db.value(
        "SELECT 1 FROM messages WHERE thread_id = ?1 AND direction = 'in' AND kind <> 'button'"
        " AND deleted_at IS NULL",
        thread_id,
    ):
        return
    # A fixo that was offered for what they said. One that a person created stays.
    for row in db.rows(
        "DELETE FROM fixo_offers WHERE message_id IN (SELECT id FROM messages WHERE thread_id = ?1)"
        " RETURNING message_id",
        thread_id,
    ):
        store.say_instead(row["message_id"], OFFER_GONE)
    for row in db.rows(
        "DELETE FROM opens WHERE removing = 1 AND message_id IN (SELECT id FROM messages WHERE thread_id = ?1)"
        " RETURNING message_id",
        thread_id,
    ):
        store.say_instead(row["message_id"], REMOVAL_GONE)
    if db.value(
        "SELECT 1 FROM pending_entries WHERE thread_id = ?1 AND status = 'open'", thread_id
    ) or db.value("SELECT 1 FROM inbox WHERE thread_id = ?1 AND status = 'queued'", thread_id):  # fmt: skip
        return
    questions = db.rows(
        "UPDATE questions SET status = 'expired' WHERE thread_id = ?1 AND status = 'open'"
        " RETURNING id",
        thread_id,
    )
    db.run(
        "UPDATE threads SET status = 'cleared', waiting_until = NULL, closed_at = now()"
        " WHERE id = ?1 AND status = 'open'",
        thread_id,
    )
    store.questions_changed([row["id"] for row in questions])
