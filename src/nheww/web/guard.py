"""What every request passes before anything else sees it.

Nothing is open unless it is listed as open: an address added later, or one that does not exist,
refuses whoever has no valid device. A request that changes something must also come from the
app's own pages. There are two exceptions: an address that changes nothing (share.py), and the one
that takes the files of an iPhone (atalho.py). To that one the code of an atalho opens the way and
nothing else does, and the code opens no other.
"""

from __future__ import annotations

import re
from collections.abc import Collection
from dataclasses import dataclass

from starlette.datastructures import Headers, MutableHeaders
from starlette.middleware.body_limit import RequestBodyLimitMiddleware
from starlette.requests import HTTPConnection
from starlette.types import ASGIApp, Message, Receive, Scope, Send

from ..identity import DEVICE_DAYS, Identity
from .strangers import Refused, Strangers
from .wire import busy, problem, told

# --- the cookie ----------------------------------------------------------------------------------
# The one place that decides how the device's token travels. Page scripts cannot read it
# (HttpOnly), other sites cannot make the browser send it (SameSite), and it goes only over HTTPS
# (Secure, which the name's "__Host-" makes the browser enforce, along with one host and no
# other). Dev mode is plain HTTP on this computer, which Safari does not take for secure, so there
# the cookie has neither, and a name of its own: outside dev mode it means nothing.


@dataclass(frozen=True)
class Cookie:
    name: str
    attributes: str

    def holding(self, token: str) -> str:
        """The Set-Cookie header that leaves `token` on the device, for as long as it is valid."""
        return f"{self.name}={token}; Max-Age={DEVICE_DAYS * 24 * 3600}; {self.attributes}"

    def gone(self) -> str:
        return f"{self.name}=; Max-Age=0; {self.attributes}"

    def token(self, connection: HTTPConnection) -> str | None:
        return connection.cookies.get(self.name)


HTTPS_ONLY = Cookie("__Host-nheww", "Path=/; Secure; HttpOnly; SameSite=Strict")
DEV_ONLY = Cookie("nheww-dev", "Path=/; HttpOnly; SameSite=Strict")


# --- the guard -----------------------------------------------------------------------------------

# Nothing is loaded from anywhere else ("blob:" is a picture on the device itself, before it is
# sent), nothing inline runs, no other page can show this one, and
# no form is ever sent by the browser itself (the scripts send everything).
SECURITY = {
    "content-security-policy": (
        "default-src 'none'; script-src 'self'; style-src 'self'; font-src 'self'; "
        "img-src 'self' blob:; connect-src 'self'; manifest-src 'self'; base-uri 'none'; form-action 'none'; "
        "frame-ancestors 'none'"
    ),
    "cross-origin-opener-policy": "same-origin",
    "cross-origin-resource-policy": "same-origin",
    "referrer-policy": "same-origin",
    "x-content-type-options": "nosniff",
}


class Guard:
    """`open_to_all` is the only (method, path) pairs that need no device. The device of any
    other request is in `request.state.device`. `from_anywhere` is those that may be asked by
    something else than the app's own pages, although they are no GET. `by_atalho` is the one that needs
    the code of an atalho instead, which is then in `request.state.atalho`. What comes without one has a limit
    (strangers.py)."""

    def __init__(
        self,
        app: ASGIApp,
        identity: Identity,
        open_to_all: Collection[tuple[str, str]],
        from_anywhere: Collection[tuple[str, str]],
        cookie: Cookie,
        by_atalho: tuple[str, str],
    ) -> None:
        self.app, self.identity, self.open_to_all = app, identity, open_to_all
        self.from_anywhere, self.cookie, self.by_atalho = from_anywhere, cookie, by_atalho
        self.strangers = Strangers(identity.store.db.clock)

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            return  # no WebSocket is served, and nothing waits for start or stop
        renewed: str | None = None

        async def guarded(message: Message) -> None:
            if message["type"] == "http.response.start":
                headers = MutableHeaders(scope=message)
                for name, value in SECURITY.items():
                    # A file people sent has a policy of its own, which allows nothing (files.py).
                    if not (name == "content-security-policy" and name in headers):
                        headers[name] = value
                headers.setdefault("cache-control", "no-store")
                if renewed and "set-cookie" not in headers:
                    headers.append("set-cookie", renewed)
            await send(message)

        connection = HTTPConnection(scope)
        asked = (scope["method"], scope["path"])
        if asked == self.by_atalho:
            await self._through_atalho(connection, scope, receive, guarded)
            return
        token = self.cookie.token(connection)
        seen = await self.identity.seen(token) if token else None
        own_page = (
            asked[0] in ("GET", "HEAD") or asked in self.from_anywhere or _from_own_page(scope)
        )
        if seen is not None:
            scope.setdefault("state", {})["device"] = seen.device
            renewed = self.cookie.holding(token) if token and seen.renewed else None
            await (self.app if own_page else _NOT_FROM_THE_APP)(scope, receive, guarded)
            return
        try:
            with self.strangers.let_in(connection.client.host if connection.client else ""):
                app: ASGIApp = self.app
                if not own_page:
                    app = _NOT_FROM_THE_APP
                elif asked not in self.open_to_all:
                    app = _NO_DEVICE
                await app(scope, receive, guarded)
        except Refused as refused:
            await busy(5, refused.status)(scope, receive, guarded)

    async def _through_atalho(
        self, connection: HTTPConnection, scope: Scope, receive: Receive, send: Send
    ) -> None:
        """Without a code that is worth something it is refused here, before anything of the file is
        read, and counts as a stranger's."""
        code = _code(connection.headers.get("authorization", ""))
        found = await self.identity.atalho(code) if code else None
        if found is not None:
            scope.setdefault("state", {})["atalho"] = found
            await self.app(scope, receive, send)
            return
        try:
            with self.strangers.let_in(connection.client.host if connection.client else ""):
                await _unread(told(401, NO_ATALHO))(scope, receive, send)
        except Refused as refused:
            too_many = told(refused.status, BUSY, {"retry-after": "5"})
            await _unread(too_many)(scope, receive, send)


# What the iPhone shows.
NO_ATALHO = (
    "Este atalho não vale mais. No nheww, abra Sua conta e crie outro código em Atalho do iPhone."
)
BUSY = "O nheww está muito ocupado agora. Compartilhe de novo daqui a pouco."


def _unread(refusal: ASGIApp) -> ASGIApp:
    """Said to a request of any size. Otherwise Starlette says, in English, that it is too large (LARGEST_BODY
    in app.py): it looks at the length before it lets an answer out."""
    return RequestBodyLimitMiddleware(refusal, max_body_size=2**50)


_NOT_FROM_THE_APP = problem(403, "Isso só funciona dentro do nheww. Abra o nheww e tente de novo.")
_NO_DEVICE = problem(401, "Entre para continuar.")


def _code(authorization: str) -> str:
    """The code alone is enough: "Bearer" is one more thing a person could type wrong."""
    return re.sub(r"^bearer\s+", "", authorization.strip(), flags=re.IGNORECASE)


def _from_own_page(scope: Scope) -> bool:
    """Browsers put the page's site in Origin on every request that is not GET or HEAD, and no
    page can change it. The scheme is the one the person's browser used, as the proxy in front
    tells it."""
    headers = Headers(scope=scope)
    return headers.get("origin") == f"{scope['scheme']}://{headers.get('host', '')}"
