"""Command line: `nheww run` (the program), `nheww init` (create or upgrade the database),
`nheww backup` (copy it now)."""

from __future__ import annotations

import argparse
import asyncio
import logging
import signal
import sys
from contextlib import suppress
from datetime import datetime
from pathlib import Path

from pydantic import ValidationError

from .config import Settings
from .db import Database, InUse, MigrationFailed, SchemaMismatch, backup_now
from .store import Store

log = logging.getLogger("nheww")

HEARTBEAT = Path("/tmp/nheww.alive")  # noqa: S108 - read by the container healthcheck
STOP_GRACE = 15.0  # seconds that work in progress has to finish; compose kills after 20


def _require(settings: Settings, *fields: str) -> None:
    """Exit naming the environment variables that are still empty."""
    missing = [
        str(Settings.model_fields[name].alias) for name in fields if not getattr(settings, name)
    ]
    if missing:
        sys.exit(f"Missing configuration: {', '.join(missing)}. See .env.example.")


async def _heartbeat() -> None:
    while True:
        HEARTBEAT.touch()
        await asyncio.sleep(30)


async def _stop(tasks: list[asyncio.Task]) -> None:
    for task in tasks:
        task.cancel()
        with suppress(asyncio.CancelledError):
            await task


async def _init(settings: Settings) -> None:
    db, applied = await _database(settings)
    await db.close()
    print(f"database ready: ran {', '.join(applied)}" if applied else "database already up to date")


async def _backup(settings: Settings) -> None:
    """Copy the database as it is: a copy never needs an upgrade first, and nheww may be running."""
    if not settings.database.exists():
        sys.exit(f"There is no database at {settings.database}.")
    db = Database(settings.database, settings.timezone)
    now = datetime.now(settings.tz)
    print(await backup_now(db, settings.backups, settings.backup_keep_days, now))


async def _database(settings: Settings) -> tuple[Database, list[str]]:
    """The database, connected and at the schema of this version, with the names of the
    migrations that ran now. This process becomes the one nheww on it (another one running
    makes it exit): nobody else is using a database while it is upgraded."""
    db = Database(settings.database, settings.timezone)
    try:
        db.claim()
        await db.connect()
        return db, await db.initialize(copies=settings.backups)
    except BaseException:
        await db.close()
        raise


async def _run(settings: Settings) -> None:
    """Work until the process is told to stop (SIGTERM, or Ctrl+C)."""
    from .conversa import StoredConversa
    from .engine import Engine
    from .files import NoFiles
    from .llm import DeepSeek
    from .scheduler import Scheduler

    _require(settings, "deepseek_api_key")
    stop = asyncio.Event()
    for number in (signal.SIGTERM, signal.SIGINT):
        asyncio.get_running_loop().add_signal_handler(number, stop.set)
    db, _ = await _database(settings)
    store, llm = Store(db), DeepSeek(settings)
    engine = Engine(settings, store, llm, StoredConversa(store), NoFiles())
    background = [
        asyncio.create_task(_heartbeat()),
        asyncio.create_task(Scheduler(settings, store, engine).run()),
    ]
    queue = asyncio.create_task(engine.start())  # whatever was still queued at the last stop
    log.info("nheww is running")
    try:
        await stop.wait()
        log.info("stopping")
        await asyncio.wait({queue}, timeout=STOP_GRACE)
    finally:
        await _stop([*background, queue])
        await llm.close()
        await db.close()


def main() -> None:
    parser = argparse.ArgumentParser(
        prog="nheww", description="nheww: a household finance assistant"
    )
    commands = parser.add_subparsers(dest="command")
    commands.add_parser("run", help="run nheww (default)")
    commands.add_parser("init", help="create the database, or upgrade it, and exit")
    commands.add_parser("backup", help="copy the database into the backup folder now and exit")
    args = parser.parse_args()

    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s %(levelname)s %(name)s: %(message)s",
        stream=sys.stderr,
    )
    for noisy in ("httpx", "httpx2"):  # one line per HTTP call
        logging.getLogger(noisy).setLevel(logging.WARNING)
    try:
        settings = Settings()
    except ValidationError as exc:
        fields = ", ".join(str(e["loc"][0]) for e in exc.errors())
        sys.exit(f"Invalid or missing configuration: {fields}. See .env.example.")

    try:
        if args.command == "init":
            asyncio.run(_init(settings))
        elif args.command == "backup":
            asyncio.run(_backup(settings))
        else:
            asyncio.run(_run(settings))
    except (SchemaMismatch, MigrationFailed, InUse) as exc:
        # Nothing was changed. The operator decides what happens to the database.
        sys.exit(f"Cannot start: {exc}")


if __name__ == "__main__":
    main()
