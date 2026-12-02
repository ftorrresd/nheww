"""Telegram: who may talk to nheww, which messages are meant for it, and how replies go out.

This is the only module that knows Telegram. It turns updates into `Inbound` events for the
engine and implements the engine's `Transport`.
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
    BufferedInputFile,
    CallbackQuery,
    InlineKeyboardButton,
    InlineKeyboardMarkup,
    LinkPreviewOptions,
    Message,
    ReplyParameters,
)

from .config import Settings
from .engine import Buttons, Engine
from .models import Attachment, Inbound, Sender
from .store import Store
from .text import to_plain

log = logging.getLogger(__name__)

MAX_DOWNLOAD = 20 * 1024 * 1024  # Telegram's limit for bot downloads
VOICE_MIMES = {"audio/ogg", "audio/opus", "audio/x-opus+ogg", "audio/wav", "audio/x-wav"}
ALBUM_WAIT = 1.2  # seconds to collect the photos of one album
SHUTDOWN_WAIT = 15  # seconds a message in progress gets to finish when the bot is stopped

_HELP_INTRO = (
    "O <b>nheww</b> registra os gastos e as receitas da casa e responde a perguntas sobre eles.\n\n"
)
_HELP_OUTRO = (
    "• Faça perguntas: <i>quanto gastamos com mercado este mês?</i>\n"
    "• Quando o nheww fizer uma pergunta, responda à mensagem ou toque em um dos botões.\n"
    "• Para corrigir um lançamento, informe a correção, de preferência respondendo à mensagem "
    "do nheww."
)
HELP = {
    "all": _HELP_INTRO + "• Informe um gasto ou uma receita aqui no grupo, por texto ou áudio. "
    "Não é necessário marcar o nheww.\n"
    "• Envie a foto ou o PDF de um comprovante.\n" + _HELP_OUTRO,
    "mention": _HELP_INTRO
    + "• Marque o nheww com @ e informe um gasto ou uma receita, por texto ou áudio.\n"
    "• Envie a foto ou o PDF de um comprovante com @ na legenda.\n"
    "• Ou responda a qualquer mensagem (um áudio, uma foto) marcando o nheww.\n" + _HELP_OUTRO,
}


def mention_pattern(names: Sequence[str]) -> re.Pattern[str]:
    """Matches "@name" for the bot's username and its aliases, whatever the letter case."""
    known = sorted({name for name in names if name}, key=len, reverse=True)
    if not known:
        return re.compile(r"(?!)")  # matches nothing
    alternatives = "|".join(re.escape(name) for name in known)
    return re.compile(rf"(?<!\w)@(?:{alternatives})\b", re.IGNORECASE)


def is_triggered(message: Message, bot_id: int, pattern: re.Pattern[str], trigger: str) -> bool:
    """Is this message meant for nheww?

    With trigger "all" (the default) everything said in the group is. With "mention" only
    @nheww and replies to nheww are. Messages that carry nothing (someone joined, a message
    was pinned, the group was renamed) never are.
    """
    if not (message.text or message.caption or any(extract_attachments(message))):
        return False
    if message.chat.type == "private" or trigger == "all":
        return True
    reply = message.reply_to_message
    if reply is not None and reply.from_user is not None and reply.from_user.id == bot_id:
        return True
    return bool(pattern.search(message.text or message.caption or ""))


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


def build_inbound(messages: Sequence[Message], bot_id: int, pattern: re.Pattern[str]) -> Inbound:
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

    reply = primary.reply_to_message
    quoted = None
    quoted_attachments: list[Attachment] = []
    quoted_unsupported: list[str] = []
    if reply is not None and (reply.from_user is None or reply.from_user.id != bot_id):
        # A reply to someone else's message: that message is the subject. The engine reads
        # its attachments only if nheww has not read that message already.
        quoted = reply.text or reply.caption
        if not attachments:
            quoted_attachments, quoted_unsupported = extract_attachments(reply)
    return Inbound(
        chat_id=primary.chat.id,
        sender=Sender(user.id, user.first_name or user.full_name, user.username),
        message_id=primary.message_id,
        text=" ".join(pattern.sub("", text).split()),
        attachments=attachments,
        reply_to_message_id=reply.message_id if reply is not None else None,
        unsupported=unsupported,
        sent_at=primary.date,
        quoted=quoted,
        quoted_attachments=quoted_attachments,
        quoted_unsupported=quoted_unsupported,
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

    async def typing(self, chat_id: int) -> None:
        await self.bot.send_chat_action(chat_id, ChatAction.TYPING)

    async def download(self, file_id: str) -> bytes:
        buffer = await self.bot.download(file_id)
        return buffer.read()


class TelegramAdapter:
    """Receives updates by long polling: outbound connections only, no open port."""

    def __init__(self, settings: Settings, bot: Bot, engine: Engine, store: Store) -> None:
        self.settings = settings
        self.bot = bot
        self.engine = engine
        self.store = store
        self.bot_id = 0
        self.pattern = mention_pattern(settings.aliases)
        self._albums: dict[str, list[Message]] = {}
        self.router = Router()
        self.router.message.register(self.on_message)
        self.router.callback_query.register(self.on_callback)
        self.dispatcher = Dispatcher()
        self.dispatcher.include_router(self.router)
        self.dispatcher.startup.register(self.start)

    def authorized(self, chat_id: int, chat_type: str, user_id: int | None) -> bool:
        if user_id not in self.settings.allowed_user_ids:
            return False
        return chat_type == "private" or chat_id == self.settings.chat_id

    def reveals_ids(self, chat_id: int, user_id: int) -> bool:
        """Who gets an answer to /id: it shows the numbers the allow-list is made of.

        Anyone while nothing is configured yet; anyone writing in the group itself (a person
        who has just joined it and is not on the list yet); and a person on the list in any
        chat (Telegram gives a group a new id when it turns it into a supergroup). The answer
        is the chat's id and the asker's own id, nothing from the ledger.
        """
        settings = self.settings
        if settings.setup_mode or user_id in settings.allowed_user_ids:
            return True
        return settings.chat_id is not None and chat_id == settings.chat_id

    async def start(self) -> None:
        me = await self.bot.get_me()
        self.bot_id = me.id
        self.pattern = mention_pattern([me.username or "", *self.settings.aliases])
        log.info("connected to Telegram as @%s", me.username)
        if self.settings.setup_mode:
            log.warning("SETUP MODE: no allowed users configured; only /id is answered")
            return
        # Learn both members up front, so "a Ana pagou" works before Ana ever writes.
        if self.settings.chat_id is not None:
            for user_id in sorted(self.settings.allowed_user_ids):
                try:
                    user = (await self.bot.get_chat_member(self.settings.chat_id, user_id)).user
                    await self.store.upsert_member(Sender(user.id, user.first_name, user.username))
                except Exception as exc:
                    log.warning("could not look up member %s in the group: %s", user_id, exc)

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
        command = (message.text or "").split()[0].split("@")[0].lower() if message.text else ""
        allowed = self.authorized(message.chat.id, message.chat.type, user.id)
        if command == "/id" and self.reveals_ids(message.chat.id, user.id):
            await message.reply(
                f"chat_id: <code>{message.chat.id}</code>\nseu user_id: <code>{user.id}</code>"
            )
            return
        if not allowed:
            if message.chat.type != "private":
                log.info(
                    "ignoring message in chat %s from user %s (not allowed)",
                    message.chat.id,
                    user.id,
                )
            return
        if command in ("/start", "/help", "/ajuda"):
            await message.reply(HELP[self.settings.trigger])
            return
        if message.media_group_id:
            await self._collect_album(message)
        else:
            await self._dispatch([message])

    async def _collect_album(self, message: Message) -> None:
        """An album arrives as separate messages; wait briefly and handle them as one."""
        album = self._albums.setdefault(message.media_group_id, [])
        album.append(message)
        if len(album) > 1:
            return
        await asyncio.sleep(ALBUM_WAIT)
        await self._dispatch(self._albums.pop(message.media_group_id))

    async def _dispatch(self, messages: Sequence[Message]) -> None:
        if not any(
            is_triggered(m, self.bot_id, self.pattern, self.settings.trigger) for m in messages
        ):
            return
        await self.engine.handle(build_inbound(messages, self.bot_id, self.pattern))

    async def on_callback(self, callback: CallbackQuery) -> None:
        await callback.answer()
        message, match = callback.message, re.fullmatch(r"q:(\d+):(\d+)", callback.data or "")
        if message is None or match is None:
            return
        if not self.authorized(message.chat.id, message.chat.type, callback.from_user.id):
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
