"""The real aiogram bot, long-polling a fake Telegram over HTTP, with a scripted model."""

from __future__ import annotations

import asyncio
import contextlib

import pytest

import nheww.telegram
from nheww.config import Settings
from nheww.engine import Engine
from nheww.telegram import TelegramAdapter, TelegramTransport, make_bot
from tests.fake_telegram import ANA, BRUNO, GROUP, STRANGER, FakeTelegram
from tests.helpers import say, use

LUNCH = {
    "kind": "expense", "amount": 45, "date": "2026-12-01", "description": "Almoço",
    "category": "Restaurantes",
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
    adapter = TelegramAdapter(settings, bot, engine, store)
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


async def test_startup_learns_the_household_and_asks_only_for_what_it_handles(settings, store, llm, telegram):
    async with running(settings, store, llm, telegram):
        pass
    assert [(m.name, m.username) for m in await store.list_members()] == [("Ana", "ana_s"), ("Bruno", None)]
    assert telegram.sent("getUpdates")[0]["allowed_updates"] == ["message", "callback_query"]


async def test_expense_question_and_button_tap_over_the_wire(settings, store, llm, telegram):
    llm.queue(
        use(("record_transaction", LUNCH)),
        use(("ask_question", {"question": "Qual foi a forma de pagamento?", "options": ["Pix", "Crédito"], "to": "Bruno", "transaction_id": 1})),
        say("✅ Anotei: **R$ 45,00** em Restaurantes (#1)"),
    )
    async with running(settings, store, llm, telegram):
        telegram.push(message=telegram.message(10, text="@nheww_bot paguei 45 no almoço"))
        await telegram.until(lambda: len(telegram.sent()) == 2)

        answer, question = telegram.sent()
        assert answer["text"] == "✅ Anotei: <b>R$ 45,00</b> em Restaurantes (#1)"
        assert answer["parse_mode"] == "HTML" and answer["chat_id"] == str(GROUP["id"])
        reply_to = answer["reply_parameters"]
        assert (reply_to["message_id"], reply_to["allow_sending_without_reply"]) == (10, True)
        assert answer["link_preview_options"] == {"is_disabled": True}
        # Bruno has no @username, so he is notified through a mention link.
        assert question["text"] == '<a href="tg://user?id=222">Bruno</a> Qual foi a forma de pagamento?'
        assert question["reply_markup"] == {
            "inline_keyboard": [[{"text": "Pix", "callback_data": "q:1:0"}, {"text": "Crédito", "callback_data": "q:1:1"}]]
        }
        assert telegram.sent("sendChatAction")[0]["action"] == "typing"

        # Bruno taps "Crédito" on the question nheww sent (the fake numbered it 901).
        llm.queue(use(("update_transaction", {"transaction_id": 1, "method": "credit_card"})), say("Lançamento #1 atualizado."))
        asked = {"message_id": 901, "date": 1, "chat": GROUP, "from": {"id": 999, "is_bot": True, "first_name": "nheww"}, "text": "Qual foi a forma de pagamento?"}
        telegram.push(callback_query={"id": "cb-1", "from": BRUNO, "chat_instance": "ci", "data": "q:1:1", "message": asked})
        await telegram.until(lambda: len(telegram.sent()) == 3)

        assert telegram.sent("answerCallbackQuery") == [{"callback_query_id": "cb-1"}]
        [edit] = telegram.sent("editMessageText")
        assert (edit["message_id"], edit["text"]) == ("901", "Qual foi a forma de pagamento?\n\n✅ <b>Crédito</b> — Bruno")
        assert telegram.sent()[-1]["text"] == "Lançamento #1 atualizado."
    assert (await store.get_transaction(1))["method"] == "credit_card"


async def test_nobody_has_to_tag_nheww_and_the_entry_gets_the_send_time(settings, store, llm, telegram, db):
    llm.queue(use(("record_transaction", {k: v for k, v in LUNCH.items() if k != "date"})), say("Anotei (#1)."))
    async with running(settings, store, llm, telegram):
        message = telegram.message(10, text="paguei 45 no almoço")
        telegram.push(message=message)
        await telegram.until(lambda: telegram.sent())
    assert telegram.sent()[0]["text"] == "Anotei (#1)."
    # Nothing was said about when: both timestamps are Telegram's send time of the message.
    stamps = await db.fetchrow(
        "SELECT extract(epoch FROM occurred_at)::bigint AS happened, extract(epoch FROM input_at)::bigint AS reported"
        " FROM transactions"
    )
    assert (stamps["happened"], stamps["reported"]) == (message["date"], message["date"])


async def test_strangers_other_chats_and_empty_updates_get_no_answer(settings, store, llm, telegram):
    async with running(settings, store, llm, telegram):
        telegram.push(message=telegram.message(10, sender=STRANGER, text="@nheww_bot quanto eles gastam?"))
        telegram.push(message=telegram.message(11, sender=STRANGER, text="/id", chat={"id": 333, "type": "private", "first_name": "Zé"}))
        telegram.push(message=telegram.message(12, new_chat_title="Casa nova"))  # Ana renamed the group
        telegram.push(message=telegram.message(13, text="@nheww_bot oi", chat={"id": -2002, "type": "supergroup", "title": "Outro grupo"}))
        telegram.push(callback_query={
            "id": "cb-9", "from": STRANGER, "chat_instance": "ci", "data": "q:1:0",
            "message": telegram.message(900, sender={"id": 999, "is_bot": True, "first_name": "nheww"}, text="?"),
        })
        # A sentinel that IS answered proves the five updates above were processed and ignored.
        telegram.push(message=telegram.message(14, text="/ajuda"))
        await telegram.until(lambda: telegram.sent())
    assert [m["reply_parameters"]["message_id"] for m in telegram.sent()] == [14]
    assert "Não é necessário marcar o nheww" in telegram.sent()[0]["text"]
    assert llm.requests == []


async def test_ids_can_still_be_asked_for_when_the_allow_list_has_to_change(settings, store, llm, telegram):
    """Someone new joined the group, or Telegram gave the group a new id: /id still answers."""
    renumbered = {"id": -1002003, "type": "supergroup", "title": "Casa"}
    async with running(settings, store, llm, telegram):
        telegram.push(message=telegram.message(10, sender=STRANGER, text="/id"))
        telegram.push(message=telegram.message(11, text="/id", chat=renumbered))
        # Asking for the numbers opens nothing: neither of them is listened to yet.
        telegram.push(message=telegram.message(12, sender=STRANGER, text="gastei 10"))
        telegram.push(message=telegram.message(13, text="gastei 10", chat=renumbered))
        telegram.push(message=telegram.message(14, text="/ajuda"))
        await telegram.until(lambda: len(telegram.sent()) == 3)
    replies = {m["reply_parameters"]["message_id"]: (m["chat_id"], m["text"]) for m in telegram.sent()}
    assert sorted(replies) == [10, 11, 14]
    assert replies[10] == ("-1001", "chat_id: <code>-1001</code>\nseu user_id: <code>333</code>")
    assert replies[11] == ("-1002003", "chat_id: <code>-1002003</code>\nseu user_id: <code>111</code>")
    assert llm.requests == []


async def test_in_mention_mode_untagged_messages_get_no_answer(settings, store, llm, telegram):
    settings.trigger = "mention"
    async with running(settings, store, llm, telegram):
        telegram.push(message=telegram.message(12, text="amor, compra pão?"))
        telegram.push(message=telegram.message(14, text="/ajuda"))
        await telegram.until(lambda: telegram.sent())
    assert [m["reply_parameters"]["message_id"] for m in telegram.sent()] == [14]
    assert "Marque o nheww com @" in telegram.sent()[0]["text"]
    assert llm.requests == []


async def test_receipt_photo_is_downloaded_and_read(settings, store, llm, telegram):
    telegram.files["big"] = b"\xff\xd8\xff-jpeg-bytes"
    photo = [
        {"file_id": "small", "file_unique_id": "u-small", "width": 90, "height": 60},
        {"file_id": "big", "file_unique_id": "u-big", "width": 1280, "height": 960},
    ]
    llm.queue(say("Li o comprovante."))
    async with running(settings, store, llm, telegram):
        telegram.push(message=telegram.message(10, photo=photo, caption="@nheww"))
        await telegram.until(lambda: telegram.sent())
    assert llm.images == [b"\xff\xd8\xff-jpeg-bytes"]
    assert telegram.sent("getFile") == [{"file_id": "big"}]


async def test_album_is_handled_as_one_message(settings, store, llm, telegram, monkeypatch):
    monkeypatch.setattr(nheww.telegram, "ALBUM_WAIT", 0.1)
    telegram.files |= {"a": b"first", "b": b"second"}
    llm.queue(say("Dois comprovantes lidos."))
    async with running(settings, store, llm, telegram):
        for message_id, file_id, extra in [(10, "a", {"caption": "@nheww dois pix"}), (11, "b", {})]:
            size = [{"file_id": file_id, "file_unique_id": f"u-{file_id}", "width": 800, "height": 600}]
            telegram.push(message=telegram.message(message_id, photo=size, media_group_id="album-1", **extra))
        await telegram.until(lambda: telegram.sent())
    assert llm.images == [b"first", b"second"] and len(llm.requests) == 1


async def test_chart_is_uploaded_as_a_photo(settings, store, llm, telegram):
    llm.queue(
        use(("send_chart", {"kind": "bar", "title": "Gastos por categoria", "labels": ["Mercado"], "series": [{"name": "Gastos", "values": [900]}]})),
        say("Segue o gráfico."),
    )
    async with running(settings, store, llm, telegram):
        telegram.push(message=telegram.message(10, text="@nheww gráfico do mês"))
        await telegram.until(lambda: telegram.sent("sendPhoto"))
    [photo] = telegram.sent("sendPhoto")
    assert photo["photo"].startswith(b"\x89PNG") and photo["caption"] == "Gastos por categoria"


async def test_formatting_telegram_rejects_falls_back_to_plain_text(settings, store, llm, telegram):
    telegram.reject_html_with = "<b>"
    llm.queue(say("Total: <b>R$ 10,00</b> &amp; pronto"))
    async with running(settings, store, llm, telegram):
        telegram.push(message=telegram.message(10, text="@nheww total?"))
        await telegram.until(lambda: len(telegram.sent()) == 2)
    rejected, plain = telegram.sent()
    assert rejected["parse_mode"] == "HTML"
    assert plain["text"] == "Total: R$ 10,00 & pronto" and "parse_mode" not in plain


async def test_setup_mode_only_reveals_ids(settings, store, llm, telegram):
    settings.allowed_user_ids_raw = ""
    assert settings.setup_mode
    async with running(settings, store, llm, telegram):
        telegram.push(message=telegram.message(10, text="@nheww_bot gastei 10"))
        telegram.push(message=telegram.message(11, sender=ANA, text="/id@nheww_bot"))
        await telegram.until(lambda: telegram.sent())
    [reply] = telegram.sent()
    assert reply["text"] == "chat_id: <code>-1001</code>\nseu user_id: <code>111</code>"
    assert telegram.sent("getChatMember") == [] and llm.requests == []
