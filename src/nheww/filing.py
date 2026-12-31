"""The categorias of a lançamento, and of the terms of a fixo, as the tables have them: an ordered list, in which none
is twice. The order says which drawing the line has, and nothing else.

**The whole amount counts in each** (docs/adr/0001-whole-amount-in-each-categoria.md). So what adds up the ledger does not
join these tables: it asks with `has` whether a lançamento has one, which finds it once however many it has. The spending of
each categoria (Money.figures) is the only sum over the join.

The columns that `names` and `ids` write are read back as lists.
"""

from __future__ import annotations

from collections.abc import Collection, Iterable
from typing import Any

from .db import Database

# The kinds that add to the spending of a categoria, or lower it: they always have one at least.
IN_CATEGORIES = ("expense", "refund")

_ENTRY = "transaction_categories x{join} WHERE x.transaction_id = {of}.id"
_TERMS = "fixo_categories x{join} WHERE x.fixo_id = {of}.fixo_id AND x.month = {of}.month"
_NAMED = " JOIN categories k ON k.id = x.category_id"


def _column(what: str, which: str) -> str:
    listed = f"SELECT {what} AS one FROM {which} ORDER BY x.place"
    return f"(SELECT json_group_array(one) FROM ({listed}))"


def names(of: str = "t") -> str:
    """The column `categories` of a SELECT: the names of those of the lançamento `of`."""
    return f'{_column("k.name", _ENTRY.format(join=_NAMED, of=of))} AS "categories [JSON]"'


def ids(of: str = "t") -> str:
    """The column `category_ids`: their numbers."""
    return f'{_column("x.category_id", _ENTRY.format(join="", of=of))} AS "category_ids [JSON]"'


def listed(of: str = "t") -> str:
    """Their numbers in one text, in their order ("3,7"): the fastest to group many lançamentos by. None: it has none."""
    return f"(SELECT group_concat(category_id) FROM transaction_categories WHERE transaction_id = {of}.id)"


def key(of: str = "t") -> str:
    """The same for two lançamentos with the same categorias, in whichever order: to group by."""
    return (
        "(SELECT group_concat(category_id) FROM (SELECT category_id FROM transaction_categories"
        f" WHERE transaction_id = {of}.id ORDER BY category_id))"
    )


def of_terms(of: str = "t") -> str:
    """Both columns, of a row of fixo_terms."""
    named = _column("k.name", _TERMS.format(join=_NAMED, of=of))
    numbers = _column("x.category_id", _TERMS.format(join="", of=of))
    return f'{named} AS "categories [JSON]", {numbers} AS "category_ids [JSON]"'


def has(which: str, entry: str = "t.id") -> str:
    """A condition: the lançamento has a categoria of which this is true ("category_id = ?1")."""
    return f"{entry} IN (SELECT transaction_id FROM transaction_categories WHERE {which})"


def has_any(which: str, entry: str = "t.id") -> str:
    """The same condition, looked up at each lançamento: for some days, and not for all that a categoria ever had."""
    return (
        f"EXISTS (SELECT 1 FROM transaction_categories WHERE transaction_id = {entry} AND {which})"
    )


def has_none(entry: str = "t.id") -> str:
    return f"NOT EXISTS (SELECT 1 FROM transaction_categories WHERE transaction_id = {entry})"


def of_entry(db: Database, entry: int) -> list[int]:
    return [
        row["category_id"]
        for row in db.rows(
            "SELECT category_id FROM transaction_categories WHERE transaction_id = ?1 ORDER BY place",
            entry,
        )
    ]


def file(db: Database, entry: int, categories: Iterable[int]) -> None:
    """These, in this order, are the ones of a lançamento from now on. Whoever calls it saw to it that an expense has one."""
    db.run("DELETE FROM transaction_categories WHERE transaction_id = ?1", entry)
    for place, category in enumerate(dict.fromkeys(categories), start=1):
        db.run(
            "INSERT INTO transaction_categories (transaction_id, place, category_id) VALUES (?1, ?2, ?3)",
            entry,
            place,
            category,
        )


def file_terms(db: Database, fixo: int, month: str, categories: Iterable[int]) -> None:
    """The same, of what a fixo is from a month on, which was written just before."""
    for place, category in enumerate(dict.fromkeys(categories), start=1):
        db.run(
            "INSERT INTO fixo_categories (fixo_id, month, place, category_id) VALUES (?1, ?2, ?3, ?4)",
            fixo,
            month,
            place,
            category,
        )


def move(db: Database, source: int, target: int) -> None:
    """All that has `source` has `target` in its place, and what had both has it once, in the first of the two places."""
    for table, one in (
        ("transaction_categories", "o.transaction_id = x.transaction_id"),
        ("fixo_categories", "o.fixo_id = x.fixo_id AND o.month = x.month"),
    ):
        db.run(
            f"DELETE FROM {table} AS x WHERE category_id IN (?1, ?2) AND EXISTS (SELECT 1 FROM {table} o"
            f" WHERE {one} AND o.category_id IN (?1, ?2) AND o.place < x.place)",
            source,
            target,
        )
        db.run(f"UPDATE {table} SET category_id = ?2 WHERE category_id = ?1", source, target)


def same(some: Collection[Any], others: Collection[Any]) -> bool:
    """Are they the same categorias? Their order says nothing of what a lançamento is."""
    return set(some) == set(others)


def said(names: Iterable[str]) -> str | None:
    """In one line: "Restaurantes, Viagem". None: it has none."""
    return ", ".join(names) or None
