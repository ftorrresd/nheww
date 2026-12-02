"""Everything nheww reads and writes, as plain SQL. One method per question the bot asks."""

from __future__ import annotations

from datetime import date, datetime, timedelta
from datetime import time as dt_time
from decimal import Decimal
from typing import Any

import asyncpg

from .db import Database, jsonable
from .models import Member, Sender
from .text import normalize

# The shape of a transaction everywhere outside this module (tool results, prompts). The two
# timestamps leave here in local time: occurred_at as "date" + "time", input_at as one string.
_TX_SELECT = """
SELECT t.id, t.kind, t.amount, t.currency, t.occurred_on AS date, t.occurred_at, t.description,
       t.counterparty, t.method, m.name AS member, c.name AS category, t.installments, t.notes,
       t.status, t.attachment_id AS receipt, t.input_at
FROM transactions t
LEFT JOIN members m ON m.id = t.member_id
LEFT JOIN categories c ON c.id = t.category_id
"""

# Columns update_transaction may set directly. When an entry happened is changed through its
# `day` and `time` arguments instead, which keep occurred_at and occurred_on in step.
_TX_COLUMNS = (
    "kind",
    "amount",
    "currency",
    "description",
    "counterparty",
    "method",
    "member_id",
    "category_id",
    "installments",
    "notes",
    "attachment_id",
)


class StoreError(Exception):
    """A request that cannot be fulfilled; the message is written for the model, in English."""


def _search_text(description: str, counterparty: str | None, notes: str | None) -> str:
    return normalize(" ".join(part for part in (description, counterparty, notes) if part))


def _member(record: asyncpg.Record) -> Member:
    return Member(record["id"], record["telegram_id"], record["name"], record["username"])


class Store:
    def __init__(self, db: Database) -> None:
        self.db = db
        self.tz = db.tz  # the household's time zone: what "the day" of an entry means

    def _tx(self, record: asyncpg.Record) -> dict:
        out: dict[str, Any] = {}
        for key, value in record.items():
            if key == "occurred_at":
                out["time"] = f"{value.astimezone(self.tz):%H:%M}"
            elif key == "input_at":
                out[key] = f"{value.astimezone(self.tz):%Y-%m-%d %H:%M}"
            else:
                out[key] = jsonable(value)
        return out

    # --- members ---------------------------------------------------------------------------------

    async def upsert_member(self, sender: Sender) -> Member:
        record = await self.db.fetchrow(
            """
            INSERT INTO members (telegram_id, username, name) VALUES ($1, $2, $3)
            ON CONFLICT (telegram_id) DO UPDATE SET username = EXCLUDED.username, name = EXCLUDED.name
            RETURNING id, telegram_id, username, name
            """,
            sender.telegram_id,
            sender.username,
            sender.name,
        )
        return _member(record)

    async def list_members(self) -> list[Member]:
        rows = await self.db.fetch(
            "SELECT id, telegram_id, username, name FROM members ORDER BY id"
        )
        return [_member(r) for r in rows]

    # --- categories ------------------------------------------------------------------------------

    async def list_categories(self) -> list[dict]:
        rows = await self.db.fetch(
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

    async def resolve_category(
        self, name: str, description: str | None = None
    ) -> tuple[int, str, bool]:
        """Find a category by name (case and accents ignored) or create it. -> (id, name, created)"""
        name = " ".join(name.split())
        slug = normalize(name)
        if not slug:
            raise StoreError("The category name cannot be empty.")
        async with self.db.acquire() as conn:
            created = await conn.fetchrow(
                "INSERT INTO categories (name, slug, description) VALUES ($1, $2, $3)"
                " ON CONFLICT (slug) DO NOTHING RETURNING id, name",
                name,
                slug,
                description,
            )
            if created is not None:
                return created["id"], created["name"], True
            existing = await conn.fetchrow("SELECT id, name FROM categories WHERE slug = $1", slug)
            return existing["id"], existing["name"], False

    async def rename_category(self, current: str, new: str, description: str | None) -> dict:
        new = " ".join(new.split())
        async with self.db.acquire() as conn, conn.transaction():
            row = await conn.fetchrow(
                "SELECT id FROM categories WHERE slug = $1", normalize(current)
            )
            if row is None:
                raise StoreError(f"Category {current!r} does not exist.")
            clash = await conn.fetchval(
                "SELECT name FROM categories WHERE slug = $1 AND id <> $2",
                normalize(new),
                row["id"],
            )
            if clash:
                raise StoreError(
                    f"Category {clash!r} already exists. Use merge_categories to merge them."
                )
            await conn.execute(
                "UPDATE categories SET name = $2, slug = $3, description = COALESCE($4, description)"
                " WHERE id = $1",
                row["id"],
                new,
                normalize(new),
                description,
            )
        return {"name": new}

    async def merge_categories(self, source: str, target: str) -> dict:
        async with self.db.acquire() as conn, conn.transaction():
            src = await conn.fetchrow(
                "SELECT id, name FROM categories WHERE slug = $1", normalize(source)
            )
            dst = await conn.fetchrow(
                "SELECT id, name FROM categories WHERE slug = $1", normalize(target)
            )
            if src is None or dst is None:
                missing = source if src is None else target
                raise StoreError(f"Category {missing!r} does not exist.")
            if src["id"] == dst["id"]:
                raise StoreError("Both names refer to the same category.")
            moved = await conn.execute(
                "UPDATE transactions SET category_id = $2, updated_at = now() WHERE category_id = $1",
                src["id"],
                dst["id"],
            )
            await conn.execute("DELETE FROM categories WHERE id = $1", src["id"])
        return {"moved": int(moved.split()[-1]), "into": dst["name"], "removed": src["name"]}

    # --- transactions ----------------------------------------------------------------------------

    async def insert_transaction(self, **f: Any) -> dict:
        """Add an entry. `occurred_at` is when it happened; `input_at` is when it was reported
        (now, if not given). The entry's day is the household's calendar day of occurred_at."""
        occurred_at: datetime = f["occurred_at"]
        tx_id = await self.db.fetchval(
            """
            INSERT INTO transactions (kind, amount, currency, occurred_at, occurred_on, input_at,
                                      description, counterparty, method, member_id, category_id,
                                      installments, notes, search, thread_id, attachment_id,
                                      created_by)
            VALUES ($1, $2, $3, $4, $5, COALESCE($6, now()), $7, $8, $9, $10, $11, $12, $13, $14,
                    $15, $16, $17)
            RETURNING id
            """,
            f["kind"],
            f["amount"],
            f["currency"],
            occurred_at,
            occurred_at.astimezone(self.tz).date(),
            f.get("input_at"),
            f["description"],
            f.get("counterparty"),
            f["method"],
            f.get("member_id"),
            f.get("category_id"),
            f.get("installments"),
            f.get("notes"),
            _search_text(f["description"], f.get("counterparty"), f.get("notes")),
            f.get("thread_id"),
            f.get("attachment_id"),
            f.get("created_by"),
        )
        return self._tx(await self.db.fetchrow(_TX_SELECT + " WHERE t.id = $1", tx_id))

    async def get_transaction(self, tx_id: int) -> dict | None:
        row = await self.db.fetchrow(_TX_SELECT + " WHERE t.id = $1", tx_id)
        return self._tx(row) if row is not None else None

    async def update_transaction(
        self,
        tx_id: int,
        changes: dict[str, Any],
        *,
        day: date | None = None,
        time: dt_time | None = None,
    ) -> dict | None:
        """Change columns of an entry. `day` and `time` (local) move when it happened; the one
        not given is kept, so "foi ontem" keeps the hour and "foi às 20h" keeps the day."""
        unknown = set(changes) - set(_TX_COLUMNS)
        if unknown:
            raise ValueError(f"unknown transaction columns: {sorted(unknown)}")
        async with self.db.acquire() as conn, conn.transaction():
            current = await conn.fetchrow(
                "SELECT description, counterparty, notes, occurred_at FROM transactions"
                " WHERE id = $1 FOR UPDATE",
                tx_id,
            )
            if current is None:
                return None
            if day is not None or time is not None:
                was = current["occurred_at"].astimezone(self.tz)
                when = datetime.combine(day or was.date(), time or was.time(), tzinfo=self.tz)
                changes = {**changes, "occurred_at": when, "occurred_on": when.date()}
            search = _search_text(
                changes.get("description", current["description"]),
                changes.get("counterparty", current["counterparty"]),
                changes.get("notes", current["notes"]),
            )
            columns = list(changes)
            assignments = [f"{col} = ${i}" for i, col in enumerate(columns, start=3)]
            await conn.execute(
                "UPDATE transactions SET search = $2, updated_at = now()"
                + "".join(f", {a}" for a in assignments)
                + " WHERE id = $1",
                tx_id,
                search,
                *(changes[c] for c in columns),
            )
        return await self.get_transaction(tx_id)

    async def set_transaction_status(self, tx_id: int, status: str) -> dict | None:
        await self.db.execute(
            "UPDATE transactions SET status = $2, updated_at = now() WHERE id = $1", tx_id, status
        )
        return await self.get_transaction(tx_id)

    async def find_duplicates(self, kind: str, amount: Decimal, occurred_on: date) -> list[dict]:
        rows = await self.db.fetch(
            _TX_SELECT + " WHERE t.status = 'confirmed' AND t.kind = $1 AND t.amount = $2"
            " AND t.occurred_on BETWEEN $3 AND $4 ORDER BY t.id DESC LIMIT 5",
            kind,
            amount,
            occurred_on - timedelta(days=1),
            occurred_on + timedelta(days=1),
        )
        return [self._tx(r) for r in rows]

    async def find_transactions(
        self,
        *,
        text: str | None = None,
        date_from: date | None = None,
        date_to: date | None = None,
        category: str | None = None,
        member_id: int | None = None,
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
                "t.search LIKE '%' || ${n} || '%'",
                normalize(text).replace("%", r"\%").replace("_", r"\_"),
            )
        if date_from:
            add("t.occurred_on >= ${n}", date_from)
        if date_to:
            add("t.occurred_on <= ${n}", date_to)
        if category:
            add("c.slug = ${n}", normalize(category))
        if member_id is not None:
            add("t.member_id = ${n}", member_id)
        if kind:
            add("t.kind = ${n}", kind)
        if method:
            add("t.method = ${n}", method)
        args.append(limit)
        rows = await self.db.fetch(
            _TX_SELECT
            + (" WHERE " + " AND ".join(where) if where else "")
            + f" ORDER BY t.occurred_at DESC, t.id DESC LIMIT ${len(args)}",
            *args,
        )
        return [self._tx(r) for r in rows]

    async def thread_transactions(self, thread_id: int) -> list[dict]:
        rows = await self.db.fetch(_TX_SELECT + " WHERE t.thread_id = $1 ORDER BY t.id", thread_id)
        return [self._tx(r) for r in rows]

    # --- threads, messages, attachments ----------------------------------------------------------

    async def create_thread(self, chat_id: int) -> int:
        return await self.db.fetchval(
            "INSERT INTO threads (chat_id) VALUES ($1) RETURNING id", chat_id
        )

    async def message_exists(self, chat_id: int, tg_message_id: int) -> bool:
        return await self.db.fetchval(
            "SELECT EXISTS (SELECT 1 FROM messages WHERE chat_id = $1 AND tg_message_id = $2)",
            chat_id,
            tg_message_id,
        )

    async def thread_of(self, chat_id: int, tg_message_id: int) -> int | None:
        return await self.db.fetchval(
            "SELECT thread_id FROM messages WHERE chat_id = $1 AND tg_message_id = $2",
            chat_id,
            tg_message_id,
        )

    async def recent_thread(self, chat_id: int, since: datetime) -> int | None:
        """The thread of the chat's latest message, if that message is not older than `since`."""
        return await self.db.fetchval(
            """
            SELECT thread_id FROM (
                SELECT thread_id, created_at FROM messages
                WHERE chat_id = $1 ORDER BY id DESC LIMIT 1
            ) latest WHERE created_at >= $2
            """,
            chat_id,
            since,
        )

    async def add_message(
        self,
        *,
        thread_id: int,
        chat_id: int,
        direction: str,
        kind: str,
        tg_message_id: int | None = None,
        member_id: int | None = None,
        text: str | None = None,
        quoted: str | None = None,
    ) -> int:
        return await self.db.fetchval(
            "INSERT INTO messages (thread_id, chat_id, tg_message_id, direction, member_id, kind, text,"
            " quoted) VALUES ($1, $2, $3, $4, $5, $6, $7, $8) RETURNING id",
            thread_id,
            chat_id,
            tg_message_id,
            direction,
            member_id,
            kind,
            text,
            quoted,
        )

    async def add_attachment(
        self, message_id: int, kind: str, file_id: str, file_unique_id: str, extracted: str | None
    ) -> int:
        return await self.db.fetchval(
            "INSERT INTO attachments (message_id, kind, file_id, file_unique_id, extracted)"
            " VALUES ($1, $2, $3, $4, $5) RETURNING id",
            message_id,
            kind,
            file_id,
            file_unique_id,
            extracted,
        )

    async def get_attachment(self, attachment_id: int) -> dict | None:
        row = await self.db.fetchrow(
            "SELECT a.id, a.kind, a.file_id, m.thread_id FROM attachments a"
            " JOIN messages m ON m.id = a.message_id WHERE a.id = $1",
            attachment_id,
        )
        return dict(row) if row else None

    async def transactions_for_file(self, file_unique_id: str) -> list[int] | None:
        """None if this exact file was never sent before; else the live transactions made from it."""
        rows = await self.db.fetch(
            """
            SELECT t.id
            FROM attachments a
            JOIN messages m ON m.id = a.message_id
            LEFT JOIN transactions t ON t.thread_id = m.thread_id AND t.status = 'confirmed'
            WHERE a.file_unique_id = $1
            """,
            file_unique_id,
        )
        if not rows:
            return None
        return sorted({r["id"] for r in rows if r["id"] is not None})

    async def thread_transcript(self, thread_id: int, limit: int = 30) -> list[dict]:
        """The last messages of a thread, oldest first, with attachments and question details."""
        async with self.db.acquire() as conn:
            messages = await conn.fetch(
                """
                SELECT * FROM (
                    SELECT msg.id, msg.direction, msg.kind, msg.text, msg.quoted, mem.name AS member,
                           q.options, q.transaction_id AS about, q.status AS question_status
                    FROM messages msg
                    LEFT JOIN members mem ON mem.id = msg.member_id
                    LEFT JOIN questions q ON q.message_id = msg.id
                    WHERE msg.thread_id = $1
                    ORDER BY msg.id DESC
                    LIMIT $2
                ) recent ORDER BY id
                """,
                thread_id,
                limit,
            )
            attachments = await conn.fetch(
                "SELECT a.id, a.message_id, a.kind, a.extracted FROM attachments a"
                " JOIN messages m ON m.id = a.message_id WHERE m.thread_id = $1 ORDER BY a.id",
                thread_id,
            )
        by_message: dict[int, list[dict]] = {}
        for a in attachments:
            by_message.setdefault(a["message_id"], []).append(dict(a))
        return [dict(m) | {"attachments": by_message.get(m["id"], [])} for m in messages]

    async def thread_attachment_ids(self, thread_id: int) -> list[int]:
        rows = await self.db.fetch(
            "SELECT a.id FROM attachments a JOIN messages m ON m.id = a.message_id"
            " WHERE m.thread_id = $1 AND a.kind IN ('image', 'pdf') ORDER BY a.id",
            thread_id,
        )
        return [r["id"] for r in rows]

    # --- questions -------------------------------------------------------------------------------

    _QUESTION_SELECT = """
        SELECT q.id, q.thread_id, q.text, q.options, q.status, q.transaction_id, q.asked_at,
               q.reminded_at, q.to_member_id, m.chat_id, m.tg_message_id
        FROM questions q
        LEFT JOIN messages m ON m.id = q.message_id
    """

    async def add_question(
        self,
        thread_id: int,
        to_member_id: int | None,
        transaction_id: int | None,
        text: str,
        options: list[str],
    ) -> int:
        return await self.db.fetchval(
            "INSERT INTO questions (thread_id, to_member_id, transaction_id, text, options)"
            " VALUES ($1, $2, $3, $4, $5) RETURNING id",
            thread_id,
            to_member_id,
            transaction_id,
            text,
            options,
        )

    async def attach_question_message(self, question_id: int, message_id: int) -> None:
        await self.db.execute(
            "UPDATE questions SET message_id = $2 WHERE id = $1", question_id, message_id
        )

    async def get_question(self, question_id: int) -> dict | None:
        row = await self.db.fetchrow(self._QUESTION_SELECT + " WHERE q.id = $1", question_id)
        return dict(row) if row else None

    async def open_questions(self, thread_id: int | None = None) -> list[dict]:
        if thread_id is None:
            rows = await self.db.fetch(
                self._QUESTION_SELECT + " WHERE q.status = 'open' ORDER BY q.asked_at"
            )
        else:
            rows = await self.db.fetch(
                self._QUESTION_SELECT
                + " WHERE q.status = 'open' AND q.thread_id = $1 ORDER BY q.id",
                thread_id,
            )
        return [dict(r) for r in rows]

    async def answer_question(self, question_id: int, answer: str, member_id: int | None) -> bool:
        """Close an open question. False if someone else already answered it."""
        closed = await self.db.fetchval(
            "UPDATE questions SET status = 'answered', answer = $2, answered_by = $3,"
            " answered_at = now() WHERE id = $1 AND status = 'open' RETURNING id",
            question_id,
            answer,
            member_id,
        )
        return closed is not None

    async def mark_reminded(self, question_id: int) -> None:
        await self.db.execute("UPDATE questions SET reminded_at = now() WHERE id = $1", question_id)

    async def expire_question(self, question_id: int) -> None:
        await self.db.execute(
            "UPDATE questions SET status = 'expired' WHERE id = $1 AND status = 'open'", question_id
        )

    # --- notes (the household's standing instructions) -------------------------------------------

    async def list_notes(self) -> list[dict]:
        return [dict(r) for r in await self.db.fetch("SELECT id, text FROM notes ORDER BY id")]

    async def add_note(self, text: str, member_id: int | None) -> int:
        return await self.db.fetchval(
            "INSERT INTO notes (text, created_by) VALUES ($1, $2) RETURNING id", text, member_id
        )

    async def delete_note(self, note_id: int) -> bool:
        return (
            await self.db.fetchval("DELETE FROM notes WHERE id = $1 RETURNING id", note_id)
            is not None
        )

    # --- audit, usage, jobs ----------------------------------------------------------------------

    async def audit(
        self,
        thread_id: int | None,
        member_id: int | None,
        tool: str,
        args: Any,
        ok: bool,
        result: str,
    ) -> None:
        await self.db.execute(
            "INSERT INTO audit_log (thread_id, member_id, tool, args, ok, result)"
            " VALUES ($1, $2, $3, $4, $5, $6)",
            thread_id,
            member_id,
            tool,
            args,
            ok,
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
        await self.db.execute(
            "INSERT INTO runs (thread_id, steps, tool_calls, prompt_tokens, completion_tokens, error)"
            " VALUES ($1, $2, $3, $4, $5, $6)",
            thread_id,
            steps,
            tool_calls,
            prompt_tokens,
            completion_tokens,
            error,
        )

    async def runs_since(self, since: datetime) -> int:
        return await self.db.fetchval("SELECT count(*) FROM runs WHERE started_at >= $1", since)

    async def job_key(self, name: str) -> str | None:
        return await self.db.fetchval("SELECT last_key FROM jobs WHERE name = $1", name)

    async def set_job_key(self, name: str, key: str) -> None:
        await self.db.execute(
            "INSERT INTO jobs (name, last_key) VALUES ($1, $2)"
            " ON CONFLICT (name) DO UPDATE SET last_key = EXCLUDED.last_key, ran_at = now()",
            name,
            key,
        )
