"""Logging in, the password and the devices, over HTTP."""

from __future__ import annotations

import math
import re

from starlette.exceptions import HTTPException
from starlette.requests import Request
from starlette.responses import Response
from starlette.routing import Route

from ..identity import (
    AGAIN_AFTER,
    PASSWORD_LENGTH,
    Busy,
    Identity,
    TooManyAttempts,
    UnusablePassword,
    WrongPassword,
)
from ..models import Device, User
from .guard import Cookie
from .wire import DeviceInfo, Devices, LoggedIn, LogIn, NewPassword, answer, busy, problem, read

_SYSTEMS = (
    ("iPhone", "no iPhone"),
    ("iPad", "no iPad"),
    ("Android", "no Android"),
    ("Windows", "no Windows"),
    ("Macintosh", "no Mac"),
    ("CrOS", "no ChromeOS"),
    ("Linux", "no Linux"),
)
# In this order: most browsers also name the ones they descend from.
_BROWSERS = (
    (r"Edg(e|A|iOS)?/", "Edge"),
    (r"OPR/", "Opera"),
    (r"SamsungBrowser/", "Samsung Internet"),
    (r"(Firefox|FxiOS)/", "Firefox"),
    (r"(Chrome|CriOS|HeadlessChrome)/", "Chrome"),
    (r"Safari/", "Safari"),
)


def device_name(agent: str) -> str:
    """What a person knows the device by, from its User-Agent: "Chrome no Android". An iPad's
    Safari says it is a Mac, and nothing it sends tells otherwise."""
    browser = next((name for pattern, name in _BROWSERS if re.search(pattern, agent)), "Navegador")
    system = next((name for word, name in _SYSTEMS if word in agent), "")
    return f"{browser} {system}".strip()


def _too_many(exc: TooManyAttempts) -> Response:
    minutes = max(1, math.ceil(exc.wait.total_seconds() / 60))
    unit = "minuto" if minutes == 1 else "minutos"
    return problem(
        429,
        f"Muitas tentativas. Tente de novo em {minutes} {unit}.",
        {"retry-after": str(math.ceil(exc.wait.total_seconds()))},
    )


def routes(identity: Identity, cookie: Cookie, timezone: str) -> list[Route]:
    def logged_in(person: User) -> LoggedIn:
        return LoggedIn(id=person.id, name=person.name, timezone=timezone)

    async def log_in(request: Request) -> Response:
        sent = await read(request, LogIn)
        try:
            device, token = await identity.log_in(
                sent.login,
                sent.password,
                address=request.client.host if request.client else "",
                device=device_name(request.headers.get("user-agent", "")),
                replacing=cookie.token(request),
            )
        except WrongPassword:
            return problem(401, "Login ou senha incorretos.")
        except TooManyAttempts as exc:
            return _too_many(exc)
        except Busy:
            return busy(AGAIN_AFTER.total_seconds())
        response = answer(logged_in(device.person))
        response.headers["set-cookie"] = cookie.holding(token)
        return response

    async def me(request: Request) -> Response:
        return answer(logged_in(_device(request).person))

    async def change_password(request: Request) -> Response:
        sent = await read(request, NewPassword)
        try:
            await identity.change_password(_device(request).person, sent.current, sent.new)
        except UnusablePassword:
            return problem(
                422, f"A senha nova precisa ter pelo menos {PASSWORD_LENGTH[0]} caracteres."
            )
        except WrongPassword:
            return problem(400, "A senha atual está incorreta.")
        except TooManyAttempts as exc:
            return _too_many(exc)
        return Response(status_code=204)

    async def devices(request: Request) -> Response:
        this = _device(request)
        found = await identity.devices(this.person)
        found.sort(key=lambda d: d.id != this.id)  # this one first
        return answer(
            Devices(
                devices=[
                    DeviceInfo(
                        id=d.id, name=d.name, this=d.id == this.id, last_used_at=d.last_used_at
                    )
                    for d in found
                ]
            )
        )

    async def disconnect(request: Request) -> Response:
        this, device_id = _device(request), request.path_params["device_id"]
        if not await identity.disconnect(this.person, device_id):
            raise HTTPException(404, "Este aparelho já não está conectado.")
        response = Response(status_code=204)
        if device_id == this.id:
            response.headers["set-cookie"] = cookie.gone()
        return response

    return [
        # The only thing a stranger can send: a login and a password, of 200 characters each.
        Route("/api/login", log_in, methods=["POST"], max_body_size=4 * 1024),
        Route("/api/me", me),
        Route("/api/password", change_password, methods=["PUT"]),
        Route("/api/devices", devices),
        Route("/api/devices/{device_id:int}", disconnect, methods=["DELETE"]),
    ]


def _device(request: Request) -> Device:
    return request.state.device
