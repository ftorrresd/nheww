"""Relatórios: what the casa asked nheww to tell in the conversa again and again, every day, week or month. What
makes one is in telling.py, and what has each come once in engine.py (`Engine.tell`).

All the rules are here, for the page and for whatever else creates or changes one. Anybody of the casa does so to any of
them, with the `revision` they were looking at.

**When it comes.** On its day and hour of the casa's clock, and while that day lasts: a nheww that was off at the hour, or had
no credits, tells it when it is back, and not on the next day. In a month without its day it comes on the last one.
What is written with each that comes (`done_until`) has it come once. That moves too when somebody changes when it
comes, or has it go on after a pause: the times before that are over.

**What it is about,** unless its text says so: the day before, the week that ended on the last Saturday, the month before.
"""

from __future__ import annotations

import sqlite3
from calendar import monthrange
from collections.abc import Iterable
from dataclasses import dataclass, replace
from datetime import UTC, date, datetime, time, timedelta, tzinfo
from typing import Any, Literal

from .models import Opens
from .money import Period
from .store import Store
from .text import normalize, quoted

MOST = 10  # that come, all of the casa. The paused ones do not count
MAX_NAME = 40
MAX_TEXT = 1000
MOST_TRIES = 4  # at one of its times

Every = Literal["day", "week", "month"]
SUNDAY = 0
# The day and the hour that each has when nobody says another.
SUGGESTED: dict[Every, tuple[int | None, str]] = {
    "day": (None, "08:00"),
    "week": (SUNDAY, "08:00"),
    "month": (1, "08:00"),
}


class Gone(LookupError):
    """There is no such relatório, or not any more."""


class Changed(Exception):
    """Somebody changed it since the person looked. Nothing was done."""


class NameTaken(ValueError):
    """Another one is called that."""


class NoName(ValueError):
    pass


class NoText(ValueError):
    pass


class NoSuchDay(ValueError):
    """Not a day of the week, or of a month."""


class TooMany(ValueError):
    """As many as there may be come already (MOST)."""


@dataclass(frozen=True)
class When:
    """`day`: of the week from 0, a Sunday, or of the month; None when it comes every day."""

    every: Every
    day: int | None
    hour: str  # "08:00"

    @classmethod
    def of(cls, every: Every, day: int | None = None, hour: str | None = None) -> When:
        """What is not said is as suggested. Raises NoSuchDay."""
        usual_day, usual_hour = SUGGESTED[every]
        day = usual_day if day is None or every == "day" else day
        last = {"day": 0, "week": 6, "month": 31}[every]
        if day is not None and not (every == "month") <= day <= last:
            raise NoSuchDay
        return cls(every, day, hour or usual_hour)

    def on(self, day: date, tz: tzinfo) -> datetime | None:
        """The moment it comes on a day. None: not on that one."""
        if self.every == "week" and day.isoweekday() % 7 != self.day:
            return None
        if self.every == "month" and day.day != min(
            self.day or 1, monthrange(day.year, day.month)[1]
        ):
            return None
        return datetime.combine(day, time.fromisoformat(self.hour), tz).astimezone(UTC)

    def next(self, after: datetime, tz: tzinfo) -> datetime:
        day = after.astimezone(tz).date()
        while (at := self.on(day, tz)) is None or at <= after:
            day += timedelta(days=1)
        return at


_WEEKDAYS = (
    "todo domingo",
    "toda segunda-feira",
    "toda terça-feira",
    "toda quarta-feira",
    "toda quinta-feira",
    "toda sexta-feira",
    "todo sábado",
)


def when_said(when: When) -> str:
    """ "todo domingo às 8:00". The app has the same (whenSaid in web/src/relatorios.tsx)."""
    said = "todo dia"
    if when.every == "week":
        said = _WEEKDAYS[when.day or 0]
    elif when.every == "month":
        said = f"todo dia {'1º' if when.day == 1 else when.day}"
    hour, minute = when.hour.split(":")
    return f"{said} {'à' if int(hour) == 1 else 'às'} {int(hour)}:{minute}"


def period(every: Every, day: date) -> Period:
    """What one that comes on this day is about."""
    if every == "week":
        return Period.week(day).earlier
    if every == "month":
        return Period.month(day).earlier
    before = day - timedelta(days=1)
    return Period("dates", before, before)


@dataclass(frozen=True)
class Relatorio:
    id: int
    revision: int
    name: str
    asks: str  # its text
    when: When
    paused: bool
    created_by: str
    changed_by: str
    creator: int
    writer: int  # who wrote its text last
    done_until: datetime
    trying: datetime | None
    tries: int
    again_at: datetime | None


@dataclass(frozen=True)
class Due:
    """One of them, at one of its times."""

    id: int
    at: datetime
    tries: int  # how often it was begun by now


_ALL = (
    "SELECT r.*, c.name AS creator, l.name AS changer FROM relatorios r"
    " JOIN users c ON c.id = r.created_by JOIN users l ON l.id = r.changed_by"
)


def _read(row: sqlite3.Row) -> Relatorio:
    return Relatorio(
        id=row["id"],
        revision=row["revision"],
        name=row["name"],
        asks=row["asks"],
        when=When(row["every"], row["day"], row["hour"]),
        paused=bool(row["paused"]),
        created_by=row["creator"],
        changed_by=row["changer"],
        creator=row["created_by"],
        writer=row["written_by"],
        done_until=row["done_until"],
        trying=row["trying"],
        tries=row["tries"],
        again_at=row["again_at"],
    )


class Relatorios:
    def __init__(self, store: Store) -> None:
        self._store, self._db = store, store.db

    # --- what a person does ----------------------------------------------------------------------

    def all(self) -> list[Relatorio]:
        """The ones that come first, each in the order they were created."""
        return [_read(row) for row in self._db.rows(f"{_ALL} ORDER BY r.paused, r.id")]

    def one(self, number: int) -> Relatorio:
        row = self._db.row(f"{_ALL} WHERE r.id = ?1", number)
        if row is None:
            raise Gone
        return _read(row)

    def named(self, name: str) -> Relatorio | None:
        return next((one for one in self.all() if normalize(one.name) == normalize(name)), None)

    def next(self, one: Relatorio) -> datetime | None:
        """When it comes next. None while it is paused."""
        if one.paused:
            return None
        return one.when.next(max(self._db.clock(), one.done_until), self._db.tz)

    def create(self, name: str, asks: str, when: When, person: int) -> Relatorio:
        """Raises NoName, NoText, NameTaken and TooMany."""
        name, asks = _name(name), _text(asks)
        with self._db.transaction():
            self._free(name)
            self._room()
            number = self._db.value(
                "INSERT INTO relatorios (name, asks, every, day, hour, created_by, written_by,"
                " changed_by, created_at, done_until)"
                " VALUES (?1, ?2, ?3, ?4, ?5, ?6, ?6, ?6, now(), now()) RETURNING id",
                name,
                asks,
                when.every,
                when.day,
                when.hour,
                person,
            )
            self._log("create", number, person)
        self._store.on_relatorios()
        return self.one(number)

    def change(
        self,
        number: int,
        revision: int,
        person: int,
        *,
        name: str | None = None,
        asks: str | None = None,
        when: When | None = None,
        paused: bool | None = None,
    ) -> Relatorio:
        """What is None stays as it is. Raises Gone, Changed, and what `create` does."""
        with self._db.transaction():
            was = self._seen(number, revision)
            now = replace(
                was,
                name=was.name if name is None else _name(name),
                asks=was.asks if asks is None else _text(asks),
                when=when or was.when,
                paused=was.paused if paused is None else paused,
            )
            if now == was:
                return was
            self._free(now.name, but=number)
            if was.paused and not now.paused:
                self._room()
            anew = now.when != was.when or (was.paused and not now.paused)
            self._db.run(
                "UPDATE relatorios SET revision = revision + 1, name = ?2, asks = ?3, every = ?4,"
                " day = ?5, hour = ?6, paused = ?7, changed_by = ?8,"
                " written_by = CASE WHEN asks = ?3 THEN written_by ELSE ?8 END,"
                " done_until = CASE WHEN ?9 THEN now() ELSE done_until END,"
                " trying = NULL, tries = 0, again_at = NULL WHERE id = ?1",
                number,
                now.name,
                now.asks,
                now.when.every,
                now.when.day,
                now.when.hour,
                int(now.paused),
                person,
                int(anew),
            )
            self._log("change", number, person)
        self._store.on_relatorios()
        return self.one(number)

    def remove(self, number: int, revision: int, person: int) -> None:
        """What came of it stays in the conversa. Raises Gone and Changed."""
        with self._db.transaction():
            name = self._seen(number, revision).name
            who = self._db.value("SELECT name FROM users WHERE id = ?1", person)
            self._store.close_removals(
                Opens("relatorio", number), f"{who} removeu o relatório {name}."
            )
            self._db.run(
                "UPDATE relatorios_told SET relatorio_id = NULL, asks = NULL WHERE relatorio_id = ?1",
                number,
            )
            self._db.run("DELETE FROM relatorios WHERE id = ?1", number)
            self._log("remove", number, person)
        self._store.on_relatorios()

    def _seen(self, number: int, revision: int) -> Relatorio:
        one = self.one(number)
        if one.revision != revision:
            raise Changed
        return one

    def _free(self, name: str, but: int | None = None) -> None:
        for one in self.all():
            if one.id != but and normalize(one.name) == normalize(name):
                raise NameTaken

    def _room(self) -> None:
        if self._db.value("SELECT count(*) FROM relatorios WHERE paused = 0") >= MOST:
            raise TooMany

    def _log(self, what: str, number: int, person: int) -> None:
        self._store.log(None, person, f"{what}_relatorio", {"relatorio": number}, True, "")

    # --- what comes by itself --------------------------------------------------------------------

    def due(self) -> list[Due]:
        """The ones to be told now, in the order of their hours."""
        now = self._db.clock()
        found = []
        for one in self.all():
            at = one.when.on(now.astimezone(self._db.tz).date(), self._db.tz)
            if at is None or at > now or not _waits(one, at):
                continue
            tries, again_at = (one.tries, one.again_at) if one.trying == at else (0, None)
            if again_at is None or again_at <= now:
                found.append(Due(one.id, at, tries))
        return sorted(found, key=lambda due: (due.at, due.id))

    def look_at(self) -> datetime | None:
        """When the next one is due, or is tried again. None: there is none."""
        now, moments = self._db.clock(), []
        for one in self.all():
            if (at := self.next(one)) is not None:
                moments.append(at)
                if one.again_at is not None and one.again_at > now:
                    moments.append(one.again_at)
        return min(moments, default=None)

    def still(self, due: Due) -> Relatorio | None:
        """It as it is now. None when it is not to come at that time any more: somebody paused, changed or removed it, or it
        came."""
        try:
            one = self.one(due.id)
        except Gone:
            return None
        at = one.when.on(due.at.astimezone(self._db.tz).date(), self._db.tz)
        return one if at == due.at and _waits(one, at) else None

    def begin(self, due: Due, times: int = 1) -> None:
        """Before anything is done for it, because that may be what ends nheww. -1: it did not end it, nor fail."""
        self._db.run(
            "UPDATE relatorios SET tries = max(0, ?3 + CASE WHEN trying = ?2 THEN tries ELSE 0 END),"
            " trying = ?2, again_at = NULL WHERE id = ?1",
            due.id,
            due.at,
            times,
        )

    def put_off(self, due: Due, until: datetime) -> None:
        self._db.run(
            "UPDATE relatorios SET again_at = ?3 WHERE id = ?1 AND trying = ?2",
            due.id,
            due.at,
            until,
        )

    def done(self, due: Due) -> None:
        """This time of it is over, whatever came of it. In the transaction that writes that."""
        self._db.run(
            "UPDATE relatorios SET done_until = ?2, trying = NULL, tries = 0, again_at = NULL WHERE id = ?1",
            due.id,
            due.at,
        )

    def told(self, one: Relatorio, place: int, about: Period) -> None:
        """It came, as the message at this place. In the same transaction."""
        self._db.run(
            "INSERT INTO relatorios_told (message_id, relatorio_id, asks, period) VALUES (?1, ?2, ?3, ?4)",
            place,
            one.id,
            one.asks,
            about.text,
        )

    def take_told(self) -> list[dict[str, Any]]:
        """The messages that nobody was notified of yet, marked as told."""
        return [
            dict(row)
            for row in self._db.rows(
                "UPDATE relatorios_told SET notified = 1 WHERE notified = 0"
                " RETURNING message_id AS place, (SELECT text FROM messages WHERE id = message_id) AS text,"
                " (SELECT created_at FROM messages WHERE id = message_id) AS at"
            )
        ]

    def behind(self, threads: Iterable[int]) -> list[str]:
        """For the model: what was asked of nheww in the threads that are of a relatório."""
        said = []
        for thread in threads:
            row = self._db.row(
                "SELECT r.name, t.asks, t.period FROM relatorios_told t JOIN relatorios r"
                " ON r.id = t.relatorio_id JOIN messages m ON m.id = t.message_id"
                " WHERE m.thread_id = ?1",
                thread,
            )
            if row:
                said.append(
                    f"What you said under the title {quoted(row['name'])} is a relatório: it comes by"
                    f" itself. It was about the period {row['period']}, and what they had asked you to"
                    f" tell in it is {quoted(row['asks'])}."
                )
        return said


def _waits(one: Relatorio, at: datetime) -> bool:
    return not one.paused and at > one.done_until


def _name(typed: str) -> str:
    name = " ".join(typed.split())
    if not name:
        raise NoName
    return name


def _text(typed: str) -> str:
    text = typed.strip()
    if not text:
        raise NoText
    return text
