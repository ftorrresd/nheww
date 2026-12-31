"""The days on which banks in Brazil move money between them: Monday to Friday, without the national holidays. A Pix
goes at once on any day, but many banks enter what happened on another one on the next of these.

The holidays are worked out, those that follow Easter too, so there is no list to keep. One that only a state or a city has is
a working day here, as it is for the banks among themselves.
"""

from __future__ import annotations

from datetime import date, timedelta

# Day and month. The last one is national since 2024.
FIXED = ((1, 1), (21, 4), (1, 5), (7, 9), (12, 10), (2, 11), (15, 11), (25, 12), (20, 11))
SINCE_2024 = (20, 11)
# From Easter: the two days of Carnaval, Sexta-feira Santa, Corpus Christi.
MOVABLE = (-48, -47, -2, 60)


def is_working(day: date) -> bool:
    if day.weekday() >= 5:
        return False
    if (day.day, day.month) in FIXED and (day.year >= 2024 or (day.day, day.month) != SINCE_2024):
        return False
    return (day - easter(day.year)).days not in MOVABLE


def between(one: date, other: date) -> int:
    """How many working days one is after the other, whichever comes first: Friday and Monday are 1 apart, and so are
    Saturday and Monday; Saturday and Sunday 0."""
    first, last = sorted((one, other))
    return sum(is_working(first + timedelta(days=n)) for n in range(1, (last - first).days + 1))


def easter(year: int) -> date:
    """By the Gregorian calendar (the "anonymous" algorithm)."""
    a, b, c = year % 19, year // 100, year % 100
    d, e = divmod(b, 4)
    g = (8 * b + 13) // 25
    h = (19 * a + b - d - g + 15) % 30
    i, k = divmod(c, 4)
    m = (32 + 2 * e + 2 * i - h - k) % 7
    n = (a + 11 * h + 22 * m) // 451
    month, day = divmod(h + m - 7 * n + 114, 31)
    return date(year, month, day + 1)
