"""The real aiogram bot, long-polling a fake Telegram over HTTP, with a scripted model."""

from __future__ import annotations

import asyncio
import contextlib

import pytest

import nheww.telegram
from nheww.config import Settings
from nheww.engine import Engine
from nheww.gate import MSG_AUTH_CONFIRM, MSG_KEY_ACCEPTED, MSG_LOGIN
from nheww.telegram import TelegramAdapter, TelegramTransport, make_bot
from tests.fake_telegram import ANA, BOT, BRUNO, GROUP, STRANGER, FakeTelegram, private
from tests.helpers import KEY, card, say, use, waiting, wall_clock

LUNCH = {
    "kind": "expense", "amount": 45, "date": "2026-12-01", "description": "Almoço",
    "category": "Restaurantes", "counterparty": "Sabor Mineiro",
}


@pytest.fixture
async def telegram():
    server = FakeTelegram()
    await server.start()
    yield server
    await server.stop()


@contextlib.asynccontextmanager
async def running(settings: Settings, store, llm, telegram: FakeTelegram):
    """Runs the bot exactly as `nheww run` does, until the block ends."""
    bot = make_bot(settings.telegram_bot_token, api_url=telegram.base)
    engine = Engine(settings, store, llm, TelegramTransport(bot))
    adapter = TelegramAdapter(bot, engine)
    task = asyncio.create_task(adapter.run())
    try:
        await telegram.until(lambda: task.done() or telegram.sent("getUpdates"))
        if task.done():
            task.result()  # the bot stopped during startup: show why
        yield
    finally:
        if not task.done():
            await adapter.stop()
        await task


async def test_a_stranger_logs_in_with_the_key_and_a_name_over_the_wire(settings, store, llm, telegram, ana):
    async with running(settings, store, llm, telegram):
        assert telegram.sent("getUpdates")[0]["allowed_updates"] == ["message", "callback_query"]
        # The command menu next to the message box is in Portuguese.
        assert telegram.sent("setMyCommands") == [{"commands": [
            {"command": "entrar", "description": "Entrar com a chave de acesso"},
            {"command": "ajuda", "description": "Como usar o nheww"},
        ]}]

        # /start is what Telegram's own "Iniciar" button sends when someone opens the bot.
        telegram.push(message=telegram.message(10, sender=STRANGER, text="/start"))
        await telegram.until(lambda: len(telegram.sent(chat=333)) == 1)
        telegram.push(message=telegram.message(11, sender=STRANGER, text=KEY))
        await telegram.until(lambda: len(telegram.sent(chat=333)) == 2)
        telegram.push(message=telegram.message(12, sender=STRANGER, text="Zé"))
        await telegram.until(lambda: len(telegram.sent(chat=333)) == 3 and telegram.sent(chat=111))

        asked, accepted, welcome = telegram.sent(chat=333)
        assert (asked["text"], accepted["text"]) == (MSG_LOGIN, MSG_KEY_ACCEPTED)
        assert welcome["text"].startswith("✅ Prazer, Zé. O seu cadastro está concluído.") and welcome["parse_mode"] == "HTML"
        # The message with the key was deleted from the chat, and Ana was told someone joined.
        assert telegram.sent("deleteMessage") == [{"chat_id": "333", "message_id": "11"}]
        assert telegram.sent(chat=111)[0]["text"] == "<b>Zé</b>\n✅ Novo usuário cadastrado no nheww."
    assert (await store.get_user(333)).name == "Zé" and llm.requests == []


async def test_the_bot_works_without_the_command_menu(settings, store, llm, telegram, ana):
    telegram.refuse = {"setMyCommands"}
    async with running(settings, store, llm, telegram):
        telegram.push(message=telegram.message(10, text="/entrar"))
        await telegram.until(lambda: telegram.sent())
        assert telegram.sent()[0]["text"].startswith("✅ Você já tem acesso, Ana.")
    assert len(telegram.sent("setMyCommands")) == 1  # tried once, not insisted on


async def test_typing_is_telegrams_own_indicator_and_never_a_message(settings, store, llm, telegram, monkeypatch, ana, bruno):
    """While a message is worked on, the person sees the "typing…" that Telegram itself shows
    under the bot's name: the Bot API's sendChatAction, repeated for as long as the work lasts.
    Nothing is written in the chat for it."""
    monkeypatch.setattr("nheww.engine.TYPING_EVERY", 0.05)  # Telegram forgets the signal in 5 s
    turns = [use(("record_transaction", LUNCH | {"method": "pix"})), say("✅ Registrei o almoço no Sabor Mineiro, Ana: R$ 45,00 no Pix, em Restaurantes (#1).")]

    async def slow_model(_messages):
        await asyncio.sleep(0.3)
        return turns.pop(0)

    llm.respond = slow_model
    async with running(settings, store, llm, telegram):
        telegram.push(message=telegram.message(10, text="paguei 45 no almoço no sabor mineiro, pix"))
        await telegram.until(lambda: len(telegram.raw()) == 2)  # the answer to Ana, the notice to Bruno

        signals = telegram.sent("sendChatAction")
        assert len(signals) >= 4 and all(signal == {"chat_id": "111", "action": "typing"} for signal in signals)
        # Every signal came before the answer: the indicator ends when the message arrives.
        order = [name for name, _ in telegram.calls if name in ("sendChatAction", "sendMessage")]
        assert order == ["sendChatAction"] * len(signals) + ["sendMessage"] * 2
        # And the two messages are the answer and the notice: no line about typing in any chat.
        written = [message["text"] for message in telegram.raw()]
        assert written[0].startswith("✅ Registrei o almoço") and written[1].startswith("<b>Ana</b>\n✅ Lançamento registrado: Almoço\n• Pago a: ")
        assert not any("digitando" in text.lower() for text in written)


async def test_expense_question_and_button_tap_over_the_wire(settings, store, llm, telegram, ana, bruno):
    llm.queue(
        use(("record_transaction", LUNCH)),
        use(("ask_question", {"question": "Qual foi a forma de pagamento?", "options": ["Pix", "Crédito"], "transaction_id": 1})),
        say("✅ Gasto registrado com sucesso.\nAlmoço — **R$ 45,00**, Restaurantes (#1)"),
    )
    async with running(settings, store, llm, telegram):
        telegram.push(message=telegram.message(10, text="paguei 45 no almoço"))
        await telegram.until(lambda: len(telegram.sent()) == 3)

        answer, question = telegram.sent(chat=111)
        assert answer["text"] == "✅ Gasto registrado com sucesso.\nAlmoço — <b>R$ 45,00</b>, Restaurantes (#1)"
        assert answer["parse_mode"] == "HTML"
        reply_to = answer["reply_parameters"]
        assert (reply_to["message_id"], reply_to["allow_sending_without_reply"]) == (10, True)
        assert answer["link_preview_options"] == {"is_disabled": True}
        assert question["text"] == "Qual foi a forma de pagamento?"
        assert question["reply_markup"] == {
            "inline_keyboard": [[{"text": "Pix", "callback_data": "q:1:0"}, {"text": "Crédito", "callback_data": "q:1:1"}]]
        }
        assert telegram.sent("sendChatAction")[0] == {"chat_id": "111", "action": "typing"}
        # Bruno is told in his own chat.
        assert telegram.raw(chat=222)[0]["text"] == "<b>Ana</b>\n✅ Lançamento registrado: Almoço\n" + card("Sabor Mineiro", "R$ 45,00", "Restaurantes", "", 1, date="01/12/2026")
        # nheww asked her something, so the subject stays open: the question, the last message,
        # says in a line below it until when nheww waits. The answer above it says nothing.
        # The answer carries the entry's card, with the payment method still not given.
        first, asked_raw = telegram.raw(chat=111)
        assert first["text"] == (
            "✅ Gasto registrado com sucesso.\nAlmoço — <b>R$ 45,00</b>, Restaurantes (#1)\n\n"
            + card("Sabor Mineiro", "R$ 45,00", "Restaurantes", "", 1, date="01/12/2026")
        )
        said, line = asked_raw["text"].split("\n\n")
        assert said == "Qual foi a forma de pagamento?" and line.startswith("<i>") and line.endswith("</i>")
        [waits] = telegram.notices()
        assert waiting(1).match(waits["text"])

        # Ana taps "Crédito" on the question nheww sent (the fake numbered it 901, after the
        # answer).
        llm.queue(use(("update_transaction", {"transaction_id": 1, "method": "credit_card"})), say("✅ Lançamento #1 atualizado."))
        asked = {"message_id": 901, "date": 1, "chat": private(ANA), "from": BOT, "text": "Qual foi a forma de pagamento?"}
        telegram.push(callback_query={"id": "cb-1", "from": ANA, "chat_instance": "ci", "data": "q:1:1", "message": asked})
        await telegram.until(lambda: len(telegram.sent()) == 5)

        assert telegram.sent("answerCallbackQuery") == [{"callback_query_id": "cb-1"}]
        [edit] = telegram.sent("editMessageText")
        assert (edit["message_id"], edit["text"]) == ("901", "Qual foi a forma de pagamento?\n\n✅ <b>Crédito</b>")
        # The tap continued the same subject, which is now resolved: the answer says so, in a
        # line below it. (The edited question lost its waiting line with its buttons.)
        assert telegram.raw(chat=111)[-1]["text"] == (
            "✅ Lançamento #1 atualizado.\n\n"
            + card("Sabor Mineiro", "R$ 45,00", "Restaurantes", "Crédito", 1, date="01/12/2026")
            + "\n\n<i>Assunto 1 resolvido.</i>"
        )
        # Bruno was shown the entry as recorded, and then as changed: the same cards she saw.
        assert telegram.cards(chat=222) == [
            card("Sabor Mineiro", "R$ 45,00", "Restaurantes", "", 1, date="01/12/2026"),
            card("Sabor Mineiro", "R$ 45,00", "Restaurantes", "Crédito", 1, date="01/12/2026"),
        ]
        assert telegram.raw(chat=222)[-1]["text"].startswith("<b>Ana</b>\n✅ Lançamento atualizado: Almoço\n• Pago a: ")
        assert [m["text"] for m in telegram.notices()][1:] == ["Assunto 1 resolvido."]
        assert telegram.notices(chat=222) == []  # Bruno hears about the entry, not about her threads
    assert (await store.get_transaction(1))["method"] == "credit_card"


async def test_a_deletion_is_authorized_over_the_wire(settings, store, llm, telegram, ana):
    llm.queue(use(("record_transaction", LUNCH)), say("✅ Gasto registrado com sucesso (#1)."))
    async with running(settings, store, llm, telegram):
        telegram.push(message=telegram.message(10, text="paguei 45 no almoço"))
        await telegram.until(lambda: len(telegram.sent()) == 1)
        llm.queue(use(("delete_transaction", {"transaction_id": 1, "reason": "engano"})))
        telegram.push(message=telegram.message(11, text="apaga o lançamento 1"))
        await telegram.until(lambda: len(telegram.sent()) == 2)
        telegram.push(message=telegram.message(12, text=KEY))
        await telegram.until(lambda: len(telegram.sent()) == 3)
        telegram.push(message=telegram.message(13, text="sim"))
        await telegram.until(lambda: len(telegram.sent()) == 4)

        prompt, confirm, done = (m["text"] for m in telegram.sent()[1:])
        assert prompt.startswith("⚠️ Operação destrutiva solicitada:\n• Excluir o lançamento #1")
        assert confirm == MSG_AUTH_CONFIRM
        assert done == "✅ Lançamento #1 excluído: Almoço (Sabor Mineiro) — R$ 45,00, Restaurantes"
        assert telegram.sent("deleteMessage") == [{"chat_id": "111", "message_id": "12"}]
        # Two subjects: the lunch, settled in one message, says nothing about itself; the
        # deletion waits for the key and then for the "sim", each time saying until when, and
        # its result says that it is resolved.
        lines = [m["text"] for m in telegram.notices()]
        assert len(lines) == 3 and waiting(2).match(lines[0]) and waiting(2).match(lines[1])
        assert lines[2] == "Assunto 2 resolvido."
        asked_for_key, confirm_raw, result = telegram.raw()[1:]
        assert asked_for_key["text"].startswith("⚠️ Operação destrutiva solicitada:")
        assert confirm_raw["text"].startswith(MSG_AUTH_CONFIRM + "\n\n<i>Assunto 2: aguardo sua resposta até ")
        assert result["text"].endswith("Restaurantes\n\n<i>Assunto 2 resolvido.</i>")
    assert (await store.get_transaction(1))["status"] == "void"


async def test_the_entry_gets_the_send_time_of_the_message(settings, store, llm, telegram, db, ana):
    llm.queue(use(("record_transaction", {k: v for k, v in LUNCH.items() if k != "date"})), say("✅ Gasto registrado com sucesso (#1)."))
    async with running(settings, store, llm, telegram):
        message = telegram.message(10, text="paguei 45 no almoço")
        telegram.push(message=message)
        await telegram.until(lambda: telegram.sent())
    assert telegram.sent()[0]["text"] == "✅ Gasto registrado com sucesso (#1)."
    # Nothing was said about when: both timestamps are Telegram's send time of the message.
    stamps = await db.fetchrow("SELECT occurred_at, input_at FROM transactions")
    happened, reported = (int(wall_clock(stamps[c], store.tz).timestamp()) for c in ("occurred_at", "input_at"))
    assert (happened, reported) == (message["date"], message["date"])


async def test_groups_bots_and_strangers_buttons_get_no_answer(settings, store, llm, telegram, db, ana):
    async with running(settings, store, llm, telegram):
        # Ana is logged in, but a group is not where nheww listens, whoever writes there.
        telegram.push(message=telegram.message(10, text="gastei 10 no mercado", chat=GROUP))
        telegram.push(message=telegram.message(11, sender=STRANGER, text=KEY, chat=GROUP))
        telegram.push(message=telegram.message(12, new_chat_title="Casa nova", chat=GROUP))
        telegram.push(message=telegram.message(13, sender=BOT, text="oi"))
        telegram.push(callback_query={
            "id": "cb-9", "from": STRANGER, "chat_instance": "ci", "data": "q:1:0",
            "message": telegram.message(900, sender=BOT, chat=private(STRANGER), text="?"),
        })
        # A sentinel that IS answered proves the updates above were processed and ignored.
        telegram.push(message=telegram.message(14, text="/ajuda"))
        await telegram.until(lambda: telegram.sent())
        assert len(telegram.sent()) == 1 and "Sou o <b>nheww</b>. Registro" in telegram.sent()[0]["text"]
    assert llm.requests == [] and telegram.sent("deleteMessage") == []
    assert await db.fetchval("SELECT count(*) FROM inbox") == 0
    # The stranger who tapped a button is known, but was not let in by it.
    assert [u.name for u in await store.active_users()] == ["Ana"]


async def test_receipt_photo_is_downloaded_and_read(settings, store, llm, telegram, ana):
    telegram.files["big"] = b"\xff\xd8\xff-jpeg-bytes"
    photo = [
        {"file_id": "small", "file_unique_id": "u-small", "width": 90, "height": 60},
        {"file_id": "big", "file_unique_id": "u-big", "width": 1280, "height": 960},
    ]
    llm.queue(say("Comprovante lido."))
    async with running(settings, store, llm, telegram):
        telegram.push(message=telegram.message(10, photo=photo))
        await telegram.until(lambda: telegram.sent())
    assert llm.images == [b"\xff\xd8\xff-jpeg-bytes"]
    assert telegram.sent("getFile") == [{"file_id": "big"}]


async def test_album_is_handled_as_one_message(settings, store, llm, telegram, monkeypatch, ana):
    monkeypatch.setattr(nheww.telegram, "ALBUM_WAIT", 0.1)
    telegram.files |= {"a": b"first", "b": b"second"}
    llm.queue(say("Dois comprovantes lidos."))
    async with running(settings, store, llm, telegram):
        for message_id, file_id, extra in [(10, "a", {"caption": "dois pix"}), (11, "b", {})]:
            size = [{"file_id": file_id, "file_unique_id": f"u-{file_id}", "width": 800, "height": 600}]
            telegram.push(message=telegram.message(message_id, photo=size, media_group_id="album-1", **extra))
        await telegram.until(lambda: telegram.sent())
    assert llm.images == [b"first", b"second"] and len(llm.requests) == 1


async def test_a_stored_receipt_is_sent_back_as_a_photo(settings, store, llm, telegram, ana):
    telegram.files["big"] = b"\xff\xd8\xff-jpeg-bytes"
    size = [{"file_id": "big", "file_unique_id": "u-big", "width": 800, "height": 600}]
    llm.queue(
        use(("record_transaction", LUNCH | {"receipt": 1})), say("✅ Registrei o almoço, Ana."),
        use(("send_receipt", {"transaction_id": 1})), say("Aqui está o comprovante."),
    )
    async with running(settings, store, llm, telegram):
        telegram.push(message=telegram.message(10, photo=size))
        await telegram.until(lambda: telegram.sent())
        telegram.push(message=telegram.message(11, text="manda o comprovante do almoço"))
        await telegram.until(lambda: telegram.sent("sendPhoto"))
    # Settled at once: the caption says nothing about the subject.
    [photo] = telegram.raw("sendPhoto")
    assert (photo["photo"], photo["caption"]) == ("big", "Comprovante do lançamento #1: Almoço")
    assert photo["parse_mode"] == "HTML"


async def test_formatting_telegram_rejects_falls_back_to_plain_text(settings, store, llm, telegram, ana):
    telegram.reject_html_with = "<b>"
    llm.queue(say("Total: <b>R$ 10,00</b> &amp; pronto"))
    async with running(settings, store, llm, telegram):
        telegram.push(message=telegram.message(10, text="total?"))
        await telegram.until(lambda: len(telegram.sent()) == 2)
    rejected, plain = telegram.sent()
    assert rejected["parse_mode"] == "HTML"
    assert plain["text"] == "Total: R$ 10,00 & pronto" and "parse_mode" not in plain
    assert telegram.raw()[1]["text"] == "Total: R$ 10,00 & pronto"


async def test_two_people_talk_at_the_same_time_each_in_their_own_chat(settings, store, llm, telegram, ana, bruno):
    llm.queue_for("Ana", say("Resposta para Ana."))
    llm.queue_for("Bruno", say("Resposta para Bruno."))
    async with running(settings, store, llm, telegram):
        telegram.push(message=telegram.message(10, text="quanto gastamos?"))
        telegram.push(message=telegram.message(20, sender=BRUNO, text="quanto recebemos?"))
        await telegram.until(lambda: len(telegram.sent()) == 2)
    answers = sorted((m["chat_id"], m["text"], m["reply_parameters"]["message_id"]) for m in telegram.sent())
    assert answers == [("111", "Resposta para Ana.", 10), ("222", "Resposta para Bruno.", 20)]
    # Each got their answer in their own chat, settled at once: nothing about the subject.
    assert telegram.notices() == []
