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


def text(message_id: int, body: str, sender=ANA, **extra) -> Inbound:
    return Inbound(sender.id, key=str(message_id), text=body, **extra)


async def test_each_persons_events_are_worked_in_the_order_they_arrived(engine, llm, conversa, store, db, ana, bruno):
    events = [(ana, text(10, "primeira")), (bruno, text(20, "segunda", sender=BRUNO)), (ana, text(11, "terceira"))]
    for user, event in events:
        assert event.user_id == user.id and await store.receive(event)
    assert await store.queued_count() == 3
    assert await store.queued_users() == [ana.id, bruno.id]  # who has waited longest comes first

    llm.queue_for("Ana", say("Ana, resposta 1."), say("Ana, resposta 2."))
    llm.queue_for("Bruno", say("Bruno, resposta 1."))
    await engine.drain()

    # Ana's two messages were answered in the order she sent them; Bruno's did not wait for hers.
    assert [(m["text"], m["answers"]) for m in conversa.sent if m["person"] == ANA.id] == [
        ("Ana, resposta 1.", 10), ("Ana, resposta 2.", 11),
    ]
    assert [(m["text"], m["answers"]) for m in conversa.sent if m["person"] == BRUNO.id] == [("Bruno, resposta 1.", 20)]
    # Each run saw its own message and nothing of the others: three threads, all cleared.
    assert sorted(said(request) for request in llm.requests) == sorted(
        ["[Ana] primeira", "[Bruno] segunda", "[Ana] terceira"]
    )
    for request in llm.requests:
        assert request[1]["content"].split("# This conversation")[1].count("]") == 1
    assert await store.queued_count() == 0
    assert [r["status"] for r in await db.fetch("SELECT status FROM threads")] == ["cleared"] * 3
    assert await store.next_queued() is None


async def test_messages_arriving_together_are_all_answered(engine, llm, conversa, db, ana, bruno):
    llm.queue(say("Certo."), say("Certo."), say("Certo."), say("Certo."))
    await asyncio.gather(
        engine.handle(text(10, "um")),
        engine.handle(text(20, "dois", sender=BRUNO)),
        engine.handle(text(11, "três")),
        engine.handle(text(21, "quatro", sender=BRUNO)),
    )
    assert sorted((m["person"], m["answers"]) for m in conversa.sent) == [(ana.id, 10), (ana.id, 11), (bruno.id, 20), (bruno.id, 21)]
    assert await db.fetchval("SELECT count(*) FROM inbox WHERE status = 'done'") == 4
    assert await db.fetchval("SELECT count(*) FROM threads WHERE status = 'cleared'") == 4


async def test_a_failing_event_does_not_stop_the_ones_behind_it(engine, llm, conversa, store, db, ana, monkeypatch):
    for message_id in (10, 11):
        await store.receive(text(message_id, f"mensagem {message_id}"))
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
    assert conversa.texts[0].startswith("❌ Tive um problema") and conversa.texts[1] == "Certo."
    assert await db.fetchval("SELECT count(*) FROM threads WHERE status = 'open'") == 0


async def test_without_credits_the_queue_is_held_and_everyone_is_told(engine, llm, conversa, files, store, db, settings, ana, bruno):
    llm.queue(OutOfCredits("insufficient balance"))
    await engine.handle(text(10, "paguei 45 no almoço, pix"))

    # The conversa says so once, for everyone. The message is not lost and not answered with an
    # error.
    assert [(m["person"], m["text"]) for m in conversa.sent] == [(None, MSG_NO_CREDITS)]
    assert await engine.held() and await store.queued_count() == 1
    assert await db.fetchval("SELECT count(*) FROM runs") == 0  # failed attempts do not count as runs

    # What arrives meanwhile is queued and acknowledged; the model is not called for it.
    await engine.handle(text(20, "@nheww gastei 30 de uber no crédito", sender=BRUNO))
    assert (conversa.sent[-1]["person"], conversa.sent[-1]["text"], conversa.sent[-1]["answers"]) == (bruno.id, MSG_HELD, 20)
    assert await store.queued_count() == 2 and len(llm.requests) == 1

    # Trying again while there are still no credits changes nothing and tells nobody again.
    llm.queue(OutOfCredits("still nothing"))
    await engine.drain()
    assert len(conversa.sent) == 2 and await store.queued_count() == 2

    # A restart does not forget the hold.
    restarted = Engine(settings, store, llm, conversa, files)
    assert await restarted.held()

    # Credits are back. The oldest event is tried alone; it goes through, so everyone is told
    # and the rest of the queue follows from where it stopped.
    llm.queue_for("Ana", use(("record_transaction", LUNCH)), say("✅ Gasto registrado com sucesso (#1)."))
    llm.queue_for("Bruno", use(("record_transaction", UBER)), say("✅ Gasto registrado com sucesso (#2)."))
    await restarted.drain()
    # The news comes before the answer it made possible; the other person's line starts then,
    # so what the two runs say can come in either order.
    assert conversa.texts[:3] == [MSG_NO_CREDITS, MSG_HELD, MSG_CREDITS_BACK]
    assert conversa.to(ANA)[-1] == "✅ Gasto registrado com sucesso (#1)."
    assert conversa.to(BRUNO)[-1] == "✅ Gasto registrado com sucesso (#2)."
    assert len(conversa.texts) == 5 and sorted(conversa.done) == [(ana.id, "registrado", 1), (bruno.id, "registrado", 2)]
    assert not await restarted.held() and await store.queued_count() == 0
    assert await db.fetchval("SELECT last_key FROM jobs WHERE name = 'credits'") == "ok"
    assert len(await store.find_transactions()) == 2


async def test_credits_ending_after_something_was_saved_does_not_save_it_twice(engine, llm, conversa, store, db, ana, bruno):
    llm.queue(use(("record_transaction", LUNCH)), OutOfCredits("gone mid-run"))
    await engine.handle(text(10, "paguei 45 no almoço, pix"))

    told, hold = conversa.to(ANA)
    assert told == f"{MSG_CUT_SHORT}\n\nAções já concluídas:\n• Lançamento #1 registrado: Almoço (Sabor Mineiro) — R$ 45,00, Pix, Restaurantes"
    assert hold == MSG_NO_CREDITS
    assert conversa.done == [(ana.id, "registrado", 1)]
    # The event is finished, so the retry cannot record the lunch again.
    assert await store.queued_count() == 0 and await engine.held()
    await engine.drain()
    assert len(await store.find_transactions()) == 1 and len(llm.requests) == 2


async def test_an_event_held_by_credits_continues_from_the_stage_it_reached(engine, llm, conversa, store, db, ana, files):
    files["f1"] = b"\xff\xd8jpeg"
    photo = text(10, "", attachments=[Attachment("image", "f1")])

    # No credits for reading the receipt: the thread exists, but nothing has been said in it
    # and nothing was read of the message yet.
    llm.perception_error = OutOfCredits("vision")
    await engine.handle(photo)
    assert await engine.held() and conversa.to(ANA) == [MSG_NO_CREDITS]
    assert await db.fetchval("SELECT extracted FROM attachments") is None
    assert tuple(await db.fetchrow("SELECT status, thread_id FROM inbox")) == ("queued", 1)

    # The receipt is read, but the credits end again before the model answers.
    llm.perception_error = None
    llm.queue(OutOfCredits("chat"))
    await engine.drain()
    assert llm.images == [b"\xff\xd8jpeg"] and await engine.held()
    assert await db.fetchval("SELECT extracted FROM attachments") == llm.reading

    # On the next attempt the photo is not read again: the run starts from the stored reading.
    llm.queue(say("✅ Comprovante lido."))
    await engine.drain()
    assert len(llm.images) == 1 and await db.fetchval("SELECT count(*) FROM attachments") == 1
    assert "PAID TO: Padaria Pão Quente" in llm.last_context
    assert conversa.texts == [MSG_NO_CREDITS, MSG_CREDITS_BACK, "✅ Comprovante lido."]
    # One thread through all three attempts, settled by the answer when it came: nothing in it
    # is about the subject itself.
    assert await db.fetchval("SELECT count(*) FROM threads") == 1
    assert conversa.notices == []


async def test_the_router_running_out_of_credits_holds_the_queue_too(engine, llm, conversa, store, db, ana):
    llm.queue(use(("record_transaction", LUNCH | {"method": "unknown"}), ("ask_question", {"question": "Pix ou cartão?"})), say("✅ Gasto registrado com sucesso (#1)."))
    await engine.handle(text(10, "paguei 45 no almoço"))

    llm.route(OutOfCredits("router"))
    await engine.handle(text(11, "pix"))
    assert conversa.texts[-1] == MSG_NO_CREDITS
    assert tuple(await db.fetchrow("SELECT status, thread_id FROM inbox WHERE id = 2")) == ("queued", None)

    # The answer was sent in time; however long the hold lasts, its thread is not forgotten.
    await db.execute("UPDATE threads SET waiting_until = ?1", ago(hours=1))
    await db.execute("UPDATE inbox SET received_at = ?1 WHERE id = 2", ago(hours=2))
    await engine.sweep()
    llm.route('{"kind": "answer", "thread": 1}')
    llm.queue(use(("update_transaction", {"transaction_id": 1, "method": "pix"})), say("✅ Lançamento #1 atualizado."))
    await engine.drain()
    assert (await store.get_transaction(1))["method"] == "pix"
    assert conversa.texts[-2:] == [MSG_CREDITS_BACK, "✅ Lançamento #1 atualizado."]


async def test_a_button_tap_held_by_credits_is_not_lost(engine, llm, conversa, store, db, ana):
    llm.queue(
        use(("record_transaction", LUNCH | {"method": "unknown"}), ("ask_question", {"question": "Pix ou cartão?", "options": ["Pix", "Cartão"]})),
        say("✅ Gasto registrado com sucesso (#1)."),
    )
    await engine.handle(text(10, "paguei 45 no almoço"))

    llm.queue(OutOfCredits("chat"))
    await engine.handle(Inbound(ANA.id, button=(1, 0)))
    assert await engine.held() and await store.queued_count() == 1

    # The question is already answered, yet the tap is still worked on when credits return.
    llm.queue(use(("update_transaction", {"transaction_id": 1, "method": "pix"})), say("✅ Lançamento #1 atualizado."))
    await engine.drain()
    assert (await store.get_transaction(1))["method"] == "pix"
    assert await db.fetchval("SELECT count(*) FROM messages WHERE kind = 'button'") == 1
