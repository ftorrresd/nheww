"""The cartões over HTTP: what a person does with one, and what is on each of its faturas. All of it is
worked out in ../cartoes.py. Every answer to a change is the list as it is then.

As with a cota (cotas.py), whoever changes one sends the `revision` they were looking at. If somebody
changed it meanwhile nothing is done, and the answer (409, `CartaoOutdated`) is how it is now.
"""

from __future__ import annotations

from typing import Any

from starlette.exceptions import HTTPException
from starlette.requests import Request
from starlette.responses import Response
from starlette.routing import Route

from .. import cartoes
from ..previstos import months_after
from ..store import Store
from ..text import fmt_cents, normalize
from .entries import entry_shown
from .wire import (
    CartaoChange,
    CartaoOutdated,
    CartaoSeen,
    CartaoShown,
    Cartoes,
    FaturaBehind,
    FaturaShown,
    NewCartao,
    Unfit,
    answer,
    read,
)

SAME_DAY = "O vencimento não pode ser no mesmo dia em que a fatura fecha."
GONE = "Este cartão não está mais na lista."
CHANGED = "Este cartão mudou enquanto você olhava. Confira como ficou."


def routes(store: Store) -> list[Route]:
    kept = cartoes.Cartoes(store)

    def listed() -> Response:
        return answer(
            Cartoes(
                ledger=store.db.ledger,
                today=str(store.db.today()),
                cartoes=[cartao_shown(kept, one) for one in kept.all()],
                loose=kept.loose(),
            )
        )

    def attempt(what: Any, *args: Any, **more: Any) -> Response:
        """Do it, or say why not."""
        try:
            what(*args, **more)
        except cartoes.Changed:
            now = cartao_shown(kept, kept.one(args[0]))
            return answer(CartaoOutdated(error=CHANGED, cartao=now), 409)
        except cartoes.Gone as exc:
            raise HTTPException(404, GONE) from exc
        except cartoes.NameTaken:
            return answer(Unfit(field="name", error="Já existe um cartão com esse nome."), 422)
        except cartoes.SameDay:
            return answer(Unfit(field="due", error=SAME_DAY), 422)
        return listed()

    def unnamed(name: str | None) -> Response | None:
        if name is None or normalize(name):
            return None
        return answer(Unfit(field="name", error="Dê um nome para o cartão."), 422)

    async def look(request: Request) -> Response:
        return listed()

    async def add(request: Request) -> Response:
        sent = await read(request, NewCartao)
        return unnamed(sent.name) or attempt(
            kept.add, sent.name, sent.closes, sent.due, _person(request), take=sent.take
        )

    async def change(request: Request) -> Response:
        sent = await read(request, CartaoChange)
        return unnamed(sent.name) or attempt(
            kept.change,
            request.path_params["id"],
            sent.revision,
            _person(request),
            name=sent.name,
            closes=sent.closes,
            due=sent.due,
        )

    async def remove(request: Request) -> Response:
        sent = await read(request, CartaoSeen)
        return attempt(kept.remove, request.path_params["id"], sent.revision, _person(request))

    async def fatura(request: Request) -> Response:
        month = request.path_params["month"]
        if not cartoes.is_month(month):
            raise HTTPException(422, "Não entendi o mês.")
        try:
            cartao = kept.one(request.path_params["id"])
        except cartoes.Gone as exc:
            raise HTTPException(404, GONE) from exc
        found = kept.fatura(cartao, month)
        entries = store.entries(found.entries)
        marks = await store.marks(found.entries)
        return answer(
            FaturaBehind(
                ledger=store.db.ledger,
                today=str(store.db.today()),
                cartao=cartao.name,
                fatura=_fatura(found),
                earlier=months_after(month, -1),
                later=months_after(month, 1),
                entries=[
                    entry_shown(one, marks[one["id"]], await store.receipt(one), None)
                    for one in entries
                ],
            )
        )

    return [
        Route("/api/cartoes", look, methods=["GET"]),
        Route("/api/cartoes", add, methods=["POST"]),
        Route("/api/cartoes/{id:int}", change, methods=["PATCH"]),
        Route("/api/cartoes/{id:int}/remove", remove, methods=["POST"]),
        Route("/api/cartoes/{id:int}/faturas/{month}", fatura, methods=["GET"]),
    ]


def cartao_shown(kept: cartoes.Cartoes, one: cartoes.Cartao) -> CartaoShown:
    return CartaoShown(
        id=one.id,
        revision=one.revision,
        name=one.name,
        closes=one.now.closes,
        due=one.now.due,
        changed_by=one.changed_by,
        faturas=[_fatura(each) for each in kept.current(one)],
    )


def _fatura(one: cartoes.Fatura) -> FaturaShown:
    return FaturaShown(
        month=one.month,
        state=one.state,
        first=str(one.first),
        last=str(one.last),
        closes=str(one.closes),
        due=str(one.due),
        total=fmt_cents(one.total),
        paid=fmt_cents(one.paid) if one.paid else None,
        left=fmt_cents(one.left),
        entries=len(one.entries),
    )


def _person(request: Request) -> int:
    return request.state.device.person.id
