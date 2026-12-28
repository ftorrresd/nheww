"""The application: every address there is, behind the guard."""

from __future__ import annotations

from collections.abc import Callable
from http import HTTPStatus
from pathlib import Path

from starlette.applications import Starlette
from starlette.exceptions import HTTPException
from starlette.middleware import Middleware
from starlette.requests import Request
from starlette.responses import FileResponse, Response
from starlette.routing import Route
from uvicorn.middleware.proxy_headers import ProxyHeadersMiddleware

from ..identity import Identity
from . import account
from .guard import Guard
from .wire import problem

STATIC = Path(__file__).parent / "static"
LARGEST_BODY = 64 * 1024  # everything sent so far is a few lines of JSON


def create_app(
    identity: Identity, *, trusted_proxies: str = "", static: Path = STATIC
) -> Starlette:
    """`trusted_proxies`: the addresses or networks, separated by commas, whose word is taken for
    who the client is (X-Forwarded-For) and whether it came over HTTPS (X-Forwarded-Proto). From
    anyone else those headers mean nothing."""
    files = _files(static)
    open_to_all = {("POST", "/api/login")}
    open_to_all |= {(method, route.path) for route in files for method in ("GET", "HEAD")}
    return Starlette(
        routes=[*account.routes(identity), *files],
        middleware=[
            Middleware(ProxyHeadersMiddleware, trusted_hosts=trusted_proxies),
            Middleware(Guard, identity=identity, open_to_all=open_to_all),
        ],
        exception_handlers={HTTPException: _refused},
        max_body_size=LARGEST_BODY,
    )


async def _refused(request: Request, exc: Exception) -> Response:
    assert isinstance(exc, HTTPException)  # noqa: S101 - it is registered for nothing else
    error = exc.detail
    if error == HTTPStatus(exc.status_code).phrase:  # raised by Starlette, in English
        error = "Não encontrado." if exc.status_code == 404 else "Pedido inválido."
    return problem(exc.status_code, error, dict(exc.headers or {}))


def _files(static: Path) -> list[Route]:
    """One address for each file of the built web app, so that nothing else on the disk can be
    asked for. They are open to all: they are the login page, and hold nothing of the casa.
    Those in assets/ have their content's hash in the name, so a browser keeps them for good."""
    page = static / "index.html"
    if not page.is_file():
        return [Route("/", _not_built)]
    routes = [Route("/", _file(page, "no-cache"))]
    for file in sorted(static.rglob("*")):
        path = file.relative_to(static).as_posix()
        if file.is_file() and file != page:
            kept = (
                "public, max-age=31536000, immutable" if path.startswith("assets/") else "no-cache"
            )
            routes.append(Route(f"/{path}", _file(file, kept)))
    return routes


def _file(file: Path, kept: str) -> Callable[[Request], Response]:
    def serve(request: Request) -> Response:
        return FileResponse(file, headers={"cache-control": kept})

    return serve


def _not_built(request: Request) -> Response:
    return Response("The web app was not built: run `make web`.", 503, media_type="text/plain")
