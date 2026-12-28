"""End-to-end flows through the engine, with a scripted model and a conversa that records what
nheww writes in it. The queue and its hold are in test_queue.py."""

from __future__ import annotations

import json
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

import pytest

from nheww.engine import MSG_EMPTY, MSG_ERROR, MSG_LIMIT
from nheww.models import Attachment, Inbound
from nheww.prompts import EARLIER_HEADING
from tests.helpers import ANA, BRUNO, ago, card, say, use, wall_clock

LUNCH = {
    "kind": "expense", "amount": 45, "date": "2026-12-01", "description": "Almoço no Sabor Mineiro",
    "category": "Restaurantes", "category_description": "comer fora", "method": "unknown",
    "counterparty": "Sabor Mineiro",
}
ASK_METHOD = ("ask_question", {"question": "Pix ou cartão?", "options": ["Pix", "Cartão"], "transaction_id": 1})
# When the messages below were sent: Wednesday afternoon, at home.
SENT = datetime(2026, 12, 2, 15, 30, tzinfo=ZoneInfo("America/Sao_Paulo"))


def text(message_id: int, body: str, sender=ANA, **extra) -> Inbound:
    extra.setdefault("sent_at", SENT)
    return Inbound(sender.id, key=str(message_id), text=body, **extra)


def tap(question_id: int, option: int, sender=ANA) -> Inbound:
    return Inbound(sender.id, button=(question_id, option))


@pytest.fixture(autouse=True)
async def added(store):
    """The categorias this casa added to the ones it started with."""
    for name in ("Salário", "Padaria"):
        store.add_category(name)


async def lunch_with_a_question(engine, llm) -> None:
    """Ana reports a lunch; nheww records it (#1) and asks how it was paid: thread 1 now waits."""
    llm.queue(use(("record_transaction", LUNCH), ASK_METHOD), say("✅ Gasto registrado com sucesso (#1)."))
    await engine.handle(text(10, "paguei 45 no almoço"))


async def test_text_expense_is_recorded_confirmed_and_its_thread_cleared(engine, llm, conversa, store, db, ana):
    llm.queue(
        use(("record_transaction", LUNCH | {"method": "pix"})),
        say("✅ Gasto registrado com sucesso.\nAlmoço no Sabor Mineiro — **R$ 45,00**, Pix, Restaurantes (#1)"),
    )
    await engine.handle(text(10, "@nheww paguei 45 no almoço no Sabor Mineiro, pix"))

    [tx] = await store.find_transactions()
    assert (tx["amount"], tx["method"], tx["person"], tx["category"]) == ("45.00", "pix", "Ana", "Restaurantes")
    # The entry says who paid and who reported it.
    assert tuple(await db.fetchrow("SELECT user_id, created_by FROM transactions")) == (ana.id, ana.id)
    # The reply is to Ana and answers her message, with its Markdown made safe to show. Then
    # comes the entry, as hers.
    [reply] = conversa.sent
    assert (reply["person"], reply["answers"], reply["kind"]) == (ana.id, 10, "text")
    assert reply["text"] == "✅ Gasto registrado com sucesso.\nAlmoço no Sabor Mineiro — <b>R$ 45,00</b>, Pix, Restaurantes (#1)"
    assert conversa.done == [(ana.id, "registrado", tx["id"])]
    # Settled in that one message: it says nothing about its subject (the lines that do, when
    # nheww waits, have tests of their own in test_threads.py).
    assert conversa.notices == [] and [i["kind"] for i in conversa.items] == ["text", "entry"]
    # The model saw the message, who sent it, and the tool result before answering.
    assert "paguei 45 no almoço no Sabor Mineiro, pix" in llm.last_context
    assert "# People of the household (registered users)\n- Ana\n\nYou are talking to: Ana" in llm.last_context
    assert llm.tool_results()[0]["transaction"]["id"] == tx["id"]
    # Thinking-mode reasoning is sent back with the assistant turn, as DeepSeek requires.
    assert llm.requests[-1][2]["reasoning_content"] == "pensando..."
    # Everything is on record: the run, and the tool call with its arguments.
    assert await db.fetchval("SELECT count(*) FROM runs WHERE error IS NULL") == 1
    audit = await db.fetchrow("SELECT tool, ok, args, user_id FROM audit_log")
    assert (audit["tool"], audit["ok"], audit["args"]["amount"], audit["user_id"]) == ("record_transaction", True, 45, ana.id)
    # It went through the queue, was flagged as a new thread, and the
    # thread was cleared: nothing of it will be read again.
    queued = await db.fetchrow("SELECT status, route, routed_by FROM inbox")
    assert tuple(queued) == ("done", "new", "called") and llm.routed == []
    assert await db.fetchval("SELECT status FROM threads") == "cleared"


async def test_nheww_is_seen_working_from_when_a_message_is_taken_up_to_when_it_answers(engine, llm, conversa, ana, bruno):
    seen = []
    turns = [use(("record_transaction", LUNCH), ASK_METHOD), say("✅ Registrei o almoço no Sabor Mineiro, Ana: R$ 45,00, em Restaurantes (#1).")]

    async def model(_messages):
        seen.append(list(conversa.worked))
        return turns.pop(0)

    llm.respond = model
    await engine.handle(text(10, "paguei 45 no almoço no sabor mineiro"))
    # It began before the model was called, went on while the model and its tools were at it,
    # and ended before anything was written.
    assert seen == [[(ana.id, True, 0)]] * 2
    assert conversa.worked == [(ana.id, True, 0), (ana.id, False, 0)]

    # A tap is worked on like a message, and is shown the same way.
    turns += [use(("update_transaction", {"transaction_id": 1, "method": "pix"})), say("✅ Atualizei o lançamento #1: foi no Pix.")]
    written = len(conversa.items)
    await engine.handle(tap(1, 0))
    assert conversa.worked[2:] == [(ana.id, True, written), (ana.id, False, written)]

    # It ends when the work fails, too.
    turns.append(RuntimeError("model down"))

    async def broken(_messages):
        raise turns.pop()

    llm.respond = broken
    await engine.handle(text(11, "quanto gastamos?"))
    assert [on for _, on, _ in conversa.worked[4:]] == [True, False]


async def test_showing_that_nheww_works_never_breaks_a_run(engine, llm, conversa, monkeypatch, store, ana):
    async def refused(_person, _on):
        raise RuntimeError("nobody is listening")

    monkeypatch.setattr(conversa, "working", refused)
    llm.queue(use(("record_transaction", LUNCH)), say("✅ Registrei o almoço (#1)."))
    await engine.handle(text(10, "@nheww paguei 45 no almoço no sabor mineiro"))
    assert conversa.to(ANA) == ["✅ Registrei o almoço (#1)."] and len(await store.find_transactions()) == 1


async def test_a_saved_entry_the_reply_does_not_mention_is_shown_anyway(engine, llm, conversa, ana):
    # Nothing is written to the ledger without people being shown it: the engine shows the
    # entry under the reply, whatever the model wrote (test_cards.py has the rest).
    salary = {"kind": "income", "amount": 3200, "description": "Salário", "category": "Salário", "counterparty": "Empresa X"}
    llm.queue(use(("record_transaction", salary)), say("Aguardo o valor do mercado."))
    await engine.handle(text(10, "recebi 3200 de salário da Empresa X"))
    assert conversa.texts == ["Aguardo o valor do mercado."]
    assert [c["text"] for c in conversa.cards] == [card("Empresa X", "R$ 3.200,00", "Salário", "", 1, label="Recebido de", date="02/12/2026")]


async def test_a_settled_subject_is_background_for_a_while_and_its_entry_can_always_be_corrected(engine, llm, conversa, store, db, ana):
    llm.queue(use(("record_transaction", LUNCH | {"method": "pix"})), say("✅ Gasto registrado com sucesso (#1)."))
    await engine.handle(text(10, "@nheww paguei 45 no almoço"))

    llm.queue(use(("update_transaction", {"transaction_id": 1, "amount": 54})), say("✅ Lançamento #1 atualizado."))
    await engine.handle(text(11, "foi 54, não 45"))

    # A new thread. The subject settled a moment ago is shown to the model as background, apart
    # from the conversation it is answering, which holds the new message alone
    # (test_followups.py has the rules)...
    assert await db.fetchval("SELECT count(*) FROM threads") == 2
    context = llm.last_context
    background, conversation = context.split("# This conversation (oldest first)\n")
    assert EARLIER_HEADING in background and "[Ana]\n| @nheww paguei 45 no almoço\n[nheww]\n| ✅ Gasto registrado com sucesso (#1)." in background
    assert conversation == "[Ana]\n| foi 54, não 45\n  ↑ NEW MESSAGE: this is the one you are answering now.\n\nThe new message does not call you."
    assert "# Entries made in this conversation\n(none)" in context
    # ...and the tail of the ledger tells it which entry "foi 54" is about.
    assert (
        "# Latest entries of the ledger (most recent first, from any conversation)\n"
        '#1 · expense · 45.00 BRL · 2026-12-01 15:30 · "Almoço no Sabor Mineiro" · method: pix'
    ) in context
    assert (await store.get_transaction(1))["amount"] == "54.00"
    # A reply that names the entry is left exactly as the model wrote it.
    assert conversa.texts[-1] == "✅ Lançamento #1 atualizado."

    # Later the conversations are out of memory, and the ledger still says which entry it is.
    await db.execute("UPDATE threads SET closed_at = ?1", ago(minutes=11))
    await db.execute("UPDATE messages SET created_at = ?1", ago(hours=13))
    llm.queue(use(("update_transaction", {"transaction_id": 1, "method": "debit_card"})), say("✅ Lançamento #1 atualizado."))
    await engine.handle(text(12, "na verdade foi no débito", sent_at=ago()))
    context = llm.last_context
    assert EARLIER_HEADING not in context and "paguei 45 no almoço" not in context and "foi 54" not in context
    assert '#1 · expense · 54.00 BRL · 2026-12-01 15:30 · "Almoço no Sabor Mineiro" · method: pix' in context


async def test_question_with_buttons_then_tap_completes_the_transaction(engine, llm, conversa, store, db, ana, bruno):
    llm.queue(
        use(("record_transaction", LUNCH)),
        use(("ask_question", {"question": "Qual foi a forma de pagamento?", "options": ["Pix", "Crédito"], "transaction_id": 1})),
        say("✅ Gasto registrado com sucesso (#1)."),
    )
    await engine.handle(text(10, "paguei 45 no almoço"))

    answer, question = conversa.sent
    assert answer["text"] == "✅ Gasto registrado com sucesso (#1)."
    # The question comes after the answer and the entry, to Ana, with the options.
    assert (question["person"], question["text"]) == (ana.id, "Qual foi a forma de pagamento?")
    assert question["options"] == ["Pix", "Crédito"] and conversa.items[-1] is question
    assert len(await store.open_questions()) == 1
    # The thread stays open, waiting ten minutes for her.
    waiting = await db.fetchrow("SELECT status, waiting_until FROM threads")
    left = waiting["waiting_until"] - ago(seconds=0)
    assert waiting["status"] == "open" and timedelta(minutes=9) < left <= timedelta(minutes=10)

    # Bruno may answer as well as Ana. He taps "Crédito": the answer is recorded and a new run
    # finishes the job.
    llm.queue(use(("update_transaction", {"transaction_id": 1, "method": "credit_card"})), say("✅ Lançamento #1 atualizado."))
    await engine.handle(tap(1, 1, sender=BRUNO))

    assert (await store.get_transaction(1))["method"] == "credit_card"
    assert await store.open_questions() == []
    answered = await store.get_question(1)
    assert (answered["message_id"], answered["status"], answered["answer"]) == (question["id"], "answered", "Crédito")
    # The second run was rebuilt from the database: transaction, question and the tap are there.
    context = llm.last_context
    assert '#1 · expense · 45.00 BRL · 2026-12-01 15:30 · "Almoço no Sabor Mineiro" · method: unknown' in context
    assert '[nheww asked; about entry #1; options: "Pix" | "Crédito"]\n| Qual foi a forma de pagamento?' in context
    assert "[Bruno tapped the button]\n| Crédito" in context
    assert context.index("Qual foi a forma de pagamento?") < context.index("[Bruno tapped the button]")
    assert tuple(await db.fetchrow("SELECT route, routed_by FROM inbox ORDER BY id DESC LIMIT 1")) == ("continuation", "button")
    # Answered, so the thread is cleared; a second tap on the same (now stale) button does nothing.
    assert await db.fetchval("SELECT status FROM threads") == "cleared"
    await engine.handle(tap(1, 0))
    assert len(llm.requests) == 5 and (await store.get_transaction(1))["method"] == "credit_card"


async def test_a_typed_answer_is_routed_to_the_thread_that_waits_for_it(engine, llm, conversa, store, db, ana):
    await lunch_with_a_question(engine, llm)
    question = conversa.sent[-1]

    # Ana just types the answer. A thread is waiting, so the router asks the model where it goes.
    llm.route('{"kind": "answer", "thread": 1}')
    llm.queue(use(("update_transaction", {"transaction_id": 1, "method": "pix"})), say("✅ Lançamento #1 atualizado."))
    await engine.handle(text(11, "pix"))

    asked = llm.routed[-1]
    assert '[1] started with: "paguei 45 no almoço"; nheww is waiting for: "Pix ou cartão?" (options: "Pix" | "Cartão")' in asked
    assert asked.endswith('Ana: "pix"')
    assert tuple(await db.fetchrow("SELECT route, routed_by, thread_id FROM inbox WHERE id = 2")) == ("continuation", "model", 1)
    # The same thread went on, with everything that was said in it.
    assert (await store.get_transaction(1))["method"] == "pix"
    assert await db.fetchval("SELECT count(*) FROM threads") == 1
    assert await store.open_questions() == []
    answered = await store.get_question(1)
    assert (answered["message_id"], answered["status"], answered["answer"]) == (question["id"], "answered", "pix")
    context = llm.last_context
    assert '[nheww asked; about entry #1; options: "Pix" | "Cartão"]\n| Pix ou cartão?' in context
    assert "[Ana]\n| pix\n  ↑ NEW MESSAGE: this is the one you are answering now.\n" in context
    assert conversa.sent[-1]["answers"] == 11
    # What the first step read is kept with the message, and is no part of a run.
    assert await db.fetchval("SELECT prompt_tokens FROM runs ORDER BY id DESC LIMIT 1") == 100
    assert tuple(await db.fetchrow("SELECT prompt_tokens, completion_tokens FROM inbox WHERE id = 2")) == (50, 5)


async def test_another_subject_gets_its_own_thread_while_the_first_one_waits(engine, llm, conversa, store, db, ana):
    await lunch_with_a_question(engine, llm)

    uber = {"kind": "expense", "amount": 30, "description": "Uber", "category": "Transporte", "method": "credit_card", "counterparty": "Uber"}
    llm.route('{"kind": "request"}')
    llm.queue(use(("record_transaction", uber)), say("✅ Gasto registrado com sucesso (#2)."))
    await engine.handle(text(11, "gastei 30 de uber no crédito"))

    assert [tuple(r) for r in await db.fetch("SELECT id, status FROM threads ORDER BY id")] == [(1, "open"), (2, "cleared")]
    assert tuple(await db.fetchrow("SELECT route, routed_by FROM inbox WHERE id = 2")) == ("new", "model")
    # The lunch, whose question is still open, is no part of the Uber's conversation.
    this = llm.last_context.split("# This conversation")[1]
    assert "Pix ou cartão?" not in this and "paguei 45 no almoço" not in this
    assert len(await store.open_questions()) == 1

    # And the lunch can still be answered.
    llm.route('{"kind": "answer", "thread": 1}')
    llm.queue(use(("update_transaction", {"transaction_id": 1, "method": "pix"})), say("✅ Lançamento #1 atualizado."))
    await engine.handle(text(12, "o almoço foi no pix"))
    assert (await store.get_transaction(1))["method"] == "pix"
    assert "Uber" not in llm.last_context.split("# This conversation")[1]
    assert [r["status"] for r in await db.fetch("SELECT status FROM threads ORDER BY id")] == ["cleared", "cleared"]


async def test_replying_to_the_question_continues_its_thread_without_asking_the_model(engine, llm, conversa, store, db, ana):
    await lunch_with_a_question(engine, llm)
    question = conversa.sent[-1]

    llm.queue(use(("update_transaction", {"transaction_id": 1, "method": "cash"})), say("✅ Lançamento #1 atualizado."))
    await engine.handle(text(11, "foi em dinheiro", reply_to=question["id"]))

    assert len(llm.routed) == 1  # the first message
    assert tuple(await db.fetchrow("SELECT route, routed_by FROM inbox WHERE id = 2")) == ("continuation", "reply")
    assert (await store.get_transaction(1))["method"] == "cash"
    assert await db.fetchval("SELECT count(*) FROM threads") == 1
    assert await store.open_questions() == []  # its options are gone
    assert "↑ NEW MESSAGE" in llm.last_context.split("foi em dinheiro")[1]
    # The quoted question is already in the thread, so it is not repeated to the model.
    assert "in reply to this quoted message" not in llm.last_context


async def test_a_thread_nobody_came_back_to_is_forgotten(engine, llm, conversa, store, db, ana):
    await lunch_with_a_question(engine, llm)
    question = conversa.sent[-1]

    await engine.sweep()  # too early: nothing happens
    assert await db.fetchval("SELECT status FROM threads") == "open"

    await db.execute("UPDATE threads SET waiting_until = ?1", ago(seconds=1))
    await engine.sweep()
    assert await db.fetchval("SELECT status FROM threads") == "expired"
    gone = await store.get_question(1)
    assert (gone["message_id"], gone["status"]) == (question["id"], "expired")  # its options go away

    # The late answer is a new subject, and the forgotten one is only something said before.
    llm.queue(say("⚠️ Não foi possível identificar o lançamento."))
    await engine.handle(text(11, "pix"))
    assert await db.fetchval("SELECT count(*) FROM threads") == 2
    assert "Pix ou cartão?" not in llm.last_context.split("# This conversation")[1] and EARLIER_HEADING not in llm.last_context
    # The old button does nothing either.
    await engine.handle(tap(1, 0))
    assert len(llm.requests) == 3 and (await store.get_transaction(1))["method"] == "unknown"


async def test_an_answer_sent_in_time_counts_even_if_it_waited_in_the_queue(engine, llm, conversa, store, db, ana):
    await lunch_with_a_question(engine, llm)

    # The answer arrived a minute before the waiting time ended, then sat in the queue past it.
    await store.receive(text(11, "pix"))
    await db.execute("UPDATE inbox SET received_at = ?1 WHERE id = 2", ago(minutes=2))
    await db.execute("UPDATE threads SET waiting_until = ?1", ago(minutes=1))
    await engine.sweep()
    assert await db.fetchval("SELECT status FROM threads") == "open"  # kept: her message is queued

    llm.route('{"kind": "answer", "thread": 1}')
    llm.queue(use(("update_transaction", {"transaction_id": 1, "method": "pix"})), say("✅ Lançamento #1 atualizado."))
    await engine.drain()
    assert (await store.get_transaction(1))["method"] == "pix"
    assert await db.fetchval("SELECT count(*) FROM threads") == 1


async def test_a_reply_to_something_outside_an_open_thread_brings_its_text_along(engine, llm, conversa, store, db, ana):
    llm.queue(use(("record_transaction", LUNCH | {"method": "pix"})), say("✅ Gasto registrado com sucesso (#1)."))
    await engine.handle(text(10, "@nheww paguei 45 no almoço"))
    confirmation = conversa.sent[0]

    # The thread is cleared. Replying to its confirmation starts a new thread that quotes it.
    llm.queue(use(("update_transaction", {"transaction_id": 1, "method": "credit_card"})), say("✅ Lançamento #1 atualizado."))
    await engine.handle(text(11, "isso foi no crédito", reply_to=confirmation["id"]))
    assert await db.fetchval("SELECT count(*) FROM threads") == 2 and llm.routed == []
    assert '[Ana]\n| isso foi no crédito\n  in reply to this quoted message:\n  | ✅ Gasto registrado com sucesso (#1).' in llm.last_context
    assert (await store.get_transaction(1))["method"] == "credit_card"


async def test_entries_carry_when_they_happened_and_when_they_were_reported(engine, llm, conversa, store, db, ana):
    lunch = {k: v for k, v in LUNCH.items() if k != "date"}
    llm.queue(
        use(
            ("record_transaction", lunch),  # nothing said about when
            ("record_transaction", lunch | {"amount": 30, "date": "2026-11-30", "time": "21:10"}),
        ),
        say("✅ 2 gastos registrados com sucesso (#1, #2)."),
    )
    await engine.handle(text(10, "paguei 45 no almoço; e 30 na pizza de segunda, 21h10"))

    # The model was told the moment of the message, and both entries carry it as their input time.
    assert "# Now\nWednesday, 2026-12-02, 15:30 local time." in llm.last_context
    rows = await db.fetch("SELECT CAST(occurred_on AS TEXT) AS day, occurred_at, input_at FROM transactions ORDER BY id")
    assert [(r["day"], wall_clock(r["occurred_at"], store.tz), wall_clock(r["input_at"], store.tz)) for r in rows] == [
        ("2026-12-02", SENT, SENT),  # in doubt: one timestamp for both
        ("2026-11-30", SENT.replace(month=11, day=30, hour=21, minute=10), SENT),
    ]
    first, second = (r["transaction"] for r in llm.tool_results())
    assert (first["date"], first["time"], second["date"], second["time"]) == ("2026-12-02", "15:30", "2026-11-30", "21:10")


async def test_a_message_sent_twice_is_processed_once(engine, llm, conversa, store, ana):
    llm.queue(use(("record_transaction", LUNCH)), say("✅ Gasto registrado com sucesso (#1)."))
    await engine.handle(text(10, "@nheww paguei 45 no almoço"))
    await engine.handle(text(10, "@nheww paguei 45 no almoço"))
    assert len(await store.find_transactions()) == 1
    assert len(conversa.sent) == 1
    assert [i["text"] for i in await store.conversa() if i["direction"] == "in"] == ["@nheww paguei 45 no almoço"]


async def test_receipt_photo_is_read_stored_and_recognised_if_sent_again(engine, llm, conversa, store, db, ana, bruno, files):
    files["f1"] = b"\xff\xd8jpeg-bytes"
    photo = Attachment("image", "f1")
    llm.queue(
        use(("record_transaction", {
            "kind": "expense", "amount": "89,90", "date": "2026-12-01", "description": "Padaria Pão Quente",
            "category": "Padaria", "method": "pix", "receipt": 1, "counterparty": "Padaria Pão Quente",
        })),
        say("✅ Gasto registrado com sucesso.\nPadaria Pão Quente — R$ 89,90, Pix, Padaria (#1)"),
    )
    await engine.handle(text(10, "", attachments=[photo]))

    assert llm.images == [b"\xff\xd8jpeg-bytes"]
    assert "attachment #1 (photo: receipt reading, which nobody said to you):" in llm.last_context
    assert "PAID TO: Padaria Pão Quente" in llm.last_context
    tx = await store.get_transaction(1)
    assert (tx["amount"], tx["receipt"]) == ("89.90", 1)
    assert await db.fetchval("SELECT extracted FROM attachments") == llm.reading

    # Bruno sends the very same file: the model is warned, and the duplicate check holds.
    llm.queue(
        use(("record_transaction", {
            "kind": "expense", "amount": 89.9, "date": "2026-12-01", "description": "Padaria",
            "category": "Padaria", "method": "pix", "counterparty": "Padaria Pão Quente",
        })),
        say("⚠️ Este comprovante já foi registrado no lançamento #1."),
    )
    await engine.handle(text(20, "", sender=BRUNO, attachments=[photo]))
    assert "Attachment #2 is a file that was already sent before. Entries already made from it: #1." in llm.last_context
    assert "You are talking to: Bruno" in llm.last_context
    refused = llm.tool_results()[0]
    assert refused["status"] == "possible_duplicate" and refused["candidates"][0]["id"] == 1
    assert len(await store.find_transactions()) == 1

    # And the stored receipt can be sent back on request.
    llm.queue(use(("send_receipt", {"transaction_id": 1})), say("Comprovante enviado."))
    await engine.handle(text(11, "cadê o comprovante da padaria?"))
    shown = conversa.sent[-1]
    assert (shown["kind"], shown["person"], shown["text"]) == ("file", ana.id, "Comprovante do lançamento #1: Padaria Pão Quente")
    assert (await store.conversa())[-1]["files"][0]["file"] == "f1"


async def test_voice_note_is_transcribed(engine, llm, conversa, store, ana, files):
    files["v1"] = b"RIFF-audio"
    llm.queue(
        use(("record_transaction", {
            "kind": "expense", "amount": 30, "date": "2026-12-01", "description": "Uber",
            "category": "Transporte", "method": "credit_card", "counterparty": "Uber",
        })),
        say("✅ Gasto registrado com sucesso (#1)."),
    )
    await engine.handle(text(10, "", attachments=[Attachment("voice", "v1", duration=7)]))
    assert llm.audio == [b"RIFF-audio"]
    assert "[Ana, in an audio]" in llm.last_context and "| gastei trinta reais de uber hoje" in llm.last_context
    assert len(await store.find_transactions(text="uber")) == 1


async def test_unreadable_attachment_is_explained_and_can_be_sent_again(engine, llm, conversa, db, ana, files):
    files["f1"] = b"a photo"
    llm.perception_error = RuntimeError("the provider failed")
    await engine.handle(text(10, "", attachments=[Attachment("image", "f1")]))
    assert "Não foi possível ler a imagem" in conversa.texts[0] and conversa.sent[0]["answers"] == 10
    assert llm.requests == [] and llm.images == []
    # The event is over and its thread closed: the person just sends it again.
    assert await db.fetchval("SELECT status FROM inbox") == "failed"
    assert await db.fetchval("SELECT status FROM threads") == "cleared"
    assert await db.fetchval("SELECT extracted FROM attachments") is None

    # Sent again, it is not taken for a file nheww already knows.
    llm.perception_error = None
    llm.queue(say("Certo."))
    await engine.handle(text(11, "", attachments=[Attachment("image", "f1")]))
    assert llm.images == [b"a photo"] and conversa.texts[-1] == "Certo."
    assert "already sent before" not in llm.last_context


async def test_model_failure_reports_what_was_already_saved(engine, llm, conversa, store, db, ana, bruno):
    llm.queue(use(("record_transaction", LUNCH)), RuntimeError("deepseek is down"))
    await engine.handle(text(10, "paguei 45 no almoço"))

    saved = "Lançamento #1 registrado: Almoço no Sabor Mineiro — R$ 45,00, Restaurantes"
    [message] = conversa.to(ANA)
    assert message.startswith(MSG_ERROR) and f"Ações já concluídas:\n• {saved}" in message
    # Saved is saved: everyone is shown the entry, as any other.
    assert conversa.done == [(ana.id, "registrado", 1)]
    assert [c["text"] for c in conversa.cards] == [card("Sabor Mineiro", "R$ 45,00", "Restaurantes", "", 1, date="01/12/2026")]
    assert len(await store.find_transactions()) == 1
    assert "deepseek is down" in await db.fetchval("SELECT error FROM runs")
    assert await db.fetchval("SELECT status FROM threads") == "cleared"


async def test_invalid_tool_arguments_come_back_to_the_model_as_errors(engine, llm, conversa, store, ana):
    llm.queue(
        use(("record_transaction", LUNCH | {"amount": -5, "method": "bitcoin", "person": "Carlos"})),
        say("⚠️ Falta o valor."),
    )
    await engine.handle(text(10, "paguei o almoço"))
    error = llm.tool_results()[0]
    assert error["ok"] is False and "amount" in error["error"] and "method" in error["error"]
    assert await store.find_transactions() == []
    assert conversa.texts == ["⚠️ Falta o valor."]


async def test_a_question_about_the_money_is_answered_from_the_whole_ledger(engine, llm, conversa, store, ana, bruno):
    llm.queue(use(("record_transaction", LUNCH | {"method": "pix"})), say("✅ Gasto registrado com sucesso (#1)."))
    await engine.handle(text(10, "paguei 45 no almoço"))

    llm.queue(
        use(("query_ledger", {"sql": "SELECT category, person, sum(amount) AS total FROM ledger WHERE kind = 'expense' GROUP BY 1, 2"})),
        say("Total de gastos no mês: <b>R$ 45,00</b>, em Restaurantes."),
    )
    await engine.handle(text(20, "quanto gastamos este mês?", sender=BRUNO))

    # The ledger is the household's: Bruno's answer includes what Ana paid.
    assert llm.tool_results()[0] == {
        "ok": True, "columns": ["category", "person", "total"], "rows": [["Restaurantes", "Ana", 45.0]], "truncated": False,
    }
    assert conversa.sent[-1]["person"] == bruno.id
    assert conversa.sent[-1]["text"].startswith("Total de gastos no mês: <b>R$ 45,00</b>")


async def test_asked_for_a_chart_nheww_answers_with_the_figures_in_text(engine, llm, conversa, ana):
    llm.queue(use(("record_transaction", LUNCH | {"method": "pix"})), say("✅ Registrei o almoço, Ana."))
    await engine.handle(text(10, "paguei 45 no almoço, pix"))
    before = len(conversa.items)

    # The model has no way to send an image. If it tries to, it is told so and answers in text.
    llm.queue(
        use(("send_chart", {"kind": "bar", "title": "Gastos", "labels": ["Restaurantes"], "series": [{"name": "Gastos", "values": [45]}]})),
        say("Este mês, por categoria:\n<pre>Restaurantes  R$ 45,00</pre>"),
    )
    await engine.handle(text(11, "manda um gráfico dos gastos por categoria"))
    assert llm.tool_results()[0] == {"ok": False, "error": "Unknown tool: send_chart."}
    assert [m["text"] for m in conversa.items[before:]] == ["Este mês, por categoria:\n<pre>Restaurantes  R$ 45,00</pre>"]

    # No tool speaks of charts.
    assert "chart" not in json.dumps(llm.tools).lower()


async def test_everyone_sees_every_entry_and_change_and_who_made_it(engine, llm, conversa, store, ana, bruno):
    llm.queue(use(("record_transaction", LUNCH | {"method": "pix"})), say("✅ Gasto registrado com sucesso (#1)."))
    await engine.handle(text(10, "@nheww paguei 45 no almoço, pix"))
    # One reply and one entry, for both to read: nobody is told apart.
    assert conversa.done == [(ana.id, "registrado", 1)] and len(conversa.items) == 2
    assert conversa.cards[-1]["text"] == card("Sabor Mineiro", "R$ 45,00", "Restaurantes", "Pix", 1, date="01/12/2026")

    llm.queue(use(("update_transaction", {"transaction_id": 1, "amount": 54})), say("✅ Lançamento #1 atualizado."))
    await engine.handle(text(20, "o almoço #1 foi 54", sender=BRUNO))
    assert conversa.done[1:] == [(bruno.id, "atualizado", 1)]
    assert conversa.cards[-1]["text"] == card("Sabor Mineiro", "R$ 54,00", "Restaurantes", "Pix", 1, date="01/12/2026")
    # Where Ana recorded it, the entry is now the corrected one: both places are the ledger's.
    assert [i["entry"]["amount"] for i in await store.conversa() if i["kind"] == "entry"] == ["54.00", "54.00"]

    # A question changes nothing, so there is only the answer.
    llm.queue(say("Total de gastos: R$ 54,00."))
    written = len(conversa.items)
    await engine.handle(text(21, "quanto gastamos?", sender=BRUNO))
    assert [(i["kind"], i["person"]) for i in conversa.items[written:]] == [("text", bruno.id)]


async def test_what_was_not_done_is_not_said_to_be(engine, llm, conversa, store, ana):
    """The model once wrote that it had corrected an entry, and had called no tool."""
    llm.queue(use(("record_transaction", LUNCH | {"method": "unknown"})), say("-"))
    await engine.handle(text(1, "paguei 45 no almoço no Sabor Mineiro"))
    fix = use(("update_transaction", {"transaction_id": 1, "method": "debit_card"}))
    llm.queue(say("✅ Atualizei o lançamento: agora está no débito."), fix, say("✅ Atualizei o lançamento: agora está no débito."))
    await engine.handle(text(2, "@nheww foi no débito"))
    assert "Nothing was saved" in llm.requests[-2][-1]["content"]
    assert (await store.get_transaction(1))["method"] == "debit_card"
    assert [item["text"] for item in conversa.items if item["kind"] == "text"] == ["✅ Atualizei o lançamento: agora está no débito."]
    # Told once, it insists: that is not said to anyone.
    llm.queue(say("✅ Atualizei para o crédito."), say("✅ Pronto, está no crédito."))
    await engine.handle(text(3, "@nheww foi no crédito"))
    assert conversa.items[-1]["text"] == MSG_EMPTY
    # An offer to exclude excludes nothing.
    offer = use(("offer_exclusion", {"transaction_id": 1}))
    llm.queue(offer, say("✅ Apaguei o almoço."), say("Toque em Excluir para confirmar, Ana."))
    await engine.handle(text(5, "@nheww apaga o almoço"))
    assert conversa.texts[-1] == "Toque em Excluir para confirmar, Ana."
    assert (await store.get_transaction(1))["status"] == "confirmed"
    # What was found needs no tool that saves, and is said at once.
    llm.queue(say("Foi no débito, Ana."))
    await engine.handle(text(4, "@nheww como foi pago?"))
    assert conversa.items[-1]["text"] == "Foi no débito, Ana."


async def test_a_run_that_produces_nothing_says_so(engine, llm, conversa, ana):
    llm.queue(say("   "))
    await engine.handle(text(10, "oi"))
    assert conversa.texts == [MSG_EMPTY]


async def test_step_limit_stops_a_looping_model(engine, llm, conversa, settings, ana):
    settings.max_steps = 3
    llm.queue(*[use(("find_transactions", {})) for _ in range(3)])
    await engine.handle(text(10, "oi"))
    assert conversa.texts == [MSG_EMPTY] and len(llm.requests) == 3


async def test_daily_limit_stops_runs(engine, llm, conversa, settings, db, ana):
    settings.daily_run_limit = 1
    llm.queue(say("Certo."))
    await engine.handle(text(10, "ok"))
    await engine.handle(text(11, "ok de novo"))
    assert conversa.texts == ["Certo.", MSG_LIMIT] and len(llm.requests) == 1
    assert [r["status"] for r in await db.fetch("SELECT status FROM threads")] == ["cleared", "cleared"]


async def test_memory_notes_reach_later_runs_and_everyone_is_told(engine, llm, conversa, ana, bruno):
    llm.queue(use(("remember", {"text": "Mercado é sempre no crédito do Bruno"})), say("✅ Informação registrada."))
    await engine.handle(text(10, "lembra que mercado é sempre no crédito do Bruno"))
    told = conversa.items[-1]
    assert (told["kind"], told["person"]) == ("notice", ana.id)
    assert told["text"] == "✅ Nota de memória registrada: Mercado é sempre no crédito do Bruno"
    llm.queue(say("Certo."))
    await engine.handle(text(20, "ok", sender=BRUNO))
    assert '- [note 1] "Mercado é sempre no crédito do Bruno"' in llm.last_context


async def test_two_messages_in_a_row_the_second_being_the_answer_to_what_nheww_asks_about_the_first(engine, llm, store, ana):
    # Both are in the conversa before nheww says anything; the model still reads the question
    # before its answer.
    await store.receive(text(10, "paguei 45 no almoço"))
    await store.receive(text(11, "foi no pix"))
    llm.queue(use(("record_transaction", LUNCH), ASK_METHOD), say("✅ Registrei o almoço, Ana."))
    llm.route('{"kind": "money"}', '{"kind": "answer", "thread": 1}')
    llm.queue(use(("update_transaction", {"transaction_id": 1, "method": "pix"})), say("✅ Atualizei o lançamento."))
    await engine.drain()
    assert (await store.get_transaction(1))["method"] == "pix"
    said = llm.last_context.split("# This conversation (oldest first)\n")[1]
    assert said.index("paguei 45") < said.index("Pix ou cartão?") < said.index("[Ana]\n| foi no pix\n  ↑ NEW MESSAGE")


async def test_nheww_has_no_tool_that_excludes_merges_or_forgets(engine, llm, conversa, store, ana, bruno):
    llm.queue(use(("record_transaction", LUNCH | {"method": "pix"})), use(("remember", {"text": "Almoço é no Pix"})), say("✅ Registrei o almoço, Ana."))
    await engine.handle(text(10, "paguei 45 no almoço, pix"))
    before, written = await store.get_transaction(1), len(conversa.items)

    # Whatever the model tries, there is nothing to call: it is told so, and has only words.
    llm.queue(
        use(
            ("delete_transaction", {"transaction_id": 1, "reason": "lançado errado"}),
            ("merge_categories", {"source": "Restaurantes", "target": "Restaurantes"}),
            ("forget", {"note_id": 1}),
        ),
        say("❌ Não consigo fazer isso, Ana."),
    )
    await engine.handle(text(11, "apaga o almoço"))
    assert [r["error"] for r in llm.tool_results()] == ["Unknown tool: delete_transaction.", "Unknown tool: merge_categories.", "Unknown tool: forget."]
    assert await store.get_transaction(1) == before and len(await store.list_notes()) == 1
    assert [i["text"] for i in conversa.items[written:]] == ["❌ Não consigo fazer isso, Ana."]
    llm.queue(say("Não há nada a confirmar, Ana."))
    await engine.handle(text(12, "sim"))
    assert await store.get_transaction(1) == before
