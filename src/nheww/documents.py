"""Documents too long for one run: how they are divided, and what is said about them.

A document is worked through before the message it came with is answered. Its lines are
numbered and each one is accounted for in the database: recorded as an entry, or set aside for
a stated reason. A part is simply the first lines that are not accounted for yet, so

- the entry a part ends in the middle of is left alone by the model and opens the next part,
  whole: it is neither lost nor recorded twice;
- work that was stopped (a restart, no credits) goes on from the first line still open;
- a line the model passed over comes back, and one it never deals with is told to the person.

This module holds the plain part of that: no database, no model.
"""

from __future__ import annotations

import html
import re
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from typing import Any

from . import places
from .formats import FORMATS, Format
from .places import Place, count, ranges
from .text import DAY_BY_A_PROGRAM, DAY_BY_PEOPLE, KINDS, fmt_day, fmt_money, parcelas_shown, quoted

# The most that is read of one file. What would pass a limit, a page of a PDF or a line of any other, is left
# out whole, with what comes after it, and the person is told from where on.
MAX_PAGES = 60
MAX_LINES = 1500
MAX_CHARS = 150_000
LIMITS = f"leio até {MAX_PAGES} páginas, {MAX_LINES} linhas ou {MAX_CHARS // 1000} mil caracteres por arquivo"
MAX_SCANNED = 10  # scanned pages: each is a picture, and a call to the model of its own

# A line longer than this becomes several: programs write whole files without one line break.
LONGEST_LINE = 1000

# One run's share. A line may take a tool call of its own, and all of them have to fit in what
# the model can write in one answer (llm.py, max_tokens). A document within it is not divided.
PART_LINES = 50
PART_CHARS = 6000

HEADER_LINES = 15  # the start of a document names its holder, its period, its due date
HEADINGS = 15  # the latest lines set aside: the heading a part's lines stand under
PREVIOUS_LINES = 5

FEW = (
    8  # up to this many entries have a line each in the conversa; more are one list, in the report
)
QUOTED_LINES = 20  # lines quoted to the person under each kind of problem


@dataclass
class Line:
    number: int  # from 1, through all that has something in it
    place: Place
    text: str
    outcome: str | None = None  # see document_lines in the schema; None = still to be handled
    entry: int | None = None
    note: str | None = None


@dataclass
class Content:
    """What was read of a document, whatever its format. The words of its format are in formats.py."""

    lines: list[tuple[Place, str]]  # the ones that have something in them
    pages: int | None = None  # how many it has; None: it has none
    beyond: list[int] = field(default_factory=list)  # pages not read, past the limits
    blank: list[int] = field(default_factory=list)  # empty paper
    unread: list[int] = field(default_factory=list)  # something is on them, and could not be read
    skipped: list[int] = field(default_factory=list)  # scanned, past MAX_SCANNED
    stopped: Place | None = None  # from here on nothing was read, past the limits
    pictures: int = 0  # in it, and not read; those of a PDF are not counted
    hidden: list[str] = field(default_factory=list)  # sheets that are not shown, and were not read
    unsolved: list[Place] = field(default_factory=list)  # rows with a formula that has no result
    cut: bool = False  # the file did not arrive whole: something came after the last line
    table: bool = False  # its lines are rows (tables.py)
    room: int = PART_CHARS  # letters that one run takes of it

    def kept(self) -> dict[str, Any]:
        """As Store.keep_readings takes it: the lines only of one that is worked through line by line."""
        by_line = self.table or not fits_one_run(self.lines, self.room)
        return vars(self) | {"lines": self.lines if by_line else []}


@dataclass
class Document:
    """A document as the database keeps it. Only one that is worked through line by line has `lines`: one too
    long for one run, and every table. The rest is as in Content."""

    id: int  # the attachment's number
    pages: int | None
    format: str  # one of formats.FORMATS
    beyond: list[int] = field(default_factory=list)
    blank: list[int] = field(default_factory=list)  # empty paper
    unread: list[int] = field(default_factory=list)  # something is on them, and could not be read
    skipped: list[int] = field(default_factory=list)  # scanned, past MAX_SCANNED
    stopped: Place | None = None
    pictures: int = 0
    hidden: list[str] = field(default_factory=list)  # sheets that are not shown, and were not read
    unsolved: list[Place] = field(default_factory=list)  # rows with a formula that has no result
    cut: bool = False  # the file did not arrive whole: something came after the last line
    lines: list[Line] = field(default_factory=list)

    @property
    def words(self) -> Format:
        return FORMATS[self.format]

    @property
    def short(self) -> bool:
        """A table that fits one run: it is worked through all the same, and can also be shown whole."""
        return bool(self.words.rows) and fits_one_run(
            [(line.place, line.text) for line in self.lines]
        )

    @property
    def open(self) -> list[Line]:
        return [line for line in self.lines if line.outcome is None]

    @property
    def last_whole(self) -> Line | None:
        """The last one of a file that is cut. None when there was more in it than is read of one, or its words are
        gone."""
        last = self.lines[-1] if self.lines and not self.stopped else None
        return last if last and last.text else None

    def having(self, outcome: str) -> list[Line]:
        return [line for line in self.lines if line.outcome == outcome]

    def entries(self, outcome: str = "recorded") -> list[int]:
        """The numbers of the entries its lines are, each once."""
        return sorted({line.entry for line in self.having(outcome) if line.entry is not None})


def fits_one_run(lines: Sequence[tuple[Place, str]], room: int = PART_CHARS) -> bool:
    return len(lines) <= PART_LINES and sum(len(text) for _, text in lines) <= room


_DAY = re.compile(rf"(?<![\d/]){DAY_BY_PEOPLE}(?![\d/])")
# What goes on after a dot is the number of an account ("1.01.03.0001").
_DAY_BY_A_PROGRAM = re.compile(rf"(?<![\d./-]){DAY_BY_A_PROGRAM}(?![\d/-]|\.\d)")


def days_in(document: Document, numbers: Iterable[int]) -> list[str]:
    """What these lines print that looks like a day, as "dd/mm". It may be something else ("PARC 03/10")."""
    wanted = set(numbers)
    text = "\n".join(line.text for line in document.lines if line.number in wanted)
    found = [(int(one["day"]), int(one["month"])) for one in _DAY.finditer(text)]
    for one in _DAY_BY_A_PROGRAM.finditer(text):
        found.append((int(one["day1"] or one["day2"]), int(one["month1"] or one["month2"])))
    return list(
        dict.fromkeys(
            f"{day:02}/{month:02}" for day, month in found if 1 <= day <= 31 and 1 <= month <= 12
        )
    )


def next_part(document: Document) -> list[Line]:
    """The first lines still to be handled, as many as fit one run and at least one."""
    part: list[Line] = []
    chars = 0
    for line in document.open[:PART_LINES]:
        chars += len(line.text)
        if part and chars > (document.words.room or PART_CHARS):
            break
        part.append(line)
    return part


# --- what the model reads ------------------------------------------------------------------------

INSTRUCTIONS = """
# Now: a document, part by part
The person sent a document that is accounted for line by line, and you work through it one part at a time. In \
this run there is nobody to talk to: nothing you write is shown, and the person is answered after \
the last part.

Account for every line under "Lines to handle now", exactly once, with all the calls in one turn:
- A purchase, a payment, a refund ("ESTORNO") or income: record_transaction, with its line in `lines`. When it is written \
over several lines, give them all in one call.
- Any other line (a heading, a total, a balance): set_lines_aside, one call for all the lines with \
the same reason. The same with needs_person when one of the four things is missing; the note says \
which, or what was bought when no category covers it ("ração, nenhuma categoria serve"). A payment \
method that is not known is "unknown".
Then end your turn with the word "ok".

- A number before the bar is the line's. "Lines for reference" are accounted for already: they show \
the year, the person or the card that a heading stated.
- When the last lines begin an entry whose rest is not there, leave those out: they come back in \
the next part. Of the last part of the document, leave none out.
- A line of a card bill that is one installment ("PARC 03/10") is that one alone: installments 10, \
installment 3 and the amount of the line. If its day is the day of the purchase, months before the \
others, pass it in purchase_date.
- A long bill or receipt is one entry, however many lines detail it: record it once, with the lines \
that state it, and set the others aside. If an earlier part recorded it already, under "Entries made \
in this conversation", set aside all that details it.
- What the person wrote with the document applies to its lines ("tudo no crédito da Ana"). If it is \
not to be recorded, set the lines aside as not_an_entry. Anything else they asked for is answered \
later."""


def part_context(document: Document, part: Sequence[Line]) -> str:
    """What a run is shown of the document: a few lines for reference, then its own."""
    first = part[0].number
    own = {line.number for line in part}
    before = [line for line in document.lines if line.number < first]
    reference = {
        line.number: line
        for line in (
            *document.lines[:HEADER_LINES],
            *[line for line in before if line.outcome == "nothing"][-HEADINGS:],
            *before[-PREVIOUS_LINES:],
        )
        if line.number not in own and line.outcome is not None
    }
    out = [
        f"# The document: attachment #{document.id} ({document.words.model}), {_measured(document)}",
        *(document.words.rows or document.words.guide).splitlines(),
    ]
    if reference:
        out += ["", "# Lines for reference (already accounted for: do not handle them again)"]
        out += _numbered([reference[number] for number in sorted(reference)])
    after = len(document.open) - len(part)
    out += [
        "",
        "The lines below are "
        + (
            f"not the last ones: {after} more follow in later parts."
            if after
            else "the last lines of the document."
        ),
        "# Lines to handle now",
    ]
    return "\n".join(out + _numbered(part))


def _measured(document: Document) -> str:
    pages = f"{document.pages} pages, " if document.pages else ""
    return f"{pages}{len(document.lines)} lines"


def _numbered(lines: Iterable[Line]) -> list[str]:
    out: list[str] = []
    heading = None
    for line in lines:
        if line.place.heading != heading:
            heading = line.place.heading
            out.append(f"[{heading}]")
        # A line of its own, and one only, with its number where other texts have just a bar.
        out.append(f"{line.number}| {' '.join(line.text.splitlines())}")
    return out


def summary(document: Document) -> list[str]:
    """What the model knows of a document in the runs that converse with the person: for a
    long one, what became of its lines instead of the lines; for any, what was not read."""
    out = [] if document.lines else document.words.guide.splitlines()
    if document.lines:
        made, had = document.entries(), document.entries("existing")
        shown = "shown whole here" if document.short else "too long to show here"
        out.append(
            f"{_measured(document)}: {shown}. It has "
            "been worked through line by line for this message; record nothing more from it on your "
            "own."
        )
        out.append(
            f"New entries, recorded from it just now: {len(made)}"
            + (f", from #{made[0]} to #{made[-1]}. " if made else ". ")
            + f"Lines the ledger already had: {len(document.having('existing'))}"
            + (f" (entries {_some(had)})" if had else "")
            + f". Lines with no entry in them: {len(document.having('nothing'))}."
        )
        out.append(
            "The system lists all of this under your reply, the pages and lines with a problem "
            'included. Say in one sentence, with "✅", that you read and recorded the document, or, '
            "when something below was not, that you recorded only part of it."
        )
        if pending := document.having("pending"):
            out.append(
                "Lines not recorded because the person has to say something first (ask with "
                "ask_question, in one question; when the answer arrives, record each with its "
                f"number in `lines` and receipt {document.id}):"
            )
            out += [
                f"line {line.number} ({line.place.for_model}): {quoted(line.text)}: {quoted(line.note or '')}"
                for line in pending[:QUOTED_LINES]
            ]
            if len(pending) > QUOTED_LINES:
                out.append(f"and {len(pending) - QUOTED_LINES} more")
        if erased := document.having("erased"):
            out.append(f"Lines whose entry a person excluded, erased for good: {len(erased)}.")
        if failed := document.having("failed") + document.open:
            out.append(f"Lines that could not be handled: {len(failed)}.")
    if document.beyond:
        out.append(f"Pages not read, past the limit of one file: {ranges(document.beyond)}.")
    if document.stopped:
        out.append(
            f"Not read, past the limit of one file: from {document.stopped.for_model} to the end."
        )
    if document.cut:
        last = document.last_whole
        out.append(
            "The file is cut, and its end is not in it"
            + (f": nothing after {last.place.for_model}." if last else ".")
        )
    if document.hidden:
        out.append(
            "Hidden sheets, not read: "
            + ", ".join(quoted(name) for name in document.hidden[:QUOTED_LINES])
            + "."
        )
    if document.unsolved:
        out.append(
            f"Lines with a formula that was saved without its result: {len(document.unsolved)}."
        )
    if document.unread:
        out.append(f"Pages that could not be read: {ranges(document.unread)}.")
    if document.skipped:
        out.append(
            f"Scanned pages not read, past the first {MAX_SCANNED} of the file: "
            f"{ranges(document.skipped)}."
        )
    if document.pictures:
        out.append(f"Pictures inside it, which nobody read: {document.pictures}.")
    if document.blank:
        out.append(f"Pages with nothing on them: {ranges(document.blank)}.")
    return out


def _some(numbers: Sequence[int], limit: int = 20) -> str:
    more = f" and {len(numbers) - limit} more" if len(numbers) > limit else ""
    return ", ".join(f"#{number}" for number in numbers[:limit]) + more


# --- what people read (pt-BR, light HTML) -------------------------------------------------------


def reading_in_parts(document: Document) -> str:
    pages = f"{count(document.pages, 'página', 'páginas')} e " if document.pages else ""
    return (
        f"Recebi {document.words.one} {document.words.long}, com {pages}"
        f"{len(document.lines)} linhas. Vou ler em partes e respondo quando terminar."
    )


def entry_line(entry: Mapping[str, Any]) -> str:
    """An entry in one line, for the list of a document with more than FEW."""
    parts = [
        f"<b>#{entry['id']}</b> {fmt_day(entry['date'])[:5]}",
        html.escape(entry.get("counterparty") or entry["description"], quote=False),
        fmt_money(entry["amount"], entry["currency"]),
    ]
    if entry.get("category"):
        parts.append(html.escape(entry["category"], quote=False))
    if parcelas := parcelas_shown(entry):
        parts.append(parcelas)
    if entry["kind"] != "expense":
        parts.append(KINDS[entry["kind"]].lower())
    return "• " + " · ".join(parts)


def _quoted(lines: Sequence[Line]) -> str:
    out = []
    for line in lines[:QUOTED_LINES]:
        note = f" ({html.escape(line.note, quote=False)})" if line.note else ""
        where = html.escape(f"{line.place}: " if str(line.place) else "", quote=False)
        out.append(f"• {where}{html.escape(line.text[:200], quote=False)}{note}")
    if rest := lines[QUOTED_LINES:]:
        where = places.lines_at([line.place for line in rest])
        out.append(f"• e mais {html.escape(where, quote=False)}")
    return "\n".join(out)


def report(
    document: Document, entries: Sequence[Mapping[str, Any]], number: int | None = None
) -> str:
    """What became of a document, whatever the model writes about it: the entries made from it
    (when they have no line each in the conversa), and everything in it that was not read or recorded. `number`: which one it is, of several in one message."""
    of = document.words.of + (f" {number}" if number else "")
    blocks = []
    if entries:
        blocks.append(
            f"Lançamentos registrados {of}: {len(entries)}\n"
            + "\n".join(entry_line(entry) for entry in entries)
        )
    if existing := document.having("existing"):
        numbers = document.entries("existing")
        listed = ", ".join(f"#{number}" for number in numbers)
        blocks.append(
            f"{count(len(existing), 'linha', 'linhas')} {of} já "
            f"{'estava registrada' if len(existing) == 1 else 'estavam registradas'}: {listed}."
        )
    if nothing := document.having("nothing"):
        blocks.append(
            f"{count(len(nothing), 'linha', 'linhas')} {of} sem lançamento "
            "(cabeçalhos, totais e saldos)."
        )
    if pending := document.having("pending"):
        blocks.append(
            f"⚠️ Não registrei {count(len(pending), 'linha', 'linhas')} {of}, porque falta "
            f"informação:\n{_quoted(pending)}"
        )
    if failed := document.having("failed") + document.open:
        blocks.append(
            f"⚠️ Não consegui entender {count(len(failed), 'linha', 'linhas')} {of}. "
            f"Confira, por favor:\n{_quoted(failed)}"
        )
    if document.beyond:
        blocks.append(
            f"⚠️ Não li {places.pages(document.beyond)} {of}: {LIMITS}. "
            "Envie o resto em outro arquivo, por favor."
        )
    if document.stopped:
        blocks.append(
            f"⚠️ Não li {document.words.the}{of.removeprefix(document.words.of)} {html.escape(document.stopped.onward, quote=False)}: "
            f"{LIMITS}. Envie o resto em outro arquivo, por favor."
        )
    if document.cut:
        the = document.words.the + of.removeprefix(document.words.of)
        last = document.last_whole
        blocks.append(
            f"⚠️ {the[0].upper()}{the[1:]} está cortado"
            + (
                f". O último lançamento inteiro nele é “{html.escape(last.text[:200], quote=False)}”, e o que vinha "
                "depois não chegou. "
                if last
                else ", e o fim dele não chegou. "
            )
            + "Baixe o extrato de novo e envie outra vez, por favor."
        )
    if document.unsolved:
        where = html.escape(places.by_sheet(document.unsolved), quote=False)
        blocks.append(
            f"⚠️ Não li o valor de algumas fórmulas {of}, porque ela foi salva sem o resultado delas: {where}. "
            "Abra a planilha, salve e envie de novo, por favor."
        )
    if hidden := [html.escape(name, quote=False) for name in document.hidden]:
        shown = hidden[:QUOTED_LINES]
        if rest := len(hidden) - len(shown):
            shown.append(f"mais {rest}")
        if len(shown) == 1:
            blocks.append(
                f"⚠️ Não li a aba oculta {of}: {shown[0]}. Se tiver algo para registrar nela, deixe a aba "
                "visível e envie de novo, por favor."
            )
        else:
            blocks.append(
                f"⚠️ Não li as abas ocultas {of}: {', '.join(shown[:-1])} e {shown[-1]}. Se tiver algo para "
                "registrar nelas, deixe as abas visíveis e envie de novo, por favor."
            )
    if document.skipped:
        one = len(document.skipped) == 1
        blocks.append(
            f"⚠️ Não li {places.pages(document.skipped)} {of}: {'é' if one else 'são'} só imagem, e "
            f"leio até {MAX_SCANNED} páginas assim por arquivo. Envie o resto em outro arquivo, por favor."
        )
    if document.unread:
        one = len(document.unread) == 1
        blocks.append(
            f"⚠️ Não consegui ler {places.pages(document.unread)} {of}. Se tiver algo para registrar, "
            f"envie uma foto {'dela' if one else 'delas'}, por favor."
        )
    if document.pictures:
        one = document.pictures == 1
        blocks.append(
            f"⚠️ Não li {'a imagem' if one else f'as {document.pictures} imagens'} que "
            f"{'está' if one else 'estão'} dentro {of}. Se tiver algo para registrar "
            f"{'nela' if one else 'nelas'}, envie uma foto, por favor."
        )
    return "\n\n".join(blocks)
