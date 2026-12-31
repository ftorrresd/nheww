"""Ending a fixo, and pressing the button that nheww put in the conversa for one, which only a person does.

As with excluding (exclusion.py), both functions ask for the device a person is logged in with, the HTTP
interface (web/fixos.py) is the only one that calls them, and nothing a run of the model can reach imports this
module: a test looks. What nheww can do is to put the button there, with what was asked of it.

Ending is a change like the others (fixos.py): from a month on nothing is expected. What is late of the months
before goes on waiting. No lançamento is touched.
"""

from __future__ import annotations

from . import previstos
from .fixos import (
    Gone,
    PastMonth,
    as_given,
    change,
    close,
    create,
    current,
    done,
    this_month,
    wanted,
)
from .models import Device
from .previstos import fixo_said, month_said
from .store import Store


def end(store: Store, device: Device, number: int, month: str) -> None:
    """From that month on it is not expected."""
    if month < this_month(store):
        raise PastMonth
    with store.db.transaction():
        fixo = current(store, number, month)
        month = max(month, fixo.first)
        last = previstos.months_after(month, -1)
        store.db.run("UPDATE fixos SET last = ?2 WHERE id = ?1", number, last)
        done(store, number, device.person, "end", month)


def take_offer(store: Store, place: int, device: Device, *, accepted: bool) -> None:
    """Somebody pressed the button, or the one that leaves things as they are. The first one counts:
    for whoever comes later it is Gone, and the item says what was done."""
    db = store.db
    with db.transaction():
        row = db.row("SELECT * FROM fixo_offers WHERE message_id = ?1", place)
        if row is None:
            raise Gone
        kind, terms, month = wanted(store, row)
        if terms is None:
            raise Gone
        what, name = row["what"], terms.name
        # Before anything else, so that what is done does not word it again.
        db.run("DELETE FROM fixo_offers WHERE message_id = ?1", place)
        if not accepted:
            left = "não foi criado" if what == "create" else "ficou como estava"
            close(store, place, f"O fixo {name} {left}.")
            return
        chosen = as_given(terms)
        who = device.person.name
        if what == "create":
            create(store, device.person, kind, month, chosen)
            said = f"{who} criou o fixo {name}: {fixo_said(kind, terms, month)}."
        elif what == "change":
            change(store, device.person, row["fixo_id"], month, chosen)
            said = f"{who} mudou o fixo {name}: {fixo_said(kind, terms, month)}."
        else:
            end(store, device, row["fixo_id"], month)
            said = f"{who} encerrou o fixo {name}. Não conto mais com ele a partir de {month_said(month)}."
        close(store, place, said)
