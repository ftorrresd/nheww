"""The categorias of a lançamento, and of the terms of a fixo, as the tables have them: an ordered list, in which none
is twice. The order says which drawing the line has, and nothing else.

**The whole amount counts in each** (docs/adr/0001-whole-amount-in-each-categoria.md). So what adds up the ledger does not
join these tables: it asks with `has` whether a lançamento has one, which finds it once however many it has. The spending of
each categoria (Money.figures) is the only sum over the join.

The columns that `names` and `ids` write are read back as lists.
"""

from __future__ import annotations

import re
from collections import Counter
from collections.abc import Collection, Iterable, Mapping, Sequence
from typing import Any

from .db import Database
from .text import normalize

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


# Conditions on a row `x` of one of the two tables: what has it has no other categoria.
_ALONE = "NOT EXISTS (SELECT 1 FROM {table} o WHERE {one} AND o.category_id <> x.category_id)"
ALONE_ENTRY = _ALONE.format(
    table="transaction_categories", one="o.transaction_id = x.transaction_id"
)
ALONE_FIXO = _ALONE.format(
    table="fixo_categories", one="o.fixo_id = x.fixo_id AND o.month = x.month"
)


def leave(db: Database, source: int, target: int | None) -> list[int]:
    """Nothing has `source` any more. A gasto, an estorno or a fixo that is a gasto and has no other gets `target`: whoever
    calls it saw to it that there is one if any needs it (removing.py). -> the lançamentos that got it."""
    moved = []
    if target is not None:
        set_it = "SET category_id = ?2 WHERE category_id = ?1 AND"
        moved = db.rows(
            f"UPDATE transaction_categories AS x {set_it} {ALONE_ENTRY}"
            f" AND EXISTS (SELECT 1 FROM transactions WHERE id = x.transaction_id AND kind IN {IN_CATEGORIES})"
            " RETURNING transaction_id",
            source,
            target,
        )
        db.run(
            f"UPDATE fixo_categories AS x {set_it} {ALONE_FIXO}"
            f" AND EXISTS (SELECT 1 FROM fixos WHERE id = x.fixo_id AND kind IN {IN_CATEGORIES})",
            source,
            target,
        )
    db.run("DELETE FROM transaction_categories WHERE category_id = ?1", source)
    db.run("DELETE FROM fixo_categories WHERE category_id = ?1", source)
    return [row["transaction_id"] for row in moved]


def same(some: Collection[Any], others: Collection[Any]) -> bool:
    """Are they the same categorias? Their order says nothing of what a lançamento is."""
    return set(some) == set(others)


def within(some: Collection[Any], others: Collection[Any]) -> bool:
    """Has one of the two all that the other has? A payment and its fixo may be told apart by one categoria more."""
    return set(some) <= set(others) or set(others) <= set(some)


def after(its: Sequence[Any], seen: Sequence[Any], now: Sequence[Any]) -> list[Any]:
    """The categorias of a parcela, after a person changed those of the whole purchase from `seen` to `now`: what came and
    what went, and nothing else that it has of its own. When nothing would be left, `now`, and also when it is given the same
    ones again, which can only mean that all the parcelas are to have those."""
    came, gone = set(now) - set(seen), set(seen) - set(now)
    if not came and not gone:
        return list(now)
    kept = [one for one in now if one in its or one in came]
    return kept + [one for one in its if one not in now and one not in gone] or list(now)


def said(names: Iterable[str]) -> str | None:
    """In one line: "Restaurantes, Viagem". None: it has none."""
    return ", ".join(names) or None


# --- which ones nheww may choose ---------------------------------------------------------------------
# It chooses one by itself. The others somebody names: in a message, in an answer or in a memória.


def usual(had: Sequence[Sequence[str]]) -> tuple[str, ...]:
    """What a history suggests, of the categorias that its lançamentos had: the one that all of them had.
    Never two, because a second one is said each time; of two that all had, the first in the first list. Empty: it was not always
    the same."""
    if not had:
        return ()
    return tuple([one for one in had[0] if all(one in each for each in had)][:1])


def one_by_one(uses: Iterable[Mapping[str, Any]]) -> list[tuple[str, str | None, int]]:
    """The history of a contraparte (Store.counterparty_habits), as the model is told of it: how many lançamentos of a kind had
    a categoria, each by itself, so that two that went together do not look like one."""
    found: Counter[tuple[str, str | None]] = Counter()
    for use in uses:
        for name in use["categories"] or (None,):
            found[use["kind"], name] += use["entries"]
    return [(kind, name, entries) for (kind, name), entries in found.most_common()]


# Words that a name has in common with any text: "Diversão com a criança".
_SHORTEST = 4


def _singular(word: str) -> str:
    """ "viagens" -> "viagem", "refeicoes" -> "refeicao", "animais" -> "animal"."""
    for end, one in (("oes", "ao"), ("aes", "ao"), ("ais", "al"), ("eis", "el"), ("ns", "m"), ("res", "r"), ("zes", "z")):  # fmt: skip
        if len(word) > _SHORTEST and word.endswith(end):
            return word[: -len(end)] + one
    return word[:-1] if len(word) >= _SHORTEST and word.endswith("s") else word


def _singulars(text: str) -> list[str]:
    return [_singular(one) for one in re.findall(r"[^\W_]+", normalize(text))]


def is_named(name: str, said: str) -> bool:
    """Do these words name the categoria? One word of its name is enough, in the singular or in the plural: "foi na viagem"
    names "Viagens" and "Viagem ao Chile". Whether that is what they meant is for the model to tell."""
    words, there = _singulars(name), set(_singulars(said))
    telling = [one for one in words if len(one) >= _SHORTEST] or words
    return any(one in there for one in telling)
