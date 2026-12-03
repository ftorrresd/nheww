"""The queue: each person's events one at a time and in arrival order, held for everyone while
the model has no credits. People being served at the same time is in test_concurrency.py."""

from __future__ import annotations

import asyncio

from nheww.engine import MSG_CREDITS_BACK, MSG_CUT_SHORT, MSG_HELD, MSG_NO_CREDITS, Engine
from nheww.llm import OutOfCredits
from nheww.models import Attachment, Inbound
from tests.helpers import ANA, BRUNO, ago, said, say, use

LUNCH = {
    "kind": "expense", "amount": 45, "date": "2026-12-01", "description": "Almoço",
    "category": "Restaurantes", "method": "pix", "counterparty": "Sabor Mineiro",
}
UBER = {"kind": "expense", "amount": 30, "date": "2026-12-01", "description": "Uber", "category": "Transporte", "method": "credit_card", "counterparty": "Uber"}
# What the other person is told, without the entry's card (the transport keeps the cards apart).
LUNCH_NOTICE = "<b>Ana</b>\n✅ Lançamento registrado: Almoço"
UBER_NOTICE = "<b>Bruno</b>\n✅ Lançamento registrado: Uber"


def text(message_id: int, body: str, sender=ANA, **extra) -> Inbound:
    return Inbound(chat_id=sender.telegram_id, sender=sender, message_id=message_id, text=body, **extra)


async def test_each_persons_events_are_worked_in_the_order_they_arrived(engine, llm, transport, store, db, ana, bruno):
    events = [(ana, text(10, "primeira")), (bruno, text(20, "segunda", sender=BRUNO)), (ana, text(11, "terceira"))]
    for user, event in events:
        await store.enqueue(user.id, event.chat_id, event.message_id, event.payload())
    assert await store.queued_count() == 3
    assert await store.queued_users() == [ana.id, bruno.id]  # who has waited longest comes first

    llm.queue_for("Ana", say("Ana, resposta 1."), say("Ana, resposta 2."))
    llm.queue_for("Bruno", say("Bruno, resposta 1."))
    await engine.drain()

    # Ana's two messages were answered in the order she sent them; Bruno's did not wait for hers.
    assert [(m["text"], m["reply_to"]) for m in transport.sent if m["chat"] == 111] == [
        ("Ana, resposta 1.", 10), ("Ana, resposta 2.", 11),
    ]
    assert [(m["text"], m["reply_to"]) for m in transport.sent if m["chat"] == 222] == [("Bruno, resposta 1.", 20)]
    # Each run saw its own message and nothing of the others: three threads, all cleared.
    assert sorted(said(request) for request in llm.requests) == sorted(
        ["[Ana] primeira", "[Bruno] segunda", "[Ana] terceira"]
    )
    for request in llm.requests:
        assert request[1]["content"].split("# This conversation")[1].count("]") == 1
    assert await store.queued_count() == 0
    assert [r["status"] for r in await db.fetch("SELECT status FROM threads")] == ["cleared"] * 3
    assert await store.next_queued() is None


async def test_messages_arriving_together_are_all_answered(engine, llm, transport, db, ana, bruno):
    llm.queue(say("Certo."), say("Certo."), say("Certo."), say("Certo."))
    await asyncio.gather(
        engine.handle(text(10, "um")),
        engine.handle(text(20, "dois", sender=BRUNO)),
        engine.handle(text(11, "três")),
        engine.handle(text(21, "quatro", sender=BRUNO)),
    )
    assert sorted((m["chat"], m["reply_to"]) for m in transport.sent) == [(111, 10), (111, 11), (222, 20), (222, 21)]
    assert await db.fetchval("SELECT count(*) FROM inbox WHERE status = 'done'") == 4
    assert await db.fetchval("SELECT count(*) FROM threads WHERE status = 'cleared'") == 4


async def test_a_failing_event_does_not_stop_the_ones_behind_it(engine, llm, transport, store, db, ana, monkeypatch):
    for message_id in (10, 11):
        await store.enqueue(ana.id, 111, message_id, text(message_id, f"mensagem {message_id}").payload())
    original = store.thread_transcript
    calls = []

    async def flaky(thread_id, *args, **kwargs):
        calls.append(thread_id)
        if len(calls) == 1:
            raise RuntimeError("database hiccup")
        return await original(thread_id, *args, **kwargs)

    monkeypatch.setattr(store, "thread_transcript", flaky)
    llm.queue(say("Certo."))
    await engine.drain()

    assert [r["status"] for r in await db.fetch("SELECT status FROM inbox ORDER BY id")] == ["failed", "done"]
    assert transport.texts[0].startswith("❌ Tive um problema") and transport.texts[1] == "Certo."
    assert await db.fetchval("SELECT count(*) FROM threads WHERE status = 'open'") == 0


async def test_without_credits_the_queue_is_held_and_everyone_is_told(engine, llm, transport, store, db, settings, ana, bruno):
    llm.queue(OutOfCredits("insufficient balance"))
    await engine.handle(text(10, "paguei 45 no almoço, pix"))

    # Everyone is told, once. The message is not lost and not answered with an error.
    assert [(m["chat"], m["text"]) for m in transport.sent] == [(111, MSG_NO_CREDITS), (222, MSG_NO_CREDITS)]
    assert await engine.held() and await store.queued_count() == 1
    assert await db.fetchval("SELECT count(*) FROM runs") == 0  # failed attempts do not count as runs

    # What arrives meanwhile is queued and acknowledged; the model is not called for it.
    await engine.handle(text(20, "gastei 30 de uber no crédito", sender=BRUNO))
    assert (transport.sent[-1]["chat"], transport.sent[-1]["text"], transport.sent[-1]["reply_to"]) == (222, MSG_HELD, 20)
    assert await store.queued_count() == 2 and len(llm.requests) == 1

    # Trying again while there are still no credits changes nothing and tells nobody again.
    llm.queue(OutOfCredits("still nothing"))
    await engine.drain()
    assert len(transport.sent) == 3 and await store.queued_count() == 2

    # A restart does not forget the hold.
    restarted = Engine(settings, store, llm, transport)
    assert await restarted.held()

    # Credits are back. The oldest event is tried alone; it goes through, so everyone is told
    # and the rest of the queue follows from where it stopped.
    llm.queue_for("Ana", use(("record_transaction", LUNCH)), say("✅ Gasto registrado com sucesso (#1)."))
    llm.queue_for("Bruno", use(("record_transaction", UBER)), say("✅ Gasto registrado com sucesso (#2)."))
    await restarted.drain()
    to_ana, to_bruno = transport.to(111), transport.to(222)
    # The news comes before the answer it made possible; the other person's line starts then,
    # so what reaches a chat from the two runs can come in either order.
    assert to_ana[:2] == [MSG_NO_CREDITS, MSG_CREDITS_BACK]
    assert sorted(to_ana[2:]) == sorted(["✅ Gasto registrado com sucesso (#1).", UBER_NOTICE])
    assert to_bruno[:3] == [MSG_NO_CREDITS, MSG_HELD, MSG_CREDITS_BACK]
    assert sorted(to_bruno[3:]) == sorted([LUNCH_NOTICE, "✅ Gasto registrado com sucesso (#2)."])
    assert not await restarted.held() and await store.queued_count() == 0
    assert await db.fetchval("SELECT last_key FROM jobs WHERE name = 'credits'") == "ok"
    assert len(await store.find_transactions()) == 2


async def test_credits_ending_after_something_was_saved_does_not_save_it_twice(engine, llm, transport, store, db, ana, bruno):
    llm.queue(use(("record_transaction", LUNCH)), OutOfCredits("gone mid-run"))
    await engine.handle(text(10, "paguei 45 no almoço, pix"))

    told, hold = transport.to(111)
    assert told == f"{MSG_CUT_SHORT}\n\nAções já concluídas:\n• Lançamento #1 registrado: Almoço (Sabor Mineiro) — R$ 45,00, Pix, Restaurantes"
    assert hold == MSG_NO_CREDITS
    assert transport.to(222) == [LUNCH_NOTICE, MSG_NO_CREDITS]
    # The event is finished, so the retry cannot record the lunch again.
    assert await store.queued_count() == 0 and await engine.held()
    await engine.drain()
    assert len(await store.find_transactions()) == 1 and len(llm.requests) == 2


async def test_an_event_held_by_credits_continues_from_the_stage_it_reached(engine, llm, transport, store, db, ana):
    transport.files["f1"] = b"\xff\xd8jpeg"
    photo = text(10, "", attachments=[Attachment("image", "f1", "u1")])

    # No credits for reading the receipt: the thread exists, but nothing has been said in it
    # and nothing is stored of the message yet.
    llm.perception_error = OutOfCredits("vision")
    await engine.handle(photo)
    assert await engine.held() and transport.all_to(111) == [MSG_NO_CREDITS]
    assert await db.fetchval("SELECT count(*) FROM messages") == 0
    assert tuple(await db.fetchrow("SELECT status, thread_id IS NOT NULL, message_id FROM inbox")) == ("queued", True, None)

    # The receipt is read, but the credits end again before the model answers.
    llm.perception_error = None
    llm.queue(OutOfCredits("chat"))
    await engine.drain()
    assert llm.images == [b"\xff\xd8jpeg"] and await engine.held()
    assert await db.fetchval("SELECT message_id IS NOT NULL FROM inbox")

    # On the next attempt the photo is not read again: the run starts from the stored reading.
    llm.queue(say("✅ Comprovante lido."))
    await engine.drain()
    assert len(llm.images) == 1 and await db.fetchval("SELECT count(*) FROM attachments") == 1
    assert "PAID TO: Padaria Pão Quente" in llm.last_context
    assert transport.texts == [MSG_NO_CREDITS, MSG_CREDITS_BACK, "✅ Comprovante lido."]
    # One thread through all three attempts, settled by the answer when it came: nothing in it
    # is about the subject itself.
    assert await db.fetchval("SELECT count(*) FROM threads") == 1
    assert transport.raw[-1]["text"] == "✅ Comprovante lido." and transport.notices == []


async def test_the_router_running_out_of_credits_holds_the_queue_too(engine, llm, transport, store, db, ana):
    llm.queue(use(("record_transaction", LUNCH | {"method": "unknown"}), ("ask_question", {"question": "Pix ou cartão?"})), say("✅ Gasto registrado com sucesso (#1)."))
    await engine.handle(text(10, "paguei 45 no almoço"))

    llm.route(OutOfCredits("router"))
    await engine.handle(text(11, "pix"))
    assert transport.texts[-1] == MSG_NO_CREDITS
    assert tuple(await db.fetchrow("SELECT status, thread_id FROM inbox WHERE id = 2")) == ("queued", None)

    # The answer was sent in time; however long the hold lasts, its thread is not forgotten.
    await db.execute("UPDATE threads SET waiting_until = ?1", ago(hours=1))
    await db.execute("UPDATE inbox SET received_at = ?1 WHERE id = 2", ago(hours=2))
    await engine.sweep()
    llm.route('{"thread": 1}')
    llm.queue(use(("update_transaction", {"transaction_id": 1, "method": "pix"})), say("✅ Lançamento #1 atualizado."))
    await engine.drain()
    assert (await store.get_transaction(1))["method"] == "pix"
    assert transport.texts[-2:] == [MSG_CREDITS_BACK, "✅ Lançamento #1 atualizado."]


async def test_a_button_tap_held_by_credits_is_not_lost(engine, llm, transport, store, db, ana):
    llm.queue(
        use(("record_transaction", LUNCH | {"method": "unknown"}), ("ask_question", {"question": "Pix ou cartão?", "options": ["Pix", "Cartão"]})),
        say("✅ Gasto registrado com sucesso (#1)."),
    )
    await engine.handle(text(10, "paguei 45 no almoço"))

    llm.queue(OutOfCredits("chat"))
    await engine.handle(Inbound(chat_id=111, sender=ANA, button=(1, 0)))
    assert await engine.held() and await store.queued_count() == 1

    # The question is already answered, yet the tap is still worked on when credits return.
    llm.queue(use(("update_transaction", {"transaction_id": 1, "method": "pix"})), say("✅ Lançamento #1 atualizado."))
    await engine.drain()
    assert (await store.get_transaction(1))["method"] == "pix"
    assert await db.fetchval("SELECT count(*) FROM messages WHERE kind = 'button'") == 1
