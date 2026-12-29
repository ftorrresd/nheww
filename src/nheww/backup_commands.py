"""The commands about copies: `nheww backup`, `backup-setup`, `backup-send` and `restore`.

They run on the server, next to a nheww that may be running, and talk to the owner, who is at a
terminal of their own computer (the Makefile). So what is said here is in English, like the rest of
what only the owner sees.
"""

from __future__ import annotations

import asyncio
import getpass
import secrets
import shutil
import signal
import sqlite3
import sys
import tarfile
import tempfile
from collections.abc import AsyncIterator, Callable
from contextlib import asynccontextmanager
from datetime import datetime
from pathlib import Path
from typing import IO, Any

from . import restore
from .config import Settings
from .copies import CannotOpen, NotAKey, RecoveryKey, Sealer, records_name, taken
from .db import Database, InUse
from .drive import RETURN, Drive, DriveFailed
from .files import KeptFiles
from .nightly import Backup, Busy, alone, drive_of
from .store import Store

CLEAR = "\x1b[2J\x1b[3J\x1b[H"  # the screen, and what can be scrolled back to
WHAT_TO_DO = {
    "withdrawn": "The access was withdrawn, or has expired. Approve it again: make backup-setup",
    "client": "Google does not know the client: check NHEWW_GOOGLE_CLIENT_ID and"
    " NHEWW_GOOGLE_CLIENT_SECRET in .env.prod, then make deploy.",
    "off": "Turn on the Google Drive API in the Google project (docs/SERVER.md), wait a minute and"
    " try again.",
    "full": "There is no room on Google Drive. Make some and try again.",
    "busy": "Google did not take the requests. Try again later.",
    "unreachable": "Google could not be reached. Try again later.",
    "refused": "Google refused.",
}

NOT_ON_DRIVE = "Pictures and documents do not go there: make backup-pull brings them, encrypted, to your computer."


def _ask(question: str, how: Callable[[str], str] | None = None) -> str:
    """Python's own Ctrl+C while it waits: the event loop's would only take effect after the answer.
    Nobody there to answer is a no."""
    before = signal.getsignal(signal.SIGINT)
    if before is not signal.SIG_IGN:
        signal.signal(signal.SIGINT, signal.default_int_handler)
    try:
        return (how or input)(question)
    except EOFError:
        sys.exit("\nNothing was changed.")
    finally:
        signal.signal(signal.SIGINT, before)


def run(what: Any) -> Any:
    """A command, with what can go wrong in it said in words."""
    try:
        return asyncio.run(what)
    except DriveFailed as exc:
        sys.exit(f"{WHAT_TO_DO[exc.why]} ({exc})")
    except (Busy, CannotOpen, NotAKey, restore.NotRestored) as exc:
        sys.exit(str(exc))
    except InUse as exc:
        sys.exit(f"Not now: {exc}")
    except (OSError, sqlite3.Error) as exc:
        sys.exit(f"It did not work: {exc}")


@asynccontextmanager
async def _backup_of(settings: Settings) -> AsyncIterator[Backup]:
    """The database as it is: a copy never needs an upgrade first, and nheww may be running."""
    if not settings.database.exists():
        sys.exit(f"There is no database at {settings.database}.")
    db = Database(settings.database, settings.timezone)
    await db.connect()
    try:
        store = Store(db)
        yield Backup(settings, store)
    finally:
        await db.close()


async def backup(settings: Settings) -> None:
    """Everything that is done every night, now."""
    async with _backup_of(settings) as backup:
        print(await backup.make(datetime.now(settings.tz)), flush=True)
        if backup.on_drive():
            print(f"The database is on Google Drive too. {NOT_ON_DRIVE}")
        else:
            print("It is only on this server: make backup-setup", file=sys.stderr)


async def send(settings: Settings, has: list[str], out: IO[bytes]) -> None:
    """A copy made now, with every picture and document but those the other side `has`, as a tar."""
    sealer = Sealer.load(settings.backup_key)
    if sealer is None:
        sys.exit("There is no recovery key yet: make backup-setup")
    async with _backup_of(settings) as backup:
        with (
            alone(settings),
            tempfile.TemporaryDirectory(dir=settings.database.parent, prefix="send-") as folder,
            tarfile.open(fileobj=out, mode="w|") as tar,
        ):
            now, part = datetime.now(settings.tz), Path(folder) / "part"
            snapshot = await backup.store.db.backup(Path(folder) / "nheww.db")
            await asyncio.to_thread(sealer.seal_records, snapshot, part)
            await asyncio.to_thread(tar.add, part, records_name(now))
            files = KeptFiles(settings.files, backup.store)
            for file in await files.names():
                name = sealer.receipt_name(file)
                if name in has:
                    continue
                try:
                    await asyncio.to_thread(sealer.seal_receipt, files.path(file), part)
                except FileNotFoundError:
                    print(
                        "A picture or document is not on the server's disk any more.",
                        file=sys.stderr,
                    )
                    continue
                await asyncio.to_thread(tar.add, part, name)


# --- setting it up --------------------------------------------------------------------------------


async def setup(settings: Settings, *, new_key: bool = False) -> None:
    """The recovery key, if there is none, and the approval of Google Drive."""
    if Sealer.load(settings.backup_key) is None or new_key:
        _new_key(settings, replaces=new_key and settings.backup_key.exists())
    else:
        print("There is a recovery key already, and it stays. (Lost it? make backup-new-key)")
    _need_client(settings)
    async with drive_of(settings) as drive:
        await _approve(drive)
    print("\nGoogle Drive is approved. Making the first copy...")
    await backup(settings)
    print("Done. From now on the database goes there every night at 03:00, and nothing else does.")


def _need_client(settings: Settings) -> None:
    if not (settings.google_client_id and settings.google_client_secret):
        sys.exit(
            "NHEWW_GOOGLE_CLIENT_ID and NHEWW_GOOGLE_CLIENT_SECRET are not set: docs/SERVER.md says"
            " where they come from. Put them in .env.prod, then make deploy, and run this again."
        )


def _new_key(settings: Settings, *, replaces: bool) -> None:
    """Show a new recovery key, once, and go on only when the person has it."""
    if replaces:
        print(
            "This makes a new recovery key. Copies made until now still need the old one, and are"
            " kept for as long as they would have been."
        )
        if _ask("Type new to go on: ").strip().lower() != "new":
            sys.exit("Nothing was changed.")
    key = RecoveryKey.new()
    groups = key.groups
    rows = [groups[at : at + 5] for at in range(0, len(groups), 5)]
    print(
        f"\nThis is the recovery key {key.name}. It is shown this one time, and nheww does not keep it."
        "\nWithout it every copy is worthless: nobody can open them, not you, not Google, not nheww."
        "\n\nFor a password manager, the whole line:\n"
        f"\n    {key.text}\n"
        "\nOr on paper: AGE-SECRET-KEY-1 and then these groups. Capitals do not matter, and there"
        "\nis no letter B, I or O and no digit 1 among them.\n"
    )
    for number, row in enumerate(rows):
        print(f"    {number * 5 + 1:>2}-{number * 5 + len(row):<2}   {'  '.join(row)}")
    print("\nWrite it down now, away from this server and from your Google account.\n")
    for number in sorted(secrets.SystemRandom().sample(range(len(groups)), 2)):
        for left in (2, 1, 0):
            typed = _ask(f"From what you wrote down, group {number + 1}: ")
            if typed.strip().upper() == groups[number]:
                break
            if not left:
                sys.exit("That is not it. Nothing was changed: run this again for another key.")
            print("That is not it.")
    key.save(settings.backup_key)
    if sys.stdout.isatty():
        print(CLEAR, end="")
    print(f"The recovery key {key.name} is in use, and is not shown again.")


async def _approve(drive: Drive) -> None:
    asked = drive.ask()
    print(
        "\n1. Open this address in the browser of any computer, and allow the access:\n"
        f"\n{asked.address}\n"
        "\n2. The browser then says that it cannot open a page. That is right: nheww is not on that"
        f"\n   computer. Copy the whole address of that page, which begins with {RETURN}/?\n"
    )
    while True:
        try:
            return await drive.approved(asked, _ask("3. Paste it here: "))
        except ValueError as exc:
            print(exc)


# --- restoring ------------------------------------------------------------------------------------


def receive(settings: Settings, stream: IO[bytes]) -> None:
    """Take copies in from the owner's computer, as a tar."""
    folder = _incoming(settings)
    shutil.rmtree(folder, ignore_errors=True)
    folder.mkdir(parents=True, mode=0o700)
    found = 0
    try:
        with tarfile.open(fileobj=stream, mode="r|*") as tar:
            for member in tar:
                name = restore.incoming(member.name)
                content = tar.extractfile(member) if name and member.isfile() else None
                if content is None:
                    continue
                with (folder / str(name)).open("wb") as out:
                    shutil.copyfileobj(content, out, 1024 * 1024)
                found += taken(str(name)) is not None
    except (tarfile.TarError, OSError) as exc:
        shutil.rmtree(folder, ignore_errors=True)
        sys.exit(f"The copies did not arrive: {exc}")
    if not found:
        shutil.rmtree(folder, ignore_errors=True)
        sys.exit("There is no copy of the records there (nheww-....db.gz.age).")
    print(f"Copies of the records that arrived: {found}.")


def _incoming(settings: Settings) -> Path:
    return settings.database.parent / "incoming"


async def restore_copy(
    settings: Settings, folder: Path | None, name: str | None, *, received: bool = False
) -> None:
    """From Google Drive, from a folder, or from what `receive` took in."""
    if received:
        folder = _incoming(settings)
        if not folder.is_dir():
            sys.exit("No copy arrived.")
    try:
        key = _ask_for_key()
        if folder is not None:
            await _restore(settings, restore.InFolder(folder), key, name)
            return
        _need_client(settings)
        async with drive_of(settings) as drive:
            if not drive.approval.exists():
                await _approve(drive)
            await _restore(settings, restore.InDrive(drive, key), key, name)
    finally:
        if received:
            shutil.rmtree(_incoming(settings), ignore_errors=True)


def _ask_for_key() -> RecoveryKey:
    """It is not shown while it is typed, and is kept nowhere."""
    while True:
        typed = (
            _ask("The recovery key (it is not shown): ", getpass.getpass)
            if sys.stdin.isatty()
            else sys.stdin.readline()
        )
        try:
            return RecoveryKey.read(typed)
        except NotAKey as exc:
            if not sys.stdin.isatty():
                raise
            print(exc)


async def _restore(
    settings: Settings, source: restore.Source, key: RecoveryKey, name: str | None
) -> None:
    copies = restore.records(await source.names())
    if not copies:
        sys.exit(f"There is no copy there that was made for the recovery key {key.name}.")
    if not source.with_files:
        print(
            "\nThe copies on Google Drive have the database, and no pictures or documents. Those come"
            "\nback from what make backup-pull brought: make restore FROM=backups"
        )
    ready = await restore.prepare(settings, source, key, name or _choose(copies), say=print)
    try:
        now = restore.there_now(settings)
        print(f"\nThe copy is good: {ready.name}")
        print(f"  In it:  {_told(ready.held)}")
        print(f"  Now:    {_told(now) if now else 'a database that cannot be read'}")
        failed = ready.missing if source.with_files else 0
        whole = ready.receipts + ready.missing
        print(f"  Pictures and documents: {ready.receipts} of {whole} will be there.")
        if failed:
            print(f"  {failed} of them cannot be recovered. Their lançamentos can.")
        elif ready.missing:
            print(f"  {ready.missing} are not on this server: the app will say so where they were.")
        if failed or now is None or not now.empty:
            print(
                "\nThe copy takes the place of everything there is now, passwords and devices"
                " included.\nWhat was written after it will not be in nheww. It is put aside first."
            )
            if _ask("Type restore to go on: ").strip().lower() != "restore":
                sys.exit("Nothing was changed.")
    except BaseException:
        restore.drop(settings)
        raise
    try:
        await swap(settings)
    except InUse:
        print("Ready. It takes effect once nheww has stopped: nheww restore --swap")


async def swap(settings: Settings) -> None:
    """The second step, for when nheww was running during the first."""
    if not restore.is_ready(settings):
        print("Nothing waits to be restored.")
        return
    without = restore.without(settings)
    aside = await restore.swap(settings, datetime.now(settings.tz))
    print("Restored.")
    if without:
        print(
            f"{without} pictures and documents did not come back: only the database goes to Google"
            " Drive.\nThe lançamentos, the messages and what nheww read in the files are all there."
        )
    if aside is not None:
        print(f"What was there before is in {aside}, until the nightly copy finds it too old.")


def _choose(copies: list[str]) -> str:
    print("\nThe copies there are:")
    for number, name in enumerate(copies, start=1):
        print(f"  {number:>2}  {taken(name):%Y-%m-%d %H:%M}")
    while True:
        typed = _ask("Which one? [1, the newest] ").strip() or "1"
        if typed.isascii() and typed.isdigit() and 1 <= int(typed) <= len(copies):
            return copies[int(typed) - 1]


def _told(held: restore.Held) -> str:
    if held.empty:
        return "nothing"
    last = f", the last of {held.last}" if held.last else ""
    return f"{held.people} logins, {held.entries} lançamentos, {held.messages} messages{last}"
