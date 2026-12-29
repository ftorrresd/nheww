"""Opening files that people sent, in a process of its own.

Whoever made a file may have made it to break what opens it, and an honest one can be heavy: a
picture of 48 million points takes 350 MB to open. So nheww never opens one itself. A process that
is started for one file does, one at a time (and so does one for a query of the model, model_query.py). It gets the file's bytes and answers with JSON; it has
a limit of memory and of time, writes nothing, is given no secret, and is the first to go when the
memory of the server ends. nheww and its live feeds go on meanwhile, whatever happens to it.
"""

from __future__ import annotations

import asyncio
import base64
import contextlib
import io
import json
import logging
import math
import sys
from collections.abc import Callable, Iterable, Iterator
from functools import partial
from pathlib import Path
from typing import Any

from . import unfold, word
from .confine import confine
from .documents import MAX_CHARS, MAX_LINES, MAX_PAGES
from .formats import FORMATS, HALVES, blanked, decoded, identify
from .ofx import is_cut, ofx_table
from .places import shortened
from .sheets import Book, Locked, ods_book, tables, xls_book, xlsx_book
from .tables import Table, csv_separator, csv_table, rendered

log = logging.getLogger(__name__)

SECONDS = 60
MEMORY = 640 * 1024 * 1024  # of addresses; the largest picture there may be uses 350 MB for real

LARGEST_PICTURE = 50_500_000  # points: the 48 and 50 million of today's phones
KEPT_POINTS = (
    5_000_000  # what a picture is reduced to; the web app has the same (web/src/picture.ts)
)
LONGEST_SIDE = 8000
PICTURES = (  # of the dozens Pillow knows
    "JPEG", "PNG", "WEBP", "GIF", "HEIF", "AVIF", "TIFF", "BMP",
)  # fmt: skip
SMALL = (520, 780)  # what the conversa shows: twice as wide as on the screen, and only the top

# DeepSeek scales a picture down to about the points of one of 1300 x 1300, whatever its shape
# (https://api-docs.deepseek.com/guides/vision.md). A long receipt would not be readable then.
PIECE_POINTS = 1300 * 1300
OVERLAP = 100  # points of height two pieces share, so that no line is cut in both

# A page of a PDF is drawn with the points of a kept picture. One that is long and narrow gets more:
# at this width the print of a till receipt is still readable, whatever its length.
NARROWEST = 700
LARGEST_DRAWING = 20_000_000
LARGEST_PAGE = 14_400  # a side, in points of 1/72 inch: the most that PDF programs make (5 m)
# A page with some text is a scan all the same when pictures cover this much of it, and it has no more
# text than this: what a scanning app or a signature puts at an edge. The layer of recognised text that
# some apps add is longer, except of a small receipt, and then the page is only read twice over.
MOSTLY_PICTURE = 0.5
LITTLE_TEXT = 300  # letters, of all its lines
# What counts as print on a drawn page: points this much darker or lighter than what is around them,
# so many of them close together. Dust is in more than one place; a single digit in small print has 30.
CONTRAST = 20
PRINT = 24
NEAR = 15  # to each side


class NotOpened(Exception):
    """`why`: "broken", "large" (too many points), "pages" (a picture of several), "pictures" (a document of
    nothing else), "password", "stopped" (time or memory), or one of formats.REFUSED: it is nothing nheww reads. `format`: of a document, once it is known.
    The words for the person are there too (formats.refusal)."""

    def __init__(self, why: str, format: str | None = None) -> None:
        super().__init__(why)
        self.why = why
        self.format = format


# --- in nheww ------------------------------------------------------------------------------------

_one_at_a_time = asyncio.Semaphore(1)


class Stopped(Exception):
    """The other process came to no answer: it took too long, or all the memory it may have."""


async def run_apart(module: str, *args: str, given: bytes | Path, seconds: float) -> bytes:
    """What a module of nheww's says when it runs in a process of its own. Whatever is run like this
    takes turns, so that the memory of one is all they take together. Raises Stopped."""
    async with _one_at_a_time:
        with contextlib.ExitStack() as opened:
            source: Any = asyncio.subprocess.PIPE
            if isinstance(given, Path):
                source = opened.enter_context(given.open("rb"))
            process = await asyncio.create_subprocess_exec(
                sys.executable, "-I", "-m", module, *args,
                stdin=source,
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.DEVNULL,  # it may repeat what it was given
                env={},
            )  # fmt: skip
            try:
                async with asyncio.timeout(seconds):
                    said, _ = await process.communicate(None if isinstance(given, Path) else given)
            except TimeoutError:
                raise Stopped("it took too long") from None
            finally:
                if process.returncode is None:
                    process.kill()
                    await process.wait()
    if process.returncode != 0:
        raise Stopped(f"it ended with {process.returncode}")
    return said


async def apart(work: str, data: bytes | Path, *which: int) -> dict[str, Any]:
    """Do one of WORKS on a file, given as its bytes or as where it is; `which` part of it, for the
    works that ask. Raises NotOpened."""
    try:
        said = await run_apart(__name__, work, *map(str, which), given=data, seconds=SECONDS)
    except Stopped as exc:
        log.warning("%s of a file did not end well: %s", work, exc)
        raise NotOpened("stopped") from None
    answer = json.loads(said)
    if why := answer.get("why"):
        raise NotOpened(why, answer.get("format"))
    return answer


# --- in the other process --------------------------------------------------------------------------


def _open_picture(data: bytes) -> Any:
    import pi_heif
    from PIL import (  # noqa: F401 - each format is known once its module is there
        AvifImagePlugin,
        BmpImagePlugin,
        GifImagePlugin,
        Image,
        JpegImagePlugin,
        PngImagePlugin,
        TiffImagePlugin,
        WebPImagePlugin,
    )

    pi_heif.register_heif_opener()
    try:
        image = Image.open(io.BytesIO(data), formats=PICTURES)
    except Image.DecompressionBombError:
        raise NotOpened("large") from None
    if image.width * image.height > LARGEST_PICTURE:
        raise NotOpened("large")
    if image.format == "TIFF" and _pages_of(image) > 1:
        raise NotOpened("pages")  # what a scanner or a fax makes: only the first would be seen
    return image


def _pages_of(image: Any) -> int:
    """How many pictures there are in a TIFF, without the small ones that only stand for another."""
    pages = 0
    for number in range(min(image.n_frames, 10)):
        image.seek(number)
        pages += not image.tag_v2.get(254, 0) & 1
    image.seek(0)
    return pages


def _jpeg(image: Any, quality: int) -> bytes:
    """Only the points: whatever else the file said (where, when, with what) is not carried over."""
    from PIL import Image

    clean = Image.new("RGB", image.size, "white")
    clean.paste(image, mask=image.getchannel("A") if image.mode == "RGBA" else None)
    out = io.BytesIO()
    clean.save(out, "JPEG", quality=quality, optimize=True)
    return out.getvalue()


def picture(data: bytes) -> dict[str, Any]:
    """The picture as it is kept, upright and without anything but its points, and a small one."""
    from PIL import Image, ImageOps

    image = _open_picture(data)
    width, height = image.size
    scale = min(1.0, math.sqrt(KEPT_POINTS / (width * height)), LONGEST_SIDE / max(width, height))
    size = (max(1, round(width * scale)), max(1, round(height * scale)))
    image.draft("RGB", size)  # a JPEG is opened at about that size, which takes far less memory
    image.load()
    if image.mode not in ("RGB", "RGBA"):
        image = image.convert("RGBA" if image.has_transparency_data else "RGB")
    if image.size != size:
        exif = image.getexif()
        image = image.resize(size, Image.Resampling.LANCZOS)
        image.info["exif"] = exif.tobytes()
    image = ImageOps.exif_transpose(image)
    kept = _jpeg(image, 85)
    ratio = min(1.0, SMALL[0] / image.width)
    small = image.crop((0, 0, image.width, min(image.height, math.ceil(SMALL[1] / ratio))))
    small.thumbnail(SMALL, Image.Resampling.LANCZOS)
    return {
        "width": image.width,
        "height": image.height,
        "kept": base64.b64encode(kept).decode(),
        "small": base64.b64encode(_jpeg(small, 70)).decode(),
    }


def pieces(data: bytes) -> dict[str, Any]:
    """The picture from the top to the bottom, in pieces the model sees without losing detail."""
    image = _open_picture(data)
    if image.width * image.height <= PIECE_POINTS:
        return {"pieces": [base64.b64encode(data).decode()]}
    return {"pieces": _cut(image)}


def _cut(image: Any) -> list[str]:
    width, height = image.size
    if width * height <= PIECE_POINTS:
        return [base64.b64encode(_jpeg(image, 90)).decode()]
    tall = PIECE_POINTS // width
    count = math.ceil((height - OVERLAP) / (tall - OVERLAP))
    tops = [round(n * (height - tall) / max(1, count - 1)) for n in range(count)]
    cut = [image.crop((0, top, width, min(height, top + tall))) for top in tops]
    return [base64.b64encode(_jpeg(piece, 90)).decode() for piece in cut]


# --- documents: a reader for each format ------------------------------------------------------------


def _open_pdf(data: bytes) -> Any:
    from pypdf import PdfReader

    reader = PdfReader(io.BytesIO(data))
    # Many are locked only against changes, and open with an empty password.
    if reader.is_encrypted and not reader.decrypt(""):
        raise NotOpened("password")
    return reader


def pdf(data: bytes) -> dict[str, Any]:
    if not len(_open_pdf(data).pages):
        raise NotOpened("broken")
    return {}


def pdf_pages(data: bytes) -> dict[str, Any]:
    """Read the text of the pages in order, whole, until one would pass a limit: from that page on
    none is read, so that what was read is always the beginning of the document without a gap.
    -> how many there are in all (`total`), the `texts`, the pages to look at (`scanned`: made
    of pictures, or empty; some have a little text too) and the ones past the limit (`beyond`)."""
    reader = _open_pdf(data)
    total = len(reader.pages)
    texts: dict[int, str] = {}
    scanned: list[int] = []
    beyond: list[int] = []
    lines = chars = 0
    for number in range(1, total + 1):
        if number > MAX_PAGES:
            beyond = list(range(number, total + 1))
            break
        try:
            text = reader.pages[number - 1].extract_text() or ""
        except Exception:  # one page that cannot be read is looked at as a scanned one is
            text = ""
        kept = [line.rstrip() for line in text.translate(HALVES).splitlines()]
        filled = [line for line in kept if line]
        if not filled:
            scanned.append(number)
            continue
        if sum(map(len, filled)) <= LITTLE_TEXT and _mostly_picture(data, number):
            scanned.append(number)
        lines += len(filled)
        chars += sum(len(line) for line in filled)
        if lines > MAX_LINES or chars > MAX_CHARS:
            beyond = list(range(number, total + 1))
            break
        texts[number] = "\n".join(kept)
    return {"total": total, "texts": texts, "scanned": scanned, "beyond": beyond}


def _mostly_picture(data: bytes, number: int) -> bool:
    """Do pictures cover most of the page? Asked at points spread over it, because scanners cut a page
    in strips and lay pictures on each other."""
    import pypdfium2
    from pypdfium2.raw import FPDF_PAGEOBJ_IMAGE

    try:
        page = pypdfium2.PdfDocument(data)[number - 1]
        left, bottom, right, top = page.get_bbox()
        places = []
        for picture in page.get_objects(filter=[FPDF_PAGEOBJ_IMAGE]):
            place, inside = picture.get_bounds(), picture.container
            while inside is not None:  # its place is told in the drawing it is part of
                place, inside = inside.get_matrix().on_rect(*place), inside.container
            places.append(place)
    except pypdfium2.PdfiumError:
        return False  # its text is all there is to go by
    across = [left + (right - left) * (n + 0.5) / 40 for n in range(40)]
    upwards = [bottom + (top - bottom) * (n + 0.5) / 40 for n in range(40)]
    covered = {
        (x, y)
        for x0, y0, x1, y1 in set(places)
        for x in across
        if x0 <= x <= x1
        for y in upwards
        if y0 <= y <= y1
    }
    return len(covered) >= MOSTLY_PICTURE * 40 * 40


def pdf_page(data: bytes, number: int) -> dict[str, Any]:
    """One page (from 1) drawn, in pieces as those of a picture. None when nothing is on it,
    or only text, which is read without drawing it."""
    import pypdfium2
    from pypdfium2.raw import FPDF_PAGEOBJ_TEXT

    page = pypdfium2.PdfDocument(data)[number - 1]
    width, height = page.get_size()
    if not (0 < width <= LARGEST_PAGE and 0 < height <= LARGEST_PAGE):
        raise NotOpened("large")
    points = width * height
    scale = max(math.sqrt(KEPT_POINTS / points), NARROWEST / width)
    scale = min(scale, math.sqrt(LARGEST_DRAWING / points), LONGEST_SIDE / width)
    image = page.render(scale=scale).to_pil().convert("RGB")
    empty = _nothing_on(image)
    if not empty and (text := [o for o in page.get_objects([FPDF_PAGEOBJ_TEXT], max_depth=1)]):
        for one in text:
            page.remove_obj(one)
        empty = _nothing_on(page.render(scale=scale).to_pil().convert("RGB"))
    if empty:
        _check_pictures(page)
        return {"pieces": None}
    return {"pieces": _cut(image)}


def _nothing_on(image: Any) -> bool:
    """Is it empty paper? Its shade, a shadow over it and some dust do not count."""
    from PIL import ImageChops, ImageFilter

    grey = image.convert("L").reduce(2)
    x, y = grey.width // 50, grey.height // 50  # the edge of the paper, seen by the scanner
    grey = grey.crop((x, y, grey.width - x, grey.height - y))
    around = grey.filter(ImageFilter.BoxBlur(12))
    marks = ImageChops.difference(grey, around).point(lambda by: 255 if by >= CONTRAST else 0)
    densest = marks.filter(ImageFilter.BoxBlur(NEAR)).getextrema()[1] / 255
    return densest * (2 * NEAR + 1) ** 2 < PRINT


def _check_pictures(page: Any) -> None:
    """A picture that cannot be opened is left out of the drawing without a word: such a page is
    not empty, it is one that was not read."""
    from pypdfium2.raw import FPDF_PAGEOBJ_IMAGE

    for picture in page.get_objects(filter=[FPDF_PAGEOBJ_IMAGE]):
        picture.get_bitmap()  # raises


def text(data: bytes) -> dict[str, Any]:
    return {}  # who found out what it is (formats.identify) has read it


# A line longer than this is taken as several, in the same place: programs write whole files, such as the
# XML of a nota fiscal, without one line break.
LONGEST_LINE = 1000


def text_lines(data: bytes) -> dict[str, Any]:
    """Read a text as it is written, until a line would pass a limit: from there on nothing is read.

    -> what every format but the PDF gives (perception.py): the `text`, for a document that fits one run; its
    `lines` that have something in them, each with its place (places.py); and the place where the
    reading `stopped`, or None, which quotes the words there when a part of that line was read. One that may have
    pictures in it says how many (`pictures`)."""
    lines: list[tuple[dict[str, int], str]] = []
    whole: list[str] = []
    chars = 0
    for row, written in enumerate(io.StringIO(decoded(data), newline=None), start=1):
        line = "" if written == "\n" else blanked(written)
        if not line:
            if whole[-2:] != ["", ""]:  # two empty lines say as much as a million
                whole.append("")
            continue
        whole.append("")
        for number, piece in enumerate(_divided(line)):
            chars += len(piece)
            if len(lines) == MAX_LINES or chars > MAX_CHARS:
                stopped = {"row": row} | ({"words": shortened(piece)} if number else {})
                return {"text": "\n".join(whole[:-1]), "lines": lines, "stopped": stopped}
            lines.append(({"row": row}, piece))
            whole[-1] += piece
    return {"text": "\n".join(whole), "lines": lines, "stopped": None}


def _divided(line: str) -> Iterator[str]:
    """In pieces of at most LONGEST_LINE, between two tags or two words if there are any, without those that are
    only spaces. One after the other: a line may be as long as the file."""
    at = 0
    while at < len(line):
        piece = line[at : at + LONGEST_LINE]
        if at + LONGEST_LINE < len(line):
            piece = piece[: piece.rfind("><") + 1 or piece.rfind(" ") + 1 or LONGEST_LINE]
        at += len(piece)
        if piece.strip():
            yield piece


def table_lines(tables: Iterable[Table]) -> dict[str, Any]:
    """Read tables row by row, one after the other, within the limits of one file: as text_lines does a text."""
    lines: list[tuple[dict[str, Any], str]] = []
    whole: list[str] = []
    chars = 0
    sheet = None
    for table in tables:
        for place, line in rendered(table, MAX_LINES + 1):
            pieces = list(_divided(line))
            chars += sum(map(len, pieces))
            if len(lines) + len(pieces) > MAX_LINES or chars > MAX_CHARS:
                return {"text": "\n".join(whole), "lines": lines, "stopped": place}
            if sheet != (sheet := place.get("sheet")):
                whole.append(f"[aba {sheet}]")
            whole.append(line)
            lines += [(place, piece) for piece in pieces]
    return {"text": "\n".join(whole), "lines": lines, "stopped": None}


def csv_lines(data: bytes) -> dict[str, Any]:
    written = decoded(data) or ""
    return table_lines([csv_table(written, csv_separator(written) or ";")])


def ofx_lines(data: bytes) -> dict[str, Any]:
    """-> also whether the file is `cut`: what comes after the last of the lines never arrived."""
    written = decoded(data) or ""
    found = table_lines([ofx_table(written)])
    if not found["lines"]:
        raise NotOpened("broken")
    return found | {"cut": is_cut(written)}


def unfolded_lines(data: bytes) -> dict[str, Any]:
    """Read an XML or a JSON record by record, whatever its layout, as text_lines does a text. Its lines are in no
    program that opens it, so where the reading stopped is told by the words there."""
    found, more = unfold.lines(decoded(data) or "")
    lines: list[tuple[dict[str, Any], str]] = []
    whole: list[str] = []
    chars = 0
    above = "/"
    for within, line in found:
        chars += len(line) + (len(within) if within != above else 0)
        if len(lines) == MAX_LINES or chars > MAX_CHARS:
            stopped = {"words": shortened(line)}
            return {"text": "\n".join(whole), "lines": lines, "stopped": stopped}
        if within != above:
            whole.append(f"[{within}]")
            above = within
        whole.append(line)
        lines.append(({"within": within}, line))
    stopped = {"words": shortened(lines[-1][1])} if more and lines else None
    return {"text": "\n".join(whole), "lines": lines, "stopped": stopped}


def sheet_lines(open_book: Callable[[bytes], Book]) -> Callable[[bytes], dict[str, Any]]:
    """-> also the names of the sheets that are `hidden`, which are not read, and the places of the rows with a
    formula that has no result (`unsolved`)."""

    def read(data: bytes) -> dict[str, Any]:
        try:
            book = open_book(data)
            unsolved: list[dict[str, Any]] = []
            found = table_lines(tables(book, unsolved))
        except Locked:
            raise NotOpened("password") from None
        if not found["lines"] and not found["stopped"]:
            raise NotOpened("hidden" if book.hidden else "empty")
        read = {(place["sheet"], place["row"]) for place, _ in found["lines"]}
        return found | {
            "hidden": book.hidden,
            "unsolved": [place for place in unsolved if (place["sheet"], place["row"]) in read],
        }

    return read


xlsx_lines, xls_lines, ods_lines = map(sheet_lines, (xlsx_book, xls_book, ods_book))


def _word(format: str, data: bytes) -> tuple[list[tuple[dict[str, int], str]], int]:
    def enough(lines: int, chars: int) -> bool:
        return lines > MAX_LINES or chars > MAX_CHARS

    try:
        return word.read(format, data, enough)
    except word.Refused as exc:
        raise NotOpened(exc.why) from None


def word_opens(format: str, data: bytes) -> None:
    """Can it be read, and is there anything in it that nheww reads?"""
    lines, pictures = _word(format, data)
    if not lines:
        raise NotOpened("pictures" if pictures else "empty")


def word_lines(format: str, data: bytes) -> dict[str, Any]:
    """As `text_lines`. It has no numbers that a person could count, so where the reading stopped is told
    by the words there, unless it is in a table."""
    found, pictures = _word(format, data)
    lines: list[tuple[dict[str, int], str]] = []
    whole: list[str] = []
    chars = 0
    stopped: dict[str, Any] | None = None
    for place, line in found:
        whole.append("")
        for number, piece in enumerate(_divided(line)):
            chars += len(piece)
            if len(lines) == MAX_LINES or chars > MAX_CHARS:
                stopped = place | ({"words": shortened(piece)} if number or not place else {})
                break
            lines.append((place, piece))
            whole[-1] += piece
        if stopped:
            break
    return {"text": "\n".join(whole), "lines": lines, "stopped": stopped, "pictures": pictures}


# Of each format, whether it can be opened at all, asked when it arrives, before anyone waits for it to be
# read; and how it is read into lines.
READERS: dict[str, tuple[Callable[[bytes], Any], Callable[[bytes], dict[str, Any]]]] = {
    "pdf": (pdf, pdf_pages),
    "text": (text, text_lines),
    "xml": (text, unfolded_lines),
    "json": (text, unfolded_lines),
    "docx": (partial(word_opens, "docx"), partial(word_lines, "docx")),
    "odt": (partial(word_opens, "odt"), partial(word_lines, "odt")),
    "csv": (text, csv_lines),
    # Opened as they are read: one that is too much, or has nothing whole in it, is refused at once, and not after
    # it was accepted.
    "ofx": (ofx_lines, ofx_lines),
    "xlsx": (xlsx_lines, xlsx_lines),
    "xls": (xls_lines, xls_lines),
    "ods": (ods_lines, ods_lines),
}


def document(data: bytes) -> dict[str, Any]:
    """What is it, and can it be read? Asked when a file that is no picture arrives. -> its `format`."""
    format = identify(data)
    if format not in FORMATS:
        raise NotOpened(format)
    try:
        READERS[format][0](data)
    except NotOpened as exc:
        raise NotOpened(exc.why, format) from exc
    except MemoryError:
        raise NotOpened("stopped", format) from None
    except Exception as exc:
        raise NotOpened("broken", format) from exc
    return {"format": format}


WORKS: dict[str, Callable[..., dict[str, Any]]] = {
    "picture": picture,
    "pieces": pieces,
    "document": document,
    **{f"read {format}": read for format, (_, read) in READERS.items()},
    "pdf_page": pdf_page,
}


def main() -> None:
    confine(MEMORY, SECONDS)
    try:
        answer = WORKS[sys.argv[1]](sys.stdin.buffer.read(), *map(int, sys.argv[2:]))
    except NotOpened as exc:
        answer = {"why": exc.why, "format": exc.format}
    except MemoryError:
        answer = {"why": "stopped"}
    except Exception:
        answer = {"why": "broken"}
    sys.stdout.write(json.dumps(answer))


if __name__ == "__main__":
    main()
