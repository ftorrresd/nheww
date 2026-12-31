"""Cotas: the most the casa means to spend in a month on one or more categorias. They warn, and never
hold anything up.

**What one has used** is what money.py says was spent in the month on the lançamentos that have any of its
categorias, each once: the Painel, the line at the top of the conversa, the notifications and nheww's answers
all take it from `Cotas.of`. A lançamento with categorias in two cotas counts whole in each, so what they used
is never added up: all of them together (`Month.together`) are asked of the lançamentos too, and have each once.
A cota has no name of its own: it is called by its categorias.

**Months.** A cota is kept as it is from a month on. A change is written for this month, and goes on for
the coming ones; the months before keep the limit and the categorias they had, and a cota that was
removed stays in them. The spending of a past month is still what its lançamentos say.

**When a categoria goes into another** (`follow`, called by categories.py alone, in its transaction), its
lançamentos of every month went too, so the cotas of every month follow. What was in a cota stays in one:

- the other is in no cota: it takes the place, and the cota goes on, also when that was its only one;
- it is in the same cota: there is nothing more to do;
- it is in another cota: the lançamentos count there now, because a categoria is in one cota only. The
  first goes on with what it has left, and ends if that is nothing. No limit changes by itself.

One that goes off the list with nothing in it leaves its cota, which ends if it was the only one.

**Who is told** that one reached 80% or 100% (`cota_alerts`): everyone, once for each cota, month and
threshold. `watch` writes down what was reached, and `crossed` gives what people are to be told of,
marked as told. It looks at this month alone, so a lançamento of a past month tells nobody. What a
person does to the cotas or the categorias themselves (`by_hand`) tells nobody either: they see it.
"""

from __future__ import annotations

import json
from collections import defaultdict
from collections.abc import Collection, Iterator, Sequence
from contextlib import contextmanager
from dataclasses import dataclass, replace
from datetime import date

from .money import Filed, Listed, Money, NoSuchFigure, Period
from .store import Store
from .text import normalize

THRESHOLDS = (80, 100)  # per cent
OUTSIDE = "Fora das cotas"
NO_CATEGORY = "Sem categoria"


class Gone(LookupError):
    """There is no such cota, or not any more."""


class Changed(Exception):
    """Somebody changed it since the person looked. Nothing was done."""


class NoCategories(ValueError):
    """A cota has at least one."""


class NoSuchCategory(ValueError):
    """One of them is not on the list any more."""


class InAnother(ValueError):
    """A categoria that is in another cota."""

    def __init__(self, category: str, cota: str) -> None:
        super().__init__(f"{category} is in the cota {cota}")
        self.category, self.cota = category, cota


def named(names: Sequence[str]) -> str:
    """ "Mercado, Casa e Delivery"."""
    return " e ".join([", ".join(names[:-1]), names[-1]]) if len(names) > 1 else "".join(names)


@dataclass(frozen=True)
class Terms:
    """How a cota is in a month."""

    id: int
    revision: int
    changed_by: str | None
    limit: int  # cents
    categories: tuple[int, ...]
    names: tuple[str, ...]  # of the categorias, in the same order

    @property
    def name(self) -> str:
        return named(self.names)


@dataclass(frozen=True)
class Use:
    """In cents. `spent` can be less than nothing, when more came back in estornos."""

    spent: int
    limit: int

    @property
    def left(self) -> int:
        return self.limit - self.spent

    @property
    def reached(self) -> tuple[int, ...]:
        """The thresholds it is at or past."""
        return tuple(at for at in THRESHOLDS if self.spent * 100 >= self.limit * at)


@dataclass(frozen=True)
class Cota(Use):
    terms: Terms


@dataclass(frozen=True)
class Month:
    """The cotas of a month, all of them together, and what was spent in none of them."""

    cotas: list[Cota]
    together: Use  # each lançamento once, against the sum of their limits
    outside: int
    outside_entries: int
    outside_names: list[str]  # of the categorias


class Cotas:
    def __init__(self, store: Store) -> None:
        self._db = store.db
        self._money = Money(store)

    # --- what they are, and what they have used -------------------------------------------------

    @property
    def _this_month(self) -> str:
        return f"{self._db.today():%Y-%m}"

    def terms(self, month: str | None = None) -> list[Terms]:
        """The cotas of a month ("2026-12"), or of this one, in the order they were made."""
        rows = self._db.rows(
            "SELECT c.id, c.revision, u.name AS changed_by, t.limit_cents,"
            " (SELECT json_group_array(json_array(g.id, g.name)) FROM (SELECT k.id, k.name"
            "   FROM cota_categories x JOIN categories k ON k.id = x.category_id"
            "   WHERE x.cota_id = t.cota_id AND x.month = t.month ORDER BY x.rowid) g) AS categories"
            " FROM cotas c JOIN cota_terms t ON t.cota_id = c.id AND t.month ="
            " (SELECT max(month) FROM cota_terms WHERE cota_id = c.id AND month <= ?1)"
            " LEFT JOIN users u ON u.id = c.changed_by"
            " WHERE t.limit_cents IS NOT NULL ORDER BY c.id",
            month or self._this_month,
        )
        found = []
        for row in rows:
            categories = json.loads(row["categories"])
            found.append(
                Terms(
                    row["id"],
                    row["revision"],
                    row["changed_by"],
                    row["limit_cents"],
                    tuple(number for number, _ in categories),
                    tuple(name for _, name in categories),
                )
            )
        return found

    def of(self, period: Period, today: date | None = None) -> Month | None:
        """None for what is not one month that began: what a coming one has is only committed, and its
        cotas are not shown until it begins. `today`: as of another day than this one."""
        today = today or self._db.today()
        if period.kind != "month" or period.state(today) == "coming":
            return None
        terms = self.terms(period.text)
        if not terms:
            return Month([], Use(0, 0), 0, 0, [])
        filed = self._money.filed(period, today)
        covered = {category for one in terms for category in one.categories}
        rest = [some for some in filed if covered.isdisjoint(some.categories)]
        return Month(
            [Cota(_spent(filed, one.categories), one.limit, one) for one in terms],
            Use(_spent(filed, covered), sum(one.limit for one in terms)),
            sum(some.spending for some in rest),
            sum(some.entries for some in rest),
            self._names(rest),
        )

    def _names(self, filed: Sequence[Filed]) -> list[str]:
        """Of the categorias of these lançamentos, the one with most spending first."""
        spent: dict[int | None, int] = defaultdict(int)
        for some in filed:
            for category in some.categories or (None,):
                spent[category] += some.spending
        names = {row["id"]: row["name"] for row in self._db.rows("SELECT id, name FROM categories")}
        found = [(-cents, names.get(category, NO_CATEGORY)) for category, cents in spent.items()]
        return [name for _, name in sorted(found, key=lambda one: (one[0], normalize(one[1])))]

    def now(self) -> Month:
        month = self.of(Period.month(self._db.today()))
        assert month is not None  # noqa: S101 - it is a month
        return month

    def behind(self, period: Period, key: str, size: int) -> Listed:
        """The lançamentos in a cota, by its number, or in "none". Raises NoSuchFigure."""
        shown = period.kind == "month" and period.state(self._db.today()) != "coming"
        terms = self.terms(period.text) if shown else []
        if key == "none" and terms:
            covered = {category for one in terms for category in one.categories}
            found = self._money.behind(period, "spending", size, without=covered)
            return replace(found, name=OUTSIDE)
        for one in terms:
            if key == str(one.id):
                found = self._money.behind(period, "spending", size, within=one.categories)
                return replace(found, name=one.name)
        raise NoSuchFigure(f"cota:{key}")

    # --- what a person does to them --------------------------------------------------------------

    def add(self, limit: int, categories: Sequence[int], by: int) -> None:
        with self.by_hand():
            self._check(categories)
            number = self._db.value("INSERT INTO cotas (changed_by) VALUES (?1) RETURNING id", by)
            self._write(number, self._this_month, limit, categories)

    def change(
        self,
        number: int,
        revision: int,
        by: int,
        *,
        limit: int | None = None,
        categories: Sequence[int] | None = None,
    ) -> None:
        """From this month on. What is None stays as it is."""
        with self.by_hand():
            now = self._current(number, revision)
            if categories is not None:
                self._check(categories, but=number)
            self._write(number, self._this_month, limit or now.limit, categories or now.categories)
            self._changed(number, by)

    def remove(self, number: int, revision: int, by: int) -> None:
        """The months before this one keep it."""
        with self.by_hand():
            self._current(number, revision)
            self._write(number, self._this_month, None, ())
            self._changed(number, by)
            self._forget_unused(number)

    def _current(self, number: int, revision: int) -> Terms:
        for one in self.terms():
            if one.id == number:
                if one.revision != revision:
                    raise Changed
                return one
        raise Gone

    def _check(self, categories: Sequence[int], but: int | None = None) -> None:
        if not categories:
            raise NoCategories
        names = {row["id"]: row["name"] for row in self._db.rows("SELECT id, name FROM categories")}
        if not names.keys() >= set(categories):
            raise NoSuchCategory
        for one in self.terms():
            for category in categories:
                if one.id != but and category in one.categories:
                    raise InAnother(names[category], one.name)

    def _write(
        self, number: int, month: str, limit: int | None, categories: Collection[int]
    ) -> None:
        self._db.run("DELETE FROM cota_terms WHERE cota_id = ?1 AND month = ?2", number, month)
        self._db.run(
            "INSERT INTO cota_terms (cota_id, month, limit_cents) VALUES (?1, ?2, ?3)",
            number,
            month,
            limit,
        )
        for category in dict.fromkeys(categories):
            self._db.run(
                "INSERT INTO cota_categories (cota_id, month, category_id) VALUES (?1, ?2, ?3)",
                number,
                month,
                category,
            )

    def _changed(self, number: int, by: int) -> None:
        self._db.run(
            "UPDATE cotas SET revision = revision + 1, changed_by = ?2 WHERE id = ?1", number, by
        )

    def _forget_unused(self, number: int) -> None:
        """One that was in no month."""
        self._db.run(
            "DELETE FROM cotas WHERE id = ?1 AND NOT EXISTS (SELECT 1 FROM cota_terms"
            " WHERE cota_id = ?1 AND limit_cents IS NOT NULL)",
            number,
        )

    # --- when a categoria goes -------------------------------------------------------------------

    def follow(self, source: int, target: int | None, by: int) -> None:
        """`source` is leaving the list. Its lançamentos, if it has any, are of `target` now."""
        months = [
            row["month"]
            for row in self._db.rows("SELECT DISTINCT month FROM cota_terms ORDER BY month")
        ]
        were = {month: self.terms(month) for month in months}
        for number in sorted(
            {one.id for terms in were.values() for one in terms if source in one.categories}
        ):
            self._db.run("DELETE FROM cota_terms WHERE cota_id = ?1", number)
            last: tuple[int | None, tuple[int, ...]] = (None, ())
            # In each month apart: the two may have been in one cota in March, and in two since June.
            for month in months:
                now: tuple[int | None, tuple[int, ...]] = (None, ())
                for one in were[month]:
                    if one.id == number and (
                        left := _without(one.categories, source, target, were[month])
                    ):
                        now = (one.limit, left)
                if now != last:
                    self._write(number, month, *now)
                    last = now
            self._changed(number, by)
            self._forget_unused(number)

    # --- who is told -----------------------------------------------------------------------------

    @contextmanager
    def by_hand(self) -> Iterator[None]:
        """What a person does to the cotas, or to the categorias in them: a threshold it puts one
        past is told to nobody. What was spent until then is told as ever."""
        with self._db.transaction():
            self.watch(tell=True)
            yield
            self.watch(tell=False)

    def watch(self, *, tell: bool) -> None:
        """Write down which thresholds the cotas of this month reached, and forget the ones they are
        below again, unless people were told."""
        month = self._this_month
        known = {
            (row["cota_id"], row["threshold"]): row["state"]
            for row in self._db.rows(
                "SELECT cota_id, threshold, state FROM cota_alerts WHERE month = ?1", month
            )
        }
        reached = {(one.terms.id, at) for one in self.now().cotas for at in one.reached}
        for number, at in known.keys() - reached:
            if known[number, at] != "told":
                self._db.run(
                    "DELETE FROM cota_alerts WHERE cota_id = ?1 AND month = ?2 AND threshold = ?3",
                    number,
                    month,
                    at,
                )
        for number, at in reached - known.keys():
            self._db.run(
                "INSERT INTO cota_alerts (cota_id, month, threshold, state) VALUES (?1, ?2, ?3, ?4)",
                number,
                month,
                at,
                "due" if tell else "seen",
            )

    def crossed(self) -> list[tuple[Cota, int]]:
        """What people are to be told of, marked as told: each cota once, with the highest threshold it
        reached. To be called in a transaction, and told after it."""
        self.watch(tell=True)
        month, found = self._this_month, []
        due = {
            row["cota_id"]: row["highest"]
            for row in self._db.rows(
                "SELECT cota_id, max(threshold) AS highest FROM cota_alerts"
                " WHERE month = ?1 AND state = 'due' GROUP BY cota_id",
                month,
            )
        }
        if not due:
            return []
        for one in self.now().cotas:
            if at := due.get(one.terms.id):
                self._db.run(
                    "UPDATE cota_alerts SET state = 'told'"
                    " WHERE cota_id = ?1 AND month = ?2 AND threshold <= ?3",
                    one.terms.id,
                    month,
                    at,
                )
                found.append((one, at))
        return found


def _spent(filed: Sequence[Filed], categories: Collection[int]) -> int:
    """On the lançamentos that have any of these, each once."""
    return sum(some.spending for some in filed if not some.categories.isdisjoint(categories))


def _without(
    categories: tuple[int, ...], source: int, target: int | None, month: Sequence[Terms]
) -> tuple[int, ...]:
    """The categorias of a cota of that month when `source` has gone into `target`."""
    if source not in categories:
        return categories
    if target is not None and not any(target in one.categories for one in month):
        return tuple(target if one == source else one for one in categories)
    return tuple(one for one in categories if one != source)
