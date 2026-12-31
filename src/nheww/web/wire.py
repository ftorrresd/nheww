"""What the web app and the program send each other, as JSON.

web/src/api-types.ts is made from these models (`make types`), and `make lint` fails while the
two differ.
"""

from __future__ import annotations

import re
from datetime import datetime, timedelta
from typing import Annotated, Literal, cast

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    StringConstraints,
    ValidationError,
    model_validator,
)
from starlette.datastructures import Headers
from starlette.exceptions import HTTPException
from starlette.requests import Request
from starlette.responses import JSONResponse, PlainTextResponse, Response

from ..cotas import MAX_NAME as MAX_COTA
from ..metas import MAX_NAME as MAX_META
from ..models import (
    MAX_CATEGORY,
    MAX_CATEGORY_DESCRIPTION,
    MAX_COUNTERPARTY,
    MAX_DESCRIPTION,
    Activity,
    Device,
    Kept,
)
from ..relatorios import MAX_NAME as MAX_RELATORIO
from ..relatorios import MAX_TEXT
from ..tools import Method


class Wire(BaseModel):
    # An error never repeats what was sent, which may be a password.
    model_config = ConfigDict(extra="forbid", frozen=True, hide_input_in_errors=True)


Typed = Annotated[str, StringConstraints(max_length=200)]


class LogIn(Wire):
    login: Typed
    password: Typed


class Person(Wire):
    id: int
    name: str


class LoggedIn(Person):
    """The person this device is of, and the clock it shows every day and hour on."""

    timezone: str  # the casa's (NHEWW_TIMEZONE), as "America/Manaus"


class NewPassword(Wire):
    current: Typed
    new: Typed


class DeviceInfo(Wire):
    id: int
    name: str
    this: bool  # the one that is asking
    last_used_at: datetime


class Devices(Wire):
    devices: list[DeviceInfo]


class AtalhoInfo(Wire):
    made_at: datetime
    last_used_at: datetime | None  # None: not yet


class AtalhoShown(Wire):
    """The atalho of the person who asks."""

    atalho: AtalhoInfo | None


class NewAtalho(Wire):
    """Told this one time: only its hash is kept."""

    code: str


class Note(Wire):
    """Something nheww was asked to remember."""

    id: int
    text: str
    by: str | None  # who asked for it
    at: datetime


class Notes(Wire):
    notes: list[Note]  # the newest first


# Any text this long fits LARGEST_BODY (app.py), whatever it is made of. The web app has the same
# number (web/src/writing.tsx).
LONGEST_MESSAGE = 10_000


MOST_FILES = 10  # in one message; the web app has the same number (web/src/attach.tsx)


class Uploaded(Wire):
    """What a file is called from now on: the message it goes with says it."""

    file: str


class SentFile(Wire):
    file: Annotated[str, StringConstraints(pattern=r"^[0-9a-f]{64}\.[a-z]{3,4}$")]  # Uploaded.file
    name: Annotated[str, StringConstraints(max_length=300)] | None = None  # the device's
    # The SHA-256 of what the device reduced it from, by which the same picture is recognised.
    original: Annotated[str, StringConstraints(pattern=r"^[0-9a-f]{64}$")] | None = None


class NewMessage(Wire):
    # Made on the device: a message sent again with the same one is the same message.
    key: Annotated[str, StringConstraints(pattern=r"^[A-Za-z0-9_-]{8,64}$")]
    text: Annotated[str, StringConstraints(max_length=LONGEST_MESSAGE)]
    # The place of the item it replies to.
    reply_to: Annotated[int, Field(strict=True, ge=1, le=10**15)] | None = None
    # The question of a conferência (`ConferenciaAsks.id`) that was on the screen when the person began to write.
    asked: Annotated[int, Field(strict=True, ge=1, le=10**15)] | None = None
    files: Annotated[list[SentFile], Field(max_length=MOST_FILES)] = []

    @model_validator(mode="after")
    def says_something(self) -> NewMessage:
        if not self.text.strip() and not self.files:
            raise ValueError("neither words nor files")
        return self


class File(Wire):
    """A picture or a document of the conversa, at /api/files/<id>; /api/files/<id>/small is a
    picture as small as the conversa shows it."""

    id: int
    kind: Literal["image", "document"]
    what: str | None  # what a document is, as it stands alone: "PDF", "Arquivo de texto"
    name: str | None  # of a document
    size: int | None  # bytes
    width: int | None  # of a picture
    height: int | None
    kept: bool  # False: there is nothing to open
    erased: bool  # it went for good with the last lançamento it documented
    expired: bool  # its 6 months were over. Neither of the two: it was lost in a restore
    until: str | None  # the last day it can be opened: "2027-05-31"; None also if none is certain


State = Literal["over", "running", "coming"]


class Audio(Wire):
    """Of a message that somebody spoke. The audio itself cannot be opened: it is kept only until
    its words are the message's text ("heard"). "waiting": it is being transcribed; "later": that did not
    work, and is going to be tried again; "nothing": no words were understood in it; "failed": it
    was given up."""

    seconds: int
    state: Literal["waiting", "later", "heard", "nothing", "failed"]


class SavingShown(Wire):
    """Money put into a meta, or taken out of it. It is no lançamento."""

    number: int
    meta: int
    name: str  # the meta's
    what: Literal["in", "out"]
    amount: str
    date: str
    time: str | None
    person: str  # who put it in, or took it out
    excluded: bool
    edited: bool
    closing: bool  # the meta was removed, and this is all that was in it
    fixed: bool  # its meta is not there any more: nothing of this changes
    revision: int


class Entry(Wire):
    """A lançamento, as the ledger has it now. Its line shows it; every word is for the person."""

    number: int
    kind: Literal["expense", "income", "transfer", "refund"]
    amount: str  # "1.234,56", in reais, whichever way it went
    counterparty: str
    categories: list[str]  # in their order: the line has the drawing of the first
    category: str | None  # all of them in one text, "Restaurantes, Viagem"
    method: str | None  # "Crédito em 3x"; None: nobody said
    date: str  # "2026-12-01", the household's
    person: str | None  # who paid or received
    excluded: bool
    edited: bool  # somebody corrected it in the app
    revision: int  # another one after every change; a change to it is asked for with this
    # What this item of the conversa tells of it. "a excluir": nheww was asked to exclude it, and
    # leaves that to a person; "excluído": somebody then did. None: outside the conversa.
    done: Literal["registrado", "atualizado", "restaurado", "a excluir", "excluído"] | None
    receipt: File | None  # what it was read from
    # Of a purchase in parcelas: how many of them count, 0 for any other lançamento. `whole`: this is
    # the purchase, with all of them in its amount, and not one of its parcelas.
    parcelas: int
    whole: bool
    coming: bool  # its month did not begin: known already, and not spent yet


class Changed(Wire):
    what: str  # "Valor"
    before: str | None  # "R$ 45,00"
    after: str | None


class Happened(Wire):
    revision: int  # the one the lançamento had from then on
    # The last two: when the conferência was undone, this was taken back, or it stayed.
    done: Literal[
        "registrado", "atualizado", "excluído", "restaurado", "conferido", "desfeito", "mantido"
    ]
    person: str | None  # None: it is not known any more, or nobody did it
    by_nheww: bool  # because that person asked it to
    conferencia: int | None  # the one that did it, or that was undone
    at: datetime
    changes: list[Changed]
    parcela: int | None  # done to this one alone, in the history of a whole purchase


class Parcela(Wire):
    number: int  # of its lançamento
    which: int  # the 2 of "2 de 10"
    amount: str  # "300,00"
    date: str
    excluded: bool
    state: State  # of its month


class OnFatura(Wire):
    """The fatura a lançamento is on."""

    cartao: int
    month: str
    due: str


class BankSays(Wire):
    """What the extrato has of a lançamento."""

    amount: str  # "45,90"
    date: str
    adds_up: int  # how many movimentos: the yields of a month, whose sum `amount` is and whose last day `date`. 0: it is of one


class EntryDetail(Wire):
    """All there is about a lançamento, and what the form to correct it begins with."""

    entry: Entry
    description: str
    notes: str | None
    method_code: str
    cartao: str | None  # of a purchase by credit card, or whose fatura a transfer paid
    cartao_id: int | None
    conta: str | None  # that the money left or reached; of a transfer, the one it left
    conta_id: int | None
    conta_filled: bool  # by nheww: nobody said it, and it follows the person
    to_conta: str | None  # of a transfer, the one it reached
    to_conta_id: int | None
    to_conta_filled: bool
    fatura: OnFatura | None  # of one lançamento, not of a whole purchase in parcelas
    installments: int | None
    person_id: int | None
    time: str | None  # the hour it happened, "20:14"; None when nobody knows it
    recorded_at: datetime  # when nheww put it in the ledger, whenever it happened
    restorable_until: str | None  # of an excluded one, the last day: "2026-12-31"
    history: list[Happened]
    purchase: list[
        Parcela
    ]  # all that are recorded of it, whichever is shown; empty when not in parcelas
    unknown_parcelas: list[
        int
    ]  # the first ones, when only the later ones are known: a fatura had them, and nobody told the purchase
    divisible: bool  # the number of parcelas can be corrected
    kind_stays: bool  # and the kind cannot
    today: str  # in the casa
    together: int  # how many were excluded with it, itself included, and come back with it
    bank: BankSays | None  # None: no extrato has it, or it is a whole purchase
    refund_of: Entry | None  # of an estorno, the purchase it gives back, when it is known
    refunds: list[Entry]  # of a purchase, the estornos that gave back all of it or a part


Revision = Annotated[int, Field(strict=True, ge=1, le=10**15)]


Kind = Literal["expense", "income", "transfer", "refund"]
CategoryName = Annotated[
    str, StringConstraints(max_length=MAX_CATEGORY, strip_whitespace=True)
]  # of one on the list, or of a new one
CategoryNames = Annotated[list[CategoryName], Field(max_length=100)]  # all it is to have, in order
CartaoId = Annotated[int, Field(strict=True, ge=1, le=10**15)]
ContaId = Annotated[int, Field(strict=True, ge=1, le=10**15)]


class EntryCorrection(Wire):
    """What the person changed, and nothing else. `revision` is the one they last saw."""

    revision: Revision
    # The defaults are never read: what was not sent stays as it is.
    kind: Kind = "expense"
    amount: Annotated[str, StringConstraints(max_length=30, strip_whitespace=True)] = (
        ""  # as it was typed: "1.234,56"
    )
    date: Annotated[str, StringConstraints(max_length=20)] = ""
    time: Annotated[str, StringConstraints(max_length=20)] = ""  # "20:14"; empty = not known
    description: Annotated[
        str, StringConstraints(max_length=MAX_DESCRIPTION, strip_whitespace=True)
    ] = ""
    counterparty: Annotated[
        str, StringConstraints(max_length=MAX_COUNTERPARTY, strip_whitespace=True)
    ] = ""
    categories: CategoryNames = []
    category: CategoryName = ""  # what an app of before #93 sends, which knows one: filed.py
    # Of `categories`, the ones that are not on the list as the form had it: a person wrote them, and they are
    # created. Any other that is not there was removed meanwhile. None: an app of before, which does not tell.
    new_categories: CategoryNames | None = None
    method: Method = "unknown"
    cartao: CartaoId | None = None  # None: another one, that is not registered
    conta: ContaId | None = None  # None: not known
    to_conta: ContaId | None = None
    installments: Annotated[int, Field(strict=True, ge=1, le=120)] | None = None
    person: Annotated[int, Field(strict=True, ge=1, le=10**15)] = 0
    # The whole purchase, and not only this parcela: then `amount` is what all of them cost, and
    # `date` the day of the first. A new number of parcelas is always of the whole.
    whole: bool = False


MonthText = Annotated[str, StringConstraints(pattern=r"^2[01]\d\d-(0[1-9]|1[0-2])$")]


class WhichPrevisto(Wire):
    fixo: Annotated[int, Field(strict=True, ge=1, le=10**15)]
    month: MonthText


class NewEntry(Wire):
    """The same form, empty until a person filled it in. What is missing is refused in words
    (`Unfit`), so nothing here says what has to be there."""

    # Made on the device when the form opened: sent again with the same one, it is the same lançamento.
    key: Annotated[str, StringConstraints(pattern=r"^[A-Za-z0-9_-]{8,64}$")]
    kind: Kind
    amount: Annotated[str, StringConstraints(max_length=30, strip_whitespace=True)]
    date: Annotated[str, StringConstraints(max_length=20)]
    time: Annotated[str, StringConstraints(max_length=20)] = ""  # empty = not known
    description: Annotated[
        str, StringConstraints(max_length=MAX_DESCRIPTION, strip_whitespace=True)
    ]
    counterparty: Annotated[
        str, StringConstraints(max_length=MAX_COUNTERPARTY, strip_whitespace=True)
    ]
    categories: CategoryNames = []
    category: CategoryName = ""  # as in EntryCorrection
    new_categories: CategoryNames | None = None  # as in EntryCorrection
    method: Method
    # The credit card it was paid with, or whose fatura a transfer paid. None: one that is not registered.
    # Not sent: nobody said, which is the only one there is.
    cartao: CartaoId | None = None
    # The conta the money left or reached, and the one a transfer reached. None: not known. Not sent: nobody
    # said, and nheww fills in what it can (../moved.py).
    conta: ContaId | None = None
    to_conta: ContaId | None = None
    person: Annotated[int, Field(strict=True, ge=1, le=10**15)]
    # In parcelas: how many it was divided into, how many of them are still to be paid ("faltam 4 de
    # 10": only those are recorded, the next one on `date`), and whether `amount` is of each one.
    installments: Annotated[int, Field(strict=True, ge=1, le=120)] | None = None
    left: Annotated[int, Field(strict=True, ge=1, le=120)] | None = None
    each: bool = False
    # The lançamentos like it that the person was shown (`Alike`), and said are others.
    seen: Annotated[list[int], Field(max_length=100)] = []
    # Likewise of the previstos: the one the person said it is, and the ones it is not.
    previsto: WhichPrevisto | None = None
    # The doubt of a conferência that this completes (`Doubt.id`). The amount and the conta are then the bank's.
    doubt: Annotated[int, Field(strict=True, ge=1, le=10**15)] | None = None
    # Is it the same of all the movimentos that its question is about?
    alike: bool = False
    not_previstos: Annotated[list[WhichPrevisto], Field(max_length=100)] = []


class Added(Wire):
    detail: EntryDetail
    new: bool  # False: this form had been sent before, and this is what was recorded then
    expected: str | None  # in words, which previsto it was


class Alike(Wire):
    """It may be one of these, and nothing was recorded: the person says."""

    error: str
    alike: list[Entry]
    previstos: list[Previsto]  # or these, and then no `alike`


class Seen(Wire):
    """What the person had before them when they decided to exclude it."""

    revision: Revision
    whole: bool = False  # with all the parcelas of its purchase


class MethodName(Wire):
    code: Method
    name: str


class WhichCartao(Wire):
    id: int
    name: str
    conta: int  # the one that pays it


class WhichConta(Wire):
    id: int
    name: str
    principal_of: list[int]  # the people whose principal one it is


class Choices(Wire):
    """What a form for a lançamento can offer."""

    categories: list[str]  # the most used first, like the next one
    counterparties: list[str]
    methods: list[MethodName]
    people: list[Person]
    cartoes: list[WhichCartao]
    contas: list[WhichConta]
    today: str  # in the casa
    now: str  # there too, "20:14"


class Unfit(Wire):
    """A form that cannot be saved as it is."""

    error: str
    field: Literal[
        "amount",
        "description",
        "counterparty",
        "category",
        "name",
        "limit",
        "categories",
        "cotas",
        "date",
        "time",
        "day",
        "due",
        "cartao",
        "conta",
        "to_conta",
        "digits",
        "bank",
        "agency",
        "number",
        "owners",
        "text",
    ]


class Outdated(Wire):
    """Somebody changed the lançamento meanwhile, and nothing was done. `now` is how it is."""

    error: str
    now: EntryDetail


class Question(Wire):
    """What nheww asked, in the `text` of its item."""

    id: int
    options: list[str]  # ready answers, to tap
    waits: bool  # it can be answered, by anyone
    answer: str | None
    by: str | None  # who answered


class Pending(Wire):
    """What is known of a lançamento that cannot be recorded yet, because a detail is missing."""

    kind: Literal["expense", "income", "transfer", "refund"] | None
    amount: str | None  # as in Entry, like the rest
    counterparty: str | None
    description: str | None
    categories: list[str]  # as in Entry, like the next one
    category: str | None
    method: str | None
    date: str | None  # None: a person has to say which of two days it was
    person: str | None
    discarded_by: str | None  # who gave it up; None: it waits


class Reaction(Wire):
    person: Person
    emoji: str


class MergeOffer(Wire):
    """nheww was asked to merge two categorias, and leaves it to a person: their ids."""

    source: int  # its lançamentos go to the other one, and it off the list
    into: int


class ToDownload(Wire):
    """The link that nheww put in the conversa: a period, filters and a format of the full list, as `Search` and `Download` have
    them. The app makes the address of it."""

    period: str
    words: str
    kind: Literal["expense", "income", "transfer", "refund"] | None
    categories: list[str]
    person: str | None
    method: str | None
    format: Literal["xlsx", "csv", "json"]


class Lines(Wire):
    """Some lines of a text, from the first to the last of them, counted from 0."""

    first: int
    last: int


class Previsto(Wire):
    """What a fixo gives in one month: expected, and in no total. One that waits and whose `date` is over
    is late, which the app says by the day it is there."""

    fixo: int
    month: str  # "2026-12"; with the fixo, which one it is
    kind: Literal["expense", "income"]
    name: str
    counterparty: str
    categories: list[str]  # as in Entry, like the next one
    category: str | None
    date: str  # when it is expected
    amount: str  # "2.400,00"; what it came to, once it is confirmed
    estimate: bool  # the amount varies: the real one is asked for
    state: Literal["waiting", "confirmed", "dismissed"]
    by: str | None  # who confirmed it, or said that there was none that month
    soon: bool  # of this month, of one before it or of the next: it can be confirmed already


class Missed(Wire):
    """What of a file was not read."""

    says: str
    lines: list[str]  # as they are in the file


ExtratoId = Annotated[int, Field(strict=True, ge=1, le=10**15)] | None
ContaKind = Literal["checking", "savings", "investment"]


class SentFatura(Wire):
    """What an extrato has that is the fatura of a cartão."""

    cartao: int
    month: str  # "2026-12"
    open: bool  # it was still open when the file was made
    due: str  # the day, as the bank has it or as the cartão has it
    total: str | None  # what is to be paid; None: the file does not say it
    unknown: list[str]  # the last digits on it that are of no cartão


class MissingFatura(Wire):
    """A conta paid it, and nobody sent it."""

    cartao: int
    name: str  # of the cartão
    month: str
    due: str


class ExtratoShown(Wire):
    """An extrato of a conta, or the fatura of a cartão, in a conferência."""

    id: int
    conta: str  # its name, or that of its cartão
    fatura: SentFatura | None  # None: it is of a conta
    first: str  # "2026-11-01"
    last: str
    count: int  # movimentos
    new: int  # how many of them no extrato before it in this conferência has
    held: bool  # its sum is wrong: it is not compared before a person says to go on with it
    # How much the closing balance is above what the movimentos come to: "0,00" when the sum is right, "-12,30".
    # None: there is no balance to check it with.
    off: str | None
    # With a sum that is wrong, what it is made of: the balance the bank gives, and the one that the movimentos come to.
    closing: str | None
    comes_to: str | None
    unread: int  # rows of the file that could not be read
    missed: list[Missed]


class Choice(Wire):
    id: int
    name: str


class IsExtrato(Wire):
    """Is this file an extrato?"""

    answer: bool


class IsOf(Wire):
    """Which conta, or cartão, is it of? None: none of those."""

    answer: int | None


class ExtratoRead(Wire):
    """An extrato of a conferência that is not read yet, or that a person is asked something about."""

    id: int
    file: str  # "extrato.csv", or "a foto"
    called: str  # "Nubank, final 5678": as far as the file says whose it is
    # Whether it is an extrato at all, which conta it is of, or to register its conta, or the cartão of a fatura (`Proposed`).
    asks: Literal["is_one", "conta", "cartao", "new_conta", "new_cartao"] | None
    fatura: bool  # it is of a cartão
    contas: list[
        Choice
    ]  # to choose from: of "new_conta" and "new_cartao" all there are, because it may be registered in another way
    conta: str | None  # the name of its conta, or its cartão, once it is known
    again: bool  # the sum was wrong, and it is read once more
    lines: int  # 0: not opened yet
    done: int  # how many were read
    read: bool  # all of it
    working: bool  # nheww is still at it, whatever is asked


class ProposedConta(Wire):
    """What an extrato says of its conta, to fill in the form of a new one. "" and []: it does not say, and people do."""

    name: str
    bank: str
    agency: str
    number: str
    kind: ContaKind
    owners: list[int]
    holders: list[str]


class ProposedCartao(Wire):
    """The same of a cartão, by its fatura."""

    name: str
    conta: int | None  # the one that may pay it, when only one is of that bank
    digits: str
    person: int | None  # who uses it
    closes: int | None
    due: int | None


class Proposed(Wire):
    file: str
    conta: ProposedConta | None  # one of the two
    cartao: ProposedCartao | None


class AnswerOffered(Wire):
    code: str  # what AnswerTapped sends
    label: str


class ConferenciaAsks(Wire):
    """A question of a conferência, about one movimento or several that the bank calls the same."""

    id: int  # one of its doubts
    said: str  # "3 Pix de R$ 80,00 para Ronalda, em 05/11, 12/11 e 19/11. Foram de quê?"
    bank: str  # the bank's words of the first
    count: int  # movimentos
    fatura: bool  # on the fatura of a cartão, and not on the extrato of a conta
    answers: list[AnswerOffered]
    more: list[AnswerOffered]  # the less likely ones, to be shown when `more_called` is tapped
    more_called: str
    by_tap: bool  # only the answers serve, and no words
    can_leave: (
        bool  # it may be left without a lançamento: not a parcela that did not come, which is one
    )


class AnswerTapped(Wire):
    """To the question of a doubt, or about that one alone."""

    code: Annotated[
        str, StringConstraints(min_length=1, max_length=40)
    ]  # "leave": no lançamento is to be made
    alone: bool = False


class AnswerWritten(Wire):
    text: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=1000)]
    alone: bool = False


class AbsentAnswered(Wire):
    """What to do with lançamentos that the extratos do not have. Several are only kept, all in one tap."""

    answer: Literal["keep", "exclude", "move"]
    entries: Annotated[
        list[Annotated[int, Field(strict=True, ge=1, le=10**15)]],
        Field(min_length=1, max_length=5000),
    ]
    revision: int | None = None  # to exclude it: of the lançamento that the person saw
    to: int | None = None  # to move it: a conta, or a cartão below zero


class ConferenciaShown(Wire):
    """The extratos of the casa, compared with the ledger. "collecting": it waits for "Pode conferir", or for ten minutes without another
    file; "comparing": nheww is at it; "asking": what `waits` is for people, or some of its extratos do; "finished"."""

    id: int
    step: Literal["collecting", "comparing", "asking", "finished"]
    ended_by: str | None  # of a finished one: None when it ended by itself
    undone_by: str | None  # somebody undid it: it is finished, and nothing came of it
    extratos: list[ExtratoShown]
    readings: list[ExtratoRead]
    # It only waits for "Pode conferir": what is asked about one extrato holds up no other.
    can_begin: bool
    count: int  # movimentos, each once; without those of an extrato that is `held` while the others go on
    # What they came to (see MovimentoShown.came).
    right: int
    corrected: int
    added: int
    waits: int
    out: int
    not_come: int  # parcelas that are not on their fatura, which people are asked about
    absent: int  # lançamentos that the extratos should have and have not, which nobody answered
    # What those that wait come to: "640,00". They are in no total. None: none does.
    waits_out: str | None
    waits_in: str | None
    # The question of now, which one it is and of how many. Also while an extrato that joined is compared.
    asks: ConferenciaAsks | None
    asks_number: int
    asks_of: int
    missing: list[MissingFatura]  # until somebody sends them


class Opens(Wire):
    """What a line of the conversa is about: its form opens from there, at once at the step that removes it if `removing`.
    It may be gone by then."""

    of: Kept
    id: int
    removing: bool


class Item(Wire):
    """One item of the conversa. `id` is its place, and `changed` the number of its latest
    change, from the same count. The line of a lançamento has its `entry`, and no `text`. The
    line of a pending one has `pending`, its question and that one's `text`, and has the `entry`
    instead once it is recorded. So has the line of a `previsto`, whose `text` says it in words. With `files`, the text is what was written with them, and may be
    empty."""

    id: int
    changed: int
    author: Person | None  # None is nheww
    by: Person | None  # who added this lançamento by hand, with the form
    key: str | None  # the one its author's device gave it
    text: str
    blocks: list[Lines]  # what nheww laid out in its `text`: its tables, mostly
    titled: bool  # the first line of the `text` is the name of a relatório
    entry: Entry | None
    pending: Pending | None
    question: Question | None
    saving: SavingShown | None  # the line of what was put into a meta: its `text` says it in words
    conferencia: ConferenciaShown | None  # likewise: the item of one
    merge: MergeOffer | None  # what a person can confirm under its `text`
    previsto: Previsto | None
    fixo: Literal["create", "change", "end"] | None  # likewise: what it does to a fixo
    opens: Opens | None
    download: ToDownload | None  # the link under its `text`
    files: list[File]
    audio: Audio | None
    quote: int | None  # the place of the item shown above it, which it replies to
    deleted: bool  # by its author, for everyone: nothing is left but who wrote it and when
    reactions: list[Reaction]  # one for each person at most, in the order they first reacted
    sent_at: datetime
    # When the message it came from was sent, or `sent_at` when it came from none. The line of a
    # lançamento says its day when that is another one than this one's.
    message_at: datetime


class Find(Wire):
    """What somebody looks for in the conversa. In the body, like `Search`."""

    words: Typed
    before: Annotated[int, Field(strict=True, ge=1, le=10**15)] | None = None  # Finds.before


class Span(Wire):
    text: str
    match: bool  # it is one of the words


class Result(Wire):
    """One thing that has the words, and the item of the conversa to go to."""

    place: int
    file: int | None  # with `place`, what tells this result from the others
    kind: Literal["message", "entry", "file"]
    file_kind: Literal["image", "document"] | None
    author: Person | None  # None is nheww. Of an "entry": who told it
    at: datetime
    title: list[Span]  # the contraparte, or what a file is called; empty when it has no name
    amount: list[Span]  # of an "entry"; empty while it is not known
    text: list[Span]  # the words around the match; empty when only the title has it
    state: Literal["excluded", "pending", "discarded"] | None  # of an "entry"
    # The file it is, or the one `text` was read from, cannot be opened any more: its 6 months were
    # over, or it was lost in a restore.
    gone: Literal["expired", "lost"] | None


class Finds(Wire):
    results: list[Result]  # the newest first
    count: int  # of all there are, and not only these
    before: int | None  # what to ask for to get the next ones; None: there are none
    # The words as they were looked for, to mark them in the conversa: small, without accents, and
    # an amount in every way it can be written.
    words: list[str]


class Tap(Wire):
    """An answer chosen among the options of a question."""

    question: Annotated[int, Field(strict=True, ge=1, le=10**15)]
    option: Annotated[int, Field(strict=True, ge=0, le=100)]  # counted from 0


class Discard(Wire):
    """A person gives up a pending entry."""

    place: Annotated[int, Field(strict=True, ge=1, le=10**15)]  # of its line


Place = Annotated[int, Field(strict=True, ge=1, le=10**15)]  # of an item


class React(Wire):
    """The person's only reaction to an item from now on. None: they take it back."""

    place: Place
    emoji: Annotated[str, StringConstraints(max_length=80)] | None


class Delete(Wire):
    """Whoever wrote a message deletes it for everyone, for good."""

    place: Place


class Came(Wire):
    """What stays when a message is deleted."""

    entries: int  # lançamentos recorded from it
    pending: int  # entries it began, which still wait for a detail
    savings: int  # times money was put into a meta or taken out of it


class Piece(Wire):
    """Some of the conversa. What a quote shows is read from the original, which may be far from
    the reply: `quoted` are the originals of `items` that are not among them."""

    items: list[Item]
    quoted: list[Item]


class Newer(Piece):
    after: int | None  # what to ask for to get the page after this one; None: there is none


class Page(Piece):  # by place
    before: int | None  # what to ask for to get the page before this one; None: there is none


class Around(Page, Newer):
    """An item with the ones before and after it."""


class Written(Wire):
    place: int
    text: str


class Mine(Wire):
    """What the person who asks wrote, to be sent again."""

    texts: list[Written]  # by place
    before: int | None  # what to ask for to get the ones before these; None: there are none


Reached = Annotated[int, Field(strict=True, ge=0, le=10**15)]


class Reach(Wire):
    """What a device has of the conversa, and what of it was on its screen: the places of the
    last ones."""

    delivered: Reached
    read: Reached


class PersonReach(Reach):
    """The same of a person: the furthest of all the devices they ever had."""

    person: int


class Opening(Page):
    people: list[Person]
    reached: list[PersonReach]  # nobody who never had any of it
    at: int  # the number of the latest change: the live feed goes on from it
    restored: str  # as in News


class Doing(Wire):
    """What a person is doing in the conversa at this moment, and nothing of what they write. A
    device says it again while it goes on."""

    what: Activity


class PersonDoing(Doing):
    person: int


class News(Piece):
    """One event of the live feed. `items` were added or changed, and with them the device is at
    `at`. One with a lower `at` than the device's own, or another `restored`, says that the conversa
    is another one (a copy of the database was restored): it has to be opened again."""

    at: int
    restored: str  # when it was last put back from a copy; "": never
    working: bool  # nheww is working on somebody's message at this moment
    doing: list[PersonDoing]  # the others, at this moment
    people: list[Person]  # as in Opening: somebody may join the casa meanwhile
    reached: list[PersonReach]  # as in Opening
    ledger: int  # higher after every change to the ledger, whether the conversa shows it or not
    now: datetime  # by the program's clock: the one of the device may be wrong
    today: str  # "2026-12-01", in the casa
    timezone: str  # as in LoggedIn: the setting may have changed since


class PeriodShown(Wire):
    """The days that figures are of. The texts are what the Painel is asked for: its own, the
    periods right before and after it, and the month, the week and the year to go to from it."""

    text: str
    kind: Literal["month", "week", "year", "dates"]
    first: str  # "2026-12-01"
    last: str
    state: State
    earlier: str
    later: str
    month: str
    week: str
    year: str


class MonthShown(Wire):
    month: str  # "2026-12"
    spending: str  # "1.234,56"; "-50,00" when more came back in estornos than was spent
    size: int  # 1000 is the month with the most, with what it still expects
    state: State  # of a coming one, `spending` is what is committed: recorded for it, or expected
    still: str | None  # what this month still expects to spend until its end; None: nothing
    still_size: int  # of the same 1000, on top of the other
    total: str  # the two together, which is how high the column is
    estimate: bool  # an amount that nobody knows yet is in one of the two


class Share(Wire):
    """A part of the spending: a categoria, a person or a payment method."""

    of: str  # what its lançamentos are asked for with
    name: str
    amount: str  # "-50,00" when more came back in estornos than was spent
    size: int  # 1000 is the largest of its list; 0 for nothing and for less
    entries: int
    previstos: int  # how many are in it, in a period that has not begun
    estimate: bool  # nobody knows yet the amount of one of them


class Fresh(Wire):
    """Figures are up to date while the feed says the same two."""

    ledger: int
    today: str  # in the casa


class Was(Wire):
    """What an extrato put right in a lançamento, as people had told it. None: that was right."""

    amount: str | None  # "45,00"
    date: str | None
    kind: Kind | None  # it is a transferência now


class Doubt(Wire):
    """A pending lançamento that an extrato told: a person completes it, with the form, or throws it away."""

    id: int
    # "which": it may be one that was told; "what_for": nobody knows what it was; "expected": it seems to be a fixo; "ahead": parcelas paid at once; "unclear";
    # the others are what the bank's words say, and are none of what people buy or earn.
    why: Literal[
        "fatura",
        "cash",
        "yield",
        "ours",
        "expected",
        "which",
        "twice",
        "what_for",
        "unclear",
        "ahead",
    ]
    kind: Kind  # the likeliest
    counterparty: str | None
    method: Method
    conta: int | None  # whose extrato it is on
    cartao: int | None  # or whose fatura


class MovimentoShown(Wire):
    """What the bank says happened."""

    number: int
    date: str
    amount: str  # "1.234,56", whichever way it went
    way: Literal["in", "out"]
    text: str  # the bank's
    conta: str  # whose extrato it is on, or the cartão of the fatura
    fatura: bool
    digits: str | None  # of the card it was bought with
    parcela: str | None  # "3/10"
    follow: int  # how many parcelas after it were recorded with it
    entry: Entry | None  # the lançamento it is
    adds_up: bool  # it is one of the yields that `entry` is the sum of
    saving: SavingShown | None  # or it is this money of a meta, and no lançamento
    # "right": people had told it; "corrected": and `was` says how; "added": nobody had; "waits": nobody knows yet;
    # "out": people excluded that lançamento, or threw the doubt away; "undone": the conferência was.
    came: Literal["right", "corrected", "added", "waits", "out", "undone"]
    was: Was | None
    invested: bool  # the bank says that it went into an investment, or came out of one: there may be dozens
    doubt: Doubt | None  # None also while nheww is still at it
    left_out: bool  # what was written with the extrato said so
    held: bool  # its extrato is


class YieldsOf(Wire):
    """What a lançamento of yields adds up, of every extrato."""

    entry: int
    amount: str
    count: int
    first: str
    last: str


class ConferenciaQuestion(ConferenciaAsks):
    movimentos: list[int]  # their numbers


class AnswerDone(Wire):
    """What an answer came to, and how the conferência is now."""

    said: str
    conferencia: ConferenciaShown


class Undoing(Wire):
    """What undoing a conferência comes to: how many lançamentos."""

    back: int  # are again as they were
    out: int  # were added by it, and go
    changed: int  # stay, because a person corrected them since
    elsewhere: int  # stay, because another conferência has them too
    less: int  # the yields of a month that stay with what the other conferências have of them
    until: str | None  # the last day it can be done: "2026-12-31"; None: it is not over


class Stayed(Wire):
    """A lançamento that undoing left as it is."""

    entry: Entry
    why: Literal["changed", "elsewhere"]


class AbsentShown(Wire):
    """A lançamento that the extratos of a conferência should have and have not."""

    entry: Entry
    fatura: bool  # it is looked for on the fatura of a cartão, and not on the extrato of a conta
    contas: list[str]  # the ones it could be of, by name
    to: list[Choice]  # the others it may be of; below zero: a cartão
    said: Literal["kept", "excluded"] | None  # None: nobody answered
    by: str | None  # who said so


class ConferenciaBehind(Fresh):
    """The page of a conferência."""

    place: int  # of its item in the conversa
    conferencia: ConferenciaShown
    movimentos: list[MovimentoShown]  # by day
    yields: list[YieldsOf]
    questions: list[ConferenciaQuestion]  # also of one that is over: what was left can be answered
    absent: list[AbsentShown]  # likewise. By day
    undoing: Undoing | None  # None: it cannot be undone, or not any more
    undone_on: str | None
    stayed: list[Stayed]  # of an undone one


class CotaUse(Wire):
    """What was spent of a cota in a month, or of all of them together."""

    spent: str  # "-50,00" when more came back in estornos than was spent
    limit: str
    left: str  # less than nothing when it is exceeded
    size: int  # of 1000: how much of the limit
    state: Literal["under", "near", "over"]  # near from 80% on, over from 100% on


class CotaShown(CotaUse):
    id: int
    of: str  # what its lançamentos are asked for with
    name: str  # its categorias, or its own when it joins others
    joins: list[str]  # the names of the cotas it joins; empty: it joins none


class CotasShown(Wire):
    each: list[CotaShown]  # the ones that join others last
    in_two: bool  # a lançamento is in two that join none, so they add up to more than all of them together
    outside: Share | None  # what was spent in no cota, called by its categorias; None: nothing


class BankFatura(Wire):
    """What is known of a fatura because somebody sent it."""

    conferencia: int
    open: bool  # only the open one was sent: its total is worked out
    checked: bool  # that conferência is over
    says_total: bool  # the file has its total
    waits: int  # movimentos on it that wait for an answer
    waits_amount: str | None


class FaturaShown(Wire):
    """What was charged to a cartão between two closing days."""

    month: str  # the one it closes in: what it is asked for with
    state: Literal["closed", "open", "coming"]  # open: what is bought today goes on it
    first: str  # the days whose purchases are on it, both included
    last: str
    closes: str
    due: str
    total: str  # "-50,00" when more came back in estornos
    paid: str | None  # what people said they paid of it; None: nothing
    left: str  # still to be paid, never below zero
    entries: int
    sent: BankFatura | None  # None: it is worked out from what people told


class NewDigits(Wire):
    """The last four of a card that buys on a cartão, and who uses it."""

    digits: Annotated[str, StringConstraints(max_length=10, strip_whitespace=True)]
    use: Literal["holder", "additional", "virtual"]
    person: int | None  # None: somebody without a login


class CardDigits(NewDigits):
    name: str | None  # of the person


class CartaoShown(Wire):
    id: int
    revision: int
    name: str
    conta: int  # the one that pays it
    digits: list[CardDigits]
    closes: int  # the days of the month, as they were said: a month without one has it on its last
    due: int
    changed_by: str | None  # who registered it, or changed it last
    checked_until: (
        str | None
    )  # the last day up to which its faturas were compared, without one missing
    # The closed one until the day it is due, the open one, and the next.
    faturas: list[FaturaShown]


class ContaShown(Wire):
    """A conta, as the Painel has it. Devices keep the Painel: the agência and the whole number are
    only in what its form asks for (`Contas`)."""

    id: int
    name: str
    bank: str
    kind: ContaKind
    owners: list[str]  # people of the casa
    principal_of: list[str]  # the ones of them who have it as their principal one
    holders: list[str]  # as the bank writes them
    ends: (
        str | None
    )  # the last four digits of its number. None: not known, or it has no more than these
    cartoes: list[int]  # the ones it pays
    checked_until: (
        str | None
    )  # the last day up to which its extratos were compared, without a hole. None: none was


class MetaShown(Wire):
    """What the casa saves for, and how far it is."""

    id: int
    revision: int
    name: str
    amount: str
    until: str | None  # the day it is for
    saved: str
    missing: str
    size: int  # what is saved, of 1000
    state: Literal["going", "reached", "late"]  # late: the day has passed, and some is missing
    # Of one that is going and has a day: what each month has to put in, and what this one still lacks
    # of that. `from_next`: this month has its share, and `per_month` is of the ones after it.
    per_month: str | None
    this_month: str | None
    from_next: bool
    changed_by: str | None  # who created it, or changed it last


class Amount(Wire):
    amount: str
    estimate: bool  # an amount that nobody knows yet is in it


class Still(Wire):
    """What this month still expects until its end, late or not. What is behind each figure is asked
    for with "still-income", "still-spending" and "still-left"."""

    income: Amount
    spending: Amount
    left: Amount  # at its end, with what happened; "-500,05" when more goes out than comes in


class Painel(Fresh):
    this_month: MonthShown  # for the line at the top of the conversa, whatever the period
    cotas_now: CotaUse | None  # the same: this month's cotas together; None: there are none
    cotas: CotasShown | None  # of the period, when it is a month that began. None: none to show
    month_gone: int  # of 1000: how far this month is, today included
    months: list[MonthShown]
    period: PeriodShown
    # Of a period that has not begun: what is expected in, what is committed and what is free.
    income: str
    spending: str  # less than nothing when more came back in estornos
    left: str  # without what was saved; "-500,05" when more went out than came in
    saved: str | None  # put into metas, less what was taken out of them ("-50,00"); None: nothing
    coming: str | None  # committed in the months after this one, and in none of the others
    estimates: list[Literal["income", "spending", "left", "coming"]]  # which of the four
    still: Still | None  # None: this is not the month that runs, or it expects nothing more
    entries: int
    categories: list[Share]
    several: (
        bool  # something in them is in more than one, so they can add up to more than was spent
    )
    # Empty in a period that has not begun: nobody knows who will pay what is expected, or how.
    people: list[Share]
    methods: list[Share]
    # What the fixos give in a month, by day, and in this one what is late from the ones before. None
    # of it is in what happened but through the lançamentos of the confirmed. None: not a month.
    previstos: list[Previsto] | None
    # Of now, whatever the ones of other months were. A fatura covers other days than the month: none of
    # its totals is in a figure or comes from one. None: this is not the month that runs.
    cartoes: list[CartaoShown] | None
    contas: list[ContaShown] | None  # of now, likewise
    metas: list[MetaShown] | None  # of now, likewise
    loose: int  # purchases by credit card that are of none of them, and so on no fatura


Key = Annotated[str, StringConstraints(pattern=r"^(\d{1,15}|none)$")]


class Search(Wire):
    """What of the full list is wanted, all of it at once. It travels in the body, because what
    people look for must not be in an address, which a server writes down."""

    period: Annotated[str, StringConstraints(max_length=40)] = ""  # "": any day; "coming"
    words: Annotated[str, StringConstraints(max_length=200)] = ""
    kind: Literal["expense", "income", "transfer", "refund"] | None = None
    # What has all of these. `category`: the only one that an app of before #95 knows.
    categories: Annotated[list[Key], Field(max_length=20)] = []
    category: Key | None = None
    person: Key | None = None
    method: Method | None = None
    size: Annotated[int, Field(strict=True, ge=1, le=10_000)] = 100


class Download(Search):
    """The same as a file, whole, whatever the `size`. The answer is the file."""

    format: Literal["xlsx", "csv", "json"] = "xlsx"


class Totals(Wire):
    """What a list comes to. None: there is nothing of that. What is after this month is only in the
    last three."""

    spent: str | None
    received: str | None
    moved: str | None  # transfers
    to_pay: str | None
    to_receive: str | None
    to_move: str | None


class Behind(Fresh):
    """The lançamentos behind a figure: the latest of them, and what all of them come to. The full
    list (`Search`) is the same, with `totals` in the place of the amount of a figure."""

    period: PeriodShown | None  # None: any day, or all that is to come
    of: str  # "all": the full list
    name: str | None  # of the categoria, the person or the method
    amount: str | None
    totals: Totals | None
    pending: list[int]  # the places of the entries that wait for a detail, and are not in it
    count: int  # of the lançamentos
    entries: list[Entry]
    previstos: list[Previsto]  # the ones that are in the amount, all of them, by day
    savings: list[SavingShown]  # likewise, the latest first


class JointOf(Wire):
    """A cota that joins others, for whoever is about to end one of those."""

    name: str
    alone: bool  # it joins no other, and ends too


class CotaOf(Wire):
    id: int
    name: str
    alone: bool  # it has no other categoria
    joined_by: list[JointOf]  # the ones it leaves when it ends


Count = Annotated[int, Field(strict=True, ge=0, le=10**15)]


class Held(Wire):
    """As in `Category`: `others` are counted nowhere."""

    entries: Count
    others: Count
    fixos: Count


class Leaving(Wire):
    """What goes with a categoria when it is removed."""

    lose: Held  # these only lose it
    need: Held  # these would have none, and get another


class Category(Wire):
    id: int
    name: str
    description: str  # what belongs in it: for people, and for nheww
    entries: int  # the lançamentos that have it
    others: int  # the excluded ones, which can come back, and the pending ones: counted nowhere
    cota: CotaOf | None  # the one it is in: merging or removing it changes that too
    fixos: int  # the ones that have it, or had it in some month
    leaving: Leaving


class Categories(Fresh):
    """The list the casa keeps, the most used first."""

    categories: list[Category]


class CategoryGiven(Wire):
    name: Annotated[str, StringConstraints(max_length=MAX_CATEGORY, strip_whitespace=True)]
    description: Annotated[
        str, StringConstraints(max_length=MAX_CATEGORY_DESCRIPTION, strip_whitespace=True)
    ]


class Merging(Wire):
    """A person confirmed that everything of one categoria goes to another."""

    into: Annotated[int, Field(strict=True, ge=1, le=10**15)]
    # `entries`, `others` and `fixos` together, as the person was told.
    seen: Annotated[int, Field(strict=True, ge=0, le=10**15)]


class Removing(Wire):
    """A person confirmed that a categoria leaves the list."""

    seen: Leaving  # as the person was told
    into: (
        Annotated[int, Field(strict=True, ge=1, le=10**15)] | None
    )  # what `need` gets, if there is any


class CotaTerms(Wire):
    """A cota as it is from this month on, for its form."""

    id: int
    revision: int
    name: str
    limit: str
    categories: list[int]  # empty: it joins others
    cotas: list[int]  # the ones it joins; empty: it joins none
    changed_by: str | None  # who made it, or changed it last


class CotaCategory(Wire):
    id: int
    name: str


class Cotas(Fresh):
    cotas: list[CotaTerms]
    categories: list[CotaCategory]  # all there are, the most used first


Numbers = Annotated[
    list[Annotated[int, Field(strict=True, ge=1, le=10**15)]], Field(max_length=1000)
]


CotaName = Annotated[str, StringConstraints(max_length=MAX_COTA, strip_whitespace=True)]


class CotaGiven(Wire):
    limit: Annotated[str, StringConstraints(max_length=30, strip_whitespace=True)]  # as typed
    categories: Numbers


class JointGiven(Wire):
    """A cota that joins others."""

    name: CotaName
    limit: Annotated[str, StringConstraints(max_length=30, strip_whitespace=True)]  # as typed
    cotas: Numbers


class CotaChange(Wire):
    """What the person changed, and nothing else. `revision` is the one they last saw."""

    revision: Revision
    limit: Annotated[str, StringConstraints(max_length=30, strip_whitespace=True)] | None = None
    categories: Numbers | None = None
    # Of one that joins others:
    name: CotaName | None = None
    cotas: Numbers | None = None


class CotaSeen(Wire):
    """What the person had before them when they decided to remove it."""

    revision: Revision


class CotaOutdated(Wire):
    """Somebody changed the cota meanwhile, and nothing was done. `cota` is how it is."""

    error: str
    cota: CotaTerms


CartaoName = Annotated[str, StringConstraints(max_length=40, strip_whitespace=True)]
DayOfMonth = Annotated[int, Field(strict=True, ge=1, le=31)]


Digits = Annotated[list[NewDigits], Field(max_length=30)]
ContaId = Annotated[int, Field(strict=True, ge=1, le=10**15)]


class ContaChoice(Wire):
    id: int
    name: str
    owners: list[int]


class Cartoes(Fresh):
    """In the order they were registered."""

    cartoes: list[CartaoShown]
    loose: int  # purchases by credit card that are of no cartão, one in parcelas as one
    contas: list[ContaChoice]  # which may pay one
    people: list[Person]  # who may use one


class NewCartao(Wire):
    name: CartaoName
    conta: ContaId
    digits: Digits = []
    closes: DayOfMonth
    due: DayOfMonth
    take: bool = False  # the `loose` ones are of this one
    extrato: ExtratoId = None  # as in NewConta: the fatura whose form this is


class CartaoChange(Wire):
    """What the person changed, and nothing else. `revision` is the one they last saw."""

    revision: Revision
    name: CartaoName | None = None
    conta: ContaId | None = None
    digits: Digits | None = None  # all of them
    closes: DayOfMonth | None = None
    due: DayOfMonth | None = None


class CartaoSeen(Wire):
    """What the person had before them when they decided to remove it."""

    revision: Revision


class CartaoOutdated(Wire):
    """Somebody changed the cartão meanwhile, and nothing was done. `cartao` is how it is."""

    error: str
    cartao: CartaoShown


class ContaTerms(Wire):
    """All of a conta, for its form."""

    id: int
    revision: int
    name: str
    bank: str
    agency: str  # as it was written, and likewise the number; "": nobody said
    number: str
    kind: ContaKind
    owners: list[int]
    principal_of: list[int]  # the ones of them who have it as their principal one
    holders: list[str]
    stays: str | None  # why it cannot be removed now, in words; None: it can
    changed_by: str | None  # who registered it, or changed it last


class Contas(Fresh):
    """In the order they were registered."""

    contas: list[ContaTerms]
    people: list[Person]  # whose one may be
    banks: list[str]  # to choose from: any other name will do
    # Whose principal conta became another by itself with what was just done, in words. None: nobody's.
    moved: str | None = None


ContaName = Annotated[str, StringConstraints(max_length=40, strip_whitespace=True)]
Bank = Annotated[str, StringConstraints(max_length=80, strip_whitespace=True)]
Agency = Annotated[str, StringConstraints(max_length=10, strip_whitespace=True)]
Number = Annotated[str, StringConstraints(max_length=25, strip_whitespace=True)]
Holders = Annotated[
    list[Annotated[str, StringConstraints(max_length=100, strip_whitespace=True)]],
    Field(max_length=10),
]
Owners = Annotated[list[Annotated[int, Field(strict=True, ge=1, le=10**15)]], Field(max_length=100)]


class PrincipalChoice(Wire):
    """The conta is to be the principal one of this person."""

    person: Annotated[int, Field(strict=True, ge=1, le=10**15)]
    instead_of: ContaId | None  # the one that was, as whoever chose saw it. None: there was none


PrincipalChoices = Annotated[list[PrincipalChoice], Field(max_length=100)]


class NewConta(Wire):
    name: ContaName
    bank: Bank
    kind: ContaKind
    owners: Owners
    agency: Agency = ""
    number: Number = ""
    holders: Holders = []
    principal_of: PrincipalChoices = []
    # The extrato whose form this is (ExtratoRead.id): it is of this conta then. None: it was begun without one.
    extrato: ExtratoId = None


class ContaChange(Wire):
    """What the person changed, and nothing else. `revision` is the one they last saw."""

    revision: Revision
    name: ContaName | None = None
    bank: Bank | None = None
    kind: ContaKind | None = None
    owners: Owners | None = None
    agency: Agency | None = None
    number: Number | None = None
    holders: Holders | None = None
    principal_of: PrincipalChoices = []


class ContaSeen(Wire):
    """What the person had before them when they decided to remove it."""

    revision: Revision


class ContaOutdated(Wire):
    """Somebody changed the conta meanwhile, or whose principal one is which, and nothing was done. `contas`
    is how they are."""

    error: str
    contas: Contas


class Metas(Fresh):
    """In the order they were created."""

    metas: list[MetaShown]


class MetaBehind(Fresh):
    meta: MetaShown
    savings: list[SavingShown]  # what makes up what is saved, the latest first


MetaName = Annotated[str, StringConstraints(max_length=MAX_META, strip_whitespace=True)]
AsTyped = Annotated[str, StringConstraints(max_length=30, strip_whitespace=True)]


class NewMeta(Wire):
    name: MetaName
    amount: AsTyped
    until: Annotated[str, StringConstraints(max_length=20)] | None = None


class MetaChange(Wire):
    """What the person changed, and nothing else. `revision` is the one they last saw. `until` sent
    as None: it is for no day any more."""

    revision: Revision
    name: MetaName | None = None
    amount: AsTyped | None = None
    until: Annotated[str, StringConstraints(max_length=20)] | None = None


class MetaSeen(Wire):
    """What the person had before them when they decided to remove it, and what they were told is in
    it, as it was shown."""

    revision: Revision
    saved: Annotated[str, StringConstraints(pattern=r"^[\d.]{1,20},\d\d$")]


class MetaOutdated(Wire):
    """Somebody changed the meta meanwhile, or what is in it, and nothing was done."""

    error: str
    meta: MetaShown


class NewSaving(Wire):
    """The form to put money into a meta or take it out, for whoever sends it."""

    key: Annotated[str, StringConstraints(pattern=r"^[A-Za-z0-9_-]{8,64}$")]  # as in NewEntry
    what: Literal["in", "out"]
    amount: AsTyped
    date: Annotated[str, StringConstraints(max_length=20)]
    time: Annotated[str, StringConstraints(max_length=20)] = ""  # empty = not known
    seen: Annotated[list[int], Field(max_length=100)] = []  # the `SavingsAlike` that are others


class SavingsAlike(Wire):
    """It may be one of these, and nothing was recorded: the person says."""

    error: str
    alike: list[SavingShown]


class SavingDetail(SavingShown):
    """All there is about it, and what the form to correct it begins with."""

    recorded_at: datetime
    restorable_until: str | None  # of an excluded one, the last day
    today: str
    history: list[Happened]


class SavingCorrection(Wire):
    """What the person changed, and nothing else."""

    revision: Revision
    meta: Annotated[int, Field(strict=True, ge=1, le=10**15)] = 0
    amount: AsTyped = ""
    date: Annotated[str, StringConstraints(max_length=20)] = ""
    time: Annotated[str, StringConstraints(max_length=20)] = ""


class SavingSeen(Wire):
    revision: Revision


class SavingOutdated(Wire):
    """Somebody changed it meanwhile, and nothing was done. `now` is how it is."""

    error: str
    now: SavingDetail


class FaturaBehind(Fresh):
    """One fatura, past, present or to come, with all that is on it, the latest first."""

    cartao: str  # its name
    fatura: FaturaShown
    not_there: list[int]  # of `entries`, the ones that the bank does not have on it
    earlier: str  # the months of the ones beside it
    later: str
    entries: list[Entry]


class Fixo(Wire):
    """What the casa pays or receives every month, as it is this month, or in its first."""

    id: int
    kind: Literal["expense", "income"]
    name: str
    counterparty: str
    categories: list[str]  # as in Entry, like the next one
    category: str | None
    day: int  # as it was said: a month without it has it on its last one
    amount: str
    varies: bool  # every month another one: `amount` is what it is about
    first: str  # month
    last: str | None  # month; None: it goes on
    changes: str | None  # the month from which it is to be another way


class Fixos(Fresh):
    """The ones that go on, by the day of the month."""

    fixos: list[Fixo]


class FixoGiven(Wire):
    """How a fixo is to be from a month on."""

    month: MonthText
    name: Annotated[str, StringConstraints(max_length=MAX_COUNTERPARTY, strip_whitespace=True)]
    counterparty: Annotated[
        str, StringConstraints(max_length=MAX_COUNTERPARTY, strip_whitespace=True)
    ]
    categories: CategoryNames = []
    category: CategoryName = ""  # as in EntryCorrection
    day: Annotated[int, Field(strict=True, ge=1, le=31)]
    amount: Annotated[str, StringConstraints(max_length=30, strip_whitespace=True)]
    varies: bool


class NewFixo(FixoGiven):
    kind: Literal["expense", "income"]


class Ending(Wire):
    """A person confirmed that a fixo is not to be expected from a month on."""

    month: MonthText


class OfferTaken(Wire):
    """Somebody pressed the button about a fixo that nheww put in the conversa, or the other one."""

    place: Place
    accepted: bool


class Dismissed(WhichPrevisto):
    """There was none that month; or there is, after all."""


class Confirmed(Dismissed):
    """It was paid, or received."""

    seen: Annotated[str, StringConstraints(max_length=30)]  # the amount as it was shown
    amount: Annotated[str, StringConstraints(max_length=30, strip_whitespace=True)] | None = None


class PushKey(Wire):
    key: str  # the server's public one, which a browser is given to turn notifications on


class PushAddress(Wire):
    """Where a browser takes its notifications, and what they are encrypted with: all of it made by
    the browser."""

    address: Annotated[str, StringConstraints(max_length=1000)]
    p256dh: Annotated[str, StringConstraints(max_length=100)]
    auth: Annotated[str, StringConstraints(max_length=40)]


class OnScreen(Wire):
    """The conversa came on the screen of this device, is still there, or left it."""

    page: Annotated[str, StringConstraints(pattern=r"^[A-Za-z0-9_-]{8,64}$")]  # each tab is one
    showing: bool


class DevMode(Wire):
    """What the page is told in dev mode, inside itself. Outside dev mode it is told nothing."""

    logins: list[str]  # the invented people
    password: str  # of all of them
    assistant: bool  # False: there is no key for the model, and nheww is unavailable


Every = Literal["day", "week", "month"]
DayOfOne = Annotated[
    int, Field(strict=True, ge=0, le=31)
]  # of the week from 0, a Sunday; of the month
HourText = Annotated[str, StringConstraints(pattern=r"^([01][0-9]|2[0-3]):[0-5][0-9]$")]
RelatorioName = Annotated[str, StringConstraints(max_length=MAX_RELATORIO, strip_whitespace=True)]
RelatorioText = Annotated[str, StringConstraints(max_length=MAX_TEXT, strip_whitespace=True)]


class RelatorioShown(Wire):
    """What the casa asked to be told again and again."""

    id: int
    revision: int
    name: str
    text: str
    every: Every
    day: int | None  # None: every day
    time: str  # "08:00"
    paused: bool
    next: datetime | None  # None while it is paused
    created_by: str
    changed_by: str


class RelatorioSuggested(Wire):
    """The day and the hour of one that nobody said another of."""

    every: Every
    day: int | None
    time: str


class Relatorios(Fresh):
    relatorios: list[RelatorioShown]  # the paused ones last
    most: int  # that may come
    suggested: list[RelatorioSuggested]


class NewRelatorio(Wire):
    name: RelatorioName
    text: RelatorioText
    every: Every
    day: DayOfOne | None
    time: HourText


class RelatorioChange(Wire):
    """What the person changed, and nothing else. `revision` is the one they last saw. When it comes is one thing: `every`,
    `day` and `time` go together."""

    revision: Revision
    name: RelatorioName | None = None
    text: RelatorioText | None = None
    every: Every | None = None
    day: DayOfOne | None = None
    time: HourText | None = None
    paused: bool | None = None

    @model_validator(mode="after")
    def _whole(self) -> RelatorioChange:
        if (self.every, self.time) != (None, None) and None in (self.every, self.time):
            raise ValueError("when it comes is one thing")
        if self.day is not None and self.every is None:
            raise ValueError("when it comes is one thing")
        return self


class RelatorioSeen(Wire):
    revision: Revision


class RelatorioOutdated(Wire):
    """Somebody changed it meanwhile, and nothing was done. `relatorio` is how it is."""

    error: str
    relatorio: RelatorioShown


class RelatorioTried(Wire):
    text: RelatorioText
    every: Every


class RelatorioSaid(Wire):
    """What it would say now, as an `Item` has it. It is kept nowhere."""

    text: str
    blocks: list[Lines]


class Problem(Wire):
    """Every answer that is not a success. `error` is for the person to read."""

    error: str


# What the app never sends, unless it is of another version than the server.
NOT_TAKEN = "Não deu certo. Feche o nheww, abra de novo e tente outra vez."


async def read[SENT: Wire](request: Request, shape: type[SENT]) -> SENT:
    """The body of a request. Only JSON is taken: a form on another site cannot send it."""
    if request.headers.get("content-type", "").partition(";")[0].strip() != "application/json":
        raise HTTPException(415, NOT_TAKEN)
    try:
        return shape.model_validate_json(await request.body())
    except ValidationError as exc:
        raise HTTPException(422, NOT_TAKEN) from exc


# When a device made what it sends (a message was written, an option tapped), and what its clock says
# while it sends it: both in milliseconds, as `Date.now()` has them. They are headers and not fields,
# because a server of another version ignores a header, and refuses a field it does not know. The
# web app has the same names (web/src/api.ts).
MADE_AT, CLOCK = "nheww-made-at", "nheww-clock"


def made_at(request: Request, now: datetime) -> datetime | None:
    """When the device made what it sends in this request: as long before `now`, the server's time, as its
    own clock says, right or wrong. None, for the moment of arrival, when it does not say, or says
    what cannot be: a time to come, or one before this device was logged in."""
    said = [request.headers.get(name, "") for name in (MADE_AT, CLOCK)]
    if not all(re.fullmatch(r"\d{1,15}", text, re.ASCII) for text in said):
        return None
    made, clock = map(int, said)
    age, device = timedelta(milliseconds=clock - made), cast(Device, request.state.device)
    return now - age if timedelta(0) <= age <= now - device.logged_in_at else None


def takes(headers: Headers, encoding: str) -> bool:
    """Did the browser say that it can open this? What it wants none of has "q=0"."""
    for one in headers.get("accept-encoding", "").lower().split(","):
        name, _, wish = one.partition(";")
        if name.strip() == encoding:
            return not re.fullmatch(r"\s*q=0(\.0*)?\s*", wish)
    return False


def answer(body: Wire, status: int = 200) -> Response:
    return Response(body.model_dump_json(), status, media_type="application/json")


def problem(status: int, error: str, headers: dict[str, str] | None = None) -> Response:
    return JSONResponse({"error": error}, status, headers)


def told(status: int, text: str, headers: dict[str, str] | None = None) -> Response:
    """What an iPhone shows of what came through an atalho, as it is. Every answer of nheww's to it is made
    here. Atalhos is said to show the text of a refusal too. If one ever hides it, answering 200 to all of
    them, on the next line, is enough: the shortcut looks at nothing but the text."""
    return PlainTextResponse(text, status, headers)


def busy(seconds: float, status: int = 503) -> Response:
    """There is no room for this request now, and nothing wrong with it."""
    error = "O nheww está muito ocupado agora. Tente de novo em alguns segundos."
    return problem(status, error, {"retry-after": f"{seconds:.0f}"})
