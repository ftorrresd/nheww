"""The cartões over HTTP: what a person does with one, and what is on each of its faturas. All of it is
worked out in ../cartoes.py. Every answer to a change is the list as it is then.

As with a cota (cotas.py), whoever changes one sends the `revision` they were looking at. If somebody
changed it meanwhile nothing is done, and the answer (409, `CartaoOutdated`) is how it is now.
"""

from __future__ import annotations

import re
from collections.abc import Callable, Sequence
from datetime import date
from typing import Any

from starlette.exceptions import HTTPException
from starlette.requests import Request
from starlette.responses import Response
from starlette.routing import Route

from .. import cartoes, conferencias, contas, faturas, reading
from ..previstos import months_after
from ..store import Store
from ..text import fmt_cents, normalize
from .entries import entry_shown
from .wire import (
    BankFatura,
    CardDigits,
    CartaoChange,
    CartaoOutdated,
    CartaoSeen,
    CartaoShown,
    Cartoes,
    ContaChoice,
    FaturaBehind,
    FaturaShown,
    NewCartao,
    NewDigits,
    Person,
    Unfit,
    answer,
    read,
)

SAME_DAY = "O vencimento não pode ser no mesmo dia em que a fatura fecha."
GONE = "Este cartão não está mais na lista."
CHANGED = "Este cartão mudou enquanto você olhava. Confira como ficou."
ANSWERED = "Esta fatura não está mais esperando. Não cadastrei o cartão."
NO_CONTA = "Esta conta não está mais na lista. Escolha outra."


def routes(store: Store, registered: Callable[[int, int | None], None]) -> list[Route]:
    """`registered`: a cartão is new, or its digits are, and faturas may wait for it (Engine.card_registered)."""
    kept, their_contas = cartoes.Cartoes(store), contas.Contas(store)

    async def listed() -> Response:
        return answer(
            Cartoes(
                ledger=store.db.ledger,
                today=str(store.db.today()),
                cartoes=every(store),
                loose=kept.loose(),
                contas=[
                    ContaChoice(id=one.id, name=one.name, owners=[who.id for who in one.owners])
                    for one in their_contas.all()
                ],
                people=[Person(id=one.id, name=one.name) for one in await store.people()],
            )
        )

    async def attempt(what: Any, *args: Any, **more: Any) -> Response:
        """Do it, or say why not."""
        try:
            what(*args, **more)
        except cartoes.Changed:
            [now] = [one for one in every(store) if one.id == args[0]]
            return answer(CartaoOutdated(error=CHANGED, cartao=now), 409)
        except cartoes.Gone as exc:
            raise HTTPException(404, GONE) from exc
        except (conferencias.Gone, reading.Settled) as exc:
            raise HTTPException(409, ANSWERED) from exc
        except cartoes.NameTaken:
            return answer(Unfit(field="name", error="Já existe um cartão com esse nome."), 422)
        except cartoes.SameDay:
            return answer(Unfit(field="due", error=SAME_DAY), 422)
        except contas.Gone:
            return answer(Unfit(field="conta", error=NO_CONTA), 422)
        except cartoes.DigitsTaken as exc:
            where = f"já está no cartão {exc.cartao}" if exc.cartao else "está repetido"
            return answer(Unfit(field="digits", error=f"O final {exc.digits} {where}."), 422)
        return await listed()

    async def unfit(sent: NewCartao | CartaoChange) -> Response | None:
        if sent.name is not None and not normalize(sent.name):
            return answer(Unfit(field="name", error="Dê um nome para o cartão."), 422)
        if not all(re.fullmatch(r"[0-9]{4}", one.digits) for one in sent.digits or ()):
            return answer(
                Unfit(field="digits", error="Escreva os 4 últimos números do cartão."), 422
            )
        there = {None, *(one.id for one in await store.people())}
        if any(one.person not in there for one in sent.digits or ()):
            raise HTTPException(422, "Não entendi de quem é o final do cartão.")
        return None

    async def look(request: Request) -> Response:
        return await listed()

    async def add(request: Request) -> Response:
        sent = await read(request, NewCartao)

        def new() -> None:
            with store.db.transaction():
                made = kept.add(
                    sent.name,
                    sent.closes,
                    sent.due,
                    _person(request),
                    conta=sent.conta,
                    digits=_digits(sent.digits),
                    take=sent.take,
                )
                registered(made.id, sent.extrato)

        return await unfit(sent) or await attempt(new)

    async def change(request: Request) -> Response:
        sent = await read(request, CartaoChange)

        def changed(number: int) -> None:
            with store.db.transaction():
                kept.change(
                    number,
                    sent.revision,
                    _person(request),
                    name=sent.name,
                    closes=sent.closes,
                    due=sent.due,
                    conta=sent.conta,
                    digits=None if sent.digits is None else _digits(sent.digits),
                )
                if sent.digits is not None:
                    registered(number, None)

        return await unfit(sent) or await attempt(changed, request.path_params["id"])

    async def remove(request: Request) -> Response:
        sent = await read(request, CartaoSeen)
        return await attempt(
            kept.remove, request.path_params["id"], sent.revision, _person(request)
        )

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
                not_there=sorted(found.not_there),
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


def every(store: Store) -> list[CartaoShown]:
    kept = cartoes.Cartoes(store)
    there = kept.all()
    checked = faturas.checked_until(store.db, there)
    return [_shown(kept, one, checked.get(one.id)) for one in there]


def _shown(kept: cartoes.Cartoes, one: cartoes.Cartao, checked: date | None) -> CartaoShown:
    return CartaoShown(
        id=one.id,
        revision=one.revision,
        name=one.name,
        closes=one.now.closes,
        due=one.now.due,
        conta=one.conta,
        digits=[
            CardDigits(digits=each.digits, use=each.use, person=each.person, name=each.name)
            for each in one.digits
        ],
        changed_by=one.changed_by,
        checked_until=str(checked) if checked else None,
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
        sent=_bank(one.sent) if one.sent else None,
    )


def _bank(one: faturas.Sent) -> BankFatura:
    return BankFatura(
        conferencia=one.conferencia,
        open=one.open,
        checked=one.checked,
        says_total=one.says_total,
        waits=one.waits.count,
        waits_amount=fmt_cents(one.waits.cents) if one.waits.count else None,
        parcelas=one.parcelas.count,
        parcelas_amount=fmt_cents(one.parcelas.cents) if one.parcelas.count else None,
    )


def _digits(sent: Sequence[NewDigits]) -> list[cartoes.Digits]:
    return [cartoes.Digits(one.digits, one.use, one.person) for one in sent]


def _person(request: Request) -> int:
    return request.state.device.person.id
