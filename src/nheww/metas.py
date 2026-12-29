"""Metas: what the casa saves for, and the money put into each one or taken out of it.

**It is no lançamento.** What was put in (`savings`) is neither spent nor received, has no categoria,
and is in no list, cota or fatura. It only lowers what is left of the month it happened in, and what was taken
out raises it. ahead.py, which is the one place that says what is left, asks `net`.

**What a meta has** is the sum of what was put in and taken out, worked out each time. It is never below
zero: every change is made in a transaction that adds it up again, and undone when more would be out than
was ever in (`NotEnough`). That is of all of it together, whatever the days: a withdrawal told late is not
compared with what there was on its day.

**Removing one** takes out what is in it, today, so the money is free again in the month that runs, and
the months before keep what was saved in them. After that nothing of it changes.

**A mistake** is corrected, or excluded and brought back, as a lançamento is, for as many days. Removing
a meta and excluding what was put in it are in exclusion.py, which nothing that the model can reach
imports.

The functions only read. `Metas` is what is done to them, always with the line of the conversa that
shows it, in one transaction: so nothing is saved that people do not see.
"""

from __future__ import annotations

import html
from collections.abc import Collection, Sequence
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta
from typing import TYPE_CHECKING, Any, Literal

from .db import Database, parse_utc
from .text import day_in_words, fmt_cents, normalize

if TYPE_CHECKING:
    from .store import Store

MAX_NAME = 60

Done = Literal["registrado", "atualizado", "excluído", "restaurado"]


class Gone(LookupError):
    """There is no such meta, or not any more; or no such saving."""


class Changed(Exception):
    """Somebody changed it since the person looked. Nothing was done."""


class NameTaken(ValueError):
    """Another meta is called that."""


class NotYet(ValueError):
    """Money is put in when it is, and not on a day to come."""


class NotEnough(ValueError):
    """More would be out of the meta than was put in. `there`: the most that can be taken out."""

    def __init__(self, there: int) -> None:
        super().__init__(there)
        self.there = there


class AlreadyOut(ValueError):
    """What was put in is to be less, or not to be there, and some of it was taken out since. `least`: what it
    can be made; None when it was to leave the meta."""

    def __init__(self, least: int | None = None) -> None:
        super().__init__(least)
        self.least = least


class Alike(Exception):
    """It looks like one that was told already: the person says."""

    def __init__(self, savings: Sequence[Saving]) -> None:
        super().__init__("there is one like it")
        self.savings = savings


class Closed(Exception):
    """Its meta was removed."""

    def __init__(self, name: str) -> None:
        super().__init__(name)
        self.name = name


class Excluded(Exception):
    """It has to be brought back before it is corrected."""


@dataclass(frozen=True)
class Plan:
    """What a meta with a date still asks for each month, in cents."""

    each: int
    this_month: (
        int  # what is missing of it in this month; 0: it is there, and `each` is from the next on
    )


@dataclass(frozen=True)
class Meta:
    id: int
    revision: int
    name: str
    amount: int  # cents
    until: date | None
    saved: int
    this_month: int  # of `saved`, what this month put in, less what it took out
    changed_by: str | None

    @property
    def missing(self) -> int:
        return max(0, self.amount - self.saved)

    def state(self, today: date) -> Literal["going", "reached", "late"]:
        if not self.missing:
            return "reached"
        return "late" if self.until is not None and self.until < today else "going"

    def plan(self, today: date) -> Plan | None:
        """What is missing, divided among the months that begin before the day it is for, this one
        included. What was saved this month does not make the share of this month smaller, only what is
        missing of it. Once that is there, the months that follow divide the rest."""
        if self.until is None or self.state(today) != "going":
            return None
        last = max(today, self.until - timedelta(days=1))
        months = (last.year - today.year) * 12 + last.month - today.month + 1
        if months == 1:
            return Plan(self.missing, self.missing)
        there = max(0, self.this_month)
        share = _divided(self.missing + there, months)
        if there < share:
            return Plan(share, share - there)
        return Plan(_divided(self.missing, months - 1), 0)


def _divided(cents: int, months: int) -> int:
    return -(-cents // months)  # up: otherwise the last month would be short


@dataclass(frozen=True)
class Saving:
    """Money put into a meta or taken out of it."""

    id: int
    meta: int
    name: str  # the meta's
    removed: bool  # is the meta gone?
    signed: int  # cents, below zero when it was taken out
    day: date
    hour: str | None  # "12:30"; None: not known
    person_id: int
    person: str
    created_by: int
    closing: bool
    by_hand: bool  # in the app, and not told to nheww
    excluded_at: datetime | None
    recorded_at: datetime
    revision: int  # the number of its latest change
    edited: bool
    place: int | None

    @property
    def cents(self) -> int:
        return abs(self.signed)

    @property
    def what(self) -> Literal["in", "out"]:
        return "in" if self.signed > 0 else "out"


_METAS = """
SELECT m.id, m.revision, m.name, m.amount_cents AS amount, m.until, u.name AS changed_by,
       COALESCE((SELECT sum(amount_cents) FROM savings
                 WHERE meta_id = m.id AND excluded_at IS NULL), 0) AS saved,
       COALESCE((SELECT sum(amount_cents) FROM savings WHERE meta_id = m.id AND excluded_at IS NULL
                 AND occurred_on BETWEEN ?1 AND ?2), 0) AS this_month
FROM metas m LEFT JOIN users u ON u.id = m.changed_by
WHERE m.removed_at IS NULL"""

_SAVINGS = """
SELECT s.id, s.meta_id, m.name, m.removed_at IS NOT NULL AS removed, s.amount_cents, s.occurred_on,
       s.occurred_at, s.user_id, u.name AS person, s.created_by, s.closing, s.told_in, s.excluded_at, s.recorded_at,
       s.message_id, (SELECT max(id) FROM saving_changes WHERE saving_id = s.id) AS revision,
       EXISTS (SELECT 1 FROM saving_changes WHERE saving_id = s.id AND done = 'atualizado') AS edited
FROM savings s JOIN metas m ON m.id = s.meta_id JOIN users u ON u.id = s.user_id"""


def metas(db: Database, today: date | None = None) -> list[Meta]:
    """In the order they were made."""
    today = today or db.today()
    return [
        Meta(**dict(row))
        for row in db.rows(f"{_METAS} ORDER BY m.id", today.replace(day=1), db.month_end(today))
    ]


def named(db: Database, name: str) -> Meta | None:
    """The meta people mean: the one of that name, or the only one with these words in its name."""
    wanted, found = normalize(name), metas(db)
    if exact := [one for one in found if normalize(one.name) == wanted]:
        return exact[0]
    near = [one for one in found if wanted and f" {wanted} " in f" {normalize(one.name)} "]
    return near[0] if len(near) == 1 else None


def _savings(db: Database, which: str, *args: Any) -> list[Saving]:
    return [
        Saving(
            id=row["id"],
            meta=row["meta_id"],
            name=row["name"],
            removed=bool(row["removed"]),
            signed=row["amount_cents"],
            day=row["occurred_on"],
            hour=row["occurred_at"][11:16] if row["occurred_at"] else None,
            person_id=row["user_id"],
            person=row["person"],
            created_by=row["created_by"],
            closing=bool(row["closing"]),
            by_hand=row["told_in"] is None,
            excluded_at=row["excluded_at"],
            recorded_at=row["recorded_at"],
            revision=row["revision"],
            edited=bool(row["edited"]),
            place=row["message_id"],
        )
        for row in db.rows(f"{_SAVINGS} WHERE {which}", *args)
    ]


def saving(db: Database, number: int) -> Saving:
    """Raises Gone."""
    if found := _savings(db, "s.id = ?1", number):
        return found[0]
    raise Gone


def shown_at(db: Database, place: int) -> Saving | None:
    """The one an item of the conversa shows."""
    return next(iter(_savings(db, "s.message_id = ?1", place)), None)


_LATEST = "ORDER BY s.occurred_on DESC, s.id DESC"


def of_meta(db: Database, meta: int) -> list[Saving]:
    """All that counts in it, the latest first."""
    return _savings(db, f"s.meta_id = ?1 AND s.excluded_at IS NULL {_LATEST}", meta)


def excluded(db: Database) -> list[Saving]:
    return _savings(db, "s.excluded_at IS NOT NULL ORDER BY s.id")


def reached_by(db: Database, one: Saving) -> bool:
    """Was it this one that filled its meta? That is said right after it in the conversa."""
    return bool(
        db.value(
            "SELECT 1 FROM metas WHERE id = ?1 AND announced_in > ?2 AND NOT EXISTS (SELECT 1 FROM"
            " savings WHERE meta_id = ?1 AND message_id > ?2 AND message_id < announced_in)",
            one.meta,
            one.place,
        )
    )


def latest(db: Database, count: int) -> list[Saving]:
    """The ones told last, in metas that are there."""
    return _savings(
        db,
        "s.excluded_at IS NULL AND m.removed_at IS NULL ORDER BY s.id DESC LIMIT ?1",
        count,
    )


def told_in(db: Database, message: int | None) -> list[Saving]:
    """What nheww recorded from a message."""
    return _savings(db, "s.told_in = ?1 AND s.excluded_at IS NULL ORDER BY s.id", message)


def between(db: Database, first: date, last: date, person: int | None = None) -> list[Saving]:
    """What happened in these days, both included, the latest first: of everybody, or of one person."""
    return _savings(
        db,
        "s.excluded_at IS NULL AND s.occurred_on BETWEEN ?1 AND ?2"
        f" AND (?3 IS NULL OR s.user_id = ?3) {_LATEST}",
        first,
        last,
        person,
    )


def net(db: Database, first: date, last: date, person: int | None = None) -> int:
    """What went into the metas in these days, less what came out of them: what is not left."""
    return db.value(
        "SELECT COALESCE(sum(amount_cents), 0) FROM savings WHERE excluded_at IS NULL"
        " AND occurred_on BETWEEN ?1 AND ?2 AND (?3 IS NULL OR user_id = ?3)",
        first,
        last,
        person,
    )


def begun(db: Database, thread_id: int) -> datetime | None:
    """When what is talked about in a thread was first told: money that somebody asked "for which one?"
    about was put in then, and not when the answer came."""
    moment = db.value(
        "SELECT written(i.payload, m.created_at) FROM messages m LEFT JOIN inbox i ON i.message_id = m.id"
        " WHERE m.thread_id = ?1 AND m.direction = 'in' ORDER BY m.id LIMIT 1",
        thread_id,
    )
    return parse_utc(moment) if moment else None


def equal(
    db: Database, cents: int, day: date, *, meta: int | None = None, signed: bool = True
) -> list[Saving]:
    """The ones of that amount, a day around that day: in one meta, or in any. Not `signed`: whichever
    way the money went."""
    near = timedelta(days=1)
    return _savings(
        db,
        "s.excluded_at IS NULL AND NOT s.closing AND (s.amount_cents = ?1 OR (?2 AND s.amount_cents = -?1))"
        " AND s.occurred_on BETWEEN ?3 AND ?4 AND (?5 IS NULL OR s.meta_id = ?5) ORDER BY s.id DESC LIMIT 5",
        cents,
        not signed,
        day - near,
        day + near,
        meta,
    )


def history(db: Database, number: int) -> list[dict[str, Any]]:
    """Everything done to one, oldest first, as Store.history has it of a lançamento."""
    return [
        dict(row) | {"by_nheww": bool(row["by_nheww"])}
        for row in db.rows(
            "SELECT h.id, h.done, u.name AS person, h.thread_id IS NOT NULL AS by_nheww, h.fields,"
            " h.at FROM saving_changes h LEFT JOIN users u ON u.id = h.user_id"
            " WHERE h.saving_id = ?1 ORDER BY h.id",
            number,
        )
    ]


# --- in words -------------------------------------------------------------------------------------


def meta_said(name: str, cents: int, until: date | None) -> str:
    """ "Viagem, R$ 5.000,00 até 31/07/2027"."""
    return f"{name}, R$ {fmt_cents(cents)}" + (f" até {until:%d/%m/%Y}" if until else "")


def sentence(one: Saving) -> str:
    """What its line in the conversa says, in plain text."""
    amount = f"R$ {fmt_cents(one.cents)}"
    if one.closing:
        return f"{one.person} removeu a meta {one.name}, e {amount} voltaram a ficar livres."
    said = (
        f"{one.person} guardou {amount} na meta {one.name}, em {one.day:%d/%m/%Y}."
        if one.what == "in"
        else f"{one.person} tirou {amount} da meta {one.name}, em {one.day:%d/%m/%Y}."
    )
    return f"{said} (excluído)" if one.excluded_at else said


def moved_said(one: Saving) -> str:
    """Under its amount, where the meta is named above."""
    if one.closing:
        return "Meta removida"
    return "Guardado na meta" if one.what == "in" else "Tirado da meta"


def told_as(one: Saving, done: Done, by: str, on: date, reached: bool = False) -> str:
    """What a notification says that `by` did, on that day."""
    amount = f"R$ {fmt_cents(one.cents)}"
    if one.closing:
        return f"Removeu a meta {one.name}. Os {amount} dela voltam a ficar livres"
    if done != "registrado":
        did = {"atualizado": "Atualizou", "excluído": "Excluiu", "restaurado": "Restaurou"}[done]
        moved = "guardado na" if one.what == "in" else "tirado da"
        return f"{did} o que foi {moved} meta {one.name}: {amount}"
    verb, meta = ("guardou", "na") if one.what == "in" else ("tirou", "da")
    who = verb.capitalize() if one.person == by else f"Anotou que {one.person} {verb}"
    said = f"{who} {amount} {meta} meta {one.name}"
    if one.day != on:
        said += f", em {day_in_words(one.day, on)}"
    return f"{said}, que foi alcançada" if reached else said


# --- what is done to them ----------------------------------------------------------------------------


class Metas:
    def __init__(self, store: Store) -> None:
        self._store, self._db = store, store.db

    def all(self, today: date | None = None) -> list[Meta]:
        return metas(self._db, today)

    def one(self, number: int) -> Meta:
        """Raises Gone."""
        for one in self.all():
            if one.id == number:
                return one
        raise Gone

    def create(self, name: str, amount: int, until: date | None, by: int) -> Meta:
        name = " ".join(name.split())
        with self._db.transaction():
            self._free(name)
            number = self._db.value(
                "INSERT INTO metas (name, slug, amount_cents, until, changed_by)"
                " VALUES (?1, ?2, ?3, ?4, ?5) RETURNING id",
                name,
                normalize(name),
                amount,
                until,
                by,
            )
        return self.one(number)

    def change(self, number: int, revision: int | None, by: int, **fields: Any) -> Meta:
        """`fields`: which of `name`, `amount` and `until` are to be another. `revision`: the one the
        person saw."""
        with self._db.transaction():
            now = self.current(number, revision)
            name = " ".join(fields.get("name", now.name).split())
            amount, until = fields.get("amount", now.amount), fields.get("until", now.until)
            self._free(name, but=number)
            self._db.run(
                "UPDATE metas SET name = ?2, slug = ?3, amount_cents = ?4, until = ?5, changed_by = ?6,"
                " revision = revision + 1 WHERE id = ?1",
                number,
                name,
                normalize(name),
                amount,
                until,
                by,
            )
            if amount > now.saved:  # it is another meta, to be reached by itself
                self._db.run("UPDATE metas SET announced_in = NULL WHERE id = ?1", number)
            if name != now.name:
                for row in self._db.rows("SELECT id FROM savings WHERE meta_id = ?1", number):
                    self.reword(row["id"])
            self.weigh(number)
        return self.one(number)

    def put(
        self,
        meta: int,
        cents: int,
        day: date,
        hour: time | None,
        *,
        person: int,
        by: int,
        thread_id: int | None = None,
        told_in: int | None = None,
        key: str | None = None,
        seen: Collection[int] | None = (),
    ) -> tuple[Saving, bool]:
        """Put money in, or take it out (`cents` below zero). -> it, and False if this form had been sent
        before. `seen`: the ones like it that are known to be others; None: whatever there is."""
        with self._db.transaction():
            if key is not None and (
                before := _savings(self._db, "s.created_by = ?1 AND s.form_key = ?2", by, key)
            ):
                return before[0], False
            there = self.one(meta)
            self._refuse_to_come(day, hour)
            if there.saved + cents < 0:
                raise NotEnough(there.saved)
            alike = equal(self._db, cents, day, meta=meta) if seen is not None else []
            if alike := [one for one in alike if one.id not in (seen or ())]:
                raise Alike(alike)
            number = self.insert(
                meta, cents, day, hour, person, by, thread_id=thread_id, told_in=told_in, form_key=key
            )  # fmt: skip
            self.weigh(meta)
        return saving(self._db, number), True

    def correct(
        self,
        number: int,
        revision: int | None,
        by: int,
        *,
        thread_id: int | None = None,
        **fields: Any,
    ) -> Saving:
        """`fields`: which of `meta`, `cents` (whichever way it went), `day` and `hour` are to be
        another. One that was given another day and no hour has none."""
        with self._db.transaction():
            now = self.open_one(number, revision)
            if now.excluded_at is not None:
                raise Excluded
            meta, day = fields.get("meta", now.meta), fields.get("day", now.day)
            cents = fields.get("cents", now.cents) * (1 if now.signed > 0 else -1)
            hour = time.fromisoformat(now.hour) if now.hour and day == now.day else None
            hour = fields.get("hour", hour)
            said = f"{hour:%H:%M}" if hour else None
            self._refuse_to_come(day, hour)
            told = [
                {"field": name, "before": before, "after": after}
                for name, before, after in (
                    ("meta", now.name, self.one(meta).name),
                    ("amount", now.cents, abs(cents)),
                    ("date", str(now.day), str(day)),
                    ("time", now.hour, said),
                )
                if before != after
            ]
            if not told:
                return now
            had = {one: self.saved_in(one) for one in {now.meta, meta}}
            self._db.run(
                "UPDATE savings SET meta_id = ?2, amount_cents = ?3, occurred_on = ?4,"
                " occurred_at = CASE WHEN ?5 = 'the same' THEN occurred_at ELSE ?5 END WHERE id = ?1",
                number,
                meta,
                cents,
                day,
                "the same" if (day, said) == (now.day, now.hour) else _moment(day, hour),
            )
            for one in had:
                if (left := self.saved_in(one)) >= 0:
                    continue
                if now.signed > 0:
                    raise AlreadyOut(cents - left if meta == now.meta else None)
                raise NotEnough(had[one] + (now.cents if one == now.meta else 0))
            self.keep(number, "atualizado", by, thread_id, told)
            self.reword(number)
            for one, before in had.items():
                self.weigh(one, before, "corrigido")
        return saving(self._db, number)

    def restore(self, number: int, by: int) -> Saving:
        with self._db.transaction():
            now = self.open_one(number, None)
            if now.excluded_at is None:
                return now
            if (there := self.saved_in(now.meta)) + now.signed < 0:
                raise NotEnough(there)
            self._db.run("UPDATE savings SET excluded_at = NULL WHERE id = ?1", number)
            self.keep(number, "restaurado", by)
            self.reword(number)
            self.weigh(now.meta)
        return saving(self._db, number)

    # --- the parts of it, for exclusion.py too, always in a transaction ----------------------------

    def current(self, number: int, revision: int | None) -> Meta:
        now = self.one(number)
        if revision not in (None, now.revision):
            raise Changed
        return now

    def open_one(self, number: int, revision: int | None) -> Saving:
        """One that can be changed."""
        now = saving(self._db, number)
        if now.removed:
            raise Closed(now.name)
        if revision not in (None, now.revision):
            raise Changed
        return now

    def _free(self, name: str, but: int | None = None) -> None:
        for one in self.all():
            if one.id != but and normalize(one.name) == normalize(name):
                raise NameTaken

    def _refuse_to_come(self, day: date, hour: time | None) -> None:
        now = self._db.clock().astimezone(self._db.tz)
        if day > now.date():
            raise NotYet("day")
        if day == now.date() and hour is not None and f"{hour:%H:%M}" > f"{now:%H:%M}":
            raise NotYet("hour")

    def saved_in(self, meta: int) -> int:
        return self._db.value(
            "SELECT COALESCE(sum(amount_cents), 0) FROM savings"
            " WHERE meta_id = ?1 AND excluded_at IS NULL",
            meta,
        )

    def insert(
        self,
        meta: int,
        cents: int,
        day: date,
        hour: time | None,
        person: int,
        by: int,
        *,
        closing: int = 0,
        thread_id: int | None = None,
        told_in: int | None = None,
        form_key: str | None = None,
    ) -> int:
        """With its line in the conversa, and its first change."""
        number = self._db.value(
            "INSERT INTO savings (meta_id, amount_cents, occurred_on, occurred_at, recorded_at, user_id,"
            " created_by, closing, told_in, form_key) VALUES (?1, ?2, ?3, ?4, now(), ?5, ?6, ?7, ?8, ?9)"
            " RETURNING id",
            meta,
            cents,
            day,
            _moment(day, hour),
            person,
            by,
            closing,
            told_in,
            form_key,
        )
        said = html.escape(sentence_of(self._db, number), quote=False)
        # A notice: the model does not read it as something it said.
        place = self._store.add_line(said, kind="notice", user_id=by, thread_id=thread_id)
        self._db.run("UPDATE savings SET message_id = ?2 WHERE id = ?1", number, place)
        self.keep(number, "registrado", by, thread_id)
        return number

    def keep(
        self,
        number: int,
        done: Done,
        by: int,
        thread_id: int | None = None,
        fields: Sequence[dict[str, Any]] = (),
    ) -> None:
        self._db.run(
            "INSERT INTO saving_changes (saving_id, done, user_id, thread_id, fields, at)"
            " VALUES (?1, ?2, ?3, ?4, ?5, now())",
            number,
            done,
            by,
            thread_id,
            list(fields),
        )

    def reword(self, number: int) -> None:
        place = self._db.value("SELECT message_id FROM savings WHERE id = ?1", number)
        said = html.escape(sentence_of(self._db, number), quote=False)
        self._store.say_instead(place, said)

    def weigh(self, meta: int, before: int | None = None, why: str = "") -> None:
        """Say that the amount was reached, once. `before`: what there was until a mistake was put
        right (`why`); if it was enough only because of the mistake, that is taken back."""
        row = self._db.row("SELECT name, amount_cents, announced_in FROM metas WHERE id = ?1", meta)
        assert row is not None  # noqa: S101 - whoever calls has just changed it
        name, amount = html.escape(row["name"], quote=False), row["amount_cents"]
        enough = self.saved_in(meta) >= amount
        if enough and row["announced_in"] is None:
            place = self._store.add_line(
                f"✅ Vocês alcançaram a meta {name}, de R$ {fmt_cents(amount)}."
            )
            self._db.run("UPDATE metas SET announced_in = ?2 WHERE id = ?1", meta, place)
        elif (
            not enough
            and before is not None
            and before >= amount
            and row["announced_in"] is not None
        ):
            self._store.say_instead(
                row["announced_in"], f"Ainda falta dinheiro para a meta {name}: um valor foi {why}."
            )
            self._db.run("UPDATE metas SET announced_in = NULL WHERE id = ?1", meta)


def sentence_of(db: Database, number: int) -> str:
    return sentence(saving(db, number))


def _moment(day: date, hour: time | None) -> str | None:
    return f"{day} {hour:%H:%M:%S}" if hour is not None else None
