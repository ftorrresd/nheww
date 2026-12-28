"""Command line: `nheww run` (the Telegram bot), `nheww console` (terminal chat), `nheww init`
(create or upgrade the database), `nheww backup` (copy it now)."""

from __future__ import annotations

import argparse
import asyncio
import logging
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


def _require(settings: Settings, *fields: str) -> None:
    """Exit naming the environment variables that are still empty, or an unusable access key."""
    missing = [
        str(Settings.model_fields[name].alias) for name in fields if not getattr(settings, name)
    ]
    if missing:
        sys.exit(f"Missing configuration: {', '.join(missing)}. See .env.example.")
    if settings.access_key_problem:
        # Without a key nobody could log in, and nothing could ever be deleted.
        sys.exit(f"Invalid configuration: {settings.access_key_problem}. See .env.example.")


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
    """Copy the database as it is: a copy never needs an upgrade first, and a bot may be running."""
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
    from .engine import Engine
    from .llm import DeepSeek
    from .scheduler import Scheduler
    from .telegram import TelegramAdapter, TelegramTransport, make_bot

    _require(settings, "telegram_bot_token", "deepseek_api_key")
    db, _ = await _database(settings)
    store, llm = Store(db), DeepSeek(settings)
    bot = make_bot(settings.telegram_bot_token, settings.telegram_api_url)
    engine = Engine(settings, store, llm, TelegramTransport(bot))
    background = [
        asyncio.create_task(_heartbeat()),
        asyncio.create_task(Scheduler(settings, store, engine).run()),
        asyncio.create_task(engine.start()),  # whatever was still queued when the bot stopped
    ]
    try:
        await TelegramAdapter(bot, engine).run()
    finally:
        await _stop(background)
        await llm.close()
        await bot.session.close()
        await db.close()


async def _console(settings: Settings, people: int, out_dir: Path) -> None:
    from .console import ConsoleTransport, run_console
    from .engine import Engine
    from .llm import DeepSeek
    from .scheduler import Scheduler

    _require(settings, "deepseek_api_key")
    db, _ = await _database(settings)
    store, llm, transport = Store(db), DeepSeek(settings), ConsoleTransport(out_dir)
    engine = Engine(settings, store, llm, transport)
    background = [asyncio.create_task(Scheduler(settings, store, engine).run())]
    try:
        await engine.start()
        await run_console(engine, transport, people)
    finally:
        await _stop(background)
        await llm.close()
        await db.close()


def main() -> None:
    parser = argparse.ArgumentParser(
        prog="nheww", description="nheww: a household finance assistant on Telegram"
    )
    commands = parser.add_subparsers(dest="command")
    commands.add_parser("run", help="run the Telegram bot (default)")
    commands.add_parser("init", help="create the database, or upgrade it, and exit")
    commands.add_parser("backup", help="copy the database into the backup folder now and exit")
    console = commands.add_parser("console", help="chat with nheww in the terminal (local testing)")
    console.add_argument("--people", type=int, default=2, help="how many pretend people can talk")
    console.add_argument("--out", default="out", help="folder where charts are saved")
    args = parser.parse_args()

    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s %(levelname)s %(name)s: %(message)s",
        stream=sys.stderr,
    )
    for noisy in ("httpx", "httpx2", "aiogram.event", "matplotlib"):  # one line per HTTP call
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
        elif args.command == "console":
            logging.getLogger().setLevel(logging.WARNING)  # keep the terminal chat readable
            asyncio.run(_console(settings, max(1, args.people), Path(args.out)))
        else:
            asyncio.run(_run(settings))
    except (SchemaMismatch, MigrationFailed, InUse) as exc:
        # Nothing was changed. The operator decides what happens to the database.
        sys.exit(f"Cannot start: {exc}")


if __name__ == "__main__":
    main()
