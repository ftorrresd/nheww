"""The real program, started as its own process, talking HTTP to stand-in Telegram and DeepSeek
servers, on the test's database file (which the test reads at the same time). Nothing inside
nheww is replaced."""

from __future__ import annotations

import asyncio
import json
import os
import signal
import sys
import time
from pathlib import Path

import pytest
from aiohttp import web

from nheww.db import Database
from tests.fake_telegram import FakeTelegram
from tests.helpers import card

SMOKE_KEY = "chave-smoke-9f3"


class FakeDeepSeek:
    """Answers POST /chat/completions with queued assistant messages, OpenAI wire format."""

    def __init__(self) -> None:
        self.requests: list[dict] = []
        self.replies: list[dict] = []
        self.base = ""
        self._runner: web.AppRunner | None = None

    async def start(self, host: str = "127.0.0.1", port: int = 0) -> None:
        app = web.Application()
        app.router.add_post("/chat/completions", self._chat)
        self._runner = web.AppRunner(app)
        await self._runner.setup()
        await web.TCPSite(self._runner, host, port).start()
        self.base = f"http://{host}:{self._runner.addresses[0][1]}"

    async def stop(self) -> None:
        await self._runner.cleanup()

    def tool_call(self, name: str, arguments: dict) -> None:
        call = {"id": f"call_{len(self.replies)}", "type": "function", "function": {"name": name, "arguments": json.dumps(arguments)}}
        self.replies.append({"role": "assistant", "content": None, "reasoning_content": "hmm", "tool_calls": [call]})

    def say(self, text: str) -> None:
        self.replies.append({"role": "assistant", "content": text})

    async def _chat(self, request: web.Request) -> web.Response:
        self.requests.append(await request.json() | {"authorization": request.headers.get("authorization")})
        message = self.replies.pop(0)
        return web.json_response({
            "id": "c", "object": "chat.completion", "created": int(time.time()), "model": "deepseek-flash",
            "choices": [{"index": 0, "finish_reason": "tool_calls" if message.get("tool_calls") else "stop", "message": message}],
            "usage": {"prompt_tokens": 1200, "completion_tokens": 80, "total_tokens": 1280},
        })


@pytest.fixture
async def deepseek():
    server = FakeDeepSeek()
    await server.start()
    yield server
    await server.stop()


@pytest.fixture
async def telegram():
    server = FakeTelegram()
    await server.start()
    yield server
    await server.stop()


def environment(deepseek: FakeDeepSeek, database: Path, **extra: str) -> dict[str, str]:
    keep = {k: v for k, v in os.environ.items() if not k.startswith(("NHEWW_", "TELEGRAM_", "DEEPSEEK_"))}
    return keep | {
        "NHEWW_BACKUP": "false",  # these processes live for a few seconds
        "NHEWW_DATABASE": str(database), "DEEPSEEK_API_KEY": "sk-smoke", "NHEWW_LLM_BASE_URL": deepseek.base,
        "NHEWW_ACCESS_KEY": SMOKE_KEY, **extra,
    }


LUNCH = {
    "kind": "expense", "amount": 45, "date": "2026-12-01", "description": "Almoço",
    "category": "Restaurantes", "method": "pix", "counterparty": "Sabor Mineiro",
}


async def test_bot_process_handles_a_message_and_stops_cleanly(db, store, ana, telegram, deepseek, tmp_path):
    deepseek.tool_call("record_transaction", LUNCH)
    deepseek.say("✅ Gasto registrado com sucesso.\nAlmoço — <b>R$ 45,00</b>, Pix, Restaurantes (#1)")
    # The bot's token comes from a settings file of an earlier version, which still has the
    # settings of the reports: they are not read, whatever they say.
    (tmp_path / ".env").write_text(
        "TELEGRAM_BOT_TOKEN=123:smoke\n"
        "NHEWW_DAILY_SUMMARY=true\nNHEWW_WEEKLY_SUMMARY=às segundas\nNHEWW_MONTHLY_SUMMARY=\n",
        encoding="utf-8",
    )
    env = environment(deepseek, db.path, NHEWW_TELEGRAM_API_URL=telegram.base, NHEWW_DAILY_SUMMARY="às 10h")
    started = time.time()
    process = await asyncio.create_subprocess_exec(
        sys.executable, "-m", "nheww", "run", env=env, cwd=tmp_path, stderr=asyncio.subprocess.PIPE,
    )
    try:
        telegram.push(message=telegram.message(10, text="paguei 45 no almoço, pix"))
        await telegram.until(lambda: telegram.sent(), seconds=30)
    finally:
        # What `docker stop` sends. It arrives right after the answer went out, before the
        # thread is cleared in the database: the message in progress is given the time to finish.
        process.send_signal(signal.SIGTERM)
        _, stderr = await asyncio.wait_for(process.communicate(), 30)
    log = stderr.decode()

    assert process.returncode == 0, log
    # One message: the answer with the card of the entry under it, settled at once, with
    # nothing about the subject itself.
    assert [m["text"] for m in telegram.raw()] == [
        "✅ Gasto registrado com sucesso.\nAlmoço — <b>R$ 45,00</b>, Pix, Restaurantes (#1)\n\n"
        + card("Sabor Mineiro", "R$ 45,00", "Restaurantes", "Pix", 1, date="01/12/2026"),
    ]
    assert [c["command"] for c in telegram.sent("setMyCommands")[0]["commands"]] == ["entrar", "ajuda"]
    [tx] = await store.find_transactions()
    assert (tx["amount"], tx["method"], tx["person"], tx["category"]) == ("45.00", "pix", "Ana", "Restaurantes")

    # What actually went to "DeepSeek": the key, thinking settings, the tools, and on the second
    # request the first answer's reasoning sent back together with the tool result.
    first, second = deepseek.requests
    assert first["authorization"] == "Bearer sk-smoke" and first["model"] == "deepseek-flash"
    assert first["thinking"] == {"type": "enabled"} and len(first["tools"]) == 12
    assert "paguei 45 no almoço, pix" in first["messages"][1]["content"]
    assert second["messages"][2]["reasoning_content"] == "hmm"
    assert json.loads(second["messages"][3]["content"])["transaction"]["id"] == 1

    assert "connected to Telegram as @nheww_bot" in log
    # No secret in the logs, and none sent to the model: not the tokens, not the access key.
    for secret in ("sk-smoke", "123:smoke", SMOKE_KEY):
        assert secret not in log
    assert SMOKE_KEY not in json.dumps(deepseek.requests)
    assert "Traceback" not in log
    assert Path("/tmp/nheww.alive").stat().st_mtime >= started - 1  # the healthcheck's heartbeat


async def test_a_second_bot_on_the_same_database_refuses_to_start(deepseek, telegram, tmp_path):
    """Two bots on one database file would work the same queue twice. The first holds it; the
    second exits at once, before reaching Telegram, and the first is not disturbed."""
    path = tmp_path / "nheww.db"
    first = Database(path)
    first.claim()  # what a running `nheww run` holds
    try:
        env = environment(deepseek, path, TELEGRAM_BOT_TOKEN="123:smoke", NHEWW_TELEGRAM_API_URL=telegram.base)
        process = await asyncio.create_subprocess_exec(
            sys.executable, "-m", "nheww", "run", env=env, cwd=tmp_path, stderr=asyncio.subprocess.PIPE,
        )
        _, stderr = await asyncio.wait_for(process.communicate(), 30)
        log = stderr.decode()
        assert process.returncode == 1 and "Traceback" not in log
        assert f"Cannot start: another nheww is already running on {path}" in log
        assert telegram.calls == []
    finally:
        await first.close()


async def test_bot_process_refuses_to_start_without_a_usable_access_key(deepseek, telegram, tmp_path):
    for value, reason in (("", "NHEWW_ACCESS_KEY is not set"), ("abc", "at least 4 characters"), ("/comando-x", "cannot start with '/'")):
        env = environment(deepseek, tmp_path / "nheww.db", TELEGRAM_BOT_TOKEN="123:smoke", NHEWW_TELEGRAM_API_URL=telegram.base, NHEWW_ACCESS_KEY=value)
        process = await asyncio.create_subprocess_exec(
            sys.executable, "-m", "nheww", "run", env=env, cwd=tmp_path, stderr=asyncio.subprocess.PIPE,
        )
        _, stderr = await asyncio.wait_for(process.communicate(), 30)
        assert process.returncode == 1 and reason in stderr.decode()
    assert telegram.calls == []  # it never got as far as Telegram


async def test_init_and_backup_from_the_command_line_and_a_database_it_cannot_use(deepseek, telegram, tmp_path):
    """A missing database file is created with the schema; a backup is a complete copy; a
    database from a newer nheww, or from before migrations, stops the bot before it reaches
    Telegram, and is left as it was found."""
    path = tmp_path / "data" / "nheww.db"
    env = environment(deepseek, path, TELEGRAM_BOT_TOKEN="123:smoke", NHEWW_TELEGRAM_API_URL=telegram.base)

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
        await database.execute("INSERT INTO users (telegram_id, chat_id) VALUES (111, 111)")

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
    assert telegram.calls == []  # it never got as far as Telegram


async def test_the_terminal_chat_is_gone(deepseek, tmp_path):
    process = await asyncio.create_subprocess_exec(
        sys.executable, "-m", "nheww", "console", env=environment(deepseek, tmp_path / "nheww.db"), cwd=tmp_path,
        stdin=asyncio.subprocess.DEVNULL, stderr=asyncio.subprocess.PIPE,
    )
    _, stderr = await asyncio.wait_for(process.communicate(), 30)
    assert process.returncode == 2 and "invalid choice: 'console'" in stderr.decode()
    assert list(tmp_path.iterdir()) == []
