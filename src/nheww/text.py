"""Brazilian money parsing and formatting, and the small text transforms shared across the
program."""

from __future__ import annotations

import html
import json
import re
import unicodedata
from collections.abc import Collection, Mapping, Sequence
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


def method_shown(entry: Mapping[str, Any]) -> str | None:
    """ "Crédito em 3x de R$ 100,00", "Crédito, parcela 2 de 10"; None when nobody said how it was
    paid."""
    method, times = METHOD_NAMES.get(entry.get("method") or ""), parcelas_shown(entry)
    if method and times:
        method += f" {times}" if times.startswith("em ") else f", {times}"
    said = method or times
    return said[0].upper() + said[1:] if said else None


def _in_runs(numbers: Collection[int]) -> str:
    """[1, 2, 3, 5] -> "1 a 3 e 5"."""
    runs: list[list[int]] = []
    for number in sorted(numbers):
        if runs and number == runs[-1][-1] + 1:
            runs[-1].append(number)
        else:
            runs.append([number])
    parts = []
    for run in runs:
        parts += [f"{run[0]} a {run[-1]}"] if len(run) > 2 else [str(number) for number in run]
    return listed(parts)


def parcelas_shown(entry: Mapping[str, Any]) -> str | None:
    """ "parcela 2 de 10", "em 10x de R$ 300,00", "parcelas 7 a 10 de 10, de R$ 300,00": of an entry
    of the store, or of what is known of one. None when it is not in parcelas."""
    count = entry.get("installments") or 0
    if count < 2:
        return None
    if entry.get("installment"):
        return f"parcela {entry['installment']} de {count}"
    each = f" de {fmt_money(entry['each'])}" if entry.get("each") else ""
    recorded = entry.get("recorded")
    if recorded is None and entry.get("installments_left"):
        recorded = range(count - entry["installments_left"] + 1, count + 1)
    if recorded is None or len(recorded) == count:
        return f"em {count}x{each}"
    one = len(recorded) == 1
    which = f"parcela{'' if one else 's'} {_in_runs(recorded)} de {count}"
    return which + (f",{each}" if each and not one else "")


def listed(names: Sequence[str]) -> str:
    """ "Ana, Bruno e Caio"."""
    return " e ".join([", ".join(names[:-1]), names[-1]]) if len(names) > 1 else "".join(names)


def before_and_after(changes: Collection[tuple[str, str, str]]) -> str:
    """ "Limite: antes R$ 800,00, agora R$ 900,00." for each (what, before, after) that is another now."""
    return " ".join(
        f"{what}: antes {before}, agora {after}."
        for what, before, after in changes
        if before != after
    )


def called(what: str, name: str) -> str:
    """ "conta Reserva", and "Conta da Ana", which says already what it is."""
    return name if normalize(name).split()[:1] == [normalize(what)] else f"{what} {name}"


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


# "1.234,56", "1234,5", "1.234", "R$ 45" and "45.90". What a tool may be sent is wider, because
# the model writes numbers; of what a person typed nothing is guessed.
_TYPED_AMOUNT = re.compile(
    r"(R\$\s*)?(\d{1,3}(\.\d{3}){1,3}(,\d{1,2})?|\d{1,10}([.,]\d{1,2})?)", re.I | re.ASCII
)


def amount_error(typed: str) -> str | None:
    """What is wrong with an amount as a person typed it."""
    if not _TYPED_AMOUNT.fullmatch(typed):
        return "Escreva o valor assim: 1.234,56."
    if Decimal(re.sub(r"\D", "", typed)) == 0:
        return "O valor precisa ser maior que zero."
    return None


def fmt_money(amount: Decimal | int | float | str, currency: str = "BRL") -> str:
    """Decimal('1234.5') -> 'R$ 1.234,50'."""
    number = Decimal(str(amount)).quantize(_CENT, rounding=ROUND_HALF_UP)
    sign = "-" if number < 0 else ""
    whole, cents = f"{abs(number):,.2f}".split(".")
    symbol = _CURRENCY_SYMBOLS.get(currency, currency)
    return f"{sign}{symbol} {whole.replace(',', '.')},{cents}"


def amount_shown(entry: Mapping[str, Any]) -> str:
    """The amount of an entry, or of what is known of one, with the word that an estorno needs to be
    told from a purchase: "R$ 200,00 de estorno"."""
    amount = fmt_money(entry["amount"], entry.get("currency") or "BRL")
    return f"{amount} de estorno" if entry.get("kind") == "refund" else amount


def fmt_cents(cents: int) -> str:
    """-123456 -> "-1.234,56", from whole cents."""
    whole = f"{abs(cents) // 100:,}".replace(",", ".")
    return f"{'-' if cents < 0 else ''}{whole},{abs(cents) % 100:02d}"


def in_reais(cents: int) -> Decimal:
    """-123456 -> 1234.56: how much it is, whichever way it went."""
    return Decimal(abs(cents)) / 100


def shortened(text: str, longest: int = 80) -> str:
    """On one line, and cut when it is long."""
    line = " ".join(text.split())
    return line if len(line) <= longest else line[: longest - 1].rstrip() + "…"


# --- text from outside, in what the model reads -------------------------------------------------

# Whatever people, their files or the database hold is written in one of these two ways, so that
# it can never look like something the program wrote: a heading, a speaker, a mark, a separator.


def quoted(text: str) -> str:
    """In the middle of a line: one JSON string, which no quote or line break in it can end."""
    # JSON leaves these three as they are, and they break lines too.
    return re.sub(
        "[\x85\u2028\u2029]",
        lambda found: f"\\u{ord(found[0]):04x}",
        json.dumps(text, ensure_ascii=False),
    )


def barred(text: str, indent: str = "") -> list[str]:
    """In lines of its own, each beginning with a bar. No line of the program's does."""
    return [f"{indent}| {line}" if line else f"{indent}|" for line in text.splitlines()]


# --- light HTML -------------------------------------------------------------------------------

_ALLOWED_TAGS = "b|strong|i|em|u|s|code|pre"
_TAG_RE = re.compile(rf"<(/?)({_ALLOWED_TAGS})>")


def to_html(text: str) -> str:
    """Make model output safe to show: what nheww says in the conversa is this light HTML.

    Everything is escaped except a few formatting tags without attributes; stray Markdown
    (which models fall back to) is converted. If the tags do not nest properly the formatting
    is dropped, so that a tag left open never spills into what comes after the message.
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


def laid_out(text: str) -> tuple[str, list[tuple[int, int]]]:
    """Light HTML -> plain text, and which of its lines were in a <pre>: the first and the last of
    each, counted from 0. A block has lines of its own, also when they were not broken around it."""
    lines, blocks = [""], []
    for number, piece in enumerate(re.split(r"</?pre>", text)):
        plain = html.unescape(strip_tags(piece))
        if number % 2 == 0:  # outside
            if blocks and blocks[-1][1] == len(lines) - 1 and plain:
                if not plain.startswith("\n"):
                    lines.append("")
            first, *more = plain.split("\n")
            lines[-1] += first
            lines += more
            continue
        block = plain.strip("\n").split("\n")
        if not plain.strip():
            continue
        if lines[-1].strip():
            lines[-1] = lines[-1].rstrip()
            lines.append("")
        lines[-1:] = block
        blocks.append((len(lines) - len(block), len(lines) - 1))
    return "\n".join(lines), blocks


def to_plain(text: str) -> str:
    """Light HTML -> plain text."""
    return laid_out(text)[0]


def in_one_line(text: str) -> str:
    """Light HTML -> plain text on one line, with the rows of a table set apart. A minus that was
    lined up apart from its amount goes back to it, as in the app (web/src/tables.tsx)."""
    plain, blocks = laid_out(text)
    plain = re.sub(r"(R\$|US\$|€)[ \t]*([+\-−])[ \t]+(?=\d)", r"\1 \2", plain)
    plain = re.sub(r"([ \t]{2,}|\t)([+\-−]) (?=R\$|US\$|€)", r"\1\2", plain)
    lines = plain.split("\n")
    for first, last in blocks:
        rows = [line for line in lines[first : last + 1] if re.search(r"\w", line)]
        end = "." if any(line.strip() for line in lines[last + 1 :]) else ""
        lines[first : last + 1] = ["; ".join(rows) + end] + [""] * (last - first)
    return " ".join(" ".join(lines).split())


# The kinds of an entry, where one has to be named.
KINDS = {
    "expense": "Gasto",
    "income": "Receita",
    "transfer": "Transferência interna",  # and not "Transferência": that is a method
    "refund": "Estorno",
}

# --- the card of an entry ------------------------------------------------------------------------

# An entry where it has to be text: in what the model reads of the conversa, never on a screen. Always these
# six lines, in this order. The first label says which way the money went, so the card also
# tells an expense from an income.
PARTY_LABELS = {
    "expense": "Pago a",
    "income": "Recebido de",
    "transfer": "Transferido para",
    "refund": "Devolvido por",
}
PARTY_LABEL = "Contraparte"  # while the kind itself is not known
AMOUNT_LABEL = "Valor"
DATE_LABEL = "Data"
CATEGORY_LABEL = "Categoria"
METHOD_LABEL = "Forma de pagamento"
NUMBER_LABEL = "Lançamento"
TO_BE_GIVEN = "a informar"  # the person is being asked for it
METHOD_NOT_GIVEN = "não informada"  # recorded without it
WITHOUT_CATEGORY = "nenhuma"  # income or a transfer that none on the list fits
NOT_RECORDED = "ainda não registrado"


# How a day is written, as patterns: by people, and by programs ("02-12-2026", "02.12.26", "2026-12-02").
DAY_BY_PEOPLE = r"(?P<day>\d{1,2})/(?P<month>\d{1,2})(?:/(?:\d{4}|\d{2}))?"
DAY_BY_A_PROGRAM = (
    r"(?:\d{4}[/-](?P<month1>\d{1,2})[/-](?P<day1>\d{1,2})"
    r"|(?P<day2>\d{1,2})[.-](?P<month2>\d{1,2})[.-](?:\d{4}|\d{2}))"
)


def fmt_day(day: date | str) -> str:
    """date(2026, 12, 1) or "2026-12-01" -> "01/12/2026"."""
    if isinstance(day, str):
        day = date.fromisoformat(day[:10])
    return f"{day:%d/%m/%Y}"


MONTHS = (
    "janeiro", "fevereiro", "março", "abril", "maio", "junho", "julho",
    "agosto", "setembro", "outubro", "novembro", "dezembro",
)  # fmt: skip


def day_in_words(day: date, today: date) -> str:
    """ "30 de novembro", with the year when it is not today's: for words that are read later, when
    "ontem" would be another day. The app has the same (dayName in web/src/periods.ts)."""
    year = "" if day.year == today.year else f" de {day.year}"
    return f"{day.day}{'º' if day.day == 1 else ''} de {MONTHS[day.month - 1]}{year}"


def entry_card(entry: Mapping[str, Any]) -> str:
    """The six lines of an entry.

    `entry` is an entry as the store gives it, or what is known so far of one that cannot be
    recorded yet (no `id`): then any of kind, amount, counterparty, categories and method may be
    missing, and each missing one is shown as still to be given. `date` is the day it happened.
    """

    def shown(value: Any) -> str:
        return str(value) if value else TO_BE_GIVEN

    recorded = entry.get("id") is not None
    amount = entry.get("amount")
    method = method_shown(entry)
    lines = (
        (PARTY_LABELS.get(entry.get("kind") or "", PARTY_LABEL), shown(entry.get("counterparty"))),
        (
            AMOUNT_LABEL,
            shown(fmt_money(amount, entry.get("currency") or "BRL") if amount is not None else ""),
        ),
        (
            DATE_LABEL,
            shown(fmt_day(entry["date"]) if entry.get("date") and not entry.get("days") else ""),
        ),
        (
            CATEGORY_LABEL,
            shown(", ".join(entry.get("categories") or ()))
            if entry.get("categories") or not recorded
            else WITHOUT_CATEGORY,
        ),
        (METHOD_LABEL, shown(method) if method or not recorded else METHOD_NOT_GIVEN),
        (NUMBER_LABEL, f"#{entry['id']}" if recorded else NOT_RECORDED),
    )
    return "\n".join(f"• {label}: {value}" for label, value in lines)
