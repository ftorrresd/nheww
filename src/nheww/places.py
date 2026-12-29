"""Where a line of a document is, so that a person finds it: its page, or its number in a file that has
no pages. The one place that says it, to people and to the model, and to the database (as JSON).

Another way to be somewhere, such as the sheet of a spreadsheet, is another field, with its words."""

from __future__ import annotations

from collections.abc import Iterable, Sequence
from dataclasses import asdict, dataclass


@dataclass(frozen=True)
class Place:
    page: int | None = None  # from 1
    row: int | None = None  # the line, from 1, as a program that opens the file counts them

    def kept(self) -> dict[str, int]:
        """As the database has it: Place(**kept) is the same one."""
        return {name: value for name, value in asdict(self).items() if value is not None}

    @property
    def heading(self) -> str | None:
        """For the model, over the lines that are there. None: each line has a place of its own."""
        return f"page {self.page}" if self.page else None

    @property
    def for_model(self) -> str:
        return self.heading or f"line {self.row} of the file"

    def __str__(self) -> str:
        return f"página {self.page}" if self.page else f"linha {self.row}"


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


def lines_at(places: Sequence[Place]) -> str:
    """How many lines these are, and where: "50 linhas, nas páginas 3 e 4", "as linhas 71 a 120"."""
    if on := [place.page for place in places if place.page]:
        return f"{count(len(places), 'linha', 'linhas')}, n{pages(on)}"
    return _the([place.row for place in places if place.row], "linha")
