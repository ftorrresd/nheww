"""Pending entries: what nheww was told and cannot record yet, because a detail is missing.

They wait for as long as it takes, several at once, and anyone may give the missing detail. An answer
that lands on the wrong one is worse than a question more, so the program, and not the model, says
which of them a message can settle at all (`may_settle`):

- the ones of the conversation it continues: it is a tap on their question, or a reply there, or it
  was written while the question was fresh;
- the ones it names: who was paid, the amount, or a word of what was told.

"45", said between two people an hour later, is none of these.
"""

from __future__ import annotations

import re
from collections.abc import Collection, Mapping
from datetime import datetime, timedelta
from decimal import Decimal
from typing import Any

from .text import normalize, parse_amount

# Words of four letters or more that say nothing about which purchase is meant.
_COMMON = frozenset(
    "nheww paguei pagou pagamos pago paga gastei gastou gastamos gasto gastos comprei comprou compra compras"
    " mandei mandou recebi recebeu valor reais real conta credito debito dinheiro cartao boleto"
    " hoje ontem agora depois antes para pela pelo pelos pelas como onde quem qual quanto quando"
    " esse essa este esta isso isto aquele aquela aquilo foram fomos mais menos tambem ainda"
    " muito tudo nada cada outro outra coisa sobre lancamento pendente".split()
)


def _words(text: str) -> list[str]:
    return re.findall(r"[^\W_]+", normalize(text))


def _amounts(text: str) -> set[Decimal]:
    found = set()
    for number in re.findall(r"\d[\d.]*(?:,\d+)?", text):
        try:
            found.add(parse_amount(number.rstrip(".")))
        except ValueError:
            continue
    return found


def amount_of(draft: Mapping[str, Any]) -> Decimal | None:
    return parse_amount(draft["amount"]) if draft.get("amount") is not None else None


def names(text: str, pending: Mapping[str, Any]) -> bool:
    """Does a text say which pending entry it is about?"""
    draft, words = pending["draft"], _words(text)
    party = _words(draft.get("counterparty") or "")
    if party and f" {' '.join(party)} " in f" {' '.join(words)} ":
        return True
    if amount_of(draft) in _amounts(text):
        return True
    told = _words(" ".join([pending["subject"] or "", draft.get("description") or ""]))
    return any(len(word) >= 4 and word not in _COMMON and word in told for word in words)


def may_settle(
    pending: Mapping[str, Any], *, written: datetime, fresh: timedelta, said: str
) -> bool:
    """Can a message without a reply be about it? The question is `fresh` for so long, counted to when
    the message was `written`. One about something told only after that is not what it answers."""
    asked = pending["asked_at"] > written - fresh and pending["told_at"] <= written
    return asked or names(said, pending)


def conflict(draft: Mapping[str, Any], known: Mapping[str, Any]) -> bool:
    """Do the two say different things of the kind, the amount or the counterparty?"""
    if draft.get("kind") and known.get("kind") and draft["kind"] != known["kind"]:
        return True
    ours, theirs = amount_of(draft), amount_of(known)
    if ours is not None and theirs is not None and ours != theirs:
        return True
    parties = [normalize(one.get("counterparty") or "") for one in (draft, known)]
    return all(parties) and parties[0] != parties[1]


def alike(draft: Mapping[str, Any], known: Mapping[str, Any]) -> bool:
    """Could the two be the same entry?"""
    told = draft.get("amount") is not None or bool(draft.get("counterparty"))
    return told and not conflict(draft, known)


def listed(
    pending: Collection[dict[str, Any]], first: Collection[int], limit: int
) -> list[dict[str, Any]]:
    """At most `limit` of them, however many wait: those in `first`, then the newest."""
    ranked = sorted(pending, key=lambda one: (one["id"] not in first, -one["id"]))
    return sorted(ranked[:limit], key=lambda one: one["id"])
