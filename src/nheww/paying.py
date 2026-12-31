"""The payment of a fatura: one transferência, that the conta has on its extrato and the cartão on its fatura.

**Either comes first**, in one conferência or in two. What a conta paid (bankwords.apart says "fatura") and what a cartão received (cardwords.pays) are two sides of
one lançamento, as in comparing.py, and the second only finds it. Neither is ever spending. The day is the conta's: the bank may write it on the fatura a day or two
later, or before (`Told.either_way`).

**Which cartão** a conta paid is not on its extrato. It is the one that this conta pays, or the one whose fatura came to that amount; when neither tells, people are asked (`which`).

**Without its fatura** a payment is a transferência like any other, and the conferência asks for the file (`missing`), once for each fatura. Nothing is kept of that:
it is asked for as long as that fatura is not there.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from datetime import date
from typing import Any

from . import bankwords, cardwords
from .cartoes import Cartao, Cartoes, Gone
from .conferencias import Seen
from .previstos import months_after
from .store import Store

DESCRIPTION = "Pagamento da fatura"


@dataclass(frozen=True)
class Missing:
    """A fatura that was paid, and that nobody sent."""

    cartao: int
    name: str
    month: str
    due: date


def by_conta(one: Seen) -> bool:
    return one.conta > 0 and one.cents < 0 and bankwords.apart(one.text, ()) == "fatura"


def by_cartao(one: Seen) -> bool:
    return one.conta < 0 and one.cents > 0 and cardwords.pays(one.text)


def told_so(row: Mapping[str, Any]) -> bool:
    """Is this transferência, of no cartão, the payment of a fatura all the same?"""
    return (
        row["kind"] == "transfer"
        and row["to_conta_id"] is None
        and bankwords.apart(row["description"], ()) == "fatura"
    )


def which(store: Store, one: Seen) -> Cartao | None:
    """The cartão whose fatura this movimento of a conta paid; None: nobody knows."""
    cartoes = Cartoes(store)
    every = cartoes.all()
    said = set(bankwords.called(one.text).split())
    named = [each for each in every if said & _telling(each, every)]
    its = named or [each for each in every if each.conta == one.conta]
    if len(its) == 1:
        # Words that name something else are of a bill of another kind: "PAG FATURA AGUA CLARA".
        return its[0] if named or not _names_another(store, one, its[0]) else None
    among = [each for each in its or every if _came_to(cartoes, each, one)]
    return among[0] if len(among) == 1 else None


def _telling(cartao: Cartao, every: Iterable[Cartao]) -> set[str]:
    """The words of its name that no other one has."""
    others = {
        word
        for each in every
        if each.id != cartao.id
        for word in bankwords.called(each.name).split()
    }
    return (
        {word for word in bankwords.called(cartao.name).split() if len(word) > 2} - others - _PLAIN
    )


# What says of no cartão which one it is.
_PLAIN = set(
    "cartao cartoes card credito fatura gastos visa mastercard elo amex black gold platinum infinite signature grafite classic standard internacional nacional universitario ourocard banco bank on line internet".split()
)


def _names_another(store: Store, one: Seen, cartao: Cartao) -> bool:
    bank = store.db.value("SELECT bank FROM contas WHERE id = ?1", cartao.conta) or ""
    known = set(bankwords.called(f"{bank} {cartao.name}").split()) | _PLAIN
    said = " ".join(bankwords.name(part) or "" for part in one.text.split(" - "))
    return bool({word for word in bankwords.called(said).split() if len(word) > 2} - known)


def _came_to(cartoes: Cartoes, cartao: Cartao, one: Seen) -> bool:
    month = months_after(cartao.month_of(one.day), -1)
    return any(each.total == -one.cents for each in cartoes.faturas(cartao, [month], one.day))


def missing(store: Store, conferencia: int) -> list[Missing]:
    """The faturas that the movimentos of a conferência paid and that were not sent."""
    paid = store.db.rows(
        "SELECT DISTINCT t.id, t.cartao_id FROM conciliacoes c JOIN movimentos m ON m.id = c.movimento_id"
        " JOIN extratos e ON e.id = m.extrato_id JOIN transactions t ON t.id = c.transaction_id"
        " WHERE e.conferencia_id = ?1 AND e.conta_id IS NOT NULL AND t.kind = 'transfer' AND t.cartao_id IS NOT NULL"
        " AND t.status = 'confirmed' ORDER BY t.occurred_on, t.id",
        conferencia,
    )
    if not paid:
        return []
    cartoes, found = Cartoes(store), {}
    for row in paid:
        try:
            cartao = cartoes.one(row["cartao_id"])
        except Gone:
            continue
        month = cartoes.paid_by(cartao, row["id"])
        if month is not None and not cartao.was_sent(month):
            found[cartao.id, month] = Missing(cartao.id, cartao.name, month, cartao.due_day(month))
    return list(found.values())


def waiting_for(store: Store, cartao: int) -> list[int]:
    """The items of the conferências that a payment of this cartão is in: they may ask for the fatura that came."""
    return [
        row["message_id"]
        for row in store.db.rows(
            "SELECT DISTINCT f.message_id FROM conferencias f JOIN extratos e ON e.conferencia_id = f.id JOIN movimentos m ON m.extrato_id = e.id"
            " JOIN conciliacoes c ON c.movimento_id = m.id JOIN transactions t ON t.id = c.transaction_id"
            " WHERE e.conta_id IS NOT NULL AND t.kind = 'transfer' AND t.cartao_id = ?1 AND f.undone_at IS NULL",
            cartao,
        )
    ]
