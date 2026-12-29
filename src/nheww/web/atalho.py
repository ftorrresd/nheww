"""The atalho: files that a person shares from the other apps of an iPhone.

An iPhone does not offer web apps in its share list, so each person builds a shortcut of Apple's app,
Atalhos, which sends the file here as a form, with a code that nheww made for them. The code says whose
message it is and opens this one address (guard.py). Nothing can be read with it.

A file becomes a message of its own, by the same way as one from the app: files.py takes it in or says
why not, and the engine receives the message. The answer is text, which the shortcut shows as it is:
people read it over the app they shared from, without nheww on the screen.
"""

from __future__ import annotations

import logging
import uuid
from collections import Counter
from collections.abc import AsyncIterator
from datetime import timedelta
from typing import cast

from starlette.requests import ClientDisconnect, Request
from starlette.responses import Response
from starlette.routing import Route

from ..files import Kept, KeptFiles, Refused
from ..formats import TOO_LARGE
from ..identity import Identity
from ..models import Atalho, Attachment, AttachmentKind, Inbound
from ..store import Store
from ..text import shortened
from .conversa import Receive
from .files import UNLIMITED, harmless, printable
from .form import NoForm, Part, parts
from .guard import NO_ATALHO
from .wire import LONGEST_MESSAGE, AtalhoInfo, AtalhoShown, NewAtalho, answer, told

log = logging.getLogger(__name__)

ADDRESS = "/atalho"  # as in the Caddyfile and web/src/atalho.tsx
FROM_THE_IPHONE = ("POST", ADDRESS)

A_DAY = 30  # files of one atalho, by the casa's clock
AT_ONCE = 4  # requests of one atalho; the shortcut sends one after the other
TEXT = "texto"  # the field with the words; any other has a file

# What is read and forgotten of a request that is refused: an iPhone that is cut off while it sends
# may show an error of its own and not the reason. Only with a code that is worth something. The
# proxy lets no more through (Caddyfile).
MOST_READ = 64 * 1024 * 1024

RECEIVED = "Recebido"
# The same file with the same words within AGAIN is the same message, and this says so. The iPhone may send a
# request again by itself, people share again after an error, and Atalhos was seen sending the first of
# several photos every time (docs/DESIGN.md): then it is how the person knows that the others did not come.
ALREADY = "Já recebi este arquivo agora há pouco."
AGAIN = timedelta(minutes=10)
NO_FILE = (
    "Não recebi nenhum arquivo. Compartilhe uma foto ou um documento. "
    "Se já era um, confira os passos do atalho em Sua conta, no nheww."
)
TOO_MANY = f"Você já enviou {A_DAY} arquivos pelo atalho hoje, o máximo por dia. Envie este pelo app do nheww."
TOO_LONG = "O texto ficou comprido demais. Compartilhe de novo com um texto menor."
ONE_BY_ONE = "Ainda estou recebendo outros arquivos seus. Compartilhe este de novo daqui a pouco."
WENT_WRONG = "Deu um problema no nheww. Compartilhe de novo daqui a pouco."
# By Refused.why. These name the app, where the same reason in the conversa does not have to.
ELSEWHERE = {
    "audio": "Não escuto áudios de outros apps. Abra o nheww e grave pelo microfone, ou escreva.",
}


class _Body:
    """What the iPhone sends, counted. `rest` reads what is left, so that it hears the answer."""

    def __init__(self, request: Request) -> None:
        self._stream, self._read = request.stream(), 0

    def __aiter__(self) -> AsyncIterator[bytes]:
        return self

    async def __anext__(self) -> bytes:
        piece = await anext(self._stream)
        self._read += len(piece)
        if self._read > MOST_READ:
            raise Refused(413, TOO_LARGE)
        return piece

    async def rest(self) -> None:
        try:
            async for _ in self:
                pass
        except Refused:
            pass


def routes(identity: Identity, store: Store, files: KeptFiles, receive: Receive) -> list[Route]:
    inside: Counter[int] = Counter()

    async def share(request: Request) -> Response:
        atalho = cast(Atalho, request.state.atalho)
        length = request.headers.get("content-length", "")
        if length.isdigit() and int(length) > MOST_READ:
            return told(413, TOO_LARGE)
        body = _Body(request)
        if inside[atalho.id] >= AT_ONCE:
            return told(429, ONE_BY_ONE)
        inside[atalho.id] += 1
        try:
            return await take(request, body, atalho)
        except Refused as exc:
            await body.rest()
            return told(exc.status, str(exc))
        except NoForm:
            await body.rest()
            return told(400, NO_FILE)
        except ClientDisconnect:
            raise
        except Exception:
            log.exception("could not take in what came through an atalho")
            return told(500, WENT_WRONG)
        finally:
            inside[atalho.id] -= 1
            if not inside[atalho.id]:
                del inside[atalho.id]

    async def take(request: Request, body: _Body, atalho: Atalho) -> Response:
        # After the 30th nothing is written down, unless it may be one of them again, which is known once it was read.
        since = store.db.clock() - AGAIN
        if await over(atalho) and not await store.may_come_again(atalho.person.id, since):
            raise Refused(429, TOO_MANY)
        kept: list[tuple[Kept, str | None]] = []
        try:
            return await into_messages(request, body, atalho, kept)
        finally:  # what no message has goes, however this ended
            for file, _ in kept:
                await files.release(file.file)

    async def into_messages(
        request: Request, body: _Body, atalho: Atalho, kept: list[tuple[Kept, str | None]]
    ) -> Response:
        text = ""
        async for part in sent(request, body):
            if part.name.strip().casefold() == TEXT:
                text = await words(part)
                continue
            if len(kept) == A_DAY:
                raise Refused(429, TOO_MANY)
            try:
                file = await files.receive(part.content, chosen=True, unsure=True)
            except Refused as exc:
                why = ELSEWHERE.get(exc.why or "", str(exc))
                raise Refused(exc.status, f"{not_taken(part.filename)} {why}") from exc
            kept.append((file, part.filename))
        if not kept:
            raise Refused(422, NO_FILE)
        # From here on nothing waits: neither the files, nor the code, nor what came through it today is
        # another one when the message is there.
        now = await identity.atalho_of(atalho.person)
        if now is None or now.id != atalho.id:
            raise Refused(401, NO_ATALHO)
        answers = []
        for file, name in kept:
            since = store.db.clock() - AGAIN
            if await store.came_again(atalho.person.id, file.original, text, since):
                answers.append(ALREADY)
                continue
            if await over(atalho):
                raise Refused(429, TOO_MANY)
            attachment = Attachment(
                cast(AttachmentKind, file.kind),
                file.file,
                name=harmless(name, file.format),
                original=file.original,
                format=file.format,
            )
            await receive(
                Inbound(
                    atalho.person.id,
                    key=f"atalho-{uuid.uuid4().hex}",
                    text=text,
                    attachments=[attachment],
                    atalho=atalho.id,
                )
            )
            answers.append(RECEIVED)
        return told(200, "\n".join(answers))

    async def over(atalho: Atalho) -> bool:
        now = store.db.clock().astimezone(store.tz)
        midnight = now.replace(hour=0, minute=0, second=0, microsecond=0)
        return await store.came_through(atalho.id, midnight) >= A_DAY

    async def shown(request: Request) -> Response:
        found = await identity.atalho_of(request.state.device.person)
        info = AtalhoInfo(made_at=found.made_at, last_used_at=found.last_used_at) if found else None
        return answer(AtalhoShown(atalho=info))

    async def make(request: Request) -> Response:
        return answer(NewAtalho(code=await identity.make_atalho(request.state.device.person)), 201)

    async def cancel(request: Request) -> Response:
        """One that is gone already is what the person asked for."""
        await identity.cancel_atalho(request.state.device.person)
        return Response(status_code=204)

    return [
        Route(ADDRESS, share, methods=["POST"], max_body_size=UNLIMITED),  # it counts by itself
        Route("/api/atalho", shown, methods=["GET"]),
        Route("/api/atalho", make, methods=["POST"]),
        Route("/api/atalho", cancel, methods=["DELETE"]),
    ]


async def sent(request: Request, body: _Body) -> AsyncIterator[Part]:
    """The parts of a form, which is what the steps for people make. Or the bare file, with its name and the text
    in the address (`nome`, `texto`): Atalhos was seen sending the first of several photos every time with a
    form, and never like this. Raises NoForm."""
    kind = request.headers.get("content-type", "").partition(";")[0].strip().lower()
    if kind == "multipart/form-data":
        async for part in parts(body, request.headers["content-type"]):
            yield part
    elif kind == "application/x-www-form-urlencoded":  # a form without any file
        raise NoForm
    else:
        yield Part(TEXT, None, _bytes(request.query_params.get(TEXT, "")))
        yield Part("arquivo", request.query_params.get("nome"), body)


async def _bytes(text: str) -> AsyncIterator[bytes]:
    yield text.encode("utf-8", "replace")


async def words(part: Part) -> str:
    data = b""
    async for piece in part.content:
        data += piece
        if len(data) > 4 * LONGEST_MESSAGE:  # bytes; a letter has at most 4
            raise Refused(422, TOO_LONG)
    text = data.decode("utf-8", "replace").replace("\r\n", "\n")
    if len(text) > LONGEST_MESSAGE:
        raise Refused(422, TOO_LONG)
    return text


def not_taken(name: str | None) -> str:
    called = shortened(printable(name or ""), 60)
    return f"Não recebi “{called}”." if called else "Não recebi o arquivo."
