"""Turning what people send (photo, audio, document) into text the agent can read."""

from __future__ import annotations

import logging
from collections.abc import Sequence
from dataclasses import dataclass, field

from .apart import apart
from .documents import MAX_LINES, MAX_PAGES, Content
from .files import Files
from .formats import FORMATS
from .llm import LLM, OutOfCredits, Unacceptable
from .models import Attachment
from .places import Place
from .prompts import VISION_INSTRUCTIONS, VISION_PIECES

log = logging.getLogger(__name__)

MAX_EXTRACTED_CHARS = 6000  # of a photo or an audio; a document has the limits of documents.py


class PerceptionError(Exception):
    """The attachment could not be read; the message is shown to the user as is (pt-BR)."""


NOT_HEARD = "⚠️ Não entendi nada neste áudio. Grave de novo ou escreva, por favor."
NOT_TRANSCRIBED = "❌ Não consegui transcrever este áudio. Grave de novo ou escreva, por favor."


async def hear(llm: LLM, files: Files, file: str) -> str:
    """The words said in an audio, "" when there is nothing understandable in it. Raises
    PerceptionError when no other try would help; after any other exception one may."""
    try:
        audio = await files.read(file)
    except FileNotFoundError as exc:
        raise PerceptionError(NOT_TRANSCRIBED) from exc
    try:
        words = (await llm.transcribe(audio)).strip()[:MAX_EXTRACTED_CHARS]
    except Unacceptable as exc:
        log.warning("the audio was not accepted: %s", exc)
        raise PerceptionError(NOT_TRANSCRIBED) from exc
    return words if any(char.isalnum() for char in words) else ""


@dataclass
class PdfPages:
    """The text of a PDF, page by page, and which of its pages (from 1) gave none."""

    total: int
    texts: dict[int, str] = field(default_factory=dict)
    blank: list[int] = field(default_factory=list)  # no text in them: scanned, or empty
    beyond: list[int] = field(default_factory=list)  # not read: past the limits of one file


@dataclass
class Reading:
    text: str
    document: Content | None = None  # None: a photo


async def perceive(llm: LLM, files: Files, attachment: Attachment, names: Sequence[str]) -> Reading:
    """Return the reading of one picture or document. (An audio is heard before: `hear`.)

    `names` are the people of the household, so the reader can recognise them on a receipt.
    OutOfCredits is not a reading failure: it passes through, and the message waits in the queue.
    """
    if attachment.format is not None:
        try:
            data = await files.read(attachment.file)
            found = await apart(f"read {attachment.format}", data)
        except Exception as exc:
            log.exception("could not read a document")
            the = FORMATS[attachment.format].the
            raise PerceptionError(
                f"❌ Não consegui abrir {the}. Envie uma foto do comprovante."
            ) from exc
        if attachment.format != "pdf":
            lines = [(Place(**place), line) for place, line in found["lines"]]
            stopped = found["stopped"] and Place(**found["stopped"])
            return Reading(found["text"], Content(lines, stopped=stopped))
        texts = {int(page): text for page, text in found.pop("texts").items()}
        pages = PdfPages(texts=texts, **found)
        if not pages.texts and pages.beyond:
            raise PerceptionError(
                f"❌ Não achei nada para ler nas primeiras páginas do PDF, e só leio até {MAX_PAGES} "
                f"páginas ou {MAX_LINES} linhas por arquivo. Envie só a parte que importa, por favor."
            )
        if not pages.texts:
            raise PerceptionError(
                "❌ Não consegui ler este PDF: ele parece uma foto escaneada. "
                "Envie uma foto do comprovante."
            )
        lines = [
            (Place(page=page), line)
            for page, text in pages.texts.items()
            for line in text.splitlines()
            if line
        ]
        content = Content(lines, pages.total, pages.beyond, pages.blank)
        return Reading("\n".join(pages.texts.values()), content)
    else:
        people = ", ".join(names) or "not given"
        try:
            pieces = await files.pieces(attachment.file)
            instructions = VISION_INSTRUCTIONS.format(members=people)
            if len(pieces) > 1:
                instructions += VISION_PIECES.format(count=len(pieces))
            text = await llm.read_image(pieces, instructions)
        except OutOfCredits:
            raise
        except Exception as exc:
            log.exception("receipt reading failed")
            raise PerceptionError("❌ Não consegui ler a foto. Envie de novo.") from exc
        if not text:
            raise PerceptionError("❌ Não consegui ler a foto. Envie uma mais nítida.")
    return Reading(text[:MAX_EXTRACTED_CHARS])
