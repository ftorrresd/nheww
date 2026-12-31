"""What can be known from the words of a fatura alone, without a model: which credits are the payment of a fatura (`pays`) and which give a
purchase back (`gives_back`), what the bank charges for itself (`fee`), which parcela a line is (`parcela`), and with which card it was bought (`digits_in`).

As in bankwords.py, the words are the ones that banks were seen to use, and what is not among them is not taken for anything.
"""

from __future__ import annotations

import re
from collections.abc import Sequence

from . import printed
from .text import normalize


def _said(text: str) -> str:
    return " ".join(re.sub(r"[^a-z0-9/]+", " ", normalize(text)).split())


_BACK = r"estorno|estornad[oa]|estornos|cancelamento|cancelad[oa]|devolucao|devolvid[oa]|reembolso|reembolsad[oa]"
_PAYS = re.compile(
    r"(credito (de|por) )?(pagamento|pagto|pgto)\b.*|.*\b(obrigado pelo pagamento|inclusao de pagamento|pagamento (recebido|efetuado|da fatura|de fatura))\b.*"
)


def pays(text: str) -> bool:
    """Is this credit on a fatura its payment? One that gives a purchase back is none."""
    said = _said(text)
    return _PAYS.fullmatch(said) is not None and re.search(rf"\b({_BACK})\b", said) is None


# A discount on what the bank charges for itself is no purchase that comes back, and nobody calls it an estorno.
_DISCOUNT = r"desc(onto)?s?( automatico| autom)?( da| de| do| na| no| em)?"


def gives_back(text: str) -> bool:
    said = _said(text)
    return re.search(rf"\b({_BACK})\b", said) is not None or (
        re.match(rf"{_DISCOUNT} ", said) is not None and fee(text) is not None
    )


# What was left of the fatura before this one, on a line like the others.
_BEFORE = re.compile(
    r"(saldo|total|valor)?( restante| anterior| em aberto)?( da| de| do)?( fatura)?( anterior| passada)"
    r"|saldo (anterior|em atraso)( da fatura)?|fatura anterior"
)


def left_before(text: str) -> bool:
    return _BEFORE.fullmatch(_said(text)) is not None


_ANUIDADE = r"(anuidade|anuid|anud)"
_FEES = (
    ("IOF", r"(repasse (de|do) )?i ?o ?f\b"),
    ("Juros do cartão", r"juros\b"),
    ("Multa por atraso", r"multa\b"),
    ("Anuidade do cartão", rf"{_ANUIDADE}\b"),
    ("Encargos do cartão", r"(encargos?|mora)\b"),
)


def fee(text: str) -> str | None:
    """What the bank charges for itself, as people call it. A shop may have the word in its name, but not in front."""
    said = re.sub(rf"^((({_BACK})( de| do| da)?|{_DISCOUNT}) )+", "", _said(text))
    return next((name for name, pattern in _FEES if re.match(pattern, said)), None)


# --- parcelas ------------------------------------------------------------------------------------------------

_NAMED = re.compile(r"parc(?:ela)?\.?\s*(\d{1,2})\s*(?:/|de)\s*(\d{1,2})(?!\d)", re.IGNORECASE)
_BARE = re.compile(r"(?<![\d/.,])(\d{1,2})/(\d{1,2})(?![\d/])")


def parcela(text: str, days: Sequence[tuple[int, int]] = ()) -> tuple[int, int] | None:
    """(3, 10) of "LOJA AZUL 03/10". `days`: the ones it may name, as (5, 11), when nothing but "05/11" is there. What the bank charges for itself is none: the yearly
    fee is divided too, and is charged month by month."""
    if fee(text) is not None or re.search(rf"\b({_ANUIDADE}|mensalidade)\b", _said(text)):
        return None
    found = _NAMED.search(text) or next(
        (
            one
            for one in reversed(list(_BARE.finditer(text)))
            if (int(one[1]), int(one[2])) not in days
        ),
        None,
    )
    if found is None:
        return None
    number, of = int(found[1]), int(found[2])
    return (number, of) if 1 <= number <= of and of > 1 else None


def paid_ahead(text: str) -> bool:
    """Is it parcelas that were still to come, charged at once? A payment made before its day is another thing."""
    said = _said(text)
    return re.search(r"\b(antecip\w*|adiantamento)\b", said) is not None and not pays(text)


def without_parcela(text: str) -> str:
    """The same words in every month."""
    if parcela(text) is None:
        return text
    shorter = _NAMED.sub(" ", text) if _NAMED.search(text) else _BARE.sub(" ", text)
    return " ".join(re.sub(r"\(\s*\)", " ", shorter).split()).strip(" -–,;")


# --- which card ------------------------------------------------------------------------------------------------

_CARD = re.compile(
    r"(?:[*xX•]{2,}[ .-]*|\bfinal(?: (?:do )?cart[ãa]o)?\b[^\d,;|]{0,5}|\bcart[ãa]o\b[^\d,;|]{0,12})(\d{4})(?![\d*xX•/.,]|[ .-]?[*xX•]{2})",
    re.IGNORECASE,
)


def digits_in(line: str) -> str | None:
    """The last four digits of the card that a line names: the heading of a block, a cell, or the line of a purchase."""
    if found := _CARD.search(line):
        return found[1]
    # "ANA SOUZA ;;; 1234", over the purchases of that card.
    cells = [cell.strip() for cell in re.split(r"[;|]", line) if cell.strip()]
    if len(cells) == 2 and re.fullmatch(r"\d{4}", cells[1]) and not re.search(r"\d", cells[0]):
        who = _said(cells[0]).split()
        if len(who) >= 2 and not {"fatura", "ano", "agencia", "conta", "total"} & set(who):
            return cells[1]
    return None


def is_heading(line: str) -> bool:
    """Is the card that a line names the one of what comes after it? The total of a block closes it."""
    return re.match(r"(sub)?total\b", _said(line)) is None and not (
        printed.begins_with_day(line) and printed.amounts(line)
    )


_EXCHANGE = re.compile(
    r"(cotacao|conversao|taxa de cambio)\b.*|(us|usd|eur|gbp) [\d ]+|(us|usd|eur|gbp|brl)?[\d ]*(dolar(es)?( americanos?| dos eua)?|euros?|libras?|usd|eur|gbp|brl)( [\d ]+| r| brl| us| usd)*"
)


def about_the_exchange(line: str) -> bool:
    """A line under a purchase abroad, with what it cost there or the rate: it names nobody."""
    return _EXCHANGE.fullmatch(_said(line)) is not None


_OPEN = re.compile(
    r"\bfatura (em )?aberta?\b|\bfatura (parcial|atual)\b|\bfatura ainda nao fechou\b"
)


def says_open(lines: Sequence[str]) -> bool:
    return any(_OPEN.search(_said(line)) for line in lines)
