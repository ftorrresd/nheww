"""OFX, in which banks and cards export a statement for finance programs: each of its transactions is a row of
a table (tables.py). There are two forms of it, an older one that closes only the tags that hold others, and one
that is XML. Banks take liberties with both, so it is read tag by tag, and one that is damaged as far as it goes.
This runs in the process of apart.py.
"""

from __future__ import annotations

import html
import re
from collections.abc import Iterator
from decimal import Decimal, InvalidOperation

from .tables import Table
from .text import fmt_cents

HEADING = ("Data", "Valor", "Tipo", "Descrição", "Conta")

_TAG = re.compile(r"<(/?)([A-Za-z0-9._]+)[^<>]*>([^<]*)")
_CDATA = re.compile(r"<!\[CDATA\[(.*?)\]\]>", re.DOTALL)
_WHEN = re.compile(
    r"(\d{4})(\d\d)(\d\d)(?:(\d\d)(\d\d)(?:\d\d(?:\.\d*)?)?)?\s*(?:\[([+-]?\d{1,2})\b.*)?"
)
_ACCOUNTS = {
    "CHECKING": "corrente",
    "SAVINGS": "poupança",
    "CREDITLINE": "limite de crédito",
    "MONEYMRKT": "investimento",
}


def is_ofx(text: str) -> bool:
    """One with a transaction in it that can be read. Any other is a text like the others. So is one with
    trades of investments, which are no transactions here: none of it may go unread in silence."""
    return (
        re.search(r"<OFX\b", text[:10_000], re.IGNORECASE) is not None
        and re.search(r"<INVTRAN>", text, re.IGNORECASE) is None
        and (next(_transactions(text), None) is not None or _is_cut_in_the_first(text))
    )


def _is_cut_in_the_first(text: str) -> bool:
    """Of a text it would be an amount like any other."""
    return is_cut(text) and re.search(r"<STMTTRN>\s*<", text, re.IGNORECASE) is not None


def is_cut(text: str) -> bool:
    """Did it not arrive whole? Then its last transaction may be a part of one."""
    return re.search(r"</OFX\b", text, re.IGNORECASE) is None


def ofx_table(text: str) -> Table:
    """Its rows are counted from the first transaction: many of these files are a single line."""
    rows = (({"row": number}, cells) for number, cells in enumerate(_transactions(text), start=1))
    return Table(rows, HEADING)


def _transactions(text: str) -> Iterator[list[str]]:
    """The whole ones. One that nothing closes ends where the next begins, or with the file, unless that was cut."""
    about = {"bank": "", "account": "", "currency": ""}
    said: dict[str, str] | None = None  # what the transaction that is being read says
    exchanged = False  # is this about the currency of its amount, and not the one it was before?
    text = _CDATA.sub(lambda found: html.escape(found[1]), text)
    for closing, tag, value in _TAG.findall(text):
        tag, value = tag.upper(), html.unescape(value).strip()
        if tag == "STMTTRN" or (closing and tag == "BANKTRANLIST"):
            if said:
                yield _cells(said, about)
            said = None if closing else {}
        elif tag in ("CURRENCY", "ORIGCURRENCY"):
            exchanged = tag == "CURRENCY" and not closing
        elif closing:
            continue
        elif said is not None:
            if value and (tag != "CURSYM" or exchanged):
                said.setdefault(tag, value)
        elif tag == "ORG":
            about["bank"] = value
        elif tag in ("STMTRS", "CCSTMTRS"):
            about["account"] = "cartão de crédito" if tag == "CCSTMTRS" else ""
        elif tag == "ACCTTYPE":
            about["account"] = _ACCOUNTS.get(value.upper(), value)
        elif tag == "CURDEF":
            about["currency"] = value.upper()
    if said and not is_cut(text):
        yield _cells(said, about)


def _cells(said: dict[str, str], about: dict[str, str]) -> list[str]:
    name, memo = said.get("NAME", ""), said.get("MEMO", "")
    what = memo if name in memo else name if memo in name else f"{name}, {memo}"
    currency = said.get("CURSYM", about["currency"]).upper()
    amount = _amount(said.get("TRNAMT", ""))
    return [
        _when(said.get("DTPOSTED") or said.get("DTUSER", "")),
        amount if currency in ("", "BRL") or not amount else f"{amount} {currency}",
        said.get("TRNTYPE", ""),
        what,
        ", ".join(filter(None, (about["account"], about["bank"]))),
    ]


def _when(value: str) -> str:
    """20261202143310[-3:BRT] -> "02/12/2026 14:33 -03:00". What is no day stays as it is."""
    found = _WHEN.fullmatch(value)
    if found is None:
        return value
    year, month, day, hour, minute, zone = found.groups()
    shown = f"{day}/{month}/{year}"
    if hour:
        shown += f" {hour}:{minute}" + (f" {int(zone):+03d}:00" if zone else "")
    return shown


def _amount(value: str) -> str:
    """-1234.56, and -1234,56 or -1.234,56 as some banks have it -> "-1.234,56". The last mark is that of the cents."""
    whole, mark, cents = re.sub(r"\s", "", value).replace(",", ".").rpartition(".")
    number = f"{whole.replace('.', '')}.{cents}" if mark else cents
    try:
        in_cents = Decimal(number) * 100
        return fmt_cents(int(in_cents)) if in_cents == int(in_cents) else value
    except (InvalidOperation, ValueError, OverflowError):
        return value
