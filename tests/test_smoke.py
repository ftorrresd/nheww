"""The real program, started as its own process, talking HTTP to a stand-in DeepSeek server, on
the test's database file (which the test reads at the same time). Nothing inside nheww is
replaced."""

from __future__ import annotations

import asyncio
import json
import os
import signal
import sys
import time
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

from nheww.conversa import StoredConversa
from nheww.db import Database
from nheww.models import Inbound


class FakeDeepSeek:
    """Answers POST /chat/completions with queued assistant messages, OpenAI wire format."""

    def __init__(self) -> None:
        self.requests: list[dict] = []
        self.replies: list[dict] = []
        self.base = ""
        self._server: asyncio.Server | None = None

    async def start(self) -> None:
        self._server = await asyncio.start_server(self._serve, "127.0.0.1", 0)
        self.base = f"http://127.0.0.1:{self._server.sockets[0].getsockname()[1]}"

    async def stop(self) -> None:
        self._server.close()

    def tool_call(self, name: str, arguments: dict) -> None:
        call = {"id": f"call_{len(self.replies)}", "type": "function", "function": {"name": name, "arguments": json.dumps(arguments)}}
        self.replies.append({"role": "assistant", "content": None, "reasoning_content": "hmm", "tool_calls": [call]})

    def say(self, text: str) -> None:
        self.replies.append({"role": "assistant", "content": text})

    async def _serve(self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        """One request to a connection, which is closed after the answer."""
        head = (await reader.readuntil(b"\r\n\r\n")).decode().split("\r\n")
        headers = {name.lower(): value.strip() for name, _, value in (line.partition(":") for line in head[1:])}
        body = json.loads(await reader.readexactly(int(headers["content-length"])))
        assert head[0].startswith("POST /chat/completions ")
        self.requests.append(body | {"authorization": headers["authorization"]})
        message = self.replies.pop(0)
        answer = json.dumps({
            "id": "c", "object": "chat.completion", "created": int(time.time()), "model": "deepseek-flash",
            "choices": [{"index": 0, "finish_reason": "tool_calls" if message.get("tool_calls") else "stop", "message": message}],
            "usage": {"prompt_tokens": 1200, "completion_tokens": 80, "total_tokens": 1280},
        }).encode()
        writer.write(
            b"HTTP/1.1 200 OK\r\nContent-Type: application/json\r\nConnection: close\r\n"
            b"Content-Length: %d\r\n\r\n" % len(answer) + answer
        )
        await writer.drain()
        writer.close()


@pytest.fixture
async def deepseek():
    server = FakeDeepSeek()
    await server.start()
    yield server
    await server.stop()


def environment(deepseek: FakeDeepSeek, database: Path, **extra: str) -> dict[str, str]:
    keep = {k: v for k, v in os.environ.items() if not k.startswith(("NHEWW_", "DEEPSEEK_"))}
    return keep | {
        "NHEWW_BACKUP": "false",  # these processes live for a few seconds
        "NHEWW_DATABASE": str(database), "DEEPSEEK_API_KEY": "sk-smoke", "NHEWW_LLM_BASE_URL": deepseek.base, **extra,
    }


async def until(condition, process: asyncio.subprocess.Process, seconds: float = 30) -> None:
    """Wait for something the process does, and no longer than it lives."""
    async with asyncio.timeout(seconds):
        while process.returncode is None and not await condition():  # noqa: ASYNC110 - it waits for another process
            await asyncio.sleep(0.05)


LUNCH = {
    "kind": "expense", "amount": 45, "date": "2026-12-01", "description": "Almoço",
    "category": "Restaurantes", "method": "pix", "counterparty": "Sabor Mineiro",
}


async def test_the_process_works_what_was_queued_and_stops_cleanly(db, store, ana, deepseek, tmp_path):
    deepseek.tool_call("record_transaction", LUNCH)
    deepseek.say("✅ Registrei o almoço, Ana.")
    # The settings file of an earlier version still has settings that are gone: they are not
    # read, whatever they say.
    (tmp_path / ".env").write_text(
        "NHEWW_ACCESS_KEY=antiga-9f3\nNHEWW_DAILY_SUMMARY=true\nNHEWW_WEEKLY_SUMMARY=às segundas\n", encoding="utf-8",
    )
    # There is no way in yet: the message was queued before the program started.
    await store.receive(Inbound(ana.id, key="10", text="paguei 45 no almoço, pix"))
    env = environment(deepseek, db.path, NHEWW_DAILY_SUMMARY="às 10h")
    started = time.time()
    process = await asyncio.create_subprocess_exec(
        sys.executable, "-m", "nheww", "run", env=env, cwd=tmp_path, stderr=asyncio.subprocess.PIPE,
    )

    async def answered() -> bool:
        return any(item["direction"] == "out" for item in await store.conversa())

    try:
        await until(answered, process)
    finally:
        # What `docker stop` sends. It arrives right after the answer was written, before the
        # thread is cleared: the message in progress is given the time to finish.
        if process.returncode is None:
            process.send_signal(signal.SIGTERM)
        _, stderr = await asyncio.wait_for(process.communicate(), 30)
    log = stderr.decode()

    assert process.returncode == 0, log
    # The message, the answer and the entry, settled at once, with nothing about the subject.
    said, answer, entry = await store.conversa()
    assert (said["text"], answer["text"], answer["standing"]) == ("paguei 45 no almoço, pix", "✅ Registrei o almoço, Ana.", None)
    assert (entry["kind"], entry["done"], entry["entry"]["amount"]) == ("entry", "registrado", "45.00")
    assert await store.queued_count() == 0
    [tx] = await store.find_transactions()
    assert (tx["amount"], tx["method"], tx["person"], tx["category"]) == ("45.00", "pix", "Ana", "Restaurantes")

    # What actually went to "DeepSeek": the key, thinking settings, the tools, and on the second
    # request the first answer's reasoning sent back together with the tool result.
    first, second = deepseek.requests
    assert first["authorization"] == "Bearer sk-smoke" and first["model"] == "deepseek-flash"
    assert first["thinking"] == {"type": "enabled"} and len(first["tools"]) == 9
    assert "paguei 45 no almoço, pix" in first["messages"][1]["content"]
    assert second["messages"][2]["reasoning_content"] == "hmm"
    assert json.loads(second["messages"][3]["content"])["transaction"]["id"] == 1

    assert "nheww is running" in log and "stopping" in log
    assert "sk-smoke" not in log and "Traceback" not in log
    assert Path("/tmp/nheww.alive").stat().st_mtime >= started - 1  # the healthcheck's heartbeat


async def test_the_process_runs_with_nothing_to_do_gives_up_old_questions_and_stops(db, store, ana, deepseek, tmp_path):
    """With no way in yet, it still starts, runs the scheduler and stops when told to."""
    thread = await store.create_thread(ana.id)
    asked = await StoredConversa(store).ask("Pix ou cartão?", [], person=ana.id, thread_id=thread)
    await store.wait_on_thread(thread, datetime.now(UTC) - timedelta(minutes=1))
    process = await asyncio.create_subprocess_exec(
        sys.executable, "-m", "nheww", "run", env=environment(deepseek, db.path), cwd=tmp_path, stderr=asyncio.subprocess.PIPE,
    )

    async def told() -> bool:
        return any(item["kind"] == "notice" for item in await store.conversa())

    try:
        await until(told, process)
    finally:
        if process.returncode is None:
            process.send_signal(signal.SIGTERM)
        _, stderr = await asyncio.wait_for(process.communicate(), 30)
    assert process.returncode == 0, stderr.decode()
    [notice] = [item for item in await store.conversa() if item["kind"] == "notice"]
    assert notice["reply_to"] == asked and await store.open_questions() == []
    assert deepseek.requests == [] and "Traceback" not in stderr.decode()


async def test_a_second_process_on_the_same_database_refuses_to_start(deepseek, tmp_path):
    """Two of them on one database file would work the same queue twice. The first holds it;
    the second exits at once, and the first is not disturbed."""
    path = tmp_path / "nheww.db"
    first = Database(path)
    first.claim()  # what a running `nheww run` holds
    try:
        process = await asyncio.create_subprocess_exec(
            sys.executable, "-m", "nheww", "run", env=environment(deepseek, path), cwd=tmp_path, stderr=asyncio.subprocess.PIPE,
        )
        _, stderr = await asyncio.wait_for(process.communicate(), 30)
        log = stderr.decode()
        assert process.returncode == 1 and "Traceback" not in log
        assert f"Cannot start: another nheww is already running on {path}" in log
        assert "nheww is running" not in log
    finally:
        await first.close()


async def test_the_process_refuses_to_start_without_a_deepseek_key(deepseek, tmp_path):
    process = await asyncio.create_subprocess_exec(
        sys.executable, "-m", "nheww", "run", env=environment(deepseek, tmp_path / "nheww.db", DEEPSEEK_API_KEY=""),
        cwd=tmp_path, stderr=asyncio.subprocess.PIPE,
    )
    _, stderr = await asyncio.wait_for(process.communicate(), 30)
    assert process.returncode == 1 and "Missing configuration: DEEPSEEK_API_KEY" in stderr.decode()


async def test_init_and_backup_from_the_command_line_and_a_database_it_cannot_use(deepseek, tmp_path):
    """A missing database file is created with the schema; a backup is a complete copy; a
    database from a newer nheww, or from before migrations, stops nheww at the start, and
    is left as it was found."""
    path = tmp_path / "data" / "nheww.db"
    env = environment(deepseek, path)

    async def nheww(command: str) -> tuple[int | None, str, str]:
        process = await asyncio.create_subprocess_exec(
            sys.executable, "-m", "nheww", command, env=env, cwd=tmp_path,
            stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE,
        )
        out, err = await asyncio.wait_for(process.communicate(), 30)
        return process.returncode, out.decode(), err.decode()

    assert not path.exists()
    code, out, err = await nheww("init")
    assert code == 0 and out.startswith("database ready: ran 0001_first_schema"), err
    assert (await nheww("init"))[:2] == (0, "database already up to date\n")
    database = Database(path)
    await database.connect()
    try:
        assert await database.fetchval("SELECT count(*) FROM users") == 0
        await database.execute("INSERT INTO users (name, name_key) VALUES ('Ana', 'ana')")

        # A backup, taken while another process has the database open, next to it.
        code, out, err = await nheww("backup")
        copy = Path(out.strip())
        assert code == 0 and copy.parent == path.parent / "backups" and copy.name.startswith("nheww-"), err
        backup = Database(copy)
        await backup.connect()
        assert await backup.initialize() == []  # the same version, found again
        assert await backup.fetchval("SELECT count(*) FROM users") == 1
        await backup.close()

        for version, reason in ((999, "The database is at version 999: a newer nheww made it"), (0, "The database was made before nheww had migrations")):
            await database.execute(f"PRAGMA user_version = {version}")
            for command in ("run", "init"):
                code, _, err = await nheww(command)
                assert code == 1 and "Traceback" not in err
                assert f"Cannot start: {reason}" in err
            assert await database.fetchval("PRAGMA user_version") == version
        assert await database.fetchval("SELECT count(*) FROM users") == 1
        # It can still be copied, as it is.
        code, out, err = await nheww("backup")
        assert code == 0 and Path(out.strip()).exists(), err
    finally:
        await database.close()


async def test_the_terminal_chat_is_gone(deepseek, tmp_path):
    process = await asyncio.create_subprocess_exec(
        sys.executable, "-m", "nheww", "console", env=environment(deepseek, tmp_path / "nheww.db"), cwd=tmp_path,
        stdin=asyncio.subprocess.DEVNULL, stderr=asyncio.subprocess.PIPE,
    )
    _, stderr = await asyncio.wait_for(process.communicate(), 30)
    assert process.returncode == 2 and "invalid choice: 'console'" in stderr.decode()
    assert list(tmp_path.iterdir()) == []
