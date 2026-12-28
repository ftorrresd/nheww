"""The conversa over HTTP: what people write, what was said before, and the live feed.

A device opens the conversa with its last messages and the number of the latest change (`at`).
Then it keeps a feed open that tells it everything after that number, and after losing it, asks
for one again from the last number it has. So nothing is missed, and nothing comes twice.

The feed is a stream of server-sent events, each of them a `News`. The first comes at once: the
device knows that it is connected, and whether it is behind. While nothing happens there is an
empty one every BEAT seconds: proxies do not take the connection for a dead one, and a device
that hears nothing for longer knows that it lost it.
"""

from __future__ import annotations

from collections.abc import AsyncIterator, Iterable
from typing import Any

from starlette.exceptions import HTTPException
from starlette.requests import Request
from starlette.responses import Response, StreamingResponse
from starlette.routing import Route

from ..identity import Identity
from ..models import Device, Inbound
from ..store import Store
from ..text import to_plain
from .wire import Item, NewMessage, News, Opening, Page, Person, answer, read

# Seconds. Also the longest a quiet feed outlives its device: a password reset by the command on
# the server is noticed here, and no news is sent before looking. The web app gives a feed up
# after a little more than two (web/src/chat.ts).
BEAT = 15.0

PAGE = 50
LARGEST_OPENING = 1000  # items, for whoever comes back to that many unread


class Feeds:
    """The live feeds that are open."""

    def __init__(self, identity: Identity, store: Store, beat: float) -> None:
        self._identity, self._store, self._beat = identity, store, beat
        self._ended = False

    def end(self) -> None:
        """nheww is stopping."""
        self._ended = True
        self._store.news.tell()

    async def follow(self, device: Device, after: int) -> AsyncIterator[str]:
        """What happens after a number, for as long as the device is logged in."""
        after = min(after, await self._store.conversa_end())
        while not self._ended and await self._identity.connected(device):
            found = await self._store.conversa(after)
            after = found[-1]["changed"] if found else after
            yield f"data: {News(at=after, items=_shown(found)).model_dump_json()}\n\n"
            # Sending took time: only what is still up to date waits.
            if not self._ended and await self._store.conversa_end() == after:
                await self._store.news.wait(self._beat)


def routes(store: Store, feeds: Feeds) -> list[Route]:
    async def open_it(request: Request) -> Response:
        since = _number(request, "read", None)
        at = await store.conversa_end()
        items, more = await store.conversa_page(since=since, size=PAGE, most=LARGEST_OPENING)
        return answer(
            Opening(
                items=_shown(items),
                before=items[0]["id"] if more else None,
                people=[Person(id=p.id, name=p.name) for p in await store.people()],
                at=at,
            )
        )

    async def older(request: Request) -> Response:
        before = _number(request, "before")
        items, more = await store.conversa_page(before=before, size=PAGE, most=PAGE)
        return answer(Page(items=_shown(items), before=items[0]["id"] if more else None))

    async def write(request: Request) -> Response:
        """nheww is not in the conversa yet, so the message goes into no queue: one that did
        would be worked on at the next start, and paid for. #9 has it `receive`d instead."""
        sent = await read(request, NewMessage)
        message = Inbound(request.state.device.person.id, key=sent.key, text=sent.text)
        place, new = await store.write(message)
        [item] = _shown([await store.conversa_item(place)])
        return answer(item, 201 if new else 200)

    async def live(request: Request) -> Response:
        after = _number(request, "after")
        return StreamingResponse(
            feeds.follow(request.state.device, after),
            media_type="text/event-stream",
            headers={"x-accel-buffering": "no"},  # nginx would keep it to itself for a while
        )

    return [
        Route("/api/conversa", open_it, methods=["GET"]),
        Route("/api/conversa", write, methods=["POST"]),
        Route("/api/conversa/older", older),
        Route("/api/conversa/live", live),
    ]


def _number(request: Request, name: str, *default: None) -> Any:
    """A number of the conversa's sequence in the address."""
    text = request.query_params.get(name)
    if text is None and default:
        return None
    if text is None or not (text.isascii() and text.isdigit() and len(text) <= 15):
        raise HTTPException(422, "Pedido inválido.")
    return int(text)


def _shown(items: Iterable[dict[str, Any]]) -> list[Item]:
    """The items as the app gets them: what has words. Lançamentos, questions with their answers
    and files are shown by the tickets that bring them (#9, #10, #12)."""
    return [
        Item(
            id=item["id"],
            changed=item["changed"],
            author=(
                Person(id=item["person_id"], name=item["person"])
                if item["direction"] == "in"
                else None
            ),
            key=item["key"],
            text=item["text"] if item["direction"] == "in" else to_plain(item["text"]),
            sent_at=item["created_at"],
        )
        for item in items
        if item["text"]
    ]
