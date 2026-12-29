"""The application: every address there is, behind the guard."""

from __future__ import annotations

from collections.abc import Callable
from hashlib import sha256
from html import escape
from http import HTTPStatus
from pathlib import Path

from starlette.applications import Starlette
from starlette.exceptions import HTTPException
from starlette.middleware import Middleware
from starlette.middleware.trustedhost import TrustedHostMiddleware
from starlette.requests import ClientDisconnect, Request
from starlette.responses import FileResponse, HTMLResponse, Response
from starlette.routing import Route
from uvicorn.middleware.proxy_headers import ProxyHeadersMiddleware

from ..files import KeptFiles
from ..identity import Identity
from ..notifications import Notifications
from ..search import Search
from ..store import Store
from . import (
    account,
    cartoes,
    categories,
    conversa,
    cotas,
    entries,
    fixos,
    metas,
    notifications,
    painel,
    share,
)
from . import files as sent_files
from .guard import DEV_ONLY, HTTPS_ONLY, SECURITY, Guard
from .wire import NOT_TAKEN, DevMode, problem

STATIC = Path(__file__).parent / "static"
DEV_HOSTS = ["localhost", "127.0.0.1"]
# A larger request is refused before it is read. This is for JSON, the longest of which is a
# message. The address that takes files has no limit here, because files.py counts and says why; the
# proxy lets up to 64 MB through (Caddyfile), and gives a slow phone the time it needs.
LARGEST_BODY = 64 * 1024


def create_app(
    identity: Identity,
    store: Store,
    receive: conversa.Receive,
    withdraw: conversa.Withdraw,
    kept: KeptFiles,
    notifying: Notifications,
    *,
    trusted_proxies: str = "",
    beat: float = conversa.BEAT,
    pace: float = conversa.PACE,
    static: Path = STATIC,
    dev: DevMode | None = None,
) -> Starlette:
    """`receive` is given what people write (Engine.receive), and `withdraw` what they delete (Engine.withdraw); `kept` has the files they send. `trusted_proxies`: the addresses or networks, separated by commas, whose word is taken for
    who the client is (X-Forwarded-For) and whether it came over HTTPS (X-Forwarded-Proto). From
    anyone else those headers mean nothing. `beat` and `pace`: see conversa.py; the tests
    change them.

    `dev`: dev mode (nheww/dev.py), over plain HTTP. Its logins are known to all, so it answers only
    to a browser that calls this computer localhost: not through a proxy, nor on another name that
    points here."""
    if dev and trusted_proxies:
        raise ValueError("dev mode cannot be behind a proxy")
    cookie = DEV_ONLY if dev else HTTPS_ONLY
    own_name = [Middleware(TrustedHostMiddleware, allowed_hosts=DEV_HOSTS)] if dev else []
    feeds = conversa.Feeds(identity, store, beat, pace)
    search = Search(store)
    files = _files(static, dev)
    open_to_all = {("POST", "/api/login")}
    open_to_all |= share.FROM_ANYWHERE
    open_to_all |= {(method, route.path) for route in files for method in ("GET", "HEAD")}
    app = Starlette(
        routes=[
            *account.routes(identity, cookie, store.db.timezone),
            *conversa.routes(store, receive, withdraw, feeds, search),
            *sent_files.routes(store, kept),
            *entries.routes(store),
            *notifications.routes(notifying),
            *painel.routes(store),
            *categories.routes(store),
            *cotas.routes(store),
            *fixos.routes(store),
            *cartoes.routes(store),
            *metas.routes(store),
            *share.routes(),
            *files,
        ],
        middleware=[
            *own_name,
            Middleware(ProxyHeadersMiddleware, trusted_hosts=trusted_proxies),
            Middleware(
                Guard,
                identity=identity,
                open_to_all=open_to_all,
                from_anywhere=share.FROM_ANYWHERE,
                cookie=cookie,
            ),
        ],
        exception_handlers={HTTPException: _refused, ClientDisconnect: _gone},
        max_body_size=LARGEST_BODY,
    )
    app.state.feeds = feeds  # server.py ends them when nheww stops
    app.state.search = search  # cli.py has it read the conversa as nheww starts
    return app


async def _refused(request: Request, exc: Exception) -> Response:
    assert isinstance(exc, HTTPException)  # noqa: S101 - it is registered for nothing else
    error = exc.detail
    if error == HTTPStatus(exc.status_code).phrase:  # raised by Starlette, in English
        error = "Não tem nada neste endereço." if exc.status_code == 404 else NOT_TAKEN
    return problem(exc.status_code, error, dict(exc.headers or {}))


async def _gone(request: Request, exc: Exception) -> Response:
    """Whoever was sending it left in the middle: not an error of nheww's to write down."""
    return Response(status_code=400)


def _files(static: Path, dev: DevMode | None) -> list[Route]:
    """One address for each file of the built web app, so that nothing else on the disk can be
    asked for. They are open to all: they are the login page, and hold nothing of the casa.
    Those in assets/ have their content's hash in the name, so a browser keeps them for good."""
    page = static / "index.html"
    if not page.is_file():
        return [Route("/", _not_built)]
    routes = [Route("/", _dev_page(page, dev) if dev else _file(page, "no-cache"))]
    for file in sorted(static.rglob("*")):
        path = file.relative_to(static).as_posix()
        if path == "sw.js":
            routes.append(Route("/sw.js", _service_worker(file)))
        elif file.is_file() and file != page:
            kept = (
                "public, max-age=31536000, immutable" if path.startswith("assets/") else "no-cache"
            )
            routes.append(Route(f"/{path}", _file(file, kept)))
    return routes


def _file(file: Path, kept: str) -> Callable[[Request], Response]:
    def serve(request: Request) -> Response:
        return FileResponse(file, headers={"cache-control": kept})

    return serve


def _service_worker(file: Path) -> Callable[[Request], Response]:
    """It keeps the page on the devices with the headers it came with. So its version has them in
    it too: with a new content policy and the same files, devices still take the new one."""
    served = sha256(repr(sorted(SECURITY.items())).encode()).hexdigest()[:8]
    text = file.read_text(encoding="utf-8").replace("%served%", served)

    def serve(request: Request) -> Response:
        return Response(text, media_type="text/javascript", headers={"cache-control": "no-cache"})

    return serve


def _dev_page(page: Path, dev: DevMode) -> Callable[[Request], Response]:
    told = f'<meta name="nheww-dev" content="{escape(dev.model_dump_json())}">'
    text = page.read_text(encoding="utf-8").replace("</head>", f"{told}\n</head>", 1)

    def serve(request: Request) -> Response:
        return HTMLResponse(text, headers={"cache-control": "no-cache"})

    return serve


def _not_built(request: Request) -> Response:
    return Response("The web app was not built: run `make web`.", 503, media_type="text/plain")
