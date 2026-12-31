"""The relatórios over HTTP: what a person does with one. The rules are in ../relatorios.py. Every answer to a change is
the list as it is then.

As with a lançamento (entries.py), whoever changes one sends the `revision` they were looking at. If somebody changed it
meanwhile nothing is done, and the answer (409, `RelatorioOutdated`) is how it is now.
"""

from __future__ import annotations

import logging
from collections.abc import Awaitable, Callable
from typing import Any, Protocol

from starlette.exceptions import HTTPException
from starlette.requests import Request
from starlette.responses import Response
from starlette.routing import Route

from .. import relatorios
from ..llm import OutOfCredits
from ..models import User
from ..relatorios import MOST, SUGGESTED, When
from ..store import Store
from ..text import laid_out
from .wire import (
    Lines,
    NewRelatorio,
    RelatorioChange,
    RelatorioOutdated,
    Relatorios,
    RelatorioSaid,
    RelatorioSeen,
    RelatorioShown,
    RelatorioSuggested,
    RelatorioTried,
    Unfit,
    answer,
    read,
)

log = logging.getLogger(__name__)

GONE = "Este relatório não está mais na lista."
CHANGED = "Este relatório mudou enquanto você olhava. Confira como ficou."
NO_NAME = "Dê um nome para o relatório."
NO_TEXT = "Escreva o que o nheww deve contar."
TAKEN = "Já existe um relatório com esse nome."
NO_DAY = "Escolha o dia."
FULL = f"Já são {MOST} relatórios ativos, que é o máximo. Pause ou remova um deles antes."
LIMIT = "Já cheguei ao meu limite de hoje. Teste de novo amanhã, por favor."
NO_CREDITS = "Estou sem créditos agora. Teste de novo quando alguém colocar mais."
NO_ANSWER = "Não consegui testar agora. Tente de novo daqui a pouco."


class Try(Protocol):
    """Engine.try_relatorio."""

    def __call__(self, asks: str, when: When, person: User) -> Awaitable[str]: ...


def routes(store: Store, over_the_limit: Callable[[], Awaitable[bool]], try_it: Try) -> list[Route]:
    kept, db = relatorios.Relatorios(store), store.db

    def shown(one: relatorios.Relatorio) -> RelatorioShown:
        return RelatorioShown(
            id=one.id,
            revision=one.revision,
            name=one.name,
            text=one.asks,
            every=one.when.every,
            day=one.when.day,
            time=one.when.hour,
            paused=one.paused,
            next=kept.next(one),
            created_by=one.created_by,
            changed_by=one.changed_by,
        )

    def listed() -> Response:
        return answer(
            Relatorios(
                ledger=db.ledger,
                today=str(db.today()),
                relatorios=[shown(one) for one in kept.all()],
                most=MOST,
                suggested=[
                    RelatorioSuggested(every=every, day=day, time=hour)
                    for every, (day, hour) in SUGGESTED.items()
                ],
            )
        )

    def attempt(what: Callable[..., Any], *args: Any, **more: Any) -> Response:
        """Do it, or say why not."""
        try:
            what(*args, **more)
        except relatorios.Changed:
            now = shown(kept.one(args[0]))
            return answer(RelatorioOutdated(error=CHANGED, relatorio=now), 409)
        except relatorios.Gone as exc:
            raise HTTPException(404, GONE) from exc
        except relatorios.NoName:
            return answer(Unfit(field="name", error=NO_NAME), 422)
        except relatorios.NameTaken:
            return answer(Unfit(field="name", error=TAKEN), 422)
        except relatorios.NoText:
            return answer(Unfit(field="text", error=NO_TEXT), 422)
        except relatorios.TooMany as exc:
            raise HTTPException(422, FULL) from exc
        return listed()

    async def look(request: Request) -> Response:
        return listed()

    async def create(request: Request) -> Response:
        sent = await read(request, NewRelatorio)
        try:
            when = When.of(sent.every, sent.day, sent.time)
        except relatorios.NoSuchDay:
            return answer(Unfit(field="day", error=NO_DAY), 422)
        return attempt(kept.create, sent.name, sent.text, when, _person(request).id)

    async def change(request: Request) -> Response:
        sent, when = await read(request, RelatorioChange), None
        if sent.every is not None:
            try:
                when = When.of(sent.every, sent.day, sent.time)
            except relatorios.NoSuchDay:
                return answer(Unfit(field="day", error=NO_DAY), 422)
        return attempt(
            kept.change,
            request.path_params["id"],
            sent.revision,
            _person(request).id,
            name=sent.name,
            asks=sent.text,
            when=when,
            paused=sent.paused,
        )

    async def remove(request: Request) -> Response:
        sent = await read(request, RelatorioSeen)
        return attempt(kept.remove, request.path_params["id"], sent.revision, _person(request).id)

    async def trial(request: Request) -> Response:
        """It is answered when nheww has written it: seconds, or a minute."""
        sent = await read(request, RelatorioTried)
        if not sent.text:
            return answer(Unfit(field="text", error=NO_TEXT), 422)
        if await over_the_limit():
            raise HTTPException(429, LIMIT)
        try:
            said = await try_it(sent.text, When.of(sent.every), _person(request))
        except OutOfCredits as exc:
            raise HTTPException(503, NO_CREDITS) from exc
        except Exception as exc:
            log.warning("a relatório could not be tried: %s", type(exc).__name__)
            raise HTTPException(503, NO_ANSWER) from exc
        text, blocks = laid_out(said)
        spans = [Lines(first=first, last=last) for first, last in blocks]
        return answer(RelatorioSaid(text=text, blocks=spans))

    return [
        Route("/api/relatorios", look, methods=["GET"]),
        Route("/api/relatorios", create, methods=["POST"]),
        Route("/api/relatorios/try", trial, methods=["POST"]),
        Route("/api/relatorios/{id:int}", change, methods=["PATCH"]),
        Route("/api/relatorios/{id:int}/remove", remove, methods=["POST"]),
    ]


def _person(request: Request) -> User:
    return request.state.device.person
