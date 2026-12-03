"""Brazilian money parsing and formatting, and the small text transforms shared across the bot."""

from __future__ import annotations

import html
import re
import unicodedata
from collections.abc import Mapping, Sequence
from datetime import date
from decimal import ROUND_HALF_UP, Decimal, InvalidOperation
from typing import Any

_CENT = Decimal("0.01")
_CURRENCY_SYMBOLS = {"BRL": "R$", "USD": "US$", "EUR": "€"}
# Payment methods as people call them (pt-BR). "unknown" has no name: it is simply left out.
METHOD_NAMES = {
    "pix": "Pix",
    "ted": "TED",
    "bank_transfer": "transferência",
    "credit_card": "crédito",
    "debit_card": "débito",
    "cash": "dinheiro",
    "boleto": "boleto",
    "direct_debit": "débito automático",
    "voucher": "vale",
    "other": "outro meio",
}


def normalize(text: str) -> str:
    """Lowercase, accent-free, single-spaced: the form used for search and category slugs."""
    decomposed = unicodedata.normalize("NFKD", text)
    stripped = "".join(ch for ch in decomposed if not unicodedata.combining(ch))
    return " ".join(stripped.lower().split())


def parse_amount(value: object) -> Decimal:
    """Turn 45, 45.9, "45,90", "R$ 1.234,56" or "1,234.56" into a positive Decimal with cents."""
    if isinstance(value, bool):
        raise ValueError("invalid amount")
    if isinstance(value, int | float | Decimal):
        number = Decimal(str(value))
    elif isinstance(value, str):
        raw = re.sub(r"[^\d.,-]", "", value)
        if "," in raw and "." in raw:
            # The separator that comes last is the decimal one.
            decimal_sep = "," if raw.rfind(",") > raw.rfind(".") else "."
            raw = raw.replace("." if decimal_sep == "," else ",", "").replace(decimal_sep, ".")
        elif "," in raw:
            raw = raw.replace(",", ".")
        elif re.fullmatch(r"-?\d{1,3}(\.\d{3})+", raw):
            raw = raw.replace(".", "")  # "1.234" in pt-BR is one thousand...
        try:
            number = Decimal(raw)
        except InvalidOperation as exc:
            raise ValueError(f"invalid amount: {value!r}") from exc
    else:
        raise ValueError(f"invalid amount: {value!r}")
    if not number.is_finite():
        raise ValueError("invalid amount")
    number = number.quantize(_CENT, rounding=ROUND_HALF_UP)
    if number <= 0:
        raise ValueError("the amount must be greater than zero")
    return number


def fmt_money(amount: Decimal | int | float | str, currency: str = "BRL") -> str:
    """Decimal('1234.5') -> 'R$ 1.234,50'."""
    number = Decimal(str(amount)).quantize(_CENT, rounding=ROUND_HALF_UP)
    sign = "-" if number < 0 else ""
    whole, cents = f"{abs(number):,.2f}".split(".")
    symbol = _CURRENCY_SYMBOLS.get(currency, currency)
    return f"{sign}{symbol} {whole.replace(',', '.')},{cents}"


# --- Telegram HTML -------------------------------------------------------------------------------

_ALLOWED_TAGS = "b|strong|i|em|u|s|code|pre"
_TAG_RE = re.compile(rf"<(/?)({_ALLOWED_TAGS})>")


def to_telegram_html(text: str) -> str:
    """Make model output safe for Telegram's HTML mode.

    Everything is escaped except the few formatting tags Telegram supports; stray Markdown
    (which models fall back to) is converted. If the tags do not nest properly the formatting
    is dropped, because Telegram rejects the whole message otherwise.
    """
    out = html.escape(text.strip(), quote=False)
    out = re.sub(rf"&lt;(/?)({_ALLOWED_TAGS})&gt;", r"<\1\2>", out)
    # Entities the model already wrote ("&amp;", "&lt;") must not be escaped a second time.
    out = re.sub(r"&amp;(amp|lt|gt|quot|#\d{1,7});", r"&\1;", out)
    out = re.sub(r"\*\*(.+?)\*\*", r"<b>\1</b>", out)
    out = re.sub(r"(?m)^#{1,6}\s+(.+)$", r"<b>\1</b>", out)
    return out if _balanced(out) else strip_tags(out)


def _balanced(text: str) -> bool:
    stack: list[str] = []
    for closing, tag in _TAG_RE.findall(text):
        if not closing:
            stack.append(tag)
        elif not stack or stack.pop() != tag:
            return False
    return not stack


def strip_tags(text: str) -> str:
    """Remove formatting tags, keeping the (still escaped) text."""
    return re.sub(r"</?[a-zA-Z][^>]*>", "", text)


def to_plain(text: str) -> str:
    """Telegram HTML -> plain text, for the fallback when Telegram refuses the markup."""
    return html.unescape(strip_tags(text))


# --- the card of an entry ------------------------------------------------------------------------

# An entry as its person reads it whenever it is recorded, changed or asked about: always these
# six lines, in this order. The first label says which way the money went, so the card also
# tells an expense from an income.
PARTY_LABELS = {"expense": "Pago a", "income": "Recebido de", "transfer": "Transferido para"}
PARTY_LABEL = "Contraparte"  # while the kind itself is not known
AMOUNT_LABEL = "Valor"
DATE_LABEL = "Data"
CATEGORY_LABEL = "Categoria"
METHOD_LABEL = "Forma de pagamento"
NUMBER_LABEL = "Lançamento"
TO_BE_GIVEN = "<i>a informar</i>"  # the person is being asked for it
METHOD_NOT_GIVEN = "<i>não informada</i>"  # recorded without it
NOT_RECORDED = "<i>ainda não registrado</i>"


def fmt_day(day: date | str) -> str:
    """date(2026, 12, 1) or "2026-12-01" -> "01/12/2026"."""
    if isinstance(day, str):
        day = date.fromisoformat(day[:10])
    return f"{day:%d/%m/%Y}"


def entry_card(entry: Mapping[str, Any]) -> str:
    """The six lines of an entry, as Telegram HTML.

    `entry` is an entry as the store gives it, or what is known so far of one that cannot be
    recorded yet (no `id`): then any of kind, amount, counterparty, category and method may be
    missing, and each missing one is shown as still to be given. `date` is the day it happened.
    """

    def shown(value: Any) -> str:
        return f"<b>{html.escape(str(value), quote=False)}</b>" if value else TO_BE_GIVEN

    recorded = entry.get("id") is not None
    amount = entry.get("amount")
    method = METHOD_NAMES.get(entry.get("method") or "")
    if method:
        method = method[0].upper() + method[1:]
        if (entry.get("installments") or 0) > 1:
            method += f" em {entry['installments']}x"
    lines = (
        (PARTY_LABELS.get(entry.get("kind") or "", PARTY_LABEL), shown(entry.get("counterparty"))),
        (
            AMOUNT_LABEL,
            shown(fmt_money(amount, entry.get("currency") or "BRL") if amount is not None else ""),
        ),
        (DATE_LABEL, shown(fmt_day(entry["date"]) if entry.get("date") else "")),
        (CATEGORY_LABEL, shown(entry.get("category"))),
        (METHOD_LABEL, shown(method) if method or not recorded else METHOD_NOT_GIVEN),
        (NUMBER_LABEL, f"<b>#{entry['id']}</b>" if recorded else NOT_RECORDED),
    )
    return "\n".join(f"• {label}: {value}" for label, value in lines)


def with_cards(body: str, cards: Sequence[str]) -> str:
    """A reply (Telegram HTML) with the cards of the entries it is about: under its first
    paragraph, with the rest of the reply below them. When that paragraph leaves a tag open
    (a <pre> that goes on), the cards go after the whole reply instead."""
    body = body.strip()
    if not cards:
        return body
    first, _, rest = body.partition("\n\n")
    if not _balanced(first):
        first, rest = body, ""
    return "\n\n".join(part for part in (first, "\n\n".join(cards), rest.strip()) if part)


def split_message(text: str, limit: int = 3900) -> list[str]:
    """Split on paragraph (then line) boundaries so each part fits in one Telegram message."""
    parts: list[str] = []
    rest = text.strip()
    while len(rest) > limit:
        cut = rest.rfind("\n\n", 0, limit)
        if cut < limit // 2:
            cut = rest.rfind("\n", 0, limit)
        if cut < limit // 2:
            cut = limit
        chunk, rest = rest[:cut].rstrip(), rest[cut:].lstrip()
        parts.append(chunk if _balanced(chunk) else strip_tags(chunk))
    if rest:
        parts.append(rest if _balanced(rest) else strip_tags(rest))
    return parts
