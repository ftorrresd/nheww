"""Turning a device's notifications on and off, and what it says of its screen, over HTTP."""

from __future__ import annotations

from starlette.exceptions import HTTPException
from starlette.requests import Request
from starlette.responses import Response
from starlette.routing import Route

from ..notifications import Notifications
from ..push import Unusable
from .wire import NOT_TAKEN, OnScreen, PushAddress, PushKey, answer, read


def routes(notifications: Notifications) -> list[Route]:
    async def key(request: Request) -> Response:
        return answer(PushKey(key=notifications.public_key))

    async def turn_on(request: Request) -> Response:
        """The app also asks for this at every opening, in case the browser changed its address."""
        sent = await read(request, PushAddress)
        try:
            new = notifications.turn_on(request.state.device, sent.address, sent.p256dh, sent.auth)
        except Unusable as exc:
            raise HTTPException(422, NOT_TAKEN) from exc
        return Response(status_code=201 if new else 204)

    async def turn_off(request: Request) -> Response:
        notifications.turn_off(request.state.device)
        return Response(status_code=204)

    async def on_screen(request: Request) -> Response:
        sent = await read(request, OnScreen)
        notifications.showing.tell(request.state.device.id, sent.page, sent.showing)
        return Response(status_code=204)

    return [
        Route("/api/notifications", key, methods=["GET"]),
        Route("/api/notifications", turn_on, methods=["PUT"]),
        Route("/api/notifications", turn_off, methods=["DELETE"]),
        Route("/api/on-screen", on_screen, methods=["PUT"]),
    ]
