"""Merging two categorias, and taking one off the list, which only a person does.

Neither has an undo: afterwards nothing says which lançamentos came from where. So it is as excluding
(exclusion.py): both functions ask for the device a person is logged in with, the HTTP interface
(web/categories.py) is the only one that calls them, and nothing a run of the model can reach imports
this module: a test looks. What nheww can do is to put the button in the conversa (tools.OfferRemoval). All the rules are
here, so whatever asks a person, a page or a button, ends in the same two functions; what there is to tell
them before is in removing.py and Store.categories, which anything may read.

`merge`: all that has the one has the other in its place, and what had both has it once.

`remove`: what has another categoria only loses this one. A gasto or an estorno that would have none left gets the one that the
person chose, and nobody chooses when there is none of those (removing.py says which).

Whatever else points at a categoria follows, in the same transaction: the cotas (cotas.Cotas.follow says how), the
fixos of every month, what waits and its questions, the buttons in the conversa, the name it had, and what
a conferência that is undone puts back. A stop in the middle leaves everything as it was, and asking
again for one that was done finds nothing to do.
"""

from __future__ import annotations

import html
from typing import Any

from . import filing, fixos, removing
from .cotas import Cotas
from .models import Device, Opens
from .removing import NOTHING, Leaving
from .store import Store


class Gone(Exception):
    """It is not on the list any more."""


class NotAsSeen(Exception):
    """How much it has is not what the person was told. Nothing was done."""


class NeedsAnother(ValueError):
    """Some lançamentos or fixos would have none, and nobody said which they get. Nothing was done."""


class NotThatOne(ValueError):
    """That categoria cannot take what this one has: it is the same, or nothing needs another."""


def _found(store: Store, category_id: int) -> dict[str, Any]:
    for one in store.categories():
        if one["id"] == category_id:
            return one
    raise Gone


def merge(store: Store, source: int, target: int, device: Device, seen: int) -> None:
    """Everything of `source` goes to `target`, and `source` off the list. `seen` is how many lançamentos and
    fixos the person of this device was told would move, all of them: with the excluded ones, the
    pending, and the fixos that ended."""
    if source == target:
        raise NotThatOne
    with Cotas(store).by_hand():
        old, new = _found(store, source), _found(store, target)
        if (held := old["uses"] + old["others"] + old["fixos"]) != seen:
            raise NotAsSeen
        its = _begin(store, source)
        filing.move(store.db, source, target)
        store.category_moved(source, target)
        store.category_now_called(old["name"], new["name"])
        said = f"{device.person.name} juntou {old['name']} com {new['name']}. Ficou tudo em {new['name']}."
        logged = {"category": old["name"], "into": new["name"], "entries": held}
        _end(store, old, new, its, device, said, "merge_category", logged)


def remove(
    store: Store, category_id: int, device: Device, seen: Leaving = NOTHING, into: int | None = None
) -> None:
    """Off the list. `seen` is what the person of this device was told of what goes with it (removing.of_each), and `into`
    the one they chose for what would have none: only when there is some."""
    if into == category_id:
        raise NotThatOne
    with Cotas(store).by_hand():
        old = _found(store, category_id)
        new = None if into is None else _found(store, into)
        there = removing.of_each(store.db)[category_id]
        if there != seen:
            raise NotAsSeen
        if there.need.total and new is None:
            raise NeedsAnother
        if new and not there.need.total:
            raise NotThatOne
        name = None if new is None else new["name"]
        its = _begin(store, category_id)
        said = f"{device.person.name} removeu a categoria {old['name']}."
        fixos.category_left(store, category_id, name, said)
        moved = filing.leave(store.db, category_id, into)
        store.category_dropped(category_id, into)
        store.category_left(old["name"], name, moved)
        logged = {"category": old["name"], "lost": there.lose.total}
        if new:
            said += f" O que ficaria sem nenhuma foi para {name}."
            logged |= {"into": name, "entries": there.need.total}
        _end(store, old, new, its, device, said, "remove_category", logged)


def _begin(store: Store, category_id: int) -> list[int]:
    """What has it is about to change. -> the fixos that have it."""
    has = filing.has("category_id = ?1", "id")
    store.entries_changed(has, category_id)
    store.db.run(f"UPDATE transactions SET updated_at = now() WHERE {has}", category_id)
    rows = store.db.rows(
        "SELECT DISTINCT fixo_id FROM fixo_categories WHERE category_id = ?1", category_id
    )
    return [row["fixo_id"] for row in rows]


def _end(
    store: Store,
    old: dict[str, Any],
    new: dict[str, Any] | None,
    its_fixos: list[int],
    device: Device,
    said: str,
    action: str,
    logged: dict[str, Any],
) -> None:
    """The end of a categoria that nothing has any more. The buttons that were to merge it, or something into it, say
    what became of it."""
    db, into, person = store.db, None if new is None else new["id"], device.person.id
    Cotas(store).follow(old["id"], into, person)
    store.close_merge_offers(old["id"], html.escape(said, quote=False))
    store.close_removals(Opens("category", old["id"]), said)
    if into is not None:
        db.run(
            "UPDATE former_categories SET category_id = ?2 WHERE category_id = ?1", old["id"], into
        )
    db.run("DELETE FROM categories WHERE id = ?1", old["id"])
    if into is not None:
        store.lead_to(old["slug"], into)
    fixos.categories_changed(store, its_fixos)
    store.log(None, person, action, logged, True, "in the app")
