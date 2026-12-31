"""The lançamentos of the full list as a file to download: XLSX, CSV or JSON (#100).

It has the lançamentos that `Money.search` finds with the same filters, however many of them are on the screen, by day from the first to the
last. It is made when somebody asks for it, of what the ledger has then, in a process of its own (download_file.py), and goes from
memory to who asked: nothing of it is kept.

Asked for one in the conversa, nheww puts a link there (tools.OfferDownload, #101). The words of it and what it asks for are
made here, of what the tool was given: the model writes neither."""

from __future__ import annotations

import json
from collections.abc import Sequence
from datetime import date
from typing import Any
from urllib.parse import quote

from . import filing
from .apart import run_apart
from .db import COUNTS, RECEIVED, SPENT, bound
from .download_file import SECONDS, Format
from .download_file import Wanted as Asked
from .money import Money, Period, Wanted
from .store import Store
from .text import METHOD_NAMES, MONTHS, fmt_day

KINDS_OF_FILE: dict[Format, str] = {
    "xlsx": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    "csv": "text/csv; charset=utf-8",
    "json": "application/json",
}

_NAMES: dict[Format, str] = {"xlsx": "planilha (XLSX)", "csv": "CSV", "json": "JSON"}
_COUNTED = {
    None: ("lançamento", "lançamentos"),
    "expense": ("gasto", "gastos"),
    "income": ("receita", "receitas"),
    "transfer": ("transferência interna", "transferências internas"),
    "refund": ("estorno", "estornos"),
}

_RECEIVED, _SPENT = (f"({one.format(amount='amount_cents')})" for one in (RECEIVED, SPENT))
# What is left of all of it is the sum of `effect`, with the rule that every figure has (db.py).
_SELECT = f"""
SELECT t.id, t.occurred_on AS date, substr(t.occurred_at, 12, 5) AS time, t.kind, t.amount_cents AS cents,
       t.description, p.name AS counterparty, {filing.names().replace(" [JSON]", "")}, t.method, k.name AS card,
       a.name AS account, b.name AS to_account, u.name AS person, t.parcela,
       CASE WHEN q.parcelas > 1 THEN q.parcelas END AS parcelas, t.notes, t.recorded_at, e.effect
FROM transactions t
JOIN (SELECT id, CASE WHEN {COUNTS} THEN {_RECEIVED} - {_SPENT} ELSE 0 END AS effect FROM transactions) e ON e.id = t.id
LEFT JOIN purchases q ON q.id = t.purchase_id
LEFT JOIN users u ON u.id = t.user_id
LEFT JOIN counterparties p ON p.id = t.counterparty_id
LEFT JOIN cartoes k ON k.id = t.cartao_id
LEFT JOIN contas a ON a.id = t.conta_id
LEFT JOIN contas b ON b.id = t.to_conta_id
WHERE {{where}} ORDER BY t.occurred_on, t.id"""


async def made(store: Store, wanted: Wanted, format: Format, *, packed: bool) -> bytes:
    """The file. `packed`: with gzip, unless it is an XLSX, which is compressed as it is. Raises NoSuchFigure, as the list does, and
    Stopped."""
    where, values = Money(store).where(wanted)
    select, args = bound(_SELECT.format(where=where), tuple(values))
    asked: Asked = {
        "household": f"file:{quote(str(store.db.path.resolve()))}?mode=ro",
        "select": select,
        "args": list(args)
        if "?" in select
        else [],  # with no filter the end of this month is not used
        "format": format,
        "timezone": store.db.timezone,
        "packed": packed and format != "xlsx",
    }
    given = json.dumps(asked, default=str).encode()  # a day is written as the tables have it
    return await run_apart("nheww.download_file", given=given, seconds=SECONDS)


def name_of(wanted: Wanted, format: Format) -> str:
    """ "lancamentos-2026-03.xlsx". Of what was looked for only the period is in it: a name is seen by more people than a file."""
    when = wanted.when
    if when is None:
        return f"lancamentos.{format}"
    if not isinstance(when, Period):
        return f"lancamentos-proximos-meses.{format}"
    text = when.text if when.kind in ("month", "year") else f"{when.first}"
    if when.kind not in ("month", "year") and when.last != when.first:
        text += f"-a-{when.last}"
    return f"lancamentos-{text}.{format}"


def link(wanted: Wanted, format: Format) -> dict[str, Any]:
    """What a link in the conversa asks for, as the full list is asked for it (web/wire.py, ToDownload)."""
    when = wanted.when.text if isinstance(wanted.when, Period) else wanted.when or ""
    return {
        "period": when,
        "words": wanted.words,
        "kind": wanted.kind,
        "categories": list(wanted.categories),
        "person": wanted.person,
        "method": wanted.method,
        "format": format,
    }


def in_words(
    wanted: Wanted,
    format: Format,
    count: int,
    today: date,
    *,
    categories: Sequence[str] = (),
    person: str | None = None,
) -> str:
    """ "São 12 gastos de março de 2026, em planilha (XLSX).", and under it the filters. `categories` and `person`: the names of those
    that are wanted by number."""
    said = f"{'É' if count == 1 else 'São'} {count} {_COUNTED[wanted.kind][count != 1]} {_period(wanted.when, today)}, em {_NAMES[format]}."
    filters = []
    if categories:
        one = len(categories) == 1
        names = " e ".join(filter(None, (", ".join(categories[:-1]), categories[-1])))
        filters.append(f"categoria {names}" if one else f"categorias {names} ao mesmo tempo")
    if person:
        filters.append(f"pessoa {person}")
    if wanted.method:
        filters.append(f"pagamento {METHOD_NAMES[wanted.method]}")
    if wanted.words:
        filters.append(f"palavras “{wanted.words}”")
    return said + (f"\nFiltros: {', '.join(filters)}." if filters else "")


def _period(when: Any, today: date) -> str:
    if when is None:
        return "de todo o período"
    if not isinstance(when, Period):
        return "dos próximos meses"
    if when.kind == "year":
        return f"de {when.first.year}"
    if when.kind == "month":
        this = "deste mês, " if when == Period.month(today) else "de "
        return f"{this}{MONTHS[when.first.month - 1]} de {when.first.year}"
    if when.first == when.last:
        return f"de {fmt_day(when.first)}"
    return f"de {fmt_day(when.first)} a {fmt_day(when.last)}"
