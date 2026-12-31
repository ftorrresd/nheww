"""The Painel over HTTP: the figures of a period and what is behind each of them. All of them come from
money.py and ahead.py; here they are only put into words. A device asks again when the live
feed (conversa.py) says that the ledger changed, or that it is another day."""

from __future__ import annotations

import logging
from collections.abc import Iterator, Sequence
from contextlib import contextmanager
from dataclasses import asdict
from datetime import date, timedelta
from typing import Any

from starlette.exceptions import HTTPException
from starlette.requests import Request
from starlette.responses import Response
from starlette.routing import Route

from .. import downloading, metas, previstos
from ..ahead import Ahead, Column, Still, Sum
from ..apart import Stopped
from ..cartoes import Cartoes
from ..conferencias import checked_until
from ..contas import Contas
from ..cotas import Cotas, Use
from ..cotas import Month as MonthOfCotas
from ..downloading import KINDS_OF_FILE
from ..money import Money, NoSuchFigure, Part, Period, Wanted
from ..store import Store
from ..text import fmt_cents, listed
from .cartoes import every as every_cartao
from .contas import conta_shown
from .entries import entry_shown, previsto_shown
from .metas import meta_shown, saving_shown
from .wire import (
    NOT_TAKEN,
    Amount,
    Behind,
    CotaShown,
    CotasShown,
    CotaUse,
    Download,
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
    takes,
)
from .wire import Still as StillShown

log = logging.getLogger(__name__)

LONGEST_LIST = 10_000  # lançamentos

NOT_SAID = {"category": "Sem categoria", "person": "Sem pessoa", "method": "Não informado"}


def routes(store: Store) -> list[Route]:
    money, ahead, cotas, db = Money(store), Ahead(store), Cotas(store), store.db
    cartoes, contas = Cartoes(store), Contas(store)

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
        seen, months = ahead.of(period), _months(ahead.columns(), db.today())
        figures, begun = seen.recorded, period.state(db.today()) != "coming"
        sums = {"income": seen.income, "spending": seen.spending, "left": seen.left, "coming": seen.coming}  # fmt: skip
        this = Period.month(db.today())
        now = cotas.of(this)
        kept = now if period == this else cotas.of(period)
        cards = cartoes.all()
        checked = checked_until(db)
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
                income=fmt_cents(seen.income.cents),
                spending=fmt_cents(seen.spending.cents),
                left=fmt_cents(seen.left.cents),
                saved=fmt_cents(seen.saved) if seen.saved else None,
                coming=fmt_cents(seen.coming.cents) if seen.coming.cents else None,
                estimates=[name for name, one in sums.items() if one.estimate],  # type: ignore[misc]
                still=_still(seen.still),
                entries=figures.entries,
                categories=_shares(seen.categories),
                several=seen.several,
                people=_shares(figures.people) if begun else [],
                methods=_shares(figures.methods) if begun else [],
                previstos=expected(period),
                cartoes=every_cartao(store) if period == this else None,
                contas=[conta_shown(one, cards, checked) for one in contas.all()]
                if period == this
                else None,
                metas=[meta_shown(one, db.today()) for one in metas.metas(db)]
                if period == this
                else None,
                loose=cartoes.loose(),
            )
        )

    async def behind(request: Request) -> Response:
        period = _period(request) or Period.month(db.today())
        of, size = request.query_params.get("of", ""), request.query_params.get("size", "100")
        if not (size.isascii() and size.isdigit() and 0 < int(size[:9]) <= LONGEST_LIST):
            raise HTTPException(422, NOT_TAKEN)
        try:
            by, part, key = of.partition(":")
            if by == "cota":
                found = cotas.behind(period, key, int(size))
            else:
                found = ahead.behind(period, of, int(size))
        except NoSuchFigure as exc:
            raise HTTPException(404, "Isso não está mais no Painel.") from exc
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
                previstos=[previsto_shown(one, db.today()) for one in found.previstos],
                savings=[saving_shown(one) for one in found.savings],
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
        wanted = _wanted(sent)
        when = wanted.when
        with _of_what_is_there(wanted):
            found = money.search(wanted, sent.size)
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
                previstos=[],
                savings=[],
            )
        )

    async def download(request: Request) -> Response:
        sent = await read(request, Download)
        wanted = _wanted(sent)
        packed = sent.format != "xlsx" and takes(request.headers, "gzip")
        try:
            with _of_what_is_there(wanted):
                file = await downloading.made(store, wanted, sent.format, packed=packed)
        except Stopped as exc:
            log.warning("a file to download was not made: %s", exc)
            raise HTTPException(503, "Não deu para fazer o arquivo agora. Tente de novo.") from exc
        name = downloading.name_of(wanted, sent.format)
        headers = {"content-disposition": f'attachment; filename="{name}"'}
        if packed:
            headers["content-encoding"] = "gzip"
        # The type as it is said there: Starlette would add a charset to a text once more.
        return Response(file, headers=headers | {"content-type": KINDS_OF_FILE[sent.format]})

    return [
        Route("/api/painel", painel),
        Route("/api/painel/entries", behind),
        Route("/api/painel/search", search, methods=["POST"]),
        Route("/api/painel/download", download, methods=["POST"]),
    ]


def _wanted(sent: Search) -> Wanted:
    """What is looked for in the full list, and what a file of it has."""
    when = "coming" if sent.period == "coming" else _parsed(sent.period or None)
    its = sent.categories or ([] if sent.category is None else [sent.category])
    return Wanted(when, sent.words, sent.kind, its, sent.person, sent.method)


@contextmanager
def _of_what_is_there(wanted: Wanted) -> Iterator[None]:
    try:
        yield
    except NoSuchFigure as exc:
        one = "Esta categoria" if len(wanted.categories) == 1 else "Uma destas categorias"
        what = one if str(exc).startswith("category") else "Esta pessoa"
        raise HTTPException(404, f"{what} não existe mais. Escolha outra.") from exc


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


def _amount(of: Sum) -> Amount:
    return Amount(amount=fmt_cents(of.cents), estimate=of.estimate)


def _still(of: Still | None) -> StillShown | None:
    if of is None:
        return None
    return StillShown(
        income=_amount(of.income), spending=_amount(of.spending), left=_amount(of.left)
    )


def _months(months: Sequence[Column], today: date) -> list[MonthShown]:
    largest = max(max(month.spending.cents, 0) + month.still.cents for month in months)
    return [
        MonthShown(
            month=month.period.text,
            spending=fmt_cents(month.spending.cents),
            size=_size(month.spending.cents, largest),
            state=month.period.state(today),
            still=fmt_cents(month.still.cents) if month.still.cents else None,
            still_size=_size(month.still.cents, largest),
            total=fmt_cents((month.spending + month.still).cents),
            estimate=(month.spending + month.still).estimate,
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
            name=listed(month.outside_names),
            amount=fmt_cents(month.outside),
            size=0,
            entries=month.outside_entries,
            previstos=0,
            estimate=False,
        )
    each = [
        CotaShown(
            id=one.terms.id,
            of=f"cota:{one.terms.id}",
            name=one.terms.name,
            joins=[part.name for part in one.terms.parts],
            **_use(one),
        )
        for one in month.cotas
    ]
    return CotasShown(each=each, in_two=month.in_two, outside=outside)


def _shares(parts: Sequence[Part]) -> list[Share]:
    largest = max((part.spending for part in parts), default=0)
    return [
        Share(
            of=f"{part.by}:{'none' if part.key is None else part.key}",
            name=_name(part.by, part.name),
            amount=fmt_cents(part.spending),
            size=_size(part.spending, largest),
            entries=part.entries,
            previstos=part.previstos,
            estimate=part.estimate,
        )
        for part in parts
    ]
