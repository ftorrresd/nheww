"""Turning what people send (photo, audio, document) into text the agent can read."""

from __future__ import annotations

import logging
import re
from collections import Counter
from collections.abc import Awaitable, Callable, Mapping, Sequence
from dataclasses import dataclass, field
from typing import Any

from .apart import apart
from .documents import LIMITS, MAX_CHARS, MAX_LINES, MAX_SCANNED, PART_CHARS, Content
from .extrato import Extrato
from .files import Files
from .formats import FORMATS, NotOpened, refusal
from .llm import LLM, NotWhole, OutOfCredits, Unacceptable
from .models import Attachment
from .places import Place
from .prompts import VISION_INSTRUCTIONS, VISION_LINES, VISION_PAGE, VISION_PIECES
from .text import normalize

log = logging.getLogger(__name__)

# After so many in a row that the model did not answer, or in all that ended the process that draws
# them, the other pages of a PDF are not tried: they would go the same way, and each takes minutes.
FAILURES = 2
MAX_EXTRACTED_CHARS = 6000  # of a photo or an audio; a document has the limits of documents.py


# Above the text a scanned page has of its own, under what the model read in its picture.
LAYER = "TEXT IN THE FILE (of the same page, not found in the reading above):"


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
    """What a PDF says, page by page, and which of its pages (from 1) gave nothing."""

    total: int
    texts: dict[int, str] = field(default_factory=dict)
    blank: list[int] = field(default_factory=list)  # empty paper
    unread: list[int] = field(default_factory=list)  # something is on them, and could not be read
    skipped: list[int] = field(default_factory=list)  # scanned, past MAX_SCANNED
    beyond: list[int] = field(default_factory=list)  # not read: past the limits of one file
    whole: bool = True  # as in Reading

    @property
    def content(self) -> Content:
        lines = [
            (Place(page=page), line)
            for page, text in self.texts.items()
            for line in text.splitlines()
            if line
        ]
        return Content(lines, self.total, self.beyond, self.blank, self.unread, self.skipped)


@dataclass
class ReadBefore:
    """The pages of a PDF that the model has read. They are paid for, so each is kept at once: a
    message that has to wait, or a restart, does not have them read again."""

    pages: Mapping[int, str | None]  # what each says: "" nothing, None that it could not be read
    keep: Callable[[int, str | None], Awaitable[None]]


@dataclass
class Reading:
    text: str
    document: Content | None = None  # None: a photo, or an extrato
    extratos: list[Extrato] = field(default_factory=list)  # what is compared with the ledger
    whole: bool = True  # False: only a glance, and there are pages that nobody looked at


async def perceive(
    llm: LLM,
    files: Files,
    attachment: Attachment,
    names: Sequence[str],
    before: ReadBefore,
    *,
    glance: bool = False,
) -> Reading:
    """Return the reading of one picture or document. (An audio is heard before: `hear`.)

    `names` are the people of the household, so the reader can recognise them on a receipt. `glance`: only what tells what
    it is. Of a PDF that is its text or, when it has none, its first page that is a picture.
    OutOfCredits is not a reading failure: it passes through, and the message waits in the queue.
    """
    if attachment.format is not None:
        return await _read_document(
            llm, files, attachment.file, attachment.format, names, before, glance
        )
    try:
        text = await _look(llm, await files.pieces(attachment.file), names)
    except OutOfCredits:
        raise
    except Exception as exc:
        log.exception("receipt reading failed")
        raise PerceptionError("❌ Não consegui ler a foto. Envie de novo.") from exc
    if not text:
        raise PerceptionError("❌ Não consegui ler a foto. Envie uma mais nítida.")
    return Reading(text[:MAX_EXTRACTED_CHARS])


async def _look(
    llm: LLM, pieces: Sequence[bytes], names: Sequence[str], page: tuple[int, int] | None = None
) -> str:
    """What the model reads in a picture: a photo, or a `page` (which, of how many) that was drawn."""
    instructions = VISION_INSTRUCTIONS.format(members=", ".join(names) or "not given")
    if page is not None:
        instructions += VISION_PAGE.format(page=page[0], pages=page[1])
    if len(pieces) > 1:
        instructions += VISION_PIECES.format(count=len(pieces))
    return await llm.read_image(pieces, instructions, whole=page is not None)


async def read_lines(llm: LLM, files: Files, attachment: Attachment) -> list[str]:
    """Every line of the photo of an extrato."""
    try:
        said = await llm.read_image(await files.pieces(attachment.file), VISION_LINES, whole=True)
    except OutOfCredits:
        raise
    except Exception as exc:
        log.warning("the photo of an extrato was not read: %s", type(exc).__name__)
        raise PerceptionError("❌ Não consegui ler a foto. Envie de novo.") from exc
    return [line for line in (_as_lines(said) or "").splitlines() if line.strip()]


async def _read_document(
    llm: LLM,
    files: Files,
    file: str,
    format: str,
    names: Sequence[str],
    before: ReadBefore,
    glance: bool,
) -> Reading:
    try:
        found = await apart(f"read {format}", await files.read(file))
    except NotOpened as exc:
        log.warning("could not read a document: %s", exc)
        raise PerceptionError(f"❌ {refusal(exc.why, format)}") from exc
    except Exception as exc:
        log.exception("could not read a document")
        raise PerceptionError(
            f"❌ Não consegui abrir {FORMATS[format].the}. Envie de novo, por favor."
        ) from exc
    if "extratos" in found:
        return Reading(found["text"], extratos=[Extrato.of_kept(one) for one in found["extratos"]])
    if format == "pdf":
        pages = await _read_pdf(llm, files, file, found, names, before, glance)
        return Reading("\n".join(pages.texts.values()), pages.content, whole=pages.whole)
    lines = [(Place(**place), line) for place, line in found["lines"]]
    stopped = found["stopped"] and Place(**found["stopped"])
    content = Content(
        lines,
        stopped=stopped,
        pictures=found.get("pictures", 0),
        hidden=found.get("hidden", []),
        unsolved=[Place(**place) for place in found.get("unsolved", ())],
        table=bool(FORMATS[format].rows),
        room=FORMATS[format].room or PART_CHARS,
        cells=[one and (one[0], list(one[1])) for one in found.get("cells", ())],
    )
    return Reading(found["text"], content)


async def _read_pdf(
    llm: LLM,
    files: Files,
    file: str,
    found: Mapping[str, Any],
    names: Sequence[str],
    before: ReadBefore,
    glance: bool,
) -> PdfPages:
    """The pages in their order: the text of those that have it, and the others as pictures.
    `found`: what apart.py read of it."""
    texts = {int(page): text for page, text in found["texts"].items()}
    pages = PdfPages(found["total"], beyond=found["beyond"])
    looked = unanswered = stopped = lines = chars = 0
    scanned = set(found["scanned"])
    if glance and set(texts) - scanned:  # it has text: no picture is needed to know what it is
        scanned, pages.whole = set(), not scanned
    for number in sorted({*texts, *scanned}):
        text = texts.get(number, "")
        if number in scanned and glance and pages.texts:
            pages.whole = False
            if not text:
                continue
        elif number in scanned:
            read: str | None = None
            gave_nothing = pages.unread
            if number in before.pages:
                looked += 1
                read = before.pages[number]
            elif unanswered < FAILURES and stopped < FAILURES:
                try:
                    pieces = await files.page(file, number)
                except NotOpened as exc:
                    stopped += exc.why == "stopped"
                else:
                    if pieces is None:
                        read = ""
                    elif looked == MAX_SCANNED:
                        gave_nothing = pages.skipped
                    else:
                        looked += 1
                        try:
                            said = await _look(llm, pieces, names, (number, pages.total))
                            read, unanswered = _as_lines(said), 0
                            await before.keep(number, read)
                        except OutOfCredits:
                            raise
                        except NotWhole:
                            unanswered = 0
                            await before.keep(number, None)
                        except Exception:
                            log.exception("a page of a pdf was not read")
                            unanswered += 1
            if read is None:
                gave_nothing.append(number)
            elif not read and not text:
                pages.blank.append(number)
            text = _with_its_text(read or "", text)
        if not text:
            continue
        filled = [line for line in text.splitlines() if line]
        lines += len(filled)
        chars += sum(map(len, filled))
        if lines > MAX_LINES or chars > MAX_CHARS:
            pages.beyond = list(range(number, pages.total + 1))
            for named in (pages.unread, pages.skipped):
                if number in named:
                    named.remove(number)
            break
        pages.texts[number] = text
    if not pages.texts:
        raise PerceptionError(_nothing_read(pages))
    return pages


def _with_its_text(read: str, text: str) -> str:
    """What the model read in the picture of a page, and under it each line of the page's own `text`
    that it does not have. A line is had when all its words are in one line of the reading, and each
    of those stands for one of several equal lines: they may be as many purchases."""
    if not read or not text:
        return read or text
    there = [_words(line) for line in read.splitlines()]
    missing: list[str] = []
    before: Counter[frozenset[str]] = Counter()
    for line in filter(None, text.splitlines()):
        words = _words(line)
        if sum(words <= other for other in there) <= before[words]:
            missing.append(line)
        before[words] += 1
    return "\n".join([read, LAYER, *missing]) if missing else read


def _words(line: str) -> frozenset[str]:
    """Without accents or case; an amount or a date is one word."""
    return frozenset(re.findall(r"\d[\d.,/:-]*\d|\w+", normalize(line)))


def _as_lines(said: str) -> str | None:
    """A reading as the text of a page: "" when nothing is written there, None when the model saw a
    page that is not empty and had nothing to say of it."""
    if said.strip(' ."').upper() == "EMPTY":
        return ""
    return "\n".join(line.rstrip() for line in said.splitlines()) or None


def _nothing_read(pages: PdfPages) -> str:
    if pages.unread:
        return "❌ Não consegui ler este PDF. Envie de novo ou, se preferir, uma foto."
    if pages.beyond:
        return (
            f"❌ Não achei nada para ler nas primeiras páginas do PDF, e só {LIMITS}. "
            "Envie só a parte que importa, por favor."
        )
    return "❌ Este PDF está em branco. Confira se é o arquivo certo."
