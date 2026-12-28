"""Everything nheww reads and writes, as plain SQL. One method per question the bot asks.

Every method runs its statements without awaiting anything in between (see db.py), so each is
atomic with respect to the rest of the program; the ones that change several rows also wrap
them in a transaction, so that a crash leaves all of it or none of it.
"""

from __future__ import annotations

import asyncio
import json
import re
import sqlite3
from collections.abc import Sequence
from datetime import date, datetime, timedelta
from datetime import time as dt_time
from decimal import ROUND_HALF_UP, Decimal
from typing import Any

from .db import Database, jsonable, parse_utc
from .documents import Document, Line
from .models import Sender, User
from .text import normalize

# The shape of a transaction everywhere outside this module (tool results, prompts). The two
# timestamps leave here in local time: occurred_at as "date" + "time", input_at as one string.
_TX_SELECT = """
SELECT t.id, t.kind, t.amount_cents AS amount, t.currency, t.occurred_on AS date, t.occurred_at,
       t.description, p.name AS counterparty, t.method, u.name AS person, c.name AS category,
       t.installments, t.notes, t.status, t.attachment_id AS receipt, t.input_at
FROM transactions t
LEFT JOIN users u ON u.id = t.user_id
LEFT JOIN categories c ON c.id = t.category_id
LEFT JOIN counterparties p ON p.id = t.counterparty_id
"""

# Columns update_transaction may set directly. When an entry happened is changed through its
# `day` and `time` arguments instead, which keep occurred_at and occurred_on in step, and its
# counterparty through `counterparty`, a name, which is looked up or created.
_TX_COLUMNS = (
    "kind",
    "amount",
    "currency",
    "description",
    "method",
    "user_id",
    "category_id",
    "installments",
    "notes",
    "attachment_id",
)

_USER_COLUMNS = "id, telegram_id, chat_id, status, name, username, failed_keys, blocked_until"


class StoreError(Exception):
    """A request that cannot be fulfilled; the message is written for the model, in English."""


def _search_text(description: str, counterparty: str | None, notes: str | None) -> str:
    return normalize(" ".join(part for part in (description, counterparty, notes) if part))


def _words(text: str) -> str:
    """ "Paguei no AÇOUGUE do Zé, ltda." -> " paguei no acougue do ze ltda ": the words of a
    text, so that a name can be looked for in it as whole words."""
    return f" {' '.join(re.findall(r'[^\W_]+', normalize(text)))} "


def _cents(amount: Decimal | int | float | str) -> int:
    """R$ 45,90 -> 4590. Amounts are kept in whole cents."""
    return int((Decimal(str(amount)) * 100).to_integral_value(rounding=ROUND_HALF_UP))


def _reais(cents: int) -> str:
    """4590 -> "45.90": the amount as every caller has always seen it."""
    return f"{cents // 100}.{cents % 100:02d}"


def _json(value: Any) -> Any:
    """A JSON column read through an expression comes back as text: parse it."""
    return json.loads(value) if isinstance(value, str | bytes) else value


def _user(record: sqlite3.Row | None) -> User | None:
    return User(**dict(record)) if record is not None else None


# Values for `IN (SELECT value FROM json_each(?n))`: a list of ids, passed as one JSON array.
_IN_LIST = "IN (SELECT value FROM json_each(?{n}))"


class Store:
    def __init__(self, db: Database) -> None:
        self.db = db
        self.tz = db.tz  # the household's time zone: what "the day" of an entry means
        # People are served in parallel, so two runs can record at the same moment. "Is there
        # an equal entry already?" and the insert that follows are done by one run at a time:
        # otherwise two people reporting the same purchase together would both be saved. (The
        # check and the insert are separate calls from the tools, with the model in between.)
        self.recording = asyncio.Lock()

    def _local(self, moment: datetime) -> str:
        """A moment as the household's wall clock: '2026-12-02 19:30:00'."""
        return f"{moment.astimezone(self.tz):%Y-%m-%d %H:%M:%S}"

    def _tx(self, record: sqlite3.Row) -> dict:
        out: dict[str, Any] = {}
        for key in record.keys():  # a Row iterates over its values, not its names
            value = record[key]
            if key == "amount":
                out[key] = _reais(value)
            elif key == "occurred_at":
                out["time"] = value[11:16]
            elif key == "input_at":
                out[key] = value[:16]
            else:
                out[key] = jsonable(value)
        return out

    # --- users -----------------------------------------------------------------------------------

    async def get_user(self, telegram_id: int) -> User | None:
        return _user(
            self.db.row(f"SELECT {_USER_COLUMNS} FROM users WHERE telegram_id = ?1", telegram_id)
        )

    async def user_by_id(self, user_id: int) -> User | None:
        return _user(self.db.row(f"SELECT {_USER_COLUMNS} FROM users WHERE id = ?1", user_id))

    async def meet_user(self, sender: Sender, chat_id: int) -> User:
        """The row of whoever just wrote, created on first contact (not yet allowed in)."""
        record = self.db.row(
            f"""
            INSERT INTO users (telegram_id, chat_id, username, telegram_name)
            VALUES (?1, ?2, ?3, ?4)
            ON CONFLICT (telegram_id) DO UPDATE
                SET chat_id = excluded.chat_id, username = excluded.username,
                    telegram_name = excluded.telegram_name
            RETURNING {_USER_COLUMNS}
            """,
            sender.telegram_id,
            chat_id,
            sender.username,
            sender.name,
        )
        return User(**dict(record))

    async def wrong_key(self, user_id: int, blocked_until: datetime | None) -> None:
        self.db.run(
            "UPDATE users SET failed_keys = failed_keys + 1, blocked_until = ?2 WHERE id = ?1",
            user_id,
            blocked_until,
        )

    async def unblock(self, user_id: int) -> None:
        self.db.run("UPDATE users SET failed_keys = 0, blocked_until = NULL WHERE id = ?1", user_id)

    async def accept_key(self, user_id: int) -> None:
        self.db.run(
            "UPDATE users SET status = 'awaiting_name', failed_keys = 0, blocked_until = NULL,"
            " allowed_at = now() WHERE id = ?1 AND status = 'awaiting_key'",
            user_id,
        )

    async def activate_user(self, user_id: int, name: str) -> User | None:
        """Give the person their name and let them in. None if someone already has that name,
        whatever its capitals and accents' capitals ("ÁGATA" and "Ágata" are one name)."""
        try:
            record = self.db.row(
                f"UPDATE users SET name = ?2, name_key = ?3, status = 'active'"
                f" WHERE id = ?1 AND status = 'awaiting_name' RETURNING {_USER_COLUMNS}",
                user_id,
                name,
                name.casefold(),
            )
        except sqlite3.IntegrityError:
            return None
        return _user(record)

    async def active_users(self) -> list[User]:
        rows = self.db.rows(
            f"SELECT {_USER_COLUMNS} FROM users WHERE status = 'active' ORDER BY id"
        )
        return [User(**dict(r)) for r in rows]

    # --- categories ------------------------------------------------------------------------------

    async def list_categories(self) -> list[dict]:
        rows = self.db.rows(
            """
            SELECT c.name, c.description,
                   count(t.id) FILTER (WHERE t.status = 'confirmed') AS uses
            FROM categories c
            LEFT JOIN transactions t ON t.category_id = c.id
            GROUP BY c.id
            ORDER BY uses DESC, c.name
            """
        )
        return [dict(r) for r in rows]

    async def get_category(self, name: str) -> dict | None:
        row = self.db.row(
            """
            SELECT c.name, count(t.id) AS entries
            FROM categories c LEFT JOIN transactions t ON t.category_id = c.id
            WHERE c.slug = ?1 GROUP BY c.id
            """,
            normalize(name),
        )
        return dict(row) if row else None

    async def resolve_category(
        self, name: str, description: str | None = None
    ) -> tuple[int, str, bool]:
        """Find a category by name (case and accents ignored) or create it. -> (id, name, created)"""
        name = " ".join(name.split())
        slug = normalize(name)
        if not slug:
            raise StoreError("The category name cannot be empty.")
        created = self.db.row(
            "INSERT INTO categories (name, slug, description) VALUES (?1, ?2, ?3)"
            " ON CONFLICT (slug) DO NOTHING RETURNING id, name",
            name,
            slug,
            description,
        )
        if created is not None:
            return created["id"], created["name"], True
        existing = self.db.row("SELECT id, name FROM categories WHERE slug = ?1", slug)
        return existing["id"], existing["name"], False

    async def rename_category(self, current: str, new: str, description: str | None) -> dict:
        new = " ".join(new.split())
        with self.db.transaction():
            row = self.db.row("SELECT id FROM categories WHERE slug = ?1", normalize(current))
            if row is None:
                raise StoreError(f"Category {current!r} does not exist.")
            clash = self.db.value(
                "SELECT name FROM categories WHERE slug = ?1 AND id <> ?2",
                normalize(new),
                row["id"],
            )
            if clash:
                raise StoreError(
                    f"Category {clash!r} already exists. Use merge_categories to merge them."
                )
            self.db.run(
                "UPDATE categories SET name = ?2, slug = ?3, description = COALESCE(?4, description)"
                " WHERE id = ?1",
                row["id"],
                new,
                normalize(new),
                description,
            )
        return {"name": new}

    async def merge_categories(self, source: str, target: str) -> dict:
        with self.db.transaction():
            src = self.db.row("SELECT id, name FROM categories WHERE slug = ?1", normalize(source))
            dst = self.db.row("SELECT id, name FROM categories WHERE slug = ?1", normalize(target))
            if src is None or dst is None:
                missing = source if src is None else target
                raise StoreError(f"Category {missing!r} does not exist.")
            if src["id"] == dst["id"]:
                raise StoreError("Both names refer to the same category.")
            moved = self.db.run(
                "UPDATE transactions SET category_id = ?2, updated_at = now() WHERE category_id = ?1",
                src["id"],
                dst["id"],
            )
            self.db.run("DELETE FROM categories WHERE id = ?1", src["id"])
        return {"moved": moved, "into": dst["name"], "removed": src["name"]}

    # --- counterparties --------------------------------------------------------------------------

    def _counterparty(self, name: str | None) -> tuple[int | None, str | None]:
        """Find a counterparty by name (case and accents ignored) or create it. -> (id, name),
        or (None, None) when no name was given.

        The name it was first given is the one kept, so every entry with the same shop, company
        or person carries the same name and they add up to one history."""
        name = " ".join((name or "").split())
        slug = normalize(name)
        if not slug:
            return None, None
        # Looked up first: an insert that finds the name taken would still use up an id.
        found = self.db.row("SELECT id, name FROM counterparties WHERE slug = ?1", slug)
        if found is None:
            found = self.db.row(
                "INSERT INTO counterparties (name, slug) VALUES (?1, ?2) RETURNING id, name",
                name,
                slug,
            )
        return found["id"], found["name"]

    async def counterparty_habits(self, mentioned_in: str = "", limit: int = 40) -> list[dict]:
        """What the entries with each known counterparty have been, the most used first: the
        hint for filing the next entry with one of them.

        The `limit` most used are listed, and besides them every one whose name appears, as
        whole words, in `mentioned_in` (what the person wrote or sent), however seldom it was
        used. Only confirmed entries count: a deleted entry is nobody's history.
        -> [{"name", "entries", "uses": [{"kind", "category", "entries"}, ...]}, ...]
        """
        # Every entry has a counterparty, so this count is one pass over the confirmed entries.
        rows = self.db.rows(
            """
            SELECT p.id, p.name, p.slug, used.kind, c.name AS category, used.entries, used.latest
            FROM (
                SELECT counterparty_id, kind, category_id, count(*) AS entries, max(id) AS latest
                FROM transactions
                WHERE status = 'confirmed'
                GROUP BY counterparty_id, kind, category_id
            ) used
            JOIN counterparties p ON p.id = used.counterparty_id
            LEFT JOIN categories c ON c.id = used.category_id
            ORDER BY p.id, used.entries DESC, c.name
            """
        )
        habits: dict[int, dict] = {}
        for row in rows:
            habit = habits.setdefault(
                row["id"],
                {"name": row["name"], "slug": row["slug"], "entries": 0, "latest": 0, "uses": []},
            )
            habit["entries"] += row["entries"]
            habit["latest"] = max(habit["latest"], row["latest"])
            habit["uses"].append(
                {"kind": row["kind"], "category": row["category"], "entries": row["entries"]}
            )
        ranked = sorted(habits.values(), key=lambda h: (-h["entries"], -h["latest"]))
        said = _words(mentioned_in)

        def named(slug: str) -> bool:
            words = _words(slug)
            return len(words.strip()) >= 2 and words in said

        return [
            {"name": h["name"], "entries": h["entries"], "uses": h["uses"]}
            for position, h in enumerate(ranked)
            if position < limit or named(h["slug"])
        ]

    # --- transactions ----------------------------------------------------------------------------

    async def insert_transaction(self, **f: Any) -> dict:
        """Add an entry. `occurred_at` is when it happened; `input_at` is when it was reported
        (now, if not given). The entry's day is the household's calendar day of occurred_at.
        `counterparty` is a name: the known counterparty of that name, or a new one. Every
        entry has one. `document_lines` are the lines of the document `attachment_id` it was
        made from: they are marked as recorded in the same transaction."""
        occurred_at = self._local(f["occurred_at"])
        input_at = self._local(f.get("input_at") or datetime.now(self.tz))
        with self.db.transaction():
            counterparty_id, counterparty = self._counterparty(f.get("counterparty"))
            if counterparty_id is None:
                raise StoreError(
                    "An entry needs a counterparty: who was paid, or who paid. If it is not "
                    "known, ask the person before recording."
                )
            tx_id = self.db.value(
                """
                INSERT INTO transactions (kind, amount_cents, currency, occurred_at, occurred_on,
                                          input_at, description, counterparty_id, method, user_id,
                                          category_id, installments, notes, search, thread_id,
                                          attachment_id, created_by)
                VALUES (?1, ?2, ?3, ?4, ?5, ?6, ?7, ?8, ?9, ?10, ?11, ?12, ?13, ?14, ?15, ?16, ?17)
                RETURNING id
                """,
                f["kind"],
                _cents(f["amount"]),
                f["currency"],
                occurred_at,
                occurred_at[:10],
                input_at,
                f["description"],
                counterparty_id,
                f["method"],
                f.get("user_id"),
                f.get("category_id"),
                f.get("installments"),
                f.get("notes"),
                _search_text(f["description"], counterparty, f.get("notes")),
                f.get("thread_id"),
                f.get("attachment_id"),
                f.get("created_by"),
            )
            if f.get("document_lines"):
                self._settle_lines(f["attachment_id"], f["document_lines"], "recorded", tx_id)
        return self._tx(self.db.row(_TX_SELECT + " WHERE t.id = ?1", tx_id))

    async def get_transaction(self, tx_id: int) -> dict | None:
        row = self.db.row(_TX_SELECT + " WHERE t.id = ?1", tx_id)
        return self._tx(row) if row is not None else None

    def refuse_deleted(self, tx_id: int) -> None:
        """Raise StoreError if the entry is deleted. A deleted entry is not corrected: it would
        stay out of every total while the person is told it was updated."""
        if self.db.value("SELECT status FROM transactions WHERE id = ?1", tx_id) == "void":
            raise StoreError(
                f"Entry #{tx_id} is deleted, so it cannot be corrected. Nothing was changed. Tell "
                "the person that it is deleted and offer to restore it, in one ask_question with "
                "this transaction_id. If they accept, call restore_transaction and then make the "
                "correction again."
            )

    async def update_transaction(
        self,
        tx_id: int,
        changes: dict[str, Any],
        *,
        day: date | None = None,
        time: dt_time | None = None,
    ) -> dict | None:
        """Change columns of an entry; a deleted one is refused (see refuse_deleted).

        `day` and `time` (local) move when it happened; the one not given is kept, so "foi
        ontem" keeps the hour and "foi às 20h" keeps the day.
        `counterparty` among the changes is a name (looked up or created); it can be changed
        but not taken away."""
        changes = dict(changes)
        renamed = "counterparty" in changes
        new_counterparty = changes.pop("counterparty", None)
        unknown = set(changes) - set(_TX_COLUMNS)
        if unknown:
            raise ValueError(f"unknown transaction columns: {sorted(unknown)}")
        if "amount" in changes:
            changes["amount_cents"] = _cents(changes.pop("amount"))
        with self.db.transaction():
            self.refuse_deleted(tx_id)
            current = self.db.row(
                "SELECT t.description, p.name AS counterparty, t.notes, t.occurred_at"
                " FROM transactions t LEFT JOIN counterparties p ON p.id = t.counterparty_id"
                " WHERE t.id = ?1",
                tx_id,
            )
            if current is None:
                return None
            counterparty = current["counterparty"]
            if renamed:
                changes["counterparty_id"], counterparty = self._counterparty(new_counterparty)
                if counterparty is None:
                    raise StoreError(
                        "An entry cannot be left without a counterparty. Give the new one."
                    )
            if day is not None or time is not None:
                was = datetime.fromisoformat(current["occurred_at"])
                when = datetime.combine(day or was.date(), time or was.time())
                changes = {
                    **changes,
                    "occurred_at": f"{when:%Y-%m-%d %H:%M:%S}",
                    "occurred_on": when.date(),
                }
            search = _search_text(
                changes.get("description", current["description"]),
                counterparty,
                changes.get("notes", current["notes"]),
            )
            columns = list(changes)
            assignments = [f"{col} = ?{i}" for i, col in enumerate(columns, start=3)]
            self.db.run(
                "UPDATE transactions SET search = ?2, updated_at = now()"
                + "".join(f", {a}" for a in assignments)
                + " WHERE id = ?1",
                tx_id,
                search,
                *(changes[c] for c in columns),
            )
        return await self.get_transaction(tx_id)

    async def set_transaction_status(self, tx_id: int, status: str) -> dict | None:
        self.db.run(
            "UPDATE transactions SET status = ?2, updated_at = now() WHERE id = ?1", tx_id, status
        )
        return await self.get_transaction(tx_id)

    async def find_duplicates(
        self, kind: str, amount: Decimal, occurred_on: date, document: int | None = None
    ) -> list[dict]:
        """Entries of the same kind and amount, a day around `occurred_on`. For an entry read
        from a `document`, the ones that other lines of it already account for are not
        candidates: a statement lists each purchase once, and two equal lines are two."""
        rows = self.db.rows(
            _TX_SELECT + " WHERE t.status = 'confirmed' AND t.kind = ?1 AND t.amount_cents = ?2"
            " AND t.occurred_on BETWEEN ?3 AND ?4"
            " AND NOT EXISTS (SELECT 1 FROM document_lines l"
            "                 WHERE l.attachment_id = ?5 AND l.transaction_id = t.id)"
            " ORDER BY t.id DESC LIMIT 5",
            kind,
            _cents(amount),
            occurred_on - timedelta(days=1),
            occurred_on + timedelta(days=1),
            document,
        )
        return [self._tx(r) for r in rows]

    async def find_transactions(
        self,
        *,
        text: str | None = None,
        date_from: date | None = None,
        date_to: date | None = None,
        category: str | None = None,
        user_id: int | None = None,
        kind: str | None = None,
        method: str | None = None,
        include_void: bool = False,
        limit: int = 20,
    ) -> list[dict]:
        where: list[str] = []
        args: list[Any] = []

        def add(clause: str, value: Any) -> None:
            args.append(value)
            where.append(clause.format(n=len(args)))

        if not include_void:
            where.append("t.status = 'confirmed'")
        if text:
            add(
                "t.search LIKE '%' || ?{n} || '%' ESCAPE '\\'",
                normalize(text).replace("\\", "\\\\").replace("%", r"\%").replace("_", r"\_"),
            )
        if date_from:
            add("t.occurred_on >= ?{n}", date_from)
        if date_to:
            add("t.occurred_on <= ?{n}", date_to)
        if category:
            add("c.slug = ?{n}", normalize(category))
        if user_id is not None:
            add("t.user_id = ?{n}", user_id)
        if kind:
            add("t.kind = ?{n}", kind)
        if method:
            add("t.method = ?{n}", method)
        args.append(limit)
        rows = self.db.rows(
            _TX_SELECT
            + (" WHERE " + " AND ".join(where) if where else "")
            + f" ORDER BY t.occurred_at DESC, t.id DESC LIMIT ?{len(args)}",
            *args,
        )
        return [self._tx(r) for r in rows]

    async def latest_transactions(self, limit: int = 5) -> list[dict]:
        """The entries reported most recently, newest first. They stand in for the memory of
        closed threads: "foi 54, não 45" sent a minute later still finds its entry."""
        rows = self.db.rows(
            _TX_SELECT + " WHERE t.status = 'confirmed' ORDER BY t.id DESC LIMIT ?1", limit
        )
        return [self._tx(r) for r in rows]

    async def thread_transactions(self, thread_id: int) -> list[dict]:
        rows = self.db.rows(_TX_SELECT + " WHERE t.thread_id = ?1 ORDER BY t.id", thread_id)
        return [self._tx(r) for r in rows]

    async def thread_entries(self, thread_id: int) -> list[dict]:
        """The entries a thread was about, as they are now: the ones recorded in it and the
        ones it changed, deleted or restored (the audit log knows which)."""
        rows = self.db.rows(
            _TX_SELECT + " WHERE t.thread_id = ?1 OR t.id IN ("
            "SELECT json_extract(args, '$.transaction_id') FROM audit_log"
            " WHERE thread_id = ?1 AND ok = 1 AND tool IN"
            " ('update_transaction', 'delete_transaction', 'restore_transaction'))"
            " ORDER BY t.id",
            thread_id,
        )
        return [self._tx(r) for r in rows]

    # --- the queue -------------------------------------------------------------------------------

    async def enqueue(
        self, user_id: int, chat_id: int, tg_message_id: int | None, payload: dict
    ) -> int | None:
        """Put an inbound event in the queue. None if this message was already received."""
        return self.db.value(
            "INSERT INTO inbox (user_id, chat_id, tg_message_id, payload) VALUES (?1, ?2, ?3, ?4)"
            " ON CONFLICT (chat_id, tg_message_id) WHERE tg_message_id IS NOT NULL DO NOTHING"
            " RETURNING id",
            user_id,
            chat_id,
            tg_message_id,
            payload,
        )

    async def next_queued(self, user_id: int | None = None) -> dict | None:
        """The oldest queued event: of one person, or of anyone when no person is given."""
        row = self.db.row(
            "SELECT id, user_id, chat_id, tg_message_id, payload, thread_id, route, routed_by,"
            " message_id, received_at FROM inbox"
            " WHERE status = 'queued' AND (?1 IS NULL OR user_id = ?1)"
            " ORDER BY id LIMIT 1",
            user_id,
        )
        return dict(row) if row else None

    async def queued_users(self) -> list[int]:
        """The people with events in the queue, the one who has waited longest first."""
        rows = self.db.rows(
            "SELECT user_id FROM inbox WHERE status = 'queued' GROUP BY user_id ORDER BY min(id)"
        )
        return [r["user_id"] for r in rows]

    async def queued_count(self) -> int:
        return self.db.value("SELECT count(*) FROM inbox WHERE status = 'queued'")

    async def set_route(self, inbox_id: int, thread_id: int, route: str, routed_by: str) -> None:
        self.db.run(
            "UPDATE inbox SET thread_id = ?2, route = ?3, routed_by = ?4 WHERE id = ?1",
            inbox_id,
            thread_id,
            route,
            routed_by,
        )

    async def set_queued_message(self, inbox_id: int, message_id: int) -> None:
        self.db.run("UPDATE inbox SET message_id = ?2 WHERE id = ?1", inbox_id, message_id)

    async def finish_queued(self, inbox_id: int, status: str = "done") -> None:
        self.db.run(
            "UPDATE inbox SET status = ?2, finished_at = now() WHERE id = ?1", inbox_id, status
        )

    # --- threads ---------------------------------------------------------------------------------

    async def create_thread(self, user_id: int, chat_id: int) -> int:
        return self.db.value(
            "INSERT INTO threads (user_id, chat_id) VALUES (?1, ?2) RETURNING id", user_id, chat_id
        )

    # A thread a message can continue: nheww asked something in it and the waiting time was not
    # over at `at` (when the message arrived, however long it then sat in the queue). A thread
    # waiting for an authorization is not one of them: that answer goes through the gate.
    _WAITING = """
        t.status = 'open' AND t.waiting_until > {at}
        AND NOT EXISTS (SELECT 1 FROM authorizations a WHERE a.thread_id = t.id
                        AND a.status IN ('awaiting_key', 'awaiting_confirmation'))
    """

    async def waiting_thread_of(self, chat_id: int, tg_message_id: int, at: datetime) -> int | None:
        """The thread a chat message belongs to, if nheww is still waiting on that thread."""
        return self.db.value(
            "SELECT t.id FROM messages m JOIN threads t ON t.id = m.thread_id"
            " WHERE m.chat_id = ?1 AND m.tg_message_id = ?2 AND " + self._WAITING.format(at="?3"),
            chat_id,
            tg_message_id,
            at,
        )

    async def waiting_threads(self, user_id: int, at: datetime) -> list[dict]:
        """The threads in which nheww is waiting for this person, oldest first, each with how
        it started and the question that is pending."""
        rows = self.db.rows(
            """
            SELECT t.id,
                   (SELECT m.text FROM messages m
                    WHERE m.thread_id = t.id AND m.direction = 'in' ORDER BY m.id LIMIT 1) AS subject,
                   (SELECT q.text FROM questions q
                    WHERE q.thread_id = t.id AND q.status = 'open' ORDER BY q.id DESC LIMIT 1)
                       AS question,
                   (SELECT q.options FROM questions q
                    WHERE q.thread_id = t.id AND q.status = 'open' ORDER BY q.id DESC LIMIT 1)
                       AS options
            FROM threads t
            WHERE t.user_id = ?1 AND """
            + self._WAITING.format(at="?2")
            + " ORDER BY t.id",
            user_id,
            at,
        )
        return [dict(r) | {"options": _json(r["options"])} for r in rows]

    async def wait_on_thread(self, thread_id: int, until: datetime) -> None:
        self.db.run(
            "UPDATE threads SET status = 'open', waiting_until = ?2, closed_at = NULL WHERE id = ?1",
            thread_id,
            until,
        )

    async def resume_thread(self, thread_id: int) -> None:
        """The person came back: the thread is being worked on again and cannot expire now."""
        self.db.run(
            "UPDATE threads SET waiting_until = NULL WHERE id = ?1 AND status = 'open'", thread_id
        )

    async def clear_thread(self, thread_id: int) -> bool:
        """The subject is settled. The thread is never read again. False if it was not open."""
        closed = self.db.value(
            "UPDATE threads SET status = 'cleared', waiting_until = NULL, closed_at = now()"
            " WHERE id = ?1 AND status = 'open' RETURNING id",
            thread_id,
        )
        return closed is not None

    async def expire_threads(self, now: datetime) -> list[dict]:
        """Forget every thread whose waiting time is over, with its question and its pending
        authorization. Returns one row per forgotten thread, oldest first: the thread, its chat,
        until when it waited (`until`), whether an authorization was pending, the chat message
        of the last question that went unanswered (`tg_message_id`), and the chat messages whose
        buttons have to be taken away (`buttons`).

        A thread is kept while its person has a message in the queue: that message may be the
        answer, sent in time and still waiting for its turn (a long queue, or no credits)."""
        with self.db.transaction():
            expired = {
                r["id"]: {
                    "thread_id": r["id"],
                    "chat_id": r["chat_id"],
                    "until": parse_utc(r["waiting_until"]),
                    "authorization": False,
                    "tg_message_id": None,
                    "buttons": [],
                }
                for r in self.db.rows(
                    "UPDATE threads SET status = 'expired', closed_at = now()"
                    " WHERE status = 'open' AND waiting_until <= ?1"
                    " AND NOT EXISTS (SELECT 1 FROM inbox i"
                    "                 WHERE i.user_id = threads.user_id AND i.status = 'queued')"
                    " RETURNING id, chat_id, CAST(waiting_until AS TEXT) AS waiting_until",
                    now,
                )
            }
            if not expired:
                return []
            threads = sorted(expired)
            for r in self.db.rows(
                "UPDATE authorizations SET status = 'expired', decided_at = now()"
                f" WHERE thread_id {_IN_LIST.format(n=1)}"
                " AND status IN ('awaiting_key', 'awaiting_confirmation')"
                " RETURNING thread_id",
                threads,
            ):
                expired[r["thread_id"]]["authorization"] = True
            for r in self.db.rows(
                f"""
                SELECT q.thread_id, m.tg_message_id, json_array_length(q.options) > 0 AS buttons
                FROM questions q JOIN messages m ON m.id = q.message_id
                WHERE q.thread_id {_IN_LIST.format(n=1)} AND q.status = 'open'
                  AND m.tg_message_id IS NOT NULL
                ORDER BY q.id
                """,
                threads,
            ):
                gone = expired[r["thread_id"]]
                gone["tg_message_id"] = r["tg_message_id"]
                if r["buttons"]:
                    gone["buttons"].append(r["tg_message_id"])
            self.db.run(
                f"UPDATE questions SET status = 'expired' WHERE thread_id {_IN_LIST.format(n=1)}"
                " AND status = 'open'",
                threads,
            )
        return [expired[thread_id] for thread_id in threads]

    async def next_expiry(self) -> datetime | None:
        """When the next waiting thread is due to be forgotten; None when none is waiting."""
        ends = self.db.value("SELECT min(waiting_until) FROM threads WHERE status = 'open'")
        return parse_utc(ends) if ends is not None else None

    # --- messages, attachments -------------------------------------------------------------------

    async def add_message(
        self,
        *,
        thread_id: int,
        chat_id: int,
        direction: str,
        kind: str,
        tg_message_id: int | None = None,
        user_id: int | None = None,
        text: str | None = None,
        quoted: str | None = None,
    ) -> int:
        return self.db.value(
            "INSERT INTO messages (thread_id, chat_id, tg_message_id, direction, user_id, kind, text,"
            " quoted) VALUES (?1, ?2, ?3, ?4, ?5, ?6, ?7, ?8) RETURNING id",
            thread_id,
            chat_id,
            tg_message_id,
            direction,
            user_id,
            kind,
            text,
            quoted,
        )

    async def first_reply(self, thread_id: int) -> int | None:
        """The chat message that was the first thing nheww said in a thread (its id in the
        chat); None while nheww has said nothing in it."""
        return self.db.value(
            "SELECT tg_message_id FROM messages WHERE thread_id = ?1 AND direction = 'out'"
            " ORDER BY id LIMIT 1",
            thread_id,
        )

    async def add_attachment(
        self, message_id: int, kind: str, file_id: str, file_unique_id: str, extracted: str | None
    ) -> int:
        return self.db.value(
            "INSERT INTO attachments (message_id, kind, file_id, file_unique_id, extracted)"
            " VALUES (?1, ?2, ?3, ?4, ?5) RETURNING id",
            message_id,
            kind,
            file_id,
            file_unique_id,
            extracted,
        )

    async def get_attachment(self, attachment_id: int) -> dict | None:
        row = self.db.row(
            "SELECT a.id, a.kind, a.file_id, m.thread_id FROM attachments a"
            " JOIN messages m ON m.id = a.message_id WHERE a.id = ?1",
            attachment_id,
        )
        return dict(row) if row else None

    # --- documents: the PDFs, and the lines of the long ones --------------------------------------

    async def add_document(
        self,
        attachment_id: int,
        pages: int,
        beyond: list[int],
        blank: list[int],
        lines: Sequence[tuple[int, str]] = (),
    ) -> None:
        """Keep what was read of a PDF. `lines` (page, text) only when it is too long for one
        run: then each line is accounted for."""
        with self.db.transaction():
            self.db.run(
                "INSERT INTO documents (attachment_id, pages, beyond, blank)"
                " VALUES (?1, ?2, ?3, ?4)",
                attachment_id,
                pages,
                list(beyond),
                list(blank),
            )
            for number, (page, text) in enumerate(lines, start=1):
                self.db.run(
                    "INSERT INTO document_lines (attachment_id, line, page, text)"
                    " VALUES (?1, ?2, ?3, ?4)",
                    attachment_id,
                    number,
                    page,
                    text,
                )

    async def documents(
        self, *, message_id: int | None = None, thread_id: int | None = None
    ) -> list[Document]:
        """The PDFs of a message, or of a whole thread, oldest first."""
        return [
            Document(
                id=r["attachment_id"],
                pages=r["pages"],
                beyond=r["beyond"],
                blank=r["blank"],
                lines=[
                    Line(**dict(line))
                    for line in self.db.rows(
                        "SELECT line AS number, page, text, outcome, transaction_id AS entry, note"
                        " FROM document_lines WHERE attachment_id = ?1 ORDER BY line",
                        r["attachment_id"],
                    )
                ],
            )
            for r in self.db.rows(
                "SELECT d.* FROM documents d JOIN attachments a ON a.id = d.attachment_id"
                " JOIN messages m ON m.id = a.message_id"
                " WHERE m.id = ?1 OR m.thread_id = ?2 ORDER BY d.attachment_id",
                message_id,
                thread_id,
            )
        ]

    async def settle_lines(
        self,
        attachment_id: int,
        lines: Sequence[int],
        outcome: str,
        *,
        entry: int | None = None,
        note: str | None = None,
    ) -> None:
        with self.db.transaction():
            self._settle_lines(attachment_id, lines, outcome, entry, note)

    def _settle_lines(
        self,
        attachment_id: int,
        lines: Sequence[int],
        outcome: str,
        entry: int | None,
        note: str | None = None,
    ) -> None:
        """All of the lines, or none: a line that already belongs to an entry keeps it."""
        found = {
            r["line"]: r["transaction_id"]
            for r in self.db.rows(
                "SELECT line, transaction_id FROM document_lines WHERE attachment_id = ?1"
                f" AND line {_IN_LIST.format(n=2)}",
                attachment_id,
                list(lines),
            )
        }
        unknown = sorted(set(lines) - set(found))
        if unknown:
            raise StoreError(f"Attachment #{attachment_id} has no numbered lines {unknown}.")
        taken = {line: made for line, made in found.items() if made is not None}
        if taken:
            which = ", ".join(f"line {line} is entry #{made}" for line, made in taken.items())
            raise StoreError(f"Nothing was saved: {which} already. Leave those lines out.")
        self.db.run(
            "UPDATE document_lines SET outcome = ?3, transaction_id = ?4, note = ?5"
            f" WHERE attachment_id = ?1 AND line {_IN_LIST.format(n=2)}",
            attachment_id,
            list(lines),
            outcome,
            entry,
            note,
        )

    async def transactions_for_file(self, file_unique_id: str) -> list[int] | None:
        """None if this exact file was never sent before; else the live transactions made from it."""
        rows = self.db.rows(
            """
            SELECT t.id
            FROM attachments a
            JOIN messages m ON m.id = a.message_id
            LEFT JOIN transactions t ON t.thread_id = m.thread_id AND t.status = 'confirmed'
            WHERE a.file_unique_id = ?1
            """,
            file_unique_id,
        )
        if not rows:
            return None
        return sorted({r["id"] for r in rows if r["id"] is not None})

    async def thread_transcript(self, thread_id: int, limit: int = 30) -> list[dict]:
        """The last messages of a thread, oldest first, with attachments and question details.
        Notices about the thread itself (opened, closed) are not part of the conversation."""
        messages = self.db.rows(
            """
            SELECT * FROM (
                SELECT msg.id, msg.direction, msg.kind, msg.text, msg.quoted, u.name AS person,
                       q.options, q.transaction_id AS about, q.status AS question_status
                FROM messages msg
                LEFT JOIN users u ON u.id = msg.user_id
                LEFT JOIN questions q ON q.message_id = msg.id
                WHERE msg.thread_id = ?1 AND msg.kind <> 'notice'
                ORDER BY msg.id DESC
                LIMIT ?2
            ) recent ORDER BY id
            """,
            thread_id,
            limit,
        )
        attachments = self.db.rows(
            "SELECT a.id, a.message_id, a.kind, a.extracted FROM attachments a"
            " JOIN messages m ON m.id = a.message_id WHERE m.thread_id = ?1 ORDER BY a.id",
            thread_id,
        )
        documents = {
            document.id: document for document in await self.documents(thread_id=thread_id)
        }
        by_message: dict[int, list[dict]] = {}
        for a in attachments:
            by_message.setdefault(a["message_id"], []).append(
                dict(a) | {"document": documents.get(a["id"])}
            )
        return [
            dict(m) | {"options": _json(m["options"]), "attachments": by_message.get(m["id"], [])}
            for m in messages
        ]

    async def earlier_threads(self, thread_id: int, minutes: int, limit: int = 3) -> list[dict]:
        """The subjects a thread may be the follow-up of, oldest first, each with its `id`,
        its `status` and when it began (`created_at`). They are over, and the model would
        otherwise know nothing of them:

        - the subject of the message this thread's first message was a Telegram reply to,
          however old and however it ended (a reply to a message of a waiting subject
          continues that subject, and never gets here);
        - the same person's subjects that were settled up to `minutes` before that first
          message arrived, the `limit` most recent of them. Only settled ones: the person
          did not point at one that was forgotten for lack of an answer."""
        thread = self.db.row(
            "SELECT user_id, chat_id, created_at FROM threads WHERE id = ?1", thread_id
        )
        if thread is None:
            return []
        first = self.db.row(
            "SELECT payload, received_at FROM inbox WHERE thread_id = ?1 ORDER BY id LIMIT 1",
            thread_id,
        )
        found: dict[int, dict] = {}
        replied = (first["payload"] or {}).get("reply_to_message_id") if first else None
        if replied is not None:
            for row in self.db.rows(
                "SELECT DISTINCT t.id, t.status, t.created_at FROM messages m"
                " JOIN threads t ON t.id = m.thread_id"
                " WHERE m.chat_id = ?1 AND m.tg_message_id = ?2 AND t.id <> ?3"
                " AND t.status <> 'open'",
                thread["chat_id"],
                replied,
                thread_id,
            ):
                found[row["id"]] = dict(row)
        arrived = first["received_at"] if first else thread["created_at"]
        for row in self.db.rows(
            "SELECT id, status, created_at FROM threads WHERE user_id = ?1 AND id < ?2"
            " AND status = 'cleared' AND closed_at >= ?3 ORDER BY id DESC LIMIT ?4",
            thread["user_id"],
            thread_id,
            arrived - timedelta(minutes=minutes),
            limit,
        ):
            found[row["id"]] = dict(row)
        return [found[key] for key in sorted(found)]

    # --- questions -------------------------------------------------------------------------------

    _QUESTION_SELECT = """
        SELECT q.id, q.thread_id, q.text, q.options, q.status, q.transaction_id, q.asked_at,
               t.user_id, t.status AS thread_status, t.waiting_until, m.chat_id, m.tg_message_id
        FROM questions q
        JOIN threads t ON t.id = q.thread_id
        LEFT JOIN messages m ON m.id = q.message_id
    """

    async def add_question(
        self, thread_id: int, transaction_id: int | None, text: str, options: list[str]
    ) -> int:
        return self.db.value(
            "INSERT INTO questions (thread_id, transaction_id, text, options)"
            " VALUES (?1, ?2, ?3, ?4) RETURNING id",
            thread_id,
            transaction_id,
            text,
            list(options),
        )

    async def attach_question_message(self, question_id: int, message_id: int) -> None:
        self.db.run("UPDATE questions SET message_id = ?2 WHERE id = ?1", question_id, message_id)

    async def get_question(self, question_id: int) -> dict | None:
        row = self.db.row(self._QUESTION_SELECT + " WHERE q.id = ?1", question_id)
        return dict(row) if row else None

    async def open_questions(self, thread_id: int | None = None) -> list[dict]:
        if thread_id is None:
            rows = self.db.rows(self._QUESTION_SELECT + " WHERE q.status = 'open' ORDER BY q.id")
        else:
            rows = self.db.rows(
                self._QUESTION_SELECT
                + " WHERE q.status = 'open' AND q.thread_id = ?1 ORDER BY q.id",
                thread_id,
            )
        return [dict(r) for r in rows]

    async def answer_question(self, question_id: int, answer: str) -> bool:
        """Close an open question. False if it was already answered or has expired."""
        closed = self.db.value(
            "UPDATE questions SET status = 'answered', answer = ?2, answered_at = now()"
            " WHERE id = ?1 AND status = 'open' RETURNING id",
            question_id,
            answer,
        )
        return closed is not None

    # --- authorizations of destructive operations ------------------------------------------------

    async def add_authorization(
        self, thread_id: int, user_id: int, operations: list[dict], expires_at: datetime
    ) -> int:
        with self.db.transaction():
            # A request whose time ran out is over, even if the sweep has not marked it yet.
            self.db.run(
                "UPDATE authorizations SET status = 'expired', decided_at = now()"
                " WHERE user_id = ?1 AND status IN ('awaiting_key', 'awaiting_confirmation')"
                " AND expires_at <= now()",
                user_id,
            )
            return self.db.value(
                "INSERT INTO authorizations (thread_id, user_id, operations, expires_at)"
                " VALUES (?1, ?2, ?3, ?4) RETURNING id",
                thread_id,
                user_id,
                list(operations),
                expires_at,
            )

    async def pending_authorization(self, user_id: int, now: datetime) -> dict | None:
        """What this person is being asked to authorize right now, if anything."""
        row = self.db.row(
            "SELECT id, thread_id, user_id, operations, status, expires_at FROM authorizations"
            " WHERE user_id = ?1 AND status IN ('awaiting_key', 'awaiting_confirmation')"
            " AND expires_at > ?2",
            user_id,
            now,
        )
        return dict(row) if row else None

    async def advance_authorization(
        self, authorization_id: int, expected: str, status: str, expires_at: datetime | None = None
    ) -> bool:
        """Move a request from one step to the next. False if it was not at `expected`.
        `expires_at` gives the person a fresh waiting time for the next step."""
        moved = self.db.value(
            "UPDATE authorizations SET status = ?3, expires_at = COALESCE(?4, expires_at),"
            " decided_at = CASE WHEN ?3 = 'awaiting_confirmation' THEN NULL ELSE now() END"
            " WHERE id = ?1 AND status = ?2 RETURNING id",
            authorization_id,
            expected,
            status,
            expires_at,
        )
        return moved is not None

    # --- notes (the household's standing instructions) -------------------------------------------

    async def list_notes(self) -> list[dict]:
        return [dict(r) for r in self.db.rows("SELECT id, text FROM notes ORDER BY id")]

    async def get_note(self, note_id: int) -> dict | None:
        row = self.db.row("SELECT id, text FROM notes WHERE id = ?1", note_id)
        return dict(row) if row else None

    async def add_note(self, text: str, user_id: int | None) -> int:
        return self.db.value(
            "INSERT INTO notes (text, created_by) VALUES (?1, ?2) RETURNING id", text, user_id
        )

    async def delete_note(self, note_id: int) -> bool:
        return self.db.value("DELETE FROM notes WHERE id = ?1 RETURNING id", note_id) is not None

    # --- audit, usage, jobs ----------------------------------------------------------------------

    async def audit(
        self,
        thread_id: int | None,
        user_id: int | None,
        tool: str,
        args: Any,
        ok: bool,
        result: str,
    ) -> None:
        self.db.run(
            "INSERT INTO audit_log (thread_id, user_id, tool, args, ok, result)"
            " VALUES (?1, ?2, ?3, ?4, ?5, ?6)",
            thread_id,
            user_id,
            tool,
            json.dumps(args, ensure_ascii=False, default=str),
            int(ok),
            result[:2000],
        )

    async def add_run(
        self,
        thread_id: int,
        *,
        steps: int,
        tool_calls: int,
        prompt_tokens: int,
        completion_tokens: int,
        error: str | None,
    ) -> None:
        self.db.run(
            "INSERT INTO runs (thread_id, steps, tool_calls, prompt_tokens, completion_tokens, error)"
            " VALUES (?1, ?2, ?3, ?4, ?5, ?6)",
            thread_id,
            steps,
            tool_calls,
            prompt_tokens,
            completion_tokens,
            error,
        )

    async def runs_since(self, since: datetime) -> int:
        return self.db.value("SELECT count(*) FROM runs WHERE started_at >= ?1", since)

    async def job_key(self, name: str) -> str | None:
        return self.db.value("SELECT last_key FROM jobs WHERE name = ?1", name)

    async def set_job_key(self, name: str, key: str) -> None:
        self.db.run(
            "INSERT INTO jobs (name, last_key) VALUES (?1, ?2)"
            " ON CONFLICT (name) DO UPDATE SET last_key = excluded.last_key, ran_at = now()",
            name,
            key,
        )
