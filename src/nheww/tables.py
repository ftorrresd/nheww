"""Files that are tables, such as the extrato a bank exports or a list of purchases: each row becomes one line, with every cell
under the heading of its column. So a row says by itself what it is, in whatever part of a long
file it is read, and an amount in "Débito" cannot pass for one in "Crédito".

A format gives a `Table` for each table it has: its rows in order, each with its place (places.py), and `rendered`
does the rest. This runs in the process of apart.py: it reads what somebody sent.
"""

from __future__ import annotations

import csv
import io
import re
from collections.abc import Callable, Iterable, Iterator, Sequence
from dataclasses import dataclass
from itertools import count
from typing import Any

from .formats import NO_RESULT, one_line
from .text import DAY_BY_A_PROGRAM, DAY_BY_PEOPLE

Row = tuple[dict[str, Any], Sequence[str]]  # its place, as Place.kept() gives it, and its cells
# How many cells the heading over a row has (0: there is none), and its own, without the empty ones at its end.
Cells = tuple[int, Sequence[str]]


@dataclass
class Table:
    rows: Iterable[Row]  # the empty ones too: what comes after one may have a heading of its own
    heading: Sequence[str] = ()  # when the format knows it. Otherwise it is looked for in the rows
    # Between the cells of a row with more or fewer of them than its heading: it is given as written.
    separator: str = " | "
    # What the columns are called, when the format knows more of it than the row that is their heading says.
    heading_from: Callable[[dict[str, Any], Sequence[str]], Sequence[str]] | None = None


# --- what a cell is ---------------------------------------------------------------------------------

_DATE = rf"(?:{DAY_BY_A_PROGRAM}|{DAY_BY_PEOPLE})"
_HOUR = r"\d{1,2}:\d{2}(?::\d{2}(?:[.,]\d+)?)?"
_ZONE = r"(?:Z|[+-]\d{2}:?\d{2})?"
_DAY = re.compile(rf"{_DATE}(?:(?:T| +(?:às )?|, )(?P<hour>{_HOUR}) ?{_ZONE})?", re.IGNORECASE)
_NUMBER = re.compile(
    r"[(+−-]? ?(?:R\$|US\$|BRL|€|£)? ?[+−-]? ?\d[\d.,]*(?: ?[+−-]| ?[CD]|\)|%)?", re.IGNORECASE
)
_MIDNIGHT = re.compile(r"00:00(?::00(?:[.,]0+)?)?")
_NOON = re.compile(r"12:00(?::00(?:[.,]0+)?)?")


def _is_day(cell: str) -> bool:
    return _DAY.fullmatch(cell) is not None


def _is_number(cell: str) -> bool:
    return _NUMBER.fullmatch(cell) is not None


def _filled(cells: Sequence[str]) -> int:
    return sum(map(bool, cells))


# --- rows into lines --------------------------------------------------------------------------------

AHEAD = 3  # rows after a heading among which its first one is: a title may come between
LONGEST_HEADING = 80
SHOWN_HEADING = 40


def rendered(table: Table, most: int) -> Iterator[tuple[dict[str, Any], str, Cells]]:
    """Each row with something in it, as (its place, its line, its cells). At most `most` of them are looked at."""
    rows: list[tuple[dict[str, Any], list[str], int, bool]] = []
    after_break = True
    for place, written in table.rows:
        cells = _clean(written)
        while cells and not cells[-1]:
            cells.pop()
        if not cells:
            after_break = True
            continue
        rows.append((place, cells, len(written), after_break))
        after_break = _filled(cells) == 1  # the title of what follows
        if len(rows) == most:
            break
    _without_empty_hours([cells for _, cells, _, _ in rows])
    heading, across = list(table.heading), len(table.heading)
    for number, (place, cells, width, apart) in enumerate(rows):
        after = [cells for _, cells, _, _ in rows[number + 1 : number + 1 + AHEAD]]
        begins = apart or _filled(cells) > _filled(heading) or _repeats(cells, heading)
        if not table.heading and begins and _is_heading(cells, after):
            heading = list(table.heading_from(place, cells) if table.heading_from else cells)
            across = width
            yield place, " | ".join(filter(None, cells)), (across, cells)
        elif heading and width != across and (_filled(cells) > 1 or not cells[0]):
            # Nobody knows which cell is under which name: the row of an amount that a comma broke in two.
            yield place, _as_written(cells, width, table.separator), (across, cells)
        else:
            yield place, _line(cells, heading), (across, cells)


def _clean(cells: Sequence[str]) -> list[str]:
    return [one_line(cell) for cell in cells]


def _repeats(cells: Sequence[str], heading: Sequence[str]) -> bool:
    """Does it say again what the columns are called? One name in its own column is enough. In another column
    it takes two: "Crédito" can also be what a cell says."""
    names, known = [cell.casefold() for cell in cells], [name.casefold() for name in heading]
    return any(name and name == other for name, other in zip(names, known, strict=False)) or (
        sum(bool(name) and name in known for name in names) > 1
    )


def _as_written(cells: Sequence[str], width: int, separator: str) -> str:
    """With the empty ones, so that each can be counted."""
    every = [*cells, *[""] * (width - len(cells))]
    return separator.join(f'"{cell}"' if separator in cell else cell for cell in every)


def _is_heading(cells: Sequence[str], after: Sequence[Sequence[str]]) -> bool:
    """Two names or more, over a row that has a day or a number."""
    if _filled(cells) < 2 or any(
        len(cell) > LONGEST_HEADING or _is_day(cell) or _is_number(cell) for cell in cells
    ):
        return False
    first = next((row for row in after if _filled(row) > 1), ())
    return any(
        _is_day(cell) or _is_number(cell) or re.fullmatch(_HOUR, cell) or cell == NO_RESULT
        for cell in first
    )


def _line(cells: Sequence[str], heading: Sequence[str]) -> str:
    if _filled(cells) == 1 and cells[0]:
        return cells[0]  # a title, or a remark
    if not heading:
        return " | ".join(filter(None, cells))
    return "; ".join(
        f"{name[:SHOWN_HEADING]}: {cell}" if name else cell
        for name, cell in zip(heading, cells, strict=False)
        if cell
    )


def _without_empty_hours(rows: Sequence[list[str]]) -> None:
    """Take out the hours that say nothing: midnight, with which programs fill in one they do not know, noon when every
    day of its column has it, and any other that is the same in a whole column."""
    for column in range(max(map(len, rows), default=0)):
        days = {
            number: day
            for number, cells in enumerate(rows)
            if column < len(cells) and (day := _DAY.fullmatch(cells[column]))
        }
        found = {number: day for number, day in days.items() if day["hour"]}
        same = len(found) > 2 and len({day["hour"] for day in found.values()}) == 1
        noon = all(day["hour"] and _NOON.fullmatch(day["hour"]) for day in days.values())
        for number, day in found.items():
            if same or noon or _MIDNIGHT.fullmatch(day["hour"]):
                rows[number][column] = re.match(_DATE, day[0])[0]  # type: ignore[index]


# --- CSV --------------------------------------------------------------------------------------------

_SEPARATORS = ";\t,"
_SAMPLE = 100_000  # letters at the start of a text, enough to know what it is


def csv_separator(text: str) -> str | None:
    """What separates the cells of a text that is a table. None: it is none."""
    text = text[: len(text) - len(text.lstrip()) + _SAMPLE]
    if text.lstrip()[:1] == "<":  # XML and the like
        return None
    if told := _told_separator(text):
        return told
    among = _SEPARATORS.replace(",", "") if _only_in_amounts(text) else _SEPARATORS
    rows = {separator: _rows_in(text, separator) for separator in among}
    best = max(rows, key=lambda separator: rows[separator])
    return best if rows[best] else None


# An amount, and not the end of a day with a cell after it: "2026-11-12,45".
_AMOUNT = re.compile(r"(?<![\d/.-])-?\d{1,3}(\.?\d{3})*,\d\d(?!\d)")


def _only_in_amounts(text: str) -> bool:
    """Are the commas of most lines nothing but those of "R$ 208,90"? So a bank prints a page."""
    lines = [line for line in text.splitlines() if "," in line]
    return sum("," in _AMOUNT.sub("", line) for line in lines) * 2 < len(lines)


def _told_separator(text: str) -> str | None:
    """Excel's own way to say it, in a first line that it does not count as a row."""
    told = re.match(r'"?sep=(.)"?[ \t]*(?=\n|\r|$)', text, re.IGNORECASE)
    return told[1] if told else None


def _rows_in(text: str, separator: str) -> int:
    """How many rows of a table there are when this separates its cells; 0 when it is no table."""
    records = [cells for _, written in _records(text, separator) if any(cells := _clean(written))]
    width = 0
    good = others = 0
    for number, cells in enumerate(records):
        if _filled(cells) > max(1, width) and _is_heading(
            cells, records[number + 1 : number + 1 + AHEAD]
        ):
            width, others = len(cells), 0
        elif width:
            fits = 1 < _filled(cells) and len(cells) <= width
            good, others = good + fits, others + (not fits)
        elif any(map(_is_day, cells)) and any(map(_is_number, cells)) and len(cells) > 2:
            good += 1  # a table without a heading
        else:
            others += 1
    # A comma is also in what people write, and in the amounts.
    enough = 2 if separator == "," and width < 3 else 1
    return good if good >= enough and good >= others else 0


def csv_table(text: str, separator: str) -> Table:
    if _told_separator(text):
        text = text.partition("\n")[2] if "\n" in text else text.partition("\r")[2]
    rows = (({"row": row}, cells) for row, cells in _records(text, separator))
    return Table(rows, separator=separator)


def _records(text: str, separator: str) -> Iterator[tuple[int, list[str]]]:
    """The rows with their numbers, as a spreadsheet program counts them: a line break inside quotes begins none.

    In a row whose quotes are not right they are taken as letters like the others, and in no other row. One that is
    never closed would swallow the rows after it: that row ends with its line too."""
    source = io.StringIO(text, newline=None)

    def reader() -> Iterator[list[str]]:
        return csv.reader(iter(source.readline, ""), delimiter=separator, strict=True)

    rows = reader()
    for row in count(1):
        begins = source.tell()
        try:
            cells = next(rows, None)
        except csv.Error:
            source.seek(begins)
            line = source.readline().rstrip("\n")
            cells = [cell.strip().strip('"') for cell in line.split(separator)]
            rows = reader()
        if cells is None:
            return
        yield row, cells
