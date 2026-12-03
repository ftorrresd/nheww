"""Plain data passed between the transport (Telegram or console), the engine and the agent."""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from datetime import datetime
from typing import Any, Literal

AttachmentKind = Literal["image", "voice", "pdf"]


@dataclass(frozen=True)
class Sender:
    """Whoever sent a message, as the chat describes them. Not yet a user of nheww."""

    telegram_id: int
    name: str  # the name shown on Telegram
    username: str | None = None


@dataclass(frozen=True)
class User:
    """A row of the users table. Only an `active` user is listened to."""

    id: int
    telegram_id: int
    chat_id: int
    status: str  # awaiting_key | awaiting_name | active
    name: str | None = None  # the name the person gave; None until they give it
    username: str | None = None
    failed_keys: int = 0
    blocked_until: datetime | None = None

    @property
    def active(self) -> bool:
        return self.status == "active"


@dataclass(frozen=True)
class Attachment:
    kind: AttachmentKind
    file_id: str
    file_unique_id: str
    mime: str = ""
    duration: int | None = None  # seconds, voice only


@dataclass
class Inbound:
    """One thing a person sent to nheww in their private chat with it."""

    chat_id: int
    sender: Sender
    message_id: int | None = None  # Telegram message id; None for button taps
    text: str = ""
    attachments: list[Attachment] = field(default_factory=list)
    reply_to_message_id: int | None = None
    unsupported: list[str] = field(default_factory=list)  # e.g. "a video", "a sticker"
    button: tuple[int, int] | None = None  # (question id, option index)
    sent_at: datetime | None = None  # when it was sent, timezone-aware; None means just now
    quoted: str | None = None  # text of the message this one replies to

    def payload(self) -> dict[str, Any]:
        """What the queue keeps of the event (the sender is kept as the row's user)."""
        return {
            "text": self.text,
            "attachments": [asdict(a) for a in self.attachments],
            "reply_to_message_id": self.reply_to_message_id,
            "unsupported": self.unsupported,
            "button": list(self.button) if self.button else None,
            "sent_at": self.sent_at.isoformat() if self.sent_at else None,
            "quoted": self.quoted,
        }

    @classmethod
    def from_queue(cls, row: dict[str, Any], sender: Sender) -> Inbound:
        data = row["payload"]
        return cls(
            chat_id=row["chat_id"],
            sender=sender,
            message_id=row["tg_message_id"],
            text=data.get("text") or "",
            attachments=[Attachment(**a) for a in data.get("attachments") or []],
            reply_to_message_id=data.get("reply_to_message_id"),
            unsupported=list(data.get("unsupported") or []),
            button=tuple(data["button"]) if data.get("button") else None,
            sent_at=datetime.fromisoformat(data["sent_at"]) if data.get("sent_at") else None,
            quoted=data.get("quoted"),
        )


# --- what a run wants delivered to the chat, in order -------------------------------------------


@dataclass
class OutQuestion:
    text: str
    options: list[str]
    transaction_id: int | None
    # What is known so far of an entry that cannot be recorded until this question is answered
    # (kind, amount, counterparty, category, method, currency: whichever are known). It is
    # shown above the question as the entry's card, with the missing fields marked.
    entry: dict[str, Any] | None = None


@dataclass
class OutChart:
    png: bytes
    caption: str


@dataclass
class OutFile:
    kind: AttachmentKind
    file_id: str
    caption: str


OutItem = OutQuestion | OutChart | OutFile


# --- what was saved, as people are told of it ---------------------------------------------------


@dataclass(frozen=True)
class Change:
    """One thing that was saved, in pt-BR.

    `line` says it whole in one line ("Lançamento #1 registrado: Almoço (Sabor Mineiro) —
    R$ 45,00, Pix, Restaurantes"): for the person who did it, when it has to be reported in a
    line (a run that failed, the result of an authorized operation), and for the audit log.

    When the change is to an entry, `entry` is that entry as it was left and `done` what was
    done to it ("registrado", "atualizado", "restaurado", "excluído"): the other users are
    shown its card.
    """

    line: str
    entry: dict[str, Any] | None = None
    done: str = ""
