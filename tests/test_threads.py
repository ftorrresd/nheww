"""What people are told about their subjects (threads): nothing, but for the answers, until one of
them is given up. A question waits for its person for a few minutes. When nobody answers, a notice
says so, and what became of the entry it was about."""

from __future__ import annotations

from nheww.engine import MSG_EMPTY, MSG_ERROR, MSG_LIMIT, thread_expired
from nheww.models import Attachment, Inbound
from tests.helpers import ANA, BRUNO, ago, say, use

LUNCH = {
    "kind": "expense", "amount": 45, "date": "2026-12-01", "description": "Almoço",
    "category": "Restaurantes", "method": "unknown", "counterparty": "Sabor Mineiro",
}
ASK_METHOD = ("ask_question", {"question": "Pix ou cartão?", "options": ["Pix", "Cartão"], "transaction_id": 1})
ASK_WHERE = ("ask_question", {"question": "Onde foi o almoço de R$ 45,00, Ana?", "options": ["Sabor Mineiro", "iFood"]})


def nobody_answered(until: str) -> str:
    return f"⚠️ Ninguém respondeu até {until}. O que já registrei continua valendo."


def nothing_recorded(until: str) -> str:
    return f"⚠️ Ninguém respondeu até {until}, e não registrei nada. Quando puder, envie a mensagem de novo."


def text(message_id: int, body: str, sender=ANA, **extra) -> Inbound:
    return Inbound(sender.id, key=str(message_id), text=body, **extra)


def tap(question_id: int, option: int, sender=ANA) -> Inbound:
    return Inbound(sender.id, button=(question_id, option))


async def until_of(db, settings, thread_id: int) -> str:
    """The time a waiting thread is forgotten, as the person reads it."""
    moment = await db.fetchval("SELECT waiting_until FROM threads WHERE id = ?1", thread_id)
    return f"{moment.astimezone(settings.tz):%H:%M}"


async def lunch_with_a_question(engine, llm) -> None:
    """Ana reports a lunch; nheww records it (#1) and asks how it was paid: thread 1 now waits."""
    llm.queue(use(("record_transaction", LUNCH), ASK_METHOD), say("✅ Gasto registrado com sucesso (#1)."))
    await engine.handle(text(10, "paguei 45 no almoço"))


def test_the_notice_says_what_became_of_the_entry():
    assert thread_expired("21:40") == nobody_answered("21:40")
    # A question asked before recording leaves nothing behind: the person is told so.
    assert thread_expired("21:40", recorded=False) == nothing_recorded("21:40")


async def test_a_subject_settled_in_one_message_says_nothing_about_itself(engine, llm, conversa, store, db, ana, bruno):
    llm.queue(say("Nenhum gasto registrado neste mês."))
    await engine.handle(text(10, "quanto gastamos?"))

    # One message, to the message it answers, and nothing else.
    [only] = conversa.items
    assert (only["person"], only["answers"]) == (ana.id, 10)
    assert only["text"] == "Nenhum gasto registrado neste mês." and conversa.notices == []
    assert await db.fetchval("SELECT status FROM threads") == "cleared"
    kept = [i for i in await store.conversa() if i["direction"] == "out"]
    assert [(i["id"], i["kind"], i["text"]) for i in kept] == [(only["id"], "text", "Nenhum gasto registrado neste mês.")]

    # The same for anyone.
    llm.queue(say("Certo."))
    await engine.handle(text(20, "obrigado", sender=BRUNO))
    assert conversa.to(BRUNO) == ["Certo."] and len(conversa.to(ANA)) == 1 and conversa.notices == []


async def test_a_question_and_its_answer_are_all_that_is_said(engine, llm, conversa, db, ana):
    await lunch_with_a_question(engine, llm)
    assert [i["kind"] for i in conversa.items] == ["text", "entry", "question"]
    assert await db.fetchval("SELECT status FROM threads") == "open"

    llm.route('{"kind": "answer", "thread": 1}')
    llm.queue(use(("update_transaction", {"transaction_id": 1, "method": "pix"})), say("✅ Atualizei o lançamento."))
    await engine.handle(text(11, "pix"))
    assert [i["text"] for i in conversa.items[3:]] == ["✅ Atualizei o lançamento.", ""] and conversa.notices == []
    assert await db.fetchval("SELECT status FROM threads") == "cleared"
    assert not any("assunto" in (i["text"] or "").lower() for i in conversa.items)


async def test_text_a_receipt_and_a_question_come_in_this_order(engine, llm, conversa, store, ana, files):
    await files.arrive(store, "f1", b"\xff\xd8jpeg")
    llm.queue(use(("record_transaction", LUNCH | {"receipt": 1})), say("✅ Registrei o almoço, Ana."))
    await engine.handle(text(9, "", attachments=[Attachment("image", "f1")]))
    before = len(conversa.items)
    ask = ("ask_question", {"question": "Quer o de outro lançamento?", "options": ["Sim", "Não"]})
    llm.queue(use(("send_receipt", {"transaction_id": 1}), ask), say("Aqui está o comprovante."))
    await engine.handle(text(10, "manda o comprovante do almoço"))
    answer, receipt, question = conversa.items[before:]
    assert (answer["text"], receipt["kind"], question["text"]) == ("Aqui está o comprovante.", "file", "Quer o de outro lançamento?")
    assert receipt["text"].startswith("Comprovante do lançamento #1: ")


async def test_an_answer_with_nothing_in_it_is_apologized_for(engine, llm, conversa, ana):
    await lunch_with_a_question(engine, llm)
    llm.route('{"kind": "answer", "thread": 1}')
    llm.queue(say(""))
    await engine.handle(text(11, "?"))
    assert conversa.items[-1]["text"] == MSG_EMPTY


async def test_a_tapped_question_is_answered_where_it_stands(engine, llm, conversa, store, ana):
    # The model has nothing to say yet, only something to ask: the question is the only message.
    llm.queue(use(("ask_question", {"question": "Qual foi o valor?", "options": ["45", "54"]})))
    await engine.handle(text(30, "almocei fora"))
    [question] = conversa.items
    assert question["text"] == "Qual foi o valor?" and question["answers"] == 30

    # The tap marks the question, where it is in the conversa, with the answer: nheww no longer
    # waits. The answer settles the subject.
    llm.queue(say("⚠️ Informe também a forma de pagamento."))
    await engine.handle(tap(1, 0))
    [shown] = [i for i in await store.conversa() if i["id"] == question["id"]]
    assert (shown["question"]["status"], shown["question"]["answer"]) == ("answered", "45")
    assert conversa.items[-1]["text"] == "⚠️ Informe também a forma de pagamento."


async def test_a_tap_on_a_button_that_no_longer_counts_says_nothing(engine, llm, conversa, ana):
    await lunch_with_a_question(engine, llm)
    llm.queue(use(("update_transaction", {"transaction_id": 1, "method": "pix"})), say("✅ Lançamento #1 atualizado."))
    await engine.handle(tap(1, 0))
    said = len(conversa.items)
    await engine.handle(tap(1, 1))
    assert len(conversa.items) == said and len(llm.requests) == 4  # the model was not called again


async def test_a_reply_decides_between_the_waiting_subject_and_a_new_one(engine, llm, conversa, store, db, ana):
    await lunch_with_a_question(engine, llm)
    question = conversa.sent[-1]

    # A reply to something that is not part of the waiting subject is a new subject, settled at
    # once; subject 1 goes on waiting, and the router's model was not
    # asked.
    llm.queue(say("Esse lançamento é do Bruno."))
    elsewhere = await store.add_message(kind="notice", text="✅ Categoria Lanches renomeada para <b>Padaria</b>")
    await engine.handle(text(11, "de quem é esse?", reply_to=elsewhere))
    assert 'in reply to this quoted message:\n  | ✅ Categoria Lanches renomeada para Padaria' in llm.last_context
    assert "Pix ou cartão?" not in llm.last_context.split("# This conversation")[1]
    assert await db.fetchval("SELECT status FROM threads WHERE id = 1") == "open"

    # A reply to the question is the answer to it: subject 1 continues, and is resolved.
    llm.queue(use(("update_transaction", {"transaction_id": 1, "method": "pix"})), say("✅ Lançamento #1 atualizado."))
    await engine.handle(text(12, "pix", reply_to=question["id"]))
    assert [tuple(r) for r in await db.fetch("SELECT route, routed_by, thread_id FROM inbox ORDER BY id")] == [
        ("new", "model", 1), ("new", "reply-elsewhere", 2), ("continuation", "reply", 1),
    ]
    assert len(llm.routed) == 1  # only the first message was a matter for the model

    # A reply to a message of a subject that is over is a new subject too. The model is
    # shown what was said.
    closed = conversa.sent[-1]
    llm.queue(say("Certo."))
    await engine.handle(text(13, "obrigada", reply_to=closed["id"]))
    assert '[Ana]\n| obrigada\n  in reply to this quoted message:\n  | ✅ Lançamento #1 atualizado.' in llm.last_context


async def test_a_reply_to_any_message_of_a_waiting_subject_continues_it(engine, llm, conversa, db, ana):
    await lunch_with_a_question(engine, llm)
    first = conversa.items[0]  # the confirmation, not the question
    llm.queue(use(("update_transaction", {"transaction_id": 1, "method": "pix"})), say("✅ Lançamento #1 atualizado."))
    await engine.handle(text(11, "foi no pix", reply_to=first["id"]))
    assert await db.fetchval("SELECT count(*) FROM threads") == 1 and len(llm.routed) == 1


async def test_a_forgotten_subject_is_announced_with_its_time_and_reason(engine, llm, conversa, store, settings, db, ana):
    await lunch_with_a_question(engine, llm)
    question = conversa.sent[-1]

    await engine.sweep()  # in time: nothing is said
    assert conversa.notices == []

    await db.execute("UPDATE threads SET waiting_until = ?1", ago(seconds=1))
    until = await until_of(db, settings, 1)
    await engine.sweep()
    gone = conversa.notices[-1]
    # It replies to the question nobody answered, whose options can no longer be tapped.
    assert (gone["person"], gone["reply_to"]) == (ana.id, question["id"])
    assert gone["text"] == nobody_answered(until)
    assert (await store.get_question(1))["status"] == "expired"
    assert await db.fetchval("SELECT status FROM threads") == "expired"
    assert await db.fetchval("SELECT kind FROM messages ORDER BY id DESC LIMIT 1") == "notice"
    # What was recorded stays, as the notice says.
    assert await db.fetchval("SELECT status FROM transactions") == "confirmed"

    await engine.sweep()  # said once
    assert len(conversa.notices) == 1

    # The answer comes too late: it is a new subject, settled at once.
    llm.queue(say("Sobre qual lançamento?"))
    await engine.handle(text(11, "pix"))
    assert len(conversa.notices) == 1 and conversa.items[-1]["text"] == "Sobre qual lançamento?"


async def test_a_subject_forgotten_before_anything_was_recorded_says_that_nothing_was(engine, llm, conversa, store, settings, db, ana, bruno):
    # The message did not say where the lunch was. An entry needs that, so nheww asks before
    # recording: the question is the only thing said, and nothing is in the ledger.
    llm.queue(use(ASK_WHERE))
    await engine.handle(text(10, "paguei 45 no almoço"))
    [question] = conversa.items
    assert question["text"] == "Onde foi o almoço de R$ 45,00, Ana?"
    assert question["options"] == ["Sabor Mineiro", "iFood"] and await store.find_transactions() == []

    # Nobody answers. The notice does not say that what was recorded stays: nothing was.
    await db.execute("UPDATE threads SET waiting_until = ?1", ago(seconds=1))
    until = await until_of(db, settings, 1)
    await engine.sweep()
    gone = conversa.notices[-1]
    assert (gone["person"], gone["reply_to"]) == (ana.id, question["id"])
    assert gone["text"] == nothing_recorded(until)
    assert await store.find_transactions() == [] and conversa.done == []


async def test_a_subject_that_ends_badly_is_closed(engine, llm, conversa, settings, db, ana):
    # The model fails at once: the person gets the error, and nothing else.
    llm.queue(RuntimeError("model down"))
    await engine.handle(text(5, "quanto gastamos?"))
    assert conversa.to(ANA) == [MSG_ERROR]

    # The model fails on the answer to a question.
    await lunch_with_a_question(engine, llm)
    llm.route('{"kind": "answer", "thread": 2}')
    llm.queue(RuntimeError("model down"))
    await engine.handle(text(21, "pix"))
    assert conversa.to(ANA)[-1] == MSG_ERROR

    # The same when the day's limit of runs is reached.
    settings.daily_run_limit = 1
    await engine.handle(text(22, "e ontem?"))
    assert conversa.to(ANA)[-1] == MSG_LIMIT and conversa.items[-1]["answers"] == 22
    assert await db.fetchval("SELECT count(*) FROM threads WHERE status = 'open'") == 0
