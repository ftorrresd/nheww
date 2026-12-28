"""Turning what people send (photo, voice note, PDF) into text the agent can read."""

from __future__ import annotations

import asyncio
import io
import logging
from collections.abc import Sequence
from dataclasses import dataclass, field

from pypdf import PdfReader

from .documents import MAX_CHARS, MAX_LINES, MAX_PAGES
from .llm import LLM, MAX_VOICE_SECONDS, OutOfCredits
from .models import Attachment
from .prompts import VISION_INSTRUCTIONS

log = logging.getLogger(__name__)

MAX_EXTRACTED_CHARS = 6000  # of a photo or a voice note; a PDF has the limits of documents.py


class PerceptionError(Exception):
    """The attachment could not be read; the message is shown to the user as is (pt-BR)."""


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
    pdf: PdfPages | None = None


def _pdf_pages(data: bytes) -> PdfPages:
    """Read the pages in order, whole, until one would pass a limit: from that page on none is
    read, so that what was read is always the beginning of the document without a gap."""
    reader = PdfReader(io.BytesIO(data))
    read = PdfPages(total=len(reader.pages))
    lines = chars = 0
    for number in range(1, read.total + 1):
        if number > MAX_PAGES:
            read.beyond = list(range(number, read.total + 1))
            break
        try:
            text = reader.pages[number - 1].extract_text() or ""
        except Exception:
            log.exception("could not read page %s of a pdf", number)
            text = ""
        kept = [line.rstrip() for line in text.splitlines()]
        filled = [line for line in kept if line]
        if not filled:
            read.blank.append(number)
            continue
        lines += len(filled)
        chars += sum(len(line) for line in filled)
        if lines > MAX_LINES or chars > MAX_CHARS:
            read.beyond = list(range(number, read.total + 1))
            break
        read.texts[number] = "\n".join(kept)
    return read


async def perceive(llm: LLM, data: bytes, attachment: Attachment, names: Sequence[str]) -> Reading:
    """Return the receipt reading or transcript for one attachment.

    `names` are the people of the household, so the reader can recognise them on a receipt.
    OutOfCredits is not a reading failure: it passes through, and the message waits in the queue.
    """
    if attachment.kind == "voice":
        if attachment.duration and attachment.duration > MAX_VOICE_SECONDS:
            raise PerceptionError(
                "⚠️ O áudio excede o limite de 2 minutos. "
                "Envie um áudio mais curto ou escreva a mensagem."
            )
        try:
            text = await llm.transcribe(data)
        except OutOfCredits:
            raise
        except Exception as exc:
            log.exception("transcription failed")
            raise PerceptionError(
                "❌ Não foi possível transcrever o áudio. Envie novamente ou escreva a mensagem."
            ) from exc
        if not text:
            raise PerceptionError(
                "❌ Não foi possível entender o áudio. Envie novamente ou escreva a mensagem."
            )
    elif attachment.kind == "pdf":
        try:
            pages = await asyncio.to_thread(_pdf_pages, data)
        except Exception as exc:
            log.exception("could not read pdf")
            raise PerceptionError(
                "❌ Não foi possível abrir o PDF. Envie uma imagem do comprovante."
            ) from exc
        if not pages.texts and pages.beyond:
            raise PerceptionError(
                f"❌ Não li o PDF: leio até {MAX_PAGES} páginas ou {MAX_LINES} linhas por "
                "arquivo, e não encontrei texto legível dentro desse limite. Divida o "
                "documento em arquivos menores e envie novamente, por favor."
            )
        if not pages.texts:
            raise PerceptionError(
                "❌ O PDF não contém texto legível (parece digitalizado). "
                "Envie uma imagem ou uma foto do comprovante."
            )
        return Reading("\n".join(pages.texts.values()), pages)
    else:
        people = ", ".join(names) or "not given"
        try:
            text = await llm.read_image(data, VISION_INSTRUCTIONS.format(members=people))
        except OutOfCredits:
            raise
        except Exception as exc:
            log.exception("receipt reading failed")
            raise PerceptionError("❌ Não foi possível ler a imagem. Envie novamente.") from exc
        if not text:
            raise PerceptionError("❌ Não foi possível ler a imagem. Envie uma foto mais nítida.")
    return Reading(text[:MAX_EXTRACTED_CHARS])
