"""Whether nheww works, asked from outside: `python -m nheww.health`, which Docker runs from time
to time (the health check).

The running program leaves a file every few seconds that names the parts of it that have stopped.
An old file means that its event loop hangs. The HTTP interface is asked for the page itself.

Docker only marks a container whose check fails; it starts again one that ends. So with
`--restart` the third failure in a row tells nheww to stop, and any later one kills it.

It uses the standard library only: it starts often, next to the program, on a small server.
"""

from __future__ import annotations

import asyncio
import http.client
import json
import logging
import os
import signal
import sys
import tempfile
import time
import urllib.request
from collections.abc import Awaitable, Callable, Mapping
from contextlib import suppress
from pathlib import Path

log = logging.getLogger(__name__)

# In the container /tmp is in memory and empty at every start.
ALIVE = Path(tempfile.gettempdir()) / "nheww.alive"
FAILURES = ALIVE.with_suffix(".failures")  # how many in a row
BEAT = 15.0  # seconds between two writings of the file
SILENT_AFTER = 60.0  # seconds
HTTP_SECONDS = 5.0
RESTART_AT = 3  # failures in a row


async def beat(port: int, parts: Mapping[str, Callable[[], Awaitable[bool]]]) -> None:
    """Say every few seconds that the program is alive, and which `parts` have stopped."""
    FAILURES.unlink(missing_ok=True)  # they were of an earlier process
    while True:
        stopped = [name for name, has_stopped in parts.items() if await _ask(has_stopped)]
        written = ALIVE.with_suffix(f".{os.getpid()}")
        written.write_text(json.dumps({"pid": os.getpid(), "port": port, "stopped": stopped}))
        written.replace(ALIVE)  # never read half-written
        await asyncio.sleep(BEAT)


async def _ask(has_stopped: Callable[[], Awaitable[bool]]) -> bool:
    try:
        return await has_stopped()
    except Exception:  # it cannot even tell
        log.exception("a part of nheww cannot say whether it works")
        return True


def _stopped(alive: dict, age: float) -> list[str]:
    if age > SILENT_AFTER:
        return ["the program"]
    return [*alive["stopped"], *([] if _http_answers(alive["port"]) else ["the HTTP interface"])]


def _http_answers(port: int) -> bool:
    try:
        with urllib.request.urlopen(f"http://127.0.0.1:{port}/", timeout=HTTP_SECONDS):  # noqa: S310
            return True
    except (OSError, http.client.HTTPException):
        return False


def _restart(pid: int) -> str:
    """Count one more failure; from RESTART_AT on, end the program. Says what was done."""
    try:
        failures = int(FAILURES.read_text()) + 1
    except (OSError, ValueError):
        failures = 1
    FAILURES.write_text(str(failures))
    if failures < RESTART_AT:
        return ""
    end = signal.SIGTERM if failures == RESTART_AT else signal.SIGKILL
    with suppress(ProcessLookupError):
        os.kill(pid, end)
    return f"; failed {failures} times in a row: sent {end.name}"


def main() -> None:
    try:
        age = time.time() - ALIVE.stat().st_mtime
        alive = json.loads(ALIVE.read_text())
    except OSError:
        print("nheww has not started")
        sys.exit(1)
    if stopped := _stopped(alive, age):
        done = _restart(alive["pid"]) if "--restart" in sys.argv[1:] else ""
        print(f"stopped: {', '.join(stopped)}{done}")
        sys.exit(1)
    FAILURES.unlink(missing_ok=True)
    print("everything works")


if __name__ == "__main__":
    main()
