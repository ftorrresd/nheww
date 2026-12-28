"""What a person is told about their subjects (threads), and when.

A subject settled in one message says nothing about itself. When nheww waits for the person,
the last thing it says says until when, with the subject's number: "Assunto 3: aguardo sua
resposta até 21:40.". When a subject nheww had waited on is then settled, the last thing said
says so: "Assunto 3 resolvido.". A subject nobody came back to is forgotten with a notice of its
own, at the time it gave.

Such a line is kept apart from what was said (`standing`); the conversa of the tests also lists
them in `notices`."""

from __future__ import annotations

import re

from nheww.engine import (
    MSG_EMPTY,
    MSG_ERROR,
    MSG_LIMIT,
    thread_expired,
    thread_resolved,
    thread_waiting,
)
from nheww.models import Attachment, Inbound
from tests.helpers import ANA, BRUNO, ago, say, use, waiting

LUNCH = {
    "kind": "expense", "amount": 45, "date": "2026-12-01", "description": "Almoço",
    "category": "Restaurantes", "method": "unknown", "counterparty": "Sabor Mineiro",
}
ASK_METHOD = ("ask_question", {"question": "Pix ou cartão?", "options": ["Pix", "Cartão"], "transaction_id": 1})
ASK_WHERE = ("ask_question", {"question": "Onde foi o almoço de R$ 45,00, Ana?", "options": ["Sabor Mineiro", "iFood"]})


def nobody_answered(until: str) -> str:
    return f"não recebi resposta até {until}. O que já registrei permanece."


def nothing_recorded(until: str) -> str:
    return f"não recebi resposta até {until} e nenhum lançamento foi registrado. Quando puder, envie a mensagem novamente."


def text(message_id: int, body: str, sender=ANA, **extra) -> Inbound:
    return Inbound(sender.id, key=str(message_id), text=body, **extra)


def tap(question_id: int, option: int, sender=ANA) -> Inbound:
    return Inbound(sender.id, button=(question_id, option))


def notices(conversa) -> list[str]:
    return [m["text"] for m in conversa.notices]


async def until_of(db, settings, thread_id: int) -> str:
    """The time a waiting thread is forgotten, as the person reads it."""
    moment = await db.fetchval("SELECT waiting_until FROM threads WHERE id = ?1", thread_id)
    return f"{moment.astimezone(settings.tz):%H:%M}"


async def lunch_with_a_question(engine, llm) -> None:
    """Ana reports a lunch; nheww records it (#1) and asks how it was paid: thread 1 now waits."""
    llm.queue(use(("record_transaction", LUNCH), ASK_METHOD), say("✅ Gasto registrado com sucesso (#1)."))
    await engine.handle(text(10, "paguei 45 no almoço"))


def test_the_lines_are_short_name_the_subject_and_give_the_time():
    assert thread_waiting(7, "21:40") == "Assunto 7: aguardo sua resposta até 21:40."
    assert thread_resolved(7) == "Assunto 7 resolvido."
    assert thread_expired(7, "21:40") == f"⚠️ Assunto 7: {nobody_answered('21:40')}"
    # A question asked before recording leaves nothing behind: the person is told so.
    assert thread_expired(7, "21:40", recorded=False) == f"⚠️ Assunto 7: {nothing_recorded('21:40')}"
    # No "#": that is how entries of the ledger are written, and a subject is not an entry.
    assert "#" not in thread_waiting(7, "21:40") + thread_resolved(7) + thread_expired(7, "21:40")


async def test_a_subject_settled_in_one_message_says_nothing_about_itself(engine, llm, conversa, store, db, ana, bruno):
    llm.queue(say("Nenhum gasto registrado neste mês."))
    await engine.handle(text(10, "quanto gastamos?"))

    # One message, to the message it answers, and nothing else.
    [only] = conversa.items
    assert (only["person"], only["answers"], only["standing"]) == (ana.id, 10, None)
    assert only["text"] == "Nenhum gasto registrado neste mês." and conversa.notices == []
    assert await db.fetchval("SELECT status FROM threads") == "cleared"
    kept = [i for i in await store.conversa() if i["direction"] == "out"]
    assert [(i["id"], i["kind"], i["text"], i["standing"]) for i in kept] == [(only["id"], "text", "Nenhum gasto registrado neste mês.", None)]

    # The same for anyone.
    llm.queue(say("Certo."))
    await engine.handle(text(20, "obrigado", sender=BRUNO))
    assert conversa.to(BRUNO) == ["Certo."] and len(conversa.to(ANA)) == 1 and conversa.notices == []


async def test_nothing_is_said_before_there_is_something_to_say(engine, llm, conversa, ana):
    seen: list[list[str]] = []

    async def respond(_messages):
        seen.append(conversa.to(ANA))
        return say("Certo.")

    llm.respond = respond
    await engine.handle(text(10, "quanto gastamos?"))
    assert seen == [[]] and conversa.to(ANA) == ["Certo."]
    # The model reads the conversation, not the lines about it.
    assert "Assunto" not in llm.last_context


async def test_a_subject_that_waits_says_until_when_and_its_continuation_says_it_is_resolved(engine, llm, conversa, settings, db, ana):
    await lunch_with_a_question(engine, llm)
    # nheww asked something: the question, the last thing said, says until when it waits, and that
    # time is the one the thread is given. The confirmation above it says nothing.
    confirmation, entry, question = conversa.items
    assert (confirmation["text"], confirmation["standing"], entry["standing"]) == ("✅ Gasto registrado com sucesso (#1).", None, None)
    until = await until_of(db, settings, 1)
    assert question["text"] == "Pix ou cartão?" and question["options"]
    assert question["standing"] == f"Assunto 1: aguardo sua resposta até {until}."
    assert notices(conversa) == [f"Assunto 1: aguardo sua resposta até {until}."]
    assert await db.fetchval("SELECT status FROM threads") == "open"

    # The answer continues that subject; it is settled, and the answer says so. The
    # model saw none of those lines.
    llm.route('{"thread": 1}')
    llm.queue(use(("update_transaction", {"transaction_id": 1, "method": "pix"})), say("✅ Lançamento #1 atualizado."))
    await engine.handle(text(11, "pix"))
    last = conversa.sent[-1]
    assert (last["text"], last["standing"]) == ("✅ Lançamento #1 atualizado.", "Assunto 1 resolvido.")
    assert notices(conversa)[1:] == ["Assunto 1 resolvido."]
    assert "[nheww]\n| ✅ Gasto registrado com sucesso (#1)." in llm.last_context and "Assunto" not in llm.last_context


async def test_the_line_goes_under_whatever_is_said_last(engine, llm, conversa, db, ana, files):
    files["f1"] = b"\xff\xd8jpeg"
    llm.queue(use(("record_transaction", LUNCH | {"receipt": 1})), say("✅ Registrei o almoço, Ana."))
    await engine.handle(text(9, "", attachments=[Attachment("image", "f1")]))
    before = len(conversa.items)

    # Text, then a receipt, then the question: only the question, the last, says nheww waits.
    ask = ("ask_question", {"question": "Quer o de outro lançamento?", "options": ["Sim", "Não"]})
    llm.queue(use(("send_receipt", {"transaction_id": 1}), ask), say("Aqui está o comprovante."))
    await engine.handle(text(10, "manda o comprovante do almoço"))
    answer, receipt, question = conversa.items[before:]
    assert (answer["text"], answer["standing"]) == ("Aqui está o comprovante.", None)
    assert (receipt["kind"], receipt["standing"]) == ("file", None) and receipt["text"].startswith("Comprovante do lançamento #1: ")
    assert question["text"] == "Quer o de outro lançamento?" and waiting(2).match(question["standing"])

    # An answer that settles the subject is one item, however long, with the line under it.
    llm.route('{"thread": 2}')
    long = "\n\n".join(f"Linha {n}: " + "gasto " * 150 for n in range(10))
    llm.queue(say(long))
    await engine.handle(text(11, "sim"))
    [last] = conversa.items[before + 3:]
    assert (last["text"], last["standing"]) == (long.strip(), "Assunto 2 resolvido.")


async def test_an_empty_answer_does_not_say_it_resolved_anything(engine, llm, conversa, ana):
    # A run that produced nothing to say, in a subject nheww had waited on: the apology is
    # sent, and does not call the subject resolved.
    await lunch_with_a_question(engine, llm)
    llm.route('{"thread": 1}')
    llm.queue(say(""))
    await engine.handle(text(11, "?"))
    assert (conversa.items[-1]["text"], conversa.items[-1]["standing"]) == (MSG_EMPTY, None) and len(conversa.notices) == 1


async def test_a_tapped_question_is_answered_where_it_stands(engine, llm, conversa, store, ana):
    # The model has nothing to say yet, only something to ask: the question is the only message.
    llm.queue(use(("ask_question", {"question": "Qual foi o valor?", "options": ["45", "54"]})))
    await engine.handle(text(30, "almocei fora"))
    [question] = conversa.items
    assert question["text"] == "Qual foi o valor?" and question["answers"] == 30 and waiting(1).match(question["standing"])

    # The tap marks the question, where it is in the conversa, with the answer: nheww no longer
    # waits. The answer settles the subject.
    llm.queue(say("⚠️ Informe também a forma de pagamento."))
    await engine.handle(tap(1, 0))
    [shown] = [i for i in await store.conversa() if i["id"] == question["id"]]
    assert (shown["question"]["status"], shown["question"]["answer"]) == ("answered", "45")
    last = conversa.items[-1]
    assert (last["text"], last["standing"]) == ("⚠️ Informe também a forma de pagamento.", "Assunto 1 resolvido.")


async def test_a_button_tap_continues_its_subject_and_resolves_it(engine, llm, conversa, ana):
    await lunch_with_a_question(engine, llm)
    llm.queue(use(("update_transaction", {"transaction_id": 1, "method": "pix"})), say("✅ Lançamento #1 atualizado."))
    await engine.handle(tap(1, 0))
    assert notices(conversa)[1:] == ["Assunto 1 resolvido."]

    # A tap on a button that no longer counts says nothing at all.
    await engine.handle(tap(1, 1))
    assert len(conversa.notices) == 2 and len(llm.requests) == 4  # the model was not called again


async def test_a_reply_decides_between_the_waiting_subject_and_a_new_one(engine, llm, conversa, store, db, ana):
    await lunch_with_a_question(engine, llm)
    question = conversa.sent[-1]

    # A reply to something that is not part of the waiting subject is a new subject, settled at
    # once (nothing said about it); subject 1 goes on waiting, and the router's model was not
    # asked.
    llm.queue(say("Esse lançamento é do Bruno."))
    elsewhere = await store.add_message(kind="notice", text="✅ Categoria Lanches renomeada para <b>Padaria</b>")
    await engine.handle(text(11, "de quem é esse?", reply_to=elsewhere))
    assert len(conversa.notices) == 1
    assert 'in reply to this quoted message:\n  | ✅ Categoria Lanches renomeada para Padaria' in llm.last_context
    assert "Pix ou cartão?" not in llm.last_context
    assert await db.fetchval("SELECT status FROM threads WHERE id = 1") == "open"

    # A reply to the question is the answer to it: subject 1 continues, and is resolved.
    llm.queue(use(("update_transaction", {"transaction_id": 1, "method": "pix"})), say("✅ Lançamento #1 atualizado."))
    await engine.handle(text(12, "pix", reply_to=question["id"]))
    assert notices(conversa)[1:] == ["Assunto 1 resolvido."]
    assert [tuple(r) for r in await db.fetch("SELECT route, routed_by, thread_id FROM inbox ORDER BY id")] == [
        ("new", "no-waiting-thread", 1), ("new", "reply-elsewhere", 2), ("continuation", "reply", 1),
    ]
    assert llm.routed == []

    # A reply to a message of a subject that is over is a new subject too. The model is
    # shown what was said, without the line under it.
    closed = conversa.sent[-1]
    llm.queue(say("Certo."))
    await engine.handle(text(13, "obrigada", reply_to=closed["id"]))
    assert '[Ana]\n| obrigada\n  in reply to this quoted message:\n  | ✅ Lançamento #1 atualizado.' in llm.last_context
    assert "Assunto" not in llm.last_context and len(conversa.notices) == 2


async def test_a_reply_to_any_message_of_a_waiting_subject_continues_it(engine, llm, conversa, db, ana):
    await lunch_with_a_question(engine, llm)
    first = conversa.items[0]  # the confirmation, not the question
    llm.queue(use(("update_transaction", {"transaction_id": 1, "method": "pix"})), say("✅ Lançamento #1 atualizado."))
    await engine.handle(text(11, "foi no pix", reply_to=first["id"]))
    assert await db.fetchval("SELECT count(*) FROM threads") == 1 and llm.routed == []
    assert notices(conversa)[1:] == ["Assunto 1 resolvido."]


async def test_a_forgotten_subject_is_announced_with_its_time_and_reason(engine, llm, conversa, store, settings, db, ana):
    await lunch_with_a_question(engine, llm)
    question = conversa.sent[-1]

    await engine.sweep()  # in time: nothing is said
    assert len(conversa.notices) == 1

    await db.execute("UPDATE threads SET waiting_until = ?1", ago(seconds=1))
    until = await until_of(db, settings, 1)
    await engine.sweep()
    gone = conversa.notices[-1]
    # It replies to the question nobody answered, whose options can no longer be tapped.
    assert (gone["person"], gone["reply_to"]) == (ana.id, question["id"])
    assert gone["text"] == f"⚠️ Assunto 1: {nobody_answered(until)}"
    assert (await store.get_question(1))["status"] == "expired"
    assert await db.fetchval("SELECT status FROM threads") == "expired"
    assert await db.fetchval("SELECT kind FROM messages ORDER BY id DESC LIMIT 1") == "notice"
    # What was recorded stays, as the notice says.
    assert await db.fetchval("SELECT status FROM transactions") == "confirmed"

    await engine.sweep()  # said once
    assert len(conversa.notices) == 2

    # The answer comes too late: it is a new subject, settled at once.
    llm.queue(say("Sobre qual lançamento?"))
    await engine.handle(text(11, "pix"))
    assert len(conversa.notices) == 2 and conversa.items[-1]["text"] == "Sobre qual lançamento?"


async def test_a_subject_forgotten_before_anything_was_recorded_says_that_nothing_was(engine, llm, conversa, store, settings, db, ana, bruno):
    # The message did not say where the lunch was. An entry needs that, so nheww asks before
    # recording: the question is the only thing said, and nothing is in the ledger.
    llm.queue(use(ASK_WHERE))
    await engine.handle(text(10, "paguei 45 no almoço"))
    [question] = conversa.items
    assert question["text"] == "Onde foi o almoço de R$ 45,00, Ana?" and waiting(1).match(question["standing"])
    assert question["options"] == ["Sabor Mineiro", "iFood"] and await store.find_transactions() == []

    # Nobody answers. The notice does not say that what was recorded stays: nothing was.
    await db.execute("UPDATE threads SET waiting_until = ?1", ago(seconds=1))
    until = await until_of(db, settings, 1)
    await engine.sweep()
    gone = conversa.notices[-1]
    assert (gone["person"], gone["reply_to"]) == (ana.id, question["id"])
    assert gone["text"] == f"⚠️ Assunto 1: {nothing_recorded(until)}"
    assert await store.find_transactions() == [] and conversa.done == []


async def test_a_subject_that_ends_badly_is_closed_without_being_called_resolved(engine, llm, conversa, settings, db, ana):
    # The model fails at once: the person gets the error, and nothing else.
    llm.queue(RuntimeError("model down"))
    await engine.handle(text(5, "quanto gastamos?"))
    assert conversa.to(ANA) == [MSG_ERROR]

    # The model fails on the answer to a question: the error does not call the subject resolved.
    await lunch_with_a_question(engine, llm)
    llm.route('{"thread": 2}')
    llm.queue(RuntimeError("model down"))
    await engine.handle(text(21, "pix"))
    assert conversa.to(ANA)[-1] == MSG_ERROR
    assert not any(line.endswith("resolvido.") for line in notices(conversa))

    # The same when the day's limit of runs is reached.
    settings.daily_run_limit = 1
    await engine.handle(text(22, "e ontem?"))
    assert conversa.to(ANA)[-1] == MSG_LIMIT and conversa.items[-1]["answers"] == 22
    assert await db.fetchval("SELECT count(*) FROM threads WHERE status = 'open'") == 0
    assert re.fullmatch(r"Assunto 2: aguardo sua resposta até \d{2}:\d{2}\.", notices(conversa)[0])
