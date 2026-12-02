"""Which Telegram messages nheww acts on, and what it makes of them."""

from __future__ import annotations

import re
from datetime import UTC, datetime

from aiogram.types import Message

from nheww.engine import MSG_EMPTY, MSG_ERROR, MSG_LIMIT
from nheww.telegram import (
    HELP,
    TelegramAdapter,
    build_inbound,
    extract_attachments,
    is_triggered,
    keyboard,
    mention_pattern,
)

BOT_ID = 999
PATTERN = mention_pattern(["nheww_bot", "nheww"])
GROUP = {"id": -1001, "type": "supergroup", "title": "Casa"}
ANA = {"id": 111, "is_bot": False, "first_name": "Ana", "username": "ana_s"}
BRUNO = {"id": 222, "is_bot": False, "first_name": "Bruno"}
BOT = {"id": BOT_ID, "is_bot": True, "first_name": "nheww", "username": "nheww_bot"}
PHOTO = [
    {"file_id": "small", "file_unique_id": "u-small", "width": 90, "height": 90, "file_size": 1000},
    {"file_id": "big", "file_unique_id": "u-big", "width": 1280, "height": 960, "file_size": 90000},
]
VOICE = {"file_id": "v1", "file_unique_id": "u-v1", "duration": 6, "mime_type": "audio/ogg", "file_size": 9000}
STICKER = {
    "file_id": "s", "file_unique_id": "u-s", "type": "regular", "width": 1, "height": 1,
    "is_animated": False, "is_video": False,
}


def msg(message_id: int = 1, sender=ANA, chat=GROUP, **fields) -> Message:
    return Message.model_validate(
        {"message_id": message_id, "date": 1764700000, "chat": chat, "from": sender, **fields}
    )


def triggered(message: Message, trigger: str = "mention") -> bool:
    return is_triggered(message, BOT_ID, PATTERN, trigger)


def test_by_default_everything_said_in_the_group_is_for_nheww(settings):
    assert settings.trigger == "all"
    assert triggered(msg(text="paguei 45 no almoço"), trigger="all")
    assert triggered(msg(photo=PHOTO), trigger="all")
    assert triggered(msg(voice=VOICE), trigger="all")
    assert triggered(msg(sticker=STICKER), trigger="all")  # nheww says it cannot read it
    reply_to_bruno = msg(5, sender=BRUNO, text="oi").model_dump(by_alias=True, exclude_none=True)
    assert triggered(msg(6, text="pix", reply_to_message=reply_to_bruno), trigger="all")


def test_messages_that_carry_nothing_are_never_for_nheww():
    for trigger in ("all", "mention"):
        assert not triggered(msg(new_chat_members=[BRUNO]), trigger=trigger)
        assert not triggered(msg(new_chat_title="Casa 2"), trigger=trigger)
        assert not triggered(msg(chat={"id": 111, "type": "private"}), trigger=trigger)


def test_help_says_how_nheww_is_addressed():
    assert "Não é necessário marcar o nheww" in HELP["all"] and "@" not in HELP["all"]
    assert "Marque o nheww com @" in HELP["mention"]


def test_fixed_messages_are_serious_and_carry_no_emoji_but_the_status_marks():
    slang = re.compile(r"\b(oi|opa|valeu|fechou|beleza|show|pra|tá|tenta|manda)\b", re.IGNORECASE)
    for text in (*HELP.values(), MSG_ERROR, MSG_LIMIT, MSG_EMPTY):
        assert "!" not in text and not slang.search(text), text
        # ✅ done, ⚠️ needs attention, ❌ failed: only these, and only as the first character.
        rest = re.sub(r"^(✅|⚠️|❌) ", "", text)
        assert all(ord(char) < 0x2190 for char in rest), text  # arrows, symbols and emojis
    assert (MSG_ERROR[0], MSG_LIMIT[0], MSG_EMPTY[0]) == ("❌", "⚠", "❌")


def test_in_mention_mode_plain_group_chatter_is_ignored():
    assert not triggered(msg(text="amor, compra pão?"))
    assert not triggered(msg(text="fala com @outro_bot ou manda email pra a@nheww.com"))
    assert not triggered(msg(photo=PHOTO, caption="olha isso"))


def test_mentions_trigger_by_username_or_alias_in_text_or_caption():
    assert triggered(msg(text="@nheww_bot gastei 20 no mercado"))
    assert triggered(msg(text="gastei 20 no mercado @NHEWW"))
    assert triggered(msg(photo=PHOTO, caption="@nheww"))


def test_replies_to_nheww_trigger_without_a_mention():
    question = msg(5, sender=BOT, text="Qual foi a forma de pagamento?").model_dump(by_alias=True, exclude_none=True)
    assert triggered(msg(6, text="pix", reply_to_message=question))
    assert triggered(msg(6, voice=VOICE, reply_to_message=question))
    other = msg(5, sender=BRUNO, text="oi").model_dump(by_alias=True, exclude_none=True)
    assert not triggered(msg(6, text="pix", reply_to_message=other))


def test_private_chats_always_trigger():
    assert triggered(msg(text="gastei 20", chat={"id": 111, "type": "private"}))


def test_inbound_strips_the_mention_and_keeps_the_largest_photo():
    inbound = build_inbound([msg(7, photo=PHOTO, caption="@nheww_bot   almoço de hoje")], BOT_ID, PATTERN)
    assert inbound.text == "almoço de hoje"
    assert inbound.message_id == 7 and inbound.chat_id == -1001
    assert (inbound.sender.telegram_id, inbound.sender.name, inbound.sender.username) == (111, "Ana", "ana_s")
    assert [(a.kind, a.file_id, a.file_unique_id) for a in inbound.attachments] == [("image", "big", "u-big")]
    # Telegram's send time travels with the message: it becomes the entry's input timestamp.
    assert inbound.sent_at == datetime.fromtimestamp(1764700000, tz=UTC)


def test_a_reply_to_someone_elses_message_carries_that_message():
    voice_note = msg(8, sender=BRUNO, voice=VOICE).model_dump(by_alias=True, exclude_none=True)
    inbound = build_inbound([msg(9, text="@nheww", reply_to_message=voice_note)], BOT_ID, PATTERN)
    assert inbound.text == "" and inbound.reply_to_message_id == 8
    # Kept apart from the message's own attachments: the engine reads them only if it has to.
    assert inbound.attachments == []
    assert [(a.kind, a.file_id, a.duration) for a in inbound.quoted_attachments] == [("voice", "v1", 6)]

    receipt = msg(8, sender=BRUNO, text="Pix de R$ 50 para João").model_dump(by_alias=True, exclude_none=True)
    inbound = build_inbound([msg(9, text="registra esse", reply_to_message=receipt)], BOT_ID, PATTERN)
    assert inbound.quoted == "Pix de R$ 50 para João" and inbound.text == "registra esse"


def test_a_reply_to_nheww_is_not_quoted_back():
    question = msg(5, sender=BOT, text="Qual a forma?").model_dump(by_alias=True, exclude_none=True)
    inbound = build_inbound([msg(6, text="pix", reply_to_message=question)], BOT_ID, PATTERN)
    assert inbound.quoted is None and inbound.reply_to_message_id == 5
    assert inbound.attachments == [] and inbound.quoted_attachments == []


def test_an_album_becomes_one_event():
    second = [{**PHOTO[1], "file_id": "big2", "file_unique_id": "u-big2"}]
    album = [
        msg(12, photo=second, media_group_id="g1"),
        msg(11, photo=PHOTO, caption="@nheww dois comprovantes", media_group_id="g1"),
    ]
    inbound = build_inbound(album, BOT_ID, PATTERN)
    assert inbound.message_id == 11 and inbound.text == "dois comprovantes"
    assert [a.file_id for a in inbound.attachments] == ["big", "big2"]


def test_documents_pdfs_and_things_nheww_cannot_read():
    pdf = {"file_id": "d1", "file_unique_id": "u-d1", "file_name": "comprovante.pdf", "mime_type": "application/pdf", "file_size": 50000}
    assert [a.kind for a in extract_attachments(msg(document=pdf))[0]] == ["pdf"]
    png = {**pdf, "file_name": "print.png", "mime_type": "image/png"}
    assert [a.kind for a in extract_attachments(msg(document=png))[0]] == ["image"]

    sheet = {**pdf, "file_name": "gastos.xlsx", "mime_type": "application/vnd.ms-excel"}
    # What nheww cannot read is described in English: the note is for the model, not the chat.
    assert extract_attachments(msg(document=sheet)) == ([], ["the file gastos.xlsx"])
    huge = {**pdf, "file_size": 30 * 1024 * 1024}
    assert extract_attachments(msg(document=huge)) == ([], ["a file that is too large (over 20 MB)"])
    mp3 = {"file_id": "a1", "file_unique_id": "u-a1", "duration": 5, "mime_type": "audio/mpeg"}
    assert extract_attachments(msg(audio=mp3))[0] == []
    assert extract_attachments(msg(sticker=STICKER)) == ([], ["a sticker"])


def test_keyboard_puts_short_options_two_per_row():
    short = keyboard([("Pix", "q:1:0"), ("Crédito", "q:1:1"), ("Débito", "q:1:2")])
    assert [[b.text for b in row] for row in short.inline_keyboard] == [["Pix", "Crédito"], ["Débito"]]
    long = keyboard([("É o mesmo lançamento", "q:1:0"), ("É outro gasto", "q:1:1")])
    assert [len(row) for row in long.inline_keyboard] == [1, 1]


def test_only_the_household_is_authorized(settings):
    adapter = TelegramAdapter(settings, bot=None, engine=None, store=None)
    assert adapter.authorized(-1001, "supergroup", 111)
    assert adapter.authorized(111, "private", 111)  # a member may also talk in private
    assert not adapter.authorized(-1001, "supergroup", 333)  # stranger in the group
    assert not adapter.authorized(-2002, "supergroup", 111)  # member, but another group
    assert not adapter.authorized(333, "private", 333)
    assert not adapter.authorized(-1001, "supergroup", None)
