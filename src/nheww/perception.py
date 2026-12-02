"""Turning what people send (photo, voice note, PDF) into text the agent can read."""

from __future__ import annotations

import asyncio
import io
import logging
from collections.abc import Sequence

from pypdf import PdfReader

from .llm import LLM, MAX_VOICE_SECONDS
from .models import Attachment, Member
from .prompts import VISION_INSTRUCTIONS

log = logging.getLogger(__name__)

MAX_EXTRACTED_CHARS = 6000
MAX_PDF_PAGES = 5


class PerceptionError(Exception):
    """The attachment could not be read; the message is shown to the user as is (pt-BR)."""


def _pdf_text(data: bytes) -> str:
    reader = PdfReader(io.BytesIO(data))
    pages = [page.extract_text() or "" for page in reader.pages[:MAX_PDF_PAGES]]
    return "\n".join(pages).strip()


async def perceive(llm: LLM, data: bytes, attachment: Attachment, members: Sequence[Member]) -> str:
    """Return the receipt reading or transcript for one attachment."""
    if attachment.kind == "voice":
        if attachment.duration and attachment.duration > MAX_VOICE_SECONDS:
            raise PerceptionError(
                "⚠️ O áudio excede o limite de 2 minutos. "
                "Envie um áudio mais curto ou escreva a mensagem."
            )
        try:
            text = await llm.transcribe(data)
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
            text = await asyncio.to_thread(_pdf_text, data)
        except Exception as exc:
            log.exception("could not read pdf")
            raise PerceptionError(
                "❌ Não foi possível abrir o PDF. Envie uma imagem do comprovante."
            ) from exc
        if not text:
            raise PerceptionError(
                "❌ O PDF não contém texto legível (parece digitalizado). "
                "Envie uma imagem ou uma foto do comprovante."
            )
    else:
        names = ", ".join(m.name for m in members) or "not given"
        try:
            text = await llm.read_image(data, VISION_INSTRUCTIONS.format(members=names))
        except Exception as exc:
            log.exception("receipt reading failed")
            raise PerceptionError("❌ Não foi possível ler a imagem. Envie novamente.") from exc
        if not text:
            raise PerceptionError("❌ Não foi possível ler a imagem. Envie uma foto mais nítida.")
    return text[:MAX_EXTRACTED_CHARS]
