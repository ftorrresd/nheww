"""How long the files people sent are kept: MONTHS months of the calendar, on the casa's clock, from
the day they were sent, also as the receipt of a lançamento. Lançamentos and messages have no limit.

Erasing is for good, so whatever is not certain keeps a file: `tidy` leaves one that nheww has
yet to read, and one whose day is not known. `attachments.sent_at` is written so that a clock that was
behind when a file arrived does not make it older than what had been sent before it (Store._write).

A file has the day of the last message that has it. Whoever erases it is files.KeptFiles.tidy.
"""

from __future__ import annotations

import sqlite3
from calendar import monthrange
from collections.abc import Iterable
from dataclasses import dataclass
from datetime import date, datetime, timedelta, tzinfo

from .db import parse_utc

MONTHS = 6

# Each file that somebody can open: when it was last sent (NULL: not known) and whether an event that
# is still in the queue has to read it.
SENT = """
SELECT a.file, CASE WHEN count(*) = count(a.sent_at) THEN CAST(max(a.sent_at) AS TEXT) END AS sent,
       max(a.extracted IS NULL AND EXISTS (
           SELECT 1 FROM inbox i WHERE i.message_id = a.message_id AND i.status = 'queued')) AS unread
FROM attachments a JOIN files f ON f.file = a.file
WHERE a.kind <> 'voice' AND a.erased_at IS NULL AND a.expired_at IS NULL
GROUP BY a.file
"""


@dataclass(frozen=True)
class Sent:
    file: str
    last_day: date | None  # None: when it was sent is not known, and it stays
    unread: bool

    def over(self, today: date) -> bool:
        return self.last_day is not None and today > self.last_day


def last_day(sent: datetime, tz: tzinfo) -> date:
    """The last day, in the casa's time zone, on which a file can be opened: the same day of the month
    MONTHS later, or the last one of a month that is shorter."""
    day = sent.astimezone(tz).date()
    years, month = divmod(day.month - 1 + MONTHS, 12)
    year, month = day.year + years, month + 1
    return date(year, month, min(day.day, monthrange(year, month)[1]))


def sent_files(rows: Iterable[sqlite3.Row], tz: tzinfo) -> list[Sent]:
    return [
        Sent(
            row["file"],
            last_day(parse_utc(row["sent"]), tz) if row["sent"] else None,
            bool(row["unread"]),
        )
        for row in rows
    ]


def next_look(files: Iterable[Sent], now: datetime, tz: tzinfo) -> datetime | None:
    """When the next one is due, of those that are left; None when none ever is."""
    today = now.astimezone(tz).date()
    looks = []
    for one in files:
        if one.over(today):
            looks.append(now + timedelta(hours=1))  # nheww has yet to read it
        elif one.last_day is not None:
            after = one.last_day + timedelta(days=1)
            looks.append(datetime(after.year, after.month, after.day, tzinfo=tz))
    return min(looks, default=None)
