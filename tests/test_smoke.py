"""The real program, started as its own process, talking HTTP to stand-in Telegram and DeepSeek
servers and to the real test database. Nothing inside nheww is replaced."""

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

from tests.conftest import TEST_DSN
from tests.fake_telegram import FakeTelegram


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


def environment(deepseek: FakeDeepSeek, **extra: str) -> dict[str, str]:
    keep = {k: v for k, v in os.environ.items() if not k.startswith(("NHEWW_", "TELEGRAM_", "DEEPSEEK_"))}
    return keep | {
        "DATABASE_URL": TEST_DSN, "DEEPSEEK_API_KEY": "sk-smoke", "NHEWW_LLM_BASE_URL": deepseek.base,
        "MPLCONFIGDIR": "/tmp/mpl", **extra,
    }


LUNCH = {
    "kind": "expense", "amount": 45, "date": "2026-12-01", "description": "Almoço",
    "category": "Restaurantes", "method": "pix",
}


async def test_bot_process_handles_a_message_and_stops_cleanly(db, store, telegram, deepseek, tmp_path):
    deepseek.tool_call("record_transaction", LUNCH)
    deepseek.say("✅ Anotei o almoço: <b>R$ 45,00</b> no Pix (#1)")
    env = environment(
        deepseek, TELEGRAM_BOT_TOKEN="123:smoke", NHEWW_TELEGRAM_API_URL=telegram.base,
        NHEWW_CHAT_ID="-1001", NHEWW_ALLOWED_USER_IDS="111,222",
    )
    started = time.time()
    process = await asyncio.create_subprocess_exec(
        sys.executable, "-m", "nheww", "run", env=env, cwd=tmp_path, stderr=asyncio.subprocess.PIPE,
    )
    try:
        telegram.push(message=telegram.message(10, text="paguei 45 no almoço, pix"))
        await telegram.until(lambda: telegram.sent(), seconds=30)
    finally:
        process.send_signal(signal.SIGTERM)  # what `docker stop` sends
        _, stderr = await asyncio.wait_for(process.communicate(), 30)
    log = stderr.decode()

    assert process.returncode == 0, log
    assert telegram.sent()[0]["text"] == "✅ Anotei o almoço: <b>R$ 45,00</b> no Pix (#1)"
    [tx] = await store.find_transactions()
    assert (tx["amount"], tx["method"], tx["member"], tx["category"]) == ("45.00", "pix", "Ana", "Restaurantes")

    # What actually went to "DeepSeek": the key, thinking settings, the tools, and on the second
    # request the first answer's reasoning sent back together with the tool result.
    first, second = deepseek.requests
    assert first["authorization"] == "Bearer sk-smoke" and first["model"] == "deepseek-flash"
    assert first["thinking"] == {"type": "enabled"} and len(first["tools"]) == 13
    assert "paguei 45 no almoço, pix" in first["messages"][1]["content"]
    assert second["messages"][2]["reasoning_content"] == "hmm"
    assert json.loads(second["messages"][3]["content"])["transaction"]["id"] == 1

    assert "connected to Telegram as @nheww_bot" in log
    assert "Traceback" not in log and "sk-smoke" not in log and "123:smoke" not in log
    assert Path("/tmp/nheww.alive").stat().st_mtime >= started - 1  # the healthcheck's heartbeat


async def test_terminal_chat_process(db, store, deepseek, tmp_path):
    deepseek.tool_call("record_transaction", LUNCH)
    deepseek.tool_call("send_chart", {"kind": "bar", "title": "Gastos", "labels": ["Restaurantes"], "series": [{"name": "Gastos", "values": [45]}]})
    deepseek.tool_call("ask_question", {"question": "Foi você ou o Bruno?", "options": ["Eu", "Bruno"]})
    deepseek.say("Anotei o almoço (#1).")
    deepseek.tool_call("update_transaction", {"transaction_id": 1, "member": "Bruno"})
    deepseek.say("Pronto, ficou no nome do Bruno.")

    process = await asyncio.create_subprocess_exec(
        sys.executable, "-m", "nheww", "console", "--out", str(tmp_path / "out"),
        env=environment(deepseek), cwd=tmp_path,
        stdin=asyncio.subprocess.PIPE, stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE,
    )
    # Ana's line is #101; nheww answers with #102 (text), #103 (chart) and #104 (the question).
    typed = "paguei 45 no almoço, pix\n/b 104 2\n/sair\n"
    stdout, stderr = await asyncio.wait_for(process.communicate(typed.encode()), 60)
    screen = stdout.decode()

    assert process.returncode == 0, stderr.decode()
    assert "Anotei o almoço (#1)." in screen and "Foi você ou o Bruno?" in screen
    assert "[1] Eu" in screen and "[2] Bruno" in screen
    assert "Pronto, ficou no nome do Bruno." in screen
    [chart] = (tmp_path / "out").glob("*.png")
    assert chart.read_bytes().startswith(b"\x89PNG")
    assert (await store.get_transaction(1))["member"] == "Bruno"
