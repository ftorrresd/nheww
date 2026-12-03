"""Follow-ups: asking "e em outubro?" after a question that was fully answered.

A subject is over when it is settled, and the model's context is one subject. So that a
follow-up is understood all the same, the context of a new subject also shows, as background
and apart from the conversation being answered:

- the same person's subjects settled in the last few minutes (NHEWW_THREAD_MINUTES), the three
  most recent of them;
- the subject of the message the person replied to with Telegram's reply, however old and
  however it ended.

For each: when it began, what was said, and the entries it recorded or changed.
"""

from __future__ import annotations

import datetime as dt
from decimal import Decimal

from nheww.models import Inbound
from nheww.prompts import EARLIER_HEADING, EARLIER_NOTE, SYSTEM_PROMPT
from nheww.scheduler import DAILY
from tests.helpers import ANA, BRUNO, ago, say, use

LUNCH = {
    "kind": "expense", "amount": 45, "description": "Almoço", "counterparty": "Sabor Mineiro",
    "category": "Restaurantes", "method": "pix", "date": "2026-12-01", "time": "12:30",
}
ANSWER = "Em novembro foram R$ 1.263,97 no iFood, Ana, em 21 pedidos."
THIS = "# This conversation (oldest first)\n"


def text(message_id: int, body: str, sender=ANA, **extra) -> Inbound:
    return Inbound(chat_id=sender.telegram_id, sender=sender, message_id=message_id, text=body, **extra)


def background(context: str) -> str:
    """The part of a context that shows earlier conversations; "" when there is none."""
    if EARLIER_HEADING not in context:
        return ""
    return context.split(EARLIER_HEADING)[1].split("--- end of the earlier conversations")[0]


async def asked_and_answered(engine, llm, message_id: int = 10, question: str = "quanto gastei com ifood em novembro?", answer: str = ANSWER) -> None:
    llm.queue(say(answer))
    await engine.handle(text(message_id, question))


async def test_a_follow_up_sent_soon_after_sees_the_question_and_its_answer(engine, llm, transport, db, settings, ana):
    await asked_and_answered(engine, llm)
    assert await db.fetchval("SELECT status FROM threads") == "cleared"  # fully answered, and over
    began = (await db.fetchval("SELECT created_at FROM threads")).astimezone(settings.tz)

    llm.queue(say("Em outubro foram R$ 1.241,65 no iFood."))
    await engine.handle(text(11, "e em outubro?"))

    # A new subject, as always. Its context shows the earlier one as background, with a note on
    # what it is for, and then the conversation being answered, which is the new message alone.
    assert await db.fetchval("SELECT count(*) FROM threads") == 2
    context = llm.last_context
    before, this = context.split(THIS)
    assert before.endswith(
        f"{EARLIER_HEADING}\n{EARLIER_NOTE}\n"
        f"--- an earlier conversation, begun {began:%Y-%m-%d %H:%M}\n"
        "[Ana] quanto gastei com ifood em novembro?\n"
        f"[nheww] {ANSWER}\n"
        "--- end of the earlier conversations\n\n"
    )
    assert this == "[Ana] e em outubro?\n  ↑ NEW MESSAGE: this is the one you are answering now."
    # Nothing about it is told to the person: one answer, like any other.
    assert transport.to(111)[-1] == "Em outubro foram R$ 1.241,65 no iFood." and transport.notices == []


async def test_a_chain_of_follow_ups_keeps_the_last_three_subjects_oldest_first(engine, llm, ana):
    for n, (question, answer) in enumerate([
        ("quanto gastei com ifood em novembro?", ANSWER), ("e em outubro?", "Em outubro, R$ 1.241,65."),
        ("e em setembro?", "Em setembro, R$ 1.031,20."), ("e em agosto?", "Em agosto, R$ 990,00."),
    ]):
        await asked_and_answered(engine, llm, 10 + n, question, answer)
    llm.queue(say("No total, R$ 4.526,82."))
    await engine.handle(text(20, "soma tudo"))
    shown = background(llm.last_context)
    # The first question fell out; the other three are there, in the order they happened.
    assert "novembro?" not in shown and shown.count("--- an earlier conversation") == 3
    assert shown.index("e em outubro?") < shown.index("e em setembro?") < shown.index("e em agosto?")


async def test_after_a_few_minutes_a_subject_is_no_longer_background(engine, llm, db, settings, ana):
    await asked_and_answered(engine, llm)
    # Nine minutes: still there. Eleven: gone, and the new message stands alone.
    await db.execute("UPDATE threads SET closed_at = ?1", ago(minutes=settings.thread_minutes - 1))
    llm.queue(say("Em outubro foram R$ 1.241,65 no iFood."))
    await engine.handle(text(11, "e em outubro?"))
    assert "novembro?" in background(llm.last_context)

    await db.execute("UPDATE threads SET closed_at = ?1", ago(minutes=settings.thread_minutes + 1))
    llm.queue(say("Outubro de quê, Ana?"))
    await engine.handle(text(12, "e em outubro?"))
    assert background(llm.last_context) == "" and "novembro" not in llm.last_context


async def test_the_minutes_count_from_when_the_message_arrived_not_from_when_it_was_worked_on(engine, llm, store, db, settings, ana):
    await asked_and_answered(engine, llm)
    # The follow-up arrives a minute later, but sits in the queue for an hour (no credits, say).
    await store.enqueue(ana.id, 111, 11, text(11, "e em outubro?").payload())
    await db.execute("UPDATE threads SET closed_at = ?1", ago(minutes=61))
    await db.execute("UPDATE inbox SET received_at = ?1 WHERE tg_message_id = 11", ago(minutes=60))
    llm.queue(say("Em outubro foram R$ 1.241,65 no iFood."))
    await engine.drain()
    assert "novembro?" in background(llm.last_context)


async def test_only_ones_own_settled_subjects_are_background(engine, llm, db, ana, bruno):
    # Bruno's question, a moment ago, is none of Ana's context.
    llm.queue(say("Você gastou R$ 300,00 com Uber, Bruno."))
    await engine.handle(text(20, "quanto gastei com uber?", sender=BRUNO))
    llm.queue(say("Sobre o quê, Ana?"))
    await engine.handle(text(10, "e em outubro?"))
    assert background(llm.last_context) == "" and "uber" not in llm.last_context.lower()

    # A subject of hers that is still waiting for an answer is not background either (it is a
    # conversation she can continue), nor is one that was forgotten for lack of an answer,
    # unless she points at it with Telegram's reply (below).
    llm.queue(use(("ask_question", {"question": "De qual mês?", "options": ["Novembro", "Outubro"]})))
    await engine.handle(text(11, "quanto gastei?"))
    await db.execute("UPDATE threads SET waiting_until = ?1 WHERE status = 'open'", ago(seconds=1))
    await engine.sweep()
    assert [r["status"] for r in await db.fetch("SELECT status FROM threads WHERE user_id = ?1 ORDER BY id", ana.id)] == ["cleared", "expired"]
    llm.queue(say("Certo."))
    await engine.handle(text(12, "deixa pra lá"))
    shown = background(llm.last_context)
    assert "De qual mês?" not in shown and "[Ana] e em outubro?" in shown  # her settled one, yes


async def test_a_correction_sent_soon_after_sees_the_entry_the_subject_was_about(engine, llm, store, ana, bruno):
    llm.queue(use(("record_transaction", LUNCH)), say("✅ Registrei o almoço, Ana."))
    await engine.handle(text(10, "paguei 45 no almoço no sabor mineiro, pix"))
    # Someone else's entry comes in between: "the latest entry" is no longer hers.
    llm.queue(use(("record_transaction", LUNCH | {"amount": 30, "counterparty": "Posto Shell", "category": "Transporte"})), say("✅ Registrei, Bruno."))
    await engine.handle(text(20, "30 de gasolina no posto shell, pix", sender=BRUNO))

    # What the model said does not have the entry's number (the card has it, and the card is
    # the program's). The background lists the entries the subject recorded, as they are now.
    llm.queue(use(("update_transaction", {"transaction_id": 1, "amount": 54})), say("✅ Corrigi o valor."))
    await engine.handle(text(11, "foi 54, não 45"))
    shown = background(llm.last_context)
    assert (
        "[Ana] paguei 45 no almoço no sabor mineiro, pix\n[nheww] ✅ Registrei o almoço, Ana.\n"
        "entries it recorded or changed, as they are now:\n"
        '  #1 · expense · 45.00 BRL · 2026-12-01 12:30 · "Almoço" · method: pix · category: Restaurantes · person: Ana · counterparty: Sabor Mineiro\n'
    ) in shown
    assert "Posto Shell" not in shown  # Bruno's subject is not hers

    # The subject that changed it is about that entry too, now with what it was changed to.
    llm.queue(use(("update_transaction", {"transaction_id": 1, "method": "debit_card"})), say("✅ Corrigi a forma de pagamento."))
    await engine.handle(text(12, "e foi no débito"))
    shown = background(llm.last_context)
    assert shown.count("#1 · expense · 54.00 BRL") == 2 and "#2 ·" not in shown
    assert (await store.get_transaction(1))["method"] == "debit_card"


async def test_a_reply_to_a_question_left_unanswered_brings_what_had_been_said(engine, llm, transport, db, settings, ana):
    # She said what she paid, nheww asked where, and the answer did not come in time.
    llm.queue(use(("ask_question", {"question": "Onde foi o almoço, Ana?", "entry": {"kind": "expense", "amount": 45, "method": "pix"}})))
    await engine.handle(text(10, "paguei 45 no almoço, pix"))
    question = transport.raw[-1]
    await db.execute("UPDATE threads SET waiting_until = ?1, created_at = ?2", ago(seconds=1), ago(days=1))
    await engine.sweep()
    assert await db.fetchval("SELECT status FROM threads") == "expired"
    began = (await db.fetchval("SELECT created_at FROM threads")).astimezone(settings.tz)

    # Without the reply, the answer is a message about nothing.
    llm.queue(say("Sabor Mineiro, Ana? Pode me dizer o que foi?"))
    await engine.handle(text(11, "no sabor mineiro"))
    assert background(llm.last_context) == ""

    # With it, the model sees what she had said, that it was left unanswered, and from when it
    # is: enough to record the lunch, on the day it was reported.
    llm.queue(use(("record_transaction", LUNCH | {"date": f"{began:%Y-%m-%d}"})), say("✅ Registrei o almoço, Ana."))
    await engine.handle(text(12, "no sabor mineiro", reply_to_message_id=question["id"], quoted="Onde foi o almoço, Ana?"))
    shown = background(llm.last_context)
    assert (
        f"--- an earlier conversation, begun {began:%Y-%m-%d %H:%M} (it ended without the answer you were waiting for)\n"
        "[Ana] paguei 45 no almoço, pix\n[nheww asked] Onde foi o almoço, Ana?\n"
    ) in shown
    assert "entries it recorded" not in shown  # nothing had been recorded
    assert await db.fetchval("SELECT occurred_on FROM transactions") == began.date()


async def test_a_reply_to_an_old_answer_brings_its_conversation_whatever_its_age(engine, llm, transport, db, ana):
    await asked_and_answered(engine, llm)
    answer = transport.raw[-1]
    await db.execute("UPDATE threads SET closed_at = ?1", ago(days=30))

    # A month later she uses Telegram's reply on that answer. It is a new subject (the old one
    # is over), and the old one comes along as background, with the quote on the new message.
    llm.queue(say("Em outubro foram R$ 1.241,65 no iFood."))
    await engine.handle(text(11, "e em outubro?", reply_to_message_id=answer["id"], quoted=ANSWER))
    context = llm.last_context
    assert "[Ana] quanto gastei com ifood em novembro?" in background(context)
    assert f'[Ana] e em outubro?\n  in reply to this quoted message: """{ANSWER}"""' in context.split(THIS)[1]
    assert await db.fetchval("SELECT routed_by FROM inbox ORDER BY id DESC LIMIT 1") == "reply-elsewhere"

    # Recent and replied to at once: shown once.
    llm.queue(say("Em setembro, R$ 1.031,20."))
    await engine.handle(text(12, "e em setembro?", reply_to_message_id=transport.raw[-1]["id"], quoted="Em outubro foram R$ 1.241,65 no iFood."))
    assert background(llm.last_context).count("[Ana] e em outubro?") == 1


async def test_a_reply_to_a_report_brings_that_report_once(engine, llm, transport, ana, bruno):
    # The daily report is one subject, of nobody, sent to both.
    llm.queue(say("Ontem: R$ 45,00 em Restaurantes."))
    assert await engine.run_task(DAILY) is True
    [hers] = [m for m in transport.raw if m["chat"] == 111]
    assert len(transport.raw) == 2

    llm.queue(say("Foi o almoço no Sabor Mineiro."))
    await engine.handle(text(10, "o que foi isso em restaurantes?", reply_to_message_id=hers["id"], quoted="Ontem: R$ 45,00 em Restaurantes."))
    shown = background(llm.last_context)
    # Her copy of the report, not Bruno's as well.
    assert shown.count("[nheww] Ontem: R$ 45,00 em Restaurantes.") == 1 and "[system scheduled task]" in shown


async def test_the_background_of_a_subject_stays_the_same_while_it_goes_on(engine, llm, db, ana):
    await asked_and_answered(engine, llm)
    # The follow-up needs a question of its own; the answer to that comes much later.
    llm.queue(use(("ask_question", {"question": "De qual ano, Ana?", "options": ["2025", "2026"]})))
    await engine.handle(text(11, "e em outubro?"))
    first = background(llm.last_context)
    assert "novembro?" in first

    await db.execute("UPDATE threads SET closed_at = ?1 WHERE status = 'cleared'", ago(minutes=9))
    llm.queue(say("Em outubro de 2026 foram R$ 1.241,65 no iFood."))
    await engine.handle(Inbound(chat_id=111, sender=ANA, button=(1, 1)))
    # What counts is when its first message arrived, so the run that gets the answer sees it too.
    assert background(llm.last_context) == first
    assert "[Ana] e em outubro?" in llm.last_context.split(THIS)[1]


async def test_a_counterparty_named_in_the_earlier_question_is_listed_for_the_follow_up(engine, llm, store, ana):
    category, _, _ = await store.resolve_category("Lazer", None)
    # 41 busier counterparties, and one used once: beyond the 40 the context lists by default.
    for i in range(41):
        for _ in range(2):
            await store.insert_transaction(kind="expense", amount=Decimal("10"), currency="BRL", occurred_at=dt.datetime.now(store.tz), description="x", method="pix", category_id=category, counterparty=f"Loja {i}")
    await store.insert_transaction(kind="expense", amount=Decimal("80"), currency="BRL", occurred_at=dt.datetime.now(store.tz), description="Cinema", method="pix", category_id=category, counterparty="Cinépolis")

    await asked_and_answered(engine, llm, question="quanto gastei no cinépolis este ano?", answer="R$ 80,00, Ana.")
    llm.queue(say("Em 2025, nada."))
    await engine.handle(text(11, "e no ano passado?"))
    assert "- Cinépolis | 1 | expense in Lazer (1)" in llm.last_context


def test_the_model_is_told_what_the_background_is_for():
    assert 'under "Earlier conversations with this person", as background' in SYSTEM_PROMPT
    assert "is a follow-up: answer it about the same thing as the earlier question" in SYSTEM_PROMPT
    assert "Never answer the earlier conversation again" in SYSTEM_PROMPT
    assert "is about the entry of the earlier conversation it follows" in SYSTEM_PROMPT
    assert "When the new message is that late answer, carry on from there" in SYSTEM_PROMPT
    assert "may have nothing to do with them" in EARLIER_NOTE and "Do not answer them again" in EARLIER_NOTE
    assert "counts from when each began, not from now" in EARLIER_NOTE
