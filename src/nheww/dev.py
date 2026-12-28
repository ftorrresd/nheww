"""Dev mode: nheww on a developer's own computer, at http://localhost, with nothing around it.

It is asked for with a command of its own, `nheww dev`, and with nothing else: no setting turns it
on, so no settings file can carry it to a server. What makes it unfit for one (a cookie that goes
over plain HTTP, logins that everybody knows) comes only with that command, which listens on this
computer alone. The settings may be the server's own file: its address and its proxy are not used.

Its database is one fixed file, whatever the settings say, and no copy of it is ever made.
"""

from __future__ import annotations

import asyncio
import shutil
from pathlib import Path

from .config import Settings
from .db import Database
from .identity import Identity

DATABASE = Path("data/dev/nheww-dev.db")
FILES = DATABASE.parent / "files"  # Settings.files
PEOPLE = ("Ana", "Bruno")
PASSWORD = "casa de teste"  # noqa: S105 - it is no secret: these people do not exist
LOCALHOST = ("127.0.0.1", "localhost")


class NotForDev(RuntimeError):
    """Dev mode does not start with these settings, or on what is in the place of its database."""


def dev_settings(settings: Settings) -> Settings:
    """The settings of dev mode, from those of `.env`. Raises NotForDev."""
    if settings.host not in LOCALHOST:  # as in the production image, where this has no place
        raise NotForDev(
            "NHEWW_HOST is set, and dev mode is only for http://localhost on this computer."
            " Take it out of the settings (.env, the environment)."
        )
    _own_files()
    return settings.model_copy(
        update={"database": DATABASE, "backup": False, "address": "", "trusted_proxies": ""}
    )


def _own_files() -> list[Path]:
    """The database, what SQLite keeps next to it and the folder of the files people sent, those
    that exist. Raises NotForDev when one is a link: it could lead to another database."""
    beside = [DATABASE.with_name(DATABASE.name + end) for end in ("", "-wal", "-shm")]
    for path in (DATABASE.parent, FILES, *beside):
        if path.is_symlink():
            raise NotForDev(f"{path} is a link, and dev mode uses only a database of its own.")
    return [path for path in beside if path.is_file()] + ([FILES] if FILES.is_dir() else [])


async def let_in(identity: Identity) -> None:
    """The invented people, each with a login that works with PASSWORD, as the terminal and the
    login page say. Whoever has it already stays logged in."""
    for name in PEOPLE:
        if not await identity.is_password(name, PASSWORD):
            await identity.set_login(name, PASSWORD)


def clear() -> None:
    """Delete the dev database, after saying what goes and asking. Raises NotForDev, and InUse
    while nheww runs on it."""
    if not _own_files():
        print(f"There is no dev database ({DATABASE}): nothing to delete.")
        return
    db = Database(DATABASE)
    db.claim()
    try:
        files = _own_files()
        print("This deletes the dev database, with everything written in dev mode:")
        for path in files:
            print(f"  {path.resolve()}")
        try:
            answer = input("Delete it? [y/N] ")
        except EOFError:
            answer = ""
        if answer.strip().lower() not in ("y", "yes"):
            print("Nothing was deleted.")
            return
        for path in files:
            if path == FILES:
                shutil.rmtree(path)
            else:
                path.unlink()
        print("Deleted. The next start of dev mode makes a new one.")
    finally:
        asyncio.run(db.close())


def welcome(settings: Settings, port: int) -> str:
    """What whoever starts dev mode has to know."""
    lines = [
        f"nheww is running in dev mode: http://localhost:{port}",
        f"  Log in as {' or '.join(PEOPLE)}. The password of both: {PASSWORD}",
        f"  Database: {DATABASE}, without backups. `make dev-clear` deletes it.",
    ]
    if not settings.deepseek_api_key:
        lines.append("  nheww is unavailable: DEEPSEEK_API_KEY is not set (.env). The app works.")
    return "\n".join([*lines, "  Ctrl+C stops it."])
