"""The real program, started as its own process, talking HTTP to stand-in Telegram and DeepSeek
servers, on the test's database file (which the test reads at the same time). Nothing inside
nheww is replaced."""

from __future__ import annotations

import asyncio
import json
import os
import re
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
    # The reports and the backup are off: these processes live for a few seconds, and one that
    # happened to be running at the hour of a report would ask the stand-in model for something
    # it has no answer to.
    off = dict.fromkeys(("NHEWW_DAILY_SUMMARY", "NHEWW_WEEKLY_SUMMARY", "NHEWW_MONTHLY_SUMMARY", "NHEWW_BACKUP"), "false")
    return keep | off | {
        "NHEWW_DATABASE": str(database), "DEEPSEEK_API_KEY": "sk-smoke", "NHEWW_LLM_BASE_URL": deepseek.base,
        "NHEWW_ACCESS_KEY": SMOKE_KEY, "MPLCONFIGDIR": "/tmp/mpl", **extra,
    }


LUNCH = {
    "kind": "expense", "amount": 45, "date": "2026-12-01", "description": "Almoço",
    "category": "Restaurantes", "method": "pix", "counterparty": "Sabor Mineiro",
}


async def test_bot_process_handles_a_message_and_stops_cleanly(db, store, ana, telegram, deepseek, tmp_path):
    deepseek.tool_call("record_transaction", LUNCH)
    deepseek.say("✅ Gasto registrado com sucesso.\nAlmoço — <b>R$ 45,00</b>, Pix, Restaurantes (#1)")
    env = environment(deepseek, db.path, TELEGRAM_BOT_TOKEN="123:smoke", NHEWW_TELEGRAM_API_URL=telegram.base)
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
    assert first["thinking"] == {"type": "enabled"} and len(first["tools"]) == 13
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


async def test_terminal_chat_process(db, store, deepseek, tmp_path):
    deepseek.tool_call("record_transaction", LUNCH | {"method": "unknown"})
    deepseek.tool_call("send_chart", {"kind": "bar", "title": "Gastos", "labels": ["Restaurantes"], "series": [{"name": "Gastos", "values": [45]}]})
    deepseek.tool_call("ask_question", {"question": "Qual foi a forma de pagamento?", "options": ["Pix", "Crédito"]})
    deepseek.say("✅ Gasto registrado com sucesso (#1).")
    deepseek.tool_call("update_transaction", {"transaction_id": 1, "method": "credit_card"})
    deepseek.say("✅ Lançamento #1 atualizado.")
    deepseek.tool_call("update_transaction", {"transaction_id": 1, "notes": "Presente da mãe"})
    deepseek.say("✅ Lançamento #1 atualizado: observação incluída.")

    process = await asyncio.create_subprocess_exec(
        sys.executable, "-m", "nheww", "console", "--out", str(tmp_path / "out"),
        env=environment(deepseek, db.path), cwd=tmp_path,
        stdin=asyncio.subprocess.PIPE, stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE,
    )
    # Person 1 logs in like anyone else: /entrar (101) gets "restricted" (102), the key (103),
    # typed the way a phone would capitalise it, is accepted (104), the name (105) is welcomed
    # (106). Then the expense (107) is answered with text (108), a chart (109) and the question
    # (110, which says until when nheww waits), whose second button is tapped; the answer to that
    # says that the subject is resolved. Her reply to the confirmation (108) is then a new
    # subject, about the message it quotes. Person 2 then says hello and is asked for the key.
    typed = f"/entrar\n{SMOKE_KEY.capitalize()}\nAna\npaguei 45 no almoço\n/b 110 2\n/r 108 foi presente da mãe\n/eu 2\noi\n/sair\n"
    stdout, stderr = await asyncio.wait_for(process.communicate(typed.encode()), 60)
    screen = stdout.decode()

    assert process.returncode == 0, stderr.decode()
    assert "Olá. Sou o nheww, o assistente financeiro desta casa." in screen
    assert "(mensagem #103 apagada da conversa: continha a chave de acesso)" in screen
    assert "✅ Chave aceita. Como devo chamar você?" in screen and "✅ Prazer, Ana. O seu cadastro está concluído." in screen
    # While the model works on a message the terminal says so, once per answer, as Telegram's
    # "digitando…" does; nothing of the kind is shown for what the gate answers on its own.
    typing = "(nheww está digitando para a pessoa 1…)"
    assert screen.count(typing) == 3 and screen.index("Como devo chamar você?") < screen.index(typing) < screen.index("✅ Gasto registrado")
    assert "✅ Gasto registrado com sucesso (#1)." in screen and "Qual foi a forma de pagamento?" in screen
    assert "[1] Pix" in screen and "[2] Crédito" in screen
    assert "✅ Lançamento #1 atualizado." in screen
    # The subject stayed open for the question, which says until when nheww waits; the answer
    # to the tap says that it is resolved. No message is only about that.
    assert re.search(r"Qual foi a forma de pagamento\?\n\nAssunto 1: aguardo sua resposta até \d{2}:\d{2}\.", screen)
    # Each answer about the entry shows it as its card: first without the payment method, then,
    # after the tap, with it. In the terminal the card is plain text.
    assert "✅ Gasto registrado com sucesso (#1).\n\n• Pago a: Sabor Mineiro\n• Valor: R$ 45,00\n• Data: 01/12/2026\n• Categoria: Restaurantes\n• Forma de pagamento: não informada\n• Lançamento: #1" in screen
    assert "✅ Lançamento #1 atualizado.\n\n• Pago a: Sabor Mineiro\n• Valor: R$ 45,00\n• Data: 01/12/2026\n• Categoria: Restaurantes\n• Forma de pagamento: Crédito\n• Lançamento: #1\n\nAssunto 1 resolvido." in screen
    # (The help, shown at login, has "Assunto 12" as its example: that is not subject 1.)
    assert len(re.findall(r"Assunto 1\b", screen)) == 2 and "<i>" not in screen
    # /r quotes the message it answers, the way Telegram does, so the model knows what
    # "foi presente da mãe" is about although the thread of that message is closed. That
    # subject is settled in one message, which says nothing about it.
    assert "✅ Lançamento #1 atualizado: observação incluída." in screen and "Assunto 2" not in screen
    said_to_the_model = [m["content"] for request in deepseek.requests for m in request["messages"] if isinstance(m.get("content"), str)]
    # The quote is the message as she read it, card included: the entry's number is in it.
    quote = '[Ana] foi presente da mãe\n  in reply to this quoted message: """✅ Gasto registrado com sucesso (#1).\n\n• Pago a: Sabor Mineiro\n'
    assert any(quote in content and "• Lançamento: #1" in content for content in said_to_the_model)
    assert SMOKE_KEY not in screen.lower()  # nheww never repeats the key, however it was typed
    assert "Ana> " in screen  # the prompt uses the name she gave
    assert screen.count("O acesso é restrito") == 2 and "nheww → pessoa 2" in screen
    [chart] = (tmp_path / "out").glob("*.png")
    assert chart.read_bytes().startswith(b"\x89PNG")
    tx = await store.get_transaction(1)
    assert (tx["method"], tx["person"], tx["notes"]) == ("credit_card", "Ana", "Presente da mãe")
    assert [(u.name, u.active) for u in await store.active_users()] == [("Ana", True)]
