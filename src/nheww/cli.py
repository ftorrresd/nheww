"""Command line: `nheww run` (the program), `nheww dev` (the same, in dev mode), `nheww login` (create a login, or reset its password),
`nheww init` (create or upgrade the database), `nheww backup` (copy it now)."""

from __future__ import annotations

import argparse
import asyncio
import getpass
import logging
import signal
import sys
from contextlib import suppress
from datetime import datetime

from pydantic import ValidationError

from . import dev, health
from .config import Settings
from .db import Database, InUse, MigrationFailed, SchemaMismatch, backup_now
from .identity import Identity, UnusablePassword
from .store import Store, StoreError

log = logging.getLogger("nheww")

STOP_GRACE = 15.0  # seconds that work in progress has to finish; compose kills after 20


def _require(settings: Settings, *fields: str) -> None:
    """Exit naming the environment variables that are still empty."""
    missing = [
        str(Settings.model_fields[name].alias) for name in fields if not getattr(settings, name)
    ]
    if missing:
        sys.exit(f"Missing configuration: {', '.join(missing)}. See .env.example.")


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


async def _database(settings: Settings, *, copy: bool = True) -> tuple[Database, list[str]]:
    """The database, connected and at the schema of this version, with the names of the
    migrations that ran now. This process becomes the one nheww on it (another one running
    makes it exit): nobody else is using a database while it is upgraded."""
    db = Database(settings.database, settings.timezone)
    try:
        db.claim()
        await db.connect()
        return db, await db.initialize(copies=settings.backups, copy=copy)
    except BaseException:
        await db.close()
        raise


def _login(settings: Settings, name: str) -> None:
    """Create a person's login, or reset its password. nheww may be running. The password is
    asked for outside the event loop, which would keep Ctrl+C to itself."""
    known = asyncio.run(_known(settings, name))
    if sys.stdin.isatty():
        if known is None:
            print(f"Nobody is called {name} yet: this creates a new login. Ctrl+C to give up.")
        password = getpass.getpass(f"New password for {known or name}: ")
        if getpass.getpass("The same again: ") != password:
            sys.exit("The two are not the same. Nothing was changed.")
    else:
        password = sys.stdin.readline().rstrip("\r\n")
    asyncio.run(_set_login(settings, name, password))


async def _known(settings: Settings, name: str) -> str | None:
    """The person's name as it was first written, if there is such a person."""
    db = await _shared_database(settings)
    try:
        found = await Store(db).login(name)
        return found[0].name if found else None
    finally:
        await db.close()


async def _set_login(settings: Settings, name: str, password: str) -> None:
    db = await _shared_database(settings)
    try:
        person, created, logged_out = await Identity(Store(db)).set_login(name, password)
    except (UnusablePassword, StoreError) as exc:
        sys.exit(f"{exc} Nothing was changed.")
    finally:
        await db.close()
    if created:
        print(f"Created the login {person.name}.")
    else:
        print(f"Changed the password of {person.name}. Devices logged out: {logged_out}.")


async def _shared_database(settings: Settings) -> Database:
    """The database, next to a nheww that may be running on it. That one has upgraded it."""
    try:
        return (await _database(settings))[0]
    except InUse:
        db = Database(settings.database, settings.timezone)
        await db.connect()
        if not db.up_to_date():
            await db.close()
            sys.exit("The nheww that is running is another version, or is still starting.")
        return db


async def _run(settings: Settings, *, dev_mode: bool = False) -> None:
    """Work until the process is told to stop (SIGTERM, or Ctrl+C). Dev mode is known here by its
    command alone, and `settings` are then those of dev.dev_settings."""
    from .conversa import StoredConversa
    from .credits import Credits
    from .engine import Engine
    from .files import KeptFiles
    from .llm import DeepSeek
    from .notifications import Notifications
    from .push import PushServices
    from .scheduler import Scheduler
    from .web.app import create_app
    from .web.server import WebServer, listen
    from .web.wire import DevMode

    if not dev_mode:
        _require(settings, "deepseek_api_key")
    try:
        listening = listen(settings.host, settings.port)
    except OSError as exc:
        sys.exit(f"Cannot start: port {settings.port} on {settings.host}: {exc.strerror}.")
    stop = asyncio.Event()
    for number in (signal.SIGTERM, signal.SIGINT):
        asyncio.get_running_loop().add_signal_handler(number, stop.set)
    db, _ = await _database(settings, copy=not dev_mode)
    store = Store(db)
    llm = DeepSeek(settings) if settings.deepseek_api_key else None
    identity, told = Identity(store), None
    if dev_mode:
        await dev.let_in(identity)
        told = DevMode(logins=list(dev.PEOPLE), password=dev.PASSWORD, assistant=llm is not None)
    files = KeptFiles(settings.files, store)
    await files.start()
    engine = Engine(settings, store, llm, StoredConversa(store), files)
    services = PushServices()
    # Whoever runs a push service finds nheww at the app's address. Without one (dev mode) it is an
    # address that belongs to nobody.
    contact = f"https://{settings.address or 'example.com'}"
    notifications = Notifications(store, services.post, contact, held=engine.held)
    credits = Credits(settings.low_credits, store, engine, llm, notifications)
    scheduler = Scheduler(settings, store, engine, files, notifications, credits)

    async def scheduler_stopped() -> bool:
        return scheduler.stopped()

    port = listening.getsockname()[1]
    parts = {
        "the queue": engine.stopped,
        "the scheduler": scheduler_stopped,
        "notifications": notifications.stopped,
    }
    background = [
        asyncio.create_task(health.beat(port, parts)),
        asyncio.create_task(scheduler.run()),
        asyncio.create_task(notifications.run()),
    ]
    queue = asyncio.create_task(engine.start())  # whatever was still queued at the last stop
    app = create_app(
        identity,
        store,
        engine.receive,
        engine.withdraw,
        files,
        notifications,
        trusted_proxies=settings.trusted_proxies,
        dev=told,
    )
    web = WebServer(app)
    serving = asyncio.create_task(web.serve(listening))
    serving.add_done_callback(lambda _: stop.set())  # without it nobody can reach nheww
    if dev_mode:
        print(dev.welcome(settings, port), flush=True)
    else:
        log.info("nheww is running on http://localhost:%d", port)
    try:
        await stop.wait()
        log.info("stopping")
        web.stop()
        # What nheww is at may end within the same time; the rest waits in the queue.
        await asyncio.gather(
            asyncio.wait({queue, serving}, timeout=STOP_GRACE),
            engine.stop(STOP_GRACE),
            notifications.stop(STOP_GRACE / 3),
        )
        if serving.done():
            serving.result()  # raises what made it stop by itself, if anything did
    finally:
        await _stop([*background, queue, serving])
        await notifications.stop(0)
        await services.close()
        if llm is not None:
            await llm.close()
        await db.close()


def main() -> None:
    parser = argparse.ArgumentParser(
        prog="nheww", description="nheww: a household finance assistant"
    )
    commands = parser.add_subparsers(dest="command")
    commands.add_parser("run", help="run nheww (default)")
    local = commands.add_parser(
        "dev", help="run nheww in dev mode: on this computer only, with invented people"
    )
    local.add_argument(
        "--clear", action="store_true", help="delete the database of dev mode and exit (asks first)"
    )
    login = commands.add_parser(
        "login", help="create a person's login, or reset its password (asks for the password)"
    )
    login.add_argument("name", help="the person's name, which is what they log in with")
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
        if args.command == "dev" and args.clear:
            dev.clear()
        elif args.command == "dev":
            asyncio.run(_run(dev.dev_settings(settings), dev_mode=True))
        elif args.command == "init":
            asyncio.run(_init(settings))
        elif args.command == "login":
            _login(settings, args.name)
        elif args.command == "backup":
            asyncio.run(_backup(settings))
        else:
            asyncio.run(_run(settings))
    except KeyboardInterrupt:
        sys.exit(130)
    except dev.NotForDev as exc:
        sys.exit(f"Cannot start in dev mode: {exc}")
    except (SchemaMismatch, MigrationFailed, InUse) as exc:
        # Nothing was changed. The operator decides what happens to the database.
        sys.exit(f"Cannot start: {exc}")


if __name__ == "__main__":
    main()
