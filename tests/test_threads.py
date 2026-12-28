"""What a person is told about their subjects (threads), and when.

A subject settled in one message says nothing about itself. When nheww waits for the person
(a question, the key, the "sim"), the last message it sends says until when, with the subject's
number: "Assunto 3: aguardo sua resposta até 21:40.". When a subject nheww had waited on is then
settled, the last message says so: "Assunto 3 resolvido.". A subject nobody came back to is
forgotten with a message of its own, at the time it gave.

The transport of the tests takes the line out of the messages (`sent`) and lists it in
`notices`; `raw` is the messages as they went out, and `everything` what a person reads from
top to bottom."""

from __future__ import annotations

import re

from nheww.engine import (
    MSG_EMPTY,
    MSG_ERROR,
    MSG_LIMIT,
    framed,
    thread_expired,
    thread_resolved,
    thread_waiting,
    unframed,
)
from nheww.gate import MSG_AUTH_CANCELLED, MSG_AUTH_CONFIRM, MSG_AUTH_KEY
from nheww.models import Attachment, Inbound
from tests.helpers import ANA, BRUNO, KEY, ago, say, use, waiting

LUNCH = {
    "kind": "expense", "amount": 45, "date": "2026-12-01", "description": "Almoço",
    "category": "Restaurantes", "method": "unknown", "counterparty": "Sabor Mineiro",
}
ASK_METHOD = ("ask_question", {"question": "Pix ou cartão?", "options": ["Pix", "Cartão"], "transaction_id": 1})
ASK_WHERE = ("ask_question", {"question": "Onde foi o almoço de R$ 45,00, Ana?", "options": ["Sabor Mineiro", "iFood"]})
DELETE = ("delete_transaction", {"transaction_id": 1, "reason": "lançado errado"})


def nobody_answered(until: str) -> str:
    return f"não recebi resposta até {until}. O que já registrei permanece."


def nothing_recorded(until: str) -> str:
    return f"não recebi resposta até {until} e nenhum lançamento foi registrado. Quando puder, envie a mensagem novamente."


def not_authorized(until: str) -> str:
    return f"não recebi a autorização até {until} e cancelei a operação."


def text(message_id: int, body: str, sender=ANA, **extra) -> Inbound:
    return Inbound(chat_id=sender.telegram_id, sender=sender, message_id=message_id, text=body, **extra)


def tap(question_id: int, option: int, sender=ANA) -> Inbound:
    return Inbound(chat_id=sender.telegram_id, sender=sender, button=(question_id, option))


def notices(transport) -> list[str]:
    return [m["text"] for m in transport.notices]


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
    assert thread_expired(7, "21:40", authorization=False) == f"⚠️ Assunto 7: {nobody_answered('21:40')}"
    assert thread_expired(7, "21:40", authorization=True) == f"⚠️ Assunto 7: {not_authorized('21:40')}"
    # A question asked before recording leaves nothing behind: the person is told so.
    assert thread_expired(7, "21:40", authorization=False, recorded=False) == f"⚠️ Assunto 7: {nothing_recorded('21:40')}"
    # No "#": that is how entries of the ledger are written, and a subject is not an entry.
    assert "#" not in thread_waiting(7, "21:40") + thread_resolved(7) + thread_expired(7, "21:40", False)


def test_the_line_goes_under_what_is_said_and_comes_off_a_quote():
    assert framed("Pix ou cartão?", 7, until="21:40") == "Pix ou cartão?\n\n<i>Assunto 7: aguardo sua resposta até 21:40.</i>"
    assert framed("✅ Feito.", 7, resolved=True) == "✅ Feito.\n\n<i>Assunto 7 resolvido.</i>"
    assert framed("De nada.", 7) == "De nada."

    # Telegram quotes a message as plain text. What is kept of a quote is what was said.
    assert unframed("Pix ou cartão?\n\nAssunto 7: aguardo sua resposta até 21:40.") == "Pix ou cartão?"
    assert unframed("✅ Feito.\n\nAssunto 12 resolvido.") == "✅ Feito."
    assert unframed("Bruno\n✅ Lançamento #7 registrado") == "Bruno\n✅ Lançamento #7 registrado"
    assert unframed("o Assunto 7 resolvido. foi rápido") == "o Assunto 7 resolvido. foi rápido"
    assert unframed(None) is None and unframed("") is None


async def test_a_subject_settled_in_one_message_says_nothing_about_itself(engine, llm, transport, db, ana, bruno):
    llm.queue(say("Nenhum gasto registrado neste mês."))
    await engine.handle(text(10, "quanto gastamos?"))

    # One message, under the message it answers, and nothing else.
    [only] = transport.raw
    assert (only["chat"], only["reply_to"]) == (111, 10)
    assert only["text"] == "Nenhum gasto registrado neste mês." and transport.notices == []
    assert transport.to(222) == [] and await db.fetchval("SELECT status FROM threads") == "cleared"
    kept = await db.fetch("SELECT direction, kind, text, tg_message_id FROM messages WHERE direction = 'out'")
    assert [tuple(r) for r in kept] == [("out", "text", "Nenhum gasto registrado neste mês.", only["id"])]

    # The same for anyone, and nobody hears about another person's subjects.
    llm.queue(say("Certo."))
    await engine.handle(text(20, "obrigado", sender=BRUNO))
    assert transport.raw_to(222) == ["Certo."] and len(transport.raw_to(111)) == 1


async def test_nothing_is_said_before_there_is_something_to_say(engine, llm, transport, ana):
    seen: list[list[str]] = []

    async def respond(_messages):
        seen.append(transport.raw_to(111))
        return say("Certo.")

    llm.respond = respond
    await engine.handle(text(10, "quanto gastamos?"))
    assert seen == [[]] and transport.raw_to(111) == ["Certo."]
    # The model reads the conversation, not the lines about it.
    assert "Assunto" not in llm.last_context


async def test_a_subject_that_waits_says_until_when_and_its_continuation_says_it_is_resolved(engine, llm, transport, settings, db, ana):
    await lunch_with_a_question(engine, llm)
    # nheww asked something: the question, the last message, says until when it waits, and that
    # time is the one the thread is given. The confirmation above it says nothing.
    confirmation, question = transport.raw
    assert confirmation["text"].startswith("✅ Gasto registrado com sucesso (#1).\n\n• Pago a: ")
    assert "Assunto" not in confirmation["text"]
    until = await until_of(db, settings, 1)
    assert question["text"] == f"Pix ou cartão?\n\n<i>Assunto 1: aguardo sua resposta até {until}.</i>" and question["buttons"]
    assert notices(transport) == [f"Assunto 1: aguardo sua resposta até {until}."]
    assert await db.fetchval("SELECT status FROM threads") == "open"

    # The answer continues that subject; it is settled, and the last message says so. The
    # model saw none of those lines.
    llm.route('{"thread": 1}')
    llm.queue(use(("update_transaction", {"transaction_id": 1, "method": "pix"})), say("✅ Lançamento #1 atualizado."))
    await engine.handle(text(11, "pix"))
    last = transport.raw[-1]["text"]
    assert last.startswith("✅ Lançamento #1 atualizado.\n\n• Pago a: ") and last.endswith("\n\n<i>Assunto 1 resolvido.</i>")
    assert notices(transport)[1:] == ["Assunto 1 resolvido."]
    assert "[nheww] ✅ Gasto registrado com sucesso (#1)." in llm.last_context and "Assunto" not in llm.last_context


async def test_the_line_goes_in_whatever_is_sent_last(engine, llm, transport, db, ana):
    transport.files["f1"] = b"\xff\xd8jpeg"
    llm.queue(use(("record_transaction", LUNCH | {"receipt": 1})), say("✅ Registrei o almoço, Ana."))
    await engine.handle(text(9, "", attachments=[Attachment("image", "f1", "u1")]))
    before = len(transport.raw)

    # Text, then a receipt, then the question: only the question, the last, says nheww waits.
    ask = ("ask_question", {"question": "Quer o de outro lançamento?", "options": ["Sim", "Não"]})
    llm.queue(use(("send_receipt", {"transaction_id": 1}), ask), say("Aqui está o comprovante."))
    await engine.handle(text(10, "manda o comprovante do almoço"))
    answer, receipt, question = transport.raw[before:]
    assert answer["text"] == "Aqui está o comprovante."
    assert receipt["text"].startswith("Comprovante do lançamento #1: ") and "Assunto" not in receipt["text"] and receipt["file"] == "f1"
    said, line = question["text"].split("\n\n")
    assert said == "Quer o de outro lançamento?" and line.startswith("<i>") and waiting(2).match(line[3:-4])
    assert await db.fetchval("SELECT text FROM messages WHERE kind = 'file'") == receipt["text"]

    # A long answer that settles the subject goes out in parts: the line is in the last one.
    llm.route('{"thread": 2}')
    llm.queue(say("\n\n".join(f"Linha {n}: " + "gasto " * 150 for n in range(10))))
    await engine.handle(text(11, "sim"))
    parts = transport.raw[before + 3:]
    assert len(parts) > 1 and all(len(part["text"]) <= 4096 for part in parts)
    assert all("Assunto" not in part["text"] for part in parts[:-1])
    assert parts[-1]["text"].endswith("\n\n<i>Assunto 2 resolvido.</i>")


async def test_an_empty_answer_does_not_say_it_resolved_anything(engine, llm, transport, ana):
    # A run that produced nothing to say, in a subject nheww had waited on: the apology is
    # sent, and does not call the subject resolved.
    await lunch_with_a_question(engine, llm)
    llm.route('{"thread": 1}')
    llm.queue(say(""))
    await engine.handle(text(11, "?"))
    assert transport.raw[-1]["text"] == MSG_EMPTY and len(transport.notices) == 1


async def test_a_tapped_question_loses_its_waiting_line(engine, llm, transport, ana):
    # The model has nothing to say yet, only something to ask: the question is the only message.
    llm.queue(use(("ask_question", {"question": "Qual foi o valor?", "options": ["45", "54"]})))
    await engine.handle(text(30, "almocei fora"))
    [question] = transport.raw
    said, line = question["text"].split("\n\n")
    assert said == "Qual foi o valor?" and question["reply_to"] == 30 and waiting(1).match(line[3:-4])

    # Tapping a button rewrites the question with the answer in place of the buttons and of the
    # line: nheww no longer waits. The answer settles the subject.
    llm.queue(say("⚠️ Informe também a forma de pagamento."))
    await engine.handle(tap(1, 0))
    assert transport.edits == [(question["id"], "Qual foi o valor?\n\n✅ <b>45</b>")]
    assert transport.raw[-1]["text"] == "⚠️ Informe também a forma de pagamento.\n\n<i>Assunto 1 resolvido.</i>"


async def test_a_button_tap_continues_its_subject_and_resolves_it(engine, llm, transport, ana):
    await lunch_with_a_question(engine, llm)
    llm.queue(use(("update_transaction", {"transaction_id": 1, "method": "pix"})), say("✅ Lançamento #1 atualizado."))
    await engine.handle(tap(1, 0))
    assert notices(transport)[1:] == ["Assunto 1 resolvido."]

    # A tap on a button that no longer counts says nothing at all.
    await engine.handle(tap(1, 1))
    assert len(transport.notices) == 2 and len(llm.requests) == 4  # the model was not called again


async def test_a_reply_decides_between_the_waiting_subject_and_a_new_one(engine, llm, transport, db, ana):
    await lunch_with_a_question(engine, llm)
    question = transport.sent[-1]

    # A reply to something that is not part of the waiting subject is a new subject, settled at
    # once (nothing said about it); subject 1 goes on waiting, and the router's model was not
    # asked.
    llm.queue(say("Esse lançamento é do Bruno."))
    await engine.handle(text(11, "de quem é esse?", reply_to_message_id=4321, quoted="Bruno\n✅ Lançamento #7 registrado"))
    assert len(transport.notices) == 1
    assert 'in reply to this quoted message: """Bruno\n✅ Lançamento #7 registrado"""' in llm.last_context
    assert "Pix ou cartão?" not in llm.last_context
    assert await db.fetchval("SELECT status FROM threads WHERE id = 1") == "open"

    # A reply to the question is the answer to it: subject 1 continues, and is resolved.
    llm.queue(use(("update_transaction", {"transaction_id": 1, "method": "pix"})), say("✅ Lançamento #1 atualizado."))
    await engine.handle(text(12, "pix", reply_to_message_id=question["id"], quoted="Pix ou cartão?\n\nAssunto 1: aguardo sua resposta até 21:40."))
    assert notices(transport)[1:] == ["Assunto 1 resolvido."]
    assert [tuple(r) for r in await db.fetch("SELECT route, routed_by, thread_id FROM inbox ORDER BY id")] == [
        ("new", "no-waiting-thread", 1), ("new", "reply-elsewhere", 2), ("continuation", "reply", 1),
    ]
    assert llm.routed == []

    # A reply to a message of a subject that is over is a new subject too. Telegram quotes that
    # message with its line; the model is shown only what was said.
    closed = transport.raw[-1]
    llm.queue(say("Certo."))
    await engine.handle(text(13, "obrigada", reply_to_message_id=closed["id"], quoted="✅ Lançamento #1 atualizado.\n\nAssunto 1 resolvido."))
    assert '[Ana] obrigada\n  in reply to this quoted message: """✅ Lançamento #1 atualizado."""' in llm.last_context
    assert "Assunto" not in llm.last_context and len(transport.notices) == 2


async def test_a_reply_to_any_message_of_a_waiting_subject_continues_it(engine, llm, transport, db, ana):
    await lunch_with_a_question(engine, llm)
    first = transport.raw[0]  # the confirmation, not the question
    llm.queue(use(("update_transaction", {"transaction_id": 1, "method": "pix"})), say("✅ Lançamento #1 atualizado."))
    await engine.handle(text(11, "foi no pix", reply_to_message_id=first["id"], quoted="✅ Gasto registrado com sucesso (#1)."))
    assert await db.fetchval("SELECT count(*) FROM threads") == 1 and llm.routed == []
    assert notices(transport)[1:] == ["Assunto 1 resolvido."]


async def test_a_forgotten_subject_is_announced_with_its_time_and_reason(engine, llm, transport, settings, db, ana):
    await lunch_with_a_question(engine, llm)
    question = transport.sent[-1]

    await engine.sweep()  # in time: nothing is said
    assert len(transport.notices) == 1

    await db.execute("UPDATE threads SET waiting_until = ?1", ago(seconds=1))
    until = await until_of(db, settings, 1)
    await engine.sweep()
    gone = transport.notices[-1]
    # It goes under the question nobody answered, whose buttons are taken away.
    assert (gone["chat"], gone["reply_to"]) == (111, question["id"])
    assert gone["text"] == f"⚠️ Assunto 1: {nobody_answered(until)}"
    assert transport.cleared == [question["id"]]
    assert await db.fetchval("SELECT status FROM threads") == "expired"
    assert await db.fetchval("SELECT kind FROM messages ORDER BY id DESC LIMIT 1") == "notice"
    # What was recorded stays, as the notice says.
    assert await db.fetchval("SELECT status FROM transactions") == "confirmed"

    await engine.sweep()  # said once
    assert len(transport.notices) == 2

    # The answer comes too late: it is a new subject, settled at once.
    llm.queue(say("Sobre qual lançamento?"))
    await engine.handle(text(11, "pix"))
    assert len(transport.notices) == 2 and transport.raw[-1]["text"] == "Sobre qual lançamento?"


async def test_a_subject_forgotten_before_anything_was_recorded_says_that_nothing_was(engine, llm, transport, store, settings, db, ana, bruno):
    # The message did not say where the lunch was. An entry needs that, so nheww asks before
    # recording: the question is the only thing said, and nothing is in the ledger.
    llm.queue(use(ASK_WHERE))
    await engine.handle(text(10, "paguei 45 no almoço"))
    [question] = transport.raw
    assert question["text"].startswith("Onde foi o almoço de R$ 45,00, Ana?\n\n<i>Assunto 1: aguardo sua resposta até ")
    assert [label for label, _ in question["buttons"]] == ["Sabor Mineiro", "iFood"]
    assert await store.find_transactions() == [] and transport.to(222) == []

    # Nobody answers. The notice does not say that what was recorded stays: nothing was.
    await db.execute("UPDATE threads SET waiting_until = ?1", ago(seconds=1))
    until = await until_of(db, settings, 1)
    await engine.sweep()
    gone = transport.notices[-1]
    assert (gone["chat"], gone["reply_to"]) == (111, question["id"])
    assert gone["text"] == f"⚠️ Assunto 1: {nothing_recorded(until)}"
    assert await store.find_transactions() == [] and transport.to(222) == []


async def test_an_authorization_waits_twice_and_its_result_resolves_the_subject(engine, llm, transport, store, settings, db, ana):
    llm.queue(use(("record_transaction", LUNCH)), say("✅ Gasto registrado com sucesso (#1)."), use(DELETE))
    await engine.handle(text(10, "paguei 45 no almoço"))
    await engine.handle(text(11, "apaga o lançamento 1"))

    # The request for the key says until when nheww waits for it: the time the thread and the
    # request are given.
    request = transport.raw[-1]["text"]
    until = await until_of(db, settings, 2)
    assert request.startswith("⚠️ Operação destrutiva solicitada:")
    assert request.endswith(f"{MSG_AUTH_KEY}\n\n<i>Assunto 2: aguardo sua resposta até {until}.</i>")
    expires = await db.fetchval("SELECT expires_at FROM authorizations")
    assert f"{expires.astimezone(settings.tz):%H:%M}" == until

    # The key: now nheww waits for the "sim", with a fresh time.
    await engine.handle(text(12, KEY))
    assert transport.raw[-1]["text"].startswith(MSG_AUTH_CONFIRM + "\n\n<i>Assunto 2: aguardo sua resposta até ")
    assert [waiting(2).match(line) is not None for line in notices(transport)] == [True, True]

    # The result is the last thing said in it, and says that the subject is resolved.
    await engine.handle(text(13, "sim"))
    assert transport.raw[-1]["text"] == "✅ Lançamento #1 excluído: Almoço (Sabor Mineiro) — R$ 45,00, Restaurantes\n\n<i>Assunto 2 resolvido.</i>"
    assert (await store.get_transaction(1))["status"] == "void"
    assert await store.first_reply(2) == transport.raw[-3]["id"]


async def test_an_authorization_that_is_refused_resolves_its_subject(engine, llm, transport, store, ana):
    llm.queue(use(("record_transaction", LUNCH)), say("✅ Gasto registrado com sucesso (#1)."), use(DELETE))
    await engine.handle(text(10, "paguei 45 no almoço"))
    await engine.handle(text(11, "apaga o lançamento 1"))
    await engine.handle(text(12, KEY))
    await engine.handle(text(13, "não"))
    assert transport.all_to(111)[-2:] == [MSG_AUTH_CANCELLED, "Assunto 2 resolvido."]
    assert (await store.get_transaction(1))["status"] == "confirmed"


async def test_an_authorization_nobody_gives_is_announced_as_cancelled(engine, llm, transport, store, settings, db, ana):
    llm.queue(use(("record_transaction", LUNCH)), say("✅ Gasto registrado com sucesso (#1)."), use(DELETE))
    await engine.handle(text(10, "paguei 45 no almoço"))
    await engine.handle(text(11, "apaga o lançamento 1"))
    assert MSG_AUTH_KEY in transport.texts[-1]

    await db.execute("UPDATE authorizations SET expires_at = ?1", ago(seconds=1))
    await db.execute("UPDATE threads SET waiting_until = ?1 WHERE status = 'open'", ago(seconds=1))
    until = await until_of(db, settings, 2)
    await engine.sweep()
    assert transport.notices[-1]["text"] == f"⚠️ Assunto 2: {not_authorized(until)}"
    assert (await store.get_transaction(1))["status"] == "confirmed"
    assert await db.fetchval("SELECT status FROM authorizations") == "expired"


async def test_a_subject_that_ends_badly_is_closed_without_being_called_resolved(engine, llm, transport, settings, db, ana):
    # The model fails at once: the person gets the error, and nothing else.
    llm.queue(RuntimeError("model down"))
    await engine.handle(text(5, "quanto gastamos?"))
    assert transport.raw_to(111) == [MSG_ERROR]

    # The model fails on the answer to a question: the error does not call the subject resolved.
    await lunch_with_a_question(engine, llm)
    llm.route('{"thread": 2}')
    llm.queue(RuntimeError("model down"))
    await engine.handle(text(21, "pix"))
    assert transport.raw_to(111)[-1] == MSG_ERROR
    assert not any(line.endswith("resolvido.") for line in notices(transport))

    # The same when the day's limit of runs is reached.
    settings.daily_run_limit = 1
    await engine.handle(text(22, "e ontem?"))
    assert transport.raw_to(111)[-1] == MSG_LIMIT and transport.raw[-1]["reply_to"] == 22
    assert await db.fetchval("SELECT count(*) FROM threads WHERE status = 'open'") == 0
    assert re.fullmatch(r"Assunto 2: aguardo sua resposta até \d{2}:\d{2}\.", notices(transport)[0])
