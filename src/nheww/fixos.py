"""Creating, changing and ending a fixo, which only a person does.

As with excluding (exclusion.py), every function here asks for the device a person is logged in with,
the HTTP interface (web/fixos.py) is the only one that calls them, and nothing a run of the model can
reach imports this module: a test looks. What nheww can do is to put the button in the conversa
(tools.OfferFixo), with what was asked of it, for a person to press.

A change counts from a month on, this one or a later one, and replaces what was to count from later
ones. So the months before it stay as they were: what they expected, and what is still late of them. A
previsto that waits in a month the change reaches follows it, also when it is late or in the conversa
already: it may be late no more, or be so now. What was confirmed is a lançamento and does not change.

Ending is a change too: from a month on nothing is expected. What is late of the months before goes on
waiting. No lançamento is touched by any of this.
"""

from __future__ import annotations

import html
from collections.abc import Iterable, Mapping
from dataclasses import dataclass, replace
from typing import Any

from . import filing, previstos
from .confirming import NEAR, reword, settle
from .models import Device
from .previstos import Fixo, Terms, fixo_said, month_of, month_said, offer_said
from .store import Store
from .text import normalize


class Gone(Exception):
    """There is no such fixo any more from that month on, or no such offer."""


class PastMonth(Exception):
    """What is over stays as it was."""


class NameTaken(Exception):
    """Another fixo has that name."""


class NoSuchCategory(Exception):
    """One is not on the list, or there is none, and an expense needs one."""


@dataclass(frozen=True)
class Given:
    name: str
    counterparty: str
    categories: tuple[str, ...]
    day: int
    cents: int
    varies: bool


def _this_month(store: Store) -> str:
    return month_of(store.db.today())


def _current(store: Store, number: int, month: str) -> Fixo:
    found = next(iter(previstos.fixos(store.db, number)), None)
    if found is None or (found.last is not None and month > found.last):
        raise Gone
    return found


def _write(
    store: Store,
    number: int,
    kind: str,
    month: str,
    given: Given,
    said: tuple[int, str] | None = None,
) -> None:
    """What it is from a month on. The later months have it too. `said`: its amount and since when, if
    nobody said another one now."""
    db = store.db
    for other in previstos.fixos(db):
        if other.id == number or (other.last is not None and other.last < month):
            continue
        for terms in (other.in_month(month), *(one for one in other.terms if one.month > month)):
            if normalize(terms.name) == normalize(given.name):
                raise NameTaken(terms.name)
    categories = [store.find_category(one) for one in given.categories]
    if None in categories or (kind in filing.IN_CATEGORIES and not categories):
        raise NoSuchCategory
    db.run("DELETE FROM fixo_terms WHERE fixo_id = ?1 AND month >= ?2", number, month)
    db.run(
        "INSERT INTO fixo_terms (fixo_id, month, name, counterparty_id, day, amount_cents, varies,"
        " said_in) VALUES (?1, ?2, ?3, ?4, ?5, ?6, ?7, ?8)",
        number,
        month,
        " ".join(given.name.split()),
        store.counterparty(given.counterparty),
        given.day,
        said[0] if said else given.cents,
        int(given.varies),
        said[1] if said and said[1] != month else None,
    )
    filing.file_terms(db, number, month, [one["id"] for one in categories if one])


def _done(store: Store, number: int, device: Device, what: str, month: str) -> None:
    name = previstos.fixos(store.db, number)[0].in_month(month).name
    person = device.person
    reword(store, number, f"{person.name} encerrou o fixo {name}. Não conto mais com ele.")
    reword_offers(store, number)
    store.log(None, person.id, f"{what}_fixo", {"fixo": number, "month": month}, True, "in the app")
    store.on_fixos()


def create(store: Store, device: Device, kind: str, month: str, given: Given) -> int:
    """-> its number."""
    db = store.db
    if month < _this_month(store):
        raise PastMonth
    with db.transaction():
        number = db.value(
            "INSERT INTO fixos (kind, first, created_by, created_at) VALUES (?1, ?2, ?3, now())"
            " RETURNING id",
            kind,
            month,
            device.person.id,
        )
        _write(store, number, kind, month, given)
        if month == _this_month(store):
            _find_paid(store, number, month, device.person.id)
        _done(store, number, device, "create", month)
    return number


def _find_paid(store: Store, number: int, month: str, person: int) -> None:
    """Whoever pays the rent and then makes it a fixo has this month's in the ledger already."""
    one = previstos.one(store.db, number, month)
    assert one is not None  # noqa: S101 - it was created just before
    found = store.db.rows(
        f"SELECT t.id, t.created_by, {filing.ids()} FROM transactions t JOIN counterparties p"
        " ON p.id = t.counterparty_id WHERE t.status = 'confirmed' AND t.kind = ?1 AND p.slug = ?2"
        " AND (?3 OR t.amount_cents = ?4) AND t.purchase_id IS NULL"
        " AND t.occurred_on BETWEEN ?5 AND ?6"
        " AND NOT EXISTS (SELECT 1 FROM previstos v WHERE v.transaction_id = t.id)",
        one.kind,
        normalize(one.counterparty),
        one.estimate,
        one.cents,
        one.day - NEAR,
        one.day + NEAR,
    )
    found = [row for row in found if filing.same(row["category_ids"], one.category_ids)]
    if len(found) == 1:
        settle(store, one, found[0]["id"], found[0]["created_by"] or person)


def change(store: Store, device: Device, number: int, month: str, given: Given) -> None:
    if month < _this_month(store):
        raise PastMonth
    with store.db.transaction():
        fixo = _current(store, number, month)
        month = max(month, fixo.first)
        _write(store, number, fixo.kind, month, given, _as_it_was(store, fixo, month, given))
        _done(store, number, device, "change", month)


def _as_it_was(store: Store, fixo: Fixo, month: str, given: Given) -> tuple[int, str] | None:
    """The amount that was said of one that varies, if what is given is the one that was shown."""
    for at in (max(_this_month(store), fixo.first), month):
        shown = previstos.about(store.db, fixo, at)
        if given.varies and shown.varies and given.cents == shown.cents:
            said = fixo.in_month(at)
            return said.cents, said.said_in
    return None


def end(store: Store, device: Device, number: int, month: str) -> None:
    """From that month on it is not expected."""
    if month < _this_month(store):
        raise PastMonth
    with store.db.transaction():
        fixo = _current(store, number, month)
        month = max(month, fixo.first)
        last = previstos.months_after(month, -1)
        store.db.run("UPDATE fixos SET last = ?2 WHERE id = ?1", number, last)
        _done(store, number, device, "end", month)


# --- the button that nheww puts in the conversa -----------------------------------------------------


def _wanted(store: Store, row: Mapping[str, Any]) -> tuple[str, Terms | None, str]:
    """-> its kind, what it is to be from `month` on, and that month, which may have passed since."""
    month = max(row["month"], _this_month(store))
    said = row["terms"] or {}
    if row["what"] == "create":
        return said["kind"], _terms(said | {"categories": _still(store, said)}, month), month
    fixo = next(iter(previstos.fixos(store.db, row["fixo_id"])), None)
    if fixo is None or (fixo.last is not None and month > fixo.last):
        return "", None, month
    month = max(month, fixo.first)
    now = previstos.about(store.db, fixo, month)
    if "categories" in said:
        said = said | {"categories": _still(store, said) or now.categories}
    return fixo.kind, replace(now, **said), month


def _still(store: Store, said: Mapping[str, Any]) -> tuple[str, ...]:
    """The categorias that were asked for and are on the list still, by their names of now."""
    found = (store.find_category(one) for one in said["categories"])
    return tuple(dict.fromkeys(one["name"] for one in found if one))


def _terms(said: Mapping[str, Any], month: str) -> Terms:
    names = ("name", "counterparty", "categories", "day", "cents", "varies")
    return Terms(month=month, category_ids=(), **{name: said[name] for name in names})


def category_left(store: Store, category_id: int, into: str | None, said: str) -> None:
    """A categoria is about to leave the list: the buttons that wait lose it, and one that needs another has `into`.
    One that would create a fixo without any goes, with what was `said` of it."""
    for row in store.db.rows("SELECT * FROM fixo_offers WHERE terms IS NOT NULL"):
        its = row["terms"].get("categories") or []
        found = [(name, store.find_category(name)) for name in its]
        left = [name for name, one in found if one and one["id"] != category_id]
        if not any(one and one["id"] == category_id for _, one in found):
            continue
        kind = row["terms"].get("kind") or store.db.value(
            "SELECT kind FROM fixos WHERE id = ?1", row["fixo_id"]
        )
        if not left and kind in filing.IN_CATEGORIES:
            if into is not None:
                left = [into]
            elif row["what"] == "create":
                name = row["terms"]["name"]
                _close(store, row["message_id"], f"{said} O fixo {name} não foi criado.")
                continue
        store.db.run(
            "UPDATE fixo_offers SET terms = ?2 WHERE message_id = ?1",
            row["message_id"],
            row["terms"] | {"categories": left},
        )


def categories_changed(store: Store, numbers: Iterable[int]) -> None:
    """These fixos have other categorias: their lines that wait show it, and so does every button."""
    for number in numbers:
        reword(store, number)
    reword_offers(store)


def reword_offers(store: Store, number: int | None = None) -> None:
    """The buttons that wait for this fixo, or all of them, say what they do as things are now."""
    for row in store.db.rows("SELECT * FROM fixo_offers WHERE ?1 IS NULL OR fixo_id = ?1", number):
        kind, terms, month = _wanted(store, row)
        if terms is None:
            _close(store, row["message_id"], "Alguém encerrou o fixo antes disso.")
        else:
            said = offer_said(row["what"], kind, terms, month)
            store.say_instead(row["message_id"], html.escape(said, quote=False))


def _close(store: Store, place: int, said: str) -> None:
    store.db.run("DELETE FROM fixo_offers WHERE message_id = ?1", place)
    store.say_instead(place, html.escape(said, quote=False))


def take_offer(store: Store, place: int, device: Device, *, accepted: bool) -> None:
    """Somebody pressed the button, or the one that leaves things as they are. The first one counts:
    for whoever comes later it is Gone, and the item says what was done."""
    db = store.db
    with db.transaction():
        row = db.row("SELECT * FROM fixo_offers WHERE message_id = ?1", place)
        if row is None:
            raise Gone
        kind, terms, month = _wanted(store, row)
        if terms is None:
            raise Gone
        what, name = row["what"], terms.name
        # Before anything else, so that what is done does not word it again.
        db.run("DELETE FROM fixo_offers WHERE message_id = ?1", place)
        if not accepted:
            left = "não foi criado" if what == "create" else "ficou como estava"
            _close(store, place, f"O fixo {name} {left}.")
            return
        given = Given(
            name, terms.counterparty, terms.categories, terms.day, terms.cents, terms.varies
        )
        who = device.person.name
        if what == "create":
            create(store, device, kind, month, given)
            said = f"{who} criou o fixo {name}: {fixo_said(kind, terms, month)}."
        elif what == "change":
            change(store, device, row["fixo_id"], month, given)
            said = f"{who} mudou o fixo {name}: {fixo_said(kind, terms, month)}."
        else:
            end(store, device, row["fixo_id"], month)
            said = f"{who} encerrou o fixo {name}. Não conto mais com ele a partir de {month_said(month)}."
        _close(store, place, said)
