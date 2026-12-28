"""Shared fixtures. Every test gets a database of its own: a new SQLite file, with the schema,
in the test's temporary folder. Nothing is shared between tests, or between test runs."""

from __future__ import annotations

from pathlib import Path

import pytest
import pytest_asyncio

from nheww.config import Settings
from nheww.db import Database
from nheww.engine import Engine
from nheww.models import User
from nheww.store import Store
from tests.helpers import ANA, BRUNO, FakeFiles, FakeLLM, RecordingConversa, let_in

TIMEZONE = "America/Sao_Paulo"


@pytest.fixture
def db_path(tmp_path: Path) -> Path:
    return tmp_path / "nheww.db"


@pytest_asyncio.fixture
async def db(db_path: Path):
    database = Database(db_path, TIMEZONE)
    await database.connect()
    await database.initialize()
    yield database
    await database.close()


@pytest.fixture
def settings(db_path: Path) -> Settings:
    return Settings(
        _env_file=None,
        database=db_path,
        deepseek_api_key="sk-test",
        timezone=TIMEZONE,  # the same clock as the test database, whatever the default
        backup=False,  # on by default in production; the tests that are about it turn it on
    )


@pytest.fixture
def store(db: Database) -> Store:
    return Store(db)


@pytest.fixture
def llm() -> FakeLLM:
    return FakeLLM()


@pytest.fixture
def conversa(store) -> RecordingConversa:
    return RecordingConversa(store)


@pytest.fixture
def files() -> FakeFiles:
    return FakeFiles()


@pytest.fixture
def engine(settings, store, llm, conversa, files) -> Engine:
    return Engine(settings, store, llm, conversa, files)


@pytest_asyncio.fixture
async def ana(store: Store) -> User:
    """Ana, the first person of the household (user 1)."""
    return await let_in(store, ANA)


@pytest_asyncio.fixture
async def bruno(store: Store, ana: User) -> User:
    """Bruno, who came after Ana (user 2)."""
    return await let_in(store, BRUNO)
