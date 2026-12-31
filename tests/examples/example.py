"""What an example is written with.

    Example(
        "where-is-missing",
        "Who was paid is asked before anything is recorded.",
        ana("paguei 45 no almoço, pix", asked(missing=["counterparty"], known={"amount": 45})),
        ana("no Sabor Mineiro", recorded(expense(45, "Sabor Mineiro", "Restaurantes", "pix"))),
        ledger=[expense(80, "Mercado Bom Cesto", "Mercado", "pix", date="2026-03-02")],
    )

Each message says who writes what, and then what should come of it. What is not said should not
happen: an entry, a change, a question or a note that the example does not expect makes it fail.
Unless `nothing()` is expected, nheww has to say something, or show an entry it recorded. How it says it is checked by the rules
of tone (checks.py), the same for every example.

In an expected value, a tuple means any of them, `has(...)` means a text with these words, and a
field left out is not checked. Case and accents never count. The exceptions, checked even when left
out: the date (the message's day), the person (the sender), the method ("unknown") and the
installments (none, and all of the purchase together).

It is Wednesday, 18 March 2026, 14:30, unless `now` says otherwise. Every message comes a minute
after the one before it, or `later` minutes. One that the phone could not deliver at once was
`written` before it comes, and its day is that one.
"""

from __future__ import annotations

import hashlib
from collections.abc import Sequence
from dataclasses import dataclass, field
from typing import Any

from nheww.models import AttachmentKind, User
from tests import office, pdfs
from tests.helpers import ANA, BRUNO

NOW = "2026-03-18 14:30"


@dataclass(frozen=True)
class has:
    """A text with all of these in it."""

    words: tuple[str, ...]

    def __init__(self, *words: str) -> None:
        object.__setattr__(self, "words", words)

    def __repr__(self) -> str:
        return " + ".join(f"…{word}…" for word in self.words)


# ---- entries: of the ledger before the conversa, or expected -------------------------------------


@dataclass(frozen=True)
class Entry:
    kind: Any
    amount: Any
    counterparty: Any = None
    category: Any = None  # of several, in the ledger ("Restaurantes", "Viagem"), and expected "Restaurantes, Viagem"
    method: Any = "unknown"
    date: Any = None  # "2026-03-17"; None is the day of the message (or of the example)
    time: Any = None  # "20:00", or NO_HOUR; None is not checked (in the ledger, noon)
    recorded: Any = None  # in the ledger, "2026-03-17": the day it was recorded, when not the day it happened
    person: Any = None  # "Bruno"; None is the sender (in the ledger, Ana)
    card: Any = None  # the name of one of the example's cartões
    account: Any = None  # and of its contas; NO_CONTA when it has none. None is not checked (in the ledger, nobody said)
    to_account: Any = None
    description: Any = None  # in the ledger, the name of the counterparty when left out
    notes: Any = None
    installments: Any = None  # with the `amount` of all that are recorded together
    installment: Any = None  # it is this one alone
    receipt: bool = False  # expected: it has the file of the message as its receipt
    deleted: bool = False  # in the ledger: it was excluded


NO_CONTA = (None,)  # likewise the `account`
NO_HOUR = (None,)  # the `time` of an entry of which nobody knows it


def expense(amount: Any, counterparty: Any, category: Any = None, method: Any = "unknown", **more: Any) -> Entry:
    return Entry("expense", amount, counterparty, category, method, **more)


def income(amount: Any, counterparty: Any, category: Any = None, method: Any = "unknown", **more: Any) -> Entry:
    return Entry("income", amount, counterparty, category, method, **more)


def transfer(amount: Any, counterparty: Any, category: Any = None, method: Any = "unknown", **more: Any) -> Entry:
    return Entry("transfer", amount, counterparty, category, method, **more)


def refund(amount: Any, counterparty: Any, category: Any = None, method: Any = "unknown", **more: Any) -> Entry:
    return Entry("refund", amount, counterparty, category, method, **more)


# ---- what is expected of a message ---------------------------------------------------------------


@dataclass(frozen=True)
class Recorded:
    entries: tuple[Entry, ...]


@dataclass(frozen=True)
class Changed:
    entry: int
    fields: dict[str, Any]


@dataclass(frozen=True)
class Asked:
    about: int | str | None
    missing: Sequence[str]
    known: dict[str, Any]
    offers: Sequence[Any]
    mentions: Sequence[Any]


@dataclass(frozen=True)
class Replied:
    figures: Sequence[Any]
    mentions: Sequence[Any]
    without: Sequence[str]
    repeats: Sequence[str] = ()


@dataclass(frozen=True)
class Remembered:
    words: tuple[str, ...]


@dataclass(frozen=True)
class Renamed:
    old: str
    new: str


@dataclass(frozen=True)
class SentReceipt:
    entry: int


@dataclass(frozen=True)
class Discarded:
    pass


@dataclass(frozen=True)
class Offered:
    entries: tuple[int, ...]


@dataclass(frozen=True)
class Created:
    name: Any


@dataclass(frozen=True)
class MergeOffered:
    category: str
    into: str


@dataclass(frozen=True)
class FixoOffered:
    what: str
    fields: dict[str, Any]


@dataclass(frozen=True)
class Downloaded:
    entries: int
    fields: dict[str, Any]


@dataclass(frozen=True)
class Settled:
    name: str
    status: str


@dataclass(frozen=True)
class MetaIs:
    name: Any
    fields: dict[str, Any]


@dataclass(frozen=True)
class CotaIs:
    name: Any
    limit: Any


@dataclass(frozen=True)
class FixoIs:
    name: Any
    fields: dict[str, Any]


@dataclass(frozen=True)
class RelatorioIs:
    name: Any
    fields: dict[str, Any]


@dataclass(frozen=True)
class AccountIs:
    name: Any
    fields: dict[str, Any]


@dataclass(frozen=True)
class CardIs:
    name: Any
    fields: dict[str, Any]


@dataclass(frozen=True)
class FormOffered:
    about: str


@dataclass(frozen=True)
class RemovalOffered:
    said: str


@dataclass(frozen=True)
class Nothing:
    pass


@dataclass(frozen=True)
class Either:
    outcomes: tuple[tuple[Any, ...], ...]


Expected = (
    Recorded | Changed | Asked | Replied | Remembered | Renamed | SentReceipt | Discarded | Offered | Created | MergeOffered | FixoOffered | Downloaded | Settled | MetaIs | CotaIs | FixoIs | RelatorioIs | AccountIs | CardIs | FormOffered | RemovalOffered | Nothing | Either
)


# ---- fixos the casa has --------------------------------------------------------------------------


@dataclass(frozen=True)
class Fixo:
    """Since the month of the example."""

    name: str
    amount: Any
    counterparty: str
    category: str | None
    day: int
    kind: str = "expense"
    varies: bool = False


def recorded(*entries: Entry) -> Recorded:
    """These entries were recorded, and no other."""
    return Recorded(entries)


def changed(entry: int, **fields: Any) -> Changed:
    """An entry that was there has these values now (fields of Entry, or `status`: "confirmed"
    when it was brought back) and is otherwise as it was; its description may differ."""
    return Changed(entry, fields)


def asked(*, about: int | str | None = None, missing: Sequence[str] = (), known: dict[str, Any] | None = None, offers: Sequence[Any] = (), mentions: Sequence[Any] = ()) -> Asked:
    """A question was asked: `about` entry 3, or "new" for the one this message recorded; or
    about one not recorded yet, shown with what is `known` and without what is `missing`. Several
    questions are expected with several of these.
    `offers` are answers it lets the person tap, `mentions` words in it."""
    return Asked(about, missing, known or {}, offers, mentions)


def replied(*, figures: Sequence[Any] = (), mentions: Sequence[Any] = (), without: Sequence[str] = (), repeats: Sequence[str] = ()) -> Replied:
    """There was a reply, with these amounts and words in it, and `without` those. With `without`
    alone, an entry that was recorded and no reply is fine too. `repeats` are words it may say though the
    line of an entry shows them, where there is a reason to."""
    return Replied(figures, mentions, without, repeats)


def remembered(*words: str) -> Remembered:
    """A note was put in the memory, with these words in it."""
    return Remembered(words)


def renamed(old: str, new: str) -> Renamed:
    """A category was renamed."""
    return Renamed(old, new)


def sent_receipt(entry: int) -> SentReceipt:
    """The receipt of an entry was shown."""
    return SentReceipt(entry)


def discarded() -> Discarded:
    """A pending entry was given up."""
    return Discarded()


def offered(*entries: int) -> Offered:
    """These entries were shown with the button that excludes them, and no other. A purchase in
    installments has the number of its first."""
    return Offered(entries)


def created(name: Any = None) -> Created:
    """The answer added a category to the list; None is whatever name it was offered with."""
    return Created(name)


def merge_offered(category: str, into: str) -> MergeOffered:
    """The button that merges one category into another was shown."""
    return MergeOffered(category, into)


def fixo_offered(what: str, **fields: Any) -> FixoOffered:
    """The button that creates, changes or ends ("create", "change", "end") a fixo was shown. Of a new one
    or a change: its `name`, `kind`, `amount`, `counterparty`, `category`, `day`, `varies`. `month`: from which on."""
    return FixoOffered(what, fields)


def downloaded(entries: int, **fields: Any) -> Downloaded:
    """The link that downloads so many lançamentos was shown: of this `period` ("2026-03", "" for any day, "coming"), with these
    `words`, `kind`, `categories` (their names, in the order they were said), `person` and `method`, and in this `format`. Checked even when left out: the period (this
    month), the format (xlsx), and that there is no other filter."""
    return Downloaded(entries, fields)


def confirmed(name: str) -> Settled:
    """An entry was taken for what this fixo gave this month."""
    return Settled(name, "confirmed")


def dismissed(name: str) -> Settled:
    """There was none of this fixo this month."""
    return Settled(name, "dismissed")


def meta(name: Any, **fields: Any) -> MetaIs:
    """This meta was created, or it or what is in it changed: it has this `amount`, `until` and `saved` now, in
    reais. What is left out is as it was, or in a new one not checked."""
    return MetaIs(name, fields)


def cota_is(name: Any, limit: Any) -> CotaIs:
    """This cota was created or changed, at once: how it is called now, and its limit in reais."""
    return CotaIs(name, limit)


def fixo_is(name: Any, **fields: Any) -> FixoIs:
    """This fixo was created or changed, at once: its `amount`, `day`, `kind`, `counterparty` and `category` from the last
    of its changes on. What is left out is not checked."""
    return FixoIs(name, fields)


def account_is(name: Any, **fields: Any) -> AccountIs:
    """This conta was registered or changed, at once: its `bank`, `kind`, `owners` ("Ana, Bruno"), `agency` and `number`."""
    return AccountIs(name, fields)


def card_is(name: Any, **fields: Any) -> CardIs:
    """Likewise this cartão: its `closes`, `due`, `account` and `digits`."""
    return CardIs(name, fields)


def form_offered(about: str) -> FormOffered:
    """Nothing was changed, and a line opens the form of the conta or the cartão of this name."""
    return FormOffered(about)


def relatorio_is(name: Any, **fields: Any) -> RelatorioIs:
    """This relatório was created or changed, at once: what it tells (`asks`), `every`, `day`, `time` and `paused`. What is left out is not
    checked."""
    return RelatorioIs(name, fields)


def removal_offered(said: str) -> RemovalOffered:
    """The button that removes something was shown, with these words: "Remover a meta Geladeira?"."""
    return RemovalOffered(said)


def nothing() -> Nothing:
    """No reply, and nothing recorded, changed or asked."""
    return Nothing()


def either(*outcomes: Sequence[Expected]) -> Either:
    """Any one of these outcomes, each a list of what is expected."""
    return Either(tuple(tuple(outcome) for outcome in outcomes))


# ---- messages ------------------------------------------------------------------------------------


@dataclass(frozen=True)
class File:
    kind: AttachmentKind
    data: bytes
    format: str | None = None

    @property
    def name(self) -> str:
        return hashlib.sha256(self.data).hexdigest()[:16]


def photo(reading: str) -> File:
    """A photo, as the text the reading step makes of it (prompts.VISION_INSTRUCTIONS)."""
    return File("image", reading.strip().encode())


def audio(transcription: str) -> File:
    """A voice note, as its transcription."""
    return File("voice", transcription.encode())


def pdf(*pages: Sequence[str]) -> File:
    """A real PDF with these lines on these pages. More than 50 lines are read in parts."""
    return File("document", pdfs.pdf(pages), "pdf")


def csv(*rows: str) -> File:
    """A real CSV with these rows, which is read row by row, however short."""
    return File("document", "\r\n".join(rows).encode("cp1252"), "csv")


def made(text: str, format: str) -> File:
    """An "xml" or a "json", as a program writes it."""
    return File("document", text.encode(), format)


def spreadsheet(**sheets: Sequence[Sequence[str | float | None]]) -> File:
    """A real XLSX with these sheets, which are read row by row too."""
    return File("document", office.xlsx(sheets), "xlsx")


@dataclass(frozen=True)
class Message:
    sender: User
    text: str = ""
    files: tuple[File, ...] = ()
    expected: tuple[Expected, ...] = ()
    later: int = 1
    written: str | None = None  # "2026-03-31 22:15"; None: when it comes
    # A reply to: the item that shows entry 3, "last" (the last thing nheww said) or "before"
    # (the example's old message).
    reply_to: int | str | None = None
    tap: bool = False


@dataclass(frozen=True)
class Person:
    user: User

    def __call__(self, *parts: str | File | Expected, **how: Any) -> Message:
        """A message: its text and files, then what should come of it."""
        return Message(
            self.user,
            " ".join(part for part in parts if isinstance(part, str)),
            tuple(part for part in parts if isinstance(part, File)),
            tuple(part for part in parts if not isinstance(part, str | File)),
            **how,
        )

    def taps(self, option: str, *expected: Expected, **how: Any) -> Message:
        """The answer to an open question, whoever was asked: its option with this text, or, if there is none
        such, the same words written."""
        return Message(self.user, option, expected=expected, tap=True, **how)


@dataclass(frozen=True)
class Cota:
    limit: int  # reais
    categories: tuple[str, ...]


@dataclass(frozen=True)
class Conta:
    """A conta corrente."""

    name: str
    bank: str
    owners: tuple[str, ...]


@dataclass(frozen=True)
class Cartao:
    name: str
    closes: int
    due: int


@dataclass(frozen=True)
class SavedFor:
    """A meta the casa has."""

    name: str
    amount: int  # reais
    until: str | None = None  # "2026-12-20"
    saved: int = 0  # reais, put in by Ana the day before


def cota(limit: int, *categories: str) -> Cota:
    """What the casa means to spend in a month on these categorias."""
    return Cota(limit, categories)


ana, bruno = Person(ANA), Person(BRUNO)


@dataclass(frozen=True, init=False)
class Example:
    name: str
    about: str  # what it shows, in a sentence
    conversa: tuple[Message, ...]
    ledger: Sequence[Entry] = field(default=())  # numbered from 1, in this order
    memory: Sequence[str] = field(default=())
    cotas: Sequence[Cota] = field(default=())  # since before anything here happened
    fixos: Sequence[Fixo] = field(default=())
    contas: Sequence[Conta] = field(default=())  # the first pays the cartões; left out, with cartões there is "Conta da casa"
    cartoes: Sequence[Cartao] = field(default=())
    metas: Sequence[SavedFor] = field(default=())
    before: str | None = None  # an old message of Ana's, which nheww did not answer
    now: str = NOW
    clock: str = "America/Sao_Paulo"  # the time zone of the casa
    # Why it is known not to hold yet, with the ticket that will see to it.
    known: str | None = None

    def __init__(self, name: str, about: str, *conversa: Message, **more: Any) -> None:
        unknown = more.keys() - {"ledger", "memory", "fixos", "contas", "cartoes", "cotas", "metas", "before", "now", "clock", "known"}
        if unknown:
            raise TypeError(f"{name}: an example has no {', '.join(sorted(unknown))}")
        for key, value in {"name": name, "about": about, "conversa": conversa, **more}.items():
            object.__setattr__(self, key, value)
