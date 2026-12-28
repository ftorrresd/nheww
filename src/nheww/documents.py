"""PDFs too long for one run: how they are divided, and what is said about them.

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
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from typing import Any

from .text import KINDS, fmt_day, fmt_money, parcelas_shown, quoted

# The most that is read of one file. A page that would pass a limit is left out whole, with the
# ones after it, and the person is told which pages those are.
MAX_PAGES = 60
MAX_LINES = 1500
MAX_CHARS = 150_000

# One run's share. A line may take a tool call of its own, and all of them have to fit in what
# the model can write in one answer (llm.py, max_tokens). A PDF within it is not divided.
PART_LINES = 50
PART_CHARS = 6000

HEADER_LINES = 15  # the start of a document names its holder, its period, its due date
HEADINGS = 15  # the latest lines set aside: the heading a part's lines stand under
PREVIOUS_LINES = 5

CARDS = 8  # up to this many entries are shown as cards; more, as a list of one line each
QUOTED_LINES = 20  # lines quoted to the person under each kind of problem


@dataclass
class Line:
    number: int
    page: int
    text: str
    outcome: str | None = None  # see migrations/0002; None = still to be handled
    entry: int | None = None
    note: str | None = None


@dataclass
class Document:
    """A PDF as the database keeps it. Only one too long for one run has `lines`."""

    id: int  # the attachment's number
    pages: int
    beyond: list[int] = field(default_factory=list)
    blank: list[int] = field(default_factory=list)
    lines: list[Line] = field(default_factory=list)

    @property
    def open(self) -> list[Line]:
        return [line for line in self.lines if line.outcome is None]

    def having(self, outcome: str) -> list[Line]:
        return [line for line in self.lines if line.outcome == outcome]

    def entries(self, outcome: str = "recorded") -> list[int]:
        """The numbers of the entries its lines are, each once."""
        return sorted({line.entry for line in self.having(outcome) if line.entry is not None})


def lines_of(pages: Mapping[int, str]) -> list[tuple[int, str]]:
    """The lines that have something in them, each with its page."""
    return [(page, line) for page, text in pages.items() for line in text.splitlines() if line]


def fits_one_run(lines: Sequence[tuple[int, str]]) -> bool:
    return len(lines) <= PART_LINES and sum(len(text) for _, text in lines) <= PART_CHARS


def next_part(document: Document) -> list[Line]:
    """The first lines still to be handled, as many as fit one run and at least one."""
    part: list[Line] = []
    chars = 0
    for line in document.open[:PART_LINES]:
        chars += len(line.text)
        if part and chars > PART_CHARS:
            break
        part.append(line)
    return part


# --- what the model reads ------------------------------------------------------------------------

INSTRUCTIONS = """

## Now: a long document, part by part
The person sent a PDF too long to be read at once. You are working through it one part at a \
time, before answering them. In this run you do not talk to anybody: nothing you write is \
shown, and there is no question to ask. Handle the lines under "Lines to handle now", and end \
your turn with the single word "ok". The reply to the person is written in a later run, after \
the last part.
- Every numbered line has to be accounted for, exactly once. A line that is a purchase, a \
payment, a refund ("ESTORNO") or income: record_transaction, with the line's number in `lines`. Any other line: \
set_lines_aside, one call for all the lines with the same reason. Make all the calls together, \
in one turn.
- An entry may be written over several lines (the date, the shop and the amount apart): give \
all of them in `lines` of one single call. Never record a total, a subtotal, a balance or a \
sum of other lines as an entry of its own.
- If the last lines begin an entry whose rest is not there, leave those lines alone: they come \
back at the start of the next part, with the rest. When it says that these are the last lines \
of the document, nothing follows: account for all of them.
- A line of a card bill that is one installment ("3/10", "PARC 03/10") is recorded as that one: \
installments 10, installment 3 and the amount of the line, never that of the whole purchase. Its day \
is often the day of the purchase, months before the others: then pass it in purchase_date and leave \
date empty. The one of the month before may be in the ledger already: the system links the two.
- Not every long document is a statement. A bill or a receipt of many lines is one entry: \
record it once, with the lines that state it, and set the others aside as not_an_entry. If the \
list of entries made in this conversation shows it was recorded in an earlier part, set aside \
everything that only details it.
- The year may be stated only at the start of the document, and the person or the card only in \
a heading: "Lines for reference" shows those. They are accounted for already.
- What the person wrote with the document applies to its lines ("tudo no crédito da Ana"). If \
they wrote that it is not to be recorded, set the lines aside as not_an_entry. Anything else \
they asked for is dealt with in the later run.
- If the kind, the amount in reais, the counterparty or the category of an expense or a refund cannot be told \
or inferred, do not guess: \
set_lines_aside with needs_person. The same when it is clear what was bought and no category of the \
list covers it: the note says what it is ("ração, nenhuma categoria serve"), and the people decide \
later. "Outros" is not the place for it. A payment method that cannot be told is "unknown".
- possible_duplicate means an entry that no other line of this document accounts for: if it \
is the same purchase, set the line aside as already_recorded with that entry's number; if it \
clearly is another one, record it with allow_duplicate."""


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
        f"# The document: attachment #{document.id}, a PDF of {document.pages} pages and "
        f"{len(document.lines)} lines"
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


def _numbered(lines: Iterable[Line]) -> list[str]:
    out: list[str] = []
    page = None
    for line in lines:
        if line.page != page:
            page = line.page
            out.append(f"[page {page}]")
        # A line of its own, and one only, with its number where other texts have just a bar.
        out.append(f"{line.number}| {' '.join(line.text.splitlines())}")
    return out


def summary(document: Document) -> list[str]:
    """What the model knows of a document in the runs that converse with the person: for a
    long one, what became of its lines instead of the lines; for any, the pages not read."""
    out = []
    if document.lines:
        made, had = document.entries(), document.entries("existing")
        out.append(
            f"{document.pages} pages, {len(document.lines)} lines: too long to show here. It has "
            "been worked through line by line already; record nothing more from it on your own."
        )
        out.append(
            f"New entries recorded from it: {len(made)}"
            + (f", from #{made[0]} to #{made[-1]}. " if made else ". ")
            + f"Lines the ledger already had: {len(document.having('existing'))}"
            + (f" (entries {_some(had)})" if had else "")
            + f". Lines with no entry in them: {len(document.having('nothing'))}."
        )
        out.append(
            "The system lists all of this to the person under your reply, the pages and lines "
            "with a problem included: say in one sentence that the document was read and "
            "recorded, without repeating it, and do not say that everything was recorded when "
            "something below was not."
        )
        if pending := document.having("pending"):
            out.append(
                "Lines not recorded because the person has to say something first (ask with "
                "ask_question, in one question; when the answer arrives, record each with its "
                f"number in `lines` and receipt {document.id}):"
            )
            out += [
                f"line {line.number} (page {line.page}): {quoted(line.text)}: {quoted(line.note or '')}"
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
    if document.blank:
        out.append(f"Pages with no readable text (scanned or empty): {ranges(document.blank)}.")
    return out


def _some(numbers: Sequence[int], limit: int = 20) -> str:
    more = f" and {len(numbers) - limit} more" if len(numbers) > limit else ""
    return ", ".join(f"#{number}" for number in numbers[:limit]) + more


def ranges(numbers: Iterable[int], last: str = ", ") -> str:
    """[3, 5, 6, 7] -> "3, 5-7" for the model; with last=" e " as people read it: "3 e 5 a 7"."""
    runs: list[list[int]] = []
    for number in sorted(set(numbers)):
        if runs and number == runs[-1][-1] + 1:
            runs[-1].append(number)
        else:
            runs.append([number])
    dash = "-" if last == ", " else " a "
    parts = []
    for run in runs:
        if len(run) == 2 and dash != "-":
            parts += [str(run[0]), str(run[1])]
        else:
            parts.append(str(run[0]) if len(run) == 1 else f"{run[0]}{dash}{run[-1]}")
    return last.join([", ".join(parts[:-1]), parts[-1]]) if len(parts) > 1 else "".join(parts)


# --- what people read (pt-BR, light HTML) -------------------------------------------------------


def _pages(numbers: Iterable[int]) -> str:
    listed = ranges(numbers, " e ")
    return f"a página {listed}" if listed.isdigit() else f"as páginas {listed}"


def _count(number: int, one: str, many: str) -> str:
    return f"{number} {one if number == 1 else many}"


def reading_in_parts(document: Document) -> str:
    return (
        f"Recebi um PDF longo, com {_count(document.pages, 'página', 'páginas')} e "
        f"{len(document.lines)} linhas. Vou ler em partes e respondo quando terminar."
    )


def entry_line(entry: Mapping[str, Any]) -> str:
    """An entry in one line, for a list too long for cards."""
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
        out.append(f"• página {line.page}: {html.escape(line.text[:200], quote=False)}{note}")
    if rest := lines[QUOTED_LINES:]:
        out.append(
            f"• e mais {_count(len(rest), 'linha', 'linhas')}, n{_pages(line.page for line in rest)}"
        )
    return "\n".join(out)


def report(document: Document, entries: Sequence[Mapping[str, Any]], name: str = "PDF") -> str:
    """What became of a document, whatever the model writes about it: the entries made from it
    (when they are not shown as cards), and everything in it that was not read or recorded."""
    blocks = []
    if entries:
        blocks.append(
            f"Lançamentos registrados do {name}: {len(entries)}\n"
            + "\n".join(entry_line(entry) for entry in entries)
        )
    if existing := document.having("existing"):
        numbers = document.entries("existing")
        listed = ", ".join(f"#{number}" for number in numbers)
        blocks.append(
            f"{_count(len(existing), 'linha', 'linhas')} do {name} já "
            f"{'estava registrada' if len(existing) == 1 else 'estavam registradas'}: {listed}."
        )
    if nothing := document.having("nothing"):
        blocks.append(
            f"{_count(len(nothing), 'linha', 'linhas')} do {name} sem lançamento "
            "(cabeçalhos, totais e saldos)."
        )
    if pending := document.having("pending"):
        blocks.append(
            f"⚠️ Não registrei {_count(len(pending), 'linha', 'linhas')} do {name}, por falta de "
            f"informação:\n{_quoted(pending)}"
        )
    if failed := document.having("failed") + document.open:
        blocks.append(
            f"⚠️ Não consegui tratar {_count(len(failed), 'linha', 'linhas')} do {name}. "
            f"Confira, por favor:\n{_quoted(failed)}"
        )
    if document.beyond:
        blocks.append(
            f"⚠️ Não li {_pages(document.beyond)} do {name}: leio até {MAX_PAGES} páginas ou "
            f"{MAX_LINES} linhas por arquivo. Envie o restante em outro arquivo, por favor."
        )
    if document.blank:
        which = _pages(document.blank)
        one = len(document.blank) == 1
        blocks.append(
            f"⚠️ {which[0].upper()}{which[1:]} do {name} não {'tem' if one else 'têm'} texto "
            f"legível ({'parece digitalizada' if one else 'parecem digitalizadas'} ou em branco). "
            "Se houver algo a registrar, envie uma foto, por favor."
        )
    return "\n\n".join(blocks)
