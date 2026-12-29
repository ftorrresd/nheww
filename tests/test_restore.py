"""The whole round: a casa's data goes to a stand-in for Google Drive, the server is lost, and another
one gets everything back. And what must not change anything."""

from __future__ import annotations

import io
import os
import shutil
import sqlite3
import sys
import tarfile
from datetime import datetime
from decimal import Decimal
from pathlib import Path

import pytest

from nheww import backup_commands, cli, nightly, restore
from nheww.config import Settings
from nheww.conversa import StoredConversa
from nheww.copies import CannotOpen, RecoveryKey, Sealer, records_name, taken
from nheww.db import Database, InUse
from nheww.drive import Approval, Drive, Google
from nheww.llm import OutOfCredits
from nheww.nightly import Backup, Nightly
from nheww.restore import InDrive, InFolder, NotRestored, prepare, records, swap
from tests.google import CLIENT_ID, CLIENT_SECRET, FakeGoogle
from tests.helpers import FakeLLM
from tests.phones import PASSWORD, Casa, write
from tests.pictures import receipt

ZONE = "America/Sao_Paulo"
NIGHT = "2026-12-02 03:00"


def settings_of(folder: Path) -> Settings:
    return Settings(_env_file=None, database=folder / "nheww.db", timezone=ZONE, google_client_id=CLIENT_ID, google_client_secret=CLIENT_SECRET)


@pytest.fixture
def key() -> RecoveryKey:
    return RecoveryKey.new()


@pytest.fixture
def google(monkeypatch) -> FakeGoogle:
    """The only Google there is, also for the commands."""
    google = FakeGoogle()

    async def at_once(_seconds: float) -> None:
        pass

    def drive_of(settings, *, moved=lambda: None) -> Drive:
        app = Google(settings.google_client_id, settings.google_client_secret)
        return Drive(app, Approval(settings.google_approval), moved=moved, wait=at_once, transport=google.transport)

    monkeypatch.setattr(nightly, "drive_of", drive_of)
    monkeypatch.setattr(backup_commands, "drive_of", drive_of)
    return google


async def record(casa: Casa, amount: str, shop: str) -> None:
    await casa.store.insert_transaction(
        kind="expense", amount=Decimal(amount), currency="BRL", occurred_at=casa.now, description=shop, counterparty=shop,
        method="pix", user_id=1, category_id=(await casa.store.resolve_category("Restaurantes"))[0], created_by=1,
    )


async def with_receipt(phone, picture: bytes, number: str) -> None:
    file = (await phone.post("/api/files", content=picture, headers={"content-type": "application/octet-stream"})).json()["file"]
    sent = await phone.post("/api/conversa", json={"key": f"message-{number}", "text": "o recibo", "files": [{"file": file}]})
    assert sent.status_code == 201, sent.text


async def as_seen(casa: Casa) -> dict:
    """What a person of the casa finds in the app: the figures, the conversa and the files."""
    phone = await casa.logged_in()
    conversa = (await phone.get("/api/conversa")).json()
    items = [{**item, "changed": 0} for item in conversa["items"] if item["author"]]
    files = [(await phone.get(f"/api/files/{file['id']}")).content for item in items for file in item["files"] if file["kept"]]
    figures = (await phone.get("/api/painel", params={"period": "2026-12"})).json()
    del figures["ledger"]
    return {"figures": figures, "items": items, "files": files}


@pytest.fixture
async def casa(tmp_path):
    casa = Casa(tmp_path / "first" / "nheww.db")
    await casa.start()
    await casa.identity.set_login("Ana", PASSWORD)
    ana = await casa.logged_in()
    await write(ana, "paguei o almoço", "a")
    await record(casa, "45.90", "Sabor Mineiro")
    await record(casa, "1200", "Mercado Bom Cesto")
    await with_receipt(ana, receipt("JPEG"), "b")
    await with_receipt(ana, "OUTRO\nTOTAL R$ 9,90, à vista".encode("cp1252"), "c")
    yield casa
    await casa.stop()


async def copied(casa: Casa, key: RecoveryKey, google: FakeGoogle, when: str = NIGHT) -> Settings:
    """A night passes. -> the settings of that server."""
    settings = settings_of(casa.path.parent)
    key.save(settings.backup_key)
    Approval(settings.google_approval).save(google.refresh_token)
    backup = Backup(settings, casa.store)
    await Nightly(backup, StoredConversa(casa.store)).tick(datetime.fromisoformat(when).replace(tzinfo=settings.tz))
    assert await casa.store.job_key("drive") == when[:10]
    return settings


async def pulled(settings: Settings, folder: Path) -> list[str]:
    """What `make backup-pull` does. -> what came."""
    folder.mkdir(exist_ok=True)
    out = io.BytesIO()
    await backup_commands.send(settings, [p.name for p in folder.iterdir()], out)
    with tarfile.open(fileobj=io.BytesIO(out.getvalue())) as tar:
        names = tar.getnames()
        tar.extractall(folder, filter="data")
    return names


def without_files(seen: dict) -> dict:
    """The same casa, where each file says that it is no longer there."""
    gone = {"kept": False, "until": None, "size": None, "width": None, "height": None}
    items = [{**item, "files": [file | gone for file in item["files"]]} for item in seen["items"]]
    return {**seen, "items": items, "files": []}


async def last_said(casa: Casa) -> str:
    return (await (await casa.logged_in()).get("/api/conversa")).json()["items"][-1]["text"]


async def started(path: Path) -> Casa:
    casa = Casa(path)
    await casa.start()
    return casa


def everything(folder: Path) -> dict[str, bytes]:
    return {str(p.relative_to(folder)): p.read_bytes() for p in folder.rglob("*") if p.is_file() and not p.name.endswith((".lock", "-shm", "-wal"))}


class Terminal:
    """Runs commands as the owner does, with what they type."""

    def __init__(self, monkeypatch, capsys) -> None:
        self.monkeypatch, self.capsys = monkeypatch, capsys

    def __call__(self, settings: Settings, *arguments: str, typed: str = "", taking: bytes | None = None) -> tuple[int | str | None, str]:
        self.monkeypatch.setattr(cli, "Settings", lambda: settings)
        self.monkeypatch.setattr(sys, "argv", ["nheww", *arguments])
        self.monkeypatch.setattr(sys, "stdin", io.TextIOWrapper(io.BytesIO(typed.encode() if taking is None else taking)))
        code: int | str | None = 0
        try:
            cli.main()
        except SystemExit as stopped:
            code = stopped.code
        out = self.capsys.readouterr()
        return code, out.out + out.err


@pytest.fixture
def nheww(monkeypatch, capsys) -> Terminal:
    return Terminal(monkeypatch, capsys)


# --- the whole round -------------------------------------------------------------------------------


async def test_an_empty_server_gets_everything_back_from_drive_but_the_pictures_and_documents(casa, key, google, tmp_path):
    before = await as_seen(casa)
    assert before["figures"]["spending"] == "1.245,90" and len(before["files"]) == 2
    await copied(casa, key, google)
    shutil.rmtree(tmp_path / "first" / "files")  # the server is lost

    new = settings_of(tmp_path / "second")
    empty = await started(new.database)
    await empty.stop()
    Approval(new.google_approval).save(google.refresh_token)
    async with nightly.drive_of(new) as drive:
        source = InDrive(drive, key)
        [name] = records(await source.names())
        ready = await prepare(new, source, key, name)
        assert (ready.held.entries, ready.receipts, ready.missing) == (2, 0, 2)
        aside = await swap(new, casa.now)
    assert aside is not None and not new.restoring.exists()

    back = await started(new.database)
    try:
        assert await as_seen(back) == without_files(before)
        assert await last_said(back) == (
            "A conversa e os lançamentos voltaram a ser como eram em 02/12/2026, às 03:00. O que veio depois não está mais aqui."
            " 2 fotos ou documentos não voltaram, porque o backup do Google Drive não guarda arquivos."
        )
        phone = await back.logged_in()
        [file, _] = [file for item in (await phone.get("/api/conversa")).json()["items"] for file in item["files"]]
        assert (await phone.get(f"/api/files/{file['id']}")).status_code == 404
        # The next nights go on with the same key, and say nothing about the days in between.
        await copied(back, key, google, "2030-01-10 03:00")
        assert key.public in new.backup_key.read_text()
    finally:
        await back.stop()


async def test_over_a_server_in_use_what_was_there_goes_aside_whole(casa, key, google):
    settings = await copied(casa, key, google)
    at_the_copy = await as_seen(casa)
    ana = await casa.logged_in()
    await record(casa, "999", "Depois da Cópia")
    await with_receipt(ana, receipt("JPEG", lines=["DEPOIS", "TOTAL R$ 999,00"]), "d")
    later = await as_seen(casa)
    google.requests.clear()
    async with nightly.drive_of(settings) as drive:
        source = InDrive(drive, key)
        [name] = records(await source.names())
        await prepare(settings, source, key, name)  # nheww may be running
    assert sum(path.startswith("/drive/v3/files/") for _, path in google.requests) == 1  # its receipts are here already
    assert await as_seen(casa) == later
    await casa.stop()
    smalls = {p.name for p in settings.files.glob("*.small.jpg")}
    aside = await swap(settings, casa.now)

    await casa.start()
    assert await as_seen(casa) == at_the_copy
    assert len(list(settings.files.iterdir())) == 3 and {p.name for p in settings.files.glob("*.small.jpg")} < smalls
    old = await started(aside / "nheww.db")
    assert await as_seen(old) == later
    await old.stop()


async def test_a_newer_copy_finds_the_files_that_an_earlier_restore_put_aside(casa, key, google):
    """Somebody restores a copy that is too old, and then the right one."""
    settings = await copied(casa, key, google)
    ana = await casa.logged_in()
    await with_receipt(ana, receipt("JPEG", lines=["DEPOIS", "TOTAL R$ 999,00"]), "d")
    await copied(casa, key, google, "2026-12-03 03:00")
    later = await as_seen(casa)
    await casa.stop()
    async with nightly.drive_of(settings) as drive:
        source = InDrive(drive, key)
        newest, oldest = records(await source.names())
        await prepare(settings, source, key, oldest)
        await swap(settings, casa.now)
        assert len([p for p in settings.files.iterdir() if ".small" not in p.name]) == 2
        ready = await prepare(settings, source, key, newest)
        assert (ready.receipts, ready.missing) == (3, 0)
        await swap(settings, casa.now)
    await casa.start()
    assert await as_seen(casa) == later


async def test_what_an_earlier_nheww_left_on_drive_still_comes_back(casa, key, google, tmp_path):
    """The server is lost before the first copy of this version, which deletes them."""
    settings = await copied(casa, key, google)
    before = await as_seen(casa)
    for name in await pulled(settings, tmp_path / "pulled"):
        if not taken(name):
            google.sent_before(name, nightly.folder_of(key), (tmp_path / "pulled" / name).read_bytes())
    new = settings_of(tmp_path / "second")
    Approval(new.google_approval).save(google.refresh_token)
    async with nightly.drive_of(new) as drive:
        source = InDrive(drive, key)
        ready = await prepare(new, source, key, records(await source.names())[0])
    assert (ready.receipts, ready.missing) == (2, 0)
    await swap(new, casa.now)
    back = await started(new.database)
    assert await as_seen(back) == before
    await back.stop()


async def test_a_swap_that_was_stopped_anywhere_is_finished_by_the_next(casa, key, google, tmp_path, monkeypatch):
    settings = await copied(casa, key, google)
    at_the_copy = await as_seen(casa)
    await record(casa, "999", "Depois da Cópia")
    later = await as_seen(casa)
    await casa.stop()
    async with nightly.drive_of(settings) as drive:
        source = InDrive(drive, key)
        await prepare(settings, source, key, records(await source.names())[0])

    class PowerCut(BaseException):
        pass

    ways = {name: getattr(restore.os, name) for name in ("link", "replace", "sync")}
    seen, steps = [], 0
    for stop_at in range(1, 100):
        folder = tmp_path / f"try-{stop_at}"
        shutil.copytree(settings.database.parent, folder)
        here, steps = settings_of(folder), 0

        def counted(way, stop_at=stop_at):
            def call(*args):
                nonlocal steps
                steps += 1
                if steps == stop_at:
                    raise PowerCut
                return way(*args)
            return call

        with monkeypatch.context() as patch:
            for name, way in ways.items():
                patch.setattr(restore.os, name, counted(way))
            try:
                await swap(here, casa.now)
                break
            except PowerCut:
                pass
        half = await started(here.database)
        seen.append(await as_seen(half) == later)
        assert seen[-1] or await as_seen(half) == at_the_copy
        await half.stop()
        aside = await swap(here, casa.now)
        assert aside.is_dir() and len(list(folder.glob("before-restore-*"))) == 1
        done = await started(here.database)
        assert await as_seen(done) == at_the_copy
        await done.stop()
    assert stop_at > 8 and set(seen) == {True, False}
    await casa.start()


# --- what changes nothing -----------------------------------------------------------------------------


@pytest.mark.parametrize("trouble", ["another key", "damaged", "cut", "no database", "newer nheww"])
async def test_a_copy_that_cannot_be_used_changes_nothing(casa, key, google, tmp_path, trouble):
    settings = await copied(casa, key, google)
    await casa.stop()
    copies = tmp_path / "copies"
    copies.mkdir()
    name = records_name(casa.now)
    closed = copies / name
    shutil.copy(next(settings.backups.glob("*.age")), closed)
    if trouble == "damaged":
        good = closed.read_bytes()
        closed.write_bytes(good[:-40] + b"0" + good[-39:])
    elif trouble == "cut":
        closed.write_bytes(closed.read_bytes()[:-100])
    elif trouble == "no database":
        (tmp_path / "text").write_text("isto não é um banco de dados " * 100)
        Sealer(key.public).seal_records(tmp_path / "text", closed)
    elif trouble == "newer nheww":
        newer = tmp_path / "newer.db"
        key.open_records(closed, newer)
        conn = sqlite3.connect(newer)
        conn.execute("PRAGMA user_version = 999")
        conn.close()
        Sealer(key.public).seal_records(newer, closed)
    before = everything(settings.database.parent)
    with pytest.raises(NotRestored if trouble in ("no database", "newer nheww") else CannotOpen):
        await prepare(settings, InFolder(copies), RecoveryKey.new() if trouble == "another key" else key, name)
    assert everything(settings.database.parent) == before and not settings.restoring.exists()
    with pytest.raises(NotRestored, match="Nothing is ready"):
        await swap(settings, casa.now)
    await casa.start()


async def test_nothing_is_put_in_place_while_nheww_runs(casa, key, google):
    settings = await copied(casa, key, google)
    async with nightly.drive_of(settings) as drive:
        source = InDrive(drive, key)
        await prepare(settings, source, key, records(await source.names())[0])
    casa.db.claim()
    before = settings.database.read_bytes()
    with pytest.raises(InUse):
        await swap(settings, casa.now)
    assert settings.database.read_bytes() == before


async def test_a_receipt_that_is_gone_or_damaged_does_not_keep_the_rest_from_coming_back(casa, key, google, tmp_path):
    folder = tmp_path / "pulled"
    await pulled(await copied(casa, key, google), folder)
    [first, second] = folder.glob("receipt-*")
    first.write_bytes(first.read_bytes()[:-3] + b"abc")
    second.unlink()
    new = settings_of(tmp_path / "second")
    source = InFolder(folder)
    ready = await prepare(new, source, key, records(await source.names())[0])
    assert (ready.receipts, ready.missing) == (0, 2)
    assert await swap(new, casa.now) is None
    back = await started(new.database)
    seen = await as_seen(back)
    assert seen["figures"]["spending"] == "1.245,90" and seen["files"] == []
    assert [file["kept"] for item in seen["items"] for file in item["files"]] == [False, False]
    assert (await last_said(back)).endswith("Não deu para recuperar 2 fotos ou documentos.")
    await back.stop()


# --- the commands ------------------------------------------------------------------------------------


def test_setting_up_asks_for_a_piece_of_the_key_and_for_the_approval(nheww, google, tmp_path, monkeypatch):
    settings = settings_of(tmp_path)
    google.refresh_token = None
    assert nheww(settings, "init")[0] == 0
    shown: list[str] = []
    owner: dict = {}

    def answer(question: str) -> str:
        so_far = "".join(shown)
        if "group" in question:
            line = next(part for part in so_far.split() if part.startswith("AGE-SECRET-KEY-1") and len(part) > 20)
            owner["key"] = RecoveryKey.read(line)
            number = int(question.rpartition("group ")[2].rstrip(": "))
            return owner["key"].groups[number - 1].lower() if owner.get("careful") else "XXXX"
        [address] = [part for part in so_far.split() if "/auth?" in part]
        return google.approve(address)

    def printed(*what, end="\n", **_more) -> None:
        shown.append(" ".join(map(str, what)) + end)

    monkeypatch.setattr("builtins.input", answer)
    monkeypatch.setattr(backup_commands, "print", printed, raising=False)

    # Somebody who did not write it down gets no further, and nothing was set.
    code, _ = nheww(settings, "backup-setup")
    assert "Nothing was changed" in str(code) and not settings.backup_key.exists() and google.requests == []

    shown.clear()
    owner["careful"] = True
    code, _ = nheww(settings, "backup-setup")
    assert code == 0, code
    said, key = "".join(shown), owner["key"]
    assert "every copy is worthless" in said and said.count(key.text) == 1 and key.groups[-1] in said
    assert settings.backup_key.read_text().strip() == key.public
    # The first copy went at once.
    assert len(google.names()) == 1 and "every night at 03:00" in said
    assert "Pictures and documents do not go there" in said and "make backup-pull" in said
    # The recovery key is nowhere on the server.
    for path in tmp_path.rglob("*"):
        if path.is_file():
            assert key.text.encode() not in path.read_bytes() and "".join(key.groups[:3]).encode() not in path.read_bytes()

    # Again, after the approval was withdrawn: the key stays and is not shown.
    google.refresh_token = None
    shown.clear()
    assert nheww(settings, "backup-setup")[0] == 0
    assert "AGE-SECRET" not in "".join(shown) and settings.backup_key.read_text().strip() == key.public


def test_without_the_google_client_it_says_where_it_comes_from(nheww, tmp_path, key):
    settings = settings_of(tmp_path)
    settings.google_client_id = ""
    key.save(settings.backup_key)
    code, _ = nheww(settings, "backup-setup")
    assert "NHEWW_GOOGLE_CLIENT_ID" in str(code) and "docs/SERVER.md" in str(code)


@pytest.fixture
async def left(casa, key, google) -> Settings:
    """A server that made its copy, and that is stopped."""
    settings = await copied(casa, key, google)
    await casa.stop()
    yield settings
    await casa.start()


@pytest.fixture
def in_thread(nheww):
    """The commands have an event loop of their own."""
    import asyncio

    async def run(*args, **more):
        return await asyncio.to_thread(nheww, *args, **more)

    return run


async def test_restoring_by_command_asks_first(left, key, in_thread, monkeypatch):
    monkeypatch.setattr(backup_commands.signal, "signal", lambda *_: None)  # only for the main thread
    before = everything(left.database.parent)
    code, said = await in_thread(left, "restore", typed=f"{RecoveryKey.new().text}\n")
    assert "no copy there that was made for the recovery key" in str(code)
    code, said = await in_thread(left, "restore", typed="girassol\n")
    assert "not a recovery key" in str(code)
    code, said = await in_thread(left, "restore", typed=f"{key.text}\n\nno\n")
    assert code == "Nothing was changed." and "2026-12-02 03:00" in said and "2 lançamentos" in said and "put aside" in said
    # What it will not bring is said before anything is chosen, and what is still on this server stays.
    assert "no pictures or documents" in said.partition("The copies there are")[0]
    assert "Pictures and documents: 2 of 2 will be there" in said and "cannot be recovered" not in said
    code, said = await in_thread(left, "restore", typed=f"{key.text}\n\n")  # nobody answers
    assert "Nothing was changed." in str(code)
    assert everything(left.database.parent) == before and not left.restoring.exists()

    # A server with a login and nothing else yet is asked about too: the password would go.
    only_ana = left.model_copy(update={"database": left.database.parent.parent / "third" / "nheww.db", "backup_dir": None})
    assert (await in_thread(only_ana, "login", "Ana", typed="margarida branca\n"))[0] == 0
    code, said = await in_thread(only_ana, "restore", "--from", str(left.backups), typed=f"{key.text}\n\nno\n")
    assert code == "Nothing was changed." and "1 logins, 0 lançamentos" in said

    # nheww runs: it is got ready, and put in place once it has stopped.
    running = Database(left.database)
    running.claim()
    code, said = await in_thread(left, "restore", typed=f"{' '.join(key.groups)}\n1\nrestore\n")
    assert code == 0 and "restore --swap" in said and left.restoring.exists()
    code, said = await in_thread(left, "restore", "--swap")
    assert "already running" in str(code)
    await running.close()
    code, said = await in_thread(left, "restore", "--swap")
    assert code == 0 and "Restored." in said and "before-restore-" in said
    assert (await in_thread(left, "restore", "--swap"))[1] == "Nothing waits to be restored.\n"


async def test_a_copy_on_the_owners_computer_has_everything_and_can_go_back(left, key, in_thread, tmp_path, monkeypatch):
    monkeypatch.setattr(backup_commands.signal, "signal", lambda *_: None)
    here = tmp_path / "pulled"
    names = await pulled(left, here)
    assert len(names) == 3 and taken(names[0])
    assert not list(left.database.parent.glob("send-*"))
    assert len(await pulled(left, here)) == 1  # the receipts are there already
    assert all(path.read_bytes().startswith(b"age-encryption.org/v1") for path in here.iterdir())

    new = settings_of(tmp_path / "second")
    packed = io.BytesIO()
    with tarfile.open(fileobj=packed, mode="w") as tar:
        for path in here.iterdir():
            tar.add(path, f"./{path.name}")
        for hostile in ("../../nheww.db", "notes.txt"):
            tar.add(next(here.iterdir()), hostile)
    code, said = await in_thread(new, "restore", "--receive", taking=packed.getvalue())
    assert code == 0 and "arrived: " in said
    assert {p.name for p in (tmp_path / "second" / "incoming").iterdir()} == {p.name for p in here.iterdir()}
    # An empty server has nothing to ask about.
    code, said = await in_thread(new, "restore", "--received", typed=f"{key.text}\n\n")
    assert code == 0 and "Restored." in said, (code, said)
    assert "Pictures and documents: 2 of 2" in said and "Google Drive" not in said and "did not come back" not in said
    assert not (tmp_path / "second" / "incoming").exists()
    back = await started(new.database)
    seen = await as_seen(back)
    assert seen["figures"]["spending"] == "1.245,90" and len(seen["files"]) == 2
    await back.stop()

    code, said = await in_thread(new, "restore", "--receive", taking=packed.getvalue()[:5000])
    assert code != 0 and not (tmp_path / "second" / "incoming").exists()


async def test_an_audio_is_in_no_copy_because_it_is_erased_once_it_has_its_words(casa, key, google, tmp_path):
    settings = await copied(casa, key, google)
    await casa.store.keep_file("a" * 64 + ".wav", "voice", 9, None, None, seconds=3)
    (settings.files / ("a" * 64 + ".wav")).write_bytes(b"RIFF")
    assert len(await pulled(settings, tmp_path / "pulled")) == 3  # the records and two pictures


async def test_a_new_server_asks_for_the_approval_before_it_restores(left, key, google, in_thread, tmp_path, monkeypatch):
    monkeypatch.setattr(backup_commands.signal, "signal", lambda *_: None)
    new = settings_of(tmp_path / "second")
    said: list[str] = []
    monkeypatch.setattr(backup_commands, "print", lambda *what, **_: said.append(" ".join(map(str, what))), raising=False)

    def answer(question: str) -> str:
        if question.startswith("3."):
            return google.approve(next(part for part in "\n".join(said).split() if "/auth?" in part))
        return ""

    monkeypatch.setattr("builtins.input", answer)
    code, _ = await in_thread(new, "restore", typed=f"{key.text}\n")
    assert code == 0 and "Restored." in said and new.google_approval.exists()
    # Without its files the copy is as whole as it can be: nothing was asked about that.
    before, after = "\n".join(said).split("\nRestored.\n")
    assert "0 of 2 will be there" in before and "2 are not on this server" in before and "cannot be recovered" not in before
    assert "2 pictures and documents did not come back: only the database goes to Google Drive" in after


# --- the 6 months of a file (#65) ------------------------------------------------------------------


def days(settings: Settings, day: str) -> datetime:
    return datetime.fromisoformat(f"{day} 12:00").replace(tzinfo=settings.tz)


async def test_a_restore_brings_back_no_file_whose_months_are_over(casa, key, google, tmp_path, monkeypatch):
    """The files were sent on 1 December and are in a copy on somebody's computer; it is June."""
    settings = await copied(casa, key, google)
    phone = await casa.logged_in()
    casa.now = days(settings, "2026-12-20")
    phone = await casa.logged_in()
    await with_receipt(phone, receipt("JPEG", lines=["DEPOIS", "TOTAL R$ 5,00"]), "d")
    await pulled(settings, tmp_path / "pulled")
    new = settings_of(tmp_path / "second")
    source = InFolder(tmp_path / "pulled")
    [name] = records(await source.names())
    monkeypatch.setattr(restore, "_now", lambda settings: days(settings, "2027-06-02"))
    ready = await prepare(new, source, key, name)
    assert (ready.receipts, ready.missing) == (1, 0)
    await swap(new, days(new, "2027-06-02"))
    assert len(list(new.files.iterdir())) == 1
    back = Casa(new.database)
    back.now = days(new, "2027-06-02")
    await back.start()
    try:
        assert "recuperar" not in await last_said(back)
        items = (await (await back.logged_in()).get("/api/conversa")).json()["items"]
        found = [(file["kept"], file["expired"], file["until"]) for item in items for file in item["files"]]
        assert found == [(False, True, None), (False, True, None), (True, False, "2027-06-20")]
    finally:
        await back.stop()


async def test_a_restore_leaves_none_on_the_server_either_nor_later_in_what_it_put_aside(casa, key, google):
    settings = await copied(casa, key, google)
    ana = await casa.logged_in()
    casa.now = days(settings, "2027-05-20")
    ana = await casa.logged_in()
    await with_receipt(ana, receipt("JPEG", lines=["DEPOIS", "TOTAL R$ 5,00"]), "d")
    await casa.stop()
    async with nightly.drive_of(settings) as drive:
        source = InDrive(drive, key)
        [name] = records(await source.names())
        await prepare(settings, source, key, name)
        aside = await swap(settings, casa.now)
    assert len(list((aside / "files").glob("*"))) == 5
    casa.now = days(settings, "2027-06-01")
    await casa.start()
    await casa.tick()
    assert len(list((aside / "files").glob("*"))) == 5  # the last day of the first two
    casa.now = days(settings, "2027-06-02")
    await casa.tick()
    assert list(settings.files.iterdir()) == [] and len(list((aside / "files").glob("*"))) == 2
    assert (aside / "nheww.db").is_file()


async def test_a_file_nobody_had_read_does_not_stay_in_what_was_put_aside(casa, key, google):
    """Nothing will ever read it there."""
    settings = await copied(casa, key, google)
    await casa.stop()
    casa.llm = FakeLLM()
    casa.llm.perception_error = OutOfCredits("no credits")  # so it waits in the queue
    await casa.start()
    ana = await casa.logged_in()
    file = (await ana.post("/api/files", content=receipt("JPEG", lines=["NA FILA"]), headers={"content-type": "application/octet-stream"})).json()["file"]
    sent = await ana.post("/api/conversa", json={"key": "message-waits", "text": "@nheww o recibo", "files": [{"file": file}]})
    assert sent.status_code == 201, sent.text
    await casa.engine.idle()
    await casa.stop()
    async with nightly.drive_of(settings) as drive:
        source = InDrive(drive, key)
        [name] = records(await source.names())
        await prepare(settings, source, key, name)
        aside = await swap(settings, casa.now)
    assert (aside / "files" / file).is_file()
    casa.now = days(settings, "2027-06-10")
    await casa.start()
    await casa.tick()
    assert list((aside / "files").iterdir()) == []


def aged(folder: Path, now: datetime) -> None:
    """Nothing changed in it for more than a day."""
    for path in (folder, *folder.rglob("*")):
        os.utime(path, (now.timestamp() - 90_000,) * 2)


async def test_what_was_got_ready_and_never_put_in_place_goes_after_a_day(casa, key, google, tmp_path):
    settings = await copied(casa, key, google)
    await pulled(settings, tmp_path / "pulled")
    source = InFolder(tmp_path / "pulled")
    [name] = records(await source.names())
    await prepare(settings, source, key, name)
    arrived = settings.database.parent / "incoming"  # over SSH, for a restore that nobody went on with
    shutil.copytree(tmp_path / "pulled", arrived)
    tomorrow = datetime.now(settings.tz)
    backup = Backup(settings, casa.store)
    await backup.make(tomorrow)
    assert restore.is_ready(settings) and arrived.is_dir()  # the owner may be typing
    aged(settings.restoring, tomorrow)
    aged(arrived, tomorrow)
    (settings.restoring / "receipt.age").write_bytes(b"x")  # one more file is coming
    await backup.make(tomorrow)
    assert restore.is_ready(settings) and not arrived.exists()
    aged(settings.restoring, tomorrow)
    before = everything(settings.files)
    await backup.make(tomorrow)
    assert not settings.restoring.exists() and everything(settings.files) == before


async def test_a_swap_that_nobody_finished_leaves_no_file_that_the_database_does_not_know(casa, key, google, tmp_path, monkeypatch):
    settings = await copied(casa, key, google)
    await pulled(settings, tmp_path / "pulled")
    ana = await casa.logged_in()
    await with_receipt(ana, receipt("JPEG", lines=["DEPOIS"]), "d")
    await casa.stop()
    source = InFolder(tmp_path / "pulled")
    [name] = records(await source.names())
    await prepare(settings, source, key, name)

    def cut(_folder):
        raise OSError("the power went")

    with monkeypatch.context() as patch:
        patch.setattr(restore, "drop", cut)
        patch.setattr(Path, "unlink", lambda path, missing_ok=False: cut(path) if path.parent == settings.files and path.suffix == ".jpg" else os.unlink(path) if path.exists() else None)
        with pytest.raises(OSError, match="power"):
            await swap(settings, casa.now)
    await casa.start()
    names = {path.name for path in settings.files.iterdir()}
    known = set(await casa.store.files())
    assert len({name.partition(".")[0] for name in names}) == 3 and len(known) == 2
    tomorrow = datetime.now(settings.tz)
    aged(settings.restoring, tomorrow)
    await Backup(settings, casa.store).make(tomorrow)
    left = {path.name for path in settings.files.iterdir()}
    assert not settings.restoring.exists() and known <= left and len({name.partition(".")[0] for name in left}) == 2


async def test_what_was_put_aside_and_cannot_be_read_is_left_as_it_is(casa, key, google):
    settings = settings_of(casa.path.parent)
    for number, content in enumerate((b"no database", b"")):
        aside = settings.database.parent / f"before-restore-2026-12-0{number + 1}_120000"
        (aside / "files").mkdir(parents=True)
        (aside / "nheww.db").write_bytes(content)
        (aside / "files" / f"{'a' * 64}.jpg").write_bytes(b"x")
    casa.now = days(settings, "2027-06-10")
    await casa.tick()
    assert len(list(settings.database.parent.glob("before-restore-*/files/*"))) == 2
    assert list(settings.files.iterdir()) == []


async def test_files_kept_before_there_was_a_limit_have_the_day_of_their_message(tmp_path):
    """A clock that was behind for one of them does not make it old."""
    from nheww.migrations import FOLDER, load

    conn = sqlite3.connect(tmp_path / "old.db")
    conn.execute("CREATE TABLE messages (id INTEGER PRIMARY KEY, created_at TIMESTAMP, attachment_id INTEGER)")
    conn.execute("CREATE TABLE transactions (id INTEGER PRIMARY KEY, attachment_id INTEGER)")
    conn.execute("CREATE TABLE attachments (id INTEGER PRIMARY KEY, message_id INTEGER)")
    moments = ("2026-12-01 10:00:00.000000", "2020-01-01 00:00:00.000000", "2026-12-05 10:00:00.000000")
    for number, at in enumerate(moments, start=1):
        conn.execute("INSERT INTO messages (id, created_at) VALUES (?, ?)", (number, at))
        conn.execute("INSERT INTO attachments VALUES (?, ?)", (number, number))
    [migration] = [one for one in load(FOLDER) if one.name.endswith("six_months")]
    for statement in migration.statements():
        conn.execute(statement)
    assert [at for [at] in conn.execute("SELECT sent_at FROM attachments ORDER BY id")] == [moments[0], moments[0], moments[2]]
    conn.close()
