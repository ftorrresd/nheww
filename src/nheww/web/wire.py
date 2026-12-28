"""What the web app and the program send each other, as JSON.

web/src/api-types.ts is made from these models (`make types`), and `make lint` fails while the
two differ.
"""

from __future__ import annotations

from datetime import datetime
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, StringConstraints, ValidationError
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


# Any text this long fits LARGEST_BODY (app.py), whatever it is made of. The web app has the same
# number (web/src/writing.tsx).
LONGEST_MESSAGE = 10_000


class NewMessage(Wire):
    # Made on the device: a message sent again with the same one is the same message.
    key: Annotated[str, StringConstraints(pattern=r"^[A-Za-z0-9_-]{8,64}$")]
    text: Annotated[str, StringConstraints(max_length=LONGEST_MESSAGE, pattern=r"\S")]
    # The place of the item it replies to.
    reply_to: Annotated[int, Field(strict=True, ge=1, le=10**15)] | None = None


class Entry(Wire):
    """A lançamento, as the ledger has it now. Its line shows it; every word is for the person."""

    number: int
    kind: Literal["expense", "income", "transfer"]
    amount: str  # "1.234,56", in reais
    counterparty: str
    category: str | None
    method: str | None  # "Crédito em 3x"; None: nobody said
    date: str  # "2026-12-01", the household's
    person: str | None  # who paid or received
    excluded: bool
    done: Literal["registrado", "atualizado", "restaurado"]  # what this item tells of it


class Question(Wire):
    """What nheww asked, in the `text` of its item."""

    id: int
    options: list[str]  # ready answers, to tap
    waits: bool  # it can be answered, by anyone
    answer: str | None
    by: str | None  # who answered


class Pending(Wire):
    """What is known of a lançamento that cannot be recorded yet, because a detail is missing."""

    kind: Literal["expense", "income", "transfer"] | None
    amount: str | None  # as in Entry, like the rest
    counterparty: str | None
    description: str | None
    category: str | None
    method: str | None
    date: str
    person: str | None
    discarded_by: str | None  # who gave it up; None: it waits


class Item(Wire):
    """One item of the conversa. `id` is its place, and `changed` the number of its latest
    change, from the same count. The line of a lançamento has its `entry`, and no `text`. The
    line of a pending one has `pending`, its question and that one's `text`, and has the `entry`
    instead once it is recorded."""

    id: int
    changed: int
    author: Person | None  # None is nheww
    key: str | None  # the one its author's device gave it
    text: str
    entry: Entry | None
    pending: Pending | None
    question: Question | None
    quote: int | None  # the place of the item shown above it, which it replies to
    sent_at: datetime


class Tap(Wire):
    """An answer chosen among the options of a question."""

    question: Annotated[int, Field(strict=True, ge=1, le=10**15)]
    option: Annotated[int, Field(strict=True, ge=0, le=100)]  # counted from 0


class Discard(Wire):
    """A person gives up a pending entry."""

    place: Annotated[int, Field(strict=True, ge=1, le=10**15)]  # of its line


class Piece(Wire):
    """Some of the conversa. What a quote shows is read from the original, which may be far from
    the reply: `quoted` are the originals of `items` that are not among them."""

    items: list[Item]
    quoted: list[Item]


class Newer(Piece):
    after: int | None  # what to ask for to get the page after this one; None: there is none


class Page(Piece):  # by place
    before: int | None  # what to ask for to get the page before this one; None: there is none


class Around(Page, Newer):
    """An item with the ones before and after it."""


class Opening(Page):
    people: list[Person]
    at: int  # the number of the latest change: the live feed goes on from it


class News(Piece):
    """One event of the live feed. `items` were added or changed, and with them the device is at
    `at`. One with a lower `at` than the device's own says that the conversa is another one (a
    copy of the database was restored): it has to be opened again."""

    at: int
    working: bool  # nheww is working on somebody's message at this moment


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
