"""The strangers: they flood the stand-in server of `make flood` from many addresses at once.

It runs in a container of flood.py, on a network with no way out, and refuses any address that is
not private (target.py). Each process ends with a line of JSON: what it managed to do.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import os
import random
import re
import struct
import time
from asyncio import sslproto
from collections import Counter

from target import NAME, private, tls

PROCESSES = 2
# How many of each kind keep going at once, in each process.
KINDS = {"connections": 1200, "slow": 300, "requests": 60, "forged": 60, "guesses": 120, "large": 20, "unread": 100}
STREAMS = 100  # requests at the same time in one HTTP/2 connection

# Python keeps 256 KB for each encrypted connection, which would be the strangers' own limit.
sslproto.SSLProtocol.max_size = 16 * 1024

did: Counter[str] = Counter()
H1, ANY = tls("http/1.1"), tls("h2", "http/1.1")


async def opened(args, protocol=H1):
    """A connection from any of the strangers' addresses."""
    source = random.choice(args.sources)
    target = args.target6 if ":" in source else args.target
    did["tried"] += 1
    async with asyncio.timeout(10):
        streams = await asyncio.open_connection(
            private(target), 443, ssl=protocol, server_hostname=NAME, local_addr=(source, 0)
        )
    did["opened"] += 1
    return streams


async def connections(args):
    """Opened, and nothing said."""
    reader, writer = await opened(args)
    try:
        await reader.read()
    finally:
        writer.close()


async def slow(args):
    """A request that never ends: half of them in the headers, half in what is sent."""
    reader, writer = await opened(args)
    try:
        if random.random() < 0.5:
            writer.write(f"GET / HTTP/1.1\r\nHost: {NAME}\r\n".encode())
            more = b"x-more: 1\r\n"
        else:
            writer.write(
                f"POST /api/login HTTP/1.1\r\nHost: {NAME}\r\nOrigin: https://{NAME}\r\n"
                "Content-Type: application/json\r\nContent-Length: 1000\r\n\r\n".encode()
            )
            more = b" "
        began = time.monotonic()
        while not reader.at_eof() and not writer.is_closing():
            writer.write(more)
            await writer.drain()
            try:
                async with asyncio.timeout(1):
                    if await reader.read(4096):
                        break
            except TimeoutError:
                pass
        did["slow_seconds"] += int(time.monotonic() - began)
        did["slow_ended"] += 1
    finally:
        writer.close()


async def guesses(args):
    """Passwords, for a login that exists and for invented ones."""
    reader, writer = await opened(args)
    try:
        while True:
            name = "Ana" if random.random() < 0.2 else f"pessoa {random.randrange(10**9)}"
            body = json.dumps({"login": name, "password": "um palpite qualquer"}).encode()
            writer.write(
                f"POST /api/login HTTP/1.1\r\nHost: {NAME}\r\nOrigin: https://{NAME}\r\n"
                f"Content-Type: application/json\r\nContent-Length: {len(body)}\r\n\r\n".encode() + body
            )
            async with asyncio.timeout(30):
                head = await reader.readuntil(b"\r\n\r\n")
                status, lines = head[9:12].decode(), head.lower().split(b"\r\n")
                length = next((int(x[15:]) for x in lines if x.startswith(b"content-length:")), 0)
                await reader.readexactly(length)
            did[f"guess_{status}"] += 1
            if b"connection: close" in lines:
                return
    finally:
        writer.close()


async def large(args):
    """What is said to be a gigabyte, and sent for as long as someone reads it."""
    reader, writer = await opened(args)
    try:
        writer.write(
            f"POST /api/login HTTP/1.1\r\nHost: {NAME}\r\nOrigin: https://{NAME}\r\n"
            "Content-Type: application/json\r\nContent-Length: 1000000000\r\n\r\n".encode()
        )
        while not reader.at_eof() and not writer.is_closing():
            writer.write(b" " * 65536)
            did["large_sent"] += 65536
            async with asyncio.timeout(10):
                await writer.drain()
                await asyncio.sleep(0)
    finally:
        writer.transport.abort()


async def unread(args):
    """Answers that are asked for and never read, the longest there is."""
    reader, writer = await opened(args)
    writer.transport.pause_reading()
    try:
        longest = next((path for path in args.paths if path.endswith(".js")), "/")
        asked = f"GET {longest} HTTP/1.1\r\nHost: {NAME}\r\n\r\n".encode()
        writer.write(asked * 20)
        did["unread_asked"] += 20
        await asyncio.sleep(60)
    finally:
        writer.transport.abort()


# --- many requests --------------------------------------------------------------------------------


def _asked(args, cookie: bool) -> tuple[str, str]:
    return random.choice(args.paths), f"__Host-nheww={random.getrandbits(256):064x}" if cookie else ""


async def _one_by_one(args, cookie: bool, kind: str, reader, writer):
    """HTTP/1.1: the next one as soon as the last one is answered."""
    while True:
        path, token = _asked(args, cookie)
        writer.write(f"GET {path} HTTP/1.1\r\nHost: {NAME}\r\nCookie: {token}\r\n\r\n".encode())
        did[f"{kind}_asked"] += 1
        async with asyncio.timeout(30):
            head = (await reader.readuntil(b"\r\n\r\n")).lower()
            length = re.search(rb"content-length: (\d+)", head)
            await reader.readexactly(int(length[1]) if length else 0)
        did[f"{kind}_{head[9:12].decode()}"] += 1
        if b"connection: close" in head:
            return


# HTTP/2, as little of it as it takes to ask, where the server has it.


def _frame(kind: int, flags: int, stream: int, body: bytes = b"") -> bytes:
    return struct.pack(">I", len(body))[1:] + bytes([kind, flags]) + struct.pack(">I", stream) + body


def _text(value: str) -> bytes:
    return bytes([len(value)]) + value.encode()  # shorter than 127, not compressed


def _headers(path: str, cookie: str) -> bytes:
    asked = b"\x82\x87\x04" + _text(path) + b"\x01" + _text(NAME)
    return asked + (b"\x0f\x11" + _text(cookie) if cookie else b"")


async def _many(args, cookie: bool, kind: str):
    """Many requests at once in one connection, a new one for each that is answered."""
    reader, writer = await opened(args, ANY)
    try:
        if writer.get_extra_info("ssl_object").selected_alpn_protocol() != "h2":
            return await _one_by_one(args, cookie, kind, reader, writer)
        everything = _frame(4, 0, 0, struct.pack(">HI", 4, 2**30)) + _frame(8, 0, 0, struct.pack(">I", 2**30))
        writer.write(b"PRI * HTTP/2.0\r\n\r\nSM\r\n\r\n" + everything)
        stream, room = 1, STREAMS
        while True:
            asking = b""
            for _ in range(room):
                path, token = _asked(args, cookie)
                asking += _frame(1, 5, stream, _headers(path, token))
                stream += 2
            did[f"{kind}_asked"] += room
            writer.write(asking)
            await writer.drain()
            room = 0
            while room == 0:
                async with asyncio.timeout(30):
                    head = await reader.readexactly(9)
                    body = await reader.readexactly(int.from_bytes(head[:3], "big"))
                what, flags = head[3], head[4]
                if what == 7:
                    did[f"{kind}_sent_away"] += 1
                    return
                if what == 4 and not flags & 1:
                    writer.write(_frame(4, 1, 0))
                if what == 6 and not flags & 1:
                    writer.write(_frame(6, 1, 0, body))
                if what == 3 or (what in (0, 1) and flags & 1):
                    did[f"{kind}_answered"] += 1
                    room += 1
    finally:
        writer.close()


async def requests(args):
    await _many(args, False, "requests")


async def forged(args):
    await _many(args, True, "forged")


# --- all together --------------------------------------------------------------------------------


async def _keep(one, args):
    await asyncio.sleep(random.random() * 2)
    while True:
        try:
            await one(args)
        except (OSError, TimeoutError, asyncio.IncompleteReadError, asyncio.LimitOverrunError) as exc:
            did[f"failed_{type(exc).__name__}"] += 1
        await asyncio.sleep(0.05)


async def _flood(args):
    tasks = []
    for kind in args.kinds:
        for _ in range(KINDS[kind]):
            tasks.append(asyncio.create_task(_keep(globals()[kind], args)))
    await asyncio.sleep(args.seconds)
    print(json.dumps(did), flush=True)
    os._exit(0)  # everything it holds open ends with it, as when a stranger gives up


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("target")
    parser.add_argument("target6")
    parser.add_argument("--sources", type=lambda s: s.split(","), required=True)
    parser.add_argument("--paths", type=lambda s: s.split(","), default=["/"])
    parser.add_argument("--kinds", type=lambda s: s.split(","), default=list(KINDS))
    parser.add_argument("--seconds", type=float, default=30)
    args = parser.parse_args()
    private(args.target), private(args.target6)
    args.seconds = min(args.seconds, 120)
    children = []
    for _ in range(PROCESSES):
        if (child := os.fork()) == 0:
            random.seed()
            asyncio.run(_flood(args))
        children.append(child)
    for child in children:
        if os.waitpid(child, 0)[1]:
            raise SystemExit("The strangers could not go on.")


if __name__ == "__main__":
    main()
