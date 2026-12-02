"""End-to-end flows through the engine, with a scripted model and a recording chat."""

from __future__ import annotations

from datetime import datetime
from zoneinfo import ZoneInfo

from nheww.engine import MSG_EMPTY, MSG_ERROR, MSG_LIMIT
from nheww.models import Attachment, Inbound
from tests.helpers import ANA, BRUNO, CHAT, say, use

LUNCH = {
    "kind": "expense", "amount": 45, "date": "2026-12-01", "description": "Almoço no Sabor Mineiro",
    "category": "Restaurantes", "category_description": "comer fora", "method": "unknown",
    "counterparty": "Sabor Mineiro",
}
# When the messages below were sent: Wednesday afternoon, at home.
SENT = datetime(2026, 12, 2, 15, 30, tzinfo=ZoneInfo("America/Sao_Paulo"))


def text(message_id: int, body: str, sender=ANA, **extra) -> Inbound:
    extra.setdefault("sent_at", SENT)
    return Inbound(chat_id=CHAT, sender=sender, message_id=message_id, text=body, **extra)


async def test_text_expense_is_recorded_and_confirmed(engine, llm, transport, store, db):
    llm.queue(use(("record_transaction", LUNCH | {"method": "pix"})), say("✅ Anotei o almoço: **R$ 45,00** no Pix (#1)"))

    await engine.handle(text(10, "paguei 45 no almoço no Sabor Mineiro, pix"))

    [tx] = await store.find_transactions()
    assert (tx["amount"], tx["method"], tx["member"], tx["category"]) == ("45.00", "pix", "Ana", "Restaurantes")
    # The reply answers the triggering message, with Markdown made Telegram-safe.
    assert transport.sent == [
        {"id": 5000, "chat": CHAT, "text": "✅ Anotei o almoço: <b>R$ 45,00</b> no Pix (#1)", "reply_to": 10, "buttons": None}
    ]
    # The model saw the message, who sent it, and the tool result before answering.
    assert "paguei 45 no almoço no Sabor Mineiro, pix" in llm.last_context
    assert "- Ana (mention: @ana_s)" in llm.last_context
    assert llm.tool_results()[0]["transaction"]["id"] == tx["id"]
    # Thinking-mode reasoning is sent back with the assistant turn, as DeepSeek requires.
    assert llm.requests[-1][2]["reasoning_content"] == "pensando..."
    # Everything is on record: the run, and the tool call with its arguments.
    assert await db.fetchval("SELECT count(*) FROM runs WHERE error IS NULL") == 1
    audit = await db.fetchrow("SELECT tool, ok, args FROM audit_log")
    assert (audit["tool"], audit["ok"], audit["args"]["amount"]) == ("record_transaction", True, 45)


async def test_a_saved_entry_the_reply_does_not_mention_is_reported_anyway(engine, llm, transport, store):
    salary = {"kind": "income", "amount": 3200, "description": "Salário", "category": "Salário"}
    llm.queue(use(("record_transaction", salary)), say("Aguardo o valor do mercado."))
    await engine.handle(text(10, "recebi 3200 de salário"))
    assert transport.texts == ["Aguardo o valor do mercado.\n\n✅ Lançamento #1 registrado: Salário (R$ 3.200,00)"]

    # A reply that names the entry is left exactly as the model wrote it.
    llm.queue(use(("update_transaction", {"transaction_id": 1, "amount": 3300})), say("Lançamento #1 atualizado."))
    await engine.handle(text(11, "foi 3300"))
    assert transport.texts[-1] == "Lançamento #1 atualizado."
    assert (await store.get_transaction(1))["amount"] == "3300.00"


async def test_question_with_buttons_then_tap_completes_the_transaction(engine, llm, transport, store):
    llm.queue(
        use(("record_transaction", LUNCH)),
        use(("ask_question", {"question": "Qual foi a forma de pagamento?", "options": ["Pix", "Crédito"], "to": "Ana", "transaction_id": 1})),
        say("Anotei o almoço de R$ 45,00 (#1)."),
    )
    await engine.handle(text(10, "paguei 45 no almoço"))

    answer, question = transport.sent
    assert answer["text"] == "Anotei o almoço de R$ 45,00 (#1)."
    # The question comes last, mentions who should answer, and carries the buttons.
    assert question["text"] == "@ana_s Qual foi a forma de pagamento?"
    assert question["buttons"] == [("Pix", "q:1:0"), ("Crédito", "q:1:1")]
    assert len(await store.open_questions()) == 1

    # Bruno taps "Crédito": the answer is recorded and a new run finishes the job.
    llm.queue(use(("update_transaction", {"transaction_id": 1, "method": "credit_card"})), say("Fechou, crédito."))
    await engine.handle(Inbound(chat_id=CHAT, sender=BRUNO, button=(1, 1)))

    assert (await store.get_transaction(1))["method"] == "credit_card"
    assert await store.open_questions() == []
    assert transport.edits == [(question["id"], "Qual foi a forma de pagamento?\n\n✅ <b>Crédito</b> — Bruno")]
    # The second run was rebuilt from the database: transaction, question and the tap are there.
    context = llm.last_context
    assert '#1 · expense · 45.00 BRL · 2026-12-01 15:30 · "Almoço no Sabor Mineiro" · method: unknown' in context
    assert "[nheww asked; about entry #1; options: Pix | Crédito] Qual foi a forma de pagamento?" in context
    assert "[Bruno tapped the button] Crédito" in context
    assert context.index("Qual foi a forma de pagamento?") < context.index("[Bruno tapped the button]")

    # A second tap on the same (now stale) button does nothing.
    await engine.handle(Inbound(chat_id=CHAT, sender=ANA, button=(1, 0)))
    assert len(llm.requests) == 5 and (await store.get_transaction(1))["method"] == "credit_card"


async def test_replying_to_a_question_in_text_continues_the_thread(engine, llm, transport, store, db):
    llm.queue(
        use(("record_transaction", LUNCH), ("ask_question", {"question": "Pix ou cartão?", "options": ["Pix", "Cartão"]})),
        say("Anotado (#1)."),
    )
    await engine.handle(text(10, "paguei 45 no almoço"))
    question = transport.sent[-1]

    llm.queue(use(("update_transaction", {"transaction_id": 1, "method": "cash"})), say("Beleza, dinheiro."))
    await engine.handle(text(11, "foi em dinheiro", reply_to_message_id=question["id"]))

    assert (await store.get_transaction(1))["method"] == "cash"
    assert await db.fetchval("SELECT count(*) FROM threads") == 1
    answered = await db.fetchrow("SELECT status, answer FROM questions")
    assert (answered["status"], answered["answer"]) == ("answered", "foi em dinheiro")
    assert transport.cleared == [question["id"]]  # its buttons are gone
    assert "↑ NEW MESSAGE" in llm.last_context.split("foi em dinheiro")[1]


async def test_an_answer_typed_without_replying_continues_the_conversation(engine, llm, transport, store, db):
    llm.queue(
        use(("record_transaction", LUNCH), ("ask_question", {"question": "Pix ou cartão?", "options": ["Pix", "Cartão"], "transaction_id": 1})),
        say("Anotado (#1)."),
    )
    await engine.handle(text(10, "paguei 45 no almoço"))
    question = transport.sent[-1]

    # Bruno just types the answer: no reply, no button, no @nheww.
    llm.queue(use(("update_transaction", {"transaction_id": 1, "method": "pix"})), say("Fechou, Pix."))
    await engine.handle(text(11, "pix", sender=BRUNO))

    assert (await store.get_transaction(1))["method"] == "pix"
    assert await db.fetchval("SELECT count(*) FROM threads") == 1
    assert await store.open_questions() == [] and transport.cleared == [question["id"]]
    context = llm.last_context
    assert "[nheww asked; about entry #1; options: Pix | Cartão] Pix ou cartão?" in context
    assert context.rstrip().endswith("[Bruno] pix\n  ↑ NEW MESSAGE: this is the one you are answering now.")
    assert transport.sent[-1]["reply_to"] == 11


async def test_a_message_long_after_the_last_one_starts_a_new_conversation(engine, llm, transport, store, db, settings):
    llm.queue(use(("record_transaction", LUNCH)), say("Anotei (#1)."))
    await engine.handle(text(10, "paguei 45 no almoço"))

    # Eleven minutes later the lunch is no longer what is being talked about.
    await db.execute("UPDATE messages SET created_at = created_at - interval '11 minutes'")
    llm.queue(say("Oi!"))
    await engine.handle(text(11, "oi"))
    assert await db.fetchval("SELECT count(*) FROM threads") == 2
    assert "Almoço no Sabor Mineiro" not in llm.last_context and "(none)" in llm.last_context

    # A reply reaches the old conversation however old it is.
    llm.queue(say("Foi R$ 45,00."))
    await engine.handle(text(12, "quanto foi mesmo?", reply_to_message_id=transport.sent[0]["id"]))
    assert "Almoço no Sabor Mineiro" in llm.last_context

    # With follow-ups switched off, only a reply continues a conversation.
    settings.follow_up_minutes = 0
    llm.queue(say("Oi de novo!"))
    await engine.handle(text(13, "oi de novo"))
    assert await db.fetchval("SELECT count(*) FROM threads") == 3


async def test_entries_carry_when_they_happened_and_when_they_were_reported(engine, llm, transport, db):
    lunch = {k: v for k, v in LUNCH.items() if k != "date"}
    llm.queue(
        use(
            ("record_transaction", lunch),  # nothing said about when
            ("record_transaction", lunch | {"amount": 30, "date": "2026-11-30", "time": "21:10"}),
        ),
        say("Anotei os dois."),
    )
    await engine.handle(text(10, "paguei 45 no almoço; e 30 na pizza de segunda, 21h10"))

    # The model was told the moment of the message, and both entries carry it as their input time.
    assert "# Now\nWednesday, 2026-12-02, 15:30 local time." in llm.last_context
    rows = await db.fetch("SELECT occurred_on::text AS day, occurred_at, input_at FROM transactions ORDER BY id")
    assert [(r["day"], r["occurred_at"], r["input_at"]) for r in rows] == [
        ("2026-12-02", SENT, SENT),  # in doubt: one timestamp for both
        ("2026-11-30", SENT.replace(month=11, day=30, hour=21, minute=10), SENT),
    ]
    first, second = (r["transaction"] for r in llm.tool_results())
    assert (first["date"], first["time"], second["date"], second["time"]) == ("2026-12-02", "15:30", "2026-11-30", "21:10")


async def test_a_redelivered_message_is_processed_once(engine, llm, transport, store):
    llm.queue(use(("record_transaction", LUNCH)), say("Anotei."))
    await engine.handle(text(10, "paguei 45 no almoço"))
    await engine.handle(text(10, "paguei 45 no almoço"))
    assert len(await store.find_transactions()) == 1
    assert len(transport.sent) == 1


async def test_receipt_photo_is_read_stored_and_recognised_if_sent_again(engine, llm, transport, store, db):
    transport.files["f1"] = b"\xff\xd8jpeg-bytes"
    photo = Attachment("image", "f1", "unique-1")
    llm.queue(
        use(("record_transaction", {
            "kind": "expense", "amount": "89,90", "date": "2026-12-01", "description": "Padaria Pão Quente",
            "category": "Padaria", "method": "pix", "receipt": 1,
        })),
        say("✅ Padaria — R$ 89,90 (#1)"),
    )
    await engine.handle(text(10, "", attachments=[photo]))

    assert llm.images == [b"\xff\xd8jpeg-bytes"]
    assert "attachment #1 (photo: receipt reading):" in llm.last_context
    assert "PAID TO: Padaria Pão Quente" in llm.last_context
    tx = await store.get_transaction(1)
    assert (tx["amount"], tx["receipt"]) == ("89.90", 1)
    assert await db.fetchval("SELECT extracted FROM attachments") == llm.reading

    # Bruno sends the very same file: the model is warned, and the duplicate check holds.
    llm.queue(
        use(("record_transaction", {
            "kind": "expense", "amount": 89.9, "date": "2026-12-01", "description": "Padaria",
            "category": "Padaria", "method": "pix",
        })),
        say("Esse já está anotado (#1) 😉"),
    )
    await engine.handle(text(11, "", sender=BRUNO, attachments=[photo]))
    assert "Attachment #2 is a file that was already sent before. Entries already made from it: #1." in llm.last_context
    refused = llm.tool_results()[0]
    assert refused["status"] == "possible_duplicate" and refused["candidates"][0]["id"] == 1
    assert len(await store.find_transactions()) == 1

    # And the stored receipt can be sent back on request.
    llm.queue(use(("send_receipt", {"transaction_id": 1})), say("Tá aqui."))
    await engine.handle(text(12, "cadê o comprovante da padaria?"))
    assert transport.sent[-1] == {
        "id": transport.sent[-1]["id"], "chat": CHAT, "text": "Comprovante do lançamento #1: Padaria Pão Quente",
        "file": "f1", "kind": "image",
    }


async def test_voice_note_is_transcribed(engine, llm, transport, store):
    transport.files["v1"] = b"OggS-voice"
    llm.queue(
        use(("record_transaction", {
            "kind": "expense", "amount": 30, "date": "2026-12-01", "description": "Uber",
            "category": "Transporte", "method": "credit_card",
        })),
        say("Anotei o Uber."),
    )
    await engine.handle(text(10, "", attachments=[Attachment("voice", "v1", "u-v1", duration=7)]))
    assert llm.audio == [b"OggS-voice"]
    assert "(audio: transcription):" in llm.last_context and "gastei trinta reais de uber hoje" in llm.last_context
    assert len(await store.find_transactions(text="uber")) == 1


async def test_a_reply_brings_along_only_a_message_nheww_has_not_read(engine, llm, transport, db):
    transport.files["v1"] = b"OggS-voice"
    voice = Attachment("voice", "v1", "u-v1", duration=7)

    # Bruno's voice note (message 9) never reached nheww; Ana replies to it.
    llm.queue(say("Anotei o Uber."))
    await engine.handle(text(11, "anota esse", reply_to_message_id=9, quoted_attachments=[voice]))
    assert llm.audio == [b"OggS-voice"] and "(audio: transcription):" in llm.last_context

    # A reply to a message nheww already has continues that conversation; nothing is read twice.
    llm.queue(say("Crédito, anotado."))
    await engine.handle(text(12, "foi no crédito", sender=BRUNO, reply_to_message_id=11, quoted_attachments=[voice]))
    assert len(llm.audio) == 1
    assert await db.fetchval("SELECT count(*) FROM attachments") == 1
    assert await db.fetchval("SELECT count(*) FROM threads") == 1


async def test_unreadable_attachment_is_explained_and_can_be_resent(engine, llm, transport, db):
    transport.files["v1"] = b"OggS"
    long_voice = text(10, "", attachments=[Attachment("voice", "v1", "u-v1", duration=300)])
    await engine.handle(long_voice)
    assert "excede o limite de 2 minutos" in transport.texts[0]
    assert llm.requests == [] and llm.audio == []
    # Nothing was stored, so sending it again is not treated as a redelivery.
    assert await db.fetchval("SELECT count(*) FROM messages") == 0


async def test_model_failure_reports_what_was_already_saved(engine, llm, transport, store, db):
    llm.queue(use(("record_transaction", LUNCH)), RuntimeError("deepseek is down"))
    await engine.handle(text(10, "paguei 45 no almoço"))

    [message] = transport.texts
    assert message.startswith(MSG_ERROR)
    assert "Lançamento #1 registrado: Almoço no Sabor Mineiro (R$ 45,00)" in message
    assert len(await store.find_transactions()) == 1
    assert "deepseek is down" in await db.fetchval("SELECT error FROM runs")


async def test_invalid_tool_arguments_come_back_to_the_model_as_errors(engine, llm, transport, store):
    llm.queue(
        use(("record_transaction", LUNCH | {"amount": -5, "method": "bitcoin", "member": "Carlos"})),
        say("Opa, qual foi o valor?"),
    )
    await engine.handle(text(10, "paguei o almoço"))
    error = llm.tool_results()[0]
    assert error["ok"] is False and "amount" in error["error"] and "method" in error["error"]
    assert await store.find_transactions() == []
    assert transport.texts == ["Opa, qual foi o valor?"]


async def test_report_with_query_and_chart(engine, llm, transport, store):
    llm.queue(use(("record_transaction", LUNCH | {"method": "pix"})), say("ok"))
    await engine.handle(text(10, "paguei 45 no almoço"))

    llm.queue(
        use(("query_ledger", {"sql": "SELECT category, sum(amount) AS total FROM ledger WHERE kind = 'expense' GROUP BY 1"})),
        use(("send_chart", {
            "kind": "bar", "title": "Gastos por categoria", "labels": ["Restaurantes"],
            "series": [{"name": "Gastos", "values": [45]}], "show_share": True,
        })),
        say("Vocês gastaram <b>R$ 45,00</b> este mês, tudo em Restaurantes."),
    )
    await engine.handle(text(11, "quanto gastamos este mês?", sender=BRUNO))

    assert llm.tool_results()[0] == {"ok": True, "columns": ["category", "total"], "rows": [["Restaurantes", "45.00"]], "truncated": False}
    reply, chart = transport.sent[-2:]
    assert reply["text"].startswith("Vocês gastaram <b>R$ 45,00</b>")
    assert chart["photo"].startswith(b"\x89PNG") and chart["text"] == "Gastos por categoria"


async def test_a_run_that_produces_nothing_says_so(engine, llm, transport):
    llm.queue(say("   "))
    await engine.handle(text(10, "oi"))
    assert transport.texts == [MSG_EMPTY]


async def test_step_limit_stops_a_looping_model(engine, llm, transport, settings):
    settings.max_steps = 3
    llm.queue(*[use(("find_transactions", {})) for _ in range(3)])
    await engine.handle(text(10, "oi"))
    assert transport.texts == [MSG_EMPTY] and len(llm.requests) == 3


async def test_daily_limit_stops_runs(engine, llm, transport, settings):
    settings.daily_run_limit = 1
    llm.queue(say("oi!"))
    await engine.handle(text(10, "oi"))
    await engine.handle(text(11, "oi de novo"))
    assert transport.texts == ["oi!", MSG_LIMIT] and len(llm.requests) == 1


async def test_scheduled_task_runs_without_a_sender(engine, llm, transport):
    llm.queue(say("Resumo da semana: nada lançado."))
    await engine.run_task(CHAT, "Scheduled task: send the summary of last week.")
    assert transport.sent[0]["text"] == "Resumo da semana: nada lançado."
    assert transport.sent[0]["reply_to"] is None
    assert "[system scheduled task] Scheduled task: send the summary" in llm.last_context


async def test_memory_notes_reach_later_runs(engine, llm, transport):
    llm.queue(use(("remember", {"text": "Mercado é sempre no crédito do Bruno"})), say("Guardei."))
    await engine.handle(text(10, "lembra que mercado é sempre no crédito do Bruno"))
    llm.queue(say("ok"))
    await engine.handle(text(11, "oi"))
    assert "- [note 1] Mercado é sempre no crédito do Bruno" in llm.last_context
