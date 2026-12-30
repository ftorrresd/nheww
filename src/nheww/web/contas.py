"""The contas over HTTP: what a person does with one (../contas.py). Every answer to a change is the list as
it is then, with all that the form of one asks for.

As with a cartão (cartoes.py), whoever changes one sends the `revision` they were looking at. If somebody
changed it meanwhile nothing is done, and the answer (409, `ContaOutdated`) is how they all are now. So it is when somebody
chose another principal conta for the same person meanwhile, which may be on a conta that nobody else changed.
"""

from __future__ import annotations

import re
from collections.abc import Callable, Mapping, Sequence
from datetime import date
from typing import Any

from starlette.exceptions import HTTPException
from starlette.requests import Request
from starlette.responses import Response
from starlette.routing import Route

from .. import banks, conferencias, contas, reading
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
PRINCIPAL_CHANGED = "A conta principal de {} mudou enquanto você olhava. Confira como ficou."
ANSWERED = "Alguém já disse de qual conta é este extrato. Não cadastrei outra."
NOT_THEIRS = "Não entendi de quem é a conta."
WRITTEN = re.compile(r"(?=.*[0-9])[0-9 ./-]*[xX]?")  # some check digits are an X


def routes(store: Store, registered: Callable[[int, int | None], None]) -> list[Route]:
    """`registered`: a conta is new, or its number is, and maybe it is the one of an extrato that waits (Engine.registered)."""
    kept = contas.Contas(store)

    def terms(one: contas.Conta) -> ContaTerms:
        pays = kept.pays(one.id)
        return ContaTerms(
            id=one.id,
            revision=one.revision,
            changed_by=one.changed_by,
            stays=_pays(pays) if pays else None,
            principal_of=[who.id for who in one.principal_of],
            **vars(one.given),
        )

    async def listed(moved: contas.Moved | None = None) -> Contas:
        there = kept.all()
        return Contas(
            ledger=store.db.ledger,
            today=str(store.db.today()),
            contas=[terms(one) for one in there],
            people=[Person(id=one.id, name=one.name) for one in await store.people()],
            banks=banks.NAMES,
            moved=_moved(moved or [], there),
        )

    async def attempt(what: Callable[[], contas.Moved | None]) -> Response:
        """Do it, or say why not."""
        try:
            return answer(await listed(what()))
        except contas.Changed:
            return answer(ContaOutdated(error=CHANGED, contas=await listed()), 409)
        except contas.PrincipalChanged as exc:
            [name] = [one.name for one in await store.people() if one.id == exc.person]
            return answer(
                ContaOutdated(error=PRINCIPAL_CHANGED.format(name), contas=await listed()), 409
            )
        except contas.NotTheirs as exc:
            raise HTTPException(422, NOT_THEIRS) from exc
        except contas.Gone as exc:
            raise HTTPException(404, GONE) from exc
        except (conferencias.Gone, reading.Settled) as exc:
            raise HTTPException(409, ANSWERED) from exc
        except contas.Pays as exc:
            raise HTTPException(409, _pays(exc.cartoes)) from exc
        except contas.NameTaken:
            return _unfit("name", "Já existe uma conta com esse nome.")
        except contas.Registered as exc:
            said = f"Estes dados já são da conta {exc.name}: o mesmo banco, a mesma agência e o mesmo número."
            return _unfit("number", said)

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
            raise HTTPException(422, NOT_THEIRS)
        return None

    async def look(request: Request) -> Response:
        return answer(await listed())

    async def add(request: Request) -> Response:
        sent = await read(request, NewConta)

        def new() -> None:
            with store.db.transaction():
                conta = kept.add(contas.Given(**_fields(sent)), _person(request), _chosen(sent))
                registered(conta.id, sent.extrato)

        return await unfit(sent) or await attempt(new)

    async def change(request: Request) -> Response:
        sent = await read(request, ContaChange)
        number, by = request.path_params["id"], _person(request)

        def changed() -> contas.Moved:
            with store.db.transaction():
                moved = kept.change(number, sent.revision, by, _fields(sent), _chosen(sent))
                if sent.number is not None or sent.agency is not None or sent.bank is not None:
                    registered(number, None)
                return moved

        return await unfit(sent) or await attempt(changed)

    async def remove(request: Request) -> Response:
        sent = await read(request, ContaSeen)
        number, by = request.path_params["id"], _person(request)
        return await attempt(lambda: kept.remove(number, sent.revision, by))

    return [
        Route("/api/contas", look, methods=["GET"]),
        Route("/api/contas", add, methods=["POST"]),
        Route("/api/contas/{id:int}", change, methods=["PATCH"]),
        Route("/api/contas/{id:int}/remove", remove, methods=["POST"]),
    ]


def conta_shown(
    one: contas.Conta, cartoes: Sequence[Cartao], checked: Mapping[int, date]
) -> ContaShown:
    return ContaShown(
        id=one.id,
        name=one.name,
        bank=one.bank,
        kind=one.given.kind,
        owners=[who.name for who in one.owners],
        principal_of=[who.name for who in one.principal_of],
        holders=list(one.given.holders),
        ends=one.ends,
        cartoes=[cartao.id for cartao in cartoes if cartao.conta == one.id],
        checked_until=str(checked[one.id]) if one.id in checked else None,
    )


def _fields(sent: NewConta | ContaChange) -> dict[str, Any]:
    """What was said, as contas.Given has it."""
    fields = sent.model_dump(exclude={"revision", "principal_of", "extrato"}, exclude_none=True)
    if "holders" in fields:
        fields["holders"] = tuple(name for name in fields["holders"] if name)
    if "owners" in fields:
        fields["owners"] = tuple(fields["owners"])
    return fields


def _chosen(sent: NewConta | ContaChange) -> dict[int, int | None]:
    return {one.person: one.instead_of for one in sent.principal_of}


def _moved(moved: contas.Moved, there: Sequence[contas.Conta]) -> str | None:
    """ "A conta principal de Ana e Bruno agora é “Conta da casa”." Who has no conta at all any more knows that."""
    names: dict[str | None, list[str]] = {}
    for who, conta in moved:
        if conta or any(who in one.owners for one in there):
            names.setdefault(conta and conta.name, []).append(who.name)
    return (
        " ".join(
            f"A conta principal de {_list(whose)} agora é “{name}”."
            if name
            else f"{_list(whose)} {'ficou' if len(whose) == 1 else 'ficaram'} sem conta principal."
            for name, whose in names.items()
        )
        or None
    )


def _list(names: Sequence[str]) -> str:
    """ "Ana, Bruno e Caio" """
    *others, last = names
    return f"{', '.join(others)} e {last}" if others else last


def _pays(cartoes: list[str]) -> str:
    if len(cartoes) == 1:
        return (
            f"Esta conta paga o cartão {cartoes[0]}. Para remover a conta, primeiro passe o cartão"
            " para outra conta ou remova o cartão."
        )
    return (
        f"Esta conta paga os cartões {_list(cartoes)}. Para remover a conta, primeiro passe os cartões"
        " para outra conta ou remova os cartões."
    )


def _unfit(field: Any, error: str) -> Response:
    return answer(Unfit(field=field, error=error), 422)


def _person(request: Request) -> int:
    return request.state.device.person.id
