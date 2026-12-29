"""The files of the conversa over HTTP: sending one, and opening one that was sent.

A device sends each file on its own, as its bytes, and gets its name; then it sends the message
with the names (conversa.py). So a connection that drops costs one file at most, and the message
appears whole. Sending the same file again gives the same name and adds nothing.

A file is asked for by the number of its attachment, never by a name. It is given to a logged-in
device only, like everything the guard does not list as open, and never as something a browser would run.
"""

from __future__ import annotations

import unicodedata
from collections.abc import Mapping
from typing import Any

from starlette.exceptions import HTTPException
from starlette.requests import ClientDisconnect, Request
from starlette.responses import FileResponse, Response
from starlette.routing import Route

from ..files import LARGEST_FILE, TOO_LARGE, KeptFiles, Refused
from ..store import Store
from .wire import File, Uploaded, answer

UNLIMITED = 2**50  # files.py counts while it reads, and says why it stops

# In place of the page's own policy: a file asks for nothing and runs nothing.
NOTHING = {"content-security-policy": "default-src 'none'; sandbox"}


def routes(store: Store, files: KeptFiles) -> list[Route]:
    async def upload(request: Request) -> Response:
        length = request.headers.get("content-length", "")
        if length.isdigit() and int(length) > LARGEST_FILE:
            raise HTTPException(413, TOO_LARGE)
        try:
            kept = await files.receive(request.stream())
        except Refused as exc:
            raise HTTPException(exc.status, str(exc)) from exc
        except ClientDisconnect:
            return Response(status_code=400)  # nobody is there to read it
        return answer(Uploaded(file=kept.file))

    async def open_it(request: Request) -> Response:
        found = await store.get_attachment(request.path_params["number"])
        small = request.url.path.endswith("/small")
        if found is None or found["kind"] == "voice" or (small and found["kind"] != "image"):
            raise HTTPException(404)
        try:
            # The file may be there: another message can have it, or it is about to go.
            if found["erased_at"] or found["expired_at"]:
                raise FileNotFoundError(found["file"])
            path = files.path(found["file"], small=small)
        except FileNotFoundError as exc:
            raise HTTPException(404, "Este arquivo não está mais guardado.") from exc
        if found["kind"] == "image":
            return FileResponse(path, media_type="image/jpeg", headers=NOTHING)
        name = found["name"] or "documento.pdf"
        # As a file to save: a browser that showed it would run what it runs inside a PDF.
        return FileResponse(path, media_type="application/pdf", headers=NOTHING, filename=name)

    return [
        Route("/api/files", upload, methods=["POST"], max_body_size=UNLIMITED),
        Route("/api/files/{number:int}", open_it),
        Route("/api/files/{number:int}/small", open_it),
    ]


def file_shown(file: Mapping[str, Any]) -> File:
    """A file of the store (Store.receipt, or one of an item's) as the app gets it."""
    return File(**{name: file[name] for name in File.model_fields})


def harmless(name: str | None, kind: str) -> str | None:
    """What a person called a file, fit to be shown and to be a name on another computer. It is
    never one on this one. A picture needs none: phones call them IMG_2041."""
    if not name or kind == "image":
        return None
    kept = "".join(
        "_" if c in '/\\:*?"<>|' or unicodedata.category(c)[0] == "C" else c for c in name
    )
    stem = kept.strip()[:100].removesuffix(".pdf").removesuffix(".PDF")
    return f"{stem or 'documento'}.pdf"
