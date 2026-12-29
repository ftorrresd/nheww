"""When something happened: what a person says of it, what a document prints, and how the two are put
together. The only place that reads the hour of a receipt.

**On the casa's clock.** A time in a document is taken as printed, except in two cases, in which it is
Brasília's, or that of the zone it says, and is converted:

- the document says its zone or offset ("horário de Brasília", "-03:00");
- it says none, and is later than the message it came with by no more than Brasília is ahead of the
  casa. Nobody sends a receipt before the payment.

Both differences come from the time zone database.

**Together.** What was said and what is printed complete each other, and what a person says of the hour
counts. When they give different days this does not choose: it returns both (`Differ`), and a person says.
What neither gives stays None: the caller decides what stands for it.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import UTC, date, datetime, time, timedelta, timezone, tzinfo
from zoneinfo import ZoneInfo

from .text import normalize

BRASILIA = ZoneInfo("America/Sao_Paulo")
_OFFSET = re.compile(r"[+\-\u2212\u2013]\s?(\d{1,2})(?::?([0-5]\d))?(?!\d)")
_NOT_SHOWN = ("", "none", "not shown", "local", "local time", "horario local")


@dataclass(frozen=True)
class Happened:
    """A day and an hour of the casa, each None when nobody gave it."""

    day: date | None = None
    hour: time | None = None


@dataclass(frozen=True)
class Printed:
    """What a document prints, as it is printed."""

    day: date | None = None
    hour: time | None = None
    zone: tzinfo | None = None


@dataclass(frozen=True)
class Differ:
    """The person and the document give different days."""

    said: Happened
    printed: Happened


def zone_of(text: str) -> tzinfo | None:
    """ "horário de Brasília", "GMT-3", "-03:00". None when it says none; ValueError when it is no zone."""
    words = " ".join(normalize(text).split())
    if words in _NOT_SHOWN:
        return None
    if "brasilia" in words or words == "brt":
        return BRASILIA
    if found := _OFFSET.search(words):
        offset = timedelta(hours=int(found[1]), minutes=int(found[2] or 0))
        if offset <= timedelta(hours=14):
            return timezone(offset if found[0][0] == "+" else -offset)
    if words in ("utc", "gmt", "z"):
        return UTC
    if city := re.search(r"(?:hor\w+|hora) (?:oficial )?(?:de |do )([a-z ]+)$", words):
        try:
            return ZoneInfo("America/" + city[1].title().replace(" ", "_"))
        except (KeyError, ValueError, OSError):
            pass
    raise ValueError('a zone looks like "horario de Brasilia" or "-03:00"')


def happened(said: Happened, printed: Printed, written: datetime) -> Happened | Differ:
    """`written`: when the message the document came with was written, on the casa's clock."""
    there = _at_home(printed, written)
    if said.day and printed.day and said.day not in (printed.day, there.day):
        return Differ(Happened(said.day, _own_hour(said, printed)), there)
    if printed.day:
        day = there.day  # (also of a day the person read off the receipt)
    else:
        day = said.day or there.day
    return Happened(day, _own_hour(said, printed) or there.hour)


def chosen(day: date, between: Differ) -> Happened:
    """The day a person chose of the two, or yet another, with the hour that goes with it."""
    return next((one for one in (between.said, between.printed) if one.day == day), Happened(day))


def day_labels(between: Differ) -> list[str]:
    """The two days as options to tap, said first: "29/11"."""
    days = [one.day for one in (between.said, between.printed) if one.day]
    same_year = len({one.year for one in days}) == 1
    return [f"{one:%d/%m}" if same_year else f"{one:%d/%m/%Y}" for one in days]


def _own_hour(said: Happened, printed: Printed) -> time | None:
    """The hour the person gave, unless it only is the one the document prints."""
    if said.hour is None or printed.hour is None:
        return said.hour
    same = said.hour.replace(second=0, microsecond=0) == printed.hour.replace(
        second=0, microsecond=0
    )
    return None if same else said.hour


def _at_home(printed: Printed, written: datetime) -> Happened:
    home, sent = written.tzinfo, written.astimezone(UTC)
    in_brasilia = written.astimezone(BRASILIA)
    ahead = (in_brasilia.utcoffset() or timedelta(0)) - (written.utcoffset() or timedelta(0))

    def too_late(moment: datetime) -> bool:
        return timedelta(0) < moment.astimezone(UTC) - sent <= ahead

    if printed.hour is None:
        # A day that had not begun at home had begun in Brasília.
        if printed.day and too_late(datetime.combine(printed.day, time.min, home)):
            return Happened(written.date())
        return Happened(printed.day)
    zone = printed.zone
    day = printed.day or (written.astimezone(zone) if zone else written).date()
    moment = datetime.combine(day, printed.hour, zone or home)
    if zone is None and too_late(moment):
        moment = datetime.combine(day, printed.hour, BRASILIA)
    moment = moment.astimezone(home)
    return Happened(moment.date(), moment.time())
