"""Brazilian money parsing and formatting, and the small text transforms shared across the bot."""

from __future__ import annotations

import html
import re
import unicodedata
from collections.abc import Iterable
from decimal import ROUND_HALF_UP, Decimal, InvalidOperation

from .models import Member

_CENT = Decimal("0.01")
_CURRENCY_SYMBOLS = {"BRL": "R$", "USD": "US$", "EUR": "€"}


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


def mention_html(member: Member) -> str:
    """Markup that notifies the member: @username, or a user link when they have none."""
    if member.username:
        return f"@{member.username}"
    return f'<a href="tg://user?id={member.telegram_id}">{html.escape(member.name)}</a>'


def mention_handle(member: Member) -> str:
    """What the model is told to write to notify this member."""
    return f"@{member.username}" if member.username else f"@{member.name.split()[0]}"


def apply_mentions(text: str, members: Iterable[Member]) -> str:
    """Replace "@Name" written by the model with markup that really notifies the member."""
    for member in members:
        if member.username:
            continue  # a plain @username already notifies
        first = re.escape(member.name.split()[0])
        text = re.sub(
            rf"(?<![\w@])@{first}\b", lambda _m, m=member: mention_html(m), text, flags=re.I
        )
    return text
