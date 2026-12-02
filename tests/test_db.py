import datetime as dt
from decimal import Decimal
from importlib import resources

import pytest

from nheww.db import QueryRejected, normalize_dsn


def test_neon_connection_string_is_made_usable():
    dsn = "postgres://u:p@ep-x.sa-east-1.aws.neon.tech/neondb?sslmode=require&channel_binding=require"
    assert normalize_dsn(dsn) == "postgresql://u:p@ep-x.sa-east-1.aws.neon.tech/neondb?sslmode=require"


async def test_migrations_apply_once(db):
    assert await db.migrate() == []
    assert await db.fetchval("SELECT count(*) FROM schema_migrations") == 2


async def test_timestamp_migration_keeps_entries_made_before_it(db):
    """002 on top of a database that already has entries: a scratch schema, rolled back."""
    scripts = resources.files("nheww").joinpath("migrations")
    async with db.acquire() as conn:
        tx = conn.transaction()
        await tx.start()
        try:
            await conn.execute("CREATE SCHEMA scratch; SET LOCAL search_path = scratch, public")
            await conn.execute("SELECT set_config('TimeZone', 'America/Sao_Paulo', true)")
            await conn.execute(scripts.joinpath("001_init.sql").read_text(encoding="utf-8"))
            await conn.execute(
                """
                INSERT INTO transactions (kind, amount, occurred_on, description, search, notes, created_at)
                VALUES ('expense', 10, '2026-11-30', 'no dia', 'no dia', NULL, '2026-11-30 23:50-03'),
                       ('expense', 20, '2026-11-28', 'dias depois', 'dias depois', 'Presente da MÃE',
                        '2026-12-02 15:30-03')
                """
            )
            await conn.execute(scripts.joinpath("002_timestamps.sql").read_text(encoding="utf-8"))
            rows = await conn.fetch(
                "SELECT occurred_on::text AS day, occurred_at::text AS happened, input_at::text AS reported,"
                " search FROM ledger ORDER BY id"
            )
        finally:
            await tx.rollback()
    # Reported on the day it happened: one timestamp for both. Reported later: its own day,
    # at the hour it was reported. Notes written before the migration can be searched after it.
    assert [tuple(r) for r in rows] == [
        ("2026-11-30", "2026-11-30 23:50:00-03", "2026-11-30 23:50:00-03", "no dia"),
        ("2026-11-28", "2026-11-28 15:30:00-03", "2026-12-02 15:30:00-03", "dias depois presente da mae"),
    ]


async def _seed(store):
    category, _, _ = await store.resolve_category("Mercado", None)
    for i, amount in enumerate(["10.00", "20.50", "30.00"]):
        await store.insert_transaction(
            kind="expense", amount=Decimal(amount), currency="BRL",
            occurred_at=dt.datetime(2026, 11, 1 + i, 21, 30, tzinfo=store.tz),
            description=f"Compra {i}", method="pix", category_id=category,
        )


async def test_report_query_returns_columns_and_json_safe_rows(db, store):
    await _seed(store)
    result = await db.query_readonly(
        "SELECT category, sum(amount) AS total, max(occurred_on) AS ultimo FROM ledger GROUP BY 1;"
    )
    assert result == {
        "columns": ["category", "total", "ultimo"],
        "rows": [["Mercado", "60.50", "2026-11-03"]],
        "truncated": False,
    }


async def test_report_query_runs_in_the_household_time_zone(db, store):
    await _seed(store)  # 21:30 at home is already the next day in UTC
    result = await db.query_readonly(
        "SELECT occurred_at, occurred_at::date AS day, extract(hour FROM occurred_at)::int AS hour,"
        " current_setting('TimeZone') AS zone FROM ledger ORDER BY id LIMIT 1"
    )
    assert result["rows"] == [["2026-11-01 21:30:00-03:00", "2026-11-01", 21, "America/Sao_Paulo"]]
    # The setting lasted only for that query's transaction.
    assert await db.fetchval("SELECT current_setting('TimeZone')") != "America/Sao_Paulo"


async def test_report_query_caps_the_number_of_rows(db, store):
    await _seed(store)
    result = await db.query_readonly("SELECT id FROM ledger ORDER BY id", limit=2)
    assert len(result["rows"]) == 2 and result["truncated"] is True


@pytest.mark.parametrize(
    "sql",
    [
        "DELETE FROM transactions",
        "UPDATE transactions SET amount = 1",
        "DROP TABLE transactions",
        "WITH gone AS (DELETE FROM transactions RETURNING id) SELECT count(*) FROM gone",
        "SELECT 1; DELETE FROM transactions",
        "SELECT set_config('transaction_read_only', 'off', true)",
        "SELECT nextval('transactions_id_seq')",
        "WITH x AS (SELECT 1) INSERT INTO notes (text) SELECT 'x' FROM x",
    ],
)
async def test_report_query_cannot_change_anything(db, store, sql):
    await _seed(store)
    with pytest.raises(QueryRejected):
        await db.query_readonly(sql)
    assert await db.fetchval("SELECT count(*) FROM transactions") == 3
    assert await db.fetchval("SELECT count(*) FROM notes") == 0


async def test_report_query_is_stopped_when_it_runs_too_long(db):
    with pytest.raises(QueryRejected, match="took too long"):
        await db.query_readonly("SELECT pg_sleep(5)", timeout_ms=200)


async def test_report_query_errors_are_explained_to_the_model(db):
    with pytest.raises(QueryRejected, match="Postgres"):
        await db.query_readonly("SELECT nope FROM ledger")


async def _plan(db, sql: str) -> str:
    return "\n".join(r[0] for r in await db.fetch("EXPLAIN " + sql))


async def test_indexes_serve_the_queries_they_were_built_for(db, store):
    """With ~15 years of household data, the planner picks each index on its own."""
    category, _, _ = await store.resolve_category("Mercado", None)
    await db.execute(
        """
        INSERT INTO transactions (kind, amount, occurred_on, occurred_at, description, method,
                                  category_id, search)
        SELECT CASE WHEN i % 12 = 0 THEN 'income' ELSE 'expense' END,
               (10 + (i * 7919) % 49000) / 100.0,
               DATE '2012-01-01' + (i % 5400),
               DATE '2012-01-01' + (i % 5400) + TIME '12:00',
               'Compra ' || i, 'pix', $1,
               'compra ' || i || CASE WHEN i % 500 = 0 THEN ' padaria pao quente' ELSE ' mercado' END
        FROM generate_series(1, 50000) AS i
        """,
        category,
    )
    await db.execute("VACUUM ANALYZE transactions")

    # A month's report through the view: answered from the covering index alone.
    report = await _plan(
        db,
        "SELECT kind, sum(amount) FROM ledger"
        " WHERE occurred_on >= DATE '2026-09-01' AND occurred_on < DATE '2026-10-01' GROUP BY kind",
    )
    assert "Index Only Scan using transactions_report_idx" in report

    # The duplicate check that runs before every insert.
    dedupe = await _plan(
        db,
        "SELECT id FROM transactions WHERE status = 'confirmed' AND kind = 'expense'"
        " AND amount = 123.45 AND occurred_on BETWEEN DATE '2026-09-01' AND DATE '2026-09-03'",
    )
    assert "transactions_dedupe_idx" in dedupe

    # Substring search on the accent-free text.
    search = await _plan(db, "SELECT id FROM transactions WHERE search LIKE '%padaria%'")
    assert "transactions_search_idx" in search
