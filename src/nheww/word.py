"""Reading a Word document (DOCX) or the like of LibreOffice and Google (ODT): its paragraphs and its tables, in the
order in which they stand. Only called in the process of apart.py.

Both are a ZIP with XML (package.py), and differ in how things are called. Each is turned into the same few blocks here
(`_Docx`, `_Odt`), and those into lines in one place (`_Lines`).

Only what is named below is read. Nothing is run, and nothing outside the file is looked for: a link, a
linked picture or file, a macro and the instructions of a field are passed over.
"""

from __future__ import annotations

import posixpath
import re
from collections.abc import Callable, Iterable, Iterator
from dataclasses import dataclass, field
from typing import Any

from .formats import NotOpened, blanked, one_line
from .package import Element, Package
from .package import get as _get
from .package import tag as _name

REPEATED = 200  # how often one cell or space of an ODT may stand for several

Spot = dict[str, int]  # of a line, as places.Place keeps it


@dataclass
class _Paragraph:
    text: str
    after: list[Any] = field(default_factory=list)  # blocks: its text boxes and footnotes


@dataclass
class _Table:
    rows: list[list[list[Any]]]  # each has cells, and each of those has blocks


def _child(element: Element | None, *path: str) -> Element | None:
    for name in path:
        if element is None:
            return None
        element = next((one for one in element if _name(one) == name), None)
    return element


def _is_on(element: Element | None) -> bool:
    return element is not None and _get(element, "val") not in ("0", "false", "off")


def _times(element: Element, name: str, *cells: list[Any]) -> int:
    """How often it stands there. What has a table in it is never repeated: a few of those inside each other
    would be more than there is time for."""
    said = _get(element, name) or "1"
    if not said.isdecimal() or any(isinstance(block, _Table) for cell in cells for block in cell):
        return 1
    return min(int(said), REPEATED)


# --- DOCX -------------------------------------------------------------------------------------------


class _Docx:
    # Settings, the instructions of fields ("HYPERLINK https://..."), and what was deleted, or moved away, while
    # changes were tracked. What was added or moved here stands in others, which are read.
    PASSED_OVER = frozenset(
        ("pPr", "rPr", "sdtPr", "sdtEndPr", "instrText", "del", "moveFrom", "delText", "delInstrText", "rt")
    )  # fmt: skip
    PICTURES = frozenset(("pic", "imagedata", "object", "chart", "relIds"))  # relIds: a SmartArt
    SPACES = {"tab": "\t", "ptab": "\t", "br": "\n", "cr": "\n", "noBreakHyphen": "-"}

    def __init__(self, package: Package) -> None:
        self.package = package
        self.pictures = 0
        self.main = next(
            (target for kind, target, _ in self._related("") if kind == "officeDocument"),
            "word/document.xml",
        )
        self.related = list(self._related(self.main))
        self.sections: list[Element] = []
        # Each stands once, where the text refers to it.
        self.notes = {
            (kind, _get(note, "id")): note
            for kind in ("footnote", "endnote")
            for root in self._trees(f"{kind}s")
            for note in root
        }

    def _related(self, part: str) -> Iterator[tuple[str, str, str | None]]:
        """The other parts that a part names: what each is to it, its name and its number there. Never
        anything outside the file."""
        folder, name = posixpath.split(part)
        root = self.package.tree(posixpath.join(folder, "_rels", f"{name}.rels"))
        for one in root if root is not None else ():
            if _get(one, "TargetMode") != "External":
                target = posixpath.normpath(posixpath.join("/", folder, _get(one, "Target") or ""))
                yield (
                    (_get(one, "Type") or "").rpartition("/")[2],
                    target.lstrip("/"),
                    _get(one, "Id"),
                )

    def _trees(self, kind: str) -> Iterator[Element]:
        for found, target, _ in self.related:
            if found == kind and (root := self.package.tree(target)) is not None:
                yield root

    def body(self) -> Iterator[Any]:
        return self.blocks(self.package.children(self.main, "document", "body"))

    def around(self) -> tuple[list[list[Any]], list[list[Any]]]:
        """The headers and the footers that are shown, each once. Asked after the body, whose sections name them."""
        evens = any(_is_on(_child(root, "evenAndOddHeaders")) for root in self._trees("settings"))
        targets = {id: target for _, target, id in self.related}
        found: dict[str, dict[str, list[Any]]] = {"headerReference": {}, "footerReference": {}}
        for section in self.sections:
            for one in section:
                kind, pages = _name(one), _get(one, "type")
                target = targets.get(_get(one, "id"))
                if kind not in found or target is None or target in found[kind]:
                    continue
                if pages == "even" and not evens:
                    continue
                if pages == "first" and not _is_on(_child(section, "titlePg")):
                    continue
                root = self.package.tree(target)
                found[kind][target] = [] if root is None else list(self.blocks(root))
        return list(found["headerReference"].values()), list(found["footerReference"].values())

    def blocks(self, elements: Iterable[Element]) -> Iterator[Any]:
        joined = _Paragraph("")  # what a deleted end of a paragraph leaves for the next one
        for block, ends in self._blocks(elements):
            if isinstance(block, _Paragraph):
                block = _Paragraph(joined.text + block.text, joined.after + block.after)
                joined = _Paragraph("")
                if not ends:
                    joined = block
                    continue
            elif joined.text or joined.after:
                yield joined
                joined = _Paragraph("")
            yield block
        if joined.text or joined.after:
            yield joined

    def _blocks(self, elements: Iterable[Element]) -> Iterator[tuple[Any, bool]]:
        """Each with whether it ends there."""
        for element in elements:
            match _name(element):
                case "p":
                    if (section := _child(element, "pPr", "sectPr")) is not None:
                        self.sections.append(section)
                    mark = _child(element, "pPr", "rPr")
                    gone = _child(mark, "del") is not None or _child(mark, "moveFrom") is not None
                    yield self._paragraph(element), not gone
                case "tbl":
                    yield _Table(list(self._rows(element))), True
                case "sectPr":
                    self.sections.append(element)
                case "altChunk":  # another document, of another format, inside this one
                    raise NotOpened("broken")
                case name if name not in self.PASSED_OVER:
                    yield from self._blocks(element)

    def _rows(self, table: Element) -> Iterator[list[list[Any]]]:
        for row in self._among(table, "tr"):
            if _child(row, "trPr", "del") is None:
                cells: list[list[Any]] = []
                for cell in self._among(row, "tc"):
                    if _child(cell, "tcPr", "cellDel") is None:
                        cells.append(list(self.blocks(cell)))
                        # One as wide as several is followed by empty ones, so that columns stay columns.
                        wide = _child(cell, "tcPr", "gridSpan")
                        cells += [[]] * (_times(wide, "val") - 1 if wide is not None else 0)
                yield cells

    def _among(self, element: Element, name: str) -> Iterator[Element]:
        """The rows of a table or the cells of a row, also those in a field to be filled in."""
        for one in element:
            if _name(one) == name:
                yield one
            elif _name(one) in ("sdt", "sdtContent", "customXml", "ins", "moveTo"):
                yield from self._among(one, name)

    def _paragraph(self, element: Element) -> _Paragraph:
        out: list[str] = []
        after: list[Any] = []
        self._inline(element, out, after)
        return _Paragraph("".join(out), after)

    def _inline(self, element: Element, out: list[str], after: list[Any]) -> None:
        for one in element:
            name = _name(one)
            if name in self.PASSED_OVER:
                continue
            if name == "t":
                out.append(one.text or "")
            elif name in self.SPACES:
                out.append(self.SPACES[name])
            elif name in self.PICTURES:
                self.pictures += 1
            elif name == "txbxContent":
                after.extend(self.blocks(one))
            elif name in ("footnoteReference", "endnoteReference"):
                note = self.notes.pop((name.removesuffix("Reference"), _get(one, "id")), None)
                after.extend(self.blocks(note) if note is not None else ())
            elif name == "AlternateContent":
                self._alternate(one, out, after)
            else:
                self._inline(one, out, after)

    def _alternate(self, element: Element, out: list[str], after: list[Any]) -> None:
        """The same thing twice, for a new program and for an old one: the first that says anything."""
        for way in element:
            before = len(out), len(after), self.pictures
            self._inline(way, out, after)
            if before != (len(out), len(after), self.pictures):
                return


# --- ODT --------------------------------------------------------------------------------------------


class _Odt:
    # What was deleted while changes were tracked is kept in `tracked-changes`, out of the text.
    PASSED_OVER = frozenset(
        (
            "tracked-changes", "annotation", "forms", "note-citation", "ruby-text", "event-listeners",
            "table-of-content-source", "alphabetical-index-source", "illustration-index-source", "object-index-source",
            "table-index-source", "user-index-source", "bibliography-source",
        )
    )  # fmt: skip
    # What is drawn in a paragraph, or beside it: it may have text of its own.
    DRAWN = frozenset(
        ("frame", "custom-shape", "rect", "ellipse", "circle", "line", "polyline", "polygon", "path", "connector",
         "caption", "measure", "g")
    )  # fmt: skip

    def __init__(self, package: Package) -> None:
        package.check_password()
        self.package = package
        self.pictures = 0

    def body(self) -> Iterator[Any]:
        return self.blocks(self.package.children("content.xml", "document-content", "body", "text"))

    def around(self) -> tuple[list[list[Any]], list[list[Any]]]:
        headers: list[list[Any]] = []
        footers: list[list[Any]] = []
        root = self.package.tree("styles.xml")
        masters = _child(root, "master-styles")
        if root is None or masters is None:
            return headers, footers
        pages = {_get(one, "name"): one for one in masters if _name(one) == "master-page"}
        styles = [
            *self.package.children("content.xml", "document-content", "automatic-styles"),
            *(one for part in root for one in part if _name(one) == "style"),
        ]
        # The first page has the first one, unless a style asks for another; each says which follows it.
        used = [next(iter(pages), None), *(_get(style, "master-page-name") for style in styles)]
        for name in used:  # it grows meanwhile
            if name is None or (page := pages.pop(name, None)) is None:
                continue
            used.append(_get(page, "next-style-name"))
            for one in page:
                if _get(one, "display") == "false":
                    continue
                if _name(one).startswith("header"):
                    headers.append(list(self.blocks(one)))
                elif _name(one).startswith("footer"):
                    footers.append(list(self.blocks(one)))
        return headers, footers

    def blocks(self, elements: Iterable[Element]) -> Iterator[Any]:
        for element in elements:
            name = _name(element)
            if name in self.PASSED_OVER:
                continue
            if name in ("p", "h"):
                out: list[str] = []
                after: list[Any] = []
                self._inline(element, out, after)
                yield _Paragraph("".join(out), after)
            elif name == "table":
                yield _Table(list(self._rows(element)))
            elif name == "frame":
                yield from self._frame(element)
            else:  # a list, a section, an index
                yield from self.blocks(element)

    def _frame(self, element: Element) -> Iterator[Any]:
        """A text box, or a picture, which may be there in several formats."""
        boxes = [one for one in element if _name(one) in ("text-box", "table")]
        if boxes:
            yield from self.blocks(boxes)
        elif any(_name(one) in ("image", "object", "object-ole") for one in element):
            self.pictures += 1

    def _rows(self, table: Element) -> Iterator[list[list[Any]]]:
        for one in table:
            if _name(one) == "table-row":
                row: list[list[Any]] = []
                for cell in one:
                    # One that is covered by another has nothing that anybody sees.
                    seen = cell if _name(cell) == "table-cell" else ()
                    blocks = list(self.blocks(seen))
                    row += [blocks] * _times(cell, "number-columns-repeated", blocks)
                for _ in range(_times(one, "number-rows-repeated", *row)):
                    yield row
            elif _name(one) in ("table-header-rows", "table-rows", "table-row-group"):
                yield from self._rows(one)

    def _inline(self, element: Element, out: list[str], after: list[Any]) -> None:
        # Spaces and line breaks in the XML itself are one space.
        out.append(_spaced(element.text))
        for one in element:
            name = _name(one)
            if name in self.DRAWN:
                after.extend(self.blocks([one]))
            elif name == "note":
                after.extend(self.blocks(one))
            elif name == "s":
                out.append(" " * _times(one, "c"))
            elif name == "tab":
                out.append("\t")
            elif name == "line-break":
                out.append("\n")
            elif name not in self.PASSED_OVER:
                self._inline(one, out, after)
            out.append(_spaced(one.tail))


def _spaced(text: str | None) -> str:
    if not text:
        return ""
    return re.sub(r"[ \t\r\n]+", " ", text)


# --- lines ------------------------------------------------------------------------------------------


class _Lines:
    """Blocks as lines, each with its place: only one in a table has any that a person would find."""

    def __init__(self) -> None:
        self.tables = 0

    def of(self, blocks: Iterable[Any], spot: Spot | None = None) -> Iterator[tuple[Spot, str]]:
        """`spot`: None in the text itself, whose tables are counted."""
        for block in blocks:
            if isinstance(block, _Table):
                counted = spot is None
                self.tables += counted
                for number, row in enumerate(block.rows, start=1):
                    here = {"table": self.tables, "row": number} if counted else spot or {}
                    yield from self._row(row, here)
                continue
            for line in block.text.split("\n"):
                yield spot or {}, blanked(line).strip()
            yield from self.of(block.after, spot or {})

    def _row(self, cells: list[list[Any]], spot: Spot) -> Iterator[tuple[Spot, str]]:
        """One line, with its cells apart. A table inside a cell has rows of its own, which stand between
        what is before it and after it. A cell that is alone in its row is a frame around paragraphs."""
        filled = [
            cell
            for cell in cells
            if any(isinstance(b, _Table) or b.text.strip() or b.after for b in cell)
        ]
        if len(filled) == 1:
            yield from self.of(filled[0], spot)
            return
        said: list[list[str]] = []
        after: list[Any] = []
        for cell in cells:
            said.append([])
            for block in cell:
                if isinstance(block, _Table):
                    yield spot, _joined(said)
                    said = [[]]
                    yield from self.of([block], spot)
                else:
                    said[-1].append(block.text)
                    after += block.after
        yield spot, _joined(said)
        yield from self.of(after, spot)


def _joined(cells: list[list[str]]) -> str:
    texts = [one_line(" ".join(cell)) for cell in cells]
    return " | ".join(texts).rstrip(" |") if any(texts) else ""


def read(
    format: str, data: bytes, enough: Callable[[int, int], bool]
) -> tuple[list[tuple[Spot, str]], int]:
    """-> the lines that have something in them, and how many pictures are in the document. `enough`: whether,
    with so many lines and characters, it is past what is read of one file. Raises NotOpened."""
    package = Package(data)
    document = (_Docx if format == "docx" else _Odt)(package)
    shown = _Lines()
    body: list[tuple[Spot, str]] = []
    chars = 0
    for spot, line in shown.of(document.body()):
        # What comes later is still gone through: the headers and the pictures are known at its end.
        if line and not enough(len(body), chars):
            body.append((spot, line))
            chars += len(" ".join(line.split()))  # a row of spaces may be left out of what is read
    headers, footers = document.around()
    before, after = (
        # Those of the first page or of another section often say the same.
        list(dict.fromkeys(line for part in parts for _, line in shown.of(part, {}) if line))
        for parts in (headers, footers)
    )
    return [
        *(({}, line) for line in before),
        *body,
        *(({}, line) for line in after),
    ], document.pictures
