"""Plain data passed between the transport (Telegram or console), the engine and the agent."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
from typing import Literal

AttachmentKind = Literal["image", "voice", "pdf"]


@dataclass(frozen=True)
class Sender:
    telegram_id: int
    name: str
    username: str | None = None


@dataclass(frozen=True)
class Member:
    id: int
    telegram_id: int
    name: str
    username: str | None = None


@dataclass(frozen=True)
class Attachment:
    kind: AttachmentKind
    file_id: str
    file_unique_id: str
    mime: str = ""
    duration: int | None = None  # seconds, voice only


@dataclass
class Inbound:
    """One thing a household member sent to nheww, already authorized by the transport."""

    chat_id: int
    sender: Sender
    message_id: int | None = None  # Telegram message id; None for button taps
    text: str = ""
    attachments: list[Attachment] = field(default_factory=list)
    reply_to_message_id: int | None = None
    unsupported: list[str] = field(default_factory=list)  # e.g. "a video", "a sticker"
    button: tuple[int, int] | None = None  # (question id, option index)
    sent_at: datetime | None = None  # when it was sent, timezone-aware; None means just now
    # The replied-to message, when it is not one of nheww's. Its attachments are used only if
    # nheww has not already read that message.
    quoted: str | None = None
    quoted_attachments: list[Attachment] = field(default_factory=list)
    quoted_unsupported: list[str] = field(default_factory=list)


# --- what a run wants delivered to the chat, in order -------------------------------------------


@dataclass
class OutQuestion:
    text: str
    options: list[str]
    to_member: Member | None
    transaction_id: int | None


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
