"""Dev mode: nheww on a developer's own computer, over plain HTTP, with a database of its own."""

from __future__ import annotations

import io
import json
import os
import re
import sqlite3
import sys
from html import unescape
from pathlib import Path

import pytest

from nheww import cli
from nheww.db import Database
from nheww.engine import MSG_NO_MODEL, Engine
from nheww.models import Inbound
from nheww.web.wire import DevMode
from tests.phones import PASSWORD, Casa, log_in

DEV = DevMode(logins=["Ana", "Bruno"], password=PASSWORD, assistant=False)


async def test_without_a_model_nheww_says_it_is_unavailable_and_does_not_keep_the_message_waiting(settings, store, conversa, files, ana):
    engine = Engine(settings, store, None, conversa, files)
    assert not engine.available
    await engine.handle(Inbound(ana.id, key="1", text="@nheww paguei 45 no almoço, pix"))
    assert conversa.texts == [MSG_NO_MODEL]
    # What was not said to it is only read by people.
    await engine.handle(Inbound(ana.id, key="2", text="busco às 17h"))
    assert conversa.texts == [MSG_NO_MODEL] and conversa.worked == []
    assert await store.queued_count() == 0 and await store.find_transactions() == []


async def test_a_queue_held_for_credits_is_left_alone_without_a_model_and_goes_on_with_one(settings, store, conversa, files, llm, ana):
    await store.set_job_key("credits", "out")
    engine = Engine(settings, store, None, conversa, files)
    await engine.handle(Inbound(ana.id, key="1", text="@nheww oi"))
    await engine.retry()
    assert conversa.texts == [MSG_NO_MODEL]
    assert await Engine(settings, store, llm, conversa, files).held()


# --- over HTTP --------------------------------------------------------------------------------------


@pytest.fixture
async def open_casa(tmp_path):
    """Starts the program, in dev mode or not, with a page as `make web` leaves it."""
    (tmp_path / "static").mkdir()
    (tmp_path / "static" / "index.html").write_text("<!doctype html><html><head><title>nheww</title></head></html>")
    casas = []

    async def start(dev: DevMode | None) -> Casa:
        casa = Casa(tmp_path / f"{len(casas)}.db", static=tmp_path / "static", dev=dev)
        await casa.start()
        casas.append(casa)
        await casa.identity.set_login("Ana", PASSWORD)
        return casa

    yield start
    for casa in casas:
        await casa.stop()


async def test_a_login_lasts_over_plain_http(open_casa):
    casa = await open_casa(DEV)
    browser = casa.phone()  # like Safari, it does not send a Secure cookie to http://localhost
    answer = await log_in(browser)
    assert answer.status_code == 200
    cookie = answer.headers["set-cookie"]
    assert "Secure" not in cookie and not cookie.startswith("__")
    assert {"HttpOnly", "SameSite=Strict", "Path=/"} <= set(cookie.split("; "))
    await casa.restart()
    assert (await browser.get("/api/me")).json()["name"] == "Ana"
    casa.pass_time(days=80)
    renewed = await browser.get("/api/me")
    assert renewed.status_code == 200 and "Secure" not in renewed.headers["set-cookie"]

    [device] = (await browser.get("/api/devices")).json()["devices"]
    assert (await browser.delete(f"/api/devices/{device['id']}")).status_code == 204
    assert not browser.cookies and (await browser.get("/api/me")).status_code == 401


async def test_outside_dev_mode_every_cookie_is_for_https_only(open_casa):
    casa = await open_casa(None)
    browser = casa.phone()
    made = [await log_in(browser)]
    casa.pass_time(days=1)
    made.append(await browser.get("/api/me"))
    [device] = (await browser.get("/api/devices")).json()["devices"]
    made.append(await browser.delete(f"/api/devices/{device['id']}"))
    for answer in made:
        cookie = answer.headers["set-cookie"]
        assert cookie.startswith("__Host-") and "Secure" in cookie.split("; ")


async def test_the_page_says_that_it_is_dev_mode_and_only_then(open_casa):
    page = (await (await open_casa(DEV)).phone().get("/")).text
    [told] = re.findall(r'<meta name="nheww-dev" content="([^"]*)">', page)
    assert json.loads(unescape(told)) == {"logins": ["Ana", "Bruno"], "password": PASSWORD, "assistant": False}
    assert "nheww-dev" not in (await (await open_casa(None)).phone().get("/")).text


async def test_dev_mode_answers_only_to_the_name_of_this_computer(open_casa):
    """The logins are known to all, so neither a proxy on this computer nor another site whose name
    was made to point here may pass for it."""
    casa = await open_casa(DEV)
    for host in ("example.duckdns.org", "192.0.2.7:8000", "localhost.example.org"):
        browser = casa.phone(host=host, origin=f"http://{host}")
        assert (await browser.get("/")).status_code == 400
        assert (await log_in(browser)).status_code == 400
    assert (await casa.phone(host="127.0.0.1:8000").get("/")).status_code == 200


async def test_dev_mode_behind_a_proxy_is_not_possible(tmp_path):
    casa = Casa(tmp_path / "nheww.db", proxies="172.20.0.0/24", dev=DEV)
    with pytest.raises(ValueError, match="proxy"):
        await casa.start()
    await casa.db.close()


# --- the command ------------------------------------------------------------------------------------


@pytest.fixture
def nheww(tmp_path, monkeypatch, capsys):
    """Runs a command in an empty folder. -> how it ended, and everything it printed."""
    monkeypatch.chdir(tmp_path)
    for name in os.environ:
        if name.startswith(("NHEWW_", "DEEPSEEK_")):
            monkeypatch.delenv(name)

    def run(*arguments: str, typed: str = "", **environment: str) -> tuple[int | str | None, str]:
        monkeypatch.setattr(sys, "argv", ["nheww", *arguments])
        monkeypatch.setattr(sys, "stdin", io.StringIO(typed))
        with monkeypatch.context() as patch:
            for name, value in environment.items():
                patch.setenv(name, value)
            code: int | str | None = 0
            try:
                cli.main()
            except SystemExit as stopped:
                code = stopped.code
        out = capsys.readouterr()
        return code, out.out + out.err

    return run


@pytest.mark.parametrize(
    "setting",
    [
        {"NHEWW_HOST": "0.0.0.0"},
        {"NHEWW_HOST": "::"},
        {"NHEWW_HOST": "192.0.2.7"},
    ],
    ids=str,
)
def test_dev_mode_refuses_to_listen_anywhere_but_on_this_computer(nheww, setting, tmp_path):
    code, _ = nheww("dev", **setting)
    [name] = setting
    assert str(code).startswith("Cannot start in dev mode: ") and name in str(code)
    assert list(tmp_path.iterdir()) == []


def an_older_database(path: Path) -> bytes:
    path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(path)
    conn.execute("CREATE TABLE casa (name TEXT)")
    conn.commit()
    conn.close()
    return path.read_bytes()


def test_clearing_says_what_goes_asks_and_takes_nothing_else(nheww, tmp_path):
    real = tmp_path / "data" / "nheww.db"
    before = an_older_database(real)
    dev = tmp_path / "data" / "dev" / "nheww-dev.db"
    an_older_database(dev)
    (dev.parent / "nheww-dev.db-wal").write_bytes(b"")
    for folder in (dev.parent, real.parent):  # what people sent, in dev mode and for real
        (folder / "files").mkdir()
        (folder / "files" / "a.jpg").write_bytes(b"receipt")
    (dev.parent / "notes.txt").write_text("minhas")
    settings = {"NHEWW_DATABASE": str(real), "NHEWW_BACKUP_DIR": str(real.parent)}

    code, told = nheww("dev", "--clear", typed="\n", **settings)
    assert "data/dev/nheww-dev.db" in told and "nheww-dev.db-wal" in told and "data/dev/files" in told and "notes.txt" not in told
    assert code == 0 and "Nothing was deleted." in told and dev.exists()

    code, told = nheww("dev", "--clear", typed="y\n", **settings)
    assert code == 0 and "Deleted" in told
    left = {str(p.relative_to(tmp_path)) for p in tmp_path.rglob("*") if p.is_file() and p.suffix != ".lock"}
    assert left == {"data/nheww.db", "data/files/a.jpg", "data/dev/notes.txt"} and real.read_bytes() == before

    code, told = nheww("dev", "--clear", **settings)
    assert code == 0 and "There is no dev database" in told


def test_clearing_needs_an_answer_and_no_nheww_running_on_it(nheww, tmp_path):
    dev = tmp_path / "data" / "dev" / "nheww-dev.db"
    an_older_database(dev)
    assert "Nothing was deleted." in nheww("dev", "--clear")[1]  # nobody there to answer
    running = Database(dev)
    running.claim()
    code, _ = nheww("dev", "--clear", typed="y\n")
    running._claim.close()
    assert "already running" in str(code) and dev.exists()


@pytest.mark.parametrize("command", [["dev"], ["dev", "--clear"]], ids=" ".join)
def test_a_link_to_another_database_is_not_followed(nheww, tmp_path, command):
    real = tmp_path / "real" / "nheww-dev.db"
    before = an_older_database(real)
    (tmp_path / "data").mkdir()
    (tmp_path / "data" / "dev").symlink_to(real.parent)
    code, _ = nheww(*command, typed="y\n", NHEWW_PORT="0")
    assert "is a link" in str(code) and real.read_bytes() == before
