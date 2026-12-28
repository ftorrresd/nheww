"""Whether nheww still works, part by part, and what brings it back when one of them stops."""

from __future__ import annotations

import asyncio
import json
import os
import signal
import subprocess
import sys
import time
from pathlib import Path

import pytest

from nheww.files import KeptFiles
from nheww.llm import OutOfCredits
from nheww.models import Inbound
from nheww.scheduler import Scheduler
from tests.helpers import ANA, say

MINUTE = 60.0


class Clock:
    """Seconds that pass when the test says so."""

    def __init__(self) -> None:
        self.now = 1000.0

    def __call__(self) -> float:
        return self.now

    def pass_time(self, seconds: float) -> None:
        self.now += seconds


def text(body: str) -> Inbound:
    return Inbound(ANA.id, key=body, text=body)


async def test_the_queue_has_stopped_when_what_someone_sent_is_left_there(store, engine, ana):
    clock = engine.monotonic = Clock()
    clock.pass_time(600 * MINUTE)
    assert not await engine.stopped()  # nothing was sent, for hours
    await store.receive(text("paguei 45 no almoço"))  # and nobody works on it
    assert not await engine.stopped()
    clock.pass_time(9 * MINUTE)
    assert not await engine.stopped()
    clock.pass_time(2 * MINUTE)
    assert await engine.stopped()


async def test_a_queue_that_moves_slowly_or_is_held_has_not_stopped(store, engine, llm, ana):
    """A long document takes many answers of the model; without credits the queue waits on purpose."""
    clock, answer = Clock(), asyncio.Event()
    engine.monotonic = clock
    asked = llm.chat

    async def slow(messages, tools):
        await answer.wait()
        answer.clear()
        return await asked(messages, tools)

    llm.chat = slow
    llm.queue(say("Certo."), OutOfCredits("insufficient balance"))
    await store.receive(text("oi"))
    await store.receive(text("e aí"))
    working = asyncio.create_task(engine.start())
    assert not await engine.stopped()
    clock.pass_time(9 * MINUTE)
    answer.set()
    while await store.queued_count() == 2:  # noqa: ASYNC110 - it waits for a line of the database
        await asyncio.sleep(0)
    clock.pass_time(9 * MINUTE)
    assert not await engine.stopped()  # 18 minutes in all, but it moved half-way
    clock.pass_time(2 * MINUTE)
    assert await engine.stopped()  # the model never answered the second one

    answer.set()
    await working
    assert await engine.held() and await store.queued_count() == 1
    clock.pass_time(600 * MINUTE)
    assert not await engine.stopped()


async def test_the_scheduler_has_stopped_when_it_does_not_wake_or_never_ends(settings, store, engine, ana):
    clock = engine.monotonic = Clock()
    scheduler = Scheduler(settings, store, engine, KeptFiles(settings.files, store))
    assert not scheduler.stopped()  # about to start

    # Asleep for as long as it said it would be, however long that is.
    running = asyncio.create_task(scheduler.run())
    await asyncio.sleep(0.05)
    clock.pass_time(29 * 24 * 60 * MINUTE)
    assert not scheduler.stopped()
    clock.pass_time(2 * 24 * 60 * MINUTE)
    assert scheduler.stopped()

    # Woken, it looks again and is well; ended, it is not, whatever the hour.
    scheduler.notify()
    await asyncio.sleep(0.05)
    assert not scheduler.stopped()
    running.cancel()
    await asyncio.wait([running])
    assert scheduler.stopped()

    # Something it does never ends.
    never = asyncio.Event()
    engine.sweep = never.wait
    stuck = Scheduler(settings, store, engine, KeptFiles(settings.files, store))
    running = asyncio.create_task(stuck.run())
    await asyncio.sleep(0.05)
    clock.pass_time(9 * MINUTE)
    assert not stuck.stopped()
    clock.pass_time(2 * MINUTE)
    assert stuck.stopped()
    running.cancel()
    await asyncio.wait([running])


# --- what Docker runs ----------------------------------------------------------------------------


class Program:
    """A process that stands for nheww, and what it says of itself."""

    def __init__(self, folder: Path, port: int, code: str) -> None:
        self.folder, self.port = folder, port
        self.process = subprocess.Popen([sys.executable, "-c", code], stdout=subprocess.PIPE)
        self.process.stdout.readline()

    def says(self, *stopped: str, ago: float = 0) -> None:
        file = self.folder / "nheww.alive"
        file.write_text(json.dumps({"pid": self.process.pid, "port": self.port, "stopped": stopped}))
        os.utime(file, (time.time() - ago,) * 2)

    async def check(self, *options: str) -> tuple[int, str]:
        check = await asyncio.create_subprocess_exec(
            sys.executable, "-m", "nheww.health", *options, env=os.environ | {"TMPDIR": str(self.folder)},
            stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.STDOUT,
        )
        out, _ = await asyncio.wait_for(check.communicate(), 20)
        return check.returncode, out.decode().strip()


OBEDIENT = "import time; print(flush=True); time.sleep(60)"
DEAF = "import signal, time; signal.signal(signal.SIGTERM, signal.SIG_IGN); print(flush=True); time.sleep(60)"


@pytest.fixture
async def http():
    async def answer(reader, writer):
        await reader.readuntil(b"\r\n\r\n")
        writer.write(b"HTTP/1.1 200 OK\r\nContent-Length: 0\r\nConnection: close\r\n\r\n")
        writer.close()

    server = await asyncio.start_server(answer, "127.0.0.1", 0)
    yield server
    server.close()


@pytest.fixture
def program(tmp_path, http):
    made = []

    def make(code: str = OBEDIENT) -> Program:
        made.append(Program(tmp_path, http.sockets[0].getsockname()[1], code))
        return made[-1]

    yield make
    for one in made:
        one.process.kill()
        one.process.communicate()


async def test_each_part_that_stops_fails_the_check_on_its_own(program, http):
    nheww = program()
    code, out = await nheww.check()
    assert code == 1 and "has not started" in out

    nheww.says()
    assert await nheww.check() == (0, "everything works")
    for part in ("the queue", "the scheduler"):
        nheww.says(part)
        assert await nheww.check() == (1, f"stopped: {part}")
    nheww.says(ago=120)  # its event loop hangs, so it says nothing any more
    assert await nheww.check() == (1, "stopped: the program")
    nheww.says()
    http.close()
    assert await nheww.check() == (1, "stopped: the HTTP interface")


async def test_the_third_failure_in_a_row_stops_the_program_so_that_docker_starts_it_again(program):
    nheww = program()
    nheww.says("the scheduler")
    for _ in range(4):  # only looking changes nothing
        await nheww.check()
    for _ in range(2):
        assert (await nheww.check("--restart"))[0] == 1
    nheww.says()  # it recovered by itself: the count starts again
    assert (await nheww.check("--restart"))[0] == 0
    nheww.says("the scheduler")
    for _ in range(2):
        await nheww.check("--restart")
    assert nheww.process.poll() is None
    code, out = await nheww.check("--restart")
    assert code == 1 and out.startswith("stopped: the scheduler")
    assert nheww.process.wait(5) == -signal.SIGTERM


async def test_a_program_that_does_not_obey_is_killed(program):
    nheww = program(DEAF)
    nheww.says(ago=120)
    for _ in range(3):
        await nheww.check("--restart")
    assert nheww.process.poll() is None
    await nheww.check("--restart")
    assert nheww.process.wait(5) == -signal.SIGKILL
