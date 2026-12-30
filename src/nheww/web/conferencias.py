"""A conferência over HTTP: what its item in the conversa and its page show, and what a person does with
one: "Pode conferir", "Encerrar", "Desfazer conferência" (../undoing.py), and answering what it asks, with a tap or in their own words. A doubt can also be
completed with the form of every lançamento (entries.py). The rest goes on by itself (../reconciling.py).

Of two people who tap at the same time the first counts. Whoever answers a question after somebody else is told who was first (409), and one
who sends the same twice has done it once.
"""

from __future__ import annotations

import logging
from collections.abc import Awaitable, Callable
from decimal import Decimal
from typing import Any, Protocol

from starlette.exceptions import HTTPException
from starlette.requests import Request
from starlette.responses import Response
from starlette.routing import Route

from .. import conferencias, formats, metas, reading, undoing, yields
from ..engine import NotClear
from ..llm import OutOfCredits
from ..models import User
from ..questions import Asking, Question
from ..reconciling import MOVES, Answered, NotOffered, Reconciling, Settled
from ..store import Store
from ..text import fmt_cents, fmt_money
from .entries import entry_shown
from .metas import saving_shown
from .wire import (
    AnswerDone,
    AnswerOffered,
    AnswerTapped,
    AnswerWritten,
    Choice,
    ConferenciaAsks,
    ConferenciaBehind,
    ConferenciaQuestion,
    ConferenciaShown,
    Doubt,
    Entry,
    ExtratoRead,
    ExtratoShown,
    IsExtrato,
    IsOf,
    Missed,
    MovimentoShown,
    Stayed,
    Undoing,
    Was,
    YieldsOf,
    answer,
    read,
)

log = logging.getLogger(__name__)

GONE = "Esta conferência não existe mais."
BEGUN = "Esta conferência já começou. Se não quiser continuar, encerre."
UNREAD = "Ainda estou lendo este extrato, ou falta responder uma pergunta sobre ele."
ANSWERED = "Alguém já respondeu."
NO_DOUBT = "Esta movimentação não está mais por responder."
TOO_LATE = "Já passaram os 30 dias para desfazer esta conferência."
LIMIT = "Já cheguei ao meu limite de hoje. Toque em “Pode conferir” de novo amanhã, por favor."

TAKEN = "{} já respondeu esta pergunta."
CHANGED = "Esta resposta não serve mais. Veja como ficou a pergunta."
NOT_CLEAR = "Não deu para entender o que foi. Diga quem recebeu ou pagou e com o que foi, ou toque em Completar."
SOMETHING_ELSE = (
    "Isto não parece responder à pergunta. Para falar de outra coisa, escreva na conversa."
)
NO_MODEL = "Não deu para ler a sua resposta agora. Toque em uma das respostas ou tente de novo daqui a pouco."
NO_CREDITS = (
    "Estou sem créditos para ler a sua resposta. Toque em uma das respostas ou em Completar."
)
LIMIT_WORDS = "Já cheguei ao meu limite de hoje. Toque em uma das respostas ou em Completar."


class Explain(Protocol):
    """Engine.explain."""

    def __call__(
        self, doubt: int, words: str, person: User, *, alone: bool = False
    ) -> Awaitable[Answered | None]: ...


def _asks(one: Question) -> dict[str, Any]:
    return {
        "id": one.id,
        "said": one.said,
        "bank": one.doubts[0].text,
        "count": len(one.doubts),
        "answers": [AnswerOffered(code=each.code, label=each.label) for each in one.options],
        "more": [AnswerOffered(code=each.code, label=each.label) for each in one.more],
        "more_called": one.more_called,
    }


def _came_to(waits: list[int]) -> str | None:
    return fmt_cents(abs(sum(waits))) if waits else None


def conferencia_shown(store: Store, one: conferencias.Conferencia) -> ConferenciaShown:
    now = Asking(store).now(one.id) if one.step == "asking" else None
    waits = one.waits
    return ConferenciaShown(
        id=one.id,
        step=one.step,
        ended_by=one.ended_by,
        undone_by=one.undone_by,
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
        waits_out=_came_to([cents for cents in waits if cents < 0]),
        waits_in=_came_to([cents for cents in waits if cents > 0]),
        asks=ConferenciaAsks(**_asks(now[0])) if now else None,
        asks_number=now[1] if now else 0,
        asks_of=now[2] if now else 0,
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
    explain: Explain,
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
        stayed = undoing.stayed(db, found.id)
        numbers |= {number for number, _ in stayed}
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
                conferencia=conferencia_shown(store, found),
                movimentos=[
                    MovimentoShown(
                        number=one.id,
                        date=str(one.day),
                        amount=fmt_cents(abs(one.cents)),
                        way="in" if one.cents > 0 else "out",
                        text=one.text,
                        entry=shown[one.entry] if one.entry else None,
                        adds_up=one.adds_up,
                        saving=saving_shown(metas.saving(db, one.saving)) if one.saving else None,
                        came=one.came,
                        was=_was(one),
                        doubt=_doubt(doubts[one.doubt], shown) if one.doubt in doubts else None,
                        left_out=one.left_out,
                    )
                    for one in there
                ],
                yields=[
                    YieldsOf(
                        entry=number,
                        amount=fmt_cents(sum_of.cents),
                        count=sum_of.count,
                        first=str(sum_of.first),
                        last=str(sum_of.last),
                    )
                    for number in sorted({one.entry for one in there if one.adds_up and one.entry})
                    if (sum_of := yields.of_entry(db, number)) is not None
                ],
                questions=[
                    ConferenciaQuestion(
                        **_asks(one), movimentos=[each.movimento for each in one.doubts]
                    )
                    for one in Asking(store).of(found.id)
                ],
                undoing=_undoing(undoing.would(store, found)),
                undone_on=str(found.undone_at.astimezone(store.tz).date())
                if found.undone_at
                else None,
                stayed=[
                    Stayed(entry=shown[number], why=why)
                    for number, why in stayed
                    if number in shown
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
            return answer(conferencia_shown(store, the(number)))

        return done

    async def undo(request: Request) -> Response:
        """While nobody records: nheww may be writing what the model said, or an answer."""
        number = the(request.path_params["id"]).id
        try:
            async with store.recording:
                undoing.undo(store, number, request.state.device)
        except undoing.TooLate as exc:
            raise HTTPException(409, TOO_LATE) from exc
        return answer(conferencia_shown(store, the(number)))

    async def tap(request: Request) -> Response:
        sent = await read(request, AnswerTapped)
        return await answered(
            request,
            lambda number, person: reconciling.answer(
                number, sent.code, person.id, alone=sent.alone
            ),
        )

    async def write(request: Request) -> Response:
        """It is answered when nheww has read it: seconds."""
        sent = await read(request, AnswerWritten)
        if await over_the_limit():
            raise HTTPException(429, LIMIT_WORDS)

        async def told(number: int, person: User) -> Answered:
            try:
                done = await explain(number, sent.text, person, alone=sent.alone)
            except NotClear as exc:
                raise HTTPException(422, NOT_CLEAR) from exc
            except OutOfCredits as exc:
                raise HTTPException(503, NO_CREDITS) from exc
            except (conferencias.Gone, Settled, NotOffered):
                raise
            except Exception as exc:
                log.warning("could not read an answer to a conferência: %s", type(exc).__name__)
                raise HTTPException(503, NO_MODEL) from exc
            if done is None:
                raise HTTPException(422, SOMETHING_ELSE)
            return done

        return await answered(request, told)

    async def answered(
        request: Request, does: Callable[[int, User], Awaitable[Answered]]
    ) -> Response:
        number, person = min(request.path_params["id"], 10**15), request.state.device.person
        try:
            done = await does(number, person)
        except conferencias.Gone as exc:
            raise HTTPException(404, NO_DOUBT) from exc
        except NotOffered as exc:
            raise HTTPException(409, CHANGED) from exc
        except Settled as exc:
            if exc.by != person.id:
                first = await store.person(exc.by) if exc.by else None
                raise HTTPException(409, TAKEN.format(first.name) if first else NO_DOUBT) from exc
            done = Answered(conferencias.waiting(db, number).conferencia)
        shown = conferencia_shown(store, the(done.conferencia))
        return answer(AnswerDone(said=await _said(done), conferencia=shown))

    async def _said(done: Answered) -> str:
        if len(done.recorded) > 1:
            return f"{len(done.recorded)} movimentações registradas."
        if done.recorded:
            [entry] = store.entries(done.recorded)
            return f"Registrado: {entry['counterparty']}, {fmt_money(entry['amount'])}."
        return "Certo, não vou registrar." if done.left else ""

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
        Route("/api/conferencias/doubts/{id:int}/tap", tap, methods=["POST"]),
        Route("/api/conferencias/doubts/{id:int}/write", write, methods=["POST"]),
        Route("/api/conferencias/{id:int}", look, methods=["GET"]),
        Route("/api/conferencias/{id:int}/begin", does(kept.begin), methods=["POST"]),
        Route("/api/conferencias/{id:int}/end", does(kept.end, _person), methods=["POST"]),
        Route("/api/conferencias/{id:int}/undo", undo, methods=["POST"]),
    ]


def _undoing(one: undoing.Undoing | None) -> Undoing | None:
    if one is None:
        return None
    why = [each for _, each in one.stays]
    return Undoing(
        back=len(one.back),
        out=len(one.out),
        changed=why.count("changed"),
        elsewhere=why.count("elsewhere") - len(one.less),
        less=len(one.less),
        until=str(one.until) if one.until else None,
    )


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
