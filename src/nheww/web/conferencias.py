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

from .. import conferencias, formats, reading
from ..reconciling import MOVES, Reconciling, Settled
from ..store import Store
from ..text import fmt_cents
from .entries import entry_shown
from .wire import (
    Choice,
    ConferenciaBehind,
    ConferenciaShown,
    Doubt,
    Entry,
    ExtratoRead,
    ExtratoShown,
    IsExtrato,
    IsOf,
    Missed,
    MovimentoShown,
    Was,
    answer,
    read,
)

GONE = "Esta conferência não existe mais."
BEGUN = "Esta conferência já começou. Se não quiser continuar, encerre."
UNREAD = "Ainda estou lendo este extrato, ou falta responder uma pergunta sobre ele."
ANSWERED = "Alguém já respondeu."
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
                closing=None if not each.off else fmt_cents(each.closing or 0),
                comes_to=None if not each.off else fmt_cents((each.closing or 0) - each.off),
                unread=each.unread,
                missed=[Missed(says=m["says"], lines=m["lines"]) for m in each.missed],
            )
            for each in one.extratos
        ],
        readings=[
            ExtratoRead(
                id=each.attachment,
                file=each.name or formats.one(each.kind, each.format).partition(" ")[2],
                asks="is_one" if not each.sure else "conta" if each.may_be else None,
                contas=[Choice(id=number, name=name) for number, name in each.may_be],
                conta=each.conta,
                again=each.again,
                lines=each.lines,
                done=each.done,
                read=each.read,
            )
            for each in one.readings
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


def routes(
    store: Store,
    over_the_limit: Callable[[], Awaitable[bool]],
    is_extrato: Callable[[int, bool], None],
    is_of: Callable[[int, int | None], None],
) -> list[Route]:
    """The last two: what a person says of an extrato that is being read (Engine)."""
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
                        left_out=one.left_out,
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
            try:
                what(number, *(each(request) for each in more))
            except conferencias.Unread as exc:
                raise HTTPException(409, UNREAD) from exc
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

    async def throw_away(request: Request) -> Response:
        """All of it. -> nothing: its item says who did."""
        try:
            kept.discard(the(request.path_params["id"]).id, request.state.device.person.name)
        except conferencias.Begun as exc:
            raise HTTPException(409, BEGUN) from exc
        return Response(status_code=204)

    def says(what: Callable[[int, Any], None], given: type[IsExtrato | IsOf]) -> Any:
        """The answer to what nheww asks about a file. -> nothing: its item in the conversa says how it is."""

        async def done(request: Request) -> Response:
            said = await read(request, given)
            number = request.path_params["id"]
            try:
                what(number if number <= 10**15 else 0, said.answer)
            except conferencias.Gone as exc:
                raise HTTPException(404, GONE) from exc
            except reading.Settled as exc:
                raise HTTPException(409, ANSWERED) from exc
            return Response(status_code=204)

        return done

    return [
        Route(
            "/api/conferencias/files/{id:int}/is-extrato",
            says(is_extrato, IsExtrato),
            methods=["POST"],
        ),
        Route("/api/conferencias/files/{id:int}/conta", says(is_of, IsOf), methods=["POST"]),
        Route("/api/conferencias/{id:int}/discard", throw_away, methods=["POST"]),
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
