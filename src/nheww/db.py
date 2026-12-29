"""The database: one SQLite file, its upgrade to the schema of this version of nheww, the
read-only runner for the queries the model writes, and backups.

Concurrency, which SQLite leaves to its users:
  - One process. The program (`nheww run`) claims the database file with an OS lock
    and keeps it while it runs; a second one on the same file refuses to start instead of
    working the same queue twice. Other processes may still read and write it briefly: a
    backup, a SQL prompt, a script.
  - One connection, in the event loop, synchronously. A query on a household's database takes
    microseconds to a few milliseconds, far less than handing it to a thread would cost, and it
    keeps every store method atomic with respect to the event loop: nothing else runs between
    its statements, because nothing in it awaits. The connection refuses to be used from any
    other thread.
  - Transactions belong to one task. While one is open, a statement from another task (which
    could only get in if the first awaited inside its transaction) raises instead of quietly
    becoming part of it. `BEGIN IMMEDIATE` takes the write lock at once, so two writers never
    deadlock upgrading a read.
  - WAL. Readers never wait for the writer, nor the writer for them. A write that finds
    another process writing waits up to BUSY_TIMEOUT_MS for it.
  - Two things run in a thread on a connection of their own: the queries the model writes
    (they can be slow, and they must not be able to write) and backups.

Types. SQLite stores text, numbers and blobs; this module teaches the sqlite3 driver the rest:
  - an aware datetime is written as UTC text, 'YYYY-MM-DD HH:MM:SS.ffffff', the same form as
    the schema's defaults and the now() function registered here, so that comparing two of
    them as text compares the moments; a column declared TIMESTAMP is read back as an aware
    datetime in UTC;
  - a date is written as 'YYYY-MM-DD'; a column declared DATE is read back as a date;
  - a dict or a list is written as JSON text; a column declared JSON is read back parsed.
Times that belong to the household's wall clock (when an entry happened, when it was reported)
are not datetimes here: the store writes them as local text itself.
"""

from __future__ import annotations

import asyncio
import fcntl
import json
import logging
import re
import sqlite3
import time
from calendar import monthrange
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from functools import lru_cache
from pathlib import Path
from typing import Any
from urllib.parse import quote
from zoneinfo import ZoneInfo

from .migrations import FOLDER, Migration, load
from .text import normalize

log = logging.getLogger(__name__)

BUSY_TIMEOUT_MS = 5000  # how long a write waits for another process holding the file


# What a lançamento counts for, by its `kind`, in whichever unit {amount} is in: the rule behind every
# figure, those of money.py and those the model works out with SQL. A transfer counts for nothing. An
# estorno ('refund') is spending taken back: what was spent can be less than nothing.
COUNTS = "kind IN ('expense', 'income', 'refund')"
SPENT = "CASE kind WHEN 'expense' THEN {amount} WHEN 'refund' THEN -{amount} ELSE 0 END"
RECEIVED = "CASE kind WHEN 'income' THEN {amount} ELSE 0 END"
# In the ledger the model queries, which has no period to go by: what is on a day after this month (a
# parcela, as a rule) is neither yet, but `coming`.
_SO_FAR = "CASE WHEN occurred_on <= month_end() THEN {counted} ELSE 0 END"
_COMING = "CASE WHEN occurred_on > month_end() THEN {counted} ELSE 0 END"


def utc_text(moment: datetime) -> str:
    """An aware datetime as the text a TIMESTAMP column holds."""
    if moment.tzinfo is None:
        raise ValueError(f"naive datetime {moment!r}: a moment needs its time zone")
    return f"{moment.astimezone(UTC):%Y-%m-%d %H:%M:%S.%f}"


def parse_utc(text: str | bytes) -> datetime:
    """The text of a TIMESTAMP column as an aware datetime in UTC."""
    if isinstance(text, bytes):
        text = text.decode()
    return datetime.fromisoformat(text).replace(tzinfo=UTC)


sqlite3.register_adapter(datetime, utc_text)
sqlite3.register_adapter(date, date.isoformat)
sqlite3.register_adapter(dict, lambda value: json.dumps(value, ensure_ascii=False))
sqlite3.register_adapter(list, lambda value: json.dumps(value, ensure_ascii=False))
sqlite3.register_adapter(Decimal, str)
sqlite3.register_converter("TIMESTAMP", parse_utc)
sqlite3.register_converter("DATE", lambda raw: date.fromisoformat(raw.decode()))
sqlite3.register_converter("JSON", json.loads)


def jsonable(value: Any, tz: Any = None) -> Any:
    """Convert a database value into something json.dumps accepts, without losing cents.

    Floats are rounded to 6 decimals: sums of amounts come back with binary noise
    (428311.86000000004) that means nothing and would only confuse the model. A datetime is
    shown in `tz` when one is given.
    """
    if isinstance(value, bool):
        return value
    if isinstance(value, float):
        return round(value, 6)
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
    if value is None or isinstance(value, str | int):
        return value
    return str(value)


class QueryRejected(Exception):
    """A report query that was refused or failed; the message is safe to show the model."""


class SchemaMismatch(RuntimeError):
    """This version of nheww cannot use the database: a newer one made it, or one from before
    there were migrations. Nothing in it was changed."""


class MigrationFailed(RuntimeError):
    """The database could not be upgraded, and is as it was before the attempt."""


def _no_transaction_control(action: int, *_: Any) -> int:
    return sqlite3.SQLITE_DENY if action == sqlite3.SQLITE_TRANSACTION else sqlite3.SQLITE_OK


# The SQL in this program numbers its parameters (?1, ?2, ?1 again), which reads better than a
# row of question marks and lets one value be used twice. Python's sqlite3 module binds a
# sequence of values only to plain "?" (numbered ones with a sequence stop working in Python
# 3.14), so each statement is rewritten once: "?n" -> "?", and the values put in that order.
# No SQL in this program has "?" followed by a digit inside a string literal.
_NUMBERED = re.compile(r"\?(\d+)")


@lru_cache(maxsize=1024)
def _positional(sql: str) -> tuple[str, tuple[int, ...]]:
    return _NUMBERED.sub("?", sql), tuple(int(n) - 1 for n in _NUMBERED.findall(sql))


def _bind(sql: str, args: tuple[Any, ...]) -> tuple[str, tuple[Any, ...]]:
    text, order = _positional(sql)
    return (text, tuple(args[i] for i in order)) if order else (sql, args)


# What a model-written query may make SQLite do: read the ledger, call functions, select, recurse
# in a WITH. Anything else (read the catalogue, write, create, attach a file, change a setting)
# is refused by SQLite before the statement runs.
_QUERY_ACTIONS = {
    sqlite3.SQLITE_SELECT,
    sqlite3.SQLITE_FUNCTION,
    getattr(sqlite3, "SQLITE_RECURSIVE", 33),
}


def _ledger_only(action: int, table: str | None, column: str | None, *_: Any) -> int:
    """The authorizer of the model's queries, on a connection that holds only the ledger."""
    if action == sqlite3.SQLITE_READ:
        # A table read without naming a column, as in count(*), comes with an empty column and
        # the name as the query wrote it, which may be that of a WITH. No other table is there
        # to be counted, only what SQLite itself provides.
        allowed = table == "ledger" or (
            not column and not (table or "").lower().startswith(("sqlite_", "pragma_"))
        )
    else:
        allowed = action in _QUERY_ACTIONS
    return sqlite3.SQLITE_OK if allowed else sqlite3.SQLITE_DENY


def _task() -> asyncio.Task | None:
    """The task running now; None outside an event loop."""
    try:
        return asyncio.current_task()
    except RuntimeError:
        return None


class InUse(RuntimeError):
    """Another nheww is already running on this database file."""


def _written(payload: str | None, arrived: str) -> str:
    """When a message was written, in SQL: what its event in the queue says (Inbound.sent_at), or the
    moment it `arrived`. In the form of every other moment, so that they compare as text."""
    sent = json.loads(payload).get("sent_at") if payload else None
    return utc_text(datetime.fromisoformat(sent)) if sent else arrived


class Database:
    """One SQLite file. `timezone` is the household's: what the today() function of the
    model's queries means. `clock` says what time it is, to everything that works on this
    database; it is replaced where the time has to be fixed."""

    def __init__(
        self,
        path: str | Path,
        timezone: str = "UTC",
        clock: Callable[[], datetime] = lambda: datetime.now(UTC),
    ) -> None:
        self.path = Path(path)
        self.timezone = timezone
        self.tz = ZoneInfo(timezone)
        self.clock = clock
        # Higher after every change to the ledger, also across restarts, so that whoever shows
        # figures knows whether they are the latest. `on_ledger` is called at each change, inside
        # its transaction: look only after awaiting something.
        self.ledger = time.time_ns() // 1000
        self.on_ledger: list[Callable[[], None]] = []
        # The messages whose files were read, or lost some of what was read, since search.py looked:
        # it empties this. Everything else it searches is in the conversa's own sequence.
        self.files_read: set[int] = set()
        self._conn: sqlite3.Connection | None = None
        self._depth = 0  # transactions in progress, outermost first
        self._owner: asyncio.Task | None = None  # the task whose transaction is open
        self._claim: Any = None  # the open lock file, while this process claims the database

    def claim(self) -> None:
        """Make this process the one nheww on the database: an exclusive OS lock on a file next
        to it, held until close(). Raises InUse if another process holds it. The lock goes away
        with the process, however it ends."""
        self.path.parent.mkdir(parents=True, exist_ok=True)
        lock = self.path.with_name(self.path.name + ".lock").open("a+")
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            lock.close()
            raise InUse(
                f"another nheww is already running on {self.path}. Stop it first: two of them on"
                " one database would work the same messages twice."
            ) from None
        self._claim = lock

    # --- connection ----------------------------------------------------------------------------

    async def connect(self) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        conn = sqlite3.connect(
            self.path,
            isolation_level=None,  # no hidden transactions: transaction() is the only kind
            detect_types=sqlite3.PARSE_DECLTYPES,
            check_same_thread=True,  # the event loop's thread only; threads open their own
            timeout=BUSY_TIMEOUT_MS / 1000,
        )
        conn.row_factory = sqlite3.Row
        # WAL: readers (the model's queries, a backup) never wait for the writer, nor it for them.
        conn.execute("PRAGMA journal_mode = WAL")
        conn.execute("PRAGMA synchronous = NORMAL")  # durable at every checkpoint, safe on crash
        conn.execute("PRAGMA foreign_keys = ON")
        conn.execute(f"PRAGMA busy_timeout = {BUSY_TIMEOUT_MS}")
        conn.execute("PRAGMA secure_delete = ON")  # what is erased for good is overwritten
        conn.execute("PRAGMA temp_store = MEMORY")  # the container's /tmp is small
        conn.create_function("now", 0, lambda: utc_text(self.clock()))
        # For the migrations, which read times that were kept on the household's clock (0019).
        conn.create_function("moment", 1, self._moment, deterministic=True)
        conn.create_function("normalize", 1, lambda text: normalize(text or ""), deterministic=True)
        conn.create_function("written", 2, _written, deterministic=True)
        self._conn = conn

    def _moment(self, wall_clock: str) -> str:
        """A time on the household's clock, '2026-12-01 23:50:00', as the text of a TIMESTAMP."""
        return utc_text(datetime.fromisoformat(wall_clock).replace(tzinfo=self.tz))

    def _wall_clock(self, moment: str) -> str:
        """The text of a TIMESTAMP as a time on the household's clock."""
        return parse_utc(moment).astimezone(self.tz).isoformat(" ", "seconds")[:19]

    async def close(self) -> None:
        if self._conn is not None:
            self._conn.close()
            self._conn = None
        if self._claim is not None:
            self._claim.close()  # closing the file releases the lock
            self._claim = None

    @property
    def conn(self) -> sqlite3.Connection:
        if self._conn is None:
            raise RuntimeError("Database.connect() was not called")
        return self._conn

    @contextmanager
    def transaction(self) -> Iterator[sqlite3.Connection]:
        """All the statements in the block, or none of them. Blocks may nest. Never `await`
        inside one: the transaction belongs to the task that opened it, and a statement from
        any other task while it is open raises (see _mine)."""
        conn = self._mine()
        savepoint = f"nested_{self._depth}"
        conn.execute("BEGIN IMMEDIATE" if self._depth == 0 else f"SAVEPOINT {savepoint}")
        if self._depth == 0:
            self._owner = _task()
        self._depth += 1
        try:
            yield conn
        except BaseException:
            self._depth -= 1
            if self._depth == 0:
                self._owner = None
                if conn.in_transaction:  # after some errors (a full disk) SQLite has undone it
                    conn.execute("ROLLBACK")
            else:
                conn.execute(f"ROLLBACK TO {savepoint}")
                conn.execute(f"RELEASE {savepoint}")
            raise
        self._depth -= 1
        if self._depth == 0:
            self._owner = None
        conn.execute("COMMIT" if self._depth == 0 else f"RELEASE {savepoint}")

    def _mine(self) -> sqlite3.Connection:
        """The connection, for a statement of the task running now. While a transaction is
        open, only the task that opened it may use the connection: any other statement would
        become part of that transaction, and be undone with it or commit half of it."""
        if self._depth and _task() is not self._owner:
            raise RuntimeError(
                "a statement from another task while a transaction is open: something awaited"
                " inside a transaction"
            )
        return self.conn

    # --- statements: synchronous, for inside a transaction ---------------------------------------

    def rows(self, sql: str, *args: Any) -> list[sqlite3.Row]:
        return self._mine().execute(*_bind(sql, args)).fetchall()

    def row(self, sql: str, *args: Any) -> sqlite3.Row | None:
        found = self.rows(sql, *args)
        return found[0] if found else None

    def value(self, sql: str, *args: Any) -> Any:
        found = self.row(sql, *args)
        return found[0] if found is not None else None

    def run(self, sql: str, *args: Any) -> int:
        """Execute a statement; returns how many rows it changed."""
        cursor = self._mine().execute(*_bind(sql, args))
        cursor.fetchall()  # a RETURNING clause, if any, is drained: the statement is complete
        return cursor.rowcount

    # --- the same, to be awaited (they never suspend) --------------------------------------------

    async def fetch(self, sql: str, *args: Any) -> list[sqlite3.Row]:
        return self.rows(sql, *args)

    async def fetchrow(self, sql: str, *args: Any) -> sqlite3.Row | None:
        return self.row(sql, *args)

    async def fetchval(self, sql: str, *args: Any) -> Any:
        return self.value(sql, *args)

    async def execute(self, sql: str, *args: Any) -> int:
        return self.run(sql, *args)

    # --- the schema ------------------------------------------------------------------------------

    async def initialize(
        self, *, copies: Path | None = None, migrations: Path | None = None, copy: bool = True
    ) -> list[str]:
        """Bring the database to the schema of this version of nheww, whatever version it is at;
        returns the names of the migrations that had to run (none, at most starts).

        The version of a database is the number of the last migration it ran, kept in SQLite's
        own `user_version`: 0 is an empty file. The missing migrations run in one transaction,
        all of them or none, so a failed upgrade leaves a database the previous version of
        nheww still runs on. Before the first one, a copy of the database goes into the folder
        `copies` ("backups" next to the database, unless told otherwise), or nowhere without
        `copy`, which is for dev mode.

        Raises SchemaMismatch for a database that cannot be upgraded and MigrationFailed for an
        upgrade that did not work. `migrations` is the folder they are read from.
        """
        known = load(migrations or FOLDER)
        copies = copies or self.path.parent / "backups"
        # Off while tables are rebuilt; it can only be switched outside a transaction.
        self.conn.execute("PRAGMA foreign_keys = OFF")
        try:
            with self.transaction():  # BEGIN IMMEDIATE: two processes starting at once take turns
                version = self.value("PRAGMA user_version")
                self._check_version(version, len(known))
                missing = known[version:]
                if missing and version and copy:
                    self._copy_before_upgrade(copies, version)
                for migration in missing:
                    self._migrate(migration)
        finally:
            self.conn.execute("PRAGMA foreign_keys = ON")
        self._watch_ledger()
        names = [m.name for m in missing]
        if names:
            log.info("database upgraded from version %d: %s", version, ", ".join(names))
        return names

    def _watch_ledger(self) -> None:
        """SQLite itself tells of every change to a lançamento, or to a name it is shown with,
        whichever part of the program makes it, and of what is read from files. The triggers belong to this connection only and
        are not in the file: nheww is the one that writes to it."""
        self.conn.create_function("ledger_changed", 0, self._ledger_changed)
        tables = {row["name"] for row in self.rows("SELECT name FROM sqlite_master")}
        for table, event in (
            ("transactions", "INSERT"),
            ("transactions", "UPDATE"),
            ("transactions", "DELETE"),
            ("categories", "INSERT"),  # and the list of them
            ("categories", "UPDATE"),
            ("categories", "DELETE"),
            ("counterparties", "UPDATE"),
            ("users", "UPDATE OF name"),
            ("cotas", "INSERT"),  # cotas.py writes here with every change to one
            ("cotas", "UPDATE"),
            ("cotas", "DELETE"),
            ("metas", "INSERT"),  # and metas.py here
            ("metas", "UPDATE"),
            ("savings", "INSERT"),
            ("savings", "UPDATE"),
            ("savings", "DELETE"),
            ("cartoes", "INSERT"),  # and cartoes.py here
            ("cartoes", "UPDATE"),
            ("pending_entries", "INSERT"),  # in no figure: a list says that they wait
            ("pending_entries", "UPDATE"),
            ("pending_entries", "DELETE"),
            ("fixos", "INSERT"),  # and what is expected
            ("fixos", "UPDATE"),
            ("fixo_terms", "INSERT"),
            ("fixo_terms", "UPDATE"),
            ("fixo_terms", "DELETE"),
            ("previstos", "INSERT"),
            ("previstos", "UPDATE"),
        ):
            if table in tables:  # some tests have migrations of their own
                self.conn.execute(
                    f"CREATE TEMP TRIGGER IF NOT EXISTS watch_{table}_{event.split()[0]}"
                    f" AFTER {event} ON main.{table} BEGIN SELECT ledger_changed(); END"
                )

        self.conn.create_function("file_read", 1, self._file_read)
        for table, column, message in (
            ("attachments", "extracted", "NEW.message_id"),
            (
                "document_lines",
                "text",
                "(SELECT message_id FROM attachments WHERE id = NEW.attachment_id)",
            ),
        ):
            if table in tables:
                self.conn.execute(
                    f"CREATE TEMP TRIGGER IF NOT EXISTS watch_{column}_of_{table}"
                    f" AFTER UPDATE OF {column} ON main.{table} BEGIN SELECT file_read({message}); END"
                )

    def _file_read(self, message_id: int) -> None:
        self.files_read.add(message_id)

    def _ledger_changed(self) -> None:
        self.ledger += 1
        for tell in self.on_ledger:
            tell()

    def today(self) -> date:
        """The day it is in the household."""
        return self.clock().astimezone(self.tz).date()

    def month_end(self, today: date | None = None) -> date:
        """The last day of this month: what is on a later one has not happened, and is only known
        already, like the parcelas of the coming months. `today`: as of another day than this one."""
        today = today or self.today()
        return today.replace(day=monthrange(today.year, today.month)[1])

    def up_to_date(self) -> bool:
        """Is the schema the one of this version of nheww?"""
        return self.value("PRAGMA user_version") == len(load(FOLDER))

    def _check_version(self, version: int, latest: int) -> None:
        if version > latest:
            raise SchemaMismatch(
                f"The database is at version {version}: a newer nheww made it, and this one knows"
                f" only up to version {latest}. Nothing was changed. Start the newer nheww again,"
                ' or put back a copy from before the upgrade (README, "Backups").'
            )
        if version == 0 and self.value("SELECT count(*) FROM sqlite_master"):
            raise SchemaMismatch(
                "The database was made before nheww had migrations, or by another program, and"
                " cannot be upgraded. Nothing was changed. Save a copy if you want to keep what is"
                ' in it, then erase it and start again (README, "Starting from scratch").'
            )

    def _copy_before_upgrade(self, folder: Path, version: int) -> None:
        """The copy is taken inside the upgrade's transaction, before it changed anything:
        nobody can write between the two. Its name has the day, so that it is removed with the
        daily copies, and no hour, so that an upgrade tried again and again keeps one copy."""
        today = datetime.now(self.tz).date()
        target = folder / f"{self.path.stem}-{today}_version-{version}.db"
        try:
            self._backup(target)
        except (OSError, sqlite3.Error) as exc:
            raise MigrationFailed(
                f"The database needs an upgrade and could not be copied first to {target}: {exc}."
                " Nothing was changed."
            ) from exc
        log.info("database copied before its upgrade: %s", target)

    def _migrate(self, migration: Migration) -> None:
        conn = self.conn
        try:
            conn.set_authorizer(_no_transaction_control)
            try:
                for statement in migration.statements():
                    conn.execute(statement)
            finally:
                conn.set_authorizer(None)
            broken = conn.execute("PRAGMA foreign_key_check").fetchone()
            if broken:
                raise ValueError(f"{broken[0]} points at a row of {broken[2]} that is not there")
            conn.execute(f"PRAGMA user_version = {migration.number}")
        except (sqlite3.Error, sqlite3.Warning, ValueError) as exc:
            raise MigrationFailed(
                f"The migration {migration.name} failed: {exc}. The database is as it was before:"
                " the previous version of nheww still runs on it."
            ) from exc

    # --- the model's queries ---------------------------------------------------------------------

    async def query_readonly(
        self, sql: str, *, today: date | None = None, limit: int = 200, timeout_ms: int = 4000
    ) -> dict:
        """Run one model-written SELECT and return at most `limit` rows.

        SQLite enforces the safety, not string inspection:
        - the query runs on a database of its own, in memory, that holds a copy of the ledger
          view and nothing else: messages, logins, files and deleted entries are not there to be
          found, whatever the query says. The household's file is opened read-only for the copy
          and detached before the query runs. Copying 30,000 entries takes some 0.2 s;
        - an authorizer lets it read the ledger and call functions, and refuses anything else
          (the catalogue, writing, ATTACH, PRAGMA) before the statement runs;
        - the driver refuses more than one statement per call;
        - a progress handler stops it after `timeout_ms`; at most `limit` rows are read.
        It runs in a thread, so a slow query does not stop the program.

        Times in it are on the household's wall clock. today() is the household's current date, or
        the `today` that is given: the day the message being answered was written. SQLite's own
        date('now') is UTC and is better avoided.
        """
        statement = sql.strip().rstrip(";").strip()
        if not re.match(r"(?is)^\s*(select|with)\b", statement):
            raise QueryRejected("Read-only queries only: the query must start with SELECT or WITH.")
        return await asyncio.to_thread(
            self._read_only, statement, today or self.today(), limit, timeout_ms
        )

    def _read_only(self, statement: str, today: date, limit: int, timeout_ms: int) -> dict:
        household = f"file:{quote(str(self.path.resolve()))}?mode=ro"
        conn = sqlite3.connect(":memory:", uri=True)
        try:
            day, end = today.isoformat(), self.month_end(today).isoformat()
            conn.create_function("today", 0, lambda: day)
            conn.create_function("month_end", 0, lambda: end)
            conn.create_function("wall_clock", 1, self._wall_clock, deterministic=True)
            spent, received = SPENT.format(amount="amount"), RECEIVED.format(amount="amount")
            deadline = time.monotonic() + timeout_ms / 1000
            conn.set_progress_handler(lambda: int(time.monotonic() > deadline), 1000)
            try:
                conn.execute("ATTACH DATABASE ? AS household", (household,))
                conn.execute(
                    f"CREATE TABLE ledger AS SELECT *, {_SO_FAR.format(counted=spent)} AS spent,"
                    f" {_SO_FAR.format(counted=received)} AS received,"
                    f" {_COMING.format(counted=spent)} AS coming FROM household.ledger"
                )
                conn.execute("DETACH DATABASE household")
                # Kept in UTC, unlike when things happened: here all of them are on one clock.
                conn.execute("UPDATE ledger SET recorded_at = wall_clock(recorded_at)")
                conn.execute("PRAGMA query_only = ON")
                conn.set_authorizer(_ledger_only)
                cursor = conn.execute(statement)
                columns = [d[0] for d in cursor.description or ()]
                records = cursor.fetchmany(limit + 1)
            except sqlite3.OperationalError as exc:
                if "interrupted" in str(exc):
                    raise QueryRejected(
                        "The query took too long and was cancelled. Simplify it."
                    ) from exc
                raise QueryRejected(f"SQLite error: {exc}") from exc
            except (sqlite3.Error, sqlite3.Warning) as exc:
                raise QueryRejected(f"SQLite error: {exc}") from exc
        finally:
            conn.close()
        return {
            "columns": columns,
            "rows": [[jsonable(v) for v in record] for record in records[:limit]],
            "truncated": len(records) > limit,
        }

    # --- backups ---------------------------------------------------------------------------------

    async def backup(self, target: Path) -> Path:
        """Copy the whole database, consistently, to `target`, while the program keeps working.
        The file appears under its name only when it is complete."""
        await asyncio.to_thread(self._backup, Path(target))
        return Path(target)

    def _backup(self, target: Path) -> None:
        target.parent.mkdir(parents=True, exist_ok=True)
        part = target.with_name(f".{target.name}.part")
        part.unlink(missing_ok=True)
        source = sqlite3.connect(self.path)
        copy = sqlite3.connect(part)
        try:
            source.backup(copy)
        finally:
            copy.close()
            source.close()
        part.replace(target)


async def backup_now(db: Database, folder: Path, keep_days: int, now: datetime) -> Path:
    """Write nheww-YYYY-MM-DD_HHMM.db into `folder` and keep the copies of the last
    `keep_days` days, today's included. A copy is a complete database: to restore it, stop
    nheww and put it in the place of the database file."""
    target = await db.backup(folder / f"nheww-{now:%Y-%m-%d_%H%M}.db")
    oldest_kept = (now - timedelta(days=keep_days - 1)).date()
    for copy in folder.glob("nheww-*.db"):
        try:
            taken = date.fromisoformat(copy.name[len("nheww-") :][:10])
        except ValueError:
            continue
        if taken < oldest_kept:
            copy.unlink(missing_ok=True)
    return target
