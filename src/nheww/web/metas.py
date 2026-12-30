"""The metas over HTTP: what a person does with one, and with the money in it. All of it is worked out in
../metas.py. Every answer to a change of a meta is the list as it is then, and every one to a change of what
was put in or taken out (a "saving") is that one, with all there is about it.

As with a lançamento (entries.py), whoever changes one sends the `revision` they were looking at. If somebody
changed it meanwhile nothing is done, and the answer (409) is how it is now. A form that is sent again
with the same key is the same saving.
"""

from __future__ import annotations

import re
from collections.abc import Callable
from datetime import date
from typing import Any

from starlette.exceptions import HTTPException
from starlette.requests import Request
from starlette.responses import Response
from starlette.routing import Route

from .. import exclusion, metas
from ..store import Store
from ..text import fmt_cents, normalize, parse_amount
from .entries import amount_error, hour_of, wrong_in
from .wire import (
    Changed,
    Happened,
    MetaBehind,
    MetaChange,
    MetaOutdated,
    Metas,
    MetaSeen,
    MetaShown,
    NewMeta,
    NewSaving,
    SavingCorrection,
    SavingDetail,
    SavingOutdated,
    SavingsAlike,
    SavingSeen,
    SavingShown,
    Unfit,
    answer,
    read,
)

GONE = "Esta meta não está mais na lista."
CHANGED = "Esta meta mudou enquanto você olhava. Confira como ficou."
SAVING_GONE = "Isso foi apagado de vez."
SAVING_CHANGED = "Isso mudou enquanto você olhava. Confira como ficou."
EXCLUDED = "Isso está excluído. Para mudar, restaure antes."
ALREADY_OUT = "Vocês já tiraram uma parte deste dinheiro da meta. Exclua primeiro o que foi tirado."
NO_MORE = "Esta meta não tem mais dinheiro suficiente."
ALIKE = "Parece que isso já está registrado."

_LABELS = {"meta": "Meta", "amount": "Valor", "date": "Data", "time": "Hora"}


def meta_shown(one: metas.Meta, today: date) -> MetaShown:
    plan = one.plan(today)
    return MetaShown(
        id=one.id,
        revision=one.revision,
        name=one.name,
        amount=fmt_cents(one.amount),
        until=str(one.until) if one.until else None,
        saved=fmt_cents(one.saved),
        missing=fmt_cents(one.missing),
        size=_size(one),
        state=one.state(today),
        per_month=fmt_cents(plan.each) if plan else None,
        this_month=fmt_cents(plan.this_month) if plan and plan.this_month else None,
        from_next=plan is not None and not plan.this_month,
        changed_by=one.changed_by,
    )


def _size(one: metas.Meta) -> int:
    """Of 1000: never nothing for something, and full only when nothing is missing."""
    if one.saved <= 0:
        return 0
    if not one.missing:
        return 1000
    return min(999, max(1, one.saved * 1000 // one.amount))


def _fields(one: metas.Saving) -> dict[str, Any]:
    return {
        "number": one.id,
        "meta": one.meta,
        "name": one.name,
        "what": one.what,
        "amount": fmt_cents(one.cents),
        "date": str(one.day),
        "time": one.hour,
        "person": one.person,
        "excluded": one.excluded_at is not None,
        "edited": one.edited,
        "closing": one.closing,
        "fixed": one.removed,
        "revision": one.revision,
    }


def saving_shown(one: metas.Saving) -> SavingShown:
    return SavingShown(**_fields(one))


def routes(store: Store) -> list[Route]:
    kept, db = metas.Metas(store), store.db

    def listed() -> Response:
        today = db.today()
        shown = [meta_shown(one, today) for one in kept.all(today)]
        return answer(Metas(ledger=db.ledger, today=str(today), metas=shown))

    def the(number: int) -> metas.Meta:
        try:
            return kept.one(number)
        except metas.Gone as exc:
            raise HTTPException(404, GONE) from exc

    def detail(number: int) -> SavingDetail:
        try:
            one = metas.saving(db, number)
        except metas.Gone as exc:
            raise HTTPException(404, SAVING_GONE) from exc
        last = exclusion.last_day(one.excluded_at, db.tz) if one.excluded_at else None
        return SavingDetail(
            **_fields(one),
            recorded_at=one.recorded_at,
            restorable_until=str(last) if last and not one.removed else None,
            today=str(db.today()),
            history=[
                Happened(
                    conferencia=None,
                    revision=change["id"],
                    done=change["done"],
                    person=change["person"],
                    by_nheww=change["by_nheww"],
                    at=change["at"],
                    changes=_changes(change["fields"]),
                    parcela=None,
                )
                for change in metas.history(db, number)
            ],
        )

    def attempt(what: Callable[..., Any], number: int | None, *args: Any, **more: Any) -> Response:
        """Do it to a meta, or make one, or say why not."""
        try:
            what(*args, **more)
        except metas.Changed:
            assert number is not None  # noqa: S101 - a new one is nobody's yet
            return answer(
                MetaOutdated(error=CHANGED, meta=meta_shown(the(number), db.today())), 409
            )
        except metas.Gone as exc:
            raise HTTPException(404, GONE) from exc
        except metas.NameTaken:
            return answer(Unfit(field="name", error="Já existe uma meta com esse nome."), 422)
        return listed()

    def to_one(number: int, what: Callable[..., Any], *args: Any, **more: Any) -> Response:
        """Do it to a saving, or say why not."""
        try:
            what(*args, **more)
        except metas.Changed:
            return answer(SavingOutdated(error=SAVING_CHANGED, now=detail(number)), 409)
        except metas.Closed as exc:
            raise HTTPException(
                409, f"A meta {exc.name} foi removida. Não dá mais para mudar o que está nela."
            ) from exc
        except metas.Excluded as exc:
            raise HTTPException(409, EXCLUDED) from exc
        except metas.AlreadyOut as exc:
            if exc.least is None:
                raise HTTPException(409, ALREADY_OUT) from exc
            least = f"o valor precisa ser pelo menos R$ {fmt_cents(exc.least)}."
            return answer(Unfit(field="amount", error=f"Já saiu dinheiro desta meta: {least}"), 422)
        except metas.NotEnough as exc:
            return _too_much(exc)
        except metas.NotYet as exc:
            return _not_yet(exc)
        except metas.Gone as exc:
            detail(number)  # that one is gone, or the meta it was to go to
            raise HTTPException(404, GONE) from exc
        return answer(detail(number))

    async def look(request: Request) -> Response:
        return listed()

    async def look_at(request: Request) -> Response:
        found, today = the(request.path_params["id"]), db.today()
        return answer(
            MetaBehind(
                ledger=db.ledger,
                today=str(today),
                meta=meta_shown(found, today),
                savings=[saving_shown(one) for one in metas.of_meta(db, found.id)],
            )
        )

    def unfit(name: str | None, amount: str | None, until: str | None) -> Response | None:
        if name is not None and not normalize(name):
            return answer(Unfit(field="name", error="Dê um nome para a meta."), 422)
        if amount is not None and (error := amount_error(amount)):
            return answer(Unfit(field="amount", error=error), 422)
        if until is not None:
            if wrong := wrong_in({"date": until}):
                return answer(wrong, 422)
            if date.fromisoformat(until) < db.today():
                error = "Esse dia já passou. Escolha outro ou deixe sem data."
                return answer(Unfit(field="date", error=error), 422)
        return None

    async def add(request: Request) -> Response:
        sent = await read(request, NewMeta)
        return unfit(sent.name, sent.amount, sent.until) or attempt(
            kept.create, None, sent.name, _cents(sent.amount), _day(sent.until), _person(request)
        )

    async def change(request: Request) -> Response:
        sent, number = await read(request, MetaChange), request.path_params["id"]
        fields: dict[str, Any] = {}
        if sent.name is not None:
            fields["name"] = sent.name
        if wrong := unfit(sent.name, sent.amount, sent.until):
            return wrong
        if sent.amount is not None:
            fields["amount"] = _cents(sent.amount)
        if "until" in sent.model_fields_set:
            fields["until"] = _day(sent.until)
        return attempt(kept.change, number, number, sent.revision, _person(request), **fields)

    async def remove(request: Request) -> Response:
        sent, number = await read(request, MetaSeen), request.path_params["id"]
        saved = int(re.sub(r"\D", "", sent.saved))
        return attempt(
            exclusion.remove_meta, number, kept, store, number, sent.revision, saved, _person(request)
        )  # fmt: skip

    async def put(request: Request) -> Response:
        """While nobody else records: nheww may be recording what this person has just told it."""
        sent, number = await read(request, NewSaving), request.path_params["id"]
        if wrong := wrong_in({"amount": sent.amount, "date": sent.date, "time": sent.time}):
            return answer(wrong, 422)
        cents, me = _cents(sent.amount), _person(request)
        async with store.recording:
            try:
                one, new = kept.put(
                    number,
                    cents if sent.what == "in" else -cents,
                    date.fromisoformat(sent.date),
                    hour_of(sent.time),
                    person=me,
                    by=me,
                    key=sent.key,
                    seen=sent.seen,
                )
            except metas.Gone as exc:
                raise HTTPException(404, GONE) from exc
            except metas.Alike as exc:
                alike = [saving_shown(one) for one in exc.savings]
                return answer(SavingsAlike(error=ALIKE, alike=alike), 409)
            except metas.NotEnough as exc:
                return _too_much(exc)
            except metas.NotYet as exc:
                return _not_yet(exc)
        return answer(detail(one.id), 201 if new else 200)

    async def look_at_one(request: Request) -> Response:
        return answer(detail(request.path_params["number"]))

    async def correct(request: Request) -> Response:
        sent, number = await read(request, SavingCorrection), request.path_params["number"]
        given = {name: getattr(sent, name) for name in sent.model_fields_set - {"revision"}}
        if wrong := wrong_in(given):
            return answer(wrong, 422)
        fields: dict[str, Any] = {}
        if "meta" in given:
            fields["meta"] = sent.meta
        if "amount" in given:
            fields["cents"] = _cents(sent.amount)
        if "date" in given:
            fields["day"] = date.fromisoformat(sent.date)
        if "time" in given:
            fields["hour"] = hour_of(sent.time)
        return to_one(number, kept.correct, number, sent.revision, _person(request), **fields)

    async def exclude(request: Request) -> Response:
        sent, number = await read(request, SavingSeen), request.path_params["number"]
        return to_one(
            number, exclusion.exclude_saving, kept, store, number, sent.revision, _person(request)
        )

    async def restore(request: Request) -> Response:
        number = request.path_params["number"]

        def bring_back() -> None:
            try:
                kept.restore(number, _person(request))
            except metas.NotEnough as exc:  # there is no form with a field to say it under
                raise HTTPException(409, NO_MORE) from exc

        return to_one(number, bring_back)

    return [
        Route("/api/metas", look, methods=["GET"]),
        Route("/api/metas", add, methods=["POST"]),
        Route("/api/metas/{id:int}", look_at, methods=["GET"]),
        Route("/api/metas/{id:int}", change, methods=["PATCH"]),
        Route("/api/metas/{id:int}/remove", remove, methods=["POST"]),
        Route("/api/metas/{id:int}/savings", put, methods=["POST"]),
        Route("/api/savings/{number:int}", look_at_one, methods=["GET"]),
        Route("/api/savings/{number:int}", correct, methods=["PATCH"]),
        Route("/api/savings/{number:int}/exclude", exclude, methods=["POST"]),
        Route("/api/savings/{number:int}/restore", restore, methods=["POST"]),
    ]


def _too_much(exc: metas.NotEnough) -> Response:
    there = f"Esta meta só tem R$ {fmt_cents(exc.there)}."
    said = there if exc.there else "Ainda não tem dinheiro nesta meta."
    return answer(Unfit(field="amount", error=said), 422)


def _not_yet(exc: metas.NotYet) -> Response:
    if str(exc) == "day":
        return answer(Unfit(field="date", error="Esse dia ainda não chegou."), 422)
    return answer(Unfit(field="time", error="Essa hora ainda não chegou."), 422)


def _changes(fields: list[dict[str, Any]]) -> list[Changed]:
    def said(name: str, value: Any) -> str | None:
        if name == "amount":
            return f"R$ {fmt_cents(value)}"
        if name == "date":
            return f"{date.fromisoformat(value):%d/%m/%Y}"
        return value

    return [
        Changed(
            what=_LABELS[one["field"]],
            before=said(one["field"], one["before"]),
            after=said(one["field"], one["after"]),
        )
        for one in fields
    ]


def _cents(typed: str) -> int:
    return int(parse_amount(typed) * 100)


def _day(typed: str | None) -> date | None:
    return date.fromisoformat(typed) if typed else None


def _person(request: Request) -> int:
    return request.state.device.person.id
