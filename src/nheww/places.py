"""Where a line of a document is, so that a person finds it: its page, or its number in a file that has
no pages. The one place that says it, to people and to the model, and to the database (as JSON).

Another way to be somewhere is another field, with its words. The name of a sheet is what somebody wrote. A line of a
Word document that is in no table has no place at all: its pages are only made on the screen, and nobody counts
paragraphs. It is quoted instead, and so is one of an XML or a JSON, which programs often write without a line break."""

from __future__ import annotations

from collections.abc import Iterable, Sequence
from dataclasses import asdict, dataclass
from typing import Any

from .text import quoted


@dataclass(frozen=True)
class Place:
    page: int | None = None  # from 1
    row: int | None = None  # the line, from 1, as a program that opens the file counts them
    sheet: str | None = None  # of a spreadsheet: the row is counted in it
    table: int | None = None  # of a document that has several; `row` is then the row in it
    within: str | None = None  # of an XML or a JSON: what it stands in, "/" at the top (unfold.py)
    # Some of what is written there, for a place that nothing else tells, or not well enough: in the middle of a
    # line. One that is quoted needs none.
    words: str | None = None

    def kept(self) -> dict[str, Any]:
        """As the database has it: Place(**kept) is the same one."""
        return {name: value for name, value in asdict(self).items() if value is not None}

    @property
    def heading(self) -> str | None:
        """For the model, over the lines that are there. None: each line has a place of its own."""
        if self.within:
            return f"in {quoted(self.within)}"
        if self.sheet:
            return f"sheet {quoted(self.sheet)}"
        return f"page {self.page}" if self.page else None

    @property
    def for_model(self) -> str:
        if self.sheet:
            return f"line {self.row} of the {self.heading}"
        if self.row:
            where = (
                f"row {self.row} of table {self.table}"
                if self.table
                else f"line {self.row} of the file"
            )
            return f"{quoted(self.words)} in {where}" if self.words else where
        return self.heading or (quoted(self.words) if self.words else "in the text")

    @property
    def onward(self) -> str:
        """ "da linha 12 em diante", "a partir de “Total”, na linha 12" """
        if self.words and str(self):
            return f"a partir de “{self.words}”, na {self}"
        if self.words:
            return f"de “{self.words}” em diante"
        return f"da {self}{',' if self.sheet else ''} em diante"

    def __str__(self) -> str:
        """ "página 3"; "" when only its words tell a line."""
        if self.sheet:
            return f"aba {self.sheet}, linha {self.row}"
        if self.page:
            return f"página {self.page}"
        if self.table:
            return f"linha {self.row} da tabela {self.table}"
        return f"linha {self.row}" if self.row else ""


def first_words(line: str) -> str:
    """The first words of a line, by which a person finds it."""
    words = " ".join(line.split())
    return words if len(words) <= 60 else words[:60].rpartition(" ")[0] or words[:60]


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


def count(number: int, one: str, many: str) -> str:
    return f"{number} {one if number == 1 else many}"


def pages(numbers: Iterable[int]) -> str:
    """ "a página 3", "as páginas 3 e 4" """
    return _the(numbers, "página")


def _the(numbers: Iterable[int], what: str) -> str:
    listed = ranges(numbers, " e ")
    return f"a {what} {listed}" if listed.isdigit() else f"as {what}s {listed}"


def by_sheet(places: Iterable[Place]) -> str:
    """ "aba Dezembro, linhas 2 e 5 a 7; aba Janeiro, linha 3" """
    rows: dict[str | None, list[int]] = {}
    for place in places:
        rows.setdefault(place.sheet, []).append(place.row or 0)
    return "; ".join(
        f"aba {sheet}, linha{'' if len(set(some)) == 1 else 's'} {ranges(some, ' e ')}"
        for sheet, some in rows.items()
    )


def lines_at(places: Sequence[Place]) -> str:
    """How many lines these are, and where: "50 linhas, nas páginas 3 e 4", "as linhas 71 a 120"."""
    if any(place.sheet for place in places):
        return f"{count(len(places), 'linha', 'linhas')} ({by_sheet(places)})"
    if on := [place.page for place in places if place.page]:
        return f"{count(len(places), 'linha', 'linhas')}, n{pages(on)}"
    if all(place.row and not place.table for place in places):
        return _the([place.row for place in places if place.row], "linha")
    return count(len(places), "linha", "linhas")
