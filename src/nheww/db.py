"""Postgres access: connection pool, migrations and the guarded read-only query runner."""

from __future__ import annotations

import asyncio
import json
import logging
import re
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from datetime import date, datetime, tzinfo
from decimal import Decimal
from importlib import resources
from typing import Any
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit
from zoneinfo import ZoneInfo

import asyncpg

log = logging.getLogger(__name__)

# libpq options asyncpg does not understand; Neon's console adds channel_binding to its URLs.
_LIBPQ_ONLY = {"channel_binding", "gssencmode", "options"}
_MIGRATION_LOCK = 7453001
_CONNECT_ERRORS = (
    OSError,
    asyncio.TimeoutError,
    asyncpg.PostgresConnectionError,
    asyncpg.CannotConnectNowError,
)


def normalize_dsn(dsn: str) -> str:
    """Make a pasted connection string (Neon, Supabase, plain libpq) usable by asyncpg."""
    parts = urlsplit(dsn.strip())
    query = [(k, v) for k, v in parse_qsl(parts.query) if k not in _LIBPQ_ONLY]
    scheme = "postgresql" if parts.scheme in ("postgres", "postgresql") else parts.scheme
    return urlunsplit((scheme, parts.netloc, parts.path, urlencode(query), ""))


def jsonable(value: Any, tz: tzinfo | None = None) -> Any:
    """Convert a Postgres value into something json.dumps accepts, without losing cents.

    Postgres hands timestamps back in UTC; with `tz` they are shown in that time zone instead.
    """
    if isinstance(value, Decimal):
        return str(value)
    if isinstance(value, datetime):
        local = value.astimezone(tz) if tz is not None and value.tzinfo is not None else value
        return local.isoformat(sep=" ", timespec="seconds")
    if isinstance(value, date):
        return value.isoformat()
    if isinstance(value, dict):
        return {k: jsonable(v, tz) for k, v in value.items()}
    if isinstance(value, list | tuple):
        return [jsonable(v, tz) for v in value]
    if isinstance(value, bytes | memoryview):
        return "<binary>"
    if value is None or isinstance(value, str | int | float | bool):
        return value
    return str(value)


async def _init_connection(conn: asyncpg.Connection) -> None:
    await conn.set_type_codec("jsonb", encoder=json.dumps, decoder=json.loads, schema="pg_catalog")


class QueryRejected(Exception):
    """A report query that was refused or failed; the message is safe to show the model."""


class Database:
    """A small pool tuned for a serverless Postgres that scales to zero (Neon).

    Idle connections are closed after a minute, so nothing keeps the database awake between
    messages, and a connection that arrives while the database is waking up is retried.

    `timezone` is the household's. Migrations and report queries run with it as the session
    time zone, so "today" and the time of day mean what they mean at home, not in UTC.
    """

    def __init__(self, dsn: str, timezone: str = "UTC") -> None:
        self._dsn = normalize_dsn(dsn)
        self._pool: asyncpg.Pool | None = None
        self.timezone = timezone
        self.tz = ZoneInfo(timezone)

    async def _use_local_time(self, conn: asyncpg.Connection) -> None:
        """Set the time zone for the current transaction only (safe behind a pooler)."""
        await conn.execute("SELECT set_config('TimeZone', $1, true)", self.timezone)

    async def connect(self) -> None:
        self._pool = await asyncpg.create_pool(
            self._dsn,
            min_size=0,
            max_size=4,
            max_inactive_connection_lifetime=60,
            command_timeout=30,
            statement_cache_size=0,  # safe behind a transaction-mode pooler
            init=_init_connection,
        )

    async def close(self) -> None:
        if self._pool is not None:
            await self._pool.close()
            self._pool = None

    @asynccontextmanager
    async def acquire(self) -> AsyncIterator[asyncpg.Connection]:
        if self._pool is None:
            raise RuntimeError("Database.connect() was not called")
        conn = None
        for attempt in range(3):
            try:
                conn = await self._pool.acquire(timeout=20)
                break
            except _CONNECT_ERRORS as exc:
                if attempt == 2:
                    raise
                log.warning("database not reachable yet (%s), retrying", exc)
                await asyncio.sleep(1 + attempt)
        try:
            yield conn
        finally:
            await self._pool.release(conn)

    async def fetch(self, sql: str, *args: Any) -> list[asyncpg.Record]:
        async with self.acquire() as conn:
            return await conn.fetch(sql, *args)

    async def fetchrow(self, sql: str, *args: Any) -> asyncpg.Record | None:
        async with self.acquire() as conn:
            return await conn.fetchrow(sql, *args)

    async def fetchval(self, sql: str, *args: Any) -> Any:
        async with self.acquire() as conn:
            return await conn.fetchval(sql, *args)

    async def execute(self, sql: str, *args: Any) -> str:
        async with self.acquire() as conn:
            return await conn.execute(sql, *args)

    async def migrate(self) -> list[str]:
        """Apply pending migrations/*.sql in name order; returns the ones applied now."""
        folder = resources.files("nheww").joinpath("migrations")
        scripts = sorted(
            (f for f in folder.iterdir() if f.name.endswith(".sql")), key=lambda f: f.name
        )
        applied: list[str] = []
        async with self.acquire() as conn, conn.transaction():
            await conn.execute("SELECT pg_advisory_xact_lock($1)", _MIGRATION_LOCK)
            await self._use_local_time(conn)
            await conn.execute(
                "CREATE TABLE IF NOT EXISTS schema_migrations ("
                " version text PRIMARY KEY, applied_at timestamptz NOT NULL DEFAULT now())"
            )
            done = {r["version"] for r in await conn.fetch("SELECT version FROM schema_migrations")}
            for script in scripts:
                if script.name in done:
                    continue
                await conn.execute(script.read_text(encoding="utf-8"))
                await conn.execute(
                    "INSERT INTO schema_migrations (version) VALUES ($1)", script.name
                )
                applied.append(script.name)
        if applied:
            log.info("applied migrations: %s", ", ".join(applied))
        return applied

    async def query_readonly(self, sql: str, *, limit: int = 200, timeout_ms: int = 4000) -> dict:
        """Run one model-written SELECT and return at most `limit` rows.

        The database enforces the safety, not string inspection:
        - the transaction is READ ONLY, and Postgres refuses to turn that off from inside it;
        - the statement is prepared, which rejects more than one statement per call;
        - statement_timeout stops runaway queries; the cursor stops oversized results;
        - the transaction is always rolled back.

        The query runs in the household's time zone and timestamps come back in it, so
        current_date, now() and the hour of an entry are local.
        """
        statement = sql.strip().rstrip(";").strip()
        if not re.match(r"(?is)^\s*(select|with)\b", statement):
            raise QueryRejected("Read-only queries only: the query must start with SELECT or WITH.")
        async with self.acquire() as conn:
            tx = conn.transaction(readonly=True)
            await tx.start()
            try:
                await conn.execute(f"SET LOCAL statement_timeout = {int(timeout_ms)}")
                await self._use_local_time(conn)
                prepared = await conn.prepare(statement)
                columns = [attr.name for attr in prepared.get_attributes()]
                cursor = await prepared.cursor()
                records = await cursor.fetch(limit + 1)
            except asyncpg.QueryCanceledError as exc:
                raise QueryRejected(
                    "The query took too long and was cancelled. Simplify it."
                ) from exc
            except asyncpg.PostgresError as exc:
                raise QueryRejected(f"Postgres error: {exc}") from exc
            finally:
                await tx.rollback()
        return {
            "columns": columns,
            "rows": [[jsonable(v, self.tz) for v in record.values()] for record in records[:limit]],
            "truncated": len(records) > limit,
        }
