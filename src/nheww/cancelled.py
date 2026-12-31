"""Two movimentos of one conta that come to nothing, by the bank's own words: a Pix that was scheduled and refused, money that came in and went
back, a purchase with the card that the bank gave back on the same day. Neither is spending nor income, and nothing changed place either, so
neither is a lançamento.

Only what is sure: one movimento says that it takes something back, and there is one that it can be, or several that the bank calls the same. Facts go
in and pairs come out: no database, no model, no clock.
"""

from __future__ import annotations

import re
from collections.abc import Iterable, Sequence
from datetime import timedelta

from . import bankwords
from .conferencias import Seen

_REFUSED = re.compile(r"\b(pix|ted|doc|transf\w*|agendamento)\b.*\b(rejeitad[oa]|nao efetivad[oa]|nao efetuad[oa]|cancelad[oa])\b")  # fmt: skip
_SENT_BACK = re.compile(r"\b(recebimento|recebid[oa])\b.*\bdevolvid[oa]\b|\bdevolucao (de |do |da )?(pix |ted |transf\w* )?recebid[oa]\b")  # fmt: skip
_PURCHASE = re.compile(r"\bestorno (de |do )?(debito|compra)\b")
_LATER = 3  # days until money goes back


def takes_back(one: Seen) -> bool:
    return _kind(one) is not None


def gives_back(one: Seen) -> bool:
    """A purchase of another day, or a part of one, and the bank says of which shop: that is money back, like any other."""
    return _kind(one) is _PURCHASE and bool(_who(_CARD.sub(" ", one.text)))


_CARD = re.compile(r"\b(deb|mc|visa|elo|electron)\b", re.IGNORECASE)


def _kind(one: Seen) -> re.Pattern[str] | None:
    said = " ".join(bankwords.words(one.text))
    for kind, way in ((_REFUSED, 1), (_SENT_BACK, -1), (_PURCHASE, 1)):
        if one.cents * way > 0 and kind.search(said):
            return kind
    return None


def pairs(open_ones: Sequence[Seen]) -> list[tuple[Seen, Seen]]:
    """-> what was taken back, and what took it back."""
    found: list[tuple[Seen, Seen]] = []
    done: set[int] = set()
    for back in open_ones:
        kind = _kind(back)
        if kind is None:
            continue
        those = [
            one
            for one in open_ones
            if one.id not in done
            and one.conta == back.conta
            and one.cents == -back.cents
            and _kind(one) is None
            and timedelta(0) <= back.day - one.day <= timedelta(days=_LATER if kind is _SENT_BACK else 0)
            and (bankwords.method(one.text) == "debit_card") == (kind is _PURCHASE)
            and _may_be_of(one, back)
        ]  # fmt: skip
        if those and _same(those):
            one = max(those, key=lambda one: (one.day, one.id))
            done |= {one.id, back.id}
            found.append((one, back))
    return found


def _may_be_of(one: Seen, back: Seen) -> bool:
    """Does the bank name nobody on one of the two, or the same on both?"""
    ours, theirs = (_who(each.text) for each in (one, back))
    return not ours or not theirs or bool(ours & theirs)


# What says what happened to it, and not whose it is.
_NOBODY = frozenset(
    "agendamento agendado agendada rejeitado rejeitada cancelado cancelada efetivado efetivada recebimento code".split()
)


def _who(text: str) -> set[str]:
    return {
        word
        for word in bankwords.words(text)
        if len(word) > 1
        and not word.isdigit()
        and word not in bankwords.COMMON
        and word not in _NOBODY
    }


def _same(those: Iterable[Seen]) -> bool:
    return len({one.called for one in those}) == 1
