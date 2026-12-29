"""The real program, started as its own process, talking HTTP to a stand-in DeepSeek server, on
the test's database file (which the test reads at the same time). Nothing inside nheww is
replaced."""

from __future__ import annotations

import asyncio
import json
import os
import pty
import re
import select
import shutil
import signal
import sys
import time
from datetime import UTC, datetime, timedelta
from pathlib import Path

import httpx
import pytest

from nheww.conversa import StoredConversa
from nheww.copies import RecoveryKey
from nheww.db import FOLDER, Database
from nheww.drive import Approval
from nheww.models import Inbound
from tests.google import CLIENT_ID, CLIENT_SECRET, FakeGoogle


class FakeDeepSeek:
    """Answers POST /chat/completions with queued assistant messages, OpenAI wire format, and
    GET /user/balance with what is `left`."""

    def __init__(self) -> None:
        self.requests: list[dict] = []
        self.replies: list[dict] = []
        self.left = "10.00"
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
        if head[0].startswith("GET /user/balance "):
            assert headers["authorization"] == "Bearer sk-smoke"
            amounts = {"currency": "USD", "total_balance": self.left, "granted_balance": "0.00", "topped_up_balance": self.left}
            answer = json.dumps({"is_available": True, "balance_infos": [amounts]}).encode()
        else:
            answer = self._completion(head[0], json.loads(await reader.readexactly(int(headers["content-length"]))), headers)
        writer.write(
            b"HTTP/1.1 200 OK\r\nContent-Type: application/json\r\nConnection: close\r\n"
            b"Content-Length: %d\r\n\r\n" % len(answer) + answer
        )
        await writer.drain()
        writer.close()

    def _completion(self, request: str, body: dict, headers: dict[str, str]) -> bytes:
        assert request.startswith("POST /chat/completions ")
        self.requests.append(body | {"authorization": headers["authorization"]})
        message = self.replies.pop(0)
        return json.dumps({
            "id": "c", "object": "chat.completion", "created": int(time.time()), "model": "deepseek-flash",
            "choices": [{"index": 0, "finish_reason": "tool_calls" if message.get("tool_calls") else "stop", "message": message}],
            "usage": {"prompt_tokens": 1200, "completion_tokens": 80, "total_tokens": 1280},
        }).encode()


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
        "NHEWW_PORT": "0",  # any free one: the log says which
        "NHEWW_DATABASE": str(database), "DEEPSEEK_API_KEY": "sk-smoke", "NHEWW_LLM_BASE_URL": deepseek.base, **extra,
    }


def where_it_is_noon() -> str:
    """A time zone where the night, with its copy, is over, whenever the tests run."""
    ahead = 12 - datetime.now(UTC).hour
    return f"Etc/GMT{-ahead:+d}"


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
    deepseek.say('{"kind": "money"}')
    deepseek.tool_call("record_transaction", LUNCH)
    deepseek.say("Considerei o Sabor Mineiro, o único restaurante que conheço.")
    # The settings file of an earlier version still has settings that are gone: they are not
    # read, whatever they say.
    (tmp_path / ".env").write_text(
        "NHEWW_ACCESS_KEY=antiga-9f3\nNHEWW_DAILY_SUMMARY=true\nNHEWW_WEEKLY_SUMMARY=às segundas\n", encoding="utf-8",
    )
    # The message was queued when the program stopped the last time.
    await store.receive(Inbound(ana.id, key="10", text="paguei 45 no almoço, pix"))
    env = environment(deepseek, db.path, NHEWW_DAILY_SUMMARY="às 10h", TMPDIR=str(tmp_path))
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
    # The message, the answer and the entry, settled at once.
    said, answer, entry = await store.conversa()
    assert (said["text"], answer["text"]) == ("paguei 45 no almoço, pix", "Considerei o Sabor Mineiro, o único restaurante que conheço.")
    assert (entry["kind"], entry["done"], entry["entry"]["amount"]) == ("entry", "registrado", "45.00")
    assert await store.queued_count() == 0
    [tx] = await store.find_transactions()
    assert (tx["amount"], tx["method"], tx["person"], tx["category"]) == ("45.00", "pix", "Ana", "Restaurantes")

    # What actually went to "DeepSeek": the first step, short and without thinking; then the run,
    # with the key, thinking settings, the tools, and on its second request the first answer's reasoning sent back together with the tool result.
    step, first, second = deepseek.requests
    assert step["thinking"] == {"type": "disabled"} and "tools" not in step
    assert first["authorization"] == "Bearer sk-smoke" and first["model"] == "deepseek-flash"
    assert first["thinking"] == {"type": "enabled"} and len(first["tools"]) == 20
    assert "paguei 45 no almoço, pix" in first["messages"][1]["content"]
    assert second["messages"][2]["reasoning_content"] == "hmm"
    assert json.loads(second["messages"][3]["content"])["transaction"]["id"] == 1

    assert "nheww is running" in log and "stopping" in log
    assert "sk-smoke" not in log and "Traceback" not in log
    alive = json.loads((tmp_path / "nheww.alive").read_text())  # what the health check reads
    assert alive["pid"] == process.pid and alive["stopped"] == []


async def test_the_process_runs_with_nothing_to_do_gives_up_old_questions_and_stops(db, store, ana, deepseek, tmp_path):
    """It starts, runs the scheduler and stops when told to."""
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


async def test_the_process_warns_that_the_credits_are_running_low_and_logs_neither_them_nor_the_key(db, store, ana, deepseek, tmp_path):
    deepseek.left = "0.37"
    process = await asyncio.create_subprocess_exec(
        sys.executable, "-m", "nheww", "run", env=environment(deepseek, db.path), cwd=tmp_path, stderr=asyncio.subprocess.PIPE,
    )

    async def told() -> bool:
        return bool(await store.conversa())

    try:
        await until(told, process)
    finally:
        if process.returncode is None:
            process.send_signal(signal.SIGTERM)
        _, stderr = await asyncio.wait_for(process.communicate(), 30)
    log = stderr.decode()
    [warning] = await store.conversa()
    assert "restam US$ 0,37." in warning["text"] and "https://platform.deepseek.com/top_up" in warning["text"]
    assert process.returncode == 0 and "Traceback" not in log
    said = re.sub(r"^\d{4}-\d\d-\d\d \d\d:\d\d:\d\d,\d{3} ", "", log, flags=re.M)  # "10:20:30,371" is no amount
    assert said != log and not any(secret in said for secret in ("sk-smoke", "0.37", "0,37")), said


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


async def test_a_login_is_made_on_the_server_and_works_in_the_running_program(deepseek, tmp_path):
    path = tmp_path / "nheww.db"
    # No setting turns dev mode on: only its own command does (below).
    env = environment(deepseek, path, NHEWW_DEV="true", DEV="1")
    log, stderr = "", None

    async def login(name: str, password: str) -> tuple[int | None, str]:
        process = await asyncio.create_subprocess_exec(
            sys.executable, "-m", "nheww", "login", name, env=env, cwd=tmp_path,
            stdin=asyncio.subprocess.PIPE, stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.STDOUT,
        )
        out, _ = await asyncio.wait_for(process.communicate(password.encode() + b"\n"), 30)
        return process.returncode, out.decode()

    # Before the first start, and while nheww runs.
    code, out = await login("Ana", "girassol amarelo")
    assert code == 0 and out.endswith("\nCreated the login Ana.\n")  # after the lines of the new database
    code, out = await login("Ana", "curta")
    assert code == 1 and "10 to 200 characters" in out
    assert (await login("123", "girassol amarelo"))[0] == 1

    process = await asyncio.create_subprocess_exec(
        sys.executable, "-m", "nheww", "run", env=env, cwd=tmp_path, stderr=asyncio.subprocess.PIPE,
    )
    try:
        async with asyncio.timeout(30):
            while not (found := re.search(r"nheww is running on (http://localhost:\d+)", log)):
                line = await process.stderr.readline()
                assert line, log
                log += line.decode()
        site = found[1]
        async with httpx.AsyncClient(base_url=site, headers={"origin": site}) as browser:
            answer = await browser.post("/api/login", json={"login": "Ana", "password": "girassol amarelo"})
            assert answer.status_code == 200
            # This client, unlike a browser, does not take localhost for secure.
            assert "Secure" in answer.headers["set-cookie"].split("; ")
            cookie = {"cookie": answer.headers["set-cookie"].partition(";")[0]}
            assert (await browser.get("/api/me", headers=cookie)).json()["name"] == "Ana"
            assert await login("ana", "margarida branca") == (0, "Changed the password of Ana. Devices logged out: 1.\n")
            assert (await browser.get("/api/me", headers=cookie)).status_code == 401

            # The port is taken: another nheww says so, and does not start.
            port = site.rpartition(":")[2]
            second = await asyncio.create_subprocess_exec(
                sys.executable, "-m", "nheww", "run", env=env | {"NHEWW_PORT": port, "NHEWW_DATABASE": str(tmp_path / "other.db")},
                cwd=tmp_path, stderr=asyncio.subprocess.PIPE,
            )
            _, err = await asyncio.wait_for(second.communicate(), 30)
            assert second.returncode == 1 and f"Cannot start: port {port}" in err.decode() and "Traceback" not in err.decode()

            # It stops at once, although this browser's connection is still open.
            process.send_signal(signal.SIGTERM)
            _, stderr = await asyncio.wait_for(process.communicate(), 10)
    finally:
        if process.returncode is None:
            process.kill()
    log += stderr.decode()
    assert process.returncode == 0 and "stopping" in log and "Traceback" not in log
    for secret in ("girassol", "margarida", cookie["cookie"].partition("=")[2]):
        assert secret not in log


@pytest.mark.filterwarnings("ignore:.*forkpty")  # the child does nothing but become nheww
def test_the_password_is_asked_for_twice_in_a_terminal_and_can_be_given_up(tmp_path):
    env = {k: v for k, v in os.environ.items() if not k.startswith("NHEWW_")} | {"NHEWW_DATABASE": str(tmp_path / "nheww.db")}

    def login(*typed: bytes) -> tuple[int, str]:
        pid, terminal = pty.fork()
        if pid == 0:
            # Ctrl+C is ignored by whatever a script starts in the background, these tests included.
            signal.signal(signal.SIGINT, signal.SIG_DFL)
            os.chdir(tmp_path)
            os.execve(sys.executable, [sys.executable, "-m", "nheww", "login", "Ana"], env)
        shown, answers, ends = b"", list(typed), time.monotonic() + 20
        while True:
            if not select.select([terminal], [], [], max(0, ends - time.monotonic()))[0]:
                os.kill(pid, signal.SIGKILL)
                os.waitpid(pid, 0)
                pytest.fail(f"it is still waiting, after showing {shown.decode()!r}")
            try:
                shown += os.read(terminal, 4096)
            except OSError:  # it ended
                break
            if shown.endswith(b": ") and answers:
                time.sleep(0.05)  # a prompt drops what was typed before it
                os.write(terminal, answers.pop(0))
        return os.waitstatus_to_exitcode(os.waitpid(pid, 0)[1]), shown.decode()

    code, shown = login(b"\x03")  # Ctrl+C
    assert code == 130 and "Nobody is called Ana yet" in shown and "Traceback" not in shown
    code, shown = login(b"girassol amarelo\n", b"girassol amarela\n")
    assert code == 1 and "The two are not the same. Nothing was changed." in shown
    code, shown = login(b"girassol amarelo\n", b"girassol amarelo\n")
    assert code == 0 and "Created the login Ana." in shown and "girassol" not in shown


async def test_dev_mode_starts_with_the_settings_of_the_server_and_leaves_every_other_database_alone(deepseek, tmp_path):
    # The database of the program as it was, which the settings name, and a dev database from an
    # earlier version, with a person of its own.
    real = tmp_path / "data" / "nheww.db"
    dev = tmp_path / "data" / "dev" / "nheww-dev.db"
    earlier = tmp_path / "earlier"
    earlier.mkdir()
    shutil.copy(FOLDER / "0001_first_schema.sql", earlier)
    for path in (real, dev):
        database = Database(path)
        await database.connect()
        await database.initialize(migrations=earlier)
        await database.close()
    before = real.read_bytes()
    # One settings file for both: the server's, with .env a link to it. Its address is not dev mode's.
    (tmp_path / ".env.prod").write_text("SERVER=root@192.0.2.7\nNHEWW_ADDRESS=example.duckdns.org\nNHEWW_TRUSTED_PROXIES=127.0.0.1\n")
    (tmp_path / ".env").symlink_to(".env.prod")
    # The copies are set up too, and it is long past three: only dev mode keeps them from being made.
    google = FakeGoogle()
    for folder in (real.parent, dev.parent):
        RecoveryKey.new().save(folder / "backup-key.txt")
        Approval(folder / "google-drive.json").save(google.refresh_token)
    env = environment(
        deepseek, real, DEEPSEEK_API_KEY="", NHEWW_BACKUP="true", NHEWW_BACKUP_DIR=str(tmp_path / "copies"), NHEWW_TIMEZONE=where_it_is_noon(),
        NHEWW_GOOGLE_CLIENT_ID=CLIENT_ID, NHEWW_GOOGLE_CLIENT_SECRET=CLIENT_SECRET, NHEWW_GOOGLE_URL=await google.serve(),
    )

    async def start() -> tuple[asyncio.subprocess.Process, str, str]:
        process = await asyncio.create_subprocess_exec(
            sys.executable, "-m", "nheww", "dev", env=env, cwd=tmp_path,
            stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.STDOUT,
        )
        said = ""
        async with asyncio.timeout(30):
            while "Ctrl+C stops it" not in said:
                line = (await process.stdout.readline()).decode()
                assert line, said
                said += line
        return process, said, re.search(r"dev mode: (http://localhost:\d+)", said)[1]

    async def stop(process: asyncio.subprocess.Process) -> None:
        if process.returncode is None:
            process.send_signal(signal.SIGTERM)
        try:
            out, _ = await asyncio.wait_for(process.communicate(), 30)
        finally:
            if process.returncode is None:
                process.kill()
        assert process.returncode == 0 and b"Traceback" not in out, out.decode()

    process, said, site = await start()
    try:
        password = re.search(r"Log in as Ana or Bruno\. The password of both: (.+)", said)[1]
        assert "DEEPSEEK_API_KEY is not set" in said and "data/dev/nheww-dev.db" in said
        async with httpx.AsyncClient(base_url=site, headers={"origin": site}) as browser:
            for name in ("Bruno", "Ana"):
                assert (await browser.post("/api/login", json={"login": name, "password": password})).status_code == 200
            await browser.put("/api/password", json={"current": password, "new": "margarida branca"})
        # Only this computer reaches it: whoever listens on every address answers here too.
        with pytest.raises(OSError):
            await asyncio.open_connection("127.0.0.2", int(site.rpartition(":")[2]))
    finally:
        await stop(process)

    # What the terminal says stays true: the password changed in the app is put back.
    process, _, site = await start()
    try:
        async with httpx.AsyncClient(base_url=site, headers={"origin": site}) as browser:
            assert (await browser.post("/api/login", json={"login": "Ana", "password": password})).status_code == 200
            assert (await browser.get("/api/me")).json()["name"] == "Ana"
    finally:
        await stop(process)

    assert real.read_bytes() == before
    left = {str(path.relative_to(tmp_path)) for path in tmp_path.rglob("*") if path.is_file()}
    keys = {f"{folder}/{name}" for folder in ("data", "data/dev") for name in ("backup-key.txt", "google-drive.json")}
    assert left == keys | {".env", ".env.prod", "earlier/0001_first_schema.sql", "data/nheww.db", "data/dev/nheww-dev.db", "data/dev/nheww-dev.db.lock"}
    await google.stop()
    assert google.requests == []


async def test_the_process_makes_its_copy_on_google_drive_and_no_secret_is_in_the_log(db, store, ana, deepseek, tmp_path):
    google, key = FakeGoogle(), RecoveryKey.new()
    key.save(tmp_path / "backup-key.txt")
    Approval(tmp_path / "google-drive.json").save(google.refresh_token)
    env = environment(
        deepseek, db.path, NHEWW_BACKUP="true", NHEWW_TIMEZONE=where_it_is_noon(), TMPDIR=str(tmp_path),
        NHEWW_GOOGLE_CLIENT_ID=CLIENT_ID, NHEWW_GOOGLE_CLIENT_SECRET=CLIENT_SECRET, NHEWW_GOOGLE_URL=await google.serve(),
    )
    process = await asyncio.create_subprocess_exec(
        sys.executable, "-m", "nheww", "run", env=env, cwd=tmp_path, stderr=asyncio.subprocess.PIPE,
    )

    async def copied() -> bool:
        return await store.job_key("drive") is not None

    try:
        await until(copied, process)
    finally:
        if process.returncode is None:
            process.send_signal(signal.SIGTERM)
        _, stderr = await asyncio.wait_for(process.communicate(), 30)
        await google.stop()
    log = stderr.decode()
    assert process.returncode == 0 and "Traceback" not in log, log
    [name] = google.names()
    (tmp_path / "copy").write_bytes(google.named(name)["content"])
    key.open_records(tmp_path / "copy", tmp_path / "opened.db")
    opened = Database(tmp_path / "opened.db")
    await opened.connect()
    assert await opened.fetchval("SELECT name FROM users") == "Ana"
    await opened.close()
    for secret in (google.refresh_token, "access-for", CLIENT_SECRET, "/session/"):
        assert secret not in log


async def test_the_terminal_chat_is_gone(deepseek, tmp_path):
    process = await asyncio.create_subprocess_exec(
        sys.executable, "-m", "nheww", "console", env=environment(deepseek, tmp_path / "nheww.db"), cwd=tmp_path,
        stdin=asyncio.subprocess.DEVNULL, stderr=asyncio.subprocess.PIPE,
    )
    _, stderr = await asyncio.wait_for(process.communicate(), 30)
    assert process.returncode == 2 and "invalid choice: 'console'" in stderr.decode()
    assert list(tmp_path.iterdir()) == []
