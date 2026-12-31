"""The cotas over HTTP: what the form of one needs, and what a person does with it. What each has used is
with the other figures (painel.py). Every answer to a change is the list as it is then.

As with a lançamento (entries.py), whoever changes one sends the `revision` they were looking at. If
somebody changed it meanwhile nothing is done, and the answer (409, `CotaOutdated`) is how it is now.
"""

from __future__ import annotations

from typing import Any, Literal

from starlette.exceptions import HTTPException
from starlette.requests import Request
from starlette.responses import Response
from starlette.routing import Route

from .. import cotas
from ..store import Store
from ..text import amount_error, fmt_cents, parse_amount
from .wire import (
    NOT_TAKEN,
    CotaCategory,
    CotaChange,
    CotaGiven,
    CotaOutdated,
    Cotas,
    CotaSeen,
    CotaTerms,
    JointGiven,
    Unfit,
    answer,
    read,
)

GONE = "Esta cota não existe mais."
CHANGED = "Esta cota mudou enquanto você olhava. Confira como ficou."


def routes(store: Store) -> list[Route]:
    kept = cotas.Cotas(store)

    def listed() -> Response:
        return answer(
            Cotas(
                ledger=store.db.ledger,
                today=str(store.db.today()),
                cotas=[_shown(one) for one in kept.terms()],
                categories=[
                    CotaCategory(id=one["id"], name=one["name"]) for one in store.categories()
                ],
            )
        )

    def attempt(what: Any, *args: Any, **more: Any) -> Response:
        """Do it, or say why not."""
        try:
            what(*args, **more)
        except cotas.Changed:
            [now] = [one for one in kept.terms() if one.id == args[0]]
            return answer(CotaOutdated(error=CHANGED, cota=_shown(now)), 409)
        except cotas.Gone as exc:
            raise HTTPException(404, GONE) from exc
        except cotas.NoCategories:
            return _unfit("Escolha pelo menos uma categoria.")
        except cotas.NoSuchCategory:
            return _unfit("Uma das categorias não existe mais. Confira a lista.")
        except cotas.InAnother as exc:
            return _unfit(f"{exc.category} já está na cota de {exc.cota}.")
        except cotas.NoName:
            return _unfit("Dê um nome para a cota.", "name")
        except cotas.NameOfJoint as exc:
            return _unfit(
                f"A cota {exc.name}, que junta outras, já tem esse nome. Mude o nome dela antes."
            )
        except cotas.NameTaken as exc:
            return _unfit(f"Já existe uma cota com o nome {exc.name}.", "name")
        except cotas.TooFew:
            return _unfit("Escolha pelo menos duas cotas.", "cotas")
        except cotas.NoSuchPart:
            return _unfit("Uma das cotas não existe mais. Confira a lista.", "cotas")
        except cotas.JoinsOthers as exc:
            return _unfit(f"{exc.name} já junta outras cotas. Escolha as que ela junta.", "cotas")
        except cotas.OtherSort as exc:
            raise HTTPException(422, NOT_TAKEN) from exc
        return listed()

    async def look(request: Request) -> Response:
        return listed()

    async def add(request: Request) -> Response:
        sent = await read(request, CotaGiven)
        if error := amount_error(sent.limit):
            return answer(Unfit(field="limit", error=error), 422)
        return attempt(kept.add, _cents(sent.limit), sent.categories, _person(request))

    async def join(request: Request) -> Response:
        sent = await read(request, JointGiven)
        if error := amount_error(sent.limit):
            return answer(Unfit(field="limit", error=error), 422)
        return attempt(kept.join, sent.name, _cents(sent.limit), sent.cotas, _person(request))

    async def change(request: Request) -> Response:
        sent = await read(request, CotaChange)
        if sent.limit is not None and (error := amount_error(sent.limit)):
            return answer(Unfit(field="limit", error=error), 422)
        return attempt(
            kept.change,
            request.path_params["id"],
            sent.revision,
            _person(request),
            limit=None if sent.limit is None else _cents(sent.limit),
            categories=sent.categories,
            name=sent.name,
            parts=sent.cotas,
        )

    async def remove(request: Request) -> Response:
        sent = await read(request, CotaSeen)
        return attempt(kept.remove, request.path_params["id"], sent.revision, _person(request))

    return [
        Route("/api/cotas", look, methods=["GET"]),
        Route("/api/cotas", add, methods=["POST"]),
        Route("/api/cotas/join", join, methods=["POST"]),
        Route("/api/cotas/{id:int}", change, methods=["PATCH"]),
        Route("/api/cotas/{id:int}/remove", remove, methods=["POST"]),
    ]


def _shown(one: cotas.Terms) -> CotaTerms:
    return CotaTerms(
        id=one.id,
        revision=one.revision,
        name=one.name,
        limit=fmt_cents(one.limit),
        categories=list(one.categories),
        cotas=[part.id for part in one.parts],
        changed_by=one.changed_by,
    )


def _unfit(error: str, field: Literal["categories", "name", "cotas"] = "categories") -> Response:
    return answer(Unfit(field=field, error=error), 422)


def _cents(typed: str) -> int:
    return int(parse_amount(typed) * 100)


def _person(request: Request) -> int:
    return request.state.device.person.id
