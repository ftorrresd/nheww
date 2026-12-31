"""Which purchase an estorno on a fatura gives back. Of the purchases with the same cartão, before it, at the same shop: the only one of that amount, or, when none
is, the only one that cost more, of which it is a part. When several could be, or none, it is an estorno on its own.

A purchase in parcelas is one purchase. The bank may give all of it back at once, also what was not charged yet, or one parcela on each fatura: then the estorno is of
that parcela, the latest that was not given back."""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import date, timedelta
from sqlite3 import Row
from typing import Any

from . import bankwords, cardwords, filing
from .db import Database
from .parcelas import day_of
from .text import normalize

LONGEST = timedelta(days=400)  # between the two


@dataclass(frozen=True)
class Of:
    """What an estorno has of the purchases it can be of."""

    counterparty: str
    categories: tuple[str, ...]  # all that the purchase has
    purchase: int | None  # the one it gives back
    description: str


def find(
    db: Database, cartao: int, day: date, cents: int, text: str, last: date | None = None
) -> Of | None:
    """`last`: the last day of the fatura it is on. None: nothing of that shop is known."""
    which = cardwords.parcela(text, [(day.day, day.month)])
    rows = [row for row in _purchases(db, cartao, day) if _same_shop(text, row)]
    rows += [
        row
        for row in _in_parcelas(db, cartao, day, cents, last or day, which and which[0])
        if _same_shop(text, row)
    ]
    if not rows:
        return None
    exact = [row for row in rows if row["left"] == cents == row["amount_cents"]]
    more = [row for row in rows if row["left"] >= cents]
    its = exact or more
    chosen = its[0] if len(its) == 1 else None
    if (
        chosen is None
        and len({(row["counterparty_id"], frozenset(row["category_ids"])) for row in rows}) > 1
    ):
        return None
    of = chosen or rows[0]
    if not of["categories"]:
        return None
    return Of(
        of["counterparty"],
        tuple(of["categories"]),
        chosen and chosen["id"],
        f"Estorno de {of['description'][0].lower()}{of['description'][1:]}"[:200]
        if chosen
        else "Estorno",
    )


def had(db: Database, counterparty: str, cents: int, day: date) -> tuple[str, ...]:
    """The categorias of the purchase that an estorno somebody tells of gives back, as far as they are certain: those of the one of that amount
    at that shop, or, when none is, of all that cost more. Empty: they did not all have the same ones."""
    rows = db.rows(
        f"SELECT sum(t.amount_cents) AS cents, {filing.names()} FROM transactions t JOIN counterparties p ON p.id = t.counterparty_id"
        " WHERE t.status = 'confirmed' AND t.kind = 'expense' AND p.slug = ?1 AND (t.purchase_id IS NOT NULL OR t.occurred_on <= ?3)"
        " AND t.occurred_on >= ?2 GROUP BY COALESCE(-t.purchase_id, t.id)",
        normalize(counterparty),
        day - LONGEST,
        day,
    )
    its = [row for row in rows if row["cents"] == cents] or [row for row in rows if row["cents"] > cents]  # fmt: skip
    return (
        tuple(its[0]["categories"])
        if len({frozenset(row["categories"]) for row in its}) == 1
        else ()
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
        f"SELECT t.id, t.amount_cents, t.counterparty_id, t.description, p.name AS counterparty, {filing.names()}, {filing.ids()},"
        " t.amount_cents - (SELECT COALESCE(sum(r.amount_cents), 0) FROM transactions r WHERE r.refund_of = t.id AND r.status = 'confirmed') AS left,"
        " (SELECT group_concat(m.called, '|') FROM conciliacoes l JOIN movimentos m ON m.id = l.movimento_id WHERE l.transaction_id = t.id) AS called"
        " FROM transactions t JOIN counterparties p ON p.id = t.counterparty_id"
        " WHERE t.status = 'confirmed' AND t.kind = 'expense' AND t.method = 'credit_card' AND (t.cartao_id = ?1 OR t.cartao_id IS NULL)"
        " AND t.purchase_id IS NULL AND t.occurred_on BETWEEN ?2 AND ?3 ORDER BY t.occurred_on DESC, t.id DESC",
        cartao,
        day - LONGEST,
        day,  # some banks give the estorno the day of the purchase
    )


def _in_parcelas(
    db: Database, cartao: int, day: date, cents: int, last: date, which: int | None
) -> list[dict[str, Any]]:
    """Each as what this estorno would be of: the whole, one parcela (`which`, when the bank says so), or a part of the whole."""
    its: dict[int, list[Row]] = defaultdict(list)
    for row in db.rows(
        f"SELECT t.*, q.parcelas, q.month, q.day_of_month, p.name AS counterparty, {filing.names()}, {filing.ids()},"
        " (SELECT COALESCE(sum(r.amount_cents), 0) FROM transactions r WHERE r.refund_of = t.id AND r.status = 'confirmed') AS back,"
        " (SELECT group_concat(m.called, '|') FROM conciliacoes l JOIN movimentos m ON m.id = l.movimento_id WHERE l.transaction_id = t.id) AS called"
        " FROM transactions t JOIN purchases q ON q.id = t.purchase_id JOIN counterparties p ON p.id = t.counterparty_id"
        " WHERE t.status = 'confirmed' AND t.kind = 'expense' AND q.parcelas > 1 AND (t.cartao_id = ?1 OR (t.cartao_id IS NULL AND t.method = 'credit_card'))"
        " ORDER BY q.id, t.parcela",
        cartao,
    ):
        its[row["purchase_id"]].append(row)
    found = []
    for rows in its.values():
        first = rows[0]
        if not day - LONGEST <= day_of(first["month"], first["day_of_month"], 1) <= day:
            continue
        whole = max(sum(row["amount_cents"] for row in rows), first["parcelas"] * rows[-1]["amount_cents"])  # fmt: skip
        back = sum(row["back"] for row in rows)
        left = whole - back
        one = {name: first[name] for name in ("counterparty_id", "category_ids", "description", "counterparty", "categories")}  # fmt: skip
        one["called"] = "|".join(row["called"] for row in rows if row["called"])
        # What does not divide is a few cents.
        if not back and abs(cents - whole) < first["parcelas"]:
            found.append(one | {"id": first["id"], "amount_cents": cents, "left": cents})
            continue
        same = [row for row in rows if abs(row["amount_cents"] - cents) <= 1 and not row["back"]]
        if same and left >= cents - 1:
            until = [row for row in same if row["occurred_on"] <= last]
            said = [row for row in same if row["parcela"] == which]
            its_own = max(said or until or same[:1], key=lambda row: row["parcela"])
            found.append(one | {"id": its_own["id"], "amount_cents": cents, "left": cents})
        else:
            found.append(one | {"id": first["id"], "amount_cents": whole, "left": left})
    return found


def _same_shop(text: str, row: Mapping[str, Any]) -> bool:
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
        if not cardwords.gives_back(word)
        and word not in ("compra", "de", "credito", "parcela", "parcelas", "parc", "parcelada")
    )
