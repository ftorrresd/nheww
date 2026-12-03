"""What nheww makes of a Telegram message, and the fixed things it says."""

from __future__ import annotations

import re
from datetime import UTC, datetime

from aiogram.types import Message

from nheww import engine, gate
from nheww.config import Settings
from nheww.telegram import COMMANDS, build_inbound, extract_attachments, keyboard

ANA = {"id": 111, "is_bot": False, "first_name": "Ana", "username": "ana_s"}
BOT = {"id": 999, "is_bot": True, "first_name": "nheww", "username": "nheww_bot"}
PRIVATE = {"id": 111, "type": "private", "first_name": "Ana"}
PHOTO = [
    {"file_id": "small", "file_unique_id": "u-small", "width": 90, "height": 90, "file_size": 1000},
    {"file_id": "big", "file_unique_id": "u-big", "width": 1280, "height": 960, "file_size": 90000},
]
VOICE = {"file_id": "v1", "file_unique_id": "u-v1", "duration": 6, "mime_type": "audio/ogg", "file_size": 9000}
STICKER = {
    "file_id": "s", "file_unique_id": "u-s", "type": "regular", "width": 1, "height": 1,
    "is_animated": False, "is_video": False,
}


def msg(message_id: int = 1, sender=ANA, chat=PRIVATE, **fields) -> Message:
    return Message.model_validate(
        {"message_id": message_id, "date": 1764700000, "chat": chat, "from": sender, **fields}
    )


def test_a_private_message_becomes_an_event_with_the_largest_photo():
    inbound = build_inbound([msg(7, photo=PHOTO, caption="  almoço   de hoje ")])
    assert inbound.text == "almoço de hoje"
    # In a private chat the chat's id is the person's id: that is how the gate tells it apart.
    assert inbound.message_id == 7 and inbound.chat_id == inbound.sender.telegram_id == 111
    assert (inbound.sender.name, inbound.sender.username) == ("Ana", "ana_s")
    assert [(a.kind, a.file_id, a.file_unique_id) for a in inbound.attachments] == [("image", "big", "u-big")]
    # Telegram's send time travels with the message: it becomes the entry's input timestamp.
    assert inbound.sent_at == datetime.fromtimestamp(1764700000, tz=UTC)
    assert inbound.reply_to_message_id is None and inbound.quoted is None and inbound.button is None


def test_a_reply_carries_the_text_of_what_it_answers_whoever_wrote_it():
    question = msg(5, sender=BOT, text="Qual a forma?").model_dump(by_alias=True, exclude_none=True)
    inbound = build_inbound([msg(6, text="pix", reply_to_message=question)])
    assert (inbound.reply_to_message_id, inbound.quoted, inbound.text) == (5, "Qual a forma?", "pix")

    notice = msg(8, sender=BOT, photo=PHOTO, caption="Gastos por categoria").model_dump(by_alias=True, exclude_none=True)
    inbound = build_inbound([msg(9, text="e o mês passado?", reply_to_message=notice)])
    assert inbound.quoted == "Gastos por categoria" and inbound.attachments == []


def test_an_album_becomes_one_event():
    second = [{**PHOTO[1], "file_id": "big2", "file_unique_id": "u-big2"}]
    album = [
        msg(12, photo=second, media_group_id="g1"),
        msg(11, photo=PHOTO, caption="dois comprovantes", media_group_id="g1"),
    ]
    inbound = build_inbound(album)
    assert inbound.message_id == 11 and inbound.text == "dois comprovantes"
    assert [a.file_id for a in inbound.attachments] == ["big", "big2"]


def test_documents_pdfs_and_things_nheww_cannot_read():
    pdf = {"file_id": "d1", "file_unique_id": "u-d1", "file_name": "comprovante.pdf", "mime_type": "application/pdf", "file_size": 50000}
    assert [a.kind for a in extract_attachments(msg(document=pdf))[0]] == ["pdf"]
    png = {**pdf, "file_name": "print.png", "mime_type": "image/png"}
    assert [a.kind for a in extract_attachments(msg(document=png))[0]] == ["image"]
    assert [(a.kind, a.duration) for a in extract_attachments(msg(voice=VOICE))[0]] == [("voice", 6)]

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


def test_fixed_messages_are_serious_and_carry_no_emoji_but_the_status_marks(settings):
    fixed = [
        getattr(module, name)
        for module in (engine, gate)
        for name in dir(module)
        if name.startswith("MSG_")
    ]
    assert len(fixed) == 18
    # The ones that are built: the notices about a thread, the greeting of someone already in,
    # the help, and the descriptions in the command menu.
    built = [
        engine.thread_waiting(3, "21:40"), engine.thread_resolved(3),
        engine.thread_expired(3, "21:40", authorization=False), engine.thread_expired(3, "21:40", authorization=True),
        engine.thread_expired(3, "21:40", authorization=False, recorded=False),
        gate.welcome("Ana"), gate.already_in("Ana"), gate.help_text(settings),
        *(description for _, description in COMMANDS),
    ]
    slang = re.compile(r"\b(oi|opa|valeu|fechou|beleza|show|pra|tá|tenta|manda)\b", re.IGNORECASE)
    for text in (*fixed, *built):
        assert "!" not in text and not slang.search(text), text
        # ✅ done, ⚠️ needs attention, ❌ failed: only these, and only as the first character.
        rest = re.sub(r"^(✅|⚠️|❌) ", "", text)
        assert all(ord(char) < 0x2190 for char in rest), text  # arrows, symbols and emojis
    assert (engine.MSG_ERROR[0], engine.MSG_LIMIT[0], engine.MSG_NO_CREDITS[0], engine.MSG_CREDITS_BACK[0]) == ("❌", "⚠", "⚠", "✅")
    assert (gate.MSG_WRONG_KEY[0], gate.MSG_KEY_ACCEPTED[0], gate.MSG_AUTH_CANCELLED[0]) == ("❌", "✅", "❌")
    # Asking for the key is a request, not an outcome: it carries no mark.
    assert gate.MSG_LOGIN.startswith("Olá. Sou o nheww, o assistente financeiro desta casa.")
    assert gate.MSG_LOGIN.endswith("informe a chave de acesso, por favor.")
    # Serious is not impersonal: it is an assistant that speaks, in the first person, and it
    # does not sound like a system reporting on itself.
    spoken = {
        engine.MSG_ERROR: "Tive um problema e não consegui", engine.MSG_EMPTY: "Não consegui concluir",
        engine.MSG_LIMIT: "Volto a atender amanhã", engine.MSG_HELD: "Guardei a sua mensagem e respondo",
        engine.MSG_CREDITS_BACK: "Estou de volta", gate.MSG_KEY_ACCEPTED: "Como devo chamar você?",
        gate.MSG_NAME_NEEDED: "Preciso do seu nome", gate.MSG_BLOCKED: "bloqueei o acesso",
        gate.welcome("Ana"): "Prazer, Ana.", gate.help_text(settings): "Sou o <b>nheww</b>. Registro",
        engine.thread_expired(3, "21:40", authorization=False): "não recebi resposta até 21:40",
        engine.thread_waiting(3, "21:40"): "aguardo sua resposta até 21:40",
    }
    for text, phrase in spoken.items():
        assert phrase in text, text
    system_wording = re.compile(r"com sucesso|Operação concluída|foi processad|Acesso restrito\. Informe|Ocorreu um erro")
    assert not any(system_wording.search(text) for text in (*fixed, *built))


def test_help_explains_threads_replies_and_reports_and_no_longer_mentions_a_group(settings):
    text = gate.help_text(settings)  # the test household: São Paulo's clock, no reports
    assert "Responda em até 10 minutos" in text and "chave de acesso" in text
    assert "grupo" not in text and "@" not in text
    assert "<i>Assunto 12: aguardo sua resposta até 21:40.</i>" in text and "<b>Responder</b>" in text
    assert "atendimento" not in text
    assert "Relatórios" not in text
    # Who was paid is part of every entry, and nheww asks when the message does not say.
    assert "todo lançamento tem um. Se faltar, eu pergunto antes de registrar." in text

    # With the defaults: the three reports, with their hours, on the Manaus clock.
    defaults = Settings(_env_file=None, NHEWW_THREAD_MINUTES="5")
    text = gate.help_text(defaults)
    assert "Responda em até 5 minutos" in text
    assert text.splitlines()[-1] == (
        "• Relatórios (horário de Manaus): diário, todos os dias às 10h; "
        "semanal, às segundas-feiras às 16h; mensal, no dia 1º às 15h."
    )
    defaults.weekly_summary = defaults.monthly_summary = False
    assert gate.help_text(defaults).splitlines()[-1] == "• Relatórios (horário de Manaus): diário, todos os dias às 10h."
    defaults.thread_minutes = 1
    assert "Responda em até 1 minuto, por texto" in gate.help_text(defaults)
    assert Settings(_env_file=None, NHEWW_TIMEZONE="America/Sao_Paulo").place == "Sao Paulo"


def test_the_command_menu_is_in_portuguese_and_matches_what_the_gate_understands():
    assert [name for name, _ in COMMANDS] == ["entrar", "ajuda"]
    assert "/entrar" in gate.LOGIN_COMMANDS and "/start" in gate.LOGIN_COMMANDS
    # Telegram's rules for a command: lower case, digits and underscores; a short description.
    for name, description in COMMANDS:
        assert re.fullmatch(r"[a-z0-9_]{1,32}", name) and 1 <= len(description) <= 256
