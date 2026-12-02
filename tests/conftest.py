"""Shared fixtures. Database tests run against a real Postgres: the compose `db` service."""

from __future__ import annotations

import os

import pytest
import pytest_asyncio

from nheww.config import Settings
from nheww.db import Database
from nheww.engine import Engine
from nheww.store import Store
from tests.helpers import CHAT, FakeLLM, FakeTransport

TEST_DSN = os.environ.get(
    "NHEWW_TEST_DATABASE_URL", "postgresql://nheww:nheww@localhost:54329/nheww_test"
)
TABLES = (
    "audit_log, runs, jobs, notes, questions, transactions, attachments, messages, threads, "
    "categories, members"
)


@pytest_asyncio.fixture(scope="session")
async def database():
    db = Database(TEST_DSN, "America/Sao_Paulo")
    try:
        await db.connect()
        await db.execute("DROP SCHEMA public CASCADE; CREATE SCHEMA public")
    except Exception as exc:
        pytest.fail(
            f"Postgres for tests is not reachable at {TEST_DSN} ({exc!r}). "
            "Start it with: docker compose up -d db"
        )
    await db.migrate()
    yield db
    await db.close()


@pytest_asyncio.fixture
async def db(database: Database):
    await database.execute(f"TRUNCATE {TABLES} RESTART IDENTITY CASCADE")
    return database


@pytest.fixture
def settings() -> Settings:
    return Settings(
        _env_file=None,
        database_url=TEST_DSN,
        telegram_bot_token="123:test",
        deepseek_api_key="sk-test",
        chat_id=CHAT,
        allowed_user_ids_raw="111,222",
        # On by default in production; the tests that are about summaries turn them on.
        weekly_summary=False,
        monthly_summary=False,
    )


@pytest.fixture
def store(db: Database) -> Store:
    return Store(db)


@pytest.fixture
def llm() -> FakeLLM:
    return FakeLLM()


@pytest.fixture
def transport() -> FakeTransport:
    return FakeTransport()


@pytest.fixture
def engine(settings, store, llm, transport) -> Engine:
    return Engine(settings, store, llm, transport)
