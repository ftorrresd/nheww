"""The casa during a flood: Ana and Bruno write to each other, and every message is timed from the
moment it is sent until the other one's live feed shows it.

They do what the app does: a feed that is always open and one connection to send, both opened again
after a second when they are lost, and the same message sent again until it is accepted. It runs in
a container of flood.py and prints one line of JSON for each thing it timed.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import time
import uuid

from target import NAME, private, tls

TLS = tls("http/1.1")
AGAIN = 1.0  # seconds before trying again what failed
PATIENCE = 10.0  # seconds for an answer


def say(what: str, began: float, **more) -> None:
    now = time.time()
    print(json.dumps({"what": what, "at": began, "took": round(now - began, 4), **more}), flush=True)


class Line:
    """One connection, kept for the next request."""

    def __init__(self, address: str, cookie: str = "") -> None:
        self.address, self.cookie = address, cookie
        self.reader = self.writer = None

    async def ask(self, method: str, path: str, body: dict | None = None, *, stay: bool = False):
        """-> status, headers and body; with `stay` the body is still to be read."""
        try:
            async with asyncio.timeout(PATIENCE):
                if self.writer is None:
                    self.reader, self.writer = await asyncio.open_connection(
                        private(self.address), 443, ssl=TLS, server_hostname=NAME
                    )
                sent = json.dumps(body).encode() if body is not None else b""
                self.writer.write(
                    f"{method} {path} HTTP/1.1\r\nHost: {NAME}\r\nOrigin: https://{NAME}\r\nCookie: {self.cookie}\r\n"
                    f"Content-Type: application/json\r\nContent-Length: {len(sent)}\r\n\r\n".encode() + sent
                )
                first, *lines = (await self.reader.readuntil(b"\r\n\r\n")).decode().split("\r\n")
                headers = {k.lower(): v.strip() for k, _, v in (line.partition(":") for line in lines if line)}
                if stay:
                    return int(first.split()[1]), headers, b""
                answer = await self.reader.readexactly(int(headers.get("content-length", 0)))
            if headers.get("connection") == "close":
                self.leave()
            return int(first.split()[1]), headers, answer
        except BaseException:
            self.leave()
            raise

    def leave(self) -> None:
        if self.writer is not None:
            self.writer.close()
        self.reader = self.writer = None


LOST = (OSError, TimeoutError, asyncio.IncompleteReadError)


class Person:
    def __init__(self, name: str, address: str) -> None:
        self.name, self.address = name, address
        self.arrived: dict[str, asyncio.Event] = {}  # by the text of a message this one waits for
        self.connected = asyncio.Event()

    async def log_in(self, password: str) -> None:
        line = Line(self.address)
        status, headers, body = await line.ask("POST", "/api/login", {"login": self.name, "password": password})
        if status != 200:
            raise SystemExit(f"{self.name} could not log in: {status} {body.decode()}")
        self.cookie = headers["set-cookie"].partition(";")[0]
        line.leave()

    async def listen(self) -> None:
        at = 0
        while True:
            began, line = time.time(), Line(self.address, self.cookie)
            try:
                status, _, _ = await line.ask("GET", f"/api/conversa/live?after={at}", stay=True)
                if status == 200:
                    say("feed", began)
                    self.connected.set()
                    while True:
                        async with asyncio.timeout(40):
                            told = await line.reader.readuntil(b"\n\n")
                        news = json.loads(told[told.index(b"data: ") + 6 : told.rindex(b"}") + 1])
                        at = news["at"]
                        for item in news["items"]:
                            if waited := self.arrived.get(item["text"]):
                                waited.set()
            except LOST as exc:
                say("feed lost", began, why=type(exc).__name__)
            line.leave()
            await asyncio.sleep(AGAIN)

    async def write(self, other: Person, every: float, until: float) -> None:
        line, number = Line(self.address, self.cookie), 0
        while time.time() < until:
            began, number = time.time(), number + 1
            text = f"mensagem {number} de {self.name}"
            arrived = other.arrived[text] = asyncio.Event()
            message, tries = {"key": str(uuid.uuid4()), "text": text}, 0
            while True:
                tries += 1
                try:
                    status, _, _ = await line.ask("POST", "/api/conversa", message)
                    if status in (200, 201):
                        break
                except LOST as exc:
                    status = type(exc).__name__
                if time.time() > until + 20:
                    say("message", began, tries=tries, failed=str(status))
                    return
                await asyncio.sleep(AGAIN)
            try:
                async with asyncio.timeout(30):
                    await arrived.wait()
                say("message", began, tries=tries)
            except TimeoutError:
                say("message", began, tries=tries, failed="never arrived")
            await asyncio.sleep(max(0, began + every - time.time()))

    async def open_again(self, every: float, until: float) -> None:
        """The app opened anew: another connection, and the last messages."""
        while time.time() < until:
            began, line = time.time(), Line(self.address, self.cookie)
            try:
                status, _, _ = await line.ask("GET", "/api/conversa")
                say("opening", began, **({} if status == 200 else {"failed": str(status)}))
            except LOST as exc:
                say("opening", began, failed=type(exc).__name__)
            line.leave()
            await asyncio.sleep(every)


async def new_device(address: str, password: str, every: float, until: float) -> None:
    """Bruno logs in on another device. (Not Ana: the strangers know that login, and keep it from
    logging in, as docs/DESIGN.md says they can.)"""
    while time.time() < until:
        began, line = time.time(), Line(address)
        try:
            status, _, _ = await line.ask("POST", "/api/login", {"login": "Bruno", "password": password})
            say("login", began, **({} if status == 200 else {"failed": str(status)}))
        except LOST as exc:
            say("login", began, failed=type(exc).__name__)
        line.leave()
        await asyncio.sleep(every)


async def ssh(address: str, every: float, until: float) -> None:
    """Whether the server's SSH still greets who knocks: it starts a process for each."""
    while time.time() < until:
        began = time.time()
        try:
            async with asyncio.timeout(PATIENCE):
                reader, writer = await asyncio.open_connection(private(address), 22)
                greeting = await reader.readline()
            writer.close()
            say("ssh", began, **({} if greeting.startswith(b"SSH-") else {"failed": "no greeting"}))
        except LOST as exc:
            say("ssh", began, failed=type(exc).__name__)
        await asyncio.sleep(every)


async def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("target")
    parser.add_argument("password")
    parser.add_argument("--seconds", type=float, required=True)
    args = parser.parse_args()
    ana, bruno = Person("Ana", args.target), Person("Bruno", args.target)
    for person in (ana, bruno):
        await person.log_in(args.password)
    feeds = [asyncio.create_task(person.listen()) for person in (ana, bruno)]
    await asyncio.gather(ana.connected.wait(), bruno.connected.wait())
    print("ready", flush=True)
    until = time.time() + args.seconds
    await asyncio.gather(
        ana.write(bruno, 0.5, until), bruno.write(ana, 0.5, until),
        ana.open_again(2, until), bruno.open_again(2, until), ssh(args.target, 2, until),
        new_device(args.target, args.password, 3, until),
    )  # fmt: skip
    for feed in feeds:
        feed.cancel()


if __name__ == "__main__":
    asyncio.run(main())
