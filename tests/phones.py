"""The real application, with a clock the test moves, and phones that talk to it over HTTP."""

from __future__ import annotations

import asyncio
import json
import os
import random
import socket
from collections.abc import AsyncIterator, Mapping
from contextlib import asynccontextmanager
from datetime import UTC, datetime, timedelta
from pathlib import Path

import httpx
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.hazmat.primitives.asymmetric.utils import encode_dss_signature
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.hazmat.primitives.kdf.hkdf import HKDF
from cryptography.hazmat.primitives.serialization import Encoding, PublicFormat

from nheww.config import Settings
from nheww.conversa import StoredConversa
from nheww.credits import Credits
from nheww.db import Database
from nheww.engine import Engine
from nheww.files import KeptFiles
from nheww.identity import Identity
from nheww.notifications import Notifications
from nheww.push import b64, unb64
from nheww.scheduler import Scheduler
from nheww.store import Store
from nheww.web.app import create_app
from nheww.web.server import WebServer, listen
from nheww.web.wire import DevMode

SITE = "https://nheww.test"
DEV_SITE = "http://localhost:8000"
ANDROID = "Mozilla/5.0 (Linux; Android 10; K) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/159.0.0.0 Mobile Safari/537.36"
IPHONE = "Mozilla/5.0 (iPhone; CPU iPhone OS 18_7 like Mac OS X) AppleWebKit/605.1.15 (KHTML, like Gecko) Version/26.1 Mobile/15E148 Safari/604.1"
PASSWORD = "girassol amarelo"  # Ana's, unless a test says otherwise


class Browser:
    """What a browser does for notifications: it has an address, and reads what arrives there."""

    def __init__(self, address: str = "https://push.example.net/push/abc") -> None:
        self.address = address
        self._key, self._secret = ec.generate_private_key(ec.SECP256R1()), os.urandom(16)
        self._point = self._key.public_key().public_bytes(Encoding.X962, PublicFormat.UncompressedPoint)
        self.p256dh, self.auth = b64(self._point), b64(self._secret)
        self.got: list[dict] = []

    @property
    def told(self) -> list[tuple[str, str]]:
        return [(one["title"], one["body"]) for one in self.got]

    def read(self, body: bytes) -> bytes:
        """As the browser does (RFC 8291 and 8188), written apart from the program's own side."""
        salt, size, length = body[:16], int.from_bytes(body[16:20]), body[20]
        assert len(body) <= size and len(body) <= 4096
        theirs, sealed = body[21 : 21 + length], body[21 + length :]
        shared = self._key.exchange(ec.ECDH(), ec.EllipticCurvePublicKey.from_encoded_point(ec.SECP256R1(), theirs))
        secret = HKDF(hashes.SHA256(), 32, self._secret, b"WebPush: info\0" + self._point + theirs).derive(shared)
        key = HKDF(hashes.SHA256(), 16, salt, b"Content-Encoding: aes128gcm\0").derive(secret)
        nonce = HKDF(hashes.SHA256(), 12, salt, b"Content-Encoding: nonce\0").derive(secret)
        text, end, _ = AESGCM(key).decrypt(nonce, sealed, None).rpartition(b"\x02")
        assert end
        return text


def claims_of(authorization: str) -> dict:
    """What the server says of itself to a push service, its signature checked."""
    token, key = (part.partition("=")[2] for part in authorization.removeprefix("vapid ").split(", "))
    head, claims, signature = token.split(".")
    r, s = (int.from_bytes(half) for half in (unb64(signature)[:32], unb64(signature)[32:]))
    public = ec.EllipticCurvePublicKey.from_encoded_point(ec.SECP256R1(), unb64(key))
    public.verify(encode_dss_signature(r, s), f"{head}.{claims}".encode(), ec.ECDSA(hashes.SHA256()))
    return json.loads(unb64(claims))


class PushService:
    """All the push services there are. `answers` are the next statuses, or what goes wrong; then
    everything is taken."""

    def __init__(self) -> None:
        self.browsers: dict[str, Browser] = {}
        self.answers: list[int | Exception] = []
        self.asked: list[tuple[str, Mapping[str, str], bytes]] = []

    async def post(self, address: str, headers: Mapping[str, str], body: bytes) -> int:
        self.asked.append((address, headers, body))
        answer = self.answers.pop(0) if self.answers else 201
        if isinstance(answer, Exception):
            raise answer
        if answer == 201 and address in self.browsers:
            browser = self.browsers[address]
            browser.got.append(json.loads(browser.read(body)))
        return answer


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
        self.push = PushService()
        self.pace = 0.0  # seconds between two of its events about reading and writing alone
        self.clock = lambda: self.now
        self.timezone = "America/Sao_Paulo"  # the casa's; it changes at the next start
        self.work = 2  # a cheap hash: the real one is slow on purpose

    async def start(self) -> None:
        self.db = Database(self.path, self.timezone, clock=lambda: self.clock())
        await self.db.connect()
        await self.db.initialize()
        self.store = Store(self.db)
        self.identity = Identity(self.store, wait=self._wait, work=self.work)
        more = {} if self.static is None else {"static": self.static}
        settings = Settings(_env_file=None, database=self.path, timezone=self.timezone, backup=False)
        self.files = KeptFiles(settings.files, self.store)
        await self.files.start()
        self.engine = Engine(settings, self.store, self.llm, StoredConversa(self.store), self.files)
        self.notifications = Notifications(self.store, self.push.post, "https://example.duckdns.org", held=self.engine.held, wait=self._wait)
        self.credits = Credits(settings.low_credits, self.store, self.engine, self.llm, self.notifications)
        self.scheduler = Scheduler(settings, self.store, self.engine, self.files, self.notifications, self.credits)
        self.app = create_app(self.identity, self.store, self.engine.receive, self.engine.withdraw, self.files, self.notifications, over_the_limit=self.engine.over_the_limit, explain=self.engine.explain, try_relatorio=self.engine.try_relatorio, extratos=self.engine, trusted_proxies=self.proxies, beat=self.beat, pace=self.pace, dev=self.dev, **more)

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

    async def notified_phone(self, name: str = "Bruno", number: int = 1, **more) -> tuple[httpx.AsyncClient, Browser]:
        """A phone of theirs with notifications on."""
        phone = await self.logged_in(name, **more)
        browser = Browser(f"https://push.example.net/push/{name}-{number}")
        self.push.browsers[browser.address] = browser
        answer = await turn_on(phone, browser)
        assert answer.status_code == 201, answer.text
        await self.notifications.idle()
        assert browser.told == [("nheww", "As notificações estão ativas neste aparelho.")]
        browser.got.clear()
        return phone, browser

    async def notify(self) -> None:
        """nheww is done with everything so far, and what is to be told of it has been."""
        await self.engine.idle()
        await self.notifications.look()
        await self.notifications.idle()

    async def tick(self) -> float:
        """The scheduler does what is due by now. -> seconds until it looks again."""
        seconds = await self.scheduler.tick(self.now.astimezone(self.engine.settings.tz))
        await self.notifications.idle()
        return seconds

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


async def turn_on(phone: httpx.AsyncClient, browser: Browser) -> httpx.Response:
    return await phone.put("/api/notifications", json={"address": browser.address, "p256dh": browser.p256dh, "auth": browser.auth})


async def write(phone: httpx.AsyncClient, text: str, key: str) -> httpx.Response:
    """Send a message. `key` is what the device calls it."""
    return await phone.post("/api/conversa", json={"key": f"message-{key}", "text": text})


def _own_port() -> socket.socket:
    """A port that nothing takes while a casa restarts: below the ones the system gives to whoever asks
    for any, such as every connection the other tests make."""
    for _ in range(100):
        try:
            return listen("127.0.0.1", random.randrange(20_000, 32_000))
        except OSError:
            continue  # taken
    raise OSError("no free port")


class ServedCasa(Casa):
    """The same program on a real port of this computer: for a real browser, and for a feed that
    stays open, which a phone without a network cannot show."""

    site = ""

    async def start(self) -> None:
        await super().start()
        listening = listen("127.0.0.1", int(self.site.rpartition(":")[2])) if self.site else _own_port()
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
