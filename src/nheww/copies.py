"""What a copy of the casa's data is, how it is made and how it is opened. Where copies go is not
known here: Google Drive (drive.py) is one place.

A copy of the records is the whole database, compressed with gzip and closed with age
(https://age-encryption.org): `nheww-2026-12-02_0300.db.gz.age`, by the household's clock. Each
picture or document ("receipt" in the names here) is a file of its own, closed with age: it never
changes, so it has to travel only once. They go to the owner's computer, and not to Google Drive.
Nothing in this is nheww's own, so `age -d` and `gunzip` open a copy without it (docs/SERVER.md).

There are two halves of a key. The server has the public one, which only closes. The other one, the
recovery key, opens, and belongs to a person: nheww shows it once and does not keep it.

Everything here goes from file to file, a piece at a time, and blocks: call it in a thread.
"""

from __future__ import annotations

import gzip
import hmac
import os
import re
import shutil
import zlib
from collections.abc import Callable
from datetime import datetime
from hashlib import sha256
from pathlib import Path

import pyrage
from pyrage import x25519

_PREFIX = "AGE-SECRET-KEY-1"
_RECORDS = re.compile(r"nheww-(\d{4}-\d{2}-\d{2}_\d{4})[^/]*\.db\.gz\.age")
_RECEIPT = re.compile(r"receipt-[0-9a-f]{64}\.[a-z0-9]{1,5}\.age")


class NotAKey(ValueError):
    """What was typed is no recovery key."""


class CannotOpen(Exception):
    """A copy that this key does not open (`other_key`), or that is damaged."""

    def __init__(self, message: str, *, other_key: bool = False) -> None:
        super().__init__(message)
        self.other_key = other_key


def records_name(now: datetime) -> str:
    return f"nheww-{now:%Y-%m-%d_%H%M}.db.gz.age"


def taken(name: str) -> datetime | None:
    """When a copy of the records was made, by the household's clock; None for any other file."""
    found = _RECORDS.fullmatch(name)
    try:
        return datetime.strptime(found[1], "%Y-%m-%d_%H%M") if found else None
    except ValueError:
        return None


def is_receipt(name: str) -> bool:
    return bool(_RECEIPT.fullmatch(name))


class Sealer:
    """Makes copies, with the public half of the key."""

    def __init__(self, public: str) -> None:
        try:
            self._recipient = x25519.Recipient.from_str(public)
        except pyrage.RecipientError as exc:
            raise NotAKey("This is not the public half of a recovery key.") from exc
        self.public = public
        # Tells one key from another, to people and on Drive. The public half cannot be found
        # from it, nor from a copy.
        self.name = sha256(public.encode()).hexdigest()[:8]

    @classmethod
    def load(cls, path: Path) -> Sealer | None:
        """The one kept in a file, if any was."""
        try:
            return cls(path.read_text(encoding="ascii").strip())
        except FileNotFoundError:
            return None

    def save(self, path: Path) -> None:
        write_private(path, self.public + "\n")

    def receipt_name(self, file: str) -> str:
        """What the copy of a file is called: always the same, so it is known without opening
        it. The file's own name is the hash of its content, which would tell anyone who has the
        same file that the casa has it. This one can be worked out only with the key."""
        kind = file.rpartition(".")[2]
        return f"receipt-{hmac.new(self.public.encode(), file.encode(), sha256).hexdigest()}.{kind}.age"

    def seal_records(self, database: Path, target: Path) -> None:
        """`database` is a copy nobody writes to, not the one nheww works on."""
        packed = target.with_name(f".{target.name}.gz")

        def pack_and_seal(part: Path) -> None:
            with database.open("rb") as source, gzip.open(packed, "wb", 6) as out:
                shutil.copyfileobj(source, out, 1024 * 1024)
            self._seal(packed, part)

        try:
            _whole(target, pack_and_seal)
        finally:
            packed.unlink(missing_ok=True)

    def seal_receipt(self, file: Path, target: Path) -> None:
        _whole(target, lambda part: self._seal(file, part))

    def _seal(self, plain: Path, target: Path) -> None:
        with plain.open("rb") as source, target.open("wb") as out:
            pyrage.encrypt_io(source, out, [self._recipient])


class RecoveryKey(Sealer):
    """Opens copies. It also has the other half, so it can do all that a Sealer can."""

    def __init__(self, identity: x25519.Identity) -> None:
        super().__init__(str(identity.to_public()))
        self._identity = identity

    @classmethod
    def new(cls) -> RecoveryKey:
        return cls(x25519.Identity.generate())

    @classmethod
    def read(cls, typed: str) -> RecoveryKey:
        """As it was shown, or as somebody typed it from paper. A mistake in it is noticed: the
        key has a checksum. Raises NotAKey."""
        letters = re.sub(r"[^A-Z0-9]", "", typed.upper())
        letters = letters.removeprefix(re.sub(r"[^A-Z0-9]", "", _PREFIX))
        try:
            return cls(x25519.Identity.from_str(_PREFIX + letters))
        except pyrage.IdentityError as exc:
            raise NotAKey("This is not a recovery key, or a letter of it is wrong.") from exc

    @property
    def text(self) -> str:
        """The whole key, on one line, as age itself writes it."""
        return str(self._identity)

    @property
    def groups(self) -> list[str]:
        """The same without its beginning, which all keys share, in fours: for paper."""
        letters = self.text.removeprefix(_PREFIX)
        return [letters[at : at + 4] for at in range(0, len(letters), 4)]

    def open_records(self, copy: Path, target: Path) -> None:
        """Raises CannotOpen, and then there is no `target`. What is in the database is not
        looked at."""
        packed = target.with_name(f".{target.name}.gz")

        def open_and_unpack(part: Path) -> None:
            self._open(copy, packed)
            try:
                with gzip.open(packed, "rb") as source, part.open("wb") as out:
                    shutil.copyfileobj(source, out, 1024 * 1024)
            except (EOFError, gzip.BadGzipFile, zlib.error) as exc:
                raise CannotOpen("The copy is damaged.") from exc

        try:
            _whole(target, open_and_unpack)
        finally:
            packed.unlink(missing_ok=True)

    def open_receipt(self, copy: Path, target: Path, file: str) -> None:
        """`file` is its name on the server, which its content has to match."""

        def open_and_check(part: Path) -> None:
            self._open(copy, part)
            if not matches(part, file):
                raise CannotOpen("The copy is of another file.")

        _whole(target, open_and_check)

    def _open(self, copy: Path, target: Path) -> None:
        with copy.open("rb") as source, target.open("wb") as out:
            try:
                pyrage.decrypt_io(source, out, [self._identity])
            except pyrage.DecryptError as exc:
                if "no matching keys" in str(exc).lower():
                    raise CannotOpen("Another key opens this copy.", other_key=True) from exc
                raise CannotOpen("The copy is damaged.") from exc
            except OSError as exc:
                if exc.errno is not None:  # of the disk, not of the copy
                    raise
                raise CannotOpen("The copy is damaged.") from exc


def matches(path: Path, file: str) -> bool:
    """Is this the content that a file's name was made of (files.py)?"""
    with path.open("rb") as content:
        digest = sha256()
        while piece := content.read(1024 * 1024):
            digest.update(piece)
    return digest.hexdigest() == file.partition(".")[0]


def write_private(path: Path, text: str) -> None:
    """A small file that only nheww's own user can read, whole or not at all."""
    path.parent.mkdir(parents=True, exist_ok=True)

    def write(part: Path) -> None:
        with os.fdopen(os.open(part, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), "w") as out:
            out.write(text)

    _whole(path, write)


def _whole(target: Path, write: Callable[[Path], None]) -> None:
    """A file appears under its name only when all of it is there, and on the disk."""
    part = target.with_name(f".{target.name}.part")
    part.unlink(missing_ok=True)
    try:
        write(part)
        with part.open("rb") as written:
            os.fsync(written.fileno())
        part.replace(target)
    finally:
        part.unlink(missing_ok=True)
