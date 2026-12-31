"""What goes with a categoria when it leaves the list: how many lançamentos and fixos only lose it, and how many
need another in its place.

A gasto or an estorno that would have none left needs one. What came in or only changed place may be left without, and
what has another keeps that. This only reads, so what a run of the model reaches may ask it too, to say it beside a
button. What takes one off the list is categories.py.
"""

from __future__ import annotations

from collections import Counter
from collections.abc import Iterable
from dataclasses import dataclass
from typing import Any

from . import filing
from .db import Database
from .text import normalize


@dataclass(frozen=True)
class Held:
    """As Store.categories counts them: `others` are the excluded and the pending, and a purchase in parcelas is one."""

    entries: int = 0
    others: int = 0
    fixos: int = 0

    @property
    def total(self) -> int:
        return self.entries + self.others + self.fixos


@dataclass(frozen=True)
class Leaving:
    lose: Held = Held()
    need: Held = Held()


NOTHING = Leaving()


def draft_left(draft: dict[str, Any], slug: str) -> tuple[list[str], bool]:
    """-> the categorias of a pending entry without this one, and does it need another then?"""
    left = [one for one in draft.get("categories") or () if normalize(one) != slug]
    # One of which nobody knows yet what it is may be a gasto.
    return left, not left and draft.get("kind") not in ("income", "transfer")


def of_each(db: Database) -> dict[int, Leaving]:
    """Of every categoria on the list, by number."""
    # (the categoria, does it need another, what it is) -> how many
    found: Counter[tuple[int, bool, str]] = Counter()
    for row in db.rows(
        "SELECT category_id, needs, sum(counts) AS entries, sum(NOT counts) AS others FROM ("
        " SELECT x.category_id, max(t.status = 'confirmed') AS counts,"
        f" max(t.kind IN {filing.IN_CATEGORIES} AND {filing.ALONE_ENTRY}) AS needs"
        " FROM transaction_categories x JOIN transactions t ON t.id = x.transaction_id"
        " GROUP BY x.category_id, COALESCE(-t.purchase_id, t.id)) GROUP BY 1, 2"
    ):
        for what in ("entries", "others"):
            found[row["category_id"], bool(row["needs"]), what] += row[what]
    for category, _, counts in set(_needed_when_undone(db)):
        found[category, True, "entries" if counts else "others"] += 1
    for row in db.rows(
        f"SELECT x.category_id, max(f.kind IN {filing.IN_CATEGORIES} AND {filing.ALONE_FIXO}) AS needs"
        " FROM fixo_categories x JOIN fixos f ON f.id = x.fixo_id GROUP BY x.category_id, x.fixo_id"
    ):
        found[row["category_id"], bool(row["needs"]), "fixos"] += 1
    slugs = {row["id"]: row["slug"] for row in db.rows("SELECT id, slug FROM categories")}
    for row in db.rows("SELECT draft FROM pending_entries WHERE status = 'open'"):
        names = {normalize(one) for one in row["draft"].get("categories") or ()}
        for category, slug in slugs.items():
            if slug in names:
                found[category, draft_left(row["draft"], slug)[1], "others"] += 1

    def held(category: int, needs: bool) -> Held:
        return Held(*(found[category, needs, what] for what in ("entries", "others", "fixos")))

    return {one: Leaving(held(one, False), held(one, True)) for one in slugs}


def _needed_when_undone(db: Database) -> Iterable[tuple[int, int, bool]]:
    """A gasto that a conferência made a transferência interna has no categoria, and is a gasto with the one it had again
    if that conferência is undone. -> that categoria, the lançamento, and does it count?"""
    for row in db.rows(
        "SELECT COALESCE(-t.purchase_id, t.id) AS one, t.status = 'confirmed' AS counts,"
        " j.value ->> '$.before.category_ids[0]' AS category"
        " FROM entry_changes h, json_each(h.touched) j JOIN transactions t ON t.id = j.value ->> 'id'"
        " WHERE h.touched IS NOT NULL AND j.value ->> 'table' = 'transactions'"
        " AND json_array_length(j.value, '$.before.category_ids') = 1"
        f" AND j.value ->> '$.before.kind' IN {filing.IN_CATEGORIES}"
        f" AND t.kind NOT IN {filing.IN_CATEGORIES} AND {filing.has_none()}"
    ):
        yield row["category"], row["one"], bool(row["counts"])
