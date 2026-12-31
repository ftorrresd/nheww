"""One file of lançamentos to download, made in a process of its own (downloading.py starts it).

Ten years of a casa are some 37,000 rows. Here nheww's live feeds and messages do not wait for them, and what they take of memory is
given back at the end. The rows are read one at a time and written as they come: only the file itself, which is compressed,
and the texts of a spreadsheet, each once, are ever whole.

It gets a `Wanted` as JSON and answers with the bytes of the file. It reads the casa's database in one transaction, so a
change made meanwhile is in all of the file or in none of it, and writes nothing.

XLSX is written by hand, as sheets.py reads it: a sheet needs six small parts, and a library for that would be one more thing to keep
safe. What the parts are is in ECMA-376. The texts are in a part of their own, as Excel puts them, because the previews of some phones
show no text that is written in the sheet itself.
"""

from __future__ import annotations

import csv
import gzip
import io
import json
import os
import re
import sqlite3
import sys
from collections.abc import Callable, Iterable, Iterator
from contextlib import closing
from datetime import UTC, date, datetime
from typing import IO, Any, Literal, NamedTuple, TypedDict
from xml.sax.saxutils import escape
from zipfile import ZIP_DEFLATED, ZipFile
from zoneinfo import ZoneInfo

from .confine import confine
from .text import KINDS, METHOD_NAMES

MEMORY = 256 * 1024 * 1024  # of addresses; ten years use some 40 MB for real
SECONDS = 60

Format = Literal["xlsx", "csv", "json"]


class Wanted(TypedDict):
    household: str  # the URI of the casa's database, read-only
    select: str  # what gives the rows, with the columns that `Entry` has
    args: list[Any]
    format: Format
    timezone: str
    packed: bool  # CSV and JSON with gzip, for a browser that opens it by itself


class Column(NamedTuple):
    title: str
    name: str  # in the JSON
    kind: Literal["number", "text", "day", "hour", "money", "moment"]
    width: int  # in a spreadsheet, in characters


COLUMNS = (
    Column("Número", "numero", "number", 9),
    Column("Data", "data", "day", 12),
    Column("Hora", "hora", "hour", 8),
    Column("Tipo", "tipo", "text", 21),
    Column("Valor", "valor", "money", 13),
    Column("Descrição", "descricao", "text", 34),
    Column("Contraparte", "contraparte", "text", 26),
    Column("Categorias", "categorias", "text", 26),
    Column("Pagamento", "pagamento", "text", 17),
    Column("Cartão", "cartao", "text", 18),
    Column("Conta", "conta", "text", 18),
    Column("Conta de destino", "conta_de_destino", "text", 18),
    Column("Pessoa", "pessoa", "text", 12),
    Column("Parcela", "parcela", "text", 10),
    Column("Observações", "observacoes", "text", 34),
    Column("Registrado em", "registrado_em", "moment", 17),
    Column("Efeito no saldo", "efeito_no_saldo", "money", 16),
)


def _entries(conn: sqlite3.Connection, wanted: Wanted) -> Iterator[list[Any]]:
    """The cells of each lançamento, as `COLUMNS` has them: a day is a date, a moment is on the casa's clock, money is in
    cents, and what nobody said is None."""
    tz = ZoneInfo(wanted["timezone"])
    conn.row_factory = sqlite3.Row
    for row in conn.execute(wanted["select"], wanted["args"]):
        method = METHOD_NAMES.get(row["method"])
        recorded = datetime.fromisoformat(row["recorded_at"]).replace(tzinfo=UTC)
        yield [
            row["id"],
            date.fromisoformat(row["date"]),
            row["time"],
            KINDS[row["kind"]],
            row["cents"],
            row["description"],
            row["counterparty"],
            json.loads(row["categories"]),
            method and method[0].upper() + method[1:],
            row["card"],
            row["account"],
            row["to_account"],
            row["person"],
            # Not "2/10", which a spreadsheet takes for the 2nd of October.
            f"{row['parcela']} de {row['parcelas']}" if row["parcelas"] else None,
            row["notes"],
            recorded.astimezone(tz).replace(tzinfo=None, microsecond=0),
            row["effect"],
        ]


def _amount(cents: int, point: str) -> str:
    return f"{'-' * (cents < 0)}{abs(cents) // 100}{point}{abs(cents) % 100:02}"


# --- JSON -------------------------------------------------------------------------------------------


def write_json(rows: Iterable[list[Any]], file: IO[bytes]) -> None:
    """A list, with a lançamento on each line."""
    before = "[\n"
    for row in rows:
        entry: dict[str, Any] = {}
        for column, value in zip(COLUMNS, row, strict=True):
            if column.kind == "money":
                entry[f"{column.name}_em_centavos"] = value
                value = _amount(value, ".")
            entry[column.name] = value.isoformat() if isinstance(value, date) else value
        file.write((before + json.dumps(entry, ensure_ascii=False)).encode("utf-8", "replace"))
        before = ",\n"
    file.write(b"[]\n" if before == "[\n" else b"\n]\n")


# --- CSV --------------------------------------------------------------------------------------------

# A spreadsheet takes a text that begins like this for a formula, also one between quotes and, some of them, one with
# spaces before it or in the wide letters of Asian keyboards. With an apostrophe before it, it is a text.
_FORMULA = re.compile(r"\s*[=+\-@\uff1d\uff0b\uff0d\uff20]|[\t\r\n]")


def harmless(text: str) -> str:
    return f"'{text}" if _FORMULA.match(text) else text


def _csv_cell(kind: str, value: Any) -> str:
    if value is None:
        return ""
    if kind == "money":
        return _amount(value, ",")
    if kind == "day":
        return f"{value:%d/%m/}{value.year:04}"
    if kind == "moment":
        return f"{value:%d/%m/}{value.year:04}{value: %H:%M}"
    if kind == "text":
        return harmless(", ".join(value) if isinstance(value, list) else value)
    return str(value)


def write_csv(rows: Iterable[list[Any]], file: IO[bytes]) -> None:
    """As an Excel in Portuguese reads it: the mark at the start says that it is UTF-8."""
    text = io.TextIOWrapper(file, "utf-8-sig", errors="replace", newline="")
    to = csv.writer(text, delimiter=";", lineterminator="\r\n")
    to.writerow(column.title for column in COLUMNS)
    kinds = [column.kind for column in COLUMNS]
    to.writerows(map(_csv_cell, kinds, row) for row in rows)
    text.detach()


# --- XLSX -------------------------------------------------------------------------------------------

_XML = '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n'
_MAIN = "http://schemas.openxmlformats.org/spreadsheetml/2006/main"
_OFFICE = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
_PACKAGE = "http://schemas.openxmlformats.org/package/2006"
_TYPE = "application/vnd.openxmlformats-officedocument.spreadsheetml"
_PARTS = {
    "[Content_Types].xml": f'<Types xmlns="{_PACKAGE}/content-types">'
    '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
    f'<Override PartName="/xl/workbook.xml" ContentType="{_TYPE}.sheet.main+xml"/>'
    f'<Override PartName="/xl/worksheets/sheet1.xml" ContentType="{_TYPE}.worksheet+xml"/>'
    f'<Override PartName="/xl/styles.xml" ContentType="{_TYPE}.styles+xml"/>'
    f'<Override PartName="/xl/sharedStrings.xml" ContentType="{_TYPE}.sharedStrings+xml"/></Types>',
    "_rels/.rels": f'<Relationships xmlns="{_PACKAGE}/relationships">'
    f'<Relationship Id="rId1" Type="{_OFFICE}/officeDocument" Target="xl/workbook.xml"/></Relationships>',
    "xl/workbook.xml": f'<workbook xmlns="{_MAIN}" xmlns:r="{_OFFICE}"><sheets>'
    '<sheet name="Lançamentos" sheetId="1" r:id="rId1"/></sheets></workbook>',
    "xl/_rels/workbook.xml.rels": f'<Relationships xmlns="{_PACKAGE}/relationships">'
    f'<Relationship Id="rId1" Type="{_OFFICE}/worksheet" Target="worksheets/sheet1.xml"/>'
    f'<Relationship Id="rId2" Type="{_OFFICE}/styles" Target="styles.xml"/>'
    f'<Relationship Id="rId3" Type="{_OFFICE}/sharedStrings" Target="sharedStrings.xml"/></Relationships>',
    # The looks of a cell, by number (_LOOKS). The first fills and the first look are what Excel itself puts there.
    "xl/styles.xml": f'<styleSheet xmlns="{_MAIN}">'
    '<numFmts count="2"><numFmt numFmtId="164" formatCode="dd/mm/yyyy"/>'
    '<numFmt numFmtId="165" formatCode="dd/mm/yyyy\\ hh:mm"/></numFmts>'
    '<fonts count="2"><font><sz val="11"/><name val="Calibri"/></font>'
    '<font><b/><sz val="11"/><name val="Calibri"/></font></fonts>'
    '<fills count="2"><fill><patternFill patternType="none"/></fill><fill><patternFill patternType="gray125"/></fill></fills>'
    "<borders count=\"1\"><border><left/><right/><top/><bottom/><diagonal/></border></borders>"
    '<cellStyleXfs count="1"><xf numFmtId="0" fontId="0" fillId="0" borderId="0"/></cellStyleXfs>'
    '<cellXfs count="7"><xf numFmtId="0" fontId="0" fillId="0" borderId="0" xfId="0"/>'
    '<xf numFmtId="0" fontId="1" fillId="0" borderId="0" xfId="0" applyFont="1"/>'
    '<xf numFmtId="164" fontId="0" fillId="0" borderId="0" xfId="0" applyNumberFormat="1"/>'
    '<xf numFmtId="20" fontId="0" fillId="0" borderId="0" xfId="0" applyNumberFormat="1"/>'
    '<xf numFmtId="4" fontId="0" fillId="0" borderId="0" xfId="0" applyNumberFormat="1"/>'
    '<xf numFmtId="165" fontId="0" fillId="0" borderId="0" xfId="0" applyNumberFormat="1"/>'
    '<xf numFmtId="0" fontId="0" fillId="0" borderId="0" xfId="0" quotePrefix="1"/></cellXfs>'
    '<cellStyles count="1"><cellStyle name="Normal" xfId="0" builtinId="0"/></cellStyles></styleSheet>',
}  # fmt: skip
_HEADING, _QUOTED = 1, 6
_LOOKS = {"number": 0, "text": 0, "day": 2, "hour": 3, "money": 4, "moment": 5}
LONGEST_CELL = 32_767  # characters, of Excel
_NOT_XML = re.compile("[^\t\n\r\x20-\ud7ff\ue000-\ufffd\U00010000-\U0010ffff]")
_LOOKS_ESCAPED = re.compile(r"_(?=x[0-9A-Fa-f]{4}_)")  # Excel would read "_x0041_" as "A"
_DAY_0 = datetime(1899, 12, 30)  # Excel counts days from here
_MINUTES = 24 * 60


def _xml(text: str) -> str:
    return escape(_LOOKS_ESCAPED.sub("_x005F_", _NOT_XML.sub("", text[:LONGEST_CELL])))


class _Texts:
    """Each text of the sheet once. A cell has its number: so it is a text, and never a formula."""

    def __init__(self) -> None:
        self._numbers: dict[str, int] = {}

    def cell(self, place: str, text: str, look: int) -> str:
        number = self._numbers.setdefault(text, len(self._numbers))
        # With this look it stays a text also when somebody edits the cell.
        look = _QUOTED if _FORMULA.match(text) else look
        return f'<c r="{place}" s="{look}" t="s"><v>{number}</v></c>'

    def part(self) -> Iterator[str]:
        yield f'{_XML}<sst xmlns="{_MAIN}" uniqueCount="{len(self._numbers)}">'
        for text in self._numbers:
            yield f'<si><t xml:space="preserve">{_xml(text)}</t></si>'
        yield "</sst>"


def _number(kind: str, value: Any) -> str:
    if kind == "money":
        return _amount(value, ".")
    if kind == "hour":
        return repr((int(value[:2]) * 60 + int(value[3:5])) / _MINUTES)
    if kind == "day":
        return str((value - _DAY_0.date()).days)
    if kind == "moment":
        since = value - _DAY_0
        return repr(since.days + since.seconds / 86_400)
    return str(value)


def _sheet(rows: Iterable[list[Any]], texts: _Texts) -> Iterator[str]:
    places = [chr(ord("A") + n) for n in range(len(COLUMNS))]
    widths = "".join(
        f'<col min="{n}" max="{n}" width="{column.width}" customWidth="1"/>'
        for n, column in enumerate(COLUMNS, start=1)
    )
    yield (
        f'{_XML}<worksheet xmlns="{_MAIN}"><sheetViews><sheetView workbookViewId="0">'
        '<pane ySplit="1" topLeftCell="A2" activePane="bottomLeft" state="frozen"/></sheetView></sheetViews>'
        f"<cols>{widths}</cols><sheetData>"
    )
    titles = zip(places, COLUMNS, strict=True)
    yield f'<row r="1">{"".join(texts.cell(f"{at}1", column.title, _HEADING) for at, column in titles)}</row>'
    of = [(at, column.kind, _LOOKS[column.kind]) for at, column in zip(places, COLUMNS, strict=True)]  # fmt: skip
    line = 1
    for line, row in enumerate(rows, start=2):  # noqa: B007 - the last one is used below
        cells = []
        for (at, kind, look), value in zip(of, row, strict=True):
            if isinstance(value, list):
                value = ", ".join(value)
            if value is None or value == "":
                continue
            if kind == "text":
                cells.append(texts.cell(f"{at}{line}", value, look))
            else:
                cells.append(f'<c r="{at}{line}" s="{look}"><v>{_number(kind, value)}</v></c>')
        yield f'<row r="{line}">{"".join(cells)}</row>'
    yield f'</sheetData><autoFilter ref="A1:{places[-1]}{line}"/></worksheet>'


def write_xlsx(rows: Iterable[list[Any]], file: IO[bytes]) -> None:
    texts = _Texts()
    whole = io.BytesIO()  # a ZIP goes back to write how long each part came to be
    with ZipFile(whole, "w", ZIP_DEFLATED, compresslevel=5) as parts:
        for name, content in _PARTS.items():
            parts.writestr(name, _XML + content)
        # The texts are known once the sheet is written.
        for name, pieces in (
            ("xl/worksheets/sheet1.xml", _sheet(rows, texts)),
            ("xl/sharedStrings.xml", texts.part()),
        ):
            with parts.open(name, "w") as part:
                for piece in pieces:
                    part.write(piece.encode())
    file.write(whole.getbuffer())


WRITE: dict[Format, Callable[[Iterable[list[Any]], IO[bytes]], None]] = {
    "xlsx": write_xlsx,
    "csv": write_csv,
    "json": write_json,
}


def main() -> None:
    wanted: Wanted = json.load(sys.stdin)
    confine(MEMORY, SECONDS)
    os.nice(10)  # on a server with one processor, whoever writes to nheww goes first
    out, write = sys.stdout.buffer, WRITE[wanted["format"]]
    with closing(sqlite3.connect(wanted["household"], uri=True, isolation_level=None)) as conn:
        conn.execute("PRAGMA temp_store = MEMORY")  # no file may be written
        rows = _entries(conn, wanted)
        if wanted["packed"]:
            with gzip.GzipFile(fileobj=out, mode="wb", compresslevel=5, mtime=0) as packed:
                write(rows, packed)
        else:
            write(rows, out)
    out.flush()


if __name__ == "__main__":
    main()
