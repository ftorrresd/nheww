"""The list of categorias over HTTP. Either person adds to it and renames, merges two of them and
takes one off; every answer is the list as it is then.

Merging and removing have no undo (categories.py). Whoever confirmed one was told how many
lançamentos it is about, and sends those numbers: with others nothing is done (409), and the app
asks again with the list as it is now.

An app of before #95 removes one that nothing has with DELETE, and merges any other.
"""

from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import asdict

from starlette.exceptions import HTTPException
from starlette.requests import Request
from starlette.responses import Response
from starlette.routing import Route

from .. import categories, removing
from ..cotas import Cotas
from ..store import CategoryTaken, Store, StoreError
from ..text import normalize
from .wire import (
    NOT_TAKEN,
    Categories,
    Category,
    CategoryGiven,
    CotaOf,
    Held,
    JointOf,
    Leaving,
    Merging,
    Removing,
    Unfit,
    answer,
    read,
)

GONE = "Esta categoria não existe mais. Veja como ficou a lista."
CHANGED = "A quantidade de lançamentos mudou enquanto você olhava. Confira de novo."


def routes(store: Store) -> list[Route]:
    cotas = Cotas(store)

    def listed() -> Response:
        terms, going = cotas.terms(), removing.of_each(store.db)
        of = {
            category: CotaOf(
                id=one.id,
                name=one.name,
                alone=len(one.categories) == 1,
                joined_by=[
                    JointOf(name=other.name, alone=len(other.parts) == 1)
                    for other in terms
                    if one in other.parts
                ],
            )
            for one in terms
            for category in one.categories
        }
        return answer(
            Categories(
                ledger=store.db.ledger,
                today=str(store.db.today()),
                categories=[
                    Category(
                        id=one["id"],
                        name=one["name"],
                        description=one["description"] or "",
                        entries=one["uses"],
                        others=one["others"],
                        cota=of.get(one["id"]),
                        fixos=one["fixos"],
                        leaving=_leaving(going[one["id"]]),
                    )
                    for one in store.categories()
                ],
            )
        )

    async def look(request: Request) -> Response:
        return listed()

    async def add(request: Request) -> Response:
        sent = await read(request, CategoryGiven)
        if not normalize(sent.name):
            return answer(NAMELESS, 422)
        try:
            store.add_category(sent.name, sent.description or None)
        except CategoryTaken as exc:
            return answer(Unfit(field="name", error=f"Já existe a categoria {exc.name}."), 422)
        return listed()

    async def change(request: Request) -> Response:
        sent = await read(request, CategoryGiven)
        if not normalize(sent.name):
            return answer(NAMELESS, 422)
        try:
            store.change_category(_id(request), sent.name, sent.description)
        except CategoryTaken as exc:
            error = f"Já existe a categoria {exc.name}. Se são a mesma coisa, junte as duas."
            return answer(Unfit(field="name", error=error), 422)
        except StoreError as exc:
            raise HTTPException(404, GONE) from exc
        return listed()

    async def merge(request: Request) -> Response:
        source, sent = _id(request), await read(request, Merging)
        with _refused():
            categories.merge(store, source, sent.into, request.state.device, sent.seen)
        return listed()

    async def remove(request: Request) -> Response:
        with _refused():
            categories.remove(store, _id(request), request.state.device)
        return listed()

    async def remove_seen(request: Request) -> Response:
        category, sent = _id(request), await read(request, Removing)
        lose, need = (removing.Held(**one.model_dump()) for one in (sent.seen.lose, sent.seen.need))
        seen = removing.Leaving(lose, need)
        with _refused():
            categories.remove(store, category, request.state.device, seen, sent.into)
        return listed()

    return [
        Route("/api/categories", look, methods=["GET"]),
        Route("/api/categories", add, methods=["POST"]),
        Route("/api/categories/{id:int}", change, methods=["PATCH"]),
        Route("/api/categories/{id:int}", remove, methods=["DELETE"]),
        Route("/api/categories/{id:int}/remove", remove_seen, methods=["POST"]),
        Route("/api/categories/{id:int}/merge", merge, methods=["POST"]),
    ]


def _id(request: Request) -> int:
    number = request.path_params["id"]
    if number > 10**15:  # more than the database counts to
        raise HTTPException(404, GONE)
    return number


def _leaving(one: removing.Leaving) -> Leaving:
    return Leaving(lose=Held(**asdict(one.lose)), need=Held(**asdict(one.need)))


NAMELESS = Unfit(field="name", error="Dê um nome para a categoria.")


@contextmanager
def _refused() -> Iterator[None]:
    try:
        yield
    except categories.Gone as exc:
        raise HTTPException(404, GONE) from exc
    except categories.NotAsSeen as exc:
        raise HTTPException(409, CHANGED) from exc
    except categories.NeedsAnother as exc:
        raise HTTPException(422, "Escolha para onde vai o que ficaria sem categoria.") from exc
    except categories.NotThatOne as exc:
        raise HTTPException(422, NOT_TAKEN) from exc
