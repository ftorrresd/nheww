"""What nheww was asked to remember, over HTTP: to see it and to take it back. It is added only by
asking for it in the conversa."""

from __future__ import annotations

from starlette.exceptions import HTTPException
from starlette.requests import Request
from starlette.responses import Response
from starlette.routing import Route

from ..store import Store
from .wire import Note, Notes, answer


def routes(store: Store) -> list[Route]:
    async def notes(request: Request) -> Response:
        return answer(Notes(notes=[Note(**one) for one in await store.standing_notes()]))

    async def forget(request: Request) -> Response:
        if not await store.delete_note(request.path_params["note"]):
            raise HTTPException(404, "Isso já foi apagado.")
        return Response(status_code=204)

    return [
        Route("/api/notes", notes),
        Route("/api/notes/{note:int}", forget, methods=["DELETE"]),
    ]
