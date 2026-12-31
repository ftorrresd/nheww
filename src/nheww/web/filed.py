"""The categorias that a form sends for a lançamento or a fixo: all it is to have, in their order.

An app of before #93 knows one, and may be open for days after the server changed. It sends `category`, and
what has several it shows as if their names were one ("Restaurantes, Viagem"). Sent back like that they
stay. Another name would take the place of all of them, which nobody meant: it is refused, with what to do.
"""

from __future__ import annotations

from collections.abc import Sequence

from .. import filing
from ..store import Store
from ..text import normalize
from .wire import EntryCorrection, FixoGiven, NewEntry, Unfit


class KnowsOnlyOne(Exception):
    """An app of before would take away the others."""


def chosen(
    sent: EntryCorrection | NewEntry | FixoGiven, had: Sequence[str] = ()
) -> list[str] | None:
    """`had`: what it has now. None: nothing was said of them. Raises KnowsOnlyOne."""
    if "categories" in sent.model_fields_set:
        return sent.categories
    if "category" not in sent.model_fields_set:
        return None
    if len(had) > 1:
        if sent.category == filing.said(had):
            return list(had)
        raise KnowsOnlyOne
    return [sent.category] if sent.category else []


def wrong(
    sent: EntryCorrection | NewEntry | FixoGiven, kind: str, names: Sequence[str]
) -> Unfit | None:
    """Is one without a name, or is there none where one is needed?"""
    if all(normalize(one) for one in names) and (names or kind not in filing.IN_CATEGORIES):
        return None
    return unfit(sent, "Escolha uma categoria.")


def gone(store: Store, sent: EntryCorrection | NewEntry, names: Sequence[str]) -> Unfit | None:
    """Was one of them removed while the form was open? Saving would bring it back. One that was merged leads to the other."""
    if sent.new_categories is None:
        return None
    new = set(map(normalize, sent.new_categories))
    for one in names:
        if normalize(one) not in new and store.find_category(one) is None:
            return unfit(sent, f"A categoria {one} não existe mais. Escolha outra.")
    return None


def refused(sent: EntryCorrection | FixoGiven, what: str) -> Unfit:
    """`what`: "Este lançamento"."""
    return unfit(
        sent, f"{what} tem mais de uma categoria. Para mudar, feche o nheww e abra de novo."
    )


def unfit(sent: EntryCorrection | NewEntry | FixoGiven, error: str) -> Unfit:
    """At the field that the app has. The one of now says `categories` also when only the kind changed."""
    known = "categories" in sent.model_fields_set
    return Unfit(field="categories" if known else "category", error=error)
