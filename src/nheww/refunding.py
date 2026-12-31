"""Which purchase an estorno on a fatura gives back. Of the purchases with the same cartão, before it, at the same shop: the only one of that amount, or, when none
is, the only one that cost more, of which it is a part. When several could be, or none, it is an estorno on its own.

A purchase in parcelas is left alone here."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, timedelta
from sqlite3 import Row

from . import bankwords, cardwords
from .db import Database

LONGEST = timedelta(days=400)  # between the two


@dataclass(frozen=True)
class Of:
    """What an estorno has of the purchases it can be of."""

    counterparty: str
    category: str
    purchase: int | None  # the one it gives back
    description: str


def find(db: Database, cartao: int, day: date, cents: int, text: str) -> Of | None:
    """None: nothing of that shop is known."""
    rows = [row for row in _purchases(db, cartao, day) if _same_shop(text, row)]
    if not rows:
        return None
    exact = [row for row in rows if row["left"] == cents == row["amount_cents"]]
    more = [row for row in rows if row["left"] >= cents]
    its = exact or more
    chosen = its[0] if len(its) == 1 else None
    if chosen is None and len({(row["counterparty_id"], row["category_id"]) for row in rows}) > 1:
        return None
    of = chosen or rows[0]
    if of["category"] is None:
        return None
    return Of(
        of["counterparty"],
        of["category"],
        chosen and chosen["id"],
        f"Estorno de {of['description'][0].lower()}{of['description'][1:]}"[:200]
        if chosen
        else "Estorno",
    )


def of_fee(db: Database, cartao: int, day: date, cents: int, fee: str) -> int | None:
    """What the bank charged for itself (cardwords.fee) and gives back: the last one of that amount that was not given back."""
    return db.value(
        "SELECT t.id FROM transactions t WHERE t.status = 'confirmed' AND t.kind = 'expense' AND t.cartao_id = ?1 AND t.description = ?2"
        " AND t.amount_cents = ?3 AND t.occurred_on BETWEEN ?4 AND ?5"
        " AND NOT EXISTS (SELECT 1 FROM transactions r WHERE r.refund_of = t.id AND r.status = 'confirmed')"
        " ORDER BY t.occurred_on DESC, t.id LIMIT 1",
        cartao,
        fee,
        cents,
        day - LONGEST,
        day,
    )


def _purchases(db: Database, cartao: int, day: date) -> list[Row]:
    return db.rows(
        "SELECT t.id, t.amount_cents, t.counterparty_id, t.category_id, t.description, p.name AS counterparty, c.name AS category,"
        " t.amount_cents - (SELECT COALESCE(sum(r.amount_cents), 0) FROM transactions r WHERE r.refund_of = t.id AND r.status = 'confirmed') AS left,"
        " (SELECT group_concat(m.called, '|') FROM conciliacoes l JOIN movimentos m ON m.id = l.movimento_id WHERE l.transaction_id = t.id) AS called"
        " FROM transactions t JOIN counterparties p ON p.id = t.counterparty_id LEFT JOIN categories c ON c.id = t.category_id"
        " WHERE t.status = 'confirmed' AND t.kind = 'expense' AND t.method = 'credit_card' AND (t.cartao_id = ?1 OR t.cartao_id IS NULL)"
        " AND t.purchase_id IS NULL AND t.occurred_on BETWEEN ?2 AND ?3 ORDER BY t.occurred_on DESC, t.id DESC",
        cartao,
        day - LONGEST,
        day,  # some banks give the estorno the day of the purchase
    )


def _same_shop(text: str, row: Row) -> bool:
    words = shop(text)
    if not words:
        return False
    if words in (row["called"] or "").split("|"):
        return True
    return bankwords.resemble(words, row["counterparty"]) and bool(
        bankwords.names(words, row["counterparty"]) or bankwords.names(row["counterparty"], words)
    )


def shop(text: str) -> str:
    """Whom the bank names, without its words for giving back."""
    return " ".join(
        word
        for word in bankwords.called(text).split()
        if not cardwords.gives_back(word) and word not in ("compra", "de", "credito")
    )
