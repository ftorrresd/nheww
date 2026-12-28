"""What the web app and the program send each other, as JSON.

web/src/api-types.ts is made from these models (`make types`), and `make lint` fails while the
two differ.
"""

from __future__ import annotations

from datetime import datetime
from typing import Annotated

from pydantic import BaseModel, ConfigDict, StringConstraints, ValidationError
from starlette.exceptions import HTTPException
from starlette.requests import Request
from starlette.responses import JSONResponse, Response


class Wire(BaseModel):
    # An error never repeats what was sent, which may be a password.
    model_config = ConfigDict(extra="forbid", frozen=True, hide_input_in_errors=True)


Typed = Annotated[str, StringConstraints(max_length=200)]


class LogIn(Wire):
    login: Typed
    password: Typed


class Person(Wire):
    id: int
    name: str


class NewPassword(Wire):
    current: Typed
    new: Typed


class DeviceInfo(Wire):
    id: int
    name: str
    this: bool  # the one that is asking
    last_used_at: datetime


class Devices(Wire):
    devices: list[DeviceInfo]


class DevMode(Wire):
    """What the page is told in dev mode, inside itself. Outside dev mode it is told nothing."""

    logins: list[str]  # the invented people
    password: str  # of all of them
    assistant: bool  # False: there is no key for the model, and nheww is unavailable


class Problem(Wire):
    """Every answer that is not a success. `error` is for the person to read."""

    error: str


async def read[SENT: Wire](request: Request, shape: type[SENT]) -> SENT:
    """The body of a request. Only JSON is taken: a form on another site cannot send it."""
    if request.headers.get("content-type", "").partition(";")[0].strip() != "application/json":
        raise HTTPException(415, "Pedido inválido.")
    try:
        return shape.model_validate_json(await request.body())
    except ValidationError as exc:
        raise HTTPException(422, "Pedido inválido.") from exc


def answer(body: Wire, status: int = 200) -> Response:
    return Response(body.model_dump_json(), status, media_type="application/json")


def problem(status: int, error: str, headers: dict[str, str] | None = None) -> Response:
    return JSONResponse({"error": error}, status, headers)
