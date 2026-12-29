"""Files of office programs: the outside of the ones nheww does not read, enough of each for a program to tell what it
is, and small spreadsheets."""

from __future__ import annotations

import io
import zipfile
from collections.abc import Mapping, Sequence
from xml.sax.saxutils import escape, quoteattr

VIDEO = b"\0\0\0\x20ftypisom\0\0\2\0isomiso2avc1mp41" + b"\0" * 600
MP3 = b"ID3\x04\0\0\0\0\0\x23TSSE" + b"\0\xff\xfb\x90" * 200
OGG = b"OggS\0\2" + b"\0" * 20 + b"\x01\x13OpusHead" + b"\0" * 600
PROGRAM = b"MZ\x90\0\3\0\0\0\4\0\0\0\xff\xff" + b"\0" * 600
RAR = b"Rar!\x1a\x07\x01\0" + b"\x9b" * 600


def packed(**inside: str) -> bytes:
    """A ZIP: two underlines in a name are a bar, and one is a dot."""
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as made:
        for name, text in inside.items():
            made.writestr(name.replace("__", "/").replace("_", "."), text)
    return out.getvalue()


def office(folder: str) -> bytes:
    """`folder`: "word", "xl" or "ppt"."""
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w") as made:
        made.writestr("[Content_Types].xml", "<Types/>")
        made.writestr(f"{folder}/document.xml", "<x/>")
    return out.getvalue()


def opendocument(kind: str) -> bytes:
    """`kind`: "text" or "spreadsheet"."""
    return packed(mimetype=f"application/vnd.oasis.opendocument.{kind}", content_xml="<x/>")


def old_office(stream: str) -> bytes:
    """`stream`: "WordDocument", "Workbook", or "EncryptedPackage", which is one of today's with a password."""
    return b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1" + b"\0" * 600 + stream.encode("utf-16-le") + b"\0" * 100


def formula(result: str | float | None, kind: str = "n") -> str:
    """A cell of an XLSX with a formula. None: a program wrote it, and did not work it out."""
    value = "<v/>" if result is None else f"<v>{result}</v>"
    return f'<c t="{kind}"><f>A1+1</f>{value}</c>'


def shown_as(value: float, format: int) -> str:
    """A number in the format with this place in `formats`, from 1."""
    return f'<c s="{format}"><v>{value}</v></c>'


def xlsx(
    sheets: Mapping[str, Sequence[Sequence[str | float | None]]], *, hidden: Sequence[str] = (), merged: Sequence[str] = (),
    formats: Sequence[str] = (), more: Mapping[str, bytes] | None = None, begins: str = "",
) -> bytes:
    """A spreadsheet as programs that are not Excel write it: the texts in their cells, and no cell says where it is.
    A cell that begins with "<c" is written as it is. `merged` is for every sheet, `begins` comes before the first row of each."""
    def cell(value: str | float | None) -> str:
        if value is None or value == "":
            return "<c/>"
        if isinstance(value, str):
            return value if value.startswith("<c") else f'<c t="inlineStr"><is><t>{escape(value)}</t></is></c>'
        return f"<c><v>{value}</v></c>"

    main, kinds = "http://schemas.openxmlformats.org/spreadsheetml/2006/main", "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
    links = "http://schemas.openxmlformats.org/package/2006/relationships"
    listed = "".join(
        f'<sheet name={quoteattr(name)} sheetId="{n}" r:id="r{n}"{" state=" + chr(34) + "hidden" + chr(34) if name in hidden else ""}/>'
        for n, name in enumerate(sheets, start=1)
    )
    related = "".join(f'<Relationship Id="r{n}" Type="{kinds}/worksheet" Target="worksheets/sheet{n}.xml"/>' for n in range(1, len(sheets) + 1))
    codes = "".join(f'<numFmt numFmtId="{200 + n}" formatCode="{escape(code, {chr(34): "&quot;"})}"/>' for n, code in enumerate(formats))
    styles = "".join(f'<xf numFmtId="{200 + n}"/>' for n in range(len(formats)))
    files = {
        "[Content_Types].xml": "<Types/>",
        "_rels/.rels": f'<Relationships xmlns="{links}"><Relationship Id="a" Type="{kinds}/officeDocument" Target="xl/workbook.xml"/></Relationships>',
        "xl/workbook.xml": f'<workbook xmlns="{main}" xmlns:r="{kinds}"><sheets>{listed}</sheets></workbook>',
        "xl/_rels/workbook.xml.rels": f'<Relationships xmlns="{links}">{related}<Relationship Id="s" Type="{kinds}/styles" Target="/xl/styles.xml"/></Relationships>',
        "xl/styles.xml": f'<styleSheet xmlns="{main}"><numFmts>{codes}</numFmts><cellXfs><xf numFmtId="0"/>{styles}</cellXfs></styleSheet>',
    }
    joined = "".join(f'<mergeCell ref="{where}"/>' for where in merged)
    for n, rows in enumerate(sheets.values(), start=1):
        data = "".join(f"<row>{''.join(map(cell, row))}</row>" for row in rows)
        files[f"xl/worksheets/sheet{n}.xml"] = f'<worksheet xmlns="{main}"><sheetData>{begins}{data}</sheetData><mergeCells>{joined}</mergeCells></worksheet>'
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as made:
        for name, text in {**files, **(more or {})}.items():
            made.writestr(name, text)
    return out.getvalue()


def ods(rows: str, *, name: str = "Casa", manifest: str = "<x/>") -> bytes:
    """`rows`: the XML of its one sheet."""
    of = "urn:oasis:names:tc:opendocument:xmlns"
    body = (
        f'<office:document-content xmlns:office="{of}:office:1.0" xmlns:table="{of}:table:1.0" xmlns:text="{of}:text:1.0"><office:body><office:spreadsheet>'
        f'<table:table table:name="{name}">{rows}</table:table></office:spreadsheet></office:body></office:document-content>'
    )
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as made:
        made.writestr("mimetype", "application/vnd.oasis.opendocument.spreadsheet")
        made.writestr("content.xml", body)
        made.writestr("META-INF/manifest.xml", manifest)
    return out.getvalue()
