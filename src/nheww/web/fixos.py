"""Fixos and previstos over HTTP. Either person makes a fixo, changes it and ends it, in the Painel or
with the button nheww puts in the conversa, and says what became of a previsto.

A previsto is one fixo in one month. Whoever confirms one sends the amount they had before them: when
it is another one by then nothing is recorded (409), and they look again. Of one that varies the real
amount is asked for.
"""

from __future__ import annotations

from collections.abc import Iterator, Sequence
from contextlib import contextmanager

from starlette.exceptions import HTTPException
from starlette.requests import Request
from starlette.responses import Response
from starlette.routing import Route

from .. import confirming, ending, filing, fixos, previstos
from ..previstos import month_of
from ..store import Store, TooLate
from ..text import amount_error, fmt_cents, normalize, parse_amount
from . import filed
from .wire import (
    Confirmed,
    Dismissed,
    Ending,
    Fixo,
    FixoGiven,
    Fixos,
    NewFixo,
    OfferTaken,
    Unfit,
    answer,
    read,
)

GONE = "Alguém já encerrou este fixo. Veja como ficou a lista."
OFFER_GONE = "Isso já está resolvido. Veja na conversa como ficou."
NOT_EXPECTED = "Este fixo não vale mais para este mês."
CHANGED = "O valor mudou enquanto você olhava. Confira de novo."
_MISSING = {
    "name": "Dê um nome para o fixo.",
    "counterparty": "Escreva quem recebe ou quem paga.",
}


def routes(store: Store) -> list[Route]:
    db = store.db

    def listed() -> Response:
        month = month_of(db.today())
        shown = []
        for one in previstos.fixos(db):
            if one.last is not None and one.last < max(month, one.first):
                continue
            now = previstos.about(db, one, max(month, one.first))
            later = [terms.month for terms in one.terms if terms.month > now.month]
            shown.append(
                Fixo(
                    id=one.id,
                    kind=one.kind,
                    name=now.name,
                    counterparty=now.counterparty,
                    categories=list(now.categories),
                    category=filing.said(now.categories),
                    day=now.day,
                    amount=fmt_cents(now.cents),
                    varies=now.varies,
                    first=one.first,
                    last=one.last,
                    changes=later[0] if later else None,
                )
            )
        return answer(Fixos(ledger=db.ledger, today=str(db.today()), fixos=shown))

    async def look(request: Request) -> Response:
        return listed()

    async def create(request: Request) -> Response:
        sent = await read(request, NewFixo)
        categories = filed.chosen(sent) or []
        if wrong := _wrong(sent, sent.kind, categories):
            return answer(wrong, 422)
        with _refused():
            try:
                fixos.create(
                    store,
                    request.state.device.person,
                    sent.kind,
                    sent.month,
                    _given(sent, categories),
                )
            except (fixos.NameTaken, fixos.NoSuchCategory) as exc:
                return answer(_unfit(exc, sent), 422)
        return listed()

    async def change(request: Request) -> Response:
        number = _id(request)
        sent = await read(request, FixoGiven)
        found = previstos.fixos(db, number)
        if not found:
            raise HTTPException(404, GONE)
        shown = previstos.about(db, found[0], max(month_of(db.today()), found[0].first))
        try:
            categories = filed.chosen(sent, shown.categories) or []
        except filed.KnowsOnlyOne:
            return answer(filed.refused(sent, "Este fixo"), 422)
        if wrong := _wrong(sent, found[0].kind, categories):
            return answer(wrong, 422)
        with _refused():
            try:
                fixos.change(
                    store, request.state.device.person, number, sent.month, _given(sent, categories)
                )
            except (fixos.NameTaken, fixos.NoSuchCategory) as exc:
                return answer(_unfit(exc, sent), 422)
        return listed()

    async def end(request: Request) -> Response:
        sent = await read(request, Ending)
        with _refused():
            ending.end(store, request.state.device, _id(request), sent.month)
        return listed()

    async def offer(request: Request) -> Response:
        sent = await read(request, OfferTaken)
        try:
            ending.take_offer(store, sent.place, request.state.device, accepted=sent.accepted)
        except fixos.Gone as exc:
            raise HTTPException(409, OFFER_GONE) from exc
        except (fixos.NameTaken, fixos.NoSuchCategory) as exc:
            raise HTTPException(409, _unfit(exc).error) from exc
        return Response(status_code=204)

    async def confirm(request: Request) -> Response:
        sent = await read(request, Confirmed)
        amount = None
        if sent.amount is not None:
            if error := amount_error(sent.amount):
                return answer(Unfit(field="amount", error=error), 422)
            amount = parse_amount(sent.amount)
        seen = None if amount_error(sent.seen) else int(parse_amount(sent.seen) * 100)
        person = request.state.device.person.id
        with _refused():
            try:
                await confirming.confirm(
                    store, sent.fixo, sent.month, person, amount=amount, seen=seen
                )
            except confirming.AmountMissing:
                return answer(Unfit(field="amount", error="Escreva quanto foi."), 422)
        return Response(status_code=204)

    async def dismiss(request: Request) -> Response:
        sent = await read(request, Dismissed)
        with _refused():
            confirming.dismiss(store, sent.fixo, sent.month, request.state.device.person.id)
        return Response(status_code=204)

    async def expect(request: Request) -> Response:
        sent = await read(request, Dismissed)
        with _refused():
            confirming.expect_again(store, sent.fixo, sent.month, request.state.device.person.id)
        return Response(status_code=204)

    return [
        Route("/api/fixos", look, methods=["GET"]),
        Route("/api/fixos", create, methods=["POST"]),
        Route("/api/fixos/offer", offer, methods=["POST"]),
        Route("/api/fixos/{id:int}", change, methods=["PATCH"]),
        Route("/api/fixos/{id:int}/end", end, methods=["POST"]),
        Route("/api/previstos/confirm", confirm, methods=["POST"]),
        Route("/api/previstos/dismiss", dismiss, methods=["POST"]),
        Route("/api/previstos/expect", expect, methods=["POST"]),
    ]


def _id(request: Request) -> int:
    number = request.path_params["id"]
    if number > 10**15:  # more than the database counts to
        raise HTTPException(404, GONE)
    return number


def _given(sent: FixoGiven, categories: Sequence[str]) -> fixos.Given:
    cents = int(parse_amount(sent.amount) * 100)
    return fixos.Given(
        sent.name,
        sent.counterparty,
        tuple(categories),
        sent.day,
        cents,
        sent.varies,
    )


def _wrong(sent: FixoGiven, kind: str, categories: Sequence[str]) -> Unfit | None:
    for field, error in _MISSING.items():
        if not normalize(getattr(sent, field)):
            return Unfit(field=field, error=error)  # type: ignore[arg-type]
    if error := amount_error(sent.amount):
        return Unfit(field="amount", error=error)
    return filed.wrong(sent, kind, categories)


def _unfit(exc: Exception, sent: FixoGiven | None = None) -> Unfit:
    if isinstance(exc, fixos.NameTaken):
        return Unfit(field="name", error=f"Já existe o fixo {exc}.")
    error = "Esta categoria não está mais na lista. Escolha outra."
    return filed.unfit(sent, error) if sent else Unfit(field="categories", error=error)


@contextmanager
def _refused() -> Iterator[None]:
    try:
        yield
    except fixos.Gone as exc:
        raise HTTPException(404, GONE) from exc
    except fixos.PastMonth as exc:
        raise HTTPException(409, "Este mês já passou. Escolha outro.") from exc
    except TooLate as exc:
        raise HTTPException(409, str(exc)) from exc
    except confirming.NotExpected as exc:
        raise HTTPException(409, NOT_EXPECTED) from exc
    except confirming.NotAsSeen as exc:
        raise HTTPException(409, CHANGED) from exc
