"""The Painel over HTTP: the figures of a period and the lançamentos behind each of them. All of
them come from money.py; here they are only put into words. A device asks again when the live
feed (conversa.py) says that the ledger changed, or that it is another day."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import asdict
from datetime import date, timedelta
from typing import Any

from starlette.exceptions import HTTPException
from starlette.requests import Request
from starlette.responses import Response
from starlette.routing import Route

from .. import previstos
from ..cartoes import Cartoes
from ..cotas import Cotas, Use, named
from ..cotas import Month as MonthOfCotas
from ..money import Money, Month, NoSuchFigure, Part, Period, Wanted
from ..store import Store
from ..text import fmt_cents
from .cartoes import cartao_shown
from .entries import entry_shown, previsto_shown
from .wire import (
    Behind,
    CotaShown,
    CotasShown,
    CotaUse,
    Entry,
    MonthShown,
    Painel,
    PeriodShown,
    Previsto,
    Search,
    Share,
    Totals,
    answer,
    read,
)

LONGEST_LIST = 10_000  # lançamentos

NOT_SAID = {"category": "Sem categoria", "person": "Sem pessoa", "method": "Não informado"}


def routes(store: Store) -> list[Route]:
    money, cotas, db = Money(store), Cotas(store), store.db
    cartoes = Cartoes(store)

    def shown(period: Period) -> PeriodShown:
        day = period.day_in(db.today())
        return PeriodShown(
            text=period.text,
            kind=period.kind,
            first=str(period.first),
            last=str(period.last),
            state=period.state(db.today()),
            earlier=period.earlier.text,
            later=period.later.text,
            month=Period.month(day).text,
            week=Period.week(day).text,
            year=Period.year(day).text,
        )

    def expected(period: Period) -> list[Previsto] | None:
        if period.kind != "month":
            return None
        today = db.today()
        late = previstos.waiting(db, period.first - timedelta(days=1)) if period.state(today) == "running" else []  # fmt: skip
        return [previsto_shown(one, today) for one in (*late, *previstos.of_month(db, period.text))]

    async def painel(request: Request) -> Response:
        period = _period(request) or Period.month(db.today())
        figures, months = money.figures(period), _months(money.all_months(), db.today())
        this = Period.month(db.today())
        now = cotas.of(this, figures if period == this else None)
        kept = now if period == this else cotas.of(period, figures)
        return answer(
            Painel(
                ledger=db.ledger,
                today=str(db.today()),
                this_month=next(one for one in months if one.state == "running"),
                cotas_now=CotaUse(**_use(now.together)) if now and now.cotas else None,
                cotas=_cotas(kept) if kept and (kept.cotas or period == this) else None,
                month_gone=db.today().day * 1000 // this.last.day,
                months=months,
                period=shown(period),
                income=fmt_cents(figures.income),
                spending=fmt_cents(figures.spending),
                left=fmt_cents(figures.left),
                coming=fmt_cents(figures.coming) if figures.coming else None,
                entries=figures.entries,
                categories=_shares(figures.categories),
                people=_shares(figures.people),
                methods=_shares(figures.methods),
                previstos=expected(period),
                cartoes=[cartao_shown(cartoes, one) for one in cartoes.all()]
                if period == this
                else None,
                loose=cartoes.loose(),
            )
        )

    async def behind(request: Request) -> Response:
        period = _period(request) or Period.month(db.today())
        of, size = request.query_params.get("of", ""), request.query_params.get("size", "100")
        if not (size.isascii() and size.isdigit() and 0 < int(size[:9]) <= LONGEST_LIST):
            raise HTTPException(422, "Pedido inválido.")
        try:
            by, part, key = of.partition(":")
            if by == "cota":
                found = cotas.behind(period, key, int(size))
            else:
                found = money.behind(period, of, int(size))
        except NoSuchFigure as exc:
            raise HTTPException(404, "Isso não está mais no painel.") from exc
        return answer(
            Behind(
                ledger=db.ledger,
                today=str(db.today()),
                period=shown(period),
                of=of,
                name=_name(by, found.name) if part else None,
                amount=fmt_cents(found.amount),
                totals=None,
                pending=[],
                count=found.count,
                entries=await lines(found.entries),
            )
        )

    async def lines(entries: Sequence[dict[str, Any]]) -> list[Entry]:
        marks = await store.marks([entry["id"] for entry in entries])
        return [
            entry_shown(entry, marks[entry["id"]], await store.receipt(entry), None)
            for entry in entries
        ]

    async def search(request: Request) -> Response:
        sent = await read(request, Search)
        when = "coming" if sent.period == "coming" else _parsed(sent.period or None)
        wanted = Wanted(when, sent.words, sent.kind, sent.category, sent.person, sent.method)
        try:
            found = money.search(wanted, sent.size)
        except NoSuchFigure as exc:
            what = "Esta categoria" if str(exc).startswith("category") else "Esta pessoa"
            raise HTTPException(404, f"{what} não existe mais. Escolha outra.") from exc
        return answer(
            Behind(
                ledger=db.ledger,
                today=str(db.today()),
                period=shown(when) if isinstance(when, Period) else None,
                of="all",
                name=None,
                amount=None,
                totals=Totals(
                    **{
                        name: None if cents is None else fmt_cents(cents)
                        for name, cents in asdict(found.totals).items()
                    }
                ),
                pending=[
                    one["message_id"]
                    for one in await store.pending_entries()
                    if money.may_be(one, wanted)
                ],
                count=found.count,
                entries=await lines(found.entries),
            )
        )

    return [
        Route("/api/painel", painel),
        Route("/api/painel/entries", behind),
        Route("/api/painel/search", search, methods=["POST"]),
    ]


def _period(request: Request) -> Period | None:
    return _parsed(request.query_params.get("period"))


def _parsed(text: str | None) -> Period | None:
    if text is None:
        return None
    try:
        return Period.parse(text)
    except ValueError as exc:
        raise HTTPException(422, "Não entendi o período.") from exc


def _name(by: str, name: str | None) -> str:
    if name is None:
        return NOT_SAID[by]
    return name[0].upper() + name[1:] if by == "method" else name


def _size(cents: int, largest: int) -> int:
    """Of 1000, and never nothing for something."""
    if cents <= 0 or largest <= 0:
        return 0
    return max(1, cents * 1000 // largest)


def _months(months: Sequence[Month], today: date) -> list[MonthShown]:
    largest = max(month.spending for month in months)
    return [
        MonthShown(
            month=month.period.text,
            spending=fmt_cents(month.spending),
            size=_size(month.spending, largest),
            state=month.period.state(today),
        )
        for month in months
    ]


def _use(of: Use) -> dict[str, Any]:
    return {
        "spent": fmt_cents(of.spent),
        "limit": fmt_cents(of.limit),
        "left": fmt_cents(of.left),
        "size": min(1000, _size(of.spent, of.limit)),
        "state": ("under", "near", "over")[len(of.reached)],
    }


def _cotas(month: MonthOfCotas) -> CotasShown:
    outside = None
    if month.cotas and month.outside_entries:
        outside = Share(
            of="cota:none",
            name=named(month.outside_names),
            amount=fmt_cents(month.outside),
            size=0,
            entries=month.outside_entries,
        )
    each = [
        CotaShown(id=one.terms.id, of=f"cota:{one.terms.id}", name=one.terms.name, **_use(one))
        for one in month.cotas
    ]
    return CotasShown(each=each, outside=outside)


def _shares(parts: Sequence[Part]) -> list[Share]:
    largest = max((part.spending for part in parts), default=0)
    return [
        Share(
            of=f"{part.by}:{'none' if part.key is None else part.key}",
            name=_name(part.by, part.name),
            amount=fmt_cents(part.spending),
            size=_size(part.spending, largest),
            entries=part.entries,
        )
        for part in parts
    ]
