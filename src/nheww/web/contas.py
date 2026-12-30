"""The contas over HTTP: what a person does with one (../contas.py). Every answer to a change is the list as
it is then, with all that the form of one asks for.

As with a cartão (cartoes.py), whoever changes one sends the `revision` they were looking at. If somebody
changed it meanwhile nothing is done, and the answer (409, `ContaOutdated`) is how it is now.
"""

from __future__ import annotations

import re
from collections.abc import Sequence
from typing import Any

from starlette.exceptions import HTTPException
from starlette.requests import Request
from starlette.responses import Response
from starlette.routing import Route

from .. import banks, contas
from ..cartoes import Cartao
from ..store import Store
from ..text import normalize
from .wire import (
    ContaChange,
    ContaOutdated,
    Contas,
    ContaSeen,
    ContaShown,
    ContaTerms,
    NewConta,
    Person,
    Unfit,
    answer,
    read,
)

GONE = "Esta conta não está mais na lista."
CHANGED = "Esta conta mudou enquanto você olhava. Confira como ficou."
WRITTEN = re.compile(r"(?=.*[0-9])[0-9 ./-]*[xX]?")  # some check digits are an X


def routes(store: Store) -> list[Route]:
    kept = contas.Contas(store)

    def terms(one: contas.Conta) -> ContaTerms:
        pays = kept.pays(one.id)
        return ContaTerms(
            id=one.id,
            revision=one.revision,
            changed_by=one.changed_by,
            stays=_pays(pays) if pays else None,
            **vars(one.given),
        )

    async def listed() -> Response:
        return answer(
            Contas(
                ledger=store.db.ledger,
                today=str(store.db.today()),
                contas=[terms(one) for one in kept.all()],
                people=[Person(id=one.id, name=one.name) for one in await store.people()],
                banks=banks.NAMES,
            )
        )

    async def attempt(what: Any, *args: Any) -> Response:
        """Do it, or say why not."""
        try:
            what(*args)
        except contas.Changed:
            return answer(ContaOutdated(error=CHANGED, conta=terms(kept.one(args[0]))), 409)
        except contas.Gone as exc:
            raise HTTPException(404, GONE) from exc
        except contas.Pays as exc:
            raise HTTPException(409, _pays(exc.cartoes)) from exc
        except contas.NameTaken:
            return _unfit("name", "Já existe uma conta com esse nome.")
        except contas.Registered as exc:
            said = f"Estes dados já são da conta {exc.name}: o mesmo banco, a mesma agência e o mesmo número."
            return _unfit("number", said)
        return await listed()

    async def unfit(sent: NewConta | ContaChange) -> Response | None:
        if sent.name is not None and not normalize(sent.name):
            return _unfit("name", "Dê um nome para a conta.")
        if sent.bank is not None and not normalize(sent.bank):
            return _unfit("bank", "Escreva o nome do banco.")
        if sent.agency and not WRITTEN.fullmatch(sent.agency):
            return _unfit("agency", "Escreva só os números, com o traço se tiver: 1234-5.")
        if sent.number and not WRITTEN.fullmatch(sent.number):
            return _unfit("number", "Escreva só os números, com o traço se tiver: 12345-6.")
        if sent.owners is not None and not sent.owners:
            return _unfit("owners", "Escolha de quem é a conta.")
        if not {*(sent.owners or ())} <= {one.id for one in await store.people()}:
            raise HTTPException(422, "Não entendi de quem é a conta.")
        return None

    async def look(request: Request) -> Response:
        return await listed()

    async def add(request: Request) -> Response:
        sent = await read(request, NewConta)
        return await unfit(sent) or await attempt(
            kept.add, contas.Given(**_fields(sent)), _person(request)
        )

    async def change(request: Request) -> Response:
        sent = await read(request, ContaChange)
        return await unfit(sent) or await attempt(
            kept.change, request.path_params["id"], sent.revision, _person(request), _fields(sent)
        )

    async def remove(request: Request) -> Response:
        sent = await read(request, ContaSeen)
        return await attempt(
            kept.remove, request.path_params["id"], sent.revision, _person(request)
        )

    return [
        Route("/api/contas", look, methods=["GET"]),
        Route("/api/contas", add, methods=["POST"]),
        Route("/api/contas/{id:int}", change, methods=["PATCH"]),
        Route("/api/contas/{id:int}/remove", remove, methods=["POST"]),
    ]


def conta_shown(one: contas.Conta, cartoes: Sequence[Cartao]) -> ContaShown:
    return ContaShown(
        id=one.id,
        name=one.name,
        bank=one.bank,
        kind=one.given.kind,
        owners=[who.name for who in one.owners],
        holders=list(one.given.holders),
        ends=one.ends,
        cartoes=[cartao.id for cartao in cartoes if cartao.conta == one.id],
    )


def _fields(sent: NewConta | ContaChange) -> dict[str, Any]:
    """What was said, as contas.Given has it."""
    fields = sent.model_dump(exclude={"revision"}, exclude_none=True)
    if "holders" in fields:
        fields["holders"] = tuple(name for name in fields["holders"] if name)
    if "owners" in fields:
        fields["owners"] = tuple(fields["owners"])
    return fields


def _pays(cartoes: list[str]) -> str:
    if len(cartoes) == 1:
        return (
            f"Esta conta paga o cartão {cartoes[0]}. Para remover a conta, primeiro passe o cartão"
            " para outra conta ou remova o cartão."
        )
    names = f"{', '.join(cartoes[:-1])} e {cartoes[-1]}"
    return (
        f"Esta conta paga os cartões {names}. Para remover a conta, primeiro passe os cartões"
        " para outra conta ou remova os cartões."
    )


def _unfit(field: Any, error: str) -> Response:
    return answer(Unfit(field=field, error=error), 422)


def _person(request: Request) -> int:
    return request.state.device.person.id
