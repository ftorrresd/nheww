"""A conferência over HTTP: what its item in the conversa and its page show, and what a person does with
one: "Pode conferir", "Encerrar", and throwing away what an extrato has and they want no lançamento of. A doubt is
completed with the form of every lançamento (entries.py). The rest goes on by itself (../reconciling.py).

Of two people who tap at the same time, or one who taps twice, the first counts and the second is shown how it is.
"""

from __future__ import annotations

from collections.abc import Awaitable, Callable
from decimal import Decimal
from typing import Any

from starlette.exceptions import HTTPException
from starlette.requests import Request
from starlette.responses import Response
from starlette.routing import Route

from .. import conferencias
from ..reconciling import MOVES, Reconciling, Settled
from ..store import Store
from ..text import fmt_cents
from .entries import entry_shown
from .wire import (
    ConferenciaBehind,
    ConferenciaShown,
    Doubt,
    Entry,
    ExtratoShown,
    MovimentoShown,
    Was,
    answer,
)

GONE = "Esta conferência não existe mais."
NO_DOUBT = "Esta movimentação não está mais por responder."
LIMIT = "Já cheguei ao meu limite de hoje. Toque em “Pode conferir” de novo amanhã, por favor."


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
        right=one.came["right"],
        corrected=one.came["corrected"],
        added=one.came["added"],
        waits=one.came["waits"],
        out=one.came["out"],
    )


def _was(one: conferencias.Seen) -> Was | None:
    if one.came != "corrected":
        return None
    amount = one.before.get("amount")
    return Was(
        amount=None if amount is None else fmt_cents(int(Decimal(str(amount)) * 100)),
        date=one.before.get("date"),
    )


def routes(store: Store, over_the_limit: Callable[[], Awaitable[bool]]) -> list[Route]:
    kept, reconciling, db = conferencias.Conferencias(store), Reconciling(store), store.db

    def the(number: int) -> conferencias.Conferencia:
        try:
            return conferencias.one(db, number if number <= 10**15 else 0)
        except conferencias.Gone as exc:
            raise HTTPException(404, GONE) from exc

    async def look(request: Request) -> Response:
        found = the(request.path_params["id"])
        there = conferencias.movimentos(db, found.id)
        doubts = {one.id: one for one in conferencias.all_waiting(db, found.id)}
        numbers = {m.entry for m in there if m.entry}
        numbers |= {number for one in doubts.values() for number in one.may_be}
        entries = {e["id"]: e for e in store.entries(numbers)}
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
                        came=one.came,
                        was=_was(one),
                        doubt=_doubt(doubts[one.doubt], shown) if one.doubt in doubts else None,
                    )
                    for one in there
                ],
            )
        )

    def does(what: Callable[..., Any], *more: Callable[[Request], int]) -> Any:
        async def done(request: Request) -> Response:
            found = the(request.path_params["id"])
            number = found.id
            # Looked at here alone: one that has begun goes on to its end.
            if what == kept.begin and found.step == "collecting" and await over_the_limit():
                raise HTTPException(429, LIMIT)
            what(number, *(each(request) for each in more))
            return answer(conferencia_shown(the(number)))

        return done

    async def discard(request: Request) -> Response:
        number = request.path_params["id"]
        try:
            of = conferencias.waiting(db, number if number <= 10**15 else 0).conferencia
            reconciling.discard(number, _person(request))
        except conferencias.Gone as exc:
            raise HTTPException(404, NO_DOUBT) from exc
        except Settled as exc:
            raise HTTPException(409, NO_DOUBT) from exc
        return answer(conferencia_shown(the(of)))

    return [
        Route("/api/conferencias/doubts/{id:int}/discard", discard, methods=["POST"]),
        Route("/api/conferencias/{id:int}", look, methods=["GET"]),
        Route("/api/conferencias/{id:int}/begin", does(kept.begin), methods=["POST"]),
        Route("/api/conferencias/{id:int}/end", does(kept.end, _person), methods=["POST"]),
    ]


def _doubt(one: conferencias.Waiting, shown: dict[int, Entry]) -> Doubt:
    return Doubt(
        id=one.id,
        why=one.why,
        kind="transfer" if one.why in MOVES else "income" if one.cents > 0 else "expense",
        counterparty=one.counterparty,
        method=one.method,
        conta=one.conta,
        may_be=[shown[number] for number in one.may_be if number in shown],
    )


def _person(request: Request) -> int:
    return request.state.device.person.id
