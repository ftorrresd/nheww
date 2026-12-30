"""The files people sent: the one place that takes them in, keeps, lists, gives and erases them.

They are kept in one folder next to the database. A file's name is made of its content (SHA-256),
never of what anybody called it, so the same bytes are one file however often they are sent.
Next to a picture is a small one, for the conversa; it can be missing.

A file from outside is hostile until proven otherwise. What it is, is decided by its content
(formats.py). A picture is drawn again (apart.py), so what is kept is our own JPEG of its points, without
what else the file had in it. A document is kept as it came, and given only as a file to be saved. One that
is refused leaves nothing: it never had more than its `.part`.

Every file has its row in the table `files`, from before it has its name on the disk until after
it is gone. So a stop at any moment leaves at most a `.part`, which goes at the next start, or a
file that nobody has. `tidy` finds those in the database and erases them, a day after they arrived:
until then the device may still send the message.

A picture or a document is here for 6 months from the day it was last sent (keeping.py). Then nobody
can open it any more, and it is one of those that nobody has.

An audio is here only until it was listened to: its message has its words then, and it goes at once.
"""

from __future__ import annotations

import asyncio
import base64
import logging
import os
import sqlite3
import uuid
from collections.abc import AsyncIterable
from contextlib import closing
from dataclasses import dataclass, replace
from datetime import datetime, timedelta
from hashlib import sha256
from pathlib import Path
from typing import Protocol

from . import audio, formats, keeping
from .apart import apart
from .config import ASIDE
from .db import SERIES
from .formats import LARGEST_FILE, REFUSED, TOO_LARGE, NotOpened, refusal
from .store import Store

log = logging.getLogger(__name__)

UNSENT = timedelta(days=1)  # how long a file waits for the message it came for


class Files(Protocol):
    """What the engine needs of them."""

    async def read(self, file: str) -> bytes:
        """The bytes of a file, by the name its attachment has. Raises when it is not there."""
        ...

    async def pieces(self, file: str) -> list[bytes]:
        """A picture as the model reads it: in one piece, or in several from top to bottom."""
        ...

    async def page(self, file: str, number: int) -> list[bytes] | None:
        """A page of a PDF (from 1) drawn as the model reads it, like `pieces`. None: it is empty."""
        ...

    async def tidy(self) -> object:
        """Erase what nobody has any more."""
        ...


class Refused(Exception):
    """A file that is not taken in. The message is for the person (pt-BR). `why`: the reason, one of
    formats.REFUSED or as in NotOpened, if it is one of those."""

    def __init__(self, status: int, message: str, why: str | None = None) -> None:
        super().__init__(message)
        self.status = status  # of HTTP
        self.why = why


@dataclass(frozen=True)
class Kept:
    file: str
    kind: str  # an AttachmentKind
    size: int
    format: str | None = None  # of a document: one of formats.FORMATS
    width: int | None = None  # of a picture
    height: int | None = None
    seconds: int | None = None  # of an audio
    original: str | None = (
        None  # the SHA-256 of what arrived, as a device tells it of what it reduced
    )


TOO_LONG = f"O áudio passa de {audio.LONGEST // 60} minutos, que é o máximo. Grave um mais curto."


async def page_of(data: bytes | Path, number: int) -> list[bytes] | None:
    pieces = (await apart("pdf_page", data, number))["pieces"]
    return None if pieces is None else [base64.b64decode(piece) for piece in pieces]


class KeptFiles:
    def __init__(self, folder: Path, store: Store) -> None:
        self.folder = folder
        self._store = store
        self._changing = asyncio.Lock()  # a file is not erased while the same one arrives
        self._tidied: datetime | None = None
        # The files that only requests which may still come to nothing brought, and how many of those (`release`).
        self._unsure: dict[str, int] = {}

    async def start(self) -> None:
        """Before anything arrives: what the last stop left in the middle goes."""
        self.folder.mkdir(parents=True, exist_ok=True)
        for part in self.folder.glob("*.part"):
            part.unlink()
        await self.tidy()

    # --- taking one in ---------------------------------------------------------------------------

    async def receive(
        self, content: AsyncIterable[bytes], *, chosen: bool = False, unsure: bool = False
    ) -> Kept:
        """Take in one file, as it arrives. `chosen`: from what the person has on the device, so an audio is
        not one they spoke here. `unsure`: the same request brings the message and may still be refused, so the
        caller says with `release` when it is over. Raises Refused."""
        if self._tidied is None or self._store.db.clock() - self._tidied >= UNSENT:
            await self.tidy()
        part = self.folder / f"{uuid.uuid4().hex}.part"
        try:
            found, size, digest = await self._write_down(content, part, chosen)
            try:
                if found == "image":
                    return replace(await self._keep_picture(part, unsure), original=digest)
                if found == "voice":
                    kept = Kept(f"{digest}.wav", found, size, seconds=_seconds(part, size))
                else:
                    format = (await apart("document", part))["format"]
                    ending = formats.FORMATS[format].ending
                    kept = Kept(f"{digest}.{ending}", "document", size, format)
            except NotOpened as exc:
                status = 415 if exc.why in REFUSED else 422
                raise Refused(status, refusal(exc.why, exc.format or found), exc.why) from exc
            await self._keep(kept, {kept.file: part}, unsure)
            return replace(kept, original=digest)
        finally:
            part.unlink(missing_ok=True)

    async def _write_down(
        self, content: AsyncIterable[bytes], part: Path, chosen: bool
    ) -> tuple[str | None, int, str]:
        """-> what it is by how it begins (formats.begins), its size and its hash. It is on the disk, and never
        whole in memory. What is going to be refused is not waited for."""

        def begins() -> str | None:
            found = formats.begins(head)
            if found == "voice" and chosen:
                found = "audio"
            if found in REFUSED:
                raise Refused(415, refusal(found), found)
            return found

        head, size, digest = b"", 0, sha256()
        with part.open("wb") as out:
            async for piece in content:
                size += len(piece)
                if size > LARGEST_FILE:
                    raise Refused(413, TOO_LARGE)
                if len(head) < formats.HEAD:
                    head += piece[: formats.HEAD]
                    if len(head) >= formats.HEAD:
                        begins()
                if size > audio.LARGEST and begins() == "voice":
                    raise Refused(413, TOO_LONG)
                digest.update(piece)
                out.write(piece)
        return begins(), size, digest.hexdigest()

    async def _keep_picture(self, sent: Path, unsure: bool) -> Kept:
        made = await apart("picture", sent)
        large, small = base64.b64decode(made["kept"]), base64.b64decode(made["small"])
        name = sha256(large).hexdigest()
        kept = Kept(f"{name}.jpg", "image", len(large), width=made["width"], height=made["height"])
        parts = {
            file: self.folder / f"{uuid.uuid4().hex}.part"
            for file in (f"{name}.small.jpg", kept.file)
        }
        try:
            for part, data in zip(parts.values(), (small, large), strict=True):
                await asyncio.to_thread(part.write_bytes, data)
            await self._keep(kept, parts, unsure)
        finally:
            for part in parts.values():
                part.unlink(missing_ok=True)
        return kept

    async def _keep(self, kept: Kept, parts: dict[str, Path], unsure: bool) -> None:
        """Give complete files their names. They are on the disk for good when this returns."""

        def name_them() -> None:
            for name, part in parts.items():
                with part.open("rb") as written:
                    os.fsync(written.fileno())
                part.replace(self.folder / name)
            folder = os.open(self.folder, os.O_RDONLY)
            try:
                os.fsync(folder)
            finally:
                os.close(folder)

        counted = False
        try:
            async with self._changing:
                if not unsure:
                    self._unsure.pop(kept.file, None)  # it is here for this one now
                elif kept.file in self._unsure or await self._store.file(kept.file) is None:
                    self._unsure[kept.file] = self._unsure.get(kept.file, 0) + 1
                    counted = True
                await self._store.keep_file(
                    kept.file,
                    kept.kind,
                    kept.size,
                    kept.format,
                    kept.width,
                    kept.height,
                    kept.seconds,
                )
                naming = asyncio.ensure_future(asyncio.to_thread(name_them))
                try:
                    await asyncio.shield(naming)
                except asyncio.CancelledError:
                    await asyncio.wait(
                        [naming]
                    )  # a thread does not stop, and would name them later
                    raise
        except BaseException:
            if counted:  # nobody else knows of it
                await self.release(kept.file)
            raise

    async def release(self, file: str) -> None:
        """The request that brought a file as `unsure` is over. If it brought it here, no message has it and
        nobody else sent it meanwhile, it goes at once, and not after the day that others have."""
        async with self._changing:
            if file not in self._unsure:
                return
            self._unsure[file] -= 1
            if self._unsure[file]:
                return
            del self._unsure[file]
            if file in await self._store.unwanted_files():
                await self._remove(file)

    # --- giving them -----------------------------------------------------------------------------

    def path(self, file: str, *, small: bool = False) -> Path:
        """Where a file is. Raises FileNotFoundError for what is no name of one, or not there."""
        if not formats.FILE_NAME.fullmatch(file):
            raise FileNotFoundError(file)
        path = self.folder / file
        if small and (smaller := path.with_suffix(".small.jpg")).is_file():
            return smaller
        if not path.is_file():
            raise FileNotFoundError(file)
        return path

    async def read(self, file: str) -> bytes:
        return await asyncio.to_thread(self.path(file).read_bytes)

    async def pieces(self, file: str) -> list[bytes]:
        found = await apart("pieces", self.path(file))
        return [base64.b64decode(piece) for piece in found["pieces"]]

    async def page(self, file: str, number: int) -> list[bytes] | None:
        return await page_of(self.path(file), number)

    # --- all of them -----------------------------------------------------------------------------

    async def names(self) -> list[str]:
        """Every file but the audios: what `make backup-pull` brings, with `path` for where each is.
        The small pictures are not among them: without one, the picture itself is shown."""
        return await self._store.files()

    async def tidy(self, now: datetime | None = None) -> datetime | None:
        """Erase for good the files nobody has any more: those whose 6 months are over, the receipts
        that were erased with their lançamento (exclusion.py), and what was sent for a message that
        never came. One that
        arrived in the last day stays, because its message may be on the way; an audio that was
        listened to had its message, and does not. -> when the next
        one is due.

        The database says which they are, so a stop in the middle, or a file that would not go,
        only leaves it for the next time: at the start, with the next erased lançamento, or when
        a file arrives on another day."""
        now = now or self._store.db.clock()
        self._tidied = now
        self._store.expire_files(now.astimezone(self._store.tz).date())
        for file, arrived in (await self._store.unwanted_files()).items():
            if arrived + UNSENT < now:
                await self._erase(file, now)
        left = (await self._store.unwanted_files()).values()
        looks = [arrived + UNSENT for arrived in left]
        looks.append(keeping.next_look(self._store.sent_files(), now, self._store.tz))
        looks.append(await asyncio.to_thread(self._tidy_asides, now))
        return min((look for look in looks if look is not None), default=None)

    def _tidy_asides(self, now: datetime) -> datetime | None:
        """What a restore put aside has a database of its own, which says when its files were sent.
        They have their 6 months and no more, though the rest of it stays longer. One that cannot be
        read, or that is from before the schema began anew, is left as it is: it goes as a whole
        within weeks (nightly.py)."""
        looks, tz = [], self._store.tz
        for aside in self.folder.parent.glob(f"{ASIDE}*"):
            database = aside / self._store.db.path.name
            wal = database.with_name(f"{database.name}-wal")
            if not database.is_file() or (wal.exists() and wal.stat().st_size):
                continue  # what was not in the file yet might say that one was sent again
            try:
                with closing(
                    sqlite3.connect(f"{database.absolute().as_uri()}?mode=ro&immutable=1", uri=True)
                ) as conn:
                    conn.row_factory = sqlite3.Row
                    if conn.execute("PRAGMA application_id").fetchone()[0] != SERIES:
                        continue
                    sent = keeping.sent_files(conn.execute(keeping.SENT), tz)
            except sqlite3.Error:
                continue
            left = []
            for one in sent:
                path = aside / "files" / one.file
                if not formats.FILE_NAME.fullmatch(one.file) or not path.is_file():
                    continue
                if not one.over(now.astimezone(tz).date()):
                    left.append(one)
                else:  # also one that nheww had yet to read: nothing ever will there
                    path.with_suffix(".small.jpg").unlink(missing_ok=True)
                    path.unlink(missing_ok=True)
            looks.append(keeping.next_look(left, now, tz))
        return min((look for look in looks if look is not None), default=None)

    async def _erase(self, file: str, now: datetime) -> None:
        async with self._changing:
            # It may have been sent, or have arrived again, since it was found.
            arrived = (await self._store.unwanted_files()).get(file)
            if arrived is None or arrived + UNSENT >= now or not formats.FILE_NAME.fullmatch(file):
                return
            await self._remove(file)

    async def _remove(self, file: str) -> None:
        path = self.folder / file
        path.with_suffix(".small.jpg").unlink(missing_ok=True)
        path.unlink(missing_ok=True)
        await self._store.forget_file(file)


def _seconds(part: Path, size: int) -> int:
    with part.open("rb") as written:
        found = audio.seconds(written.read(audio.HEADER), size)
    if found is None:
        raise NotOpened("broken")
    return found
