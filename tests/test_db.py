import asyncio
import datetime as dt
import sqlite3
import time
from decimal import Decimal
from importlib import resources

import pytest

from nheww.db import (
    Database,
    InUse,
    QueryRejected,
    SchemaMismatch,
    backup_now,
    schema_fingerprint,
    utc_text,
)
from nheww.prompts import LEDGER_SCHEMA


async def test_the_schema_is_one_file_created_once(db):
    # The test database was initialized when the test began: a second call changes nothing.
    assert await db.initialize() is False
    schema = resources.files("nheww").joinpath("schema.sql").read_text()
    assert await db.fetchval("SELECT fingerprint FROM schema_info") == schema_fingerprint(schema)
    assert await db.fetchval("SELECT count(*) FROM schema_info") == 1
    tables = {r["name"] for r in await db.fetch("SELECT name FROM sqlite_master WHERE type = 'table'")}
    assert {"users", "threads", "inbox", "authorizations", "transactions", "counterparties", "schema_info"} <= tables
    assert "schema_migrations" not in tables  # there are no migrations, and no record of any
    assert not [f.name for f in resources.files("nheww").iterdir() if f.name == "migrations"]
    # The settings every connection gets.
    assert await db.fetchval("PRAGMA journal_mode") == "wal"
    assert await db.fetchval("PRAGMA foreign_keys") == 1
    # A notice about a thread is a kind of message of its own; anything unknown is refused.
    await db.execute("INSERT INTO threads DEFAULT VALUES")
    await db.execute("INSERT INTO messages (thread_id, direction, kind) VALUES (1, 'out', 'notice')")
    with pytest.raises(sqlite3.IntegrityError, match="CHECK"):
        await db.execute("INSERT INTO messages (thread_id, direction, kind) VALUES (1, 'out', 'memo')")
    # A message belongs to a thread that exists.
    with pytest.raises(sqlite3.IntegrityError, match="FOREIGN KEY"):
        await db.execute("INSERT INTO messages (thread_id, direction, kind) VALUES (99, 'out', 'text')")
    # The other side of an entry is a row of its own, one per name whatever its spelling. The
    # entry points at it, and the view the model queries shows its name.
    columns = {r["name"] for r in await db.fetch("SELECT name FROM pragma_table_info('transactions')")}
    assert {"counterparty_id", "amount_cents"} <= columns and "counterparty" not in columns
    await db.execute("INSERT INTO counterparties (name, slug) VALUES ('iFood', 'ifood')")
    with pytest.raises(sqlite3.IntegrityError, match="UNIQUE"):
        await db.execute("INSERT INTO counterparties (name, slug) VALUES ('IFOOD', 'ifood')")
    entry = (
        "INSERT INTO transactions (kind, amount_cents, occurred_at, occurred_on, input_at, description, search, counterparty_id)"
        " VALUES ('expense', 4590, '2026-12-02 21:30:00', '2026-12-02', '2026-12-02 21:31:00', 'Pedido', 'pedido ifood', {})"
    )
    await db.execute(entry.format(1))
    row = await db.fetchrow("SELECT counterparty, amount, occurred_on FROM ledger")
    assert (row["counterparty"], row["amount"], row["occurred_on"]) == ("iFood", 45.9, dt.date(2026, 12, 2))
    # And there is no entry without one: the column is closed from the start.
    assert await db.fetchval("SELECT \"notnull\" FROM pragma_table_info('transactions') WHERE name = 'counterparty_id'") == 1
    with pytest.raises(sqlite3.IntegrityError, match="NOT NULL"):
        await db.execute(entry.format("NULL"))


def test_the_fingerprint_of_a_schema_is_of_its_statements_not_of_its_comments():
    schema = "-- People.\nCREATE TABLE users (\n    id INTEGER PRIMARY KEY,   -- small on purpose\n    name TEXT\n);\n"
    reworded = "-- Who may use it.\n\nCREATE TABLE users (\n  id INTEGER PRIMARY KEY,\n\n  name TEXT  -- as given\n);"
    changed = schema.replace("name TEXT", "name TEXT NOT NULL")
    assert schema_fingerprint(schema) == schema_fingerprint(reworded) != schema_fingerprint(changed)
    assert len(schema_fingerprint(schema)) == 16


async def test_a_database_is_initialized_when_empty_and_never_altered_otherwise(tmp_path):
    """The life of a database file: missing, created, found again, found with something else in
    it, erased, created again."""
    path = tmp_path / "data" / "nheww.db"
    fresh = Database(path, "America/Sao_Paulo")
    await fresh.connect()  # the folder and the file are created as needed

    async def tables() -> int:
        return await fresh.fetchval("SELECT count(*) FROM sqlite_master WHERE type = 'table' AND name NOT LIKE 'sqlite_%'")

    try:
        # Empty: the schema is created, with nobody and nothing in it.
        assert await tables() == 0
        assert await fresh.initialize() is True
        created = await tables()
        assert created == 15 and await fresh.fetchval("SELECT count(*) FROM users") == 0
        assert await fresh.fetchval("SELECT count(*) FROM ledger") == 0
        # Found again, at every later start: nothing is done, and what is in it stays.
        await fresh.execute("INSERT INTO users (telegram_id, chat_id) VALUES (111, 111)")
        assert await fresh.initialize() is False
        assert await fresh.fetchval("SELECT count(*) FROM users") == 1

        # A database made from another version of the schema is refused, and not touched.
        current = await fresh.fetchval("SELECT fingerprint FROM schema_info")
        await fresh.execute("UPDATE schema_info SET fingerprint = 'an-older-schema'")
        with pytest.raises(SchemaMismatch, match="another version of the schema .an-older-schema there.*erase the database"):
            await fresh.initialize()
        assert await tables() == created and await fresh.fetchval("SELECT count(*) FROM users") == 1
        await fresh.execute("UPDATE schema_info SET fingerprint = ?1", current)

        # So is one that holds tables nheww knows nothing about: somebody else's data.
        await fresh.execute("DROP TABLE schema_info")
        await fresh.execute("CREATE TABLE schema_migrations (version TEXT)")
        with pytest.raises(SchemaMismatch, match="not empty and was not created by this version.*erase the database"):
            await fresh.initialize()
        assert await tables() == created and await fresh.fetchval("SELECT count(*) FROM users") == 1
    finally:
        await fresh.close()

    # Starting from scratch is the operator's act: the file is removed, and the database is new.
    for leftover in path.parent.glob("nheww.db*"):
        leftover.unlink()
    fresh = Database(path, "America/Sao_Paulo")
    await fresh.connect()
    assert await fresh.initialize() is True
    assert await tables() == created and await fresh.fetchval("SELECT count(*) FROM users") == 0
    await fresh.close()


async def test_the_database_itself_refuses_what_the_gate_must_never_allow(db):
    async def refused(sql: str) -> bool:
        try:
            with db.transaction():
                db.run(sql)
        except sqlite3.IntegrityError:
            return True
        return False

    await db.execute("INSERT INTO users (telegram_id, chat_id, name, name_key, status) VALUES (111, 111, 'Ana', 'ana', 'active')")
    # Nobody is active without a name, and nobody shares a name or a Telegram account.
    assert await refused("INSERT INTO users (telegram_id, chat_id, status) VALUES (222, 222, 'active')")
    assert await refused("INSERT INTO users (telegram_id, chat_id, name, name_key) VALUES (222, 222, 'ANA', 'ana')")
    assert await refused("INSERT INTO users (telegram_id, chat_id) VALUES (111, 111)")
    # A person has at most one operation waiting for authorization, and its steps are fixed.
    await db.execute("INSERT INTO threads (user_id, chat_id) VALUES (1, 111)")
    pending = "INSERT INTO authorizations (thread_id, user_id, operations, expires_at) VALUES (1, 1, '[]', now())"
    await db.execute(pending)
    assert await refused(pending)
    assert await refused("UPDATE authorizations SET status = 'approved'")
    # Every queued event belongs to a known person, and an entry's day matches its moment.
    assert await refused("INSERT INTO inbox (chat_id, payload) VALUES (333, '{}')")
    assert await refused("INSERT INTO inbox (user_id, chat_id, payload) VALUES (9, 333, '{}')")
    await db.execute("INSERT INTO counterparties (name, slug) VALUES ('Loja', 'loja')")
    entry = (
        "INSERT INTO transactions (kind, amount_cents, occurred_at, occurred_on, input_at, description, search, counterparty_id)"
        " VALUES ('expense', {cents}, '2026-12-02 12:00:00', '{day}', '2026-12-02 12:00:00', 'x', 'x', {counterparty})"
    )
    assert await refused(entry.format(cents=1000, day="2026-11-20", counterparty=1))
    # Money is whole cents, and positive.
    assert await refused(entry.format(cents=10.5, day="2026-12-02", counterparty=1))
    assert await refused(entry.format(cents=0, day="2026-12-02", counterparty=1))
    # And every entry has a counterparty: the same entry on its own day is refused without one.
    assert await refused(entry.format(cents=1000, day="2026-12-02", counterparty="NULL"))
    assert not await refused(entry.format(cents=1000, day="2026-12-02", counterparty=1))


async def test_moments_and_documents_come_back_as_they_went_in(db):
    moment = dt.datetime(2026, 12, 2, 21, 30, 15, 123456, tzinfo=dt.timezone(dt.timedelta(hours=-4)))
    await db.execute("INSERT INTO users (telegram_id, chat_id, blocked_until) VALUES (1, 1, ?1)", moment)
    # Stored as UTC text that sorts like the moments it holds, read back as the same moment.
    assert await db.fetchval("SELECT CAST(blocked_until AS TEXT) FROM users") == "2026-12-03 01:30:15.123456"
    assert await db.fetchval("SELECT blocked_until FROM users") == moment
    # SQLite's own clock, in the defaults and in now(), writes the same form.
    created = await db.fetchval("SELECT CAST(created_at AS TEXT) FROM users")
    assert len(created) == len(utc_text(moment)) and created.endswith("000")
    assert await db.fetchval("SELECT now() >= created_at FROM users") == 1
    with pytest.raises(ValueError, match="naive"):
        await db.execute("UPDATE users SET blocked_until = ?1", dt.datetime(2026, 12, 2, 21, 30))
    # JSON columns take and give back lists and dicts.
    await db.execute("INSERT INTO threads (user_id) VALUES (1)")
    await db.execute("INSERT INTO questions (thread_id, text, options) VALUES (1, 'Como?', ?1)", ["Pix", "Crédito"])
    assert await db.fetchval("SELECT options FROM questions") == ["Pix", "Crédito"]
    assert await db.fetchval("SELECT CAST(options AS TEXT) FROM questions") == '["Pix", "Crédito"]'


async def test_numbered_parameters_are_bound_in_their_order_and_may_repeat(db):
    await db.execute("INSERT INTO notes (text, created_by) VALUES (?2, ?1)", None, "b")
    assert await db.fetchval("SELECT ?2 || '-' || ?1 || '-' || ?2", "x", "y") == "y-x-y"
    assert await db.fetchval("SELECT text FROM notes WHERE ?1 IS NULL OR id = ?1", None) == "b"
    assert await db.fetchval("SELECT text FROM notes WHERE ?1 IS NULL OR id = ?1", 2) is None


async def test_a_transaction_is_all_or_nothing_and_may_nest(db):
    with pytest.raises(RuntimeError), db.transaction():
        db.run("INSERT INTO notes (text) VALUES ('a')")
        raise RuntimeError("halfway")
    assert await db.fetchval("SELECT count(*) FROM notes") == 0
    with db.transaction():
        db.run("INSERT INTO notes (text) VALUES ('b')")
        with pytest.raises(RuntimeError), db.transaction():
            db.run("INSERT INTO notes (text) VALUES ('c')")
            raise RuntimeError("inner")
        db.run("INSERT INTO notes (text) VALUES ('d')")
    assert [r["text"] for r in await db.fetch("SELECT text FROM notes ORDER BY id")] == ["b", "d"]


# ---- concurrency ------------------------------------------------------------------------------


async def test_a_transaction_belongs_to_the_task_that_opened_it(db):
    """The mistake the rule guards against: a task that awaits inside its transaction. Any
    other task's statement would land inside that transaction; it raises instead, and the
    transaction ends as its own task meant it to."""
    inside, may_finish = asyncio.Event(), asyncio.Event()

    async def careless() -> None:
        with db.transaction():
            db.run("INSERT INTO notes (text) VALUES ('first')")
            inside.set()
            await may_finish.wait()
            db.run("INSERT INTO notes (text) VALUES ('second')")

    task = asyncio.create_task(careless())
    await inside.wait()
    with pytest.raises(RuntimeError, match="another task while a transaction is open"):
        await db.execute("INSERT INTO notes (text) VALUES ('other')")
    with pytest.raises(RuntimeError, match="another task while a transaction is open"), db.transaction():
        pass
    may_finish.set()
    await task
    assert [r["text"] for r in await db.fetch("SELECT text FROM notes ORDER BY id")] == ["first", "second"]
    # Once it is over, anyone may write again.
    await db.execute("INSERT INTO notes (text) VALUES ('after')")
    assert await db.fetchval("SELECT count(*) FROM notes") == 3


async def test_the_connection_is_used_from_its_own_thread_only(db):
    with pytest.raises(sqlite3.ProgrammingError, match="thread"):
        await asyncio.to_thread(db.rows, "SELECT 1")


async def test_one_bot_per_database_file(tmp_path):
    path = tmp_path / "nheww.db"
    first, second = Database(path), Database(path)
    first.claim()
    with pytest.raises(InUse, match="another nheww is already running on"):
        second.claim()
    await first.close()  # the lock goes with it
    second.claim()
    await second.close()


async def test_the_bot_and_another_writer_take_turns(db):
    """Another process writing at the same time (a script, a SQL prompt): each write waits for
    the other's, and none fails with "database is locked"."""

    def another_process() -> None:
        conn = sqlite3.connect(db.path, timeout=5, isolation_level=None)
        for i in range(300):
            conn.execute("BEGIN IMMEDIATE")
            conn.execute("INSERT INTO notes (text) VALUES (?)", (f"script {i}",))
            conn.execute("COMMIT")
        conn.close()

    other = asyncio.create_task(asyncio.to_thread(another_process))
    for i in range(300):
        with db.transaction():
            db.run("INSERT INTO notes (text) VALUES (?1)", f"bot {i}")
        await asyncio.sleep(0)
    await other
    counts = {r["who"]: r["n"] for r in await db.fetch("SELECT substr(text, 1, 3) AS who, count(*) AS n FROM notes GROUP BY 1")}
    assert counts == {"bot": 300, "scr": 300}


async def test_the_models_query_and_a_backup_run_while_the_bot_writes(db, store, tmp_path):
    await _seed(store)
    slow = "WITH RECURSIVE n(x) AS (SELECT 1 UNION ALL SELECT x + 1 FROM n WHERE x < 400000) SELECT count(*) FROM n, (SELECT count(*) FROM ledger)"
    query = asyncio.create_task(db.query_readonly(slow, timeout_ms=10000))
    copy = asyncio.create_task(backup_now(db, tmp_path / "copies", 30, dt.datetime.now(store.tz)))
    written = 0
    while not (query.done() and copy.done()):
        await db.execute("INSERT INTO notes (text) VALUES ('meanwhile')")
        written += 1
        await asyncio.sleep(0)
    assert (await query)["rows"] == [[400000]] and written > 10
    restored = Database(await copy)
    await restored.connect()
    assert await restored.fetchval("SELECT count(*) FROM ledger") == 3
    await restored.close()
    assert await db.fetchval("SELECT count(*) FROM notes") == written


async def _seed(store):
    category, _, _ = await store.resolve_category("Mercado", None)
    for i, amount in enumerate(["10.00", "20.50", "30.00"]):
        await store.insert_transaction(
            kind="expense", amount=Decimal(amount), currency="BRL",
            occurred_at=dt.datetime(2026, 11, 1 + i, 21, 30, tzinfo=store.tz),
            description=f"Compra {i}", method="pix", category_id=category, counterparty="Mercado do Bairro",
        )


async def test_report_query_returns_columns_and_json_safe_rows(db, store):
    await _seed(store)
    result = await db.query_readonly(
        "SELECT category, sum(amount) AS total, max(occurred_on) AS ultimo FROM ledger GROUP BY 1;"
    )
    assert result == {
        "columns": ["category", "total", "ultimo"],
        "rows": [["Mercado", 60.5, "2026-11-03"]],
        "truncated": False,
    }


async def test_report_query_sums_without_binary_noise(db, store):
    """Amounts are whole cents in the table; the ledger shows reais. A sum of many of them comes
    back as the number of cents it is, not 4285.6900000000005."""
    category, _, _ = await store.resolve_category("Padaria", None)
    for i in range(300):
        await store.insert_transaction(
            kind="expense", amount=Decimal("14.29") if i % 2 else Decimal("0.07"), currency="BRL",
            occurred_at=dt.datetime(2026, 11, 1, 8, 0, tzinfo=store.tz), description="Pão",
            method="pix", category_id=category, counterparty="Padaria",
        )
    total = (await db.query_readonly("SELECT sum(amount) FROM ledger"))["rows"][0][0]
    assert total == 150 * 14.29 + 150 * 0.07 == 2154.0
    assert (await db.query_readonly("SELECT sum(amount) / 3 FROM ledger"))["rows"][0][0] == 718.0


async def test_report_query_sees_the_household_wall_clock(db, store):
    await _seed(store)  # 21:30 at home is already the next day in UTC
    result = await db.query_readonly(
        "SELECT occurred_at, date(occurred_at) AS day, CAST(strftime('%H', occurred_at) AS integer) AS hour,"
        " strftime('%Y-%m', occurred_on) AS month FROM ledger ORDER BY id LIMIT 1"
    )
    assert result["rows"] == [["2026-11-01 21:30:00", "2026-11-01", 21, "2026-11"]]
    # today() is the household's date, whatever SQLite's own UTC clock says.
    today = dt.datetime.now(store.tz).date().isoformat()
    assert (await db.query_readonly("SELECT today()"))["rows"] == [[today]]


async def test_report_query_caps_the_number_of_rows(db, store):
    await _seed(store)
    result = await db.query_readonly("SELECT id FROM ledger ORDER BY id", limit=2)
    assert len(result["rows"]) == 2 and result["truncated"] is True


@pytest.mark.parametrize(
    "sql",
    [
        "DELETE FROM transactions",
        "UPDATE transactions SET amount_cents = 1",
        "DROP TABLE transactions",
        "INSERT INTO notes (text) VALUES ('x')",
        "WITH x AS (SELECT 1) INSERT INTO notes (text) SELECT 'x' FROM x",
        "WITH x AS (SELECT 1) DELETE FROM transactions",
        "SELECT 1; DELETE FROM transactions",
        "SELECT 1 FROM ledger; ATTACH DATABASE '/tmp/x.db' AS x",
        "PRAGMA writable_schema = ON",
        "ATTACH DATABASE '/tmp/x.db' AS x",
        "SELECT * FROM pragma_table_info('users')",
        "SELECT load_extension('/tmp/evil')",
    ],
)
async def test_report_query_cannot_change_anything(db, store, sql):
    await _seed(store)
    with pytest.raises(QueryRejected):
        await db.query_readonly(sql)
    assert await db.fetchval("SELECT count(*) FROM transactions") == 3
    assert await db.fetchval("SELECT count(*) FROM notes") == 0


@pytest.mark.parametrize(
    "sql",
    [
        # What people wrote, their logins, files, the audit log, and everything else.
        "SELECT text FROM messages",
        "SELECT count(*) FROM messages",
        "SELECT name, telegram_id, failed_keys FROM users",
        "SELECT payload FROM inbox",
        "SELECT file_id, extracted FROM attachments",
        "SELECT args, result FROM audit_log",
        "SELECT text FROM notes",
        "SELECT operations FROM authorizations",
        "SELECT fingerprint FROM schema_info",
        # The tables behind the ledger: they hold the excluded entries too.
        "SELECT description FROM transactions WHERE status = 'void'",
        "SELECT count(*) FROM transactions",
        "SELECT name FROM counterparties",
        # The ways around: a subquery, a join, a WITH that borrows the ledger's name.
        "SELECT (SELECT max(text) FROM messages) FROM ledger",
        "SELECT id FROM ledger WHERE EXISTS (SELECT 1 FROM users WHERE telegram_id = 111)",
        "SELECT m.text FROM ledger l JOIN messages m ON m.id = l.id",
        "SELECT id FROM ledger UNION ALL SELECT text FROM messages",
        "WITH ledger AS (SELECT text FROM messages) SELECT * FROM ledger",
        "WITH ledger AS (SELECT * FROM transactions) SELECT * FROM ledger",
        "WITH ledger AS (SELECT 1) SELECT m.text FROM ledger, main.messages m",
        "WITH messages AS (SELECT * FROM main.messages) SELECT count(*) FROM messages",
        "SELECT text FROM household.messages",
        # The catalogue, by each of its names, counted or read, and the pragma functions.
        "SELECT sql FROM sqlite_master",
        "SELECT sql FROM sqlite_schema",
        "SELECT count(*) FROM sqlite_master",
        'SELECT count(*) FROM "SQLite_Schema"',
        "SELECT count(*) FROM ledger, sqlite_schema",
        "SELECT name FROM sqlite_temp_master",
        "SELECT count(*) FROM sqlite_temp_schema",
        "SELECT * FROM sqlite_sequence",
        "WITH ledger AS (SELECT sql FROM sqlite_master) SELECT * FROM ledger",
        "SELECT name FROM pragma_table_list",
        "SELECT count(*) FROM pragma_table_list",
        "SELECT file FROM pragma_database_list",
        "SELECT count(*) FROM pragma_table_info('ledger')",
        "SELECT name FROM dbstat",
    ],
)
async def test_report_query_reaches_the_ledger_and_nothing_else(db, store, sql):
    await _seed(store)
    with pytest.raises(QueryRejected):
        await db.query_readonly(sql)


@pytest.mark.parametrize(
    ("sql", "rows"),
    [
        ("SELECT count(*) FROM ledger", [[3]]),
        ("SELECT count(*), round(sum(amount), 2) FROM ledger WHERE kind = 'expense'", [[3, 65.0]]),
        ("SELECT category, sum(amount) FROM ledger GROUP BY category ORDER BY 2", [["Casa", 5.0], ["Mercado", 60.0]]),
        ("SELECT counterparty, count(*) FROM ledger GROUP BY 1 ORDER BY 1", [["Ronalda", 1], ["Sabor Mineiro", 2]]),
        ("SELECT person, sum(amount) FROM ledger GROUP BY person ORDER BY person", [["Ana", 15.0], ["Bruno", 50.0]]),
        (
            "SELECT strftime('%Y-%m', occurred_on) AS month, sum(amount) FILTER (WHERE kind = 'expense')"
            " FROM ledger GROUP BY 1 ORDER BY 1",
            [["2026-10", 10.0], ["2026-11", 55.0]],
        ),
        ("WITH m AS (SELECT amount FROM ledger) SELECT count(*) FROM m", [[3]]),
        (
            "WITH m AS (SELECT person, sum(amount) AS total FROM ledger GROUP BY 1)"
            " SELECT person FROM m WHERE total = (SELECT max(total) FROM m)",
            [["Bruno"]],
        ),
        # A WITH that reads no table: SQLite reports counting it as reading a table of its name.
        ("WITH RECURSIVE n(x) AS (SELECT 1 UNION ALL SELECT x + 1 FROM n WHERE x < 5) SELECT count(*) FROM n", [[5]]),
        ("SELECT a.id FROM ledger a JOIN ledger b ON b.id = a.id AND b.amount > 20", [[2]]),
    ],
)
async def test_report_query_can_do_what_the_model_is_taught(db, store, ana, bruno, sql, rows):
    for person, amount, month, category, counterparty in [
        (ana, "10.00", 10, "Mercado", "Sabor Mineiro"),
        (bruno, "50.00", 11, "Mercado", "Sabor Mineiro"),
        (ana, "5.00", 11, "Casa", "Ronalda"),
    ]:
        category_id, _, _ = await store.resolve_category(category, None)
        await store.insert_transaction(
            kind="expense", amount=Decimal(amount), currency="BRL", user_id=person.id,
            occurred_at=dt.datetime(2026, month, 3, 12, 0, tzinfo=store.tz), description="Compra",
            method="pix", category_id=category_id, counterparty=counterparty,
        )
    assert (await db.query_readonly(sql))["rows"] == rows


async def test_the_example_queries_in_the_models_instructions_run(db, store):
    await _seed(store)
    examples = LEDGER_SCHEMA.split("Examples:")[1].split(";")[:-1]
    assert len(examples) == 2
    for sql in examples:
        await db.query_readonly(sql)


async def test_report_query_is_stopped_when_it_runs_too_long_and_does_not_stop_the_bot(db):
    endless = "WITH RECURSIVE n(x) AS (SELECT 1 UNION ALL SELECT x + 1 FROM n) SELECT count(*) FROM n"
    ticks = 0

    async def meanwhile() -> None:
        nonlocal ticks
        while True:
            ticks += 1
            await asyncio.sleep(0.01)

    other = asyncio.create_task(meanwhile())
    started = time.monotonic()
    with pytest.raises(QueryRejected, match="took too long"):
        await db.query_readonly(endless, timeout_ms=300)
    other.cancel()
    assert 0.25 < time.monotonic() - started < 3
    assert ticks >= 10  # the rest of the program kept running while the query did


async def test_report_query_errors_are_explained_to_the_model(db):
    with pytest.raises(QueryRejected, match="SQLite error: no such column: nope"):
        await db.query_readonly("SELECT nope FROM ledger")
    with pytest.raises(QueryRejected, match="SQLite error"):
        await db.query_readonly("SELECT date_trunc('month', occurred_on) FROM ledger")


async def test_a_backup_is_a_complete_database_and_old_ones_are_removed(db, store, tmp_path):
    await _seed(store)
    folder = tmp_path / "backups"
    folder.mkdir()
    for day in ("2026-10-01", "2026-11-02", "2026-11-03"):
        (folder / f"nheww-{day}_0300.db").write_bytes(b"old")
    (folder / "notes.txt").write_text("not a backup")
    now = dt.datetime(2026, 12, 2, 3, 0, tzinfo=store.tz)

    copy = await backup_now(db, folder, keep_days=30, now=now)

    assert copy == folder / "nheww-2026-12-02_0300.db"
    # Copies older than 30 days are gone; the rest of the folder is left alone.
    assert sorted(p.name for p in folder.iterdir()) == ["nheww-2026-11-03_0300.db", "nheww-2026-12-02_0300.db", "notes.txt"]
    restored = Database(copy, "America/Sao_Paulo")
    await restored.connect()
    assert await restored.initialize() is False  # the same schema
    assert await restored.fetchval("SELECT count(*) FROM ledger") == 3
    await restored.close()


async def test_indexes_serve_the_queries_they_were_built_for(db, store):
    """With ~15 years of household data, SQLite picks each index on its own."""
    category, _, _ = await store.resolve_category("Mercado", None)
    await db.execute(
        "WITH RECURSIVE i(n) AS (SELECT 1 UNION ALL SELECT n + 1 FROM i WHERE n < 300)"
        " INSERT INTO counterparties (name, slug) SELECT 'Loja ' || n, 'loja ' || n FROM i"
    )
    await db.execute(
        """
        WITH RECURSIVE i(n) AS (SELECT 1 UNION ALL SELECT n + 1 FROM i WHERE n < 50000)
        INSERT INTO transactions (kind, amount_cents, occurred_on, occurred_at, input_at, description,
                                  method, category_id, counterparty_id, search)
        SELECT CASE WHEN n % 12 = 0 THEN 'income' ELSE 'expense' END,
               10 + (n * 7919) % 49000,
               date('2012-01-01', '+' || (n % 5400) || ' days'),
               date('2012-01-01', '+' || (n % 5400) || ' days') || ' 12:00:00',
               date('2012-01-01', '+' || (n % 5400) || ' days') || ' 12:00:00',
               'Compra ' || n, 'pix', ?1, 1 + n % 300,
               'compra ' || n || CASE WHEN n % 500 = 0 THEN ' padaria pao quente' ELSE ' mercado' END
        FROM i
        """,
        category,
    )
    await db.execute("ANALYZE")

    async def plan(sql: str) -> str:
        return "\n".join(r["detail"] for r in await db.fetch("EXPLAIN QUERY PLAN " + sql))

    # A month's report through the view.
    report = await plan(
        "SELECT kind, sum(amount) FROM ledger"
        " WHERE occurred_on >= '2026-09-01' AND occurred_on < '2026-10-01' GROUP BY kind"
    )
    assert "transactions_report_idx" in report
    # The duplicate check that runs before every insert.
    dedupe = await plan(
        "SELECT id FROM transactions WHERE status = 'confirmed' AND kind = 'expense'"
        " AND amount_cents = 12345 AND occurred_on BETWEEN '2026-09-01' AND '2026-09-03'"
    )
    assert "transactions_dedupe_idx" in dedupe
    # The entries of one counterparty ("quanto já pagamos à Loja 77?").
    one = await plan(
        "SELECT kind, category_id, count(*), max(id) FROM transactions"
        " WHERE status = 'confirmed' AND counterparty_id = 77 GROUP BY 1, 2"
    )
    assert "transactions_counterparty_idx" in one

    # What every counterparty's entries have been, counted before each run, is one pass over
    # the ledger; at this size it is still a few milliseconds.
    started = time.perf_counter()
    listed = [h["name"] for h in await store.counterparty_habits()]
    assert time.perf_counter() - started < 0.5
    # The list itself stays the size it is given, and one of the others is found by its name.
    other = next(f"Loja {i}" for i in range(100, 300) if f"Loja {i}" not in listed)
    named = [h["name"] for h in await store.counterparty_habits(f"comprei na {other.upper()}, hoje")]
    # ("Loja 17" is not named by "LOJA 177": a name is looked for as whole words.)
    assert len(listed) == 40 and sorted(named) == sorted([*listed, other])
    # Searching the text reads every entry, and is fast enough without an index.
    started = time.perf_counter()
    found = await store.find_transactions(text="padaria pao", limit=50)
    assert len(found) == 50 and time.perf_counter() - started < 0.5
