"""Merging two categorias, and taking one off the list, which only a person does.

Merging has no undo: afterwards nothing says which lançamentos came from where. So it is as excluding
(exclusion.py): both functions ask for the device a person is logged in with, the HTTP interface
(web/categories.py) is the only one that calls them, and nothing a run of the model can reach imports
this module: a test looks. What nheww can do is to put the button in the conversa (tools.OfferMerge).

`merge` is the one place where lançamentos go from one categoria to another together, and removing one
that is in use is a merge too. Whatever else points at a categoria moves there, in the same transaction:
the cotas do (cotas.Cotas.follow says how). A stop in the middle leaves everything as it was, and asking
again for one that was done finds nothing to do.
"""

from __future__ import annotations

import html
from typing import Any

from .cotas import Cotas
from .models import Device
from .store import Store


class Gone(Exception):
    """It is not on the list any more."""


class NotAsSeen(Exception):
    """How much it has is not what the person was told. Nothing was done."""


def _in_use(store: Store, category_id: int) -> tuple[dict[str, Any], int]:
    """-> the categoria, and how many lançamentos and fixos have it: with the excluded ones, the
    pending, and the fixos that ended."""
    found = [one for one in store.categories() if one["id"] == category_id]
    if not found:
        raise Gone
    return found[0], found[0]["uses"] + found[0]["others"] + found[0]["fixos"]


def merge(store: Store, source: int, target: int, device: Device, seen: int) -> None:
    """Everything of `source` goes to `target`, and `source` off the list. `seen` is how many
    lançamentos and fixos the person of this device was told would move, all of them (_in_use)."""
    db = store.db
    if source == target:
        raise ValueError("a categoria cannot be merged into itself")
    with Cotas(store).by_hand():
        (old, held), (new, _) = _in_use(store, source), _in_use(store, target)
        if held != seen:
            raise NotAsSeen
        store.entries_changed("category_id = ?1", source)
        db.run(
            "UPDATE transactions SET category_id = ?2, updated_at = now() WHERE category_id = ?1",
            source,
            target,
        )
        db.run("UPDATE fixo_terms SET category_id = ?2 WHERE category_id = ?1", source, target)
        store.category_moved(source, target)
        store.category_now_called(old["name"], new["name"])
        db.run(
            "UPDATE former_categories SET category_id = ?2 WHERE category_id = ?1", source, target
        )
        _leave(
            store,
            old,
            f"{device.person.name} juntou {old['name']} com {new['name']}."
            f" Ficou tudo em {new['name']}.",
            device,
            {"category": old["name"], "into": new["name"], "entries": held},
            target,
        )
        store.lead_to(old["slug"], target)


def remove(store: Store, category_id: int, device: Device) -> None:
    """Off the list, with nothing in it. One that is in use has to be merged: NotAsSeen."""
    with Cotas(store).by_hand():
        old, held = _in_use(store, category_id)
        if held:
            raise NotAsSeen
        said = f"{device.person.name} removeu a categoria {old['name']}."
        _leave(store, old, said, device, {"category": old["name"]})


def _leave(
    store: Store,
    old: dict[str, Any],
    said: str,
    device: Device,
    logged: dict[str, Any],
    into: int | None = None,
) -> None:
    """The end of a categoria no lançamento has any more. Its cota follows what it had. The buttons
    that were to merge it, or something into it, say what became of it."""
    Cotas(store).follow(old["id"], into, device.person.id)
    store.close_merge_offers(old["id"], html.escape(said, quote=False))
    store.db.run("DELETE FROM categories WHERE id = ?1", old["id"])
    store.log(None, device.person.id, "merge_category" if "into" in logged else "remove_category", logged, True, "in the app")  # fmt: skip
