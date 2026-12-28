"""What every request passes before anything else sees it.

Nothing is open unless it is listed as open: an address added later, or one that does not exist,
refuses whoever has no valid device. A request that changes something must also come from the
app's own pages.
"""

from __future__ import annotations

from collections.abc import Collection

from starlette.datastructures import Headers, MutableHeaders
from starlette.requests import HTTPConnection
from starlette.responses import Response
from starlette.types import ASGIApp, Message, Receive, Scope, Send

from ..identity import DEVICE_DAYS, Identity
from .wire import problem

# --- the cookie ----------------------------------------------------------------------------------
# The one place that decides how the device's token travels. Page scripts cannot read it
# (HttpOnly), other sites cannot make the browser send it (SameSite), and it goes only over HTTPS
# (Secure, which the name's "__Host-" makes the browser enforce, along with one host and no
# other). Browsers take http://localhost for secure as well, except Safari: dev mode (#31) is
# what would change that, here.

COOKIE = "__Host-nheww"
_ATTRIBUTES = "Path=/; Secure; HttpOnly; SameSite=Strict"


def cookie(token: str) -> str:
    """The Set-Cookie header that leaves `token` on the device, for as long as it is valid."""
    return f"{COOKIE}={token}; Max-Age={DEVICE_DAYS * 24 * 3600}; {_ATTRIBUTES}"


def no_cookie() -> str:
    return f"{COOKIE}=; Max-Age=0; {_ATTRIBUTES}"


# --- the guard -----------------------------------------------------------------------------------

# Nothing is loaded from anywhere else, nothing inline runs, no other page can show this one, and
# no form is ever sent by the browser itself (the scripts send everything).
SECURITY = {
    "content-security-policy": (
        "default-src 'none'; script-src 'self'; style-src 'self'; font-src 'self'; "
        "img-src 'self'; connect-src 'self'; base-uri 'none'; form-action 'none'; "
        "frame-ancestors 'none'"
    ),
    "cross-origin-opener-policy": "same-origin",
    "cross-origin-resource-policy": "same-origin",
    "referrer-policy": "same-origin",
    "x-content-type-options": "nosniff",
}


class Guard:
    """`open_to_all` is the only (method, path) pairs that need no device. The device of any
    other request is in `request.state.device`."""

    def __init__(
        self, app: ASGIApp, identity: Identity, open_to_all: Collection[tuple[str, str]]
    ) -> None:
        self.app, self.identity, self.open_to_all = app, identity, open_to_all

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            return  # no WebSocket is served, and nothing waits for start or stop
        renewed: str | None = None

        async def guarded(message: Message) -> None:
            if message["type"] == "http.response.start":
                headers = MutableHeaders(scope=message)
                for name, value in SECURITY.items():
                    headers[name] = value
                headers.setdefault("cache-control", "no-store")
                if renewed and "set-cookie" not in headers:
                    headers.append("set-cookie", renewed)
            await send(message)

        refusal: Response | None = None
        if scope["method"] not in ("GET", "HEAD") and not _from_own_page(scope):
            refusal = problem(403, "Este pedido não veio do app.")
        elif (scope["method"], scope["path"]) not in self.open_to_all:
            token = HTTPConnection(scope).cookies.get(COOKIE)
            seen = await self.identity.seen(token) if token else None
            if seen is None:
                refusal = problem(401, "Entre para continuar.")
            else:
                scope.setdefault("state", {})["device"] = seen.device
                renewed = cookie(token) if token and seen.renewed else None
        await (refusal or self.app)(scope, receive, guarded)


def _from_own_page(scope: Scope) -> bool:
    """Browsers put the page's site in Origin on every request that is not GET or HEAD, and no
    page can change it. The scheme is the one the person's browser used, as the proxy in front
    tells it."""
    headers = Headers(scope=scope)
    return headers.get("origin") == f"{scope['scheme']}://{headers.get('host', '')}"
