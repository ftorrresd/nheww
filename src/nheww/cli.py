"""Command line: `nheww run` (the Telegram bot), `nheww console` (terminal chat), `nheww migrate`."""

from __future__ import annotations

import argparse
import asyncio
import logging
import sys
from contextlib import suppress
from pathlib import Path

from pydantic import ValidationError

from .config import Settings
from .db import Database
from .store import Store

log = logging.getLogger("nheww")

HEARTBEAT = Path("/tmp/nheww.alive")  # noqa: S108 - read by the container healthcheck


def _require(settings: Settings, *fields: str) -> None:
    """Exit with the names of the environment variables that are still empty."""
    missing = [
        str(Settings.model_fields[name].alias) for name in fields if not getattr(settings, name)
    ]
    if missing:
        sys.exit(f"Missing configuration: {', '.join(missing)}. See .env.example.")


async def _heartbeat() -> None:
    while True:
        HEARTBEAT.touch()
        await asyncio.sleep(30)


async def _migrate(settings: Settings) -> None:
    db = Database(settings.database_url, settings.timezone)
    await db.connect()
    try:
        applied = await db.migrate()
        print("applied: " + ", ".join(applied) if applied else "database is up to date")
    finally:
        await db.close()


async def _run(settings: Settings) -> None:
    from .engine import Engine
    from .llm import DeepSeek
    from .scheduler import Scheduler
    from .telegram import TelegramAdapter, TelegramTransport, make_bot

    _require(settings, "telegram_bot_token")
    if not settings.setup_mode:
        _require(settings, "deepseek_api_key")
    db = Database(settings.database_url, settings.timezone)
    await db.connect()
    await db.migrate()
    store, llm = Store(db), DeepSeek(settings)
    bot = make_bot(settings.telegram_bot_token, settings.telegram_api_url)
    engine = Engine(settings, store, llm, TelegramTransport(bot))
    background = [asyncio.create_task(_heartbeat())]
    if not settings.setup_mode:
        background.append(asyncio.create_task(Scheduler(settings, store, engine).run()))
    try:
        await TelegramAdapter(settings, bot, engine, store).run()
    finally:
        for task in background:
            task.cancel()
            with suppress(asyncio.CancelledError):
                await task
        await llm.close()
        await bot.session.close()
        await db.close()


async def _console(settings: Settings, names: list[str], out_dir: Path) -> None:
    from .console import ConsoleTransport, run_console
    from .engine import Engine
    from .llm import DeepSeek

    _require(settings, "deepseek_api_key")
    db = Database(settings.database_url, settings.timezone)
    await db.connect()
    await db.migrate()
    llm, transport = DeepSeek(settings), ConsoleTransport(out_dir)
    try:
        await run_console(Engine(settings, Store(db), llm, transport), transport, names)
    finally:
        await llm.close()
        await db.close()


def main() -> None:
    parser = argparse.ArgumentParser(
        prog="nheww", description="nheww: a couple's finance assistant on Telegram"
    )
    commands = parser.add_subparsers(dest="command")
    commands.add_parser("run", help="run the Telegram bot (default)")
    commands.add_parser("migrate", help="apply database migrations and exit")
    console = commands.add_parser("console", help="chat with nheww in the terminal (local testing)")
    console.add_argument(
        "--people", default="Ana,Bruno", help="two names for the pretend household"
    )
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

    if args.command == "migrate":
        asyncio.run(_migrate(settings))
    elif args.command == "console":
        logging.getLogger().setLevel(logging.WARNING)  # keep the terminal chat readable
        asyncio.run(
            _console(
                settings, [n.strip() for n in args.people.split(",") if n.strip()], Path(args.out)
            )
        )
    else:
        asyncio.run(_run(settings))


if __name__ == "__main__":
    main()
