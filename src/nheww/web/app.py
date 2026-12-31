"""The application: every address there is, behind the guard."""

from __future__ import annotations

import gzip
import mimetypes
import re
from collections.abc import Awaitable, Callable
from hashlib import sha256
from html import escape
from http import HTTPStatus
from pathlib import Path

from starlette.applications import Starlette
from starlette.datastructures import Headers, MutableHeaders
from starlette.exceptions import HTTPException
from starlette.middleware import Middleware
from starlette.middleware.trustedhost import TrustedHostMiddleware
from starlette.requests import ClientDisconnect, Request
from starlette.responses import FileResponse, HTMLResponse, Response
from starlette.routing import Route
from starlette.types import ASGIApp, Message, Receive, Scope, Send
from uvicorn.middleware.proxy_headers import ProxyHeadersMiddleware

from ..files import KeptFiles
from ..identity import Identity
from ..notifications import Notifications
from ..search import Search
from ..store import Store
from . import (
    account,
    atalho,
    cartoes,
    categories,
    conferencias,
    contas,
    conversa,
    cotas,
    entries,
    fixos,
    metas,
    notifications,
    painel,
    relatorios,
    remembered,
    share,
)
from . import files as sent_files
from .guard import DEV_ONLY, HTTPS_ONLY, SECURITY, Guard
from .wire import NOT_TAKEN, DevMode, problem

STATIC = Path(__file__).parent / "static"
SMALLER = ".br"  # the same file, compressed (web/build.mjs)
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
    over_the_limit: Callable[[], Awaitable[bool]],
    extratos: conferencias.Files,
    explain: conferencias.Explain,
    try_relatorio: relatorios.Try,
    trusted_proxies: str = "",
    beat: float = conversa.BEAT,
    pace: float = conversa.PACE,
    static: Path = STATIC,
    dev: DevMode | None = None,
) -> Starlette:
    """`receive` is given what people write (Engine.receive), and `withdraw` what they delete (Engine.withdraw); `kept` has the files they send. `over_the_limit`: were all the runs of the day used up (Engine.over_the_limit)? `explain`: an answer in words to a conferência (Engine.explain). `try_relatorio`: what a relatório would say now (Engine.try_relatorio). `extratos`: what a person says of the files of a conferência (Engine). `trusted_proxies`: the addresses or networks, separated by commas, whose word is taken for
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
            *contas.routes(store, extratos.registered),
            *conferencias.routes(store, over_the_limit, explain, extratos),
            *cartoes.routes(store, extratos.card_registered),
            *metas.routes(store),
            *relatorios.routes(store, over_the_limit, try_relatorio),
            *remembered.routes(store),
            *share.routes(),
            *atalho.routes(identity, store, kept, receive),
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
                by_atalho=atalho.FROM_THE_IPHONE,
            ),
            Middleware(Compressed),
        ],
        exception_handlers={HTTPException: _refused, ClientDisconnect: _gone},
        max_body_size=LARGEST_BODY,
    )
    app.state.feeds = feeds  # server.py ends them when nheww stops
    app.state.search = search  # cli.py has it read the conversa as nheww starts
    return app


class Compressed:
    """What the program answers goes compressed to whoever can open it: the conversa and the Painel are
    a sixth of the size, at every opening of the app. Only JSON that is there whole. The live feed says
    things as they happen, and pictures are compressed already."""

    WORTH = 1000  # bytes: what is smaller goes in one packet either way

    def __init__(self, app: ASGIApp) -> None:
        self._app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http" or not _takes(Headers(scope=scope), "gzip"):
            await self._app(scope, receive, send)
            return
        started: Message | None = None

        async def smaller(message: Message) -> None:
            nonlocal started
            if message["type"] == "http.response.start":
                kind = Headers(raw=message["headers"]).get("content-type", "")
                if kind.startswith("application/json"):
                    started = message  # it waits for the body, which decides its headers
                    return
            elif started is not None:
                first, started = started, None
                body = message.get("body", b"")
                if len(body) >= self.WORTH and not message.get("more_body", False):
                    message = {**message, "body": gzip.compress(body, 5, mtime=0)}
                    headers = MutableHeaders(raw=first["headers"])
                    headers["content-encoding"] = "gzip"
                    headers["content-length"] = str(len(message["body"]))
                    headers.add_vary_header("accept-encoding")
                await send(first)
            await send(message)

        await self._app(scope, receive, smaller)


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
        if file.suffix == SMALLER:
            continue  # it goes under the name of the file it is
        if path == "sw.js":
            routes.append(Route("/sw.js", _service_worker(file)))
        elif file.is_file() and file != page:
            kept = (
                "public, max-age=31536000, immutable" if path.startswith("assets/") else "no-cache"
            )
            routes.append(Route(f"/{path}", _file(file, kept)))
    return routes


def _file(file: Path, kept: str) -> Callable[[Request], Response]:
    """What web/build.mjs compressed goes like that to whoever can open it, which all browsers can over
    HTTPS. On a slow phone it is most of the wait for the first opening."""
    headers = {"cache-control": kept}
    smaller = file.with_name(file.name + SMALLER)
    if not smaller.is_file():
        return lambda _: FileResponse(file, headers=headers)
    headers["vary"] = "accept-encoding"
    kind = mimetypes.guess_type(file.name)[0]

    def serve(request: Request) -> Response:
        if not _takes(request.headers, "br"):
            return FileResponse(file, headers=headers)
        return FileResponse(smaller, headers=headers | {"content-encoding": "br"}, media_type=kind)

    return serve


def _takes(headers: Headers, encoding: str) -> bool:
    """Did the browser say that it can open this? What it wants none of has "q=0"."""
    for one in headers.get("accept-encoding", "").lower().split(","):
        name, _, wish = one.partition(";")
        if name.strip() == encoding:
            return not re.fullmatch(r"\s*q=0(\.0*)?\s*", wish)
    return False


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
