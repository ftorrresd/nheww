"""OFX, in which banks export an extrato for finance programs, read into the one form of extrato.py. There are two
forms of it, an older one that closes only the tags that hold others, and one that is XML. Banks take liberties with
both, so it is read tag by tag. This runs in the process of apart.py.

What the banks write is known from their files, and taken as it is:
- The sign of an amount tells whether it came in or went out. The type (TRNTYPE) is often wrong.
- A day is the first eight digits. The hour and the time zone after it say more about the program than about the day.
- Balances come as transactions like the others (extrato.balance).
- When the file was made (DTSERVER) is nothing but zeros in some, or a day before what is in it: then it is not known.
- The balance at the end (LEDGERBAL) is of the day it says. When that is after the last day of the extrato it is
  not what the extrato ended with, and when it is before, the extrato goes no further.
"""

from __future__ import annotations

import html
import re
from collections.abc import Iterator
from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal, InvalidOperation

from . import banks, cardfile
from .extrato import Extrato, Movimento, balance, masked

_TAG = re.compile(r"<(/?)([A-Za-z0-9._]+)[^<>]*>([^<]*)")
_CDATA = re.compile(r"<!\[CDATA\[(.*?)\]\]>", re.DOTALL)
KINDS = {"CHECKING": "checking", "SAVINGS": "savings"}
# In CURDEF, and it is the real: one bank writes it wrong.
_REAIS = {"", "BRL", "BRC", "R$", "986"}


def is_ofx(text: str) -> bool:
    """One with a transaction in it that can be read. Any other is a text like the others. So is one with
    trades of investments, which are no transactions here: none of it may go unread in silence."""
    return (
        re.search(r"<OFX\b", text[:10_000], re.IGNORECASE) is not None
        and re.search(r"<INVTRAN>", text, re.IGNORECASE) is None
        and (
            any(any(one.said) for one in _statements(text))
            or (is_cut(text) and re.search(r"<STMTTRN>\s*<", text, re.IGNORECASE) is not None)
        )
    )


def is_cut(text: str) -> bool:
    """Did it not arrive whole? Then nobody knows what is missing."""
    return re.search(r"</OFX\b", text, re.IGNORECASE) is None


def extratos(text: str) -> list[Extrato]:
    """One for each conta or cartão in the file that has a movimento. Most have one."""
    return [found for one in _statements(text) if (found := _extrato(one)) is not None]


@dataclass
class _Statement:
    card: bool
    org: str
    made: str = ""
    head: dict[str, str] = field(default_factory=dict)
    said: list[dict[str, str]] = field(default_factory=list)  # what each transaction says


def _statements(text: str) -> Iterator[_Statement]:
    """A transaction that nothing closes ends where the next begins."""
    org = made = ""
    now: _Statement | None = None
    said: dict[str, str] | None = None  # of the transaction that is being read
    exchanged = False  # is this about the currency of its amount, and not the one it was before?
    aside = False  # a balance that is not the one of the conta
    text = _CDATA.sub(lambda found: html.escape(found[1]), text)
    for closing, tag, value in _TAG.findall(text):
        tag, value = tag.upper(), html.unescape(value).strip()
        if tag in ("STMTRS", "CCSTMTRS"):
            if now is not None and not closing:
                yield now
            now, said = now if closing else _Statement(tag == "CCSTMTRS", org, made), None
            aside = False
        elif tag == "STMTTRN":
            said = None
            if not closing:
                now = now or _Statement(False, org, made)
                said = {}
                now.said.append(said)
        elif closing and tag == "BANKTRANLIST":
            said = None
        elif tag in ("CURRENCY", "ORIGCURRENCY"):
            exchanged = tag == "CURRENCY" and not closing
        elif tag in ("AVAILBAL", "BALLIST"):
            aside = not closing
        elif closing or not value:
            continue
        elif said is not None:
            if tag != "CURSYM" or exchanged:
                said.setdefault(tag, value)
        elif now is not None and not aside:
            now.head.setdefault(tag, value)
        elif tag == "ORG":
            org = value
        elif tag == "DTSERVER":
            made = value
    if now is not None:
        yield now


def _extrato(one: _Statement) -> Extrato | None:
    movimentos, days, opening, unread = [], [], None, 0
    for line, said in enumerate(one.said, start=1):
        text = _words(said)
        cents = _cents(said.get("TRNAMT", ""))
        if kind := balance(text):
            if kind == "before" and opening is None:
                opening = cents
            continue
        day = _day(said.get("DTPOSTED") or said.get("DTUSER", ""))
        abroad = said.get("CURSYM", "").upper() not in _REAIS
        if day is None or cents is None or abroad:
            unread += 1
            continue
        if cents == 0:
            continue
        days.append(day)
        key = said.get("FITID")
        movimentos.append(
            Movimento(day, cents, masked(text), (line,), key=masked(key) if key else None)
        )
    if not movimentos:
        return None
    first, last = _day(one.head.get("DTSTART", "")), _day(one.head.get("DTEND", ""))
    first, last = min(first or days[0], *days), last or max(days)
    closing, balance_of = _cents(one.head.get("BALAMT", "")), _day(one.head.get("DTASOF", ""))
    if closing is not None and balance_of is not None:
        if balance_of > last:
            closing = None
        else:
            last = balance_of
    last = max(last, *days)
    made = _day(one.made)
    code = re.sub(r"\D", "", one.head.get("BANKID", "")).lstrip("0")
    code = {"98": "33"}.get(code, code)  # as Santander once wrote it
    currency = one.head.get("CURDEF", "").upper()
    found = Extrato(
        of="cartao" if one.card else "conta",
        code=code.zfill(3) if code else banks.code_of(one.org),
        bank=one.org,
        first=first,
        last=last,
        movimentos=tuple(movimentos),
        agency=one.head.get("BRANCHID", ""),
        number=one.head.get("ACCTID", ""),
        opening=opening,
        closing=closing,
        currency="BRL" if currency in _REAIS else currency,
        unread=unread,
        kind=KINDS.get(one.head.get("ACCTTYPE", "").upper(), ""),
        made=made if made is not None and made >= max(days) else None,
    )
    return cardfile.of_ofx(found) if one.card else found


def _words(said: dict[str, str]) -> str:
    name, memo = said.get("NAME", ""), said.get("MEMO", "")
    both = memo if name in memo else name if memo in name else f"{name}, {memo}"
    return " ".join(both.split())


def _day(value: str) -> date | None:
    try:
        return date(int(value[:4]), int(value[4:6]), int(value[6:8]))
    except ValueError:
        return None


def _cents(value: str) -> int | None:
    """-1234.56, and -1234,56 or -1.234,56 as some banks have it. The last mark is that of the cents."""
    whole, mark, cents = re.sub(r"\s|R\$", "", value).replace(",", ".").rpartition(".")
    number = f"{whole.replace('.', '')}.{cents}" if mark else cents
    try:
        in_cents = Decimal(number) * 100
        return int(in_cents) if in_cents == int(in_cents) else None
    except (InvalidOperation, ValueError, OverflowError):
        return None
