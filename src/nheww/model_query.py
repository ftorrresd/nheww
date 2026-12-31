"""One query the model wrote, in a process of its own (Database.query_readonly starts it).

SQLite has no limit of its own for what a query uses while it runs: a list put together by
json_group_array, a sort or a WITH that never ends take a gigabyte in a few seconds. Here they
reach the limit of this process, and nheww goes on.

It gets a `Query` as JSON and answers with JSON: `columns`, `rows` and `truncated`, or `why` it was
refused, for the model to read. It imports nothing slow: it starts in some 40 ms.
"""

from __future__ import annotations

import json
import sqlite3
import sys
import time
from datetime import UTC, datetime
from typing import Any, TypedDict
from zoneinfo import ZoneInfo

from .confine import confine

MEMORY = 192 * 1024 * 1024  # of addresses; with 40,000 lançamentos it uses about 50 MB for real
LONGEST_VALUE = 1_000_000  # of one value, in bytes
MOST_TEXT = 300_000  # of all the rows together, in characters: more than the model could read


class Query(TypedDict):
    household: str  # the URI of the casa's database, read-only
    copy: str  # the statement that makes `ledger` out of household.ledger
    filed: str  # and the one that fills `filed` with the categories of each entry
    statement: str
    today: str
    month_end: str
    timezone: str
    limit: int
    timeout_ms: int


# What the query may make SQLite do: read the ledger, call functions, select, recurse in a WITH.
# Anything else (read the catalogue, write, create, attach a file, change a setting) is refused by
# SQLite before the statement runs.
_ACTIONS = {
    sqlite3.SQLITE_SELECT,
    sqlite3.SQLITE_FUNCTION,
    getattr(sqlite3, "SQLITE_RECURSIVE", 33),
}


def _ledger_only(action: int, table: str | None, column: str | None, *_: Any) -> int:
    """The authorizer, on a connection that holds only the ledger and the categories of its entries."""
    if action == sqlite3.SQLITE_READ:
        # A table read without naming a column, as in count(*), comes with an empty column and
        # the name as the query wrote it, which may be that of a WITH. No other table is there
        # to be counted, only what SQLite itself provides.
        allowed = table in ("ledger", "filed") or (
            not column and not (table or "").lower().startswith(("sqlite_", "pragma_"))
        )
    else:
        allowed = action in _ACTIONS
    return sqlite3.SQLITE_OK if allowed else sqlite3.SQLITE_DENY


class _TooMuchText(Exception):
    pass


def _rows(cursor: sqlite3.Cursor, limit: int) -> list[list[Any]]:
    rows, text = [], 0
    for record in cursor:
        rows.append(["<binary>" if isinstance(value, bytes) else value for value in record])
        text += sum(len(value) for value in rows[-1] if isinstance(value, str))
        if text > MOST_TEXT:
            raise _TooMuchText
        if len(rows) == limit:
            break
    return rows


def _run(query: Query) -> dict[str, Any]:
    tz = ZoneInfo(query["timezone"])

    def wall_clock(moment: str) -> str:
        local = datetime.fromisoformat(moment).replace(tzinfo=UTC).astimezone(tz)
        return local.isoformat(" ", "seconds")[:19]

    conn = sqlite3.connect(":memory:", uri=True, isolation_level=None)
    conn.execute("PRAGMA temp_store = MEMORY")  # no file is written, so all of it is limited
    conn.create_function("today", 0, lambda: query["today"])
    conn.create_function("month_end", 0, lambda: query["month_end"])
    conn.create_function("wall_clock", 1, wall_clock, deterministic=True)
    deadline = time.monotonic() + query["timeout_ms"] / 1000
    conn.set_progress_handler(lambda: int(time.monotonic() > deadline), 1000)
    conn.execute("ATTACH DATABASE ? AS household", (query["household"],))
    conn.execute("BEGIN")  # both copies are of one moment
    conn.execute(query["copy"])
    # Their names in one text are only to be shown. Under this name nobody takes the text for one
    # category: `category = 'Viagem'` would miss, without a word, every entry that has another too.
    conn.execute("ALTER TABLE ledger RENAME COLUMN category TO all_categories")
    conn.execute("CREATE TABLE filed (entry INTEGER, category TEXT COLLATE NOCASE)")
    conn.execute(query["filed"])
    conn.execute("COMMIT")
    conn.execute("DETACH DATABASE household")
    # Kept in UTC, unlike when things happened: here all of them are on one clock.
    conn.execute("UPDATE ledger SET recorded_at = wall_clock(recorded_at)")
    conn.execute("PRAGMA query_only = ON")
    conn.set_authorizer(_ledger_only)
    conn.setlimit(sqlite3.SQLITE_LIMIT_LENGTH, LONGEST_VALUE)
    cursor = conn.execute(query["statement"])
    columns = [d[0] for d in cursor.description or ()]
    rows = _rows(cursor, query["limit"] + 1)
    return {
        "columns": columns,
        "rows": rows[: query["limit"]],
        "truncated": len(rows) > query["limit"],
    }


def answer(query: Query) -> dict[str, Any]:
    try:
        return _run(query)
    except _TooMuchText:
        return {"why": "The result has too much text. Select fewer columns or rows."}
    except MemoryError:
        return {"why": "The query needs too much memory. Simplify it."}
    except (sqlite3.Error, sqlite3.Warning) as exc:
        if "interrupted" in str(exc):
            return {"why": "The query took too long and was cancelled. Simplify it."}
        return {"why": f"SQLite error: {exc}"}


def main() -> None:
    query: Query = json.load(sys.stdin)
    confine(MEMORY, 2 + query["timeout_ms"] // 1000)
    sys.stdout.write(json.dumps(answer(query)))


if __name__ == "__main__":
    main()
