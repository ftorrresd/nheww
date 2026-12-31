"""An extrato in one form, whatever file it came in: what is said once of all of it, and its movimentos. A reader
(ofx.py) makes one, and all that comes after knows no other.

A movimento is what the bank says happened: a day, an amount with its sign (what went out is below zero), and the
bank's words. A row with a balance is none, however much it looks like one: `balance` tells.

**The fatura of a cartão is one too**, with the signs of a conta that is in debt: a purchase is below zero, a payment and an estorno are above it,
`opening` is what was owed before and `closing` the total, both below zero.

**What is not in it.** Of a CPF in the bank's words only the middle is left, as banks print it themselves, and of
the number of a conta or a card the last four digits (`masked`). So nothing that is made of an extrato has more: the database,
the page, what the model reads. The number of its own conta is in `number`, by which the conta is found (contas.py),
and is kept nowhere.
"""

from __future__ import annotations

import re
from collections.abc import Mapping, Sequence
from dataclasses import asdict, dataclass
from datetime import date
from typing import Any, Literal

from . import banks
from .text import fmt_cents, normalize

MOST = 5000  # movimentos of one file: years of a busy conta
SHOWN = 1000  # of them to the model, when somebody asks about the file


@dataclass(frozen=True)
class Movimento:
    day: date  # as the bank writes it, of no time zone
    cents: int  # never 0; below it, money that went out
    text: str
    lines: tuple[int, ...] = ()  # where in the file: from 1
    parcela: tuple[int, int] | None = None  # 2 of 10
    digits: str | None = None  # the last four of the card it was made with
    key: str | None = None  # the bank's own name for it, which banks repeat and give to another one


@dataclass(frozen=True)
class Extrato:
    of: Literal["conta", "cartao"]
    code: str  # of the bank, at the Central Bank: "260"; "" when the file has none
    bank: str  # what the file calls it, which may be ""
    first: date
    last: date  # nothing after it is in the extrato
    movimentos: tuple[Movimento, ...]
    agency: str = ""
    number: str = ""
    holder: str = ""
    opening: int | None = None  # the balance before the first movimento, in cents
    closing: int | None = None  # and after the last one
    closes: date | None = None  # of a cartão
    due: date | None = None
    open: bool = False  # a fatura that is not closed yet
    currency: str = "BRL"
    unread: int = 0  # rows that have no day or no amount that can be read
    kind: str = ""  # of the conta, as contas.Kind; "" when the file does not say
    made: date | None = None  # when the bank made the file: that day is not whole in it

    @property
    def bank_name(self) -> str:
        """As people call it. Of two banks with one code, only its name tells which."""
        of_code = banks.of_code(self.code)
        return of_code[0] if len(of_code) == 1 else banks.known(self.bank) or self.bank

    @property
    def ends(self) -> str:
        """The last four digits of its number, or "" when that would be all of it."""
        return last_four(self.number)

    def kept(self) -> dict[str, Any]:
        """As JSON."""
        return _as_text(asdict(self))

    @classmethod
    def of_kept(cls, kept: Mapping[str, Any]) -> Extrato:
        def day(value: str | None) -> date | None:
            return date.fromisoformat(value) if value else None

        movimentos = tuple(
            Movimento(
                **dict(one)
                | {
                    "day": day(one["day"]),
                    "lines": tuple(one["lines"]),
                    "parcela": tuple(one["parcela"]) if one["parcela"] else None,
                }
            )
            for one in kept["movimentos"]
        )
        days = {name: day(kept[name]) for name in ("first", "last", "closes", "due", "made")}
        return cls(**dict(kept) | days | {"movimentos": movimentos})

    def in_words(self) -> str:
        """For the model, when somebody asks about the file: it adds nothing up by itself."""
        which = "cartão de crédito" if self.of == "cartao" else "conta"
        head = [self.bank_name, f"{which} final {self.ends}" if self.ends else which]
        out = [f"{', '.join(filter(None, head))}, de {self.first:%d/%m/%Y} a {self.last:%d/%m/%Y}"]
        if self.currency != "BRL":
            out[0] += f", em {self.currency}"
        for said, there in (
            (
                "Entrou" if self.of == "conta" else "Pagamentos e estornos",
                [one.cents for one in self.movimentos if one.cents > 0],
            ),
            (
                "Saiu" if self.of == "conta" else "Compras e encargos",
                [-one.cents for one in self.movimentos if one.cents < 0],
            ),
        ):
            out.append(f"{said}: {fmt_cents(sum(there))}, em {len(there)} movimentações")
        if self.opening is not None:
            was = "Saldo no começo" if self.of == "conta" else "Fatura anterior"
            out.append(f"{was}: {fmt_cents(self.opening if self.of == 'conta' else -self.opening)}")
        if self.closing is not None:
            now = "Saldo no fim" if self.of == "conta" else "Total da fatura"
            out.append(f"{now}: {fmt_cents(self.closing if self.of == 'conta' else -self.closing)}")
        for one in self.movimentos[:SHOWN]:
            sign = "+" if one.cents > 0 else ""
            out.append(f"{one.day:%d/%m/%Y} | {sign}{fmt_cents(one.cents)} | {one.text}")
        if (more := len(self.movimentos) - SHOWN) > 0:
            out.append(f"E mais {more} movimentações, que não estão aqui.")
        return "\n".join(out)


def _as_text(value: Any) -> Any:
    if isinstance(value, dict):
        return {name: _as_text(one) for name, one in value.items()}
    if isinstance(value, list | tuple):
        return [_as_text(one) for one in value]
    return value.isoformat() if isinstance(value, date) else value


# --- rows that are no movimentos ---------------------------------------------------------------------

# Whole: "SALDO PAGAMENTO COLABORADORES" is a payment.
_BALANCE = re.compile(
    r"(saldo|s a l d o)"
    r"( (anterior|inicial|final|atual|parcial|total|disponivel|bloqueado|dia|em|na|no|do|da|conta|corrente|periodo|mes))*"
    r"( \d[\d /]*)?"
)
_BEFORE = re.compile(r"saldo (anterior|inicial)\b.*")


def balance(text: str) -> Literal["before", "other"] | None:
    """Is this row a balance: the one `before` the first movimento, or any `other`?"""
    said = " ".join(re.sub(r"[^a-z0-9/]+", " ", normalize(text)).split())
    if not _BALANCE.fullmatch(said):
        return None
    return "before" if _BEFORE.fullmatch(said) else "other"


# --- what is of nobody else's business -----------------------------------------------------------------

_CPF = re.compile(r"(?<![\d.])\d{3}\.(\d{3})\.(\d{3})-\d{2}(?!\d)")
# In any other way, and with zeros before it. What comes next may be a day: "123456789 10/12". The CNPJ of Banco do Brasil ends as a CPF does.
_BARE = re.compile(
    r"(?<![\d./-])(?!00000000000191(?!\d))0{0,3}(?:(\d{11})|(\d{9})[-/ ](\d{2})|(\d{3})(?P<mark>[. ])(\d{3})(?P=mark)(\d{3})[-/. ]?(\d{2}))(?!\d|[/,.]\d)"
)
# After the word it is one whatever its last digits are, also without the zero that a spreadsheet took.
_SAID_CPF = re.compile(
    rf"(\bcpf(?:/cnpj)?\W{{0,3}})(?:{_BARE.pattern}|(\d{{10}})(?!\d))", re.IGNORECASE
)
# Its amount and its day may stand after the word too: "Conta de luz 45,90", "Conta 05/03", "Conta 05.11".
_CONTA = re.compile(
    r"\b((?:conta|cta)(?:[ -]corrente|[ -]c/c|[ -]poupan[cç]a|[ -]pagamento|[ -]sal[aá]rio)?|c/c|c/p|cc|poupan[cç]a(?=[^\w]{0,3}[\d.]+-[\dx]\b))"
    r"((?:\s|[:;|.]|n[º°o]\.?)*)(?!\d\d\.\d\d(?:\.\d{2,4})?(?![\d.-]))(\d[\d.]{3,}(?:-[\dxX])?)(?![\d,/])",
    re.IGNORECASE,
)
# "TED 260 0001 1234567-8": the bank, the agência and the number, without a word for any of them.
_SENT_TO = re.compile(
    r"\b((?:ted|doc|tef|transf\w*)\b[^\d,]{0,20}(?:\d{3} )?\d{4} )(\d[\d.]{3,}-[\dx])(?![\w,/])",
    re.IGNORECASE,
)


# Of a card: "5364 12** **** 1234", and the whole number.
_CARD = re.compile(
    r"(?<![\d•])(?!\d{4,6} •••\d)\d{4,6}(?:[ .-]?\d{0,2}[*xX•]{2,})+(?:[ .-]?\d{0,2}[*xX•]*)*?[ .-]?(\d{4})(?!\d)"
)
_WHOLE_CARD = re.compile(r"(?<![\d.,/-])(\d{4})([ .-]?)(\d{4})\2(\d{4})\2(\d{4})(?![\d,/-])")


def _is_card(digits: str) -> bool:
    """By its check digit, and the first one, which is of a brand."""
    twice = (int(one) * (1 + (n + 1) % 2) for n, one in enumerate(digits))
    return digits[0] in "23456" and sum(n - 9 if n > 9 else n for n in twice) % 10 == 0


def masked(text: str) -> str:
    text = _CARD.sub(r"•••• \1", text)
    text = _WHOLE_CARD.sub(
        lambda found: (
            f"•••• {found[5]}" if _is_card(found[1] + found[3] + found[4] + found[5]) else found[0]
        ),
        text,
    )
    text = _CPF.sub(r"•••.\1.\2-••", text)
    text = _SAID_CPF.sub(lambda found: found[1] + _middle(found.groups()[1:]), text)
    text = _BARE.sub(
        lambda found: _middle(found.groups()) if _is_cpf(_digits(found.groups())) else found[0],
        text,
    )
    text = _SENT_TO.sub(lambda found: f"{found[1]}•••{last_four(found[2])}", text)
    return _CONTA.sub(lambda found: f"{found[1]}{found[2]}•••{last_four(found[3])}", text)


def _digits(parts: Sequence[str | None]) -> str:
    return "".join(one for one in parts if one and one.isdigit()).zfill(11)


def _middle(parts: Sequence[str | None]) -> str:
    """What is left of a CPF."""
    digits = _digits(parts)
    return f"•••.{digits[3:6]}.{digits[6:9]}-••"


def last_four(number: str) -> str:
    plain = re.sub(r"[^0-9a-z]", "", number.casefold()).lstrip("0")
    return plain[-4:].upper() if len(plain) > 4 else ""


def _is_cpf(digits: str) -> bool:
    """By its two check digits: any other eleven are a telephone, or the number of a paper."""
    if len(set(digits)) == 1:
        return False
    for length in (9, 10):
        total = sum(
            int(one) * weight for one, weight in zip(digits, range(length + 1, 1, -1), strict=False)
        )
        if int(digits[length]) != total * 10 % 11 % 10:
            return False
    return True
