"""A conferência over HTTP: what its item in the conversa and its page show, and what a person does with
one: what is said of its files (../reading.py), "Pode conferir", "Encerrar", "Desfazer conferência" (../undoing.py), and answering what it asks, with a tap or in their own words. A doubt can also be
completed with the form of every lançamento (entries.py). The rest goes on by itself (../reconciling.py).

Of two people who tap at the same time the first counts. Whoever answers a question after somebody else is told who was first (409), and one
who sends the same twice has done it once.
"""

from __future__ import annotations

import logging
from collections.abc import Awaitable, Callable, Collection, Sequence
from decimal import Decimal
from typing import Any, Protocol

from starlette.exceptions import HTTPException
from starlette.requests import Request
from starlette.responses import Response
from starlette.routing import Route

from .. import banks, bankwords, conferencias, exclusion, metas, paying, reading, undoing, yields
from ..absent import may_move
from ..contas import MAX_NAME, Conta, Contas
from ..engine import NotClear
from ..extrato import last_four
from ..llm import OutOfCredits
from ..models import User
from ..questions import Asking, Question
from ..recognising import Proposed as OfFile
from ..reconciling import MOVES, AboutAbsent, Answered, NotOffered, Reconciling, Settled
from ..store import Outdated as ChangedMeanwhile
from ..store import Store
from ..text import fmt_cents, fmt_money, normalize
from .entries import entry_shown
from .metas import saving_shown
from .wire import (
    AbsentAnswered,
    AbsentShown,
    AnswerDone,
    AnswerOffered,
    AnswerTapped,
    AnswerWritten,
    Choice,
    ConferenciaAsks,
    ConferenciaBehind,
    ConferenciaQuestion,
    ConferenciaShown,
    Doubt,
    Entry,
    ExtratoRead,
    ExtratoShown,
    IsExtrato,
    IsOf,
    Missed,
    MissingFatura,
    MovimentoShown,
    Proposed,
    ProposedCartao,
    ProposedConta,
    SentFatura,
    Stayed,
    Undoing,
    Was,
    YieldsOf,
    answer,
    read,
)

log = logging.getLogger(__name__)

GONE = "Esta conferência não existe mais."
BEGUN = "Esta conferência já começou. Se não quiser continuar, encerre."
UNREAD = "Ainda estou lendo, ou falta uma resposta de vocês sobre o arquivo."
COMPARED = "Este arquivo já foi conferido. Para voltar atrás, desfaça a conferência."
FILE_GONE = "Este arquivo não está mais esperando."
ANSWERED = "Alguém já respondeu."
NO_DOUBT = "Esta movimentação não está mais por responder."
TOO_LATE = "Já passaram os 30 dias para desfazer esta conferência."
LIMIT = "Já cheguei ao meu limite de hoje. Toque em “Pode conferir” de novo amanhã, por favor."

TAKEN = "{} já respondeu esta pergunta."
CHANGED = "Esta resposta não serve mais. Veja como ficou a pergunta."
NOT_CLEAR = "Não deu para entender o que foi. Diga quem recebeu ou pagou e com o que foi, ou toque em Completar."
NOT_LISTED = "Este lançamento não está mais nesta lista."
TAKEN_ENTRY = "{} já respondeu sobre este lançamento."
CHANGED_ENTRY = "Alguém mudou este lançamento agora há pouco. Veja como ficou antes de excluir."
SOMETHING_ELSE = (
    "Isto não parece responder à pergunta. Para falar de outra coisa, escreva na conversa."
)
NO_MODEL = "Não deu para ler a sua resposta agora. Toque em uma das respostas ou tente de novo daqui a pouco."
NO_CREDITS = (
    "Estou sem créditos para ler a sua resposta. Toque em uma das respostas ou em Completar."
)
LIMIT_WORDS = "Já cheguei ao meu limite de hoje. Toque em uma das respostas ou em Completar."


class Explain(Protocol):
    """Engine.explain."""

    def __call__(
        self, doubt: int, words: str, person: User, *, alone: bool = False
    ) -> Awaitable[Answered | None]: ...


class Files(Protocol):
    """What a person says of the extratos of a conferência before they are compared: the Engine. Each raises conferencias.Gone, and those about
    whose one is raise reading.Settled when somebody answered first."""

    def is_extrato(self, reading: int, yes: bool) -> None: ...
    def is_of(self, reading: int, conta: int | None) -> None: ...
    def proposed(self, reading: int) -> OfFile: ...
    def registered(self, conta: int, reading: int | None = None) -> None: ...
    def card_registered(self, cartao: int, reading: int | None = None) -> None: ...
    def discard_reading(self, reading: int, person: str) -> None: ...
    def discard_extrato(self, extrato: int, person: str) -> None: ...
    def go_on_with(self, extrato: int) -> None: ...


def _asks(one: Question) -> dict[str, Any]:
    return {
        "id": one.id,
        "said": one.said,
        "bank": one.doubts[0].text,
        "count": len(one.doubts),
        "fatura": one.doubts[0].conta < 0,
        "answers": [AnswerOffered(code=each.code, label=each.label) for each in one.options],
        "more": [AnswerOffered(code=each.code, label=each.label) for each in one.more],
        "more_called": one.more_called,
        "by_tap": one.by_tap,
        "can_leave": one.doubts[0].why != "not_come",
    }


def _came_to(waits: list[int]) -> str | None:
    return fmt_cents(abs(sum(waits))) if waits else None


def conferencia_shown(store: Store, one: conferencias.Conferencia) -> ConferenciaShown:
    now = Asking(store).now(one.id) if one.step in ("comparing", "asking") else None
    waits = one.waits
    return ConferenciaShown(
        id=one.id,
        step=one.step,
        ended_by=one.ended_by,
        undone_by=one.undone_by,
        extratos=[
            ExtratoShown(
                id=each.id,
                conta=each.name,
                fatura=_fatura(each),
                first=str(each.first),
                last=str(each.last),
                count=each.count,
                new=each.new,
                held=each.held,
                off=None if each.off is None else fmt_cents(each.off),
                closing=None if not each.off else fmt_cents(_way(each) * (each.closing or 0)),
                comes_to=None
                if not each.off
                else fmt_cents(_way(each) * ((each.closing or 0) - each.off)),
                unread=each.unread,
                missed=[Missed(says=m["says"], lines=m["lines"]) for m in each.missed],
            )
            for each in one.extratos
        ],
        readings=[
            ExtratoRead(
                id=each.id,
                file=each.file,
                called=each.called,
                asks=each.asks,
                fatura=each.fatura,
                contas=[Choice(id=number, name=name) for number, name in each.may_be],
                conta=each.conta,
                again=each.again,
                lines=each.lines,
                done=each.done,
                read=each.read,
                working=each.working,
            )
            for each in one.readings
        ],
        can_begin=one.step == "collecting" and bool(one.extratos) and not one.is_reading,
        count=one.count,
        right=one.came["right"],
        corrected=one.came["corrected"],
        added=one.came["added"],
        waits=one.came["waits"],
        out=one.came["out"],
        not_come=one.not_come,
        absent=one.absent,
        waits_out=_came_to([cents for cents in waits if cents < 0]),
        waits_in=_came_to([cents for cents in waits if cents > 0]),
        asks=ConferenciaAsks(**_asks(now[0])) if now else None,
        asks_number=now[1] if now else 0,
        asks_of=now[2] if now else 0,
        missing=[
            MissingFatura(cartao=each.cartao, name=each.name, month=each.month, due=str(each.due))
            for each in (paying.missing(store, one.id) if one.undone_at is None else [])
        ],
    )


def _way(one: conferencias.OfConta) -> int:
    """People read what they owe as an amount, and not as a balance below zero."""
    return -1 if one.fatura else 1


def _fatura(one: conferencias.OfConta) -> SentFatura | None:
    if one.fatura is None:
        return None
    its = one.fatura
    return SentFatura(
        cartao=-one.conta,
        month=its.month,
        open=its.open,
        due=str(its.due),
        total=None if its.total is None else fmt_cents(its.total),
        unknown=list(its.unknown),
    )


def _was(one: conferencias.Seen) -> Was | None:
    if one.came != "corrected":
        return None
    amount = one.before.get("amount")
    return Was(
        amount=None if amount is None else fmt_cents(int(Decimal(str(amount)) * 100)),
        date=one.before.get("date"),
        kind=one.before.get("kind"),
    )


def routes(
    store: Store,
    over_the_limit: Callable[[], Awaitable[bool]],
    explain: Explain,
    files: Files,
) -> list[Route]:
    kept, reconciling, db = conferencias.Conferencias(store), Reconciling(store), store.db

    def the(number: int) -> conferencias.Conferencia:
        try:
            return conferencias.one(db, number if number <= 10**15 else 0)
        except conferencias.Gone as exc:
            raise HTTPException(404, GONE) from exc

    async def look(request: Request) -> Response:
        found = the(request.path_params["id"])
        there = conferencias.movimentos(db, found.id, held=True)
        names = {each.conta: each.name for each in found.extratos}
        doubts = {one.id: one for one in conferencias.all_waiting(db, found.id)}
        numbers = {m.entry for m in there if m.entry}
        not_there = conferencias.absent(db, found.id)
        numbers |= {one.entry for one in not_there}
        stayed = undoing.stayed(db, found.id)
        numbers |= {number for number, _ in stayed}
        entries = {e["id"]: e for e in store.entries(numbers)}
        marks = await store.marks(entries)
        shown = {
            number: entry_shown(entry, marks[number], await store.receipt(entry), None)
            for number, entry in entries.items()
        }

        return answer(
            ConferenciaBehind(
                ledger=db.ledger,
                today=str(db.today()),
                place=found.place,
                conferencia=conferencia_shown(store, found),
                movimentos=[
                    MovimentoShown(
                        number=one.id,
                        date=str(one.day),
                        amount=fmt_cents(abs(one.cents)),
                        way="in" if one.cents > 0 else "out",
                        text=one.text,
                        conta=names[one.conta],
                        fatura=one.conta < 0,
                        digits=one.digits,
                        parcela="/".join(map(str, one.parcela)) if one.parcela else None,
                        follow=one.follow,
                        entry=shown[one.entry] if one.entry else None,
                        adds_up=one.adds_up,
                        saving=saving_shown(metas.saving(db, one.saving)) if one.saving else None,
                        came=one.came,
                        invested=one.entry is not None
                        and bankwords.apart(one.text, ()) == "invested",
                        was=_was(one),
                        doubt=_doubt(doubts[one.doubt]) if one.doubt in doubts else None,
                        left_out=one.left_out,
                        held=one.held,
                    )
                    for one in there
                ],
                yields=[
                    YieldsOf(
                        entry=number,
                        amount=fmt_cents(sum_of.cents),
                        count=sum_of.count,
                        first=str(sum_of.first),
                        last=str(sum_of.last),
                    )
                    for number in sorted({one.entry for one in there if one.adds_up and one.entry})
                    if (sum_of := yields.of_entry(db, number)) is not None
                ],
                questions=[
                    ConferenciaQuestion(
                        **_asks(one),
                        movimentos=[
                            each.movimento for each in one.doubts if each.why != "not_come"
                        ],
                    )
                    for one in Asking(store).of(found.id)
                ],
                absent=_absent(store, not_there, shown),
                undoing=_undoing(undoing.would(store, found)),
                undone_on=str(found.undone_at.astimezone(store.tz).date())
                if found.undone_at
                else None,
                stayed=[
                    Stayed(entry=shown[number], why=why)
                    for number, why in stayed
                    if number in shown
                ],
            )
        )

    def does(what: Callable[..., Any], *more: Callable[[Request], int]) -> Any:
        async def done(request: Request) -> Response:
            found = the(request.path_params["id"])
            number = found.id
            # Looked at here alone: one that has begun goes on to its end.
            if what == kept.begin and found.step == "collecting" and await over_the_limit():
                raise HTTPException(429, LIMIT)
            try:
                what(number, *(each(request) for each in more))
            except conferencias.Unread as exc:
                raise HTTPException(409, UNREAD) from exc
            return answer(conferencia_shown(store, the(number)))

        return done

    async def undo(request: Request) -> Response:
        """While nobody records: nheww may be writing what the model said, or an answer."""
        number = the(request.path_params["id"]).id
        try:
            async with store.recording:
                undoing.undo(store, number, request.state.device)
        except undoing.TooLate as exc:
            raise HTTPException(409, TOO_LATE) from exc
        return answer(conferencia_shown(store, the(number)))

    async def tap(request: Request) -> Response:
        sent = await read(request, AnswerTapped)

        def exclude(entries: Collection[int], same_as: int | None, conferencia: int) -> None:
            entry = min(entries)
            revision = store.revisions([entry])[entry]  # the question was looked at just now
            exclusion.exclude(
                store,
                entry,
                request.state.device,
                revision,
                only=entries,
                conferencia=conferencia,
                same_as=same_as,
            )

        return await answered(
            request,
            lambda number, person: reconciling.answer(
                number, sent.code, person.id, alone=sent.alone, exclude=exclude
            ),
        )

    async def absent(request: Request) -> Response:
        """What to do with lançamentos that the extratos do not have. Excluding is what it is in the whole app: a person confirmed it on their device."""
        number, person = the(request.path_params["id"]).id, request.state.device.person
        sent = await read(request, AbsentAnswered)

        def exclude(entries: Collection[int], same_as: int | None, conferencia: int) -> None:
            [entry] = entries
            # What was added in the place of one that people told is nothing they saw.
            revision = sent.revision if same_as is None else store.revisions([entry])[entry]
            exclusion.exclude(store, entry, request.state.device, revision or 0, conferencia=conferencia, same_as=same_as)  # fmt: skip

        try:
            done = await reconciling.answer_absent(
                number, sent.answer, sent.entries, person.id, to=sent.to, exclude=exclude
            )
        except NotOffered as exc:
            raise HTTPException(409, NOT_LISTED) from exc
        except ChangedMeanwhile as exc:
            raise HTTPException(409, CHANGED_ENTRY) from exc
        except Settled as exc:
            first = await store.person(exc.by) if exc.by else None
            raise HTTPException(409, TAKEN_ENTRY.format(first.name) if first else NOT_LISTED) from exc  # fmt: skip
        shown = conferencia_shown(store, the(number))
        return answer(AnswerDone(said=_said_of(sent, done, shown.step), conferencia=shown))

    def _said_of(sent: AbsentAnswered, done: AboutAbsent, step: str) -> str:
        if len(done.entries) > 1:
            return f"{len(done.entries)} lançamentos mantidos."
        [entry] = store.entries(done.entries)
        what = f"{entry['counterparty']}, {fmt_money(entry['amount'])}"
        if sent.answer == "keep":
            return f"Mantido: {what}."
        if sent.answer == "exclude":
            until = (
                "em até 30 dias"
                if step == "finished"
                else "até 30 dias depois do fim da conferência"
            )
            return f"Excluído: {what}. Dá para restaurar {until}."
        to = sent.to or 0
        name = db.value("SELECT name FROM contas WHERE id = ?1 UNION ALL SELECT name FROM cartoes WHERE id = -?1", to)  # fmt: skip
        file = "na fatura" if to < 0 else "no extrato"
        also = {"found": f", e já apareceu {file}", "absent": f", mas também não está {file}"}
        return f"{what}, agora está em {name}{also.get(done.there or '', '')}."

    async def write(request: Request) -> Response:
        """It is answered when nheww has read it: seconds."""
        sent = await read(request, AnswerWritten)
        if await over_the_limit():
            raise HTTPException(429, LIMIT_WORDS)

        async def told(number: int, person: User) -> Answered:
            try:
                done = await explain(number, sent.text, person, alone=sent.alone)
            except NotClear as exc:
                raise HTTPException(422, NOT_CLEAR) from exc
            except OutOfCredits as exc:
                raise HTTPException(503, NO_CREDITS) from exc
            except (conferencias.Gone, Settled, NotOffered):
                raise
            except Exception as exc:
                log.warning("could not read an answer to a conferência: %s", type(exc).__name__)
                raise HTTPException(503, NO_MODEL) from exc
            if done is None:
                raise HTTPException(422, SOMETHING_ELSE)
            return done

        return await answered(request, told)

    async def answered(
        request: Request, does: Callable[[int, User], Awaitable[Answered]]
    ) -> Response:
        number, person = min(request.path_params["id"], 10**15), request.state.device.person
        try:
            done = await does(number, person)
        except conferencias.Gone as exc:
            raise HTTPException(404, NO_DOUBT) from exc
        except NotOffered as exc:
            raise HTTPException(409, CHANGED) from exc
        except Settled as exc:
            if exc.by != person.id:
                first = await store.person(exc.by) if exc.by else None
                raise HTTPException(409, TAKEN.format(first.name) if first else NO_DOUBT) from exc
            done = Answered(conferencias.waiting(db, number).conferencia)
        shown = conferencia_shown(store, the(done.conferencia))
        return answer(AnswerDone(said=await _said(done), conferencia=shown))

    async def _said(done: Answered) -> str:
        if len(done.recorded) > 1:
            return f"{len(done.recorded)} movimentações registradas."
        if done.recorded:
            [entry] = store.entries(done.recorded)
            return f"Registrado: {entry['counterparty']}, {fmt_money(entry['amount'])}."
        return "Certo, não vou registrar." if done.left else done.said

    async def throw_away(request: Request) -> Response:
        """All of it. -> nothing: its item says who did."""
        try:
            kept.discard(the(request.path_params["id"]).id, request.state.device.person.name)
        except conferencias.Begun as exc:
            raise HTTPException(409, BEGUN) from exc
        return Response(status_code=204)

    def says(what: Callable[[int, Any], None], given: type[IsExtrato | IsOf]) -> Any:
        """The answer to what nheww asks about a file. -> nothing: its item in the conversa says how it is."""

        async def done(request: Request) -> Response:
            said = await read(request, given)
            number = request.path_params["id"]
            try:
                what(number if number <= 10**15 else 0, said.answer)
            except conferencias.Gone as exc:
                raise HTTPException(404, FILE_GONE) from exc
            except reading.Settled as exc:
                raise HTTPException(409, ANSWERED) from exc
            return Response(status_code=204)

        return done

    def with_one(what: Callable[[int, str], None]) -> Any:
        """Something that is done with one of its extratos. -> nothing."""

        async def done(request: Request) -> Response:
            try:
                what(min(request.path_params["id"], 10**15), request.state.device.person.name)
            except conferencias.Gone as exc:
                raise HTTPException(404, FILE_GONE) from exc
            except conferencias.Begun as exc:
                raise HTTPException(409, COMPARED) from exc
            return Response(status_code=204)

        return done

    async def propose(request: Request) -> Response:
        """For the form of a conta or a cartão, and for no other answer: it has the whole number, which no device keeps."""
        number = min(request.path_params["id"], 10**15)
        try:
            says = files.proposed(number)
        except conferencias.Gone as exc:
            raise HTTPException(404, FILE_GONE) from exc
        except reading.Settled as exc:
            raise HTTPException(409, ANSWERED) from exc
        row = db.row(
            "SELECT a.* FROM readings r JOIN attachments a ON a.id = r.attachment_id WHERE r.id = ?1",
            number,
        )
        assert row is not None  # noqa: S101 - it was there just now
        people, contas = await store.people(), Contas(store).all()
        return answer(proposed(says, conferencias.file_name(row), people, contas))

    return [
        Route(
            "/api/conferencias/files/{id:int}/is-extrato",
            says(files.is_extrato, IsExtrato),
            methods=["POST"],
        ),
        Route("/api/conferencias/files/{id:int}/conta", says(files.is_of, IsOf), methods=["POST"]),
        Route("/api/conferencias/files/{id:int}/proposed", propose, methods=["GET"]),
        Route(
            "/api/conferencias/files/{id:int}/discard",
            with_one(files.discard_reading),
            methods=["POST"],
        ),
        Route(
            "/api/conferencias/extratos/{id:int}/discard",
            with_one(files.discard_extrato),
            methods=["POST"],
        ),
        Route(
            "/api/conferencias/extratos/{id:int}/go-on",
            with_one(lambda number, _: files.go_on_with(number)),
            methods=["POST"],
        ),
        Route("/api/conferencias/{id:int}/discard", throw_away, methods=["POST"]),
        Route("/api/conferencias/doubts/{id:int}/tap", tap, methods=["POST"]),
        Route("/api/conferencias/doubts/{id:int}/write", write, methods=["POST"]),
        Route("/api/conferencias/{id:int}", look, methods=["GET"]),
        Route("/api/conferencias/{id:int}/begin", does(kept.begin), methods=["POST"]),
        Route("/api/conferencias/{id:int}/absent", absent, methods=["POST"]),
        Route("/api/conferencias/{id:int}/end", does(reconciling.end, _person), methods=["POST"]),
        Route("/api/conferencias/{id:int}/undo", undo, methods=["POST"]),
    ]


def proposed(says: OfFile, file: str, people: Sequence[User], contas: Sequence[Conta]) -> Proposed:
    """What the file says, and what follows from it: who that is by the name of the holder, and a name nobody has used."""
    first = normalize(says.holder).split()[:1]
    whose = [one.id for one in people if normalize(one.name).split()[:1] == first and first]
    if len(people) == 1:
        whose = [people[0].id]
    if says.of == "cartao":
        same = [one.id for one in contas if banks.same(one.bank, says.bank)]
        return Proposed(
            file=file,
            conta=None,
            cartao=ProposedCartao(
                name=says.bank[:MAX_NAME],
                conta=same[0] if len(same) == 1 else None,
                digits=says.digits,
                person=whose[0] if len(whose) == 1 else None,
                closes=says.closes,
                due=says.due,
            ),
        )
    taken = {normalize(one.name) for one in contas}
    names = [says.bank, f"{says.bank} final {last_four(says.number)}"] if says.bank else []
    if not last_four(says.number):
        names = names[:1]
    return Proposed(
        file=file,
        conta=ProposedConta(
            name=next(
                (one for one in names if normalize(one) not in taken and len(one) <= MAX_NAME), ""
            ),
            bank=says.bank,
            agency=says.agency[:10],
            number=says.number[:25],
            kind=says.kind,
            owners=whose if len(whose) == 1 else [],
            holders=[says.holder] if says.holder else [],
        ),
        cartao=None,
    )


def _undoing(one: undoing.Undoing | None) -> Undoing | None:
    if one is None:
        return None
    why = [each for _, each in one.stays]
    return Undoing(
        back=len(one.back),
        out=len(one.out),
        changed=why.count("changed"),
        elsewhere=why.count("elsewhere") - len(one.less),
        less=len(one.less),
        until=str(one.until) if one.until else None,
    )


def _absent(
    store: Store, those: Sequence[conferencias.Absent], shown: dict[int, Entry]
) -> list[AbsentShown]:
    names = {row["id"]: row["name"] for row in store.db.rows("SELECT id, name FROM contas UNION ALL SELECT -id, name FROM cartoes")}  # fmt: skip
    return [
        AbsentShown(
            entry=shown[one.entry],
            fatura=all(conta < 0 for conta in one.contas),
            contas=[names[conta] for conta in one.contas],
            to=[Choice(id=conta, name=names[conta]) for conta in may_move(store, one.entry, one.contas)]
            if one.said is None
            else [],
            said=one.said,
            by=one.by,
        )
        for one in those
        if one.entry in shown
    ]  # fmt: skip


def _doubt(one: conferencias.Waiting) -> Doubt:
    return Doubt(
        id=one.id,
        why=one.why,
        kind="transfer"
        if one.why in MOVES
        else "expense"
        if one.cents < 0
        else "refund"
        if one.conta < 0
        else "income",
        counterparty=one.counterparty,
        method=one.method,
        conta=one.conta if one.conta > 0 else None,
        cartao=conferencias.cartao_of(one.conta),
    )


def _person(request: Request) -> int:
    return request.state.device.person.id
