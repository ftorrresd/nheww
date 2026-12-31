"""Plain data passed between the conversa, the engine and the agent."""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from datetime import datetime
from typing import Any, Literal, cast, get_args

AttachmentKind = Literal["image", "voice", "document"]
# What a person can be seen doing in the conversa. The words for it are in web/src/doing.ts.
Activity = Literal["writing", "recording"]


@dataclass(frozen=True)
class User:
    """A person of the casa: a row of the users table."""

    id: int
    name: str


@dataclass(frozen=True)
class Device:
    """A browser a person is logged in with."""

    id: int
    person: User
    name: str  # "Chrome no Android"
    logged_in_at: datetime
    last_used_at: datetime  # to within an hour


@dataclass(frozen=True)
class Atalho:
    """The way in for the files a person shares from an iPhone. Nobody is logged in with it."""

    id: int
    person: User
    made_at: datetime
    last_used_at: datetime | None


# The longest texts of an entry, whoever writes them.
MAX_DESCRIPTION, MAX_COUNTERPARTY, MAX_CATEGORY = 200, 80, 60
MAX_CATEGORY_DESCRIPTION = 200
MOST_CATEGORIES = 10  # that the model may give one lançamento


@dataclass(frozen=True)
class Attachment:
    kind: AttachmentKind
    file: str  # its name in `Files`, the same whenever the bytes are the same
    duration: int | None = None  # seconds, voice only
    name: str | None = None  # what the person called it, made harmless; only to be shown
    # The hash of what the device made it from: the same picture reduced by two devices is two
    # files, and this tells that they are one receipt.
    original: str | None = None
    format: str | None = None  # of a document: one of formats.FORMATS


@dataclass
class Inbound:
    """One thing a person sent to the conversa: a message, or a tap on an option."""

    user_id: int  # who sent it
    # Made on the device that sent it: a message sent again with the same one is the same
    # message. None for taps, which a question takes only once anyway.
    key: str | None = None
    text: str = ""
    attachments: list[Attachment] = field(default_factory=list)
    reply_to: int | None = None  # the item of the conversa it replies to
    button: tuple[int, int] | None = None  # (question id, option index)
    # When it was written, recorded or tapped, timezone-aware. None: when it arrived.
    sent_at: datetime | None = None
    # The doubt of a conferência that nheww was asking about on the screen where it was written (conferencias.Waiting).
    asked: int | None = None
    # The id of the atalho it came through. It is written with the message (messages.atalho), and is not
    # in the queue.
    atalho: int | None = None

    def payload(self) -> dict[str, Any]:
        """What the queue keeps of the event (who sent it is kept as the row's user). What a file
        was called is only with the attachment: it goes from there when the receipt is erased."""
        return {
            "key": self.key,
            "text": self.text,
            "attachments": [asdict(a) | {"name": None} for a in self.attachments],
            "reply_to": self.reply_to,
            "asked": self.asked,
            "button": list(self.button) if self.button else None,
            "sent_at": self.sent_at.isoformat() if self.sent_at else None,
        }

    @classmethod
    def from_queue(cls, row: dict[str, Any]) -> Inbound:
        data = row["payload"]
        return cls(
            user_id=row["user_id"],
            key=data.get("key"),
            text=data.get("text") or "",
            attachments=[Attachment(**a) for a in data.get("attachments") or []],
            reply_to=data.get("reply_to"),
            asked=data.get("asked"),
            button=tuple(data["button"]) if data.get("button") else None,
            sent_at=datetime.fromisoformat(data["sent_at"]) if data.get("sent_at") else None,
        )


# --- what a run wants put in the conversa, in order ----------------------------------------------


@dataclass
class OutQuestion:
    text: str
    options: list[str]
    transaction_id: int | None
    # What is known so far of an entry that cannot be recorded until this question is answered
    # (kind, amount, counterparty, categories, method, currency: whichever are known). It becomes a
    # pending entry, whose line shows it with the question.
    entry: dict[str, Any] | None = None
    # The question is about this pending entry, which was there before; `entry` corrects it.
    pending: int | None = None
    # The name of a categoria that is not on the list, which one of the options creates.
    new_category: str | None = None


@dataclass
class OutFile:
    attachment_id: int
    caption: str


@dataclass
class OutExclusion:
    """The entry with the button that excludes it, for a person to press and confirm."""

    transaction_id: int
    installment: int | None = None  # this one alone, of a purchase in parcelas


@dataclass
class OutMerge:
    """The button that merges a categoria into another, by their ids: also for a person."""

    source: int
    target: int


@dataclass
class OutFixo:
    """The button that creates, changes or ends a fixo from a month on: also for a person."""

    what: Literal["create", "change", "end"]
    month: str
    said: str  # what it does, in pt-BR
    fixo: int | None = None
    terms: dict[str, Any] | None = None  # all of a new one, or what is to change


# What nheww can create and change because it was asked to, and what the conversa opens the form of.
Kept = Literal["category", "cota", "meta", "fixo", "conta", "cartao", "relatorio"]
KEPT: tuple[Kept, ...] = get_args(Kept)


@dataclass(frozen=True)
class Opens:
    """The form of one of them, by its number."""

    what: Kept
    number: int


@dataclass
class OutRemoval:
    """The button that opens the step of the form that removes it: also for a person."""

    of: Opens
    said: str  # "Remover a cota de Restaurantes?"


@dataclass
class OutForm:
    """The line that opens the form of it, for what people write only there. It confirms nothing."""

    of: Opens
    said: str


@dataclass
class OutDownload:
    """The link that downloads lançamentos (downloading.py)."""

    asked: dict[str, Any]  # the period, the filters and the format
    said: str  # what is in it, in words


OutItem = (
    OutQuestion | OutFile | OutExclusion | OutMerge | OutFixo | OutRemoval | OutForm | OutDownload
)


# --- what was saved, as people are told of it ---------------------------------------------------


@dataclass(frozen=True)
class Change:
    """One thing that was saved, in pt-BR.

    `line` says it whole in one line ("Lançamento #1 registrado: Almoço (Sabor Mineiro) —
    R$ 45,00, Pix, Restaurantes"): for when it has to be reported in a line (a run that
    failed), and for a change that is not to an entry.

    When the change is to an entry, `entry` is that entry as it was left and `done` what was
    done to it ("registrado", "atualizado", "restaurado"): the conversa refers to the entry.
    """

    line: str
    entry: dict[str, Any] | None = None
    done: str = ""
    opens: Opens | None = None  # what the line opens the form of
    shown: bool = False  # its own line is in the conversa already, as that of a meta's money is


@dataclass(frozen=True)
class Made:
    """The same, as it is written with the change itself (Store.add_made): what an attempt that was
    interrupted had done, and what people are still to be told of."""

    tool: str  # what the model called
    what: Kept | Literal["entry", "saving", "previsto", "note"]
    number: int
    line: str
    fields: tuple[str, ...] | None = None  # what changed of it. None: it is new
    done: str = ""
    whole: bool = True  # of a purchase in parcelas, all of it

    @property
    def change(self) -> Change:
        opens = Opens(cast(Kept, self.what), self.number) if self.what in KEPT else None
        return Change(self.line, done=self.done, opens=opens, shown=self.what == "saving")
