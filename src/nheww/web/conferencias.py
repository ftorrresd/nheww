"""A conferência over HTTP: what its item in the conversa and its page show, and the two things a person does with
one: "Pode conferir" and "Encerrar". Everything else about it is in ../conferencias.py, which goes on by itself.

Of two people who tap at the same time, or one who taps twice, the first counts and the second is shown how it is.
"""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

from starlette.exceptions import HTTPException
from starlette.requests import Request
from starlette.responses import Response
from starlette.routing import Route

from .. import conferencias
from ..store import Store
from ..text import fmt_cents
from .entries import entry_shown
from .wire import ConferenciaBehind, ConferenciaShown, ExtratoShown, MovimentoShown, answer

GONE = "Esta conferência não existe mais."


def conferencia_shown(one: conferencias.Conferencia) -> ConferenciaShown:
    return ConferenciaShown(
        id=one.id,
        step=one.step,
        ended_by=one.ended_by,
        extratos=[
            ExtratoShown(
                conta=each.name,
                first=str(each.first),
                last=str(each.last),
                count=each.count,
                off=None if each.off is None else fmt_cents(each.off),
                unread=each.unread,
            )
            for each in one.extratos
        ],
        count=one.count,
        right=one.right,
    )


def routes(store: Store) -> list[Route]:
    kept, db = conferencias.Conferencias(store), store.db

    def the(number: int) -> conferencias.Conferencia:
        try:
            return conferencias.one(db, number if number <= 10**15 else 0)
        except conferencias.Gone as exc:
            raise HTTPException(404, GONE) from exc

    async def look(request: Request) -> Response:
        found = the(request.path_params["id"])
        there = conferencias.movimentos(db, found.id)
        entries = {e["id"]: e for e in store.entries({m.entry for m in there if m.entry})}
        marks = await store.marks(entries)
        shown = {
            number: entry_shown(entry, marks[number], await store.receipt(entry), None)
            for number, entry in entries.items()
        }
        return answer(
            ConferenciaBehind(
                ledger=db.ledger,
                today=str(db.today()),
                place=found.place,
                conferencia=conferencia_shown(found),
                movimentos=[
                    MovimentoShown(
                        number=one.id,
                        date=str(one.day),
                        amount=fmt_cents(abs(one.cents)),
                        way="in" if one.cents > 0 else "out",
                        text=one.text,
                        entry=shown[one.entry] if one.entry else None,
                    )
                    for one in there
                ],
            )
        )

    def does(what: Callable[..., Any], *more: Callable[[Request], int]) -> Any:
        async def done(request: Request) -> Response:
            number = the(request.path_params["id"]).id
            what(number, *(each(request) for each in more))
            return answer(conferencia_shown(the(number)))

        return done

    return [
        Route("/api/conferencias/{id:int}", look, methods=["GET"]),
        Route("/api/conferencias/{id:int}/begin", does(kept.begin), methods=["POST"]),
        Route("/api/conferencias/{id:int}/end", does(kept.end, _person), methods=["POST"]),
    ]


def _person(request: Request) -> int:
    return request.state.device.person.id
