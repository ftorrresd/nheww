"""The application on a port, as one of the tasks of `nheww run`."""

from __future__ import annotations

import contextlib
import logging
import socket
from collections.abc import Iterator

import uvicorn
from starlette.applications import Starlette

# How long open requests have to finish when nheww stops. The live feeds are ended at once.
STOP_SECONDS = 5


def listen(host: str, port: int) -> socket.socket:
    """Raises OSError when the port cannot be had."""
    family = socket.AF_INET6 if ":" in host else socket.AF_INET
    listening = socket.create_server((host, port), family=family, backlog=100)
    # Every connection takes this from here. Without it the end of an answer waits some 40 ms for
    # the other side to acknowledge its beginning; asyncio leaves it out for a socket made elsewhere.
    listening.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
    return listening


class WebServer:
    def __init__(self, app: Starlette) -> None:
        # Its own log says when it starts and stops, which nheww says already, and every
        # request, which nobody needs to keep. It warns of every one that makes no sense, which is
        # a way for strangers to fill the log.
        logging.getLogger("uvicorn").setLevel(logging.ERROR)
        self._app = app
        self._server = _Server(
            uvicorn.Config(
                app,
                lifespan="off",
                ws="none",
                proxy_headers=False,  # app.py does it, and trusts nobody unless told
                access_log=False,
                log_config=None,
                server_header=False,
                timeout_graceful_shutdown=STOP_SECONDS,
            )
        )

    async def serve(self, listening: socket.socket) -> None:
        """Until `stop`. The socket is closed at the end."""
        await self._server.serve(sockets=[listening])

    def stop(self) -> None:
        self._server.should_exit = True
        self._app.state.feeds.end()


class _Server(uvicorn.Server):
    @contextlib.contextmanager
    def capture_signals(self) -> Iterator[None]:
        """SIGTERM and Ctrl+C are nheww's: it stops this server along with the rest."""
        yield
