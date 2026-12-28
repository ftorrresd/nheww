"""The copy of every night: of the database next to it, and, once `nheww backup-setup` was done, of
the records and the receipts on Google Drive, closed with a key the server cannot open (copies.py).

It is taken at 03:00 (BACKUP_HOUR in config.py) on the household's clock, or at the first start
after that. What fails is tried again every hour, from where it was. The conversa is told once a
night that it failed, once that it works again, and of nights that had no copy at all.

**On Drive** there is one folder for each recovery key that was ever used, "nheww" and the key's
name. What is there is asked of Drive every night and remembered nowhere, so a file somebody deleted
goes again, and a database that was restored has nothing wrong to say about it:

- the records, every night whole, kept NHEWW_BACKUP_KEEP_DAYS days;
- each receipt once. When the casa no longer has it, it is marked with that day, and goes when the
  last copy of the records that may show it does.

It is a part of the program on its own, and not of the scheduler, because the first night can take
hours.
"""

from __future__ import annotations

import asyncio
import fcntl
import logging
import shutil
import time
from collections.abc import Awaitable, Callable, Iterator
from contextlib import contextmanager
from datetime import date, datetime, timedelta
from pathlib import Path

from .config import BACKUP_HOUR, Settings
from .conversa import Conversa
from .copies import Sealer, is_receipt, records_name, taken
from .db import backup_now
from .drive import Approval, Drive, DriveFailed, Google, OnDrive
from .engine import STOPPED_AFTER
from .files import KeptFiles
from .store import Store

log = logging.getLogger(__name__)

AGAIN = timedelta(hours=1)
NIGHT = timedelta(hours=3)  # one that nobody even tried a copy in was a night without one
LATE = 60.0  # seconds after which it should have woken by now
LONGEST_SLEEP = 3600.0  # the clock of the household can change, and that of the server be put right
ASIDE = "before-restore-"  # the folders restore.py leaves what was there in

MSG_AGAIN = " Tento de novo de hora em hora e aviso quando der certo."
MSG_BY_HAND = " Quem cuida do servidor precisa "
MSG_FAILED = {
    "withdrawn": "⚠️ A cópia de segurança não chegou ao Google Drive: o acesso foi retirado ou expirou."
    + MSG_BY_HAND
    + "aprová-lo de novo, com <code>make backup-setup</code>.",
    "client": "⚠️ A cópia de segurança não chegou ao Google Drive: o Google não reconhece o cliente "
    "das configurações." + MSG_BY_HAND + "corrigir <code>NHEWW_GOOGLE_CLIENT_ID</code> e "
    "<code>NHEWW_GOOGLE_CLIENT_SECRET</code>.",
    "off": "⚠️ A cópia de segurança não chegou ao Google Drive: a API do Drive está desativada."
    + MSG_BY_HAND
    + "ativá-la no projeto do Google.",
    "full": "⚠️ A cópia de segurança não chegou ao Google Drive: não há mais espaço. É preciso "
    "liberar espaço no Drive de quem cuida do servidor." + MSG_AGAIN,
    "busy": "⚠️ A cópia de segurança não chegou ao Google Drive: o Google não aceitou os pedidos."
    + MSG_AGAIN,
    "unreachable": "⚠️ A cópia de segurança não chegou ao Google Drive: não consegui conexão."
    + MSG_AGAIN,
    "refused": "⚠️ A cópia de segurança não chegou ao Google Drive: o Google recusou o pedido."
    + MSG_AGAIN,
    "here": "⚠️ Não consegui fazer a cópia de segurança no servidor. O disco pode estar cheio."
    + MSG_AGAIN,
}
MSG_WORKS_AGAIN = "✅ A cópia de segurança voltou a funcionar. A de hoje está feita."


def msg_no_copy(nights: list[date]) -> str:
    if len(nights) == 1:
        when = f"na madrugada de {nights[0]:%d/%m}"
    else:
        when = f"em {len(nights)} madrugadas, de {nights[0]:%d/%m} a {nights[-1]:%d/%m}"
    return f"⚠️ Não houve cópia de segurança {when}: eu estava desligado. Faço uma agora."


class Busy(Exception):
    """Another process is making a copy, or restoring one."""


@contextmanager
def alone(settings: Settings) -> Iterator[None]:
    """One copy at a time, `nheww backup` in another process included. Raises Busy."""
    settings.database.parent.mkdir(parents=True, exist_ok=True)
    with settings.database.with_name("backup.lock").open("a") as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            raise Busy("Another copy is being made at this moment.") from None
        yield


def drive_of(settings: Settings, *, moved: Callable[[], None] = lambda: None) -> Drive:
    google = Google(settings.google_client_id, settings.google_client_secret, settings.google_url)
    return Drive(google, Approval(settings.google_approval), moved=moved)


def folder_of(sealer: Sealer) -> str:
    return f"nheww {sealer.name}"


class Backup:
    """Makes the copies. `open_drive` gives a Drive to use and close."""

    def __init__(
        self,
        settings: Settings,
        store: Store,
        files: KeptFiles,
        open_drive: Callable[[], Drive] | None = None,
    ) -> None:
        self.settings, self.store, self.files = settings, store, files
        self._open_drive = open_drive or (lambda: drive_of(settings, moved=self.moved))
        self.moved_at = time.monotonic()

    def moved(self) -> None:
        self.moved_at = time.monotonic()

    def on_drive(self) -> bool:
        """Was `nheww backup-setup` done? An approval that no longer counts is one too."""
        return self.settings.backup_key.is_file() and self.settings.google_approval.is_file()

    async def make(self, now: datetime, *, anew: bool = True) -> Path:
        """All of it, now: -> the copy next to the database. Without `anew`, what this night has
        already is not made again. Raises Busy, DriveFailed, OSError and sqlite3.Error."""
        with alone(self.settings):
            night = f"{now:%Y-%m-%d}"
            counts = self.store.db.up_to_date() and now >= _begins(now)
            folder = self.settings.backups
            here = max(folder.glob(f"nheww-{night}_[0-9][0-9][0-9][0-9].db"), default=None)
            if anew or here is None or await self.store.job_key("backup") != night:
                here = await backup_now(self.store.db, folder, self.settings.backup_keep_days, now)
                self._drop_old_asides(now)
                if counts:
                    await self.store.set_job_key("backup", night)
                log.info("backup written: %s", here)
            self.moved()
            sealer = Sealer.load(self.settings.backup_key)
            if sealer is not None:
                closed = await self.close(sealer, here)
                if self.on_drive():
                    async with self._open_drive() as drive:
                        await self._send(drive, sealer, closed, now)
                    if counts:
                        await self.store.set_job_key("drive", night)
                    log.info("backup on Google Drive: %s", closed.name)
            return here

    async def close(self, sealer: Sealer, here: Path) -> Path:
        """The closed copy of one that is next to the database. Only the newest is kept."""
        made = datetime.strptime(here.stem, "nheww-%Y-%m-%d_%H%M")
        closed = here.with_name(records_name(made))
        key = here.with_name("closed-with.txt")  # another key may have closed the one that is there
        if not closed.exists() or not key.exists() or key.read_text() != sealer.name:
            await asyncio.to_thread(sealer.seal_records, here, closed)
            key.write_text(sealer.name)
        for other in here.parent.glob("nheww-*.db.gz.age"):
            if other != closed:
                other.unlink(missing_ok=True)
        self.moved()
        return closed

    def _drop_old_asides(self, now: datetime) -> None:
        """What was put aside by a restore is a copy too, and is kept no longer than others."""
        for aside in self.settings.database.parent.glob(f"{ASIDE}*"):
            try:
                put = date.fromisoformat(aside.name.removeprefix(ASIDE)[:10])
            except ValueError:
                continue
            if put < self._oldest(now):
                shutil.rmtree(aside, ignore_errors=True)

    def _oldest(self, now: datetime) -> date:
        """The first day whose copies are kept."""
        return (now - timedelta(days=self.settings.backup_keep_days - 1)).date()

    # --- on Google Drive -------------------------------------------------------------------------

    async def _send(self, drive: Drive, sealer: Sealer, closed: Path, now: datetime) -> None:
        """The records go first: they are small, and worth the most."""
        folders = await drive.folders()
        mine = next((f.id for f in folders if f.name == folder_of(sealer)), None)
        if mine is None:
            mine = await drive.new_folder(folder_of(sealer))
        there = await self._without_old(drive, await drive.files(mine), now, spare=True)
        if closed.name not in {file.name for file in there}:
            await drive.upload(mine, closed, closed.name)
            there.append(OnDrive("", closed.name))
        await self._send_receipts(drive, sealer, mine, there, now)
        await self._without_old(drive, [f for f in there if f.id], now, spare=False)
        for folder in folders:
            if folder.id != mine and folder.name.startswith("nheww "):
                await self._empty(drive, folder, now)

    async def _send_receipts(
        self, drive: Drive, sealer: Sealer, folder: str, there: list[OnDrive], now: datetime
    ) -> None:
        receipts: dict[str, OnDrive] = {}
        for file in there:
            if is_receipt(file.name) and receipts.setdefault(file.name, file) is not file:
                await drive.delete(file.id)  # the answer to its upload was lost, and it went twice
        wanted = {sealer.receipt_name(file): file for file in await self.files.names()}
        part = self.settings.backups / "receipt.age"
        try:
            for name, file in wanted.items():
                if name in receipts:
                    if receipts[name].gone:
                        await drive.mark(receipts[name], None)
                    continue
                try:
                    source = self.files.path(file)
                    await asyncio.to_thread(sealer.seal_receipt, source, part)
                except FileNotFoundError:  # erased since; or lost, and then no copy brings it back
                    log.warning("a file is not on the disk, and is in no copy from now on")
                    continue
                await drive.upload(folder, part, name)
        finally:
            part.unlink(missing_ok=True)
        for name, file in receipts.items():
            if name in wanted:
                continue
            if file.gone is None:
                await drive.mark(file, f"{now:%Y-%m-%d}")
            elif file.gone < str(self._oldest(now)):  # a copy of that very day may still show it
                await drive.delete(file.id)

    async def _without_old(
        self, drive: Drive, files: list[OnDrive], now: datetime, *, spare: bool
    ) -> list[OnDrive]:
        """Deletes the records that were kept long enough. -> the other files. `spare`: not the
        newest, while it may be the only one."""
        made = {file.id: at.date() for file in files if (at := taken(file.name))}
        newest = max(made, key=lambda number: made[number], default=None) if spare else None
        old = {number for number, day in made.items() if day < self._oldest(now)} - {newest}
        for number in old:
            await drive.delete(number)
        return [file for file in files if file.id not in old]

    async def _empty(self, drive: Drive, folder: OnDrive, now: datetime) -> None:
        """The folder of an earlier key: its receipts go with the last of its records."""
        left = await self._without_old(drive, await drive.files(folder.id), now, spare=False)
        if not any(taken(file.name) for file in left):
            await drive.delete(folder.id)


class Nightly:
    """Makes a copy every night and tells the conversa when there is none."""

    def __init__(
        self,
        backup: Backup,
        conversa: Conversa,
        *,
        monotonic: Callable[[], float] = time.monotonic,
        sleep: Callable[[float], Awaitable[None]] = asyncio.sleep,
    ) -> None:
        self.backup, self.settings, self.store = backup, backup.settings, backup.store
        self._conversa, self._monotonic, self._sleep = conversa, monotonic, sleep
        self._working = False
        self._wakes_by = float("inf")
        self._ended = False

    async def run(self) -> None:
        try:
            while True:
                self.backup.moved()
                self._working = True
                try:
                    now = datetime.now(self.settings.tz)
                    delay = (await self.tick(now) - now).total_seconds()
                except Exception:
                    log.exception("the nightly backup stumbled; trying again in an hour")
                    delay = AGAIN.total_seconds()
                self._working = False
                delay = min(max(delay, 5.0), LONGEST_SLEEP)
                self._wakes_by = self._monotonic() + delay + LATE
                await self._sleep(delay)
        finally:
            self._ended = True

    async def stopped(self) -> bool:
        """For health.py. However long a copy takes, something of it moves every few minutes."""
        now = self._monotonic()
        if self._working:
            return self._ended or now - self.backup.moved_at > STOPPED_AFTER
        return self._ended or now > self._wakes_by

    async def tick(self, now: datetime) -> datetime:
        """Make the copy if one is due. -> when to look again."""
        if now < _begins(now):
            return _begins(now)
        tomorrow = _begins(now) + timedelta(days=1)
        night, store = f"{now:%Y-%m-%d}", self.store
        main = "drive" if self.backup.on_drive() else "backup"
        if await store.job_key("backup") == night and await store.job_key(main) == night:
            await self._works(night)
            return tomorrow
        await self._tell_of_missed(now)
        try:
            await self.backup.make(now, anew=False)
        except Busy:
            return now + timedelta(minutes=5)
        except DriveFailed as exc:
            log.warning("the backup did not get to Google Drive; trying again in an hour: %s", exc)
            await self._failed(night, exc.why)
            return now + AGAIN
        except Exception:
            log.exception("backup failed; trying again in an hour")
            await self._failed(night, "here")
            return now + AGAIN
        await self._works(night)
        return tomorrow

    async def _failed(self, night: str, why: str) -> None:
        """Once a night, however often it is tried."""
        if await self.store.job_key("backup failed") != night:
            await self._conversa.say(MSG_FAILED[why], notice=True)
            await self.store.set_job_key("backup failed", night)
        await self.store.set_job_key("backup broken", "yes")

    async def _works(self, night: str) -> None:
        if await self.store.job_key("backup broken") == "yes":
            await self._conversa.say(MSG_WORKS_AGAIN, notice=True)
            await self.store.set_job_key("backup broken", "no")

    async def _tell_of_missed(self, now: datetime) -> None:
        """The nights since the last one that had a copy, or that something was said about."""
        known = [
            date.fromisoformat(key)
            for name in ("backup", "drive", "backup failed", "backup missed")
            if (key := await self.store.job_key(name))
        ]
        if not known:
            return  # the first copy ever
        today = now.date()
        nights = [max(known) + timedelta(days=n) for n in range(1, (today - max(known)).days + 1)]
        if now < _begins(now) + NIGHT and nights:
            nights.pop()  # this one is not over
        if nights:
            await self._conversa.say(msg_no_copy(nights), notice=True)
            await self.store.set_job_key("backup missed", str(today))


def _begins(now: datetime) -> datetime:
    return now.replace(hour=BACKUP_HOUR, minute=0, second=0, microsecond=0)
