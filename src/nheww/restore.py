"""Putting a copy back in the place of the data, in two steps.

`prepare` gets the copy, opens it with the recovery key and checks it, all in a folder of its own
(`restore`, next to the database): nheww may be running, and nothing of what is there changes. A
wrong key, a damaged copy, one from a newer nheww or one from before the schema began anew ends here.

`swap` puts it in place, with nheww stopped. What was there goes aside, whole, into
`before-restore-...`. It can be stopped at any moment: the database is the one from before or the
restored one, never half of each, and `swap` again finishes it.

**The pictures and documents** are in the copies on the owner's computer and in none on Google Drive.
Those that are still on this server stay, wherever the copy comes from. Without the others the
restored database is as whole as before, and the app says of each that it is no longer there.
"""

from __future__ import annotations

import asyncio
import json
import os
import shutil
import sqlite3
from collections.abc import Callable
from contextlib import suppress
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Any, Protocol
from zoneinfo import ZoneInfo

from .config import ASIDE, Settings
from .conversa import StoredConversa
from .copies import (
    CannotOpen,
    RecoveryKey,
    Sealer,
    is_receipt,
    matches,
    taken,
    write_private,
)
from .db import Database, MigrationFailed, NotCarriedOver, SchemaMismatch, parse_utc
from .drive import Drive, OnDrive
from .nightly import alone, folder_of
from .store import Store

READY = "ready.json"


class NotRestored(Exception):
    """The copy cannot be used. Nothing was changed."""


class Source(Protocol):
    """Where copies are."""

    with_files: bool  # should the pictures and documents be there too?

    async def names(self) -> list[str]:
        """All of them: the databases, and the pictures and documents."""
        ...

    async def fetch(self, name: str, target: Path) -> None: ...


class InFolder:
    """Copies in a folder of this computer."""

    with_files = True

    def __init__(self, folder: Path) -> None:
        self.folder = folder

    async def names(self) -> list[str]:
        return [path.name for path in self.folder.iterdir() if path.is_file()]

    async def fetch(self, name: str, target: Path) -> None:
        await asyncio.to_thread(shutil.copyfile, self.folder / name, target)


class InDrive:
    """Those that were made for one recovery key."""

    with_files = False

    def __init__(self, drive: Drive, key: Sealer) -> None:
        self.drive, self.folder = drive, folder_of(key)
        self._files: dict[str, OnDrive] = {}

    async def names(self) -> list[str]:
        for folder in await self.drive.folders():
            if folder.name == self.folder:
                self._files |= {file.name: file for file in await self.drive.files(folder.id)}
        return list(self._files)

    async def fetch(self, name: str, target: Path) -> None:
        await self.drive.download(self._files[name], target)


@dataclass(frozen=True)
class Held:
    """What a database has, for a person to recognise it by."""

    entries: int
    messages: int
    last: str | None  # the moment of its last message, by the household's clock
    people: int

    @property
    def empty(self) -> bool:
        return not self.entries and not self.messages and not self.people


@dataclass(frozen=True)
class Ready:
    """A copy that was checked and can be put in place."""

    name: str
    held: Held
    receipts: int  # the pictures and documents it will have
    missing: int  # those that neither the server nor the place of the copy has


def records(names: list[str]) -> list[str]:
    """The copies of the records among them, the newest first."""
    return sorted((n for n in names if taken(n)), key=lambda n: (taken(n), n), reverse=True)


async def prepare(
    settings: Settings,
    source: Source,
    key: RecoveryKey,
    name: str,
    *,
    say: Callable[[str], None] = lambda _: None,
) -> Ready:
    """Get the copy `name` ready. Raises NotRestored, CannotOpen, DriveFailed and OSError, and then
    there is nothing left of it."""
    folder = settings.restoring
    drop(settings)
    folder.mkdir(parents=True, mode=0o700)
    try:
        part = folder / "copy.age"
        say(f"Getting {name}...")
        await source.fetch(name, part)
        database = folder / "nheww.db"
        await asyncio.to_thread(key.open_records, part, database)
        part.unlink()
        await asyncio.to_thread(_check, database)
        held, receipts, missing = await _make_usable(settings, source, key, name, database, say)
        ready = Ready(name, held, receipts, missing)
        without = 0 if source.with_files else missing
        what = {"name": name, "public": key.public, "without": without}
        write_private(folder / READY, json.dumps(what))
        return ready
    except BaseException:
        drop(settings)
        raise


def drop(settings: Settings) -> None:
    """Forget what was got ready."""
    (settings.restoring / READY).unlink(missing_ok=True)
    shutil.rmtree(settings.restoring, ignore_errors=True)


def is_ready(settings: Settings) -> bool:
    return (settings.restoring / READY).is_file()


def without(settings: Settings) -> int:
    """How many pictures and documents what is ready goes without, because they are in no copy on
    Google Drive."""
    what = json.loads((settings.restoring / READY).read_text(encoding="utf-8"))
    return what.get("without", 0)


def _check(database: Path) -> None:
    conn = sqlite3.connect(database)
    try:
        [found] = conn.execute("PRAGMA integrity_check(1)").fetchone()
        if found != "ok" or conn.execute("PRAGMA foreign_key_check").fetchone():
            raise NotRestored("The database in this copy is damaged.")
        if not conn.execute("PRAGMA user_version").fetchone()[0]:
            raise NotRestored("What is in this copy is no database of nheww.")
    except sqlite3.DatabaseError as exc:
        raise NotRestored("What is in this copy is no database.") from exc
    finally:
        conn.close()


async def _make_usable(
    settings: Settings,
    source: Source,
    key: RecoveryKey,
    name: str,
    database: Path,
    say: Callable[[str], None],
) -> tuple[Held, int, int]:
    """Upgrade it to this nheww, get its receipts, and tell it that it was restored."""
    db = Database(database, settings.timezone)
    await db.connect()
    try:
        try:
            await db.initialize(copy=False)
        except NotCarriedOver as exc:
            raise NotRestored(
                "An earlier version of nheww made this copy, and what is in it is not carried over to"
                " this one. Nothing was replaced. Choose a copy made since then. This one can still be"
                ' read without nheww (docs/SERVER.md, "Opening a copy without nheww").'
            ) from exc
        except (SchemaMismatch, MigrationFailed) as exc:
            raise NotRestored(f"This nheww cannot use the database in this copy: {exc}") from exc
        held, store, now = _held(db.conn, db.tz), Store(db), _now(settings)
        store.expire_files(now.date())  # nobody looks for those, and nobody misses them
        receipts, missing = await _receipts(settings, source, key, store, say)
        # Nights since the copy are no nights without one, and nothing of then is failing now.
        await store.set_job_key("backup missed", f"{now:%Y-%m-%d}")
        await store.set_job_key("backup broken", "no")
        await store.set_job_key("restored", now.isoformat(timespec="seconds"))
        text = (
            f"A conversa e os lançamentos voltaram a ser como eram em {taken(name):%d/%m/%Y, às %H:%M}."
            " O que veio depois não está mais aqui."
        )
        files = "1 foto ou documento" if missing == 1 else f"{missing} fotos ou documentos"
        if missing and source.with_files:
            text += f" Não deu para recuperar {files}."
        elif missing:
            text += f" {files} não {'voltou' if missing == 1 else 'voltaram'}, porque o backup do"
            text += " Google Drive não guarda arquivos."
        await StoredConversa(store).say(text, notice=True)
        return held, receipts, missing
    finally:
        await db.close()  # and all of it is in the one file


def _now(settings: Settings) -> datetime:
    return datetime.now(settings.tz)


async def _receipts(
    settings: Settings,
    source: Source,
    key: RecoveryKey,
    store: Store,
    say: Callable[[str], None],
) -> tuple[int, int]:
    """-> how many there are, and how many could not be had. Those whose months are over
    (`expire_files`) do not count: they come from nowhere, and `swap` takes them from the server. Those the server still has are not
    fetched, also when only an earlier restore put them aside: a file's name says what is in it."""
    folder, part = settings.restoring / "files", settings.restoring / "receipt.age"
    folder.mkdir()
    places = [settings.files, *settings.database.parent.glob(f"{ASIDE}*/files")]
    over = await store.unwanted_files()
    wanted, there, missing = [one for one in await store.files() if one not in over], None, 0
    for file in over:
        await store.forget_file(file)
    for number, file in enumerate(wanted, start=1):
        if number % 100 == 0:
            say(f"{number} of {len(wanted)} pictures and documents")
        if await asyncio.to_thread(_have, [place / file for place in places], folder / file, file):
            continue
        if there is None:
            there = set(await source.names()) if source.with_files else set()
        copy = key.receipt_name(file)
        try:
            if copy not in there:
                raise CannotOpen("it is not there")
            await source.fetch(copy, part)
            await asyncio.to_thread(key.open_receipt, part, folder / file, file)
        except CannotOpen as exc:
            if source.with_files:
                say(f"A picture or document cannot be had: {exc}")
            missing += 1
            await store.forget_file(file)
    part.unlink(missing_ok=True)
    return len(wanted) - missing, missing


def _have(places: list[Path], target: Path, file: str) -> bool:
    """Is it on this server, whole? Then `target` is one more name for it."""
    for path in places:
        if path.is_file() and matches(path, file):
            os.link(path, target)
            return True
    return False


def _held(conn: sqlite3.Connection, tz: ZoneInfo) -> Held:
    def one(sql: str) -> Any:
        return conn.execute(sql).fetchone()[0]

    last = one("SELECT CAST(max(created_at) AS TEXT) FROM messages")
    return Held(
        one("SELECT count(*) FROM transactions WHERE status = 'confirmed'"),
        one("SELECT count(*) FROM messages"),
        f"{parse_utc(last).astimezone(tz):%Y-%m-%d %H:%M}" if last else None,
        one("SELECT count(*) FROM users"),
    )


def there_now(settings: Settings) -> Held | None:
    """What a restore would take the place of; None when that cannot be read."""
    if not settings.database.exists():
        return Held(0, 0, None, 0)
    try:
        conn = sqlite3.connect(settings.database)
        try:
            return _held(conn, settings.tz)
        finally:
            conn.close()
    except sqlite3.Error:
        return None


async def swap(settings: Settings, now: datetime) -> Path | None:
    """Put what is ready in place. -> where what was there is now; None if there was nothing.
    Raises InUse while nheww runs, and Busy while a copy is made."""
    db = Database(settings.database, settings.timezone)
    db.claim()
    try:
        with alone(settings):
            return await asyncio.to_thread(_swap, settings, now)
    finally:
        await db.close()


def _swap(settings: Settings, now: datetime) -> Path | None:
    ready, live, files = settings.restoring, settings.database, settings.files
    if not is_ready(settings):
        raise NotRestored("Nothing is ready to be restored.")
    what = json.loads((ready / READY).read_text(encoding="utf-8"))
    restored = ready / "nheww.db"
    aside = live.with_name(what["aside"]) if "aside" in what else None
    if restored.exists():  # or an earlier try got further than this
        if live.exists():
            # Anew also when an earlier try had done it: nheww may have run since.
            earlier, aside = aside, _free(live.with_name(f"{ASIDE}{now:%Y-%m-%d_%H%M%S}"))
            write_private(ready / READY, json.dumps(what | {"aside": aside.name}))
            _put_aside(live, files, ready / "aside", aside)
            if earlier not in (None, aside):  # it may have been named and never made
                shutil.rmtree(str(earlier), ignore_errors=True)
        # The restored receipts join the ones that are there, and only then the database changes.
        files.mkdir(parents=True, exist_ok=True)
        for path in _kept(ready / "files"):
            part = files / f"{path.name}.part"
            part.unlink(missing_ok=True)
            os.link(path, part)
            os.replace(part, files / path.name)
            part.unlink(missing_ok=True)  # it stays when both were the same file already
        for path in _beside(live):
            path.unlink()  # what was not in the file yet belongs to the old one, and is aside
        os.sync()
        restored.replace(live)
        os.sync()
    # What the restored database does not know would stay for ever.
    keep = {path.stem for path in _kept(ready / "files")}
    for path in _kept(files):
        if path.name.partition(".")[0] not in keep:  # a small picture goes with its large one
            path.unlink()
    if not settings.backup_key.exists():
        Sealer(what["public"]).save(settings.backup_key)
    drop(settings)
    return aside


def _free(path: Path) -> Path:
    number, free = 2, path
    while free.exists():
        number, free = number + 1, path.with_name(f"{path.name}_{number}")
    return free


def _put_aside(live: Path, files: Path, part: Path, aside: Path) -> None:
    """Second names for the same files: nothing is copied, and nothing is missing meanwhile."""
    shutil.rmtree(part, ignore_errors=True)
    (part / "files").mkdir(parents=True)
    with suppress(sqlite3.Error):  # a database that is damaged goes aside as it is
        conn = sqlite3.connect(live)
        try:
            conn.execute("PRAGMA wal_checkpoint(TRUNCATE)")  # all of it into the one file
        finally:
            conn.close()
    for path in (live, *_beside(live)):
        os.link(path, part / path.name)
    for path in _kept(files):
        os.link(path, part / "files" / path.name)
    part.replace(aside)


def _beside(database: Path) -> list[Path]:
    """What SQLite keeps next to a database while it is open."""
    beside = [database.with_name(database.name + end) for end in ("-wal", "-shm")]
    return [path for path in beside if path.exists()]


def _kept(folder: Path) -> list[Path]:
    return [path for path in folder.iterdir() if path.is_file()] if folder.is_dir() else []


def incoming(name: str) -> str | None:
    """The name of a copy that was sent to the server, made harmless; None for any other file."""
    base = name.replace("\\", "/").rpartition("/")[2]
    return base if is_receipt(base) or taken(base) else None
