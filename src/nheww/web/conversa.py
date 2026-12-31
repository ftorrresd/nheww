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

import asyncio
from collections.abc import AsyncIterator, Awaitable, Callable, Iterator
from contextlib import contextmanager
from datetime import date
from typing import Any, cast

from starlette.exceptions import HTTPException
from starlette.requests import Request
from starlette.responses import Response, StreamingResponse
from starlette.routing import Route

from .. import filing
from ..deletion import NotTheirs, came_of
from ..identity import Identity
from ..models import Attachment, AttachmentKind, Device, Inbound
from ..reactions import is_one_emoji, react
from ..search import Search
from ..search import Span as Matched
from ..store import Store, StoreError, TooLate
from ..text import fmt_money, laid_out, method_shown
from .conferencias import conferencia_shown
from .entries import entry_shown, previsto_shown
from .files import file_shown, harmless
from .metas import saving_shown
from .wire import (
    NOT_TAKEN,
    Around,
    Audio,
    Came,
    Delete,
    Discard,
    Doing,
    File,
    Find,
    Finds,
    Item,
    Lines,
    MergeOffer,
    Mine,
    Newer,
    NewMessage,
    News,
    Opening,
    Opens,
    Page,
    Pending,
    Person,
    PersonDoing,
    PersonReach,
    Question,
    Reach,
    React,
    Reaction,
    Result,
    Span,
    Tap,
    ToDownload,
    Written,
    answer,
    made_at,
    read,
)

# Seconds. Also the longest a quiet feed outlives its device: a password reset by the command on
# the server is noticed here, and no news is sent before looking. The web app gives a feed up
# after a little more than two (web/src/chat.ts).
BEAT = 15.0

# Seconds. A message, a change to one or to the ledger, and nheww's work are told at once. How far people have read
# and who is writing change much more often, and wait until the feed's last event is this old.
PACE = 1.0

# Live feeds of one device; a new one takes the place of the oldest. A browser has 6 connections
# for nheww, all its pages together, and each feed keeps one: this leaves it as many to send and
# load with. And a phone that changes networks leaves a feed behind that looks open for minutes.
DEVICE_FEEDS = 3

PAGE = 50
MINE = 20  # of what one person wrote
LARGEST_OPENING = 1000  # items, for whoever comes back to that many unread


class Feeds:
    """The live feeds that are open."""

    def __init__(self, identity: Identity, store: Store, beat: float, pace: float) -> None:
        self._identity, self._store = identity, store
        self._beat, self._pace = beat, pace
        self._ended = False
        self._open: dict[int, list[object]] = {}  # by device, the oldest first

    def end(self) -> None:
        """nheww is stopping."""
        self._ended = True
        self._store.news.tell()

    async def follow(self, device: Device, after: int) -> AsyncIterator[str]:
        """What happens after a number, for as long as the device is logged in."""
        mine, this = self._open.setdefault(device.id, []), object()
        mine.append(this)
        if len(mine) > DEVICE_FEEDS:
            del mine[0]
            self._store.news.tell()  # it looks, and ends
        try:
            async for news in self._news(device, after, lambda: not self._ended and this in mine):
                yield news
        finally:
            if this in mine:
                mine.remove(this)
            if not mine and self._open.get(device.id) is mine:
                del self._open[device.id]

    async def _news(
        self, device: Device, after: int, wanted: Callable[[], bool]
    ) -> AsyncIterator[str]:
        after = min(after, await self._store.conversa_end())
        news, clock = self._store.news, asyncio.get_running_loop().time
        told: News | None = None
        told_at = 0.0
        while wanted() and await self._identity.connected(device):
            found = await self._store.conversa(after)
            after = found[-1]["changed"] if found else after
            now = News(
                at=after,
                restored=await self._store.job_key("restored") or "",
                working=bool(news.at_work),
                doing=[
                    PersonDoing(person=person, what=what)
                    for person, what in news.doing().items()
                    if person != device.person.id
                ],
                people=[Person(id=p.id, name=p.name) for p in await self._store.people()],
                reached=[PersonReach(**one) for one in await self._store.reached()],
                ledger=self._store.db.ledger,
                now=self._store.db.clock(),
                today=str(self._store.db.today()),
                timezone=self._store.db.timezone,
                **await _shown(self._store, found),
            )
            urgent = (now.working, now.ledger, now.today)
            if told and not found and urgent == (told.working, told.ledger, told.today):
                same = (now.doing, now.reached) == (told.doing, told.reached)
                wait = told_at + (self._beat if same else self._pace) - clock()
                if wait > 0:
                    await news.wait(min(wait, news.next_end()))
                    continue
            yield f"data: {now.model_dump_json()}\n\n"
            # Sending took time: it looks again before it waits.
            told, told_at = now, clock()


# Takes in a message or a tap (Engine.receive): -> its place, or the one of the item that was
# tapped, and False if it was already there.
Receive = Callable[[Inbound], Awaitable[tuple[int, bool]]]


# Deletes a message, given its place and who asks (Engine.withdraw).
Withdraw = Callable[[int, int], None]


def routes(
    store: Store, receive: Receive, withdraw: Withdraw, feeds: Feeds, search: Search
) -> list[Route]:
    async def open_it(request: Request) -> Response:
        # The device may have read on without a connection, and the person on another device.
        reached = [PersonReach(**one) for one in await store.reached()]
        me = request.state.device.person.id
        read = [one.read for one in reached if one.person == me and one.read]
        asked = _number(request, "read", None)
        since = max(read if asked is None else [asked, *read], default=None)
        at = await store.conversa_end()
        items, more = await store.conversa_page(since=since, size=PAGE, most=LARGEST_OPENING)
        return answer(
            Opening(
                **await _shown(store, items),
                before=items[0]["id"] if more else None,
                people=[Person(id=p.id, name=p.name) for p in await store.people()],
                reached=reached,
                at=at,
                restored=await store.job_key("restored") or "",
            )
        )

    async def older(request: Request) -> Response:
        before = _number(request, "before")
        items, more = await store.conversa_page(before=before, size=PAGE, most=PAGE)
        shown = await _shown(store, items)
        return answer(Page(**shown, before=items[0]["id"] if more else None))

    async def newer(request: Request) -> Response:
        after = _number(request, "after")
        items, more = await store.conversa_next(after, PAGE)
        shown = await _shown(store, items)
        return answer(Newer(**shown, after=items[-1]["id"] if more else None))

    async def around(request: Request) -> Response:
        """The way to an old message without everything in between."""
        place = _number(request, "place")
        items, older = await store.conversa_page(before=place + 1, size=PAGE, most=PAGE)
        following, newer = await store.conversa_next(place, PAGE)
        return answer(
            Around(
                **await _shown(store, items + following),
                before=items[0]["id"] if older else None,
                after=following[-1]["id"] if newer else None,
            )
        )

    async def mine(request: Request) -> Response:
        """What this person wrote, without what the others said in between."""
        me = request.state.device.person.id
        found, more = await store.written_by(me, _number(request, "before"), MINE)
        texts = [Written(place=one["id"], text=one["text"]) for one in found]
        return answer(Mine(texts=texts, before=texts[0].place if more else None))

    async def write(request: Request) -> Response:
        """The answer does not wait for nheww, which begins to look at the message after it."""
        sent = await read(request, NewMessage)
        # One that is there already may have files that are not, or not any more.
        known = await store.place_of(Inbound(request.state.device.person.id, key=sent.key))
        if known is not None:
            return await one(known)
        attachments = []
        for file in {file.file: file for file in sent.files}.values():
            found = await store.file(file.file)
            if found is None:
                raise HTTPException(409, "O arquivo não chegou. Envie de novo.")
            attachments.append(
                Attachment(
                    cast(AttachmentKind, found["kind"]),
                    file.file,
                    duration=found["seconds"],
                    name=harmless(file.name, found["format"]),
                    original=file.original,
                    format=found["format"],
                )
            )
        if any(file.kind == "voice" for file in attachments) and (
            len(attachments) > 1 or sent.text.strip()
        ):
            raise HTTPException(422, NOT_TAKEN)  # its words are going to be the text
        # From here on nothing waits, so the files are not erased before the message has them.
        message = Inbound(
            request.state.device.person.id,
            key=sent.key,
            text=sent.text,
            attachments=attachments,
            reply_to=sent.reply_to,
            asked=sent.asked,
            sent_at=made_at(request, store.db.clock()),
        )
        store.news.stopped(message.user_id)
        place, new = await receive(message)
        return await one(place, 201 if new else 200)

    async def one(place: int, status: int = 200) -> Response:
        shown = await _shown(store, [await store.conversa_item(place)])
        return answer(shown["items"][0], status)

    async def tap(request: Request) -> Response:
        """Taken or refused at once: of two people, the first counts."""
        sent = await read(request, Tap)
        person = request.state.device.person.id
        with _refused():
            made = made_at(request, store.db.clock())
            tapped = Inbound(person, button=(sent.question, sent.option), sent_at=made)
            place, _ = await receive(tapped)
        return await one(place)

    async def discard(request: Request) -> Response:
        sent = await read(request, Discard)
        with _refused():
            await store.discard_at(sent.place, request.state.device.person.id)
        return await one(sent.place)

    async def shown(place: int) -> dict[str, Any]:
        """The item at a place, which somebody did something to."""
        found = [item for item in await store.conversa_items([place]) if _visible(item)]
        if not found:
            raise HTTPException(404, "Esta mensagem não está mais na conversa.")
        return found[0]

    async def came(request: Request) -> Response:
        """Asked before the person confirms that a message is to be deleted."""
        place = _number(request, "place")
        with _refused():
            entries, pending, savings = came_of(store, place, request.state.device.person.id)
        return answer(Came(entries=entries, pending=pending, savings=savings))

    async def delete(request: Request) -> Response:
        sent = await read(request, Delete)
        await shown(sent.place)
        with _refused():
            withdraw(sent.place, request.state.device.person.id)
        return await one(sent.place)

    async def reaction(request: Request) -> Response:
        sent = await read(request, React)
        if (await shown(sent.place))["deleted"]:
            raise HTTPException(409, "Esta mensagem foi apagada.")
        if sent.emoji is not None and not is_one_emoji(sent.emoji):
            raise HTTPException(422, "Escolha um emoji só.")
        react(store, sent.place, request.state.device.person.id, sent.emoji)
        return await one(sent.place)

    async def find(request: Request) -> Response:
        sent = await read(request, Find)
        found = await search.find(sent.words, sent.before)
        return answer(
            Finds(
                results=[
                    Result(
                        place=one.place,
                        file=one.file,
                        kind=one.kind,
                        file_kind=one.file_kind,
                        author=Person(id=one.author[0], name=one.author[1]) if one.author else None,
                        at=one.at,
                        title=_spans(one.title),
                        amount=_spans(one.amount),
                        text=_spans(one.text),
                        state=one.state,
                        gone=one.gone,
                    )
                    for one in found.results
                ],
                count=found.count,
                before=found.before,
                words=found.words,
            )
        )

    async def reach(request: Request) -> Response:
        sent = await read(request, Reach)
        person = request.state.device.person.id
        await store.reach(person, delivered=sent.delivered, read=sent.read)
        return Response(status_code=204)

    async def doing(request: Request) -> Response:
        sent = await read(request, Doing)
        store.news.does(request.state.device.person.id, sent.what)
        return Response(status_code=204)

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
        Route("/api/conversa/answer", tap, methods=["POST"]),
        Route("/api/conversa/discard", discard, methods=["POST"]),
        Route("/api/conversa/came", came),
        Route("/api/conversa/delete", delete, methods=["POST"]),
        Route("/api/conversa/react", reaction, methods=["POST"]),
        Route("/api/conversa/reached", reach, methods=["POST"]),
        Route("/api/conversa/doing", doing, methods=["POST"]),
        Route("/api/conversa/older", older),
        Route("/api/conversa/newer", newer),
        Route("/api/conversa/around", around),
        Route("/api/conversa/mine", mine),
        Route("/api/conversa/search", find, methods=["POST"]),
        Route("/api/conversa/live", live),
    ]


def _spans(said: list[Matched]) -> list[Span]:
    return [Span(text=one.text, match=one.match) for one in said]


@contextmanager
def _refused() -> Iterator[None]:
    """409 says that somebody was there before, in words for the person."""
    try:
        yield
    except TooLate as exc:
        raise HTTPException(409, str(exc)) from exc
    except NotTheirs as exc:
        raise HTTPException(403, "Só quem escreveu a mensagem pode apagar.") from exc
    except StoreError as exc:
        raise HTTPException(422, NOT_TAKEN) from exc


def _number(request: Request, name: str, *default: None) -> Any:
    """A number of the conversa's sequence in the address."""
    text = request.query_params.get(name)
    if text is None and default:
        return None
    if text is None or not (text.isascii() and text.isdigit() and len(text) <= 15):
        raise HTTPException(422, NOT_TAKEN)
    return int(text)


async def _shown(store: Store, items: list[dict[str, Any]]) -> dict[str, list[Item]]:
    """The items as the app gets them, with the originals they quote: the fields of a `Piece`."""
    items = [item for item in items if _visible(item)]
    places = {item["id"] for item in items}

    async def originals(of: list[dict[str, Any]]) -> list[dict[str, Any]]:
        wanted = {item["reply_to"] for item in of if _quotes(item)} - places
        found = [item for item in await store.conversa_items(wanted) if _visible(item)]
        places.update(item["id"] for item in found)
        return found

    quoted = await originals(items)
    # An item reads the same wherever it is sent, so one that is quoted says what it quotes too.
    await originals(quoted)
    today = store.db.today()
    return {
        "items": [_item(store, item, places, today) for item in items],
        "quoted": [_item(store, item, places, today) for item in quoted],
    }


def _visible(item: dict[str, Any]) -> bool:
    """What has words, files, and lançamentos, pending ones too. A tap is seen on what was tapped,
    and a question asked again on the line of its pending entry, unless it answers what somebody
    wrote."""
    if item["kind"] == "button" or (item["again"] and item["reply_to"] is None):
        return False
    return bool(
        item["deleted"] or item["text"] or item["entry"] or item["pending"] or item["files"]
    )


def _quotes(item: dict[str, Any]) -> bool:
    """A plain question and its answer stay clean: nheww quotes only what is not right above."""
    return item["reply_to"] is not None and (item["direction"] == "in" or item["interrupted"])


def _item(store: Store, item: dict[str, Any], visible: set[int], today: date) -> Item:
    """`visible`: the originals the app can show. Another one is not quoted."""
    person = item["direction"] == "in"
    text, blocks = (item["text"], []) if person else laid_out(item["text"] or "")
    return Item(
        id=item["id"],
        changed=item["changed"],
        author=Person(id=item["person_id"], name=item["person"]) if person else None,
        by=Person(id=item["person_id"], name=item["person"])
        if (item["kind"] == "entry" and item["key"]) or (item["saving"] and item["saving"].by_hand)
        else None,
        key=item["key"],
        text=text or "",
        blocks=[Lines(first=first, last=last) for first, last in blocks],
        titled=bool(item["titled"]),
        # A question may refer to an entry too. It is no line of it: nothing was done.
        entry=entry_shown(item["entry"], item["marks"], item["receipt"], item["done"])
        if item["entry"] and item["done"]
        else None,
        pending=_pending(item["pending"]) if item["pending"] else None,
        question=_question(item["question"]) if _asks(item) else None,
        merge=MergeOffer(source=item["merge"][0], into=item["merge"][1]) if item["merge"] else None,
        previsto=previsto_shown(item["previsto"], today) if item["previsto"] else None,
        fixo=item["fixo"],
        opens=Opens(of=item["opens"][0], id=item["opens"][1], removing=item["opens"][2])
        if item["opens"]
        else None,
        download=ToDownload(**item["download"]) if item["download"] else None,
        saving=saving_shown(item["saving"]) if item["saving"] else None,
        conferencia=conferencia_shown(store, item["conferencia"]) if item["conferencia"] else None,
        files=_files(item),
        audio=_audio(item),
        quote=item["reply_to"] if _quotes(item) and item["reply_to"] in visible else None,
        deleted=item["deleted"],
        reactions=[
            Reaction(person=Person(id=one["person_id"], name=one["person"]), emoji=one["emoji"])
            for one in item["reactions"]
        ],
        sent_at=item["created_at"],
        message_at=item["message_at"],
    )


def _files(item: dict[str, Any]) -> list[File]:
    return [file_shown(file) for file in item["files"] if file["kind"] != "voice"]


def _audio(item: dict[str, Any]) -> Audio | None:
    for file in item["files"]:
        if file["kind"] == "voice":
            return Audio(seconds=file["seconds"] or 0, state=file["heard"] or "waiting")
    return None


def _asks(item: dict[str, Any]) -> bool:
    """The line of a recorded or discarded one asks nothing more."""
    settled = item["pending"] is not None and item["pending"]["status"] != "open"
    return item["question"] is not None and not settled and bool(item["text"])


def _question(question: dict[str, Any]) -> Question:
    return Question(
        id=question["id"],
        options=question["options"],
        waits=question["status"] == "open",
        answer=question["answer"],
        by=question["by"],
    )


def _pending(pending: dict[str, Any]) -> Pending:
    draft = pending["draft"]
    amount = draft.get("amount")
    return Pending(
        kind=draft.get("kind"),
        amount=fmt_money(amount).removeprefix("R$ ") if amount is not None else None,
        counterparty=draft.get("counterparty"),
        description=draft.get("description"),
        categories=draft.get("categories") or [],
        category=filing.said(draft.get("categories") or ()),
        method=method_shown(draft),
        date=None if draft.get("days") else draft["date"],
        person=pending["person"],
        discarded_by=pending["settled_by"] if pending["status"] == "discarded" else None,
    )
