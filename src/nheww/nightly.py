"""The copy of every night: of the database next to it, and, once `nheww backup-setup` was done, of
the same database on Google Drive, closed with a key the server cannot open (copies.py).

It is taken at 03:00 (BACKUP_HOUR in config.py) on the household's clock, or at the first start
after that. What fails is tried again every hour, from where it was. The conversa is told once a
night that it failed, once that it works again, and of nights that had no copy at all.

**On Drive** there is one folder for each recovery key that was ever used, "nheww" and the key's
name, and in it the database of each night, kept NHEWW_BACKUP_KEEP_DAYS days. What is there is asked
of Drive every night and remembered nowhere, so a file somebody deleted goes again, and a database
that was restored has nothing wrong to say about it.

The pictures and documents do not go there. Earlier versions sent them, each as a file of its own:
those are deleted by the first copy that finds them.

It is a part of the program on its own, and not of the scheduler, because sending can take long: a
Google that is busy is waited for.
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

from .config import ASIDE, BACKUP_HOUR, Settings
from .conversa import Conversa
from .copies import Sealer, is_receipt, records_name, taken
from .db import backup_now
from .drive import Approval, Drive, DriveFailed, Google, OnDrive
from .engine import STOPPED_AFTER
from .store import Store

log = logging.getLogger(__name__)

AGAIN = timedelta(hours=1)
NIGHT = timedelta(hours=3)  # one that nobody even tried a copy in was a night without one
UNFINISHED = timedelta(days=1)  # without a change, after which nobody goes on with a restore
LATE = 60.0  # seconds after which it should have woken by now
LONGEST_SLEEP = 3600.0  # the clock of the household can change, and that of the server be put right

_NOT_THERE = "⚠️ O backup de hoje não foi para o Google Drive, porque "
_BY_HAND = " Quem cuida do servidor precisa "
_AGAIN = " Vou tentar de novo a cada hora e aviso quando der certo."
MSG_FAILED = {  # by the `why` of a DriveFailed; "here" is a copy that was not even made
    "withdrawn": f"{_NOT_THERE}o Google não aceita mais a minha autorização.{_BY_HAND}"
    "rodar <code>make backup-setup</code> e autorizar de novo.",
    "client": f"{_NOT_THERE}o Google não reconhece os meus dados de acesso.{_BY_HAND}"
    "conferir <code>NHEWW_GOOGLE_CLIENT_ID</code> e <code>NHEWW_GOOGLE_CLIENT_SECRET</code> no "
    "<code>.env.prod</code> e rodar <code>make deploy</code>.",
    "off": f"{_NOT_THERE}a Google Drive API está desligada.{_BY_HAND}"
    "ativar essa API no projeto do Google.",
    "full": f"{_NOT_THERE}o Drive está cheio.{_BY_HAND}liberar espaço lá.{_AGAIN}",
    "busy": f"{_NOT_THERE}o Google não está respondendo direito.{_AGAIN}",
    "unreachable": f"{_NOT_THERE}não consegui me conectar ao Google.{_AGAIN}",
    "refused": f"{_NOT_THERE}o Google não aceitou o envio.{_AGAIN}",
    "here": f"⚠️ Não consegui fazer o backup de hoje. O disco do servidor pode estar cheio.{_AGAIN}",
}
MSG_WORKS_AGAIN = "✅ O backup voltou a funcionar, e o de hoje já está salvo."


def msg_no_copy(nights: list[date]) -> str:
    if len(nights) == 1:
        without = f"Fiquei sem fazer backup na madrugada de {nights[0]:%d/%m}"
    else:
        without = f"Fiquei {len(nights)} noites sem fazer backup, de {nights[0]:%d/%m} a {nights[-1]:%d/%m}"
    return f"⚠️ {without}, porque estava desligado. Vou fazer um agora."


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
        open_drive: Callable[[], Drive] | None = None,
    ) -> None:
        self.settings, self.store = settings, store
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
                self._drop_unfinished(now)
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

    def _drop_unfinished(self, now: datetime) -> None:
        """What a restore got ready and nobody put in place, and copies that arrived for one that was not made.
        They have files that would stay after their 6 months. One that is under way changes something in its
        folder all the time, and `swap` waits for `alone`."""
        for folder in (self.settings.restoring, self.settings.incoming):
            if not folder.is_dir():
                continue
            changed = max(path.stat().st_mtime for path in (folder, *folder.iterdir()))
            if now.timestamp() - changed <= UNFINISHED.total_seconds():
                continue
            if folder == self.settings.restoring:
                self._drop_strays()  # before it, so that a stop here leaves it for the next night
            shutil.rmtree(folder, ignore_errors=True)

    def _drop_strays(self) -> None:
        """Files the database does not know, which a swap that was stopped can leave: `tidy` never finds them.
        Every other one is in the database before it has its name (files.py)."""
        there = list(self.settings.files.glob("*")) if self.settings.files.is_dir() else []
        known = {
            row["file"].partition(".")[0] for row in self.store.db.rows("SELECT file FROM files")
        }
        for path in there:
            stem, _, ending = path.name.partition(".")  # a small picture goes with its large one
            if ending != "part" and stem not in known:
                path.unlink(missing_ok=True)

    def _oldest(self, now: datetime) -> date:
        """The first day whose copies are kept."""
        return (now - timedelta(days=self.settings.backup_keep_days - 1)).date()

    # --- on Google Drive -------------------------------------------------------------------------

    async def _send(self, drive: Drive, sealer: Sealer, closed: Path, now: datetime) -> None:
        """What has to go is deleted first: a Drive that is full may have room again after it."""
        folders = await drive.folders()
        mine = next((f.id for f in folders if f.name == folder_of(sealer)), None)
        if mine is None:
            mine = await drive.new_folder(folder_of(sealer))
        for folder in folders:
            # The folder of an earlier key stays when it is empty: deleting it would delete what
            # somebody else put in it too, which nheww does not see.
            if folder.id != mine and folder.name.startswith("nheww "):
                await self._tidy(drive, await drive.files(folder.id), now, spare=False)
        there = await self._tidy(drive, await drive.files(mine), now, spare=True)
        if closed.name not in {file.name for file in there}:
            await drive.upload(mine, closed, closed.name)
        await self._tidy(drive, there, now, spare=False)

    async def _tidy(
        self, drive: Drive, files: list[OnDrive], now: datetime, *, spare: bool
    ) -> list[OnDrive]:
        """Deletes the copies of the database that were kept long enough, and the pictures and
        documents an earlier version sent. -> the other files. `spare`: not the newest copy, while
        it may be the only one."""
        made = {file.id: at.date() for file in files if (at := taken(file.name))}
        newest = max(made, key=lambda number: made[number], default=None) if spare else None
        old = {number for number, day in made.items() if day < self._oldest(now)} - {newest}
        old |= {file.id for file in files if is_receipt(file.name)}
        for number in old:
            await drive.delete(number)
        return [file for file in files if file.id not in old]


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
