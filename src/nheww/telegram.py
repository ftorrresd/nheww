"""Telegram: private chats in, replies out.

This is the only module that knows Telegram. It turns what people send to the bot in their
private chat into `Inbound` events for the engine, and implements the engine's `Transport`.
It decides nothing about who may use nheww: every private message goes to the engine, whose
gate asks for the access key. Groups and channels are ignored.
"""

from __future__ import annotations

import asyncio
import logging
import re
from collections.abc import Sequence

from aiogram import Bot, Dispatcher, Router
from aiogram.client.default import DefaultBotProperties
from aiogram.client.session.aiohttp import AiohttpSession
from aiogram.client.telegram import TelegramAPIServer
from aiogram.enums import ChatAction, ParseMode
from aiogram.exceptions import TelegramBadRequest, TelegramRetryAfter
from aiogram.types import (
    BotCommand,
    BufferedInputFile,
    CallbackQuery,
    InlineKeyboardButton,
    InlineKeyboardMarkup,
    LinkPreviewOptions,
    Message,
    ReplyParameters,
)

from .engine import Buttons, Engine
from .models import Attachment, Inbound, Sender
from .text import to_plain

log = logging.getLogger(__name__)

MAX_DOWNLOAD = 20 * 1024 * 1024  # Telegram's limit for bot downloads
VOICE_MIMES = {"audio/ogg", "audio/opus", "audio/x-opus+ogg", "audio/wav", "audio/x-wav"}
ALBUM_WAIT = 1.2  # seconds to collect the photos of one album
SHUTDOWN_WAIT = 15  # seconds a message in progress gets to finish when the bot is stopped

# The command menu Telegram shows next to the message box, in Portuguese. /start is not listed:
# it is what Telegram's own "Iniciar" button sends the first time someone opens the bot, its
# name cannot be changed, and nheww answers it exactly as it answers /entrar.
COMMANDS = (
    ("entrar", "Entrar com a chave de acesso"),
    ("ajuda", "Como usar o nheww"),
)


def extract_attachments(message: Message) -> tuple[list[Attachment], list[str]]:
    """What nheww can read in a message, and a label for each thing it cannot."""
    attachments: list[Attachment] = []
    unsupported: list[str] = []

    def add(kind, media, mime: str = "", duration: int | None = None) -> None:
        if (media.file_size or 0) > MAX_DOWNLOAD:
            unsupported.append("a file that is too large (over 20 MB)")
        else:
            attachments.append(
                Attachment(kind, media.file_id, media.file_unique_id, mime, duration)
            )

    if message.photo:
        add("image", message.photo[-1], "image/jpeg")
    if message.voice:
        add("voice", message.voice, message.voice.mime_type or "audio/ogg", message.voice.duration)
    if message.audio:
        if (message.audio.mime_type or "") in VOICE_MIMES:
            add("voice", message.audio, message.audio.mime_type or "", message.audio.duration)
        else:
            unsupported.append(
                "an audio file in a format nheww cannot hear (it should be sent as a voice message)"
            )
    if message.document:
        mime = message.document.mime_type or ""
        if mime.startswith("image/"):
            add("image", message.document, mime)
        elif mime == "application/pdf":
            add("pdf", message.document, mime)
        else:
            unsupported.append(f"the file {message.document.file_name or '(unnamed)'}")
    for label, present in (
        ("a video", message.video or message.video_note or message.animation),
        ("a sticker", message.sticker),
        ("a location", message.location),
        ("a contact", message.contact),
        ("a poll", message.poll),
    ):
        if present:
            unsupported.append(label)
    return attachments, unsupported


def build_inbound(messages: Sequence[Message]) -> Inbound:
    """One event from one message, or from the several messages of an album."""
    primary = min(messages, key=lambda m: m.message_id)
    user = primary.from_user
    text = next((m.text or m.caption for m in messages if m.text or m.caption), "")
    attachments: list[Attachment] = []
    unsupported: list[str] = []
    for message in sorted(messages, key=lambda m: m.message_id):
        found, skipped = extract_attachments(message)
        attachments += found
        unsupported += skipped

    # The text of the message being replied to always comes along. The engine keeps it only
    # when that message is not part of a thread the model still sees.
    reply = primary.reply_to_message
    return Inbound(
        chat_id=primary.chat.id,
        sender=Sender(user.id, user.first_name or user.full_name, user.username),
        message_id=primary.message_id,
        text=" ".join(text.split()),
        attachments=attachments,
        reply_to_message_id=reply.message_id if reply is not None else None,
        unsupported=unsupported,
        sent_at=primary.date,
        quoted=(reply.text or reply.caption) if reply is not None else None,
    )


def keyboard(buttons: Buttons) -> InlineKeyboardMarkup:
    per_row = 2 if all(len(label) <= 14 for label, _ in buttons) else 1
    rows = [buttons[i : i + per_row] for i in range(0, len(buttons), per_row)]
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [InlineKeyboardButton(text=label, callback_data=data) for label, data in row]
            for row in rows
        ]
    )


class TelegramTransport:
    def __init__(self, bot: Bot) -> None:
        self.bot = bot

    async def _retry(self, send):
        """Send, waiting once if Telegram asks us to slow down."""
        try:
            return await send()
        except TelegramRetryAfter as exc:
            await asyncio.sleep(exc.retry_after + 1)
            return await send()

    async def send_text(
        self,
        chat_id: int,
        text: str,
        *,
        reply_to: int | None = None,
        buttons: Buttons | None = None,
    ) -> int:
        options = {
            "reply_parameters": ReplyParameters(
                message_id=reply_to, allow_sending_without_reply=True
            )
            if reply_to
            else None,
            "reply_markup": keyboard(buttons) if buttons else None,
            "link_preview_options": LinkPreviewOptions(is_disabled=True),
        }
        try:
            message = await self._retry(lambda: self.bot.send_message(chat_id, text, **options))
        except TelegramBadRequest as exc:
            if "parse" not in str(exc).lower():
                raise
            # Telegram refused the markup: the words matter more than the formatting.
            log.warning("telegram rejected the formatting, sending plain text: %s", exc)
            message = await self._retry(
                lambda: self.bot.send_message(chat_id, to_plain(text), parse_mode=None, **options)
            )
        return message.message_id

    async def send_photo(self, chat_id: int, png: bytes, caption: str) -> int:
        photo = BufferedInputFile(png, filename="nheww.png")
        message = await self._retry(
            lambda: self.bot.send_photo(chat_id, photo, caption=caption or None)
        )
        return message.message_id

    async def send_file(self, chat_id: int, kind: str, file_id: str, caption: str) -> int:
        if kind == "image":
            send = lambda: self.bot.send_photo(chat_id, file_id, caption=caption)  # noqa: E731
        elif kind == "voice":
            send = lambda: self.bot.send_voice(chat_id, file_id, caption=caption)  # noqa: E731
        else:
            send = lambda: self.bot.send_document(chat_id, file_id, caption=caption)  # noqa: E731
        return (await self._retry(send)).message_id

    async def edit_text(self, chat_id: int, message_id: int, text: str) -> None:
        await self.bot.edit_message_text(
            text=text, chat_id=chat_id, message_id=message_id, reply_markup=None
        )

    async def clear_buttons(self, chat_id: int, message_id: int) -> None:
        await self.bot.edit_message_reply_markup(
            chat_id=chat_id, message_id=message_id, reply_markup=None
        )

    async def delete_message(self, chat_id: int, message_id: int) -> None:
        """Remove a message the person sent (the access key) from the private chat."""
        await self.bot.delete_message(chat_id, message_id)

    async def typing(self, chat_id: int) -> None:
        """Telegram's own "typing…" indicator, shown under the bot's name for five seconds or
        until the bot sends something (Bot API sendChatAction). It is not a message: nothing
        is written in the chat."""
        await self.bot.send_chat_action(chat_id, ChatAction.TYPING)

    async def download(self, file_id: str) -> bytes:
        buffer = await self.bot.download(file_id)
        return buffer.read()


class TelegramAdapter:
    """Receives updates by long polling: outbound connections only, no open port."""

    def __init__(self, bot: Bot, engine: Engine) -> None:
        self.bot = bot
        self.engine = engine
        self._albums: dict[str, list[Message]] = {}
        self.router = Router()
        self.router.message.register(self.on_message)
        self.router.callback_query.register(self.on_callback)
        self.dispatcher = Dispatcher()
        self.dispatcher.include_router(self.router)
        self.dispatcher.startup.register(self.start)

    async def start(self) -> None:
        me = await self.bot.get_me()
        log.info("connected to Telegram as @%s", me.username)
        try:
            await self.bot.set_my_commands(
                [BotCommand(command=name, description=text) for name, text in COMMANDS]
            )
        except Exception as exc:  # the menu is a convenience: the bot works without it
            log.warning("could not set the command menu: %s", exc)

    async def run(self) -> None:
        """Poll until SIGTERM/SIGINT or stop(); a message being handled gets time to finish."""
        await self.dispatcher.start_polling(
            self.bot,
            allowed_updates=["message", "callback_query"],
            tasks_shutdown_timeout=SHUTDOWN_WAIT,
        )

    async def stop(self) -> None:
        await self.dispatcher.stop_polling()

    async def on_message(self, message: Message) -> None:
        user = message.from_user
        if user is None or user.is_bot:
            return
        if message.chat.type != "private":
            log.info("ignoring a message in chat %s: nheww only works in private", message.chat.id)
            return
        if message.media_group_id:
            await self._collect_album(message)
        else:
            await self.engine.handle(build_inbound([message]))

    async def _collect_album(self, message: Message) -> None:
        """An album arrives as separate messages; wait briefly and handle them as one."""
        album = self._albums.setdefault(message.media_group_id, [])
        album.append(message)
        if len(album) > 1:
            return
        await asyncio.sleep(ALBUM_WAIT)
        await self.engine.handle(build_inbound(self._albums.pop(message.media_group_id)))

    async def on_callback(self, callback: CallbackQuery) -> None:
        await callback.answer()
        message, match = callback.message, re.fullmatch(r"q:(\d+):(\d+)", callback.data or "")
        if message is None or match is None or message.chat.type != "private":
            return
        user = callback.from_user
        await self.engine.handle(
            Inbound(
                chat_id=message.chat.id,
                sender=Sender(user.id, user.first_name or user.full_name, user.username),
                button=(int(match[1]), int(match[2])),
            )
        )


def make_bot(token: str, api_url: str | None = None) -> Bot:
    """`api_url` points the bot at another Bot API server (a self-hosted one, or a test fake)."""
    session = AiohttpSession(api=TelegramAPIServer.from_base(api_url)) if api_url else None
    return Bot(token, session=session, default=DefaultBotProperties(parse_mode=ParseMode.HTML))
