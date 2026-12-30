"""What a file is, what it is called, and why it is not taken: the one place for each.

What is in a file decides, never its name or the type a device gives it, and no model is asked: the
same file always gets the same answer. How a document is read into lines is in apart.py (READERS), and
where a line of it is in places.py. A new format of document is an entry in FORMATS, the way it is
recognised (`begins` or `identify`) and a reader. It tells the model how to read its lines: one that is a table
(tables.py) in `rows`, any other, when that is not plain, in `guide`; and `room` is for one whose lines are long.
"""

from __future__ import annotations

import io
import re
import zipfile
from dataclasses import dataclass
from typing import Literal

HEAD = 512  # bytes: how much of a file `begins` looks at


@dataclass(frozen=True)
class Format:
    """A kind of document, in the words people and the model know it by."""

    name: str  # in the middle of a sentence (pt-BR)
    article: Literal["o", "a"]
    model: str  # for the model
    reading: str  # what the model is shown of it
    # Its endings, each with its type; the first is the one of its file on the disk, and of a name that has none of these.
    endings: dict[str, str]
    # Of a table (tables.py): how the model is to read its rows. Each is accounted for by itself, also in a short one.
    rows: str = ""
    # Of any other: what the model is to know of its lines, and what to make of them.
    guide: str = ""
    # Letters that one run takes of it, when more than of the others (documents.PART_CHARS).
    room: int = 0

    @property
    def ending(self) -> str:
        return next(iter(self.endings))

    @property
    def one(self) -> str:
        """ "um PDF" """
        return f"{'um' if self.article == 'o' else 'uma'} {self.name}"

    @property
    def the(self) -> str:
        return f"{self.article} {self.name}"

    @property
    def of(self) -> str:
        """ "do PDF" """
        return f"d{self.the}"

    @property
    def to_yours(self) -> str:
        """ "ao seu PDF" """
        return f"{'ao seu' if self.article == 'o' else 'à sua'} {self.name}"

    @property
    def long(self) -> str:
        return "longo" if self.article == "o" else "longa"

    @property
    def title(self) -> str:
        """As it stands alone, next to the name of a file."""
        return self.name[0].upper() + self.name[1:]


_IN_A_TABLE = (
    "It is a table: each line is one row of it, with every cell after the heading of its column, and the "
    "empty cells left out. A row is one entry at most, and two equal rows are two. The day and the hour "
    "of an entry are those of its row. A row without those names has more or fewer cells than the heading and is given as it "
    "is written: when it is not certain which cell is its amount, or whether that came in or went out, it needs the person. Balances and totals, in a column or a row of their own, are no entries.\n"
    'What came in and what went out: a column or a word of its own tells ("Crédito", "Débito", "D").'
)

_BY_A_PROGRAM = (
    "A program made it for other programs. Each line is one record of it, or what is told once: what is in "
    "parentheses belongs to the name before them, a number after a name tells the records of a list apart, and what is in "
    "brackets over the lines is where in the file they stand. Decide from its names and values what the file is.\n"
    "- One purchase, such as a nota fiscal, is one entry: what was paid in all, with the shop, the day and the hour, and the way of "
    "paying when it is there. Its items, taxes and payments are no entries. When you see only a part without the total, set its items "
    "aside: the total comes in a later one.\n"
    "- In a list of purchases or movements each one is an entry, and two equal ones are two. An hour that is midnight, or the same in all of them, is not "
    "known.\n"
    "- When none of it is money that the casa spent or received, record nothing, and say in one sentence what the file seems to be."
)
_ROOM = 24_000  # a nota of some 35 items, which is then read whole: names and codes make it long, not entries

_BY_THE_SIGN = (
    " Without one the sign tells, and the rows with a known shop show how: in the "
    "statement of an account a minus is money that went out. In that of a credit card the purchases, "
    "which are most of its rows, usually have no sign, and a minus is an estorno, or the payment of the bill."
)

NO_RESULT = (
    "fórmula sem resultado"  # in a row, in the place of a value that is not in the file (sheets.py)
)


def _spreadsheet(model: str, endings: dict[str, str]) -> Format:
    """People need no name for each: it is a "planilha", whatever program made it."""
    return Format(
        "planilha",
        "a",
        f"spreadsheet, {model}",
        "the rows of its sheets, each cell after the heading of its column",
        endings,
        rows=_IN_A_TABLE
        + _BY_THE_SIGN
        + "\nThe name of its sheet, over the rows, may say whose they are or of which month. People also keep plans, "
        f'budgets and lists in a spreadsheet: a row that tells of nothing that happened is no entry. "{NO_RESULT}" stands '
        "where a value could not be read: an entry that lacks it needs the person.",
    )


FORMATS = {
    "pdf": Format("PDF", "o", "PDF", "extracted text", {"pdf": "application/pdf"}),
    "text": Format(
        "arquivo de texto",
        "o",
        "text file",
        "what is written in it",
        # Endings that no computer runs when one is opened: a page or a script gets ".txt" after its own.
        {
            "txt": "text/plain",
            "xml": "text/xml",
            "csv": "text/csv",
            "tsv": "text/tab-separated-values",
            "ofx": "application/x-ofx",
            "json": "application/json",
            "md": "text/markdown",
            "log": "text/plain",
        },
    ),
    "csv": Format(
        "arquivo CSV",
        "o",
        "table, CSV",
        "its rows, each cell after the heading of its column",
        {"csv": "text/csv", "tsv": "text/tab-separated-values", "txt": "text/plain"},
        rows=_IN_A_TABLE + _BY_THE_SIGN,
    ),
    "ofx": Format(
        "arquivo OFX",
        "o",
        "bank statement, OFX",
        "what it adds up to, and its movements, one to a line. A minus is money that went out. nheww compares a statement "
        "with the ledger by itself, when it is sent without a question: record nothing from this one",
        {"ofx": "application/x-ofx", "txt": "text/plain"},
    ),
    "xml": Format(
        "arquivo XML",
        "o",
        "XML file",
        "what is in it, a record to a line",
        {"xml": "text/xml", "txt": "text/plain"},
        guide=_BY_A_PROGRAM,
        room=_ROOM,
    ),
    "json": Format(
        "arquivo JSON",
        "o",
        "JSON file",
        "what is in it, a record to a line",
        {"json": "application/json", "txt": "text/plain"},
        guide=_BY_A_PROGRAM,
        room=_ROOM,
    ),
    "xlsx": _spreadsheet(
        "XLSX",
        {
            "xlsx": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
            "xlsm": "application/vnd.ms-excel.sheet.macroEnabled.12",
            "xltx": "application/vnd.openxmlformats-officedocument.spreadsheetml.template",
        },
    ),
    "xls": _spreadsheet("XLS", {"xls": "application/vnd.ms-excel"}),
    "ods": _spreadsheet(
        "ODS",
        {
            "ods": "application/vnd.oasis.opendocument.spreadsheet",
            "ots": "application/vnd.oasis.opendocument.spreadsheet-template",
        },
    ),
    # Of Word and of whatever else saves as it does. A template (dotx, ott) is one too, and so is one with macros:
    # it keeps its ending, or Word would not open it, and Word asks before it runs any.
    "docx": Format(
        "documento do Word",
        "o",
        "Word document",
        "its text and its tables",
        {
            "docx": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
            "dotx": "application/vnd.openxmlformats-officedocument.wordprocessingml.template",
            "docm": "application/vnd.ms-word.document.macroEnabled.12",
        },
    ),
    "odt": Format(
        "documento ODT",
        "o",
        "ODT document",
        "its text and its tables",
        {
            "odt": "application/vnd.oasis.opendocument.text",
            "ott": "application/vnd.oasis.opendocument.text-template",
        },
    ),
}


def one(kind: str, format: str | None) -> str:
    """ "uma foto", "um PDF": what somebody sent, by its AttachmentKind."""
    return FORMATS[format].one if format else {"image": "uma foto", "voice": "um áudio"}[kind]


def to_yours(kind: str, format: str | None) -> str:
    """ "à sua foto", "ao seu PDF" """
    if format:
        return FORMATS[format].to_yours
    return {"image": "à sua foto", "voice": "ao seu áudio"}[kind]


# --- what it is ------------------------------------------------------------------------------------

_HEIF = (b"heic", b"heix", b"heim", b"heis", b"hevc", b"hevx", b"mif1", b"msf1")
_AVIF = (b"avif", b"avis")
_SPOKEN = (b"M4A ", b"M4B ", b"M4P ")
_TIFF = (b"II*\0", b"MM\0*", b"II+\0", b"MM\0+")
_COMPRESSED = (
    b"Rar!\x1a\x07",
    b"7z\xbc\xaf\x27\x1c",
    b"\x1f\x8b\x08",
    b"\xfd7zXZ\0",
    b"\x28\xb5\x2f\xfd",
    b"MSCF\0",
)
_PROGRAMS = (
    b"\x7fELF",
    b"\xfe\xed\xfa\xce",
    b"\xfe\xed\xfa\xcf",
    b"\xce\xfa\xed\xfe",
    b"\xcf\xfa\xed\xfe",
    b"\xca\xfe\xba\xbe",
    b"dex\n03",
)
_VIDEOS = (b"\x1a\x45\xdf\xa3", b"FLV\x01", b"\0\0\x01\xba", b"\0\0\x01\xb3")
_AUDIOS = (b"OggS\0", b"fLaC\0", b"#!AMR", b"MThd\0")
_OLD_OFFICE = b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1"


def begins(head: bytes) -> str | None:
    """What a file is, when its first HEAD bytes say so: "image", "voice" (audio.py), one of FORMATS or one
    of REFUSED. None: the whole of it has to be looked at (`identify`).

    A mark made of letters only counts with something after it that no text has: "MZ" and "BM" can be how a
    shop's name begins."""
    if head.startswith((b"\xff\xd8\xff", b"\x89PNG\r\n\x1a\n", b"GIF87a", b"GIF89a", *_TIFF)):
        return "image"
    if head[:4] == b"RIFF":
        return {b"WEBP": "image", b"WAVE": "voice", b"AVI ": "video"}.get(head[8:12])
    if head[4:8] == b"ftyp":
        brand = head[8:12]
        if brand in _HEIF or brand in _AVIF:
            return "image"
        return "audio" if brand in _SPOKEN else "video"
    if head[4:8] in (b"moov", b"mdat", b"wide") and b"\0" in head[:16]:
        return "video"  # an old one of QuickTime's
    if head[:2] == b"BM" and head[6:10] == bytes(4) and head[15:18] == bytes(3):
        return "image"
    if head.startswith(b"%PDF-"):
        return "pdf"
    if head.startswith(_VIDEOS):
        return "video"
    is_mp3 = head[:1] == b"\xff" and head[1:2] in (
        b"\xfb",
        b"\xfa",
        b"\xf3",
        b"\xf2",
        b"\xf1",
        b"\xf9",
    )
    if head.startswith(_AUDIOS) or is_mp3 or (head[:3] == b"ID3" and head[3:4] < b"\x10"):
        return "audio"
    if head[:4] == b"FORM" and head[8:12] in (b"AIFF", b"AIFC"):
        return "audio"
    is_bzip2 = head[:3] == b"BZh" and head[4:10] == b"1AY&SY"
    if head.startswith(_COMPRESSED) or is_bzip2 or head[257:262] == b"ustar":
        return "compressed"
    if head.startswith(_PROGRAMS) or (head[:2] == b"MZ" and b"\0" in head[:64]):
        return "program"
    return None


def identify(data: bytes) -> str:
    """What a whole file is: as `begins`, and never None. It opens what somebody sent, so it is only called in
    the process of apart.py."""
    if found := begins(data[:HEAD]):
        return found
    if data.startswith((b"PK\x03\x04", b"PK\x05\x06")):
        return _packed(data)
    if data.startswith(_OLD_OFFICE):
        for name, found in (
            ("EncryptedPackage", "password"),  # one of today's, closed with a password
            ("WordDocument", "doc"),
            ("Workbook", "xls"),
            ("Book\0", "xls"),  # of Excel 5 and 95
        ):
            if name.encode("utf-16-le") in data:
                return found
        return "unknown"
    if data.startswith(b"{\\rtf"):
        return "rtf"
    from .ofx import is_ofx  # these need `one_line`
    from .tables import csv_separator
    from .unfold import is_unfolded

    text = decoded(data)
    if text is None:
        return "unknown"
    if not text.strip():
        return "empty"
    if is_ofx(text):
        return "ofx"
    # A title in brackets may begin a table, so what looks like a JSON is one only when it can be read as one.
    if unfolded := is_unfolded(text):
        return unfolded
    return "csv" if csv_separator(text) else "text"


def _packed(data: bytes) -> str:
    """Of a ZIP, which many programs keep their documents in."""
    try:
        with zipfile.ZipFile(io.BytesIO(data)) as opened:
            names = set(opened.namelist())
            declared = b""
            if "mimetype" in names:
                with opened.open("mimetype") as inside:
                    declared = inside.read(100)
    except Exception:  # damaged, or locked
        return "compressed"
    if "[Content_Types].xml" in names:
        inside = [name.replace("\\", "/").lower() for name in names]
        for begins, found in (("word/", "docx"), ("xl/workbook", "xlsx"), ("xl/", "sheet")):
            if any(name.startswith(begins) and not name.endswith(".bin") for name in inside):
                return found
        return "unknown"
    if declared:
        for ending, found in (
            (b".text", "odt"),
            (b".text-template", "odt"),
            (b".spreadsheet", "ods"),
            (b".spreadsheet-template", "ods"),
        ):
            if declared.strip().endswith(b"opendocument" + ending):
                return found
        return "unknown"
    if names & {"AndroidManifest.xml", "META-INF/MANIFEST.MF"}:
        return "program"
    return "compressed"


# What no text has, but for a few that printers and old systems leave in one. A form feed is common, and so
# is the mark with which DOS ended a file.
_STRANGE = "".join(chr(code) for code in range(32) if chr(code) not in "\t\n\r\f\x1a")
# Half of a letter, which some formats can hold and nothing can keep. Two that belong together are one letter by then.
HALVES = dict.fromkeys(range(0xD800, 0xE000), "?")
_BLANKED = HALVES | dict.fromkeys(map(ord, _STRANGE + "\f\x1a\x85\u2028\u2029"), " ")


def decoded(data: bytes) -> str | None:
    """The text of a file, with the accents right, whether it is UTF-8, UTF-16 or Windows-1252, which is also
    what older Brazilian programs write. None: it is no text."""
    if data.startswith((b"\xff\xfe", b"\xfe\xff")):
        codings = ["utf-16"]
    elif 0 in data[:4000]:
        # Without the mark at the start, the zeros tell: they are one of the two bytes of nearly every letter.
        first, second = data[:4000:2], data[1:4000:2]
        if first.count(0) and second.count(0):
            return None
        most = 0.9 * len(second)
        if max(first.count(0), second.count(0)) < most:
            return None
        codings = ["utf-16-be" if first.count(0) else "utf-16-le"]
    else:
        codings = ["utf-8-sig", "cp1252"]
    for coding in codings:
        try:
            text = data.decode(coding)
        except UnicodeDecodeError:
            continue
        strange = sum(map(text.count, _STRANGE))
        if "\0" in text or strange * 100 > len(text):
            return None
        return text
    return None


def blanked(line: str) -> str:
    """A line of a text, without what would break it or cannot be shown."""
    return line.translate(_BLANKED).rstrip()


def one_line(text: str) -> str:
    """The same of what may have several lines, with one space where there are more: a name, a cell, a value."""
    return " ".join(text.translate(_BLANKED).split())


# --- why it is not taken ---------------------------------------------------------------------------


class NotOpened(Exception):
    """A file that cannot be read. `why`: "broken", "large" (too many points), "pages" (a picture of several),
    "pictures" (a document of nothing else), "password", "stopped" (time or memory), "cut" (it did not arrive whole),
    "nothing" (an extrato without a movimento), "long" (one with too many), or one of REFUSED: it is
    nothing nheww reads. `format`: of a document, once it is known. `refusal` has the words for the person."""

    def __init__(self, why: str, format: str | None = None) -> None:
        super().__init__(why)
        self.why = why
        self.format = format


LARGEST_FILE = 25 * 1024 * 1024  # the web app has the same number (web/src/picture.ts)

# What a person reads (pt-BR), after the name of the file. What `begins` and `identify` find and nheww does
# not read, and what goes wrong with something it does (NotOpened): in general, or with one kind.
REFUSED = {
    "empty": "Este arquivo está vazio. Veja se é o certo e envie de novo.",
    "video": "Não consigo ver vídeos. Envie uma foto do que importa ou escreva.",
    "audio": "Não escuto áudios de outros apps. Grave aqui, pelo microfone, ou escreva.",
    "compressed": "Não abro arquivos compactados. Descompacte e envie o que está dentro.",
    "program": "Isto é um programa, e eu não abro programas. Envie uma foto ou um PDF.",
    "doc": "Não leio o formato antigo do Word (.doc). Salve como DOCX ou PDF e envie de novo.",
    "rtf": "Não leio arquivos RTF. Salve como DOCX ou PDF e envie de novo.",
    "sheet": "Não leio este tipo de planilha. Salve como XLSX e envie de novo.",
    "hidden": "As abas visíveis desta planilha estão vazias, e as ocultas eu não leio. Deixe visível a que importa e envie de novo.",
    "unknown": "Não consigo ler este tipo de arquivo. Salve como PDF ou envie uma foto.",
}
TOO_LARGE = (
    f"O arquivo passa de {LARGEST_FILE // 1024**2} MB, o máximo que aceito. "
    "Envie só a parte que importa, em PDF ou foto."
)
_NOT_OPENED = {
    "broken": "Não consegui abrir este arquivo. Salve como PDF ou envie uma foto.",
    "password": "Este arquivo tem senha. Salve uma cópia sem senha, em PDF, e envie de novo.",
    "pictures": "Este documento só tem imagens, e não leio imagens que estão dentro dele. Envie cada uma como foto.",
    "stopped": "Este arquivo é pesado demais para mim. Envie só a parte que importa, em PDF ou foto.",
    ("image", "broken"): "Não consegui abrir esta imagem. Tire outra foto ou envie outro arquivo.",
    ("image", "large"): "Esta imagem é grande demais. Envie uma com menos resolução.",
    ("image", "pages"): "Esta imagem tem várias páginas. Envie uma foto de cada página.",
    ("image", "stopped"): "Esta imagem é pesada demais para mim. Envie uma com menos resolução.",
    ("voice", "broken"): "Não consegui abrir este áudio. Grave de novo.",
    ("pdf", "broken"): "Não consegui abrir este PDF. Envie outro arquivo ou uma foto.",
    ("pdf", "password"): "Este PDF tem senha. Envie uma cópia sem senha ou uma foto.",
    ("ofx", "cut"): "Este arquivo OFX está cortado. Baixe o extrato de novo e envie outra vez.",
    (
        "ofx",
        "nothing",
    ): "Não achei nenhuma movimentação neste arquivo OFX. Confira o período do extrato e baixe de novo.",
    (
        "ofx",
        "long",
    ): "Este extrato tem movimentações demais para mim. Baixe um período menor, como um mês, e envie de novo.",
    ("pdf", "stopped"): "Este PDF é pesado demais para mim. Divida em partes ou envie uma foto.",
    **{
        (format, why): said
        for format in ("xlsx", "xls", "ods")
        for why, said in (
            (
                "broken",
                "Não consegui abrir esta planilha. Salve de novo, como XLSX, ou envie um PDF.",
            ),
            ("password", "Esta planilha tem senha. Salve uma cópia sem senha e envie de novo."),
            ("stopped", "Esta planilha é pesada demais para mim. Envie só a parte que importa."),
        )
    },
}


def refusal(why: str, what: str | None = None) -> str:
    """Why a file is not taken, in words for the person. `what`: "image", "voice" or one of FORMATS, if it got that far."""
    return REFUSED.get(why) or _NOT_OPENED.get((what, why)) or _NOT_OPENED[why]


# --- what a person called it -----------------------------------------------------------------------


def named(name: str, format: str) -> str:
    """The name of a document with the right ending, whatever it was called."""
    stem, dot, ending = name.rpartition(".")
    ending = ending.lower()
    if not dot or not any(ending in known.endings for known in FORMATS.values()):
        stem, ending = name, ""
    right = FORMATS[format]
    return f"{stem[:100] or 'documento'}.{ending if ending in right.endings else right.ending}"


def media_type(name: str, format: str) -> str:
    return FORMATS[format].endings[name.rpartition(".")[2]]


FILE_NAME = re.compile(  # of one on the disk (files.py)
    rf"[0-9a-f]{{64}}\.(jpg|wav|{'|'.join(known.ending for known in FORMATS.values())})"
)
