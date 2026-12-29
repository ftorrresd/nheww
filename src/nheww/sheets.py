"""Spreadsheets: XLSX, XLS and ODS as tables (tables.py), one for each sheet that is not hidden.

A cell is read as what it shows: the result of a formula, a day as a day, an amount with its cents, whatever its format
leaves out of them. XLSX and ODS are a ZIP with XML, read from the file itself: the readers there are do not tell a
formula that was saved without its result, or one whose result is an error, from an empty cell. XLS is read by
xlrd. Nothing in a file is ever run: a formula, a macro or a link to another file is not even looked at.

This runs in the process of apart.py: it reads what somebody sent. Rows are looked at only until there are more
than are read of one file, and a cell far away from the others costs no more than any other.
"""

from __future__ import annotations

import io
import os
import re
import struct
import zipfile
from collections.abc import Iterable, Iterator, Mapping, Sequence
from dataclasses import dataclass, field, replace
from datetime import datetime, timedelta
from decimal import ROUND_HALF_UP, Decimal
from typing import IO, Any
from xml.etree import ElementTree
from xml.etree.ElementTree import Element

from .documents import MAX_CHARS, MAX_LINES
from .formats import NO_RESULT, one_line
from .tables import Table

LONGEST_NAME = 60  # of a sheet. Excel's own have 31 letters at most


class Locked(Exception):
    """It is closed with a password."""


@dataclass(frozen=True)
class Cell:
    text: str
    number: bool = False  # an amount or a count, no day and no word
    unsolved: bool = False  # a formula whose result is not in the file


Cells = dict[int, Cell]  # by column, from 1; only the ones with something in them


def _tidy(cell: Cell | None) -> Cell | None:
    """As it is counted and shown: some programs fill every cell with spaces. None when nothing is left of it."""
    if cell is None or not (text := one_line(cell.text)):
        return None
    return cell if text == cell.text else replace(cell, text=text)


Merged = tuple[int, int, int, int]  # first row, last row, first column, last column; from 1


@dataclass
class Sheet:
    name: str
    rows: Iterable[tuple[int, Cells]]  # in order; empty ones may be left out
    merged: list[Merged] = field(default_factory=list)


@dataclass
class Book:
    sheets: Iterable[Sheet]  # the visible ones
    hidden: list[str]


def tables(book: Book, unsolved: list[dict[str, Any]]) -> Iterator[Table]:
    """One for each visible sheet. The places of the rows with a formula that has no result are added to `unsolved`."""
    for sheet in book.sheets:
        yield _table(sheet, unsolved)


def _table(sheet: Sheet, unsolved: list[dict[str, Any]]) -> Table:
    rows: list[tuple[int, Cells]] = []
    chars = 0
    for row, cells in _spread(sheet):
        rows.append((row, cells))
        chars += sum(len(cell.text) for cell in cells.values())
        # What comes after this is past the limits, whatever `rendered` leaves out of it.
        if len(rows) > MAX_LINES or chars > 3 * MAX_CHARS:
            break
    columns = sorted({column for _, cells in rows for column in cells})  # without the empty ones
    across: dict[int, list[Merged]] = {}
    for merged in sheet.merged:
        if merged[3] > merged[2]:
            across.setdefault(merged[0], []).append(merged)

    def place(row: int) -> dict[str, Any]:
        return {"sheet": sheet.name, "row": row}

    def given() -> Iterator[tuple[dict[str, Any], list[str]]]:
        before = 0
        for row, cells in rows:
            if row > before + 1:
                yield place(row - 1), []
            before = row
            if any(cell.unsolved for cell in cells.values()):
                unsolved.append(place(row))
            yield place(row), [cells[n].text if n in cells else "" for n in columns]

    def heading(at: Mapping[str, Any], cells: Sequence[str]) -> list[str]:
        """A name over several columns is that of each. Every column has one, if only an empty one."""
        named = [*cells, *[""] * (len(columns) - len(cells))]
        for _, _, first, last in across.get(at["row"], ()):
            over = [n for n, column in enumerate(columns) if first <= column <= last]
            for n in over[1:]:
                named[n] = named[n] or named[over[0]]
        return named

    return Table(given(), heading_from=heading)


def _spread(sheet: Sheet) -> Iterator[tuple[int, Cells]]:
    """The rows with something in them. What is merged over several rows is said in each of them: a day or a word
    as it is, and of an amount only where it stands, or it would be counted once for every row."""
    waiting = sorted((merged for merged in sheet.merged if merged[1] > merged[0]), reverse=True)
    over: list[tuple[Merged, Cell]] = []
    for row, own in sheet.rows:
        if not own:
            continue
        cells = dict(own)
        over = [(merged, cell) for merged, cell in over if merged[1] >= row]
        for merged, cell in over:
            cells.setdefault(merged[2], cell)
        while waiting and waiting[-1][0] <= row:
            merged = waiting.pop()
            if merged[0] == row and (cell := own.get(merged[2])):
                over.append((merged, Cell(f"(na linha {row})") if cell.number else cell))
        yield row, cells


# --- what a cell shows ------------------------------------------------------------------------------

_MARKS = {"USD": "US$", "EUR": "€", "GBP": "£"}
_OURS = ("", "R$", "BRL", "$")  # a bare "$" is whatever the country of the computer has
MOST_DECIMALS = 4


@dataclass(frozen=True)
class Shape:
    """What the format of a number says about it."""

    decimals: int | None = None  # None: as many as it has
    percent: bool = False
    currency: str = ""
    moment: bool = False  # it is a day, an hour or both
    span: bool = False  # hours that go on after 24


def _shape(code: str) -> Shape:
    """Of a format as Excel writes it, "dd/mm/yyyy" or "[$R$-416] #,##0.00;-0.00"."""
    code = re.sub(r"\\.|[_*].", "", code)
    currency = ""
    if told := re.search(r"\[\$([^\]-]*)(?:-([0-9A-Fa-f]+))?\]", code):
        dollars = told[1] == "$" and (told[2] or "").lstrip("0") == "409"
        currency = "US$" if dollars else told[1].strip()
    elif written := re.search(r"US\$|€|£", code):
        currency = written[0]
    code = re.sub(r'"[^"]*"|US\$', "", code).split(";")[0]
    span = re.search(r"\[(?:h+|m+|s+)\]", code, re.IGNORECASE) is not None
    code = re.sub(r"\[[^\]]*\]", "", code)
    if span or re.search(r"[dmyhs]", code, re.IGNORECASE):
        return Shape(moment=True, span=span)
    digits = re.search(r"[0#?](?:\.([0#?]*))?(?=[^0#?.,]*$)", code)
    if digits is None or "/" in code or "E" in code.upper():
        return Shape(currency=_mark(currency))  # "General", a fraction, 1,2E+03
    return Shape(len(digits[1] or ""), "%" in code, _mark(currency))


def _mark(currency: str) -> str:
    return "" if currency in _OURS else _MARKS.get(currency, currency)[:5]


def _number(value: float, shape: Shape = Shape()) -> Cell:  # noqa: B008 - it is frozen
    if not abs(value) < 1e15:
        return Cell(str(value), number=True)
    exact = Decimal(f"{value:.15g}")  # as every spreadsheet program has it
    if shape.percent:
        decimals = 2 if shape.decimals is None else min(shape.decimals, MOST_DECIMALS)
        return Cell(f"{_written(exact * 100, decimals)}%", number=True)
    if exact == exact.to_integral_value() and not shape.decimals:
        text = str(int(exact))
    elif shape.decimals is None:
        has = -exact.quantize(Decimal("0.0001"), ROUND_HALF_UP).normalize().as_tuple().exponent  # type: ignore[operator]
        text = _written(exact, max(2, has))
    else:
        text = _written(exact, min(max(2, shape.decimals), MOST_DECIMALS))
    return Cell(f"{shape.currency} {text}".strip(), number=True)


def _written(value: Decimal, decimals: int) -> str:
    """1234.5 -> "1.234,50" """
    shown = f"{value.quantize(Decimal(1).scaleb(-decimals), ROUND_HALF_UP):,.{decimals}f}"
    return shown.translate(str.maketrans(",.", ".,"))


def _moment(value: float, shape: Shape, from_1904: bool) -> Cell:
    """A day, an hour or both, which a file has as the days since the beginning of 1900 or of 1904."""
    seconds = round(value * 86400)
    if value < 0 or value >= 2958466:  # past the year 9999
        return _number(value)
    if shape.span or value < 1:
        return Cell(_hour(seconds))
    # The 29th of February of 1900, which Excel counts, never was.
    begins = datetime(1904, 1, 1) if from_1904 else datetime(1899, 12, 30 if value >= 60 else 31)
    return Cell(_day(begins + timedelta(seconds=seconds)))


def _day(moment: datetime) -> str:
    """With its hour, if it has one, also when the format of the cell shows only the day."""
    hour = moment.hour * 3600 + moment.minute * 60 + moment.second
    day = f"{moment.day:02}/{moment.month:02}/{moment.year:04}"
    return f"{day} {_hour(hour)}" if hour else day


def _hour(seconds: int) -> str:
    shown = f"{seconds // 3600:02}:{seconds // 60 % 60:02}"
    return f"{shown}:{seconds % 60:02}" if seconds % 60 else shown


_ISO = re.compile(r"(\d{4})-(\d\d)-(\d\d)(?:[T ](\d\d):(\d\d)(?::(\d\d))?.*)?")


def _iso(value: str) -> Cell:
    """2026-12-02T14:33:00"""
    found = _ISO.fullmatch(value.strip())
    try:
        return Cell(
            _day(datetime(*(int(part or 0) for part in found.groups()))) if found else value
        )  # type: ignore[arg-type]
    except ValueError:
        return Cell(value)


def _yes(value: bool) -> Cell:
    return Cell("VERDADEIRO" if value else "FALSO")


# --- XML in a ZIP -----------------------------------------------------------------------------------


def _tag(element: Element) -> str:
    """Without its namespace: a strict XLSX has others, with the same names."""
    return element.tag.rpartition("}")[2]


def _said(element: Element) -> dict[str, str]:
    """Its attributes, without the namespaces."""
    return {name.rpartition("}")[2]: value for name, value in element.attrib.items()}


def _events(source: IO[bytes], *which: str) -> Iterator[tuple[str, Element]]:
    try:
        # expat refuses entities that grow without end, and never opens another file; the process has its limits.
        yield from ElementTree.iterparse(source, which)  # noqa: S314
    except ElementTree.ParseError as exc:
        if exc.code == 1:  # expat's own "out of memory"
            raise MemoryError from exc
        raise


class _Parts:
    """The files in a ZIP, by their names, however the program that made it wrote the bars."""

    def __init__(self, data: bytes) -> None:
        self._zip = zipfile.ZipFile(io.BytesIO(data))
        self._names = {self._plain(name): name for name in self._zip.namelist()}

    @staticmethod
    def _plain(name: str) -> str:
        return name.replace("\\", "/").lstrip("/").lower()

    def __contains__(self, name: str) -> bool:
        return self._plain(name) in self._names

    def open(self, name: str) -> IO[bytes]:
        return self._zip.open(self._names[self._plain(name)])

    def whole(self, name: str) -> Iterator[Element]:
        """The elements of a small one, each once it is complete."""
        if name in self:
            with self.open(name) as source:
                for _, element in _events(source, "end"):
                    yield element


# --- XLSX -------------------------------------------------------------------------------------------

# The formats a file only names by their number (ECMA-376, 18.8.30): the ones that say something here.
_BUILT_IN = {
    **dict.fromkeys((1, 3, 37, 38, 41, 42, 5, 6), "0"),
    **dict.fromkeys((2, 4, 7, 8, 39, 40, 43, 44), "0.00"),
    9: "0%",
    10: "0.00%",
    **dict.fromkeys((*range(14, 23), *range(27, 37), 45, 47, *range(50, 59)), "d/m/y"),
    46: "[h]:mm:ss",
}


def xlsx_book(data: bytes) -> Book:
    parts = _Parts(data)
    book = "xl/workbook.xml"
    for element in parts.whole("_rels/.rels"):
        said = _said(element)
        if said.get("Type", "").endswith("/officeDocument"):
            book = said["Target"].lstrip("/")
    folder, _, name = book.rpartition("/")
    parts_of = {
        said["Id"]: (said.get("Type", ""), said.get("Target", ""))
        for element in parts.whole(f"{folder}/_rels/{name}.rels")
        if "Id" in (said := _said(element))
    }

    def path(target: str) -> str:
        whole = target if target.startswith("/") else f"{folder}/{target}"
        return os.path.normpath(whole).lstrip("/")

    from_1904 = False
    found: list[tuple[str, str]] = []
    hidden: list[str] = []
    if book not in parts:
        raise ValueError("no workbook")
    for element in parts.whole(book):
        said = _said(element)
        if _tag(element) == "workbookPr":
            from_1904 = said.get("date1904") in ("1", "true")
        elif _tag(element) == "sheet":
            kind, target = parts_of.get(said.get("id", ""), ("", ""))
            if not kind.endswith("/worksheet"):
                continue  # a sheet that is a chart, or one with macros
            if said.get("state", "visible") == "visible":
                found.append((_name(said["name"]), path(target)))
            else:
                hidden.append(_name(said["name"]))
    strings, styles = (
        next((path(target) for kind, target in parts_of.values() if kind.endswith(end)), "")
        for end in ("/sharedStrings", "/styles")
    )
    about = _About(from_1904, _shared(parts, strings), _shapes(parts, styles))
    sheets = (
        Sheet(name, _xlsx_rows(parts, part, about), _xlsx_merged(parts, part))
        for name, part in found
    )
    return Book(sheets, hidden)


@dataclass
class _About:
    """What the cells of an XLSX refer to."""

    from_1904: bool
    strings: list[str]
    shapes: list[Shape]


def _name(name: str) -> str:
    return one_line(name)[:LONGEST_NAME] or "sem nome"


_ESCAPED = re.compile(r"_x([0-9A-Fa-f]{4})_")


def _unescaped(text: str) -> str:
    """Excel writes some letters as their numbers, and one of the newer ones as two halves."""
    if not _ESCAPED.search(text):
        return text
    text = _ESCAPED.sub(lambda code: chr(int(code[1], 16)), text)
    return text.encode("utf-16-le", "surrogatepass").decode("utf-16-le", "surrogatepass")


def _string(element: Element) -> str:
    """Of a <si> or an <is>: its pieces, without what only says how they are pronounced."""
    texts = [
        part.text or ""
        for child in element
        for part in ([child] if _tag(child) == "t" else child if _tag(child) == "r" else ())
        if _tag(part) == "t"
    ]
    return _unescaped("".join(texts))


def _shared(parts: _Parts, name: str) -> list[str]:
    out: list[str] = []
    if name not in parts:
        return out
    with parts.open(name) as source:
        whole = None
        for event, element in _events(source, "start", "end"):
            whole = element if whole is None else whole
            if event == "end" and _tag(element) == "si":
                out.append(_string(element))
                whole.clear()
    return out


def _shapes(parts: _Parts, name: str) -> list[Shape]:
    codes: dict[int, str] = {}
    out: list[Shape] = []
    for element in parts.whole(name):
        said = _said(element)
        if _tag(element) == "numFmt":
            codes[int(said["numFmtId"])] = said["formatCode"]
        elif _tag(element) == "cellXfs":
            known: dict[int, Shape] = {}
            for style in element:
                number = int(_said(style).get("numFmtId", 0))
                if number not in known:
                    known[number] = _shape(codes.get(number) or _BUILT_IN.get(number, ""))
                out.append(known[number])
    return out


_MERGED = re.compile(rb"<(?:\w+:)?mergeCell\s[^>]*?ref=[\"']([A-Z]+)(\d+):([A-Z]+)(\d+)[\"']")


def _xlsx_merged(parts: _Parts, name: str) -> list[Merged]:
    """They stand after the rows, and are needed with them."""
    found: set[Merged] = set()
    with parts.open(name) as source:
        kept = b""
        while piece := source.read(1 << 20):
            kept = kept[-200:] + piece
            for c1, r1, c2, r2 in _MERGED.findall(kept):
                found.add((int(r1), int(r2), _column(c1.decode()), _column(c2.decode())))
    return sorted(found)


def _column(letters: str) -> int:
    """ "AB" -> 28"""
    number = 0
    for letter in letters:
        number = number * 26 + ord(letter) - 64
    return number


def _xlsx_rows(parts: _Parts, name: str, about: _About) -> Iterator[tuple[int, Cells]]:
    with parts.open(name) as source:
        rows = None
        row = 0
        for event, element in _events(source, "start", "end"):
            tag = _tag(element)
            if event == "start":
                if tag == "sheetData":
                    rows = element
            elif tag == "row" and rows is not None:
                row = int(element.get("r") or row + 1)
                cells: Cells = {}
                column = 0
                for one in element:
                    at = re.match(r"[A-Z]+", one.get("r", ""))
                    column = _column(at[0]) if at else column + 1
                    if cell := _tidy(_xlsx_cell(one, about)):
                        cells[column] = cell
                yield row, cells
                rows.clear()
            elif tag == "sheetData":
                return


def _xlsx_cell(element: Element, about: _About) -> Cell | None:
    kind = element.get("t", "n")
    value: str | None = None
    formula = False
    for child in element:
        tag = _tag(child)
        if tag == "v":
            value = child.text
        elif tag == "is":
            return Cell(_string(child))
        formula = formula or tag == "f"
    if not value:
        # A formula that gives an empty text says so ("str"); the others always have a result.
        return Cell(NO_RESULT, unsolved=True) if formula and kind != "str" else None
    if kind == "s":
        return Cell(about.strings[int(value)])
    if kind == "b":
        return _yes(value.strip() == "1")
    if kind == "d":
        return _iso(value)
    if kind != "n":  # "str", or an error: "#DIV/0!"
        return Cell(_unescaped(value))
    style = int(element.get("s", 0))
    shape = about.shapes[style] if style < len(about.shapes) else Shape()
    number = float(value)
    return _moment(number, shape, about.from_1904) if shape.moment else _number(number, shape)


# --- ODS --------------------------------------------------------------------------------------------


def ods_book(data: bytes) -> Book:
    parts = _Parts(data)
    if "META-INF/manifest.xml" in parts:
        with parts.open("META-INF/manifest.xml") as source:
            if b"encryption-data" in source.read(1 << 20):
                raise Locked
    sheets: list[Sheet] = []
    hidden: list[str] = []
    invisible: set[str] = set()  # styles of a sheet
    style = ""
    outer: list[Element] = []
    sheet: Sheet | None = None
    kept: list[tuple[int, Cells]] = []
    row = filled = chars = 0
    with parts.open("content.xml") as source:
        for event, element in _events(source, "start", "end"):
            tag = _tag(element)
            if event == "start":
                outer.append(element)
                if tag == "style":
                    style = _said(element).get("name", "")
                elif tag == "table" and sheet is None and _tag(outer[-2]) == "spreadsheet":
                    said = _said(element)
                    kept, row = [], 0
                    sheet = Sheet(_name(said.get("name", "")), kept)
                    if said.get("style-name") in invisible:
                        hidden.append(sheet.name)
                    else:
                        sheets.append(sheet)
                continue
            outer.pop()
            if tag == "table-properties":
                if _said(element).get("display") == "false":
                    invisible.add(style)
            elif tag == "table-source" and sheet is not None:
                # What is kept of another file that this one refers to: nobody sees it as a sheet.
                sheets = [one for one in sheets if one is not sheet]
                if hidden[-1:] == [sheet.name]:
                    hidden.pop()
                kept = []
            elif tag == "table" and _tag(outer[-1]) == "spreadsheet":
                sheet = None
                element.clear()
            elif tag == "table-row" and sheet is not None:
                times = int(_said(element).get("number-rows-repeated", 1))
                enough = filled > MAX_LINES or chars > 3 * MAX_CHARS
                if not enough and sheets and sheets[-1] is sheet:
                    cells = _ods_cells(element, row + 1, sheet.merged)
                    for n in range(min(times, MAX_LINES + 1) if cells else 0):
                        kept.append((row + 1 + n, cells))
                        filled += 1
                    chars += sum(len(cell.text) for cell in cells.values())
                row += times
                # All of them would stay in memory otherwise, however many there are.
                outer[-1].remove(element)
    return Book(sheets, hidden)


def _ods_cells(row: Element, number: int, merged: list[Merged]) -> Cells:
    cells: Cells = {}
    column = 1
    for element in row:
        if _tag(element) not in ("table-cell", "covered-table-cell"):
            continue
        said = _said(element)
        cell = _tidy(_ods_cell(element, said))
        times = int(said.get("number-columns-repeated", 1))
        if cell:
            for n in range(min(times, 16384)):
                cells[column + n] = cell
            down = int(said.get("number-rows-spanned", 1))
            across = int(said.get("number-columns-spanned", 1))
            if down > 1 or across > 1:
                merged.append((number, number + down - 1, column, column + across - 1))
        column += times
    return cells


def _ods_cell(element: Element, said: Mapping[str, str]) -> Cell | None:
    shown = " ".join(_ods_text(child) for child in element if _tag(child) == "p")
    kind = said.get("value-type")
    if kind in ("float", "percentage", "currency") and "value" in said:
        value = float(said["value"])
        if re.fullmatch(r"#.*[!?A-Z]", shown):
            return Cell(shown)  # an error
        percent = kind == "percentage"
        shape = Shape(_decimals(value * 100 if percent else value, shown), percent, _mark(said.get("currency", "")))  # fmt: skip
        return _number(value, shape)
    if kind == "date" and "date-value" in said:
        return _iso(said["date-value"])
    if kind == "time" and "time-value" in said:
        parts = re.fullmatch(r"P(?:(\d+)D)?T(\d+)H(\d+)M(\d+)(?:[.,]\d+)?S", said["time-value"])
        if parts:
            days, hours, minutes, seconds = (int(part or 0) for part in parts.groups())
            return Cell(_hour(((days * 24 + hours) * 60 + minutes) * 60 + seconds))
        return Cell(shown)
    if kind == "boolean":
        return _yes(said.get("boolean-value") == "true")
    if not shown and said.get("string-value"):
        shown = said["string-value"]
    if kind is None and not shown and "formula" in said:
        return Cell(NO_RESULT, unsolved=True)
    return Cell(shown) if shown else None


def _decimals(value: float, shown: str) -> int | None:
    """How many decimals a cell shows, whatever the marks of its country are."""
    digits = re.sub(r"\D", "", shown)
    exact = Decimal(f"{value:.15g}").copy_abs()
    if exact >= 10**15:
        return None
    for decimals in range(MOST_DECIMALS + 1):
        rounded = exact.quantize(Decimal(1).scaleb(-decimals), ROUND_HALF_UP)
        if re.sub(r"\D", "", f"{rounded:f}") == digits:
            return decimals
    return None


def _ods_text(element: Element) -> str:
    out = [element.text or ""]
    for child in element:
        tag = _tag(child)
        if tag == "s":
            out.append(" " * min(int(_said(child).get("c", 1)), 100))
        elif tag in ("tab", "line-break"):
            out.append(" ")
        elif tag not in ("annotation", "note"):
            out.append(_ods_text(child))
        out.append(child.tail or "")
    return "".join(out)


# --- XLS --------------------------------------------------------------------------------------------


def xls_book(data: bytes) -> Book:
    import xlrd

    # What it has to say it would say on the output, which is where the answer goes.
    nowhere = open(os.devnull, "w")  # noqa: SIM115 - it is used until the process ends
    try:
        book = xlrd.open_workbook(
            file_contents=data,
            formatting_info=True,
            ragged_rows=True,
            on_demand=True,  # a sheet is read when it is asked for, and the file stays there to look at
            ignore_workbook_corruption=True,  # small faults of programs that are not Excel
            logfile=nowhere,
        )
    except xlrd.XLRDError as exc:
        if "encrypted" in str(exc):
            raise Locked from exc
        raise
    shapes = [_shape(book.format_map[style.format_key].format_str) for style in book.xf_list]
    names = book.sheet_names()
    visible = [n for n in range(len(names)) if not book._sheet_visibility[n]]
    return Book(
        (_xls_sheet(book, number, shapes) for number in visible),
        [_name(name) for number, name in enumerate(names) if number not in visible],
    )


def _xls_sheet(book: Any, number: int, shapes: Sequence[Shape]) -> Sheet:
    sheet = book.sheet_by_index(number)
    merged = [(r1 + 1, r2, c1 + 1, c2) for r1, r2, c1, c2 in sheet.merged_cells]
    rows = _xls_rows(book, sheet, shapes, _not_calculated(book, number))
    return Sheet(_name(sheet.name), rows, merged)


def _xls_rows(
    book: Any, sheet: Any, shapes: Sequence[Shape], unsolved: set[tuple[int, int]]
) -> Iterator[tuple[int, Cells]]:
    from xlrd import XL_CELL_BOOLEAN, XL_CELL_DATE, XL_CELL_ERROR, XL_CELL_NUMBER, XL_CELL_TEXT
    from xlrd.biffh import error_text_from_code

    for row in range(sheet.nrows):
        cells: Cells = {}
        for column, found in enumerate(sheet.row(row)):
            cell = None
            if (row, column) in unsolved:
                cell = Cell(NO_RESULT, unsolved=True)
            elif found.ctype == XL_CELL_TEXT:
                cell = Cell(found.value)
            elif found.ctype in (XL_CELL_NUMBER, XL_CELL_DATE):
                shape = shapes[found.xf_index] if found.xf_index < len(shapes) else Shape()
                if shape.moment:
                    cell = _moment(found.value, shape, bool(book.datemode))
                else:
                    cell = _number(found.value, shape)
            elif found.ctype == XL_CELL_BOOLEAN:
                cell = _yes(bool(found.value))
            elif found.ctype == XL_CELL_ERROR:
                cell = Cell(error_text_from_code.get(found.value, "#ERRO"))
            if cell := _tidy(cell):
                cells[column + 1] = cell
        yield row + 1, cells


_FORMULAS = (0x0006, 0x0206, 0x0406)
_END = 0x000A
_TO_CALCULATE = 2  # "when the file is opened", among the flags of a formula


def _not_calculated(book: Any, number: int) -> set[tuple[int, int]]:
    """The formulas of a sheet that a program wrote without working them out: zero, to be calculated by whoever
    opens the file. xlrd gives them as zero."""
    found = set()
    if book.mem is None:  # older than Excel 5
        return found
    at, inside = book._sh_abs_posn[number], 0
    while 0 <= at <= len(book.mem) - 4:
        kind, size = struct.unpack_from("<HH", book.mem, at)
        if kind in (0x0009, 0x0209, 0x0409, 0x0809):
            inside += 1  # a chart in the sheet has a beginning and an end of its own
        elif kind == _END:
            inside -= 1
            if inside <= 0:
                break
        elif kind in _FORMULAS and size >= 16 and inside == 1:
            row, column, _, result, flags = struct.unpack_from("<HHH8sH", book.mem, at + 4)
            if flags & _TO_CALCULATE and result == bytes(8):
                found.add((row, column))
        at += 4 + size
    return found
