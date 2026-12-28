"""The real application, with a clock the test moves, and phones that talk to it over HTTP."""

from __future__ import annotations

import asyncio
import json
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from datetime import UTC, datetime, timedelta
from pathlib import Path

import httpx

from nheww.config import Settings
from nheww.conversa import StoredConversa
from nheww.db import Database
from nheww.engine import Engine
from nheww.files import KeptFiles
from nheww.identity import Identity
from nheww.store import Store
from nheww.web.app import create_app
from nheww.web.server import WebServer, listen
from nheww.web.wire import DevMode

SITE = "https://nheww.test"
DEV_SITE = "http://localhost:8000"
ANDROID = "Mozilla/5.0 (Linux; Android 10; K) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/159.0.0.0 Mobile Safari/537.36"
IPHONE = "Mozilla/5.0 (iPhone; CPU iPhone OS 18_7 like Mac OS X) AppleWebKit/605.1.15 (KHTML, like Gecko) Version/26.1 Mobile/15E148 Safari/604.1"
PASSWORD = "girassol amarelo"  # Ana's, unless a test says otherwise


class Casa:
    """The program as `nheww run` puts it together. `restart` stops it and starts it again on
    the same database file. The clock stands still unless `pass_time` moves it, and nobody
    really waits: `waits` holds the pauses that were made."""

    def __init__(self, path: Path, *, proxies: str = "", static: Path | None = None, dev: DevMode | None = None) -> None:
        self.path, self.proxies, self.static, self.dev = path, proxies, static, dev
        self.now = datetime(2026, 12, 1, 15, 0, tzinfo=UTC)
        self.waits: list[float] = []
        self.phones: list[httpx.AsyncClient] = []
        self.llm = None  # without a model nheww stays out of everything that does not call it
        self.beat = 15.0  # seconds between two signs of life of a live feed
        self.pace = 0.0  # seconds between two of its events about reading and writing alone
        self.clock = lambda: self.now
        self.work = 2  # a cheap hash: the real one is slow on purpose

    async def start(self) -> None:
        self.db = Database(self.path, "America/Sao_Paulo", clock=lambda: self.clock())
        await self.db.connect()
        await self.db.initialize()
        self.store = Store(self.db)
        self.identity = Identity(self.store, wait=self._wait, work=self.work)
        more = {} if self.static is None else {"static": self.static}
        settings = Settings(_env_file=None, database=self.path, timezone="America/Sao_Paulo", backup=False)
        self.files = KeptFiles(settings.files, self.store)
        await self.files.start()
        self.engine = Engine(settings, self.store, self.llm, StoredConversa(self.store), self.files)
        self.app = create_app(self.identity, self.store, self.engine.receive, self.files, trusted_proxies=self.proxies, beat=self.beat, pace=self.pace, dev=self.dev, **more)

    async def restart(self) -> None:
        await self.engine.stop(0)
        await self.db.close()
        await self.start()
        for phone in self.phones:
            phone._transport.app = self.app

    async def stop(self) -> None:
        for phone in self.phones:
            await phone.aclose()
        await self.engine.stop(0)
        await self.db.close()

    async def _wait(self, seconds: float) -> None:
        self.waits.append(seconds)

    def pass_time(self, **delta: float) -> None:
        self.now += timedelta(**delta)

    def phone(self, agent: str = ANDROID, *, address: str = "203.0.113.7", **headers: str) -> httpx.AsyncClient:
        """A browser that has never been here, on the app's own page."""
        transport = httpx.ASGITransport(self.app, client=(address, 50000))
        site = DEV_SITE if self.dev else SITE
        phone = httpx.AsyncClient(transport=transport, base_url=site, headers={"user-agent": agent, "origin": site, **headers})
        self.phones.append(phone)
        return phone

    async def logged_in(self, name: str = "Ana", password: str = PASSWORD, agent: str = ANDROID, **where) -> httpx.AsyncClient:
        phone = self.phone(agent, **where)
        answer = await log_in(phone, name, password)
        assert answer.status_code == 200, answer.text
        return phone


async def log_in(phone: httpx.AsyncClient, name: str = "Ana", password: str = PASSWORD) -> httpx.Response:
    return await phone.post("/api/login", json={"login": name, "password": password})


async def write(phone: httpx.AsyncClient, text: str, key: str) -> httpx.Response:
    """Send a message. `key` is what the device calls it."""
    return await phone.post("/api/conversa", json={"key": f"message-{key}", "text": text})


class ServedCasa(Casa):
    """The same program on a real port of this computer: for a real browser, and for a feed that
    stays open, which a phone without a network cannot show."""

    site = ""

    async def start(self) -> None:
        await super().start()
        listening = listen("127.0.0.1", int(self.site.rpartition(":")[2] or 0))
        self.site = f"http://localhost:{listening.getsockname()[1]}"
        self.server = WebServer(self.app)
        self.serving = asyncio.create_task(self.server.serve(listening))

    async def restart(self) -> None:
        await self.stop()
        await self.start()

    async def stop(self) -> None:
        self.server.stop()
        await self.serving
        await super().stop()

    def phone(self, agent: str = ANDROID, **headers: str) -> httpx.AsyncClient:
        phone = httpx.AsyncClient(base_url=self.site, headers={"user-agent": agent, "origin": self.site, **headers})
        self.phones.append(phone)
        return phone

    async def logged_in(self, name: str = "Ana", password: str = PASSWORD, agent: str = ANDROID, **where) -> httpx.AsyncClient:
        phone = self.phone(agent, **where)
        answer = await log_in(phone, name, password)
        # A browser takes http://localhost for secure and httpx does not: the cookie by hand.
        phone.headers["cookie"] = answer.headers["set-cookie"].partition(";")[0]
        return phone


@asynccontextmanager
async def live(phone: httpx.AsyncClient, after: int) -> AsyncIterator[AsyncIterator[dict]]:
    """The live feed: what the device is told, one piece of news at a time, until it ends."""
    async with asyncio.timeout(10), phone.stream("GET", f"/api/conversa/live?after={after}", timeout=None) as answer:
        assert answer.status_code == 200, await answer.aread()

        async def news() -> AsyncIterator[dict]:
            async for line in answer.aiter_lines():
                if line:
                    yield json.loads(line.removeprefix("data: "))

        yield news()
