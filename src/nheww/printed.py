"""The amounts and the days that are written in a line of an extrato, as banks print them. The program takes the figures
of a movimento from here and from nowhere else: a model says which of them it is, and what it says that is not among
them does not exist (linereading.py, columns.py).

**An amount** has two decimals, with a comma or a point, whatever the file does elsewhere: the last mark is the one of the
cents. Its way is what stands beside it: a minus before or after it, a plus, or the C and D of a bank. A dash that stands by itself in
the middle of a line is none of these: it parts two things ("SABOR MINEIRO - 45,90").

**A day** may have no year. Which one it is follows from the days the extrato is of (`Year`).
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import date, timedelta
from typing import Literal

from .text import normalize

Way = Literal["in", "out"]

# --- amounts --------------------------------------------------------------------------------------------------

_MINUS = "-−–"
_DECIMALS = r"\d{1,3}(?:\.\d{3})+,\d{2}|\d{1,3}(?:,\d{3})+\.\d{2}|\d+[.,]\d{2}"
_AMOUNT = re.compile(
    rf"(?P<sign>(?<![\w.,/{_MINUS}])[{_MINUS}+](?P<apart>[ ]?))?(?P<real>R\$ ?(?P<inner>[{_MINUS}+] ?)?)?"
    rf"(?<![\d./])(?<!\d,)(?P<number>{_DECIMALS})(?![\d%]|[.,/]\d)"
    rf"(?P<after> ?[{_MINUS}+](?=\s*(?:$|[;|]))| ?[CD](?![\w]))?",
    re.IGNORECASE,
)
_ABROAD = re.compile(r"(US\$|USD|EUR|€|£|GBP) ?$", re.IGNORECASE)
# All of a cell, where an amount may also be a whole number.
_CELL = re.compile(
    rf"(?P<open>\()?\s*(?P<sign>[{_MINUS}+])?\s*(?:R\$|BRL)?\s*(?P<inner>[{_MINUS}+])?\s*(?P<number>\d[\d.,]*)\s*"
    rf"(?P<after>[{_MINUS}+]|[CD]|(?P<close>\)))?",
    re.IGNORECASE,
)


@dataclass(frozen=True)
class Amount:
    cents: int  # without its way
    way: (
        Way | None
    )  # as it is marked there, for the money of a conta. None: nothing beside it says so
    start: int = 0
    end: int = 0
    letter: bool = False  # a C or a D says it, and no sign


def amounts(text: str) -> list[Amount]:
    found = []
    for one in _AMOUNT.finditer(text):
        if _ABROAD.search(text[: one.start()]) and not one["real"]:
            continue
        sign = one["sign"]
        # "- 1.208,26" is a minus when nothing stands before it, and "LOJA - 45,90" has none.
        if (
            sign
            and sign[0] != "+"
            and one["apart"]
            and re.search(r"[^\s;:|]\s*$", text[: one.start()])
        ):
            sign = None
        way = _way(sign, one["inner"], one["after"])
        letter = (one["after"] or "").strip().upper() in ("C", "D")
        found.append(Amount(_cents(one["number"]) or 0, way, one.start(), one.end(), letter))
    return found


def amount_in_cell(cell: str) -> Amount | None:
    """The amount that a cell is, and nothing else."""
    one = _CELL.fullmatch(cell.strip())
    if one is None or bool(one["open"]) != bool(one["close"]):
        return None
    cents = _cents(one["number"])
    if cents is None:
        return None
    way = "out" if one["open"] else _way(one["sign"], one["inner"], one["after"])
    return Amount(cents, way, 0, len(cell), (one["after"] or "").upper() in ("C", "D"))


def cents_said(said: str) -> int | None:
    """Of an amount that a model repeats, without its way."""
    one = amount_in_cell(said)
    return one.cents if one else None


def _way(*marks: str | None) -> Way | None:
    ways: set[Way] = set()
    for mark in marks:
        if mark := (mark or "").strip().upper():
            ways.add("in" if mark in ("+", "C") else "out")
    return ways.pop() if len(ways) == 1 else None


def _cents(number: str) -> int | None:
    """1.234,56 and 1,234.56 and 1234.5 and 1.234, which is a thousand and more: no bank writes a tenth of a cent."""
    marks = [mark for mark in number if mark in ".,"]
    digits = re.sub(r"[.,]", "", number)
    if not marks:
        return int(digits) * 100
    after = len(number) - max(number.rfind("."), number.rfind(",")) - 1
    if after == 3 and len(set(marks)) == 1:
        return int(digits) * 100
    if after not in (1, 2) or marks.count(marks[-1]) > 1:
        return None
    return int(digits) * 10 ** (2 - after)


# --- days -----------------------------------------------------------------------------------------------------

_MONTHS = ("jan", "fev", "mar", "abr", "mai", "jun", "jul", "ago", "set", "out", "nov", "dez")
_IN_WORDS = (
    r"jan(?:eiro)?|fev(?:ereiro)?|mar(?:co)?|abr(?:il)?|mai(?:o)?|jun(?:ho)?|jul(?:ho)?|ago(?:sto)?|set(?:embro)?"
    r"|out(?:ubro)?|nov(?:embro)?|dez(?:embro)?"
)
_DAY = re.compile(
    r"(?<![\d.,/-])(?:"
    r"(?P<y1>20\d{2})[-/](?P<m1>\d{1,2})[-/](?P<d1>\d{1,2})(?!\d)"
    r"|(?P<d2>\d{1,2})(?P<mark>[/.-])(?P<m2>\d{1,2})(?P=mark)(?P<y2>20\d{2}|\d{2}(?![\d.,]))"
    r"|(?P<d3>\d{1,2})/(?P<m3>\d{1,2})(?![\d/])"
    rf"|(?P<d4>\d{{1,2}})[ºo°]?(?: de |[ /-])?(?P<m4>{_IN_WORDS})\b\.?(?:(?: de |[ /-])(?P<y4>20\d{{2}}|\d{{2}}(?![\d/.,])))?"
    r")"
)


@dataclass(frozen=True)
class Day:
    day: int
    month: int
    year: int | None
    start: int = 0
    end: int = 0


def days(text: str) -> list[Day]:
    # The same length as the text, so that a place in one is the place in the other.
    plain = "".join((normalize(char) or " ")[:1] for char in text)
    found = []
    for one in _DAY.finditer(plain):
        which = next(n for n in (1, 2, 3, 4) if one[f"d{n}"])
        month = one[f"m{which}"]
        number = _MONTHS.index(month[:3]) + 1 if which == 4 else int(month)
        year = one[f"y{which}"] if which != 3 else None
        full = None if year is None else int(year) + (2000 if len(year) == 2 else 0)
        day = Day(int(one[f"d{which}"]), number, full, one.start(), one.end())
        if _on(day, day.year or 2024) is not None:
            found.append(day)
    return found


def days_in_front(text: str) -> list[Day]:
    """Those before any word, when it begins with one: "03/11 04/11 LOJA AZUL 03/10" has two."""
    front: list[Day] = []
    if begins_with_day(text) is not None:
        for day in days(text):
            if front and re.search(r"[^\W\d_]", text[front[-1].end : day.start]):
                break
            front.append(day)
    return front


_MONTH = re.compile(
    rf"(?<![\d./-])(?P<number>\d{{1,2}}) ?/ ?(?P<y1>20\d{{2}})(?![\d/])"
    rf"|(?<![\d./-])(?<!\d de )(?<!\d )\b(?P<name>{_IN_WORDS})\b\.?(?: de |[ /-])(?P<y2>20\d{{2}})(?!\d)"
)


def months(text: str) -> list[tuple[date, date]]:
    """The first and the last day of each month that is named without a day: "11/2026", "novembro de 2026"."""
    found = []
    for one in _MONTH.finditer(" ".join(normalize(text).split())):
        number = int(one["number"]) if one["number"] else _MONTHS.index(one["name"][:3]) + 1
        year = int(one["y1"] or one["y2"])
        if 1 <= number <= 12:
            following = date(year + number // 12, number % 12 + 1, 1)
            found.append((date(year, number, 1), following - timedelta(days=1)))
    return found


def begins_with_day(text: str) -> Day | None:
    """The day a line begins with, after the name of the day of the week, or of its column, if there is one."""
    first = next(iter(days(text)), None)
    if first is None:
        return None
    before = re.sub(r"[^a-z]", "", normalize(text[: first.start]))
    week = r"(data|(segunda|terca|quarta|quinta|sexta)(feira)?|sabado|domingo|seg|ter|qua|qui|sex|sab|dom|dia)?"
    column = re.fullmatch(
        r"\s*[^:;|]{1,40}:\s*", text[: first.start]
    )  # of a row, whose cells have their names
    return first if column or re.fullmatch(week, before) else None


def side_by_side(text: str) -> list[str]:
    """A line of a page with two columns has two movimentos, and is two lines: "03/11 SABOR MINEIRO 45,90 12/09 LOJA AZUL 03/10 120,00". Each part begins with a day,
    and ends with its only amount. Any other line is one."""
    if begins_with_day(text) is None:
        return [text]
    parts, start = [], 0
    for one in amounts(text):
        minus = re.match(rf" ?[{_MINUS}](?=\s|$)", text[one.end :])  # of what stands before it
        end = one.end + (minus.end() if minus else 0)
        part = text[start:end]
        day = begins_with_day(part)
        if day is None or not re.search(r"[^\W\d_]{2}", part[day.end : one.start - start]):
            return [text]
        parts.append(part.strip())
        start = end
    return parts if parts and not text[start:].strip() else [text]


@dataclass(frozen=True)
class Year:
    """Which year a day without one is of: the days the extrato is of say it, or the day it was sent: nothing on it is
    still to come."""

    first: date | None
    last: date | None
    sent: date

    def of(self, day: Day) -> date | None:
        if day.year is not None:
            return _on(day, day.year)
        last = self.last or self.sent
        near = [
            found
            for year in range(last.year - 1, last.year + 2)
            if (found := _on(day, year)) is not None
        ]
        if self.first is not None and self.last is not None:
            within = [one for one in near if self.first <= one <= self.last]
            if within:
                return within[-1]
        # A day or so past the end: an extrato may be of the night it was made.
        before = [one for one in near if one <= last + timedelta(days=5)]
        return max(before, default=None)


def _on(day: Day, year: int) -> date | None:
    try:
        return date(year, day.month, day.day)
    except ValueError:
        return None


# --- the words -------------------------------------------------------------------------------------------------


def words(lines: list[str], *, table: bool) -> str:
    """What a movimento is called: its lines without the day they begin with and without the amounts. `table`: each cell stands
    after the name of its column, which goes too."""
    said = []
    for line in lines:
        cuts = [(one.start, one.end) for one in amounts(line)]
        if (day := begins_with_day(line)) is not None:
            cuts.append((0 if not table else day.start, day.end))
        for start, end in sorted(cuts, reverse=True):
            line = f"{line[:start]} {line[end:]}"
        if table:
            pieces = [
                re.sub(r"^[^:;|]{1,40}:(?:\s|$)", "", piece.strip()).strip()
                for piece in re.split(r"; | \| ", line)
            ]
            line = " ".join(one for one in pieces if re.search(r"[^\W\d_]", one))
        said.append(line)
    whole = " ".join(" ".join(said).split())
    return re.sub(r"^[\s\-−–|;:•]+|[\s\-−–|;:]+$|R\$\s*$", "", whole).strip()
