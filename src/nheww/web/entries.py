"""A lançamento over HTTP: all there is about it, and what a person on a logged-in device does to
it: add it, correct it, exclude it and bring it back. None of it needs the model.

What a lançamento may be is the store's to say (Store.insert_transaction, Store.update_transaction),
what is like another one too (Store.find_duplicates), and parcelas.py divides, for nheww and for
these. Here is only what is particular to a form: amounts as people type them, and words
for what is missing.

Who changes something sends the `revision` of the lançamento they were looking at. If somebody
changed it meanwhile nothing is done, and the answer (409, `Outdated`) is how it is now: the person
decides again, knowing.
"""

from __future__ import annotations

import re
from collections.abc import Collection, Mapping, Sequence
from datetime import date, time
from decimal import Decimal
from typing import Any

from starlette.exceptions import HTTPException
from starlette.requests import Request
from starlette.responses import Response
from starlette.routing import Route

from .. import conferencias, exclusion, filing, previstos, yields
from ..cartoes import Cartoes
from ..comparing import Entered, happened
from ..confirming import Match, match, said_of, settle, too_late
from ..inparcelas import InParcelas
from ..money import FIRST_YEAR, LAST_YEAR, Period
from ..parcelas import Plan, plan
from ..previstos import month_of, months_after
from ..reconciling import Reconciling
from ..store import KindStays, NotDivisible, SameConta, Store, TooSmall
from ..store import Outdated as ChangedMeanwhile
from ..text import (
    KINDS,
    METHOD_NAMES,
    fmt_cents,
    fmt_day,
    fmt_money,
    method_shown,
    normalize,
    parse_amount,
)
from . import filed
from .files import file_shown
from .wire import (
    NOT_TAKEN,
    Added,
    Alike,
    BankSays,
    Changed,
    Choices,
    Entry,
    EntryCorrection,
    EntryDetail,
    Happened,
    MethodName,
    NewEntry,
    OnFatura,
    Outdated,
    Parcela,
    Person,
    Previsto,
    Seen,
    Unfit,
    WhichCartao,
    WhichConta,
    answer,
    read,
)

GONE = "Este lançamento não existe mais."
EXCLUDED = "Este lançamento está excluído. Para mudar, restaure antes."
NOT_DIVISIBLE = (
    "Não dá para mudar em quantas vezes foi. Se precisar, exclua e conte de novo na conversa."
)
KIND_STAYS = "Não dá para mudar o tipo deste lançamento."
TOO_SMALL = "O valor é baixo demais para dividir em tantas parcelas."
ALIKE = "Parece que este lançamento já está registrado."
NO_CARTAO = "Este cartão não está mais na lista. Escolha outro."
NO_CONTA = "Esta conta não está mais na lista. Escolha outra."
SAME_CONTA = "Escolha duas contas diferentes."
EXPECTED = "Parece um fixo que estava previsto."
NO_DOUBT = "Esta movimentação não está mais por responder."
NOT_THAT_DAY = "O banco lançou em {}. Escolha essa data, ou até três dias antes."
ON_THE_FATURA = "Na fatura, esta compra é de {}. Use essa data."
NOT_ON_A_CONTA = ("credit_card", "cash", "voucher")  # methods that leave nothing on its extrato
CHANGED = "Este lançamento mudou enquanto você olhava. Confira como ficou."

# "1.234,56", "1234,5", "1.234", "R$ 45" and "45.90". What a tool may be sent is wider, because
# the model writes numbers; of what a person typed nothing is guessed.
_AMOUNT = re.compile(
    r"(R\$\s*)?(\d{1,3}(\.\d{3}){1,3}(,\d{1,2})?|\d{1,10}([.,]\d{1,2})?)", re.I | re.ASCII
)
_HOUR = re.compile(r"([01]\d|2[0-3]):[0-5]\d", re.ASCII)
_MISSING = {
    "description": "Escreva o que foi.",
    "counterparty": "Escreva quem recebeu ou pagou.",
}
CONTAS = {"conta", "to_conta"}
_LABELS = {
    "kind": "Tipo",
    "amount": "Valor",
    "date": "Data",
    "time": "Hora",
    "description": "Descrição",
    "card": "Cartão",
    "notes": "Observações",
}


def previsto_shown(one: previstos.Previsto, today: date) -> Previsto:
    return Previsto(
        fixo=one.fixo,
        month=one.month,
        kind=one.kind,
        name=one.name,
        counterparty=one.counterparty,
        categories=list(one.categories),
        category=filing.said(one.categories),
        date=str(one.day),
        amount=fmt_cents(one.cents),
        estimate=one.estimate,
        state=one.status,
        by=one.by,
        soon=one.month <= months_after(month_of(today), 1),
    )


def entry_shown(
    entry: Mapping[str, Any],
    marks: Mapping[str, Any],
    receipt: Mapping[str, Any] | None,
    done: str | None,
) -> Entry:
    """An entry of the store as the app gets it. `marks`: Store.marks. `receipt`: Store.receipt.
    `done`: what the item of the conversa tells of it; None outside the conversa."""
    return Entry(
        number=entry["id"],
        kind=entry["kind"],
        amount=fmt_money(entry["amount"]).removeprefix("R$ "),
        counterparty=entry["counterparty"],
        categories=entry["categories"],
        category=filing.said(entry["categories"]),
        method=method_shown(entry),
        date=entry["date"],
        person=entry["person"],
        excluded=entry["status"] == "void",
        edited=marks["edited"],
        revision=marks["revision"],
        done=done,
        receipt=file_shown(receipt) if receipt and receipt["kind"] != "voice" else None,
        parcelas=marks["parcelas"],
        whole=entry.get("whole", False),
        coming=marks["coming"],
    )


def routes(store: Store) -> list[Route]:
    reconciling = Reconciling(store)

    cartoes, in_parcelas = Cartoes(store), InParcelas(store)

    def on_fatura(number: int) -> OnFatura | None:
        if (found := cartoes.of_entry(number)) is None:
            return None
        cartao, month = found
        return OnFatura(cartao=cartao.id, month=month, due=str(cartao.due_day(month)))

    async def detail(number: int, whole: bool = False) -> EntryDetail:
        entry = await store.get_transaction(number, whole=whole) if number <= 10**15 else None
        if entry is None:
            raise HTTPException(404, GONE)
        marks = (await store.marks([number], whole=whole))[number]
        conta_filled, to_conta_filled = store.contas_filled(number)
        parcelas = await store.parcelas(number)
        today = store.db.today()
        people = {person.name: person.id for person in await store.people()}
        excluded = marks["excluded_at"]
        return EntryDetail(
            entry=entry_shown(entry, marks, await store.receipt(entry), None),
            description=entry["description"],
            notes=entry["notes"],
            method_code=entry["method"],
            cartao=entry["card"],
            cartao_id=entry["cartao_id"],
            conta=entry["account"],
            conta_id=entry["conta_id"],
            conta_filled=conta_filled,
            to_conta=entry["to_account"],
            to_conta_id=entry["to_conta_id"],
            to_conta_filled=to_conta_filled,
            fatura=None if entry.get("whole") else on_fatura(number),
            installments=entry["installments"],
            person_id=people.get(entry["person"]),
            time=entry["time"],
            recorded_at=marks["recorded_at"],
            restorable_until=exclusion.restorable_until(
                store, excluded, marks["excluded_in"]
            ).isoformat()
            if excluded
            else None,
            history=[
                Happened(
                    revision=one["id"],
                    done=one["done"],
                    person=one["person"],
                    by_nheww=one["by_nheww"],
                    conferencia=one["conferencia"],
                    at=one["at"],
                    changes=_changes(one["fields"], entry),
                    parcela=one["parcela"] if whole else None,
                )
                for one in await store.history(number, whole=whole)
            ],
            purchase=[
                Parcela(
                    number=one["id"],
                    which=one["installment"],
                    amount=fmt_money(one["amount"]).removeprefix("R$ "),
                    date=one["date"],
                    excluded=one["status"] == "void",
                    state=Period.month(date.fromisoformat(one["date"])).state(today),
                )
                for one in parcelas
            ],
            today=str(today),
            unknown_parcelas=in_parcelas.unknown(number),
            divisible=store.divisible(number),
            kind_stays=store.kind_stays(number),
            together=store.excluded_together(number, whole=whole),
            bank=None if entry.get("whole") else bank_says(number, entry),
            refund_of=next(iter(await lines_of(store.gives_back(number))), None),
            refunds=await lines_of(store.given_back(number)),
        )

    async def lines_of(numbers: Collection[int]) -> list[Entry]:
        marks = await store.marks(numbers) if numbers else {}
        return [
            entry_shown(one, marks[one["id"]], None, None)
            for one in (store.entries(numbers) if numbers else ())
        ]

    def bank_says(number: int, entry: Mapping[str, Any]) -> BankSays | None:
        if (there := yields.of_entry(store.db, number)) is not None:
            return BankSays(
                amount=fmt_cents(there.cents), date=str(there.last), adds_up=there.count
            )
        said = conferencias.bank_says(store.db, number)
        if not said:
            return None
        # A transferência may be on two extratos, on another day in each.
        day, cents = next(
            (one for one in said if str(one[0]) == entry["date"]),
            said[0],
        )
        return BankSays(amount=fmt_cents(abs(cents)), date=str(day), adds_up=0)

    async def outdated(number: int, whole: bool) -> Response:
        return answer(Outdated(error=CHANGED, now=await detail(number, whole)), 409)

    async def look(request: Request) -> Response:
        return answer(await detail(request.path_params["number"], _whole(request)))

    async def correct(request: Request) -> Response:
        number = request.path_params["number"]
        await detail(number)
        sent = await read(request, EntryCorrection)
        whole = sent.whole
        before = await detail(number, whole)
        fields = {
            name: getattr(sent, name)
            for name in sent.model_fields_set - {"revision", "whole", "categories", "category"}
        }
        try:
            categories = filed.chosen(sent, before.entry.categories)
        except filed.KnowsOnlyOne:
            if sent.revision != before.entry.revision:
                return await outdated(number, whole)
            return answer(filed.refused(sent, "Este lançamento"), 422)
        its = before.entry.categories if categories is None else categories
        kind = fields.get("kind", before.entry.kind)
        if wrong := wrong_in(fields) or filed.wrong(sent, kind, its):
            return answer(wrong, 422)
        if categories is not None:
            fields["categories"] = categories
        if "amount" in fields:
            fields["amount"] = parse_amount(fields["amount"])
        if "person" in fields:
            fields["user_id"] = fields.pop("person")
            if await store.person(fields["user_id"]) is None:
                raise HTTPException(422, NOT_TAKEN)
        if "cartao" in fields:
            fields["cartao_id"] = fields.pop("cartao")
            if _unknown_cartao(store, fields["cartao_id"], before.cartao_id):
                return answer(Unfit(field="cartao", error=NO_CARTAO), 422)
        for name in CONTAS & fields.keys():
            fields[f"{name}_id"] = chosen = fields.pop(name)
            if _unknown_conta(store, chosen, before.conta_id, before.to_conta_id):
                return answer(Unfit(field=name, error=NO_CONTA), 422)
        day = date.fromisoformat(fields.pop("date")) if "date" in fields else None
        hour = (hour_of(fields.pop("time")) or "none") if "time" in fields else None
        if before.entry.excluded and sent.revision == before.entry.revision:
            raise HTTPException(409, EXCLUDED)
        try:
            await store.update_transaction(
                number,
                fields,
                day=day,
                time=hour,
                by=request.state.device.person.id,
                revision=sent.revision,
                whole=whole,
            )
        except ChangedMeanwhile:
            return await outdated(number, whole)
        except KindStays as exc:
            raise HTTPException(409, KIND_STAYS) from exc
        except NotDivisible as exc:
            raise HTTPException(409, NOT_DIVISIBLE) from exc
        except TooSmall:
            return answer(Unfit(field="amount", error=TOO_SMALL), 422)
        except SameConta:
            return answer(Unfit(field="to_conta", error=SAME_CONTA), 422)
        return answer(await detail(number, whole or "installments" in fields))

    async def add(request: Request) -> Response:
        """One form is one lançamento, however often it is sent. What is like it in the ledger is
        looked for, and it is recorded, while nobody else records: nheww waits for the same lock."""
        sent, me = await read(request, NewEntry), request.state.device.person.id
        fields = sent.model_dump(include={"amount", "date", "time", "counterparty", "description"})
        named = filed.chosen(sent) or []
        if wrong := wrong_in(fields) or filed.wrong(sent, sent.kind, named):
            return answer(wrong, 422)
        if _unknown_cartao(store, sent.cartao):
            return answer(Unfit(field="cartao", error=NO_CARTAO), 422)
        contas = {name: getattr(sent, name) for name in CONTAS & sent.model_fields_set}
        doubt = None
        if sent.doubt is not None:
            try:
                doubt = conferencias.waiting(store.db, sent.doubt)
            except conferencias.Gone as exc:
                raise HTTPException(404, NO_DOUBT) from exc
            if doubt.why == "not_come":  # it is a lançamento already
                raise HTTPException(404, NO_DOUBT)
            if wrong := _not_the_banks(sent, doubt):
                return answer(wrong, 422)
            if doubt.conta > 0:
                into = sent.kind == "transfer" and doubt.cents > 0
                contas["to_conta" if into else "conta"] = doubt.conta
        for name, chosen in contas.items():
            if _unknown_conta(store, chosen):
                return answer(Unfit(field=name, error=NO_CONTA), 422)
        if (
            sent.kind == "transfer"
            and contas.get("conta") is not None
            and contas["conta"] == contas.get("to_conta")
        ):
            return answer(Unfit(field="to_conta", error=SAME_CONTA), 422)
        cartao = {"cartao_id": sent.cartao} if "cartao" in sent.model_fields_set else {}
        if doubt is not None and doubt.conta < 0:
            cartao = {"cartao_id": -doubt.conta}
        divided = sent.installments is not None and sent.installments > 1
        if await store.person(sent.person) is None or (
            (sent.kind != "expense" or (sent.left or 1) > (sent.installments or 1))
            if divided
            else sent.left is not None
        ):
            raise HTTPException(422, NOT_TAKEN)
        amount, day = parse_amount(sent.amount), date.fromisoformat(sent.date)
        parcelas: Plan | None = None
        if divided:
            try:
                parcelas = plan(
                    int(amount * 100),
                    sent.installments or 1,
                    amount_is="each" if sent.each else "total",
                    left=sent.left,
                    day=day,
                )
            except ValueError:
                return answer(Unfit(field="amount", error=TOO_SMALL), 422)
            amount = Decimal(parcelas.total) / 100
        if doubt is not None:
            amount = Decimal(abs(doubt.cents)) / 100
            if doubt.parcela:  # the bank's may be the day of the purchase
                day = in_parcelas.day(doubt)
        async with store.recording:
            if doubt is not None:
                try:
                    doubt = conferencias.waiting(store.db, doubt.id)
                except conferencias.Gone as exc:  # it was undone meanwhile
                    raise HTTPException(404, NO_DOUBT) from exc
                if doubt.status == "recorded" and doubt.entry is not None:
                    return await added(doubt.entry, False, new=False)
                if doubt.status != "open":
                    raise HTTPException(409, NO_DOUBT)
            if (known := store.added_with(me, sent.key)) is not None:
                number, whole = known
                if number is None:
                    raise HTTPException(404, GONE)
                return await added(number, whole, new=False)
            found = expected(sent, named, amount, day, me) if parcelas is None else Match()
            if found.perhaps:
                today = store.db.today()
                shown = [previsto_shown(one, today) for one in found.perhaps]
                return answer(Alike(error=EXPECTED, alike=[], previstos=shown), 409)
            if doubt is not None and found.surely is None:  # a fixo tells the next ones
                parcelas = in_parcelas.plan_of(doubt)
            alike = await store.find_duplicates(sent.kind, amount, day, None, parcelas)
            known_too = {one["id"] for one in alike}
            alike += store.entries([one for one in found.recorded if one not in known_too])
            if any(one["id"] not in sent.seen for one in alike):
                lines = [await line(one) for one in alike]
                return answer(Alike(error=ALIKE, alike=lines, previstos=[]), 409)
            with store.db.transaction():
                categories = [(await store.resolve_category(one))[0] for one in named]
                entry = await store.insert_transaction(
                    kind=sent.kind,
                    amount=amount,
                    currency="BRL",
                    occurred_on=day,
                    hour=hour_of(sent.time),
                    plan=parcelas,
                    apart=doubt is not None,
                    description=sent.description,
                    counterparty=sent.counterparty,
                    method=sent.method,
                    user_id=sent.person,
                    category_ids=categories,
                    created_by=me,
                    **cartao,
                    **{f"{name}_id": chosen for name, chosen in contas.items()},
                    conferencia=doubt.conferencia if doubt is not None else None,
                )
                if doubt is not None:
                    reconciling.complete(doubt.id, entry["id"], me, alike=sent.alike)
                one = found.surely
                settled = one is not None and settle(store, one, entry["id"], me, key=sent.key)
                if not settled and doubt is None:  # what a conferência adds has no line
                    await store.add_message(
                        kind="entry",
                        transaction_id=entry["id"],
                        whole=entry.get("whole", False),
                        done="registrado",
                        user_id=me,
                        key=sent.key,
                    )
        return await added(entry["id"], entry.get("whole", False), new=True)

    async def added(number: int, whole: bool, *, new: bool) -> Response:
        was = [said_of(one) for one in previstos.of_transactions(store.db, {number})]
        done = Added(detail=await detail(number, whole), new=new, expected=was[0] if was else None)
        return answer(done, 201 if new else 200)

    def expected(
        sent: NewEntry, named: Sequence[str], amount: Decimal, day: date, me: int
    ) -> Match:
        """What it has to do with the previstos, with what the person said of them: of the ones it may
        be, only they say which."""
        if sent.kind not in ("expense", "income"):
            return Match()
        if sent.previsto is not None:
            one = previstos.one(store.db, sent.previsto.fixo, sent.previsto.month)
            if one is not None and one.kind == sent.kind:
                if one.status == "waiting":
                    return Match(surely=one)
                if one.transaction_id is None:  # there was none, somebody said
                    raise HTTPException(409, str(too_late(one, me)))
                return Match(recorded=[one.transaction_id])
        known = [store.find_category(one) for one in named]
        found = match(
            store,
            kind=sent.kind,
            cents=int(amount * 100),
            counterparty=sent.counterparty,
            categories=[one["name"] for one in known if one],
            description=sent.description,
            day=day,
        )
        others = {(one.fixo, one.month) for one in sent.not_previstos}
        return Match(
            surely=found.surely if found.surely and found.surely.key not in others else None,
            perhaps=[one for one in found.perhaps if one.key not in others],
            recorded=found.recorded,
        )

    async def line(entry: dict[str, Any]) -> Entry:
        whole = entry.get("whole", False)
        marks = (await store.marks([entry["id"]], whole=whole))[entry["id"]]
        return entry_shown(entry, marks, await store.receipt(entry), None)

    async def exclude(request: Request) -> Response:
        number = request.path_params["number"]
        await detail(number)
        sent = await read(request, Seen)
        try:
            exclusion.exclude(store, number, request.state.device, sent.revision, whole=sent.whole)
        except ChangedMeanwhile:
            return await outdated(number, sent.whole)
        return answer(await detail(number, sent.whole))

    async def restore(request: Request) -> Response:
        """Nothing is lost by it, so it needs no revision."""
        number = request.path_params["number"]
        await detail(number)
        whole = _whole(request)
        await store.restore_transaction(number, by=request.state.device.person.id, whole=whole)
        return answer(await detail(number, whole))

    async def contas() -> list[WhichConta]:
        principal = {one.id: store.principal_conta(one.id) for one in await store.people()}
        return [
            WhichConta(
                id=number,
                name=name,
                principal_of=[one for one, conta in principal.items() if conta == number],
            )
            for number, name in store.live_contas().items()
        ]

    async def choices(request: Request) -> Response:
        now = store.db.clock().astimezone(store.tz)
        return answer(
            Choices(
                categories=[category["name"] for category in await store.list_categories()],
                counterparties=await store.counterparties(),
                methods=[
                    *(
                        MethodName(code=code, name=name[0].upper() + name[1:])
                        for code, name in METHOD_NAMES.items()
                    ),
                    MethodName(code="unknown", name="Não informado"),
                ],
                people=[Person(id=p.id, name=p.name) for p in await store.people()],
                cartoes=[
                    WhichCartao(id=one.id, name=one.name, conta=one.conta) for one in cartoes.all()
                ],
                contas=await contas(),
                today=str(now.date()),
                now=f"{now:%H:%M}",
            )
        )

    return [
        Route("/api/choices", choices, methods=["GET"]),
        Route("/api/entries", add, methods=["POST"]),
        Route("/api/entries/{number:int}", look, methods=["GET"]),
        Route("/api/entries/{number:int}", correct, methods=["PATCH"]),
        Route("/api/entries/{number:int}/exclude", exclude, methods=["POST"]),
        Route("/api/entries/{number:int}/restore", restore, methods=["POST"]),
    ]


def _not_the_banks(sent: NewEntry, doubt: conferencias.Waiting) -> Unfit | None:
    """What an extrato has cannot have happened otherwise than the bank says."""
    on_a_card = doubt.conta < 0
    ways = ("income", "refund", "transfer") if doubt.cents > 0 else ("expense", "transfer")
    if on_a_card:
        ways = ("refund",) if doubt.cents > 0 else ("expense",)
    if (
        sent.kind not in ways
        or (on_a_card and sent.method != "credit_card")
        or (not on_a_card and sent.kind != "transfer" and sent.method in NOT_ON_A_CONTA)
        or (sent.installments or 1) > 1
    ):
        raise HTTPException(422, NOT_TAKEN)  # the form offers none of these
    movimento = Entered(doubt.movimento, doubt.day, doubt.cents, doubt.conta)
    told = date.fromisoformat(sent.date)
    if on_a_card and told != doubt.day:
        return Unfit(field="date", error=ON_THE_FATURA.format(fmt_day(doubt.day)))
    if happened(movimento, told) != told:
        return Unfit(field="date", error=NOT_THAT_DAY.format(fmt_day(doubt.day)))
    return None


def _whole(request: Request) -> bool:
    """Is it about the whole purchase the lançamento is a parcela of?"""
    return request.query_params.get("whole") == "1"


def _unknown_cartao(store: Store, sent: int | None, had: int | None = None) -> bool:
    """One that was removed is no choice, but stays where it is."""
    return sent is not None and sent != had and sent not in store.live_cartoes()


def _unknown_conta(store: Store, sent: int | None, *had: int | None) -> bool:
    return sent is not None and sent not in had and sent not in store.live_contas()


def amount_error(typed: str) -> str | None:
    """What is wrong with an amount as a person typed it."""
    if not _AMOUNT.fullmatch(typed):
        return "Escreva o valor assim: 1.234,56."
    if Decimal(re.sub(r"\D", "", typed)) == 0:
        return "O valor precisa ser maior que zero."
    return None


def hour_of(typed: str) -> time | None:
    """The one that was typed. None when the field was left empty: nobody knows it."""
    return time.fromisoformat(typed) if typed else None


def wrong_in(fields: Mapping[str, Any]) -> Unfit | None:
    if "amount" in fields and (error := amount_error(fields["amount"])):
        return Unfit(field="amount", error=error)
    if "date" in fields:
        try:
            year = date.fromisoformat(fields["date"]).year
        except ValueError:
            return Unfit(field="date", error="Escolha o dia.")
        if not FIRST_YEAR <= year <= LAST_YEAR:
            return Unfit(field="date", error="Confira o ano.")
    if fields.get("time") and not _HOUR.fullmatch(fields["time"]):
        return Unfit(field="time", error="Confira a hora.")
    for name, error in _MISSING.items():
        if name in fields and not normalize(fields[name]):
            return Unfit(field=name, error=error)  # type: ignore[arg-type]
    return None


def _changes(fields: list[dict[str, Any]], entry: Mapping[str, Any]) -> list[Changed]:
    """What a correction changed, as people read it. How it was paid is one thing, also when the
    method and the number of parcelas changed together."""
    by_name = {one["field"]: one for one in fields}
    out = []
    for name, one in by_name.items():
        before, after = one["before"], one["after"]
        if name == "installments" and "method" in by_name:
            continue
        if name == "categories":
            out += _refiled(before, after)
            continue
        if name in ("method", "installments"):
            what = "Pagamento"
            before, after = (_paid(by_name, entry, side) for side in ("before", "after"))
        elif name == "receipt":
            what = "Comprovante"
            before, after = (f"arquivo {number}" if number else None for number in (before, after))
        elif name in ("counterparty", "person"):
            # The casa is on one side of it, and the counterparty on the other.
            if (name == "person") != (entry["kind"] in ("income", "refund")):
                what = "Quem devolveu" if entry["kind"] == "refund" else "Quem pagou"
            else:
                what = "Quem recebeu"
        elif name in ("account", "to_account"):
            of_two = "De onde saiu" if name == "account" else "Para onde foi"
            what = of_two if entry["kind"] == "transfer" or name == "to_account" else "Conta"
        else:
            what = _LABELS[name]
        if name == "amount":
            before, after = fmt_money(before), fmt_money(after)
        elif name == "date":
            before, after = fmt_day(before), fmt_day(after)
        elif name == "kind":
            before, after = KINDS[before], KINDS[after]
        out.append(Changed(what=what, before=before, after=after))
    return out


def _refiled(before: Sequence[str], after: Sequence[str]) -> list[Changed]:
    """One for another is a change like any other. Of several it says which came and which went."""
    if len(before) <= 1 and len(after) <= 1:
        return [Changed(what="Categoria", before=filing.said(before), after=filing.said(after))]
    came = [one for one in after if one not in before]
    went = [one for one in before if one not in after]
    if not came and not went:
        what = "Ordem das categorias"
        return [Changed(what=what, before=filing.said(before), after=filing.said(after))]
    return [
        Changed(what=one if len(names) == 1 else many, before=None, after=filing.said(names))
        for one, many, names in (
            ("Categoria adicionada", "Categorias adicionadas", came),
            ("Categoria retirada", "Categorias retiradas", went),
        )
        if names
    ]


def _paid(changed: Mapping[str, Any], entry: Mapping[str, Any], side: str) -> str | None:
    """How it was paid on one `side` of a correction. When only the parcelas changed, the method
    is the entry's: near enough for a line that says what was done."""
    parts = {
        name: changed[name][side] if name in changed else entry[name]
        for name in ("method", "installments")
    }
    return method_shown(parts)
