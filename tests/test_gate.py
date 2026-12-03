"""The rules the program enforces by itself: who is let in, and what may be destroyed.

None of this depends on the model behaving. Where the model appears below, it is asking for
something it is not allowed to do on its own.
"""

from __future__ import annotations

from datetime import timedelta

from nheww.gate import (
    MSG_AUTH_CANCELLED,
    MSG_AUTH_CONFIRM,
    MSG_AUTH_KEY,
    MSG_AUTH_WRONG_KEY,
    MSG_BLOCKED,
    MSG_KEY_ACCEPTED,
    MSG_LOGIN,
    MSG_NAME_NEEDED,
    MSG_NAME_TAKEN,
    MSG_STRAY_KEY,
    MSG_WRONG_KEY,
)
from nheww.models import Attachment, Inbound
from tests.helpers import ANA, BRUNO, CARLA, KEY, ago, card, say, use

LUNCH = {
    "kind": "expense", "amount": 45, "date": "2026-12-01", "description": "Almoço",
    "category": "Restaurantes", "method": "pix", "counterparty": "Sabor Mineiro",
}
LUNCH_LINE = "Almoço (Sabor Mineiro) — R$ 45,00, Pix, Restaurantes"
DELETE = ("delete_transaction", {"transaction_id": 1, "reason": "lançado errado"})


def text(message_id: int, body: str, sender=CARLA, **extra) -> Inbound:
    return Inbound(chat_id=sender.telegram_id, sender=sender, message_id=message_id, text=body, **extra)


async def key_is_stored(db) -> bool:
    """Is the access key anywhere in what nheww keeps?"""
    return await db.fetchval(
        """
        SELECT EXISTS (SELECT 1 FROM inbox WHERE payload LIKE ?1)
            OR EXISTS (SELECT 1 FROM messages WHERE text LIKE ?1 OR quoted LIKE ?1)
            OR EXISTS (SELECT 1 FROM audit_log WHERE args LIKE ?1 OR result LIKE ?1)
            OR EXISTS (SELECT 1 FROM authorizations WHERE operations LIKE ?1)
            OR EXISTS (SELECT 1 FROM users WHERE name LIKE ?1)
        """,
        f"%{KEY}%",
    )


# --- login -------------------------------------------------------------------------------------------


async def test_a_new_person_is_asked_for_the_key_and_nothing_else_happens(engine, llm, transport, db):
    await engine.handle(text(1, "gastei 45 no almoço"))

    assert transport.sent == [{"id": 5000, "chat": 333, "text": MSG_LOGIN, "reply_to": None, "buttons": None}]
    # The person is on file, but not let in; what they wrote went nowhere.
    user = await db.fetchrow("SELECT telegram_id, chat_id, status, telegram_name, name FROM users")
    assert tuple(user) == (333, 333, "awaiting_key", "Carla Telegram", None)
    assert await db.fetchval("SELECT (SELECT count(*) FROM inbox) + (SELECT count(*) FROM threads)") == 0
    assert llm.requests == [] and llm.routed == []


async def test_login_takes_the_key_and_then_a_name(engine, llm, transport, store, db, ana):
    await engine.handle(text(1, "/start"))
    await engine.handle(text(2, "senha123"))
    await engine.handle(text(3, f"  {KEY} "))
    assert transport.to(333) == [MSG_LOGIN, MSG_WRONG_KEY, MSG_KEY_ACCEPTED]
    assert transport.deleted == [(333, 3)]  # the key does not stay in the chat
    assert (await store.get_user(333)).status == "awaiting_name"

    # With the key but without a name, still nothing is accepted.
    await engine.handle(text(4, "", attachments=[Attachment("image", "f1", "u1")]))
    assert transport.to(333)[-1] == MSG_NAME_NEEDED and llm.images == []

    await engine.handle(text(5, "Carla"))
    carla = await store.get_user(333)
    assert (carla.status, carla.name, carla.failed_keys) == ("active", "Carla", 0)
    assert transport.to(333)[-1].startswith("✅ Prazer, Carla. O seu cadastro está concluído.\n\nSou o <b>nheww</b>. Registro")
    assert transport.to(111) == ["<b>Carla</b>\n✅ Novo usuário cadastrado no nheww."]  # the others are told
    assert await db.fetchval("SELECT allowed_at IS NOT NULL FROM users WHERE id = ?1", carla.id)

    # Only now are her messages worked on.
    assert llm.requests == [] and await db.fetchval("SELECT count(*) FROM inbox") == 0
    llm.queue(say("Nenhum gasto registrado neste mês."))
    await engine.handle(text(6, "quanto gastamos?"))
    assert transport.to(333)[-1] == "Nenhum gasto registrado neste mês."
    assert "- Ana\n- Carla\n\nYou are talking to: Carla" in llm.last_context
    assert not await key_is_stored(db)


async def test_the_key_is_the_same_in_capitals_and_the_login_command_has_a_portuguese_name(engine, llm, transport, store, db, ana):
    # /entrar is /start in Portuguese: both ask for the key, and neither counts as a guess.
    await engine.handle(text(1, "/entrar"))
    await engine.handle(text(2, "/start"))
    assert transport.to(333) == [MSG_LOGIN, MSG_LOGIN] and (await store.get_user(333)).failed_keys == 0

    # A message that only contains the key is not the key.
    await engine.handle(text(3, f"a chave é {KEY}"))
    assert transport.to(333)[-1] == MSG_WRONG_KEY and transport.deleted == []

    # A phone writes the first letter of a message in capitals: it is the key all the same,
    # and is removed from the chat like any other way of writing it.
    await engine.handle(text(4, KEY.capitalize()))
    assert transport.to(333)[-1] == MSG_KEY_ACCEPTED and transport.deleted == [(333, 4)]
    await engine.handle(text(5, KEY.upper()))  # still the key, so it cannot be taken for a name
    assert transport.to(333)[-1] == MSG_NAME_NEEDED and transport.deleted == [(333, 4), (333, 5)]
    await engine.handle(text(6, "Carla"))
    assert (await store.get_user(333)).active

    # The same holds when the key authorizes an operation.
    llm.queue(use(("record_transaction", LUNCH)), say("✅ Gasto registrado com sucesso (#1)."), use(DELETE))
    await engine.handle(text(7, "paguei 45 no almoço, pix"))
    await engine.handle(text(8, "apaga o lançamento 1"))
    await engine.handle(text(9, KEY.upper()))
    assert transport.to(333)[-1] == MSG_AUTH_CONFIRM and transport.deleted[-1] == (333, 9)
    await engine.handle(text(10, "sim"))
    assert (await store.get_transaction(1))["status"] == "void"
    assert not await key_is_stored(db)


async def test_five_wrong_keys_block_the_person_for_an_hour(engine, transport, store, db):
    await engine.handle(text(1, "oi"))  # the first contact is not a guess
    for attempt in range(5):
        await engine.handle(text(2 + attempt, f"tentativa {attempt}"))
    assert transport.texts == [MSG_LOGIN, *[MSG_WRONG_KEY] * 4, MSG_BLOCKED]

    # Blocked means silence: even the right key is not looked at.
    await engine.handle(text(10, KEY))
    await engine.handle(text(11, "oi?"))
    assert len(transport.sent) == 6 and (await store.get_user(333)).status == "awaiting_key"

    # An hour later the count starts again.
    await db.execute("UPDATE users SET blocked_until = ?1", ago(seconds=1))
    await engine.handle(text(12, "outra tentativa"))
    await engine.handle(text(13, KEY))
    assert transport.texts[-2:] == [MSG_WRONG_KEY, MSG_KEY_ACCEPTED]
    assert (await store.get_user(333)).failed_keys == 0


async def test_the_name_must_be_usable_and_not_taken(engine, transport, store, ana):
    await engine.handle(text(1, KEY))  # the key as the very first message is accepted
    assert transport.texts == [MSG_KEY_ACCEPTED]

    for i, bad in enumerate(("/start", "A", "x" * 41, "12345", KEY)):
        await engine.handle(text(2 + i, bad))
    assert transport.to(333)[1:] == [MSG_NAME_NEEDED] * 5
    await engine.handle(text(10, "ana"))  # someone has it, whatever the letter case
    assert transport.to(333)[-1] == MSG_NAME_TAKEN
    assert (await store.get_user(333)).status == "awaiting_name"

    await engine.handle(text(11, "  Carla   Souza "))
    assert (await store.get_user(333)).name == "Carla Souza"


async def test_only_private_chats_are_listened_to(engine, llm, transport, db, ana):
    in_a_group = Inbound(chat_id=-1001, sender=ANA, message_id=1, text="gastei 10 no mercado")
    await engine.handle(in_a_group)
    await engine.handle(Inbound(chat_id=-1001, sender=CARLA, message_id=2, text=KEY))
    assert transport.sent == [] and llm.requests == []
    assert await db.fetchval("SELECT (SELECT count(*) FROM inbox) + (SELECT count(*) FROM users)") == 1  # Ana only


async def test_a_logged_in_person_gets_help_for_commands_and_never_queues_the_key(engine, llm, transport, db, ana):
    await engine.handle(text(1, "/ajuda", sender=ANA))
    assert "Excluir um lançamento exige a chave de acesso" in transport.texts[0]
    assert "Responda em até 10 minutos" in transport.texts[0]

    # The key typed with nothing to authorize is thrown away, not sent to the model.
    await engine.handle(text(2, KEY, sender=ANA))
    assert transport.texts[1] == MSG_STRAY_KEY and transport.deleted == [(111, 2)]

    # /start and /entrar are the way in. She is in already, and is told so before the help.
    for message_id, command in ((3, "/start"), (4, "/entrar"), (5, "/Entrar@nheww_bot")):
        await engine.handle(text(message_id, command, sender=ANA))
        assert transport.texts[-1].startswith("✅ Você já tem acesso, Ana.\n\nSou o <b>nheww</b>. Registro")
    assert transport.texts[0].startswith("Sou o <b>nheww</b>. Registro")  # /ajuda is the help alone
    # None of this opened a thread, went to the queue or reached the model.
    assert transport.notices == [] and llm.requests == []
    assert await db.fetchval("SELECT (SELECT count(*) FROM inbox) + (SELECT count(*) FROM threads)") == 0


# --- destructive operations --------------------------------------------------------------------------


async def recorded_lunch(engine, llm) -> None:
    llm.queue(use(("record_transaction", LUNCH)), say("✅ Gasto registrado com sucesso (#1)."))
    await engine.handle(text(10, "paguei 45 no almoço, pix", sender=ANA))


async def test_deleting_an_entry_takes_the_key_and_a_typed_yes(engine, llm, transport, store, db, ana, bruno):
    await recorded_lunch(engine, llm)

    # The model asks for the deletion. It gets no further turn: the program takes over.
    llm.queue(use(DELETE))
    await engine.handle(text(11, "apaga o lançamento 1", sender=ANA))
    assert len(llm.requests) == 3 and llm.script == []
    assert (await store.get_transaction(1))["status"] == "confirmed"  # nothing was deleted
    assert transport.to(111)[-1] == (
        f"⚠️ Operação destrutiva solicitada:\n• Excluir o lançamento #1: {LUNCH_LINE}, em 01/12/2026\n\n{MSG_AUTH_KEY}"
    )
    asked = await db.fetchrow("SELECT tool, ok, result FROM audit_log ORDER BY id DESC LIMIT 1")
    assert (asked["tool"], asked["ok"]) == ("delete_transaction", True) and "authorization_required" in asked["result"]
    assert tuple(await db.fetchrow("SELECT status, user_id FROM authorizations")) == ("awaiting_key", ana.id)

    # Step 1: the key. It is removed from the chat, and still nothing is deleted.
    await engine.handle(text(12, KEY, sender=ANA))
    assert transport.deleted == [(111, 12)] and transport.to(111)[-1] == MSG_AUTH_CONFIRM
    assert (await store.get_transaction(1))["status"] == "confirmed"

    # Step 2: a typed yes. Only now does the program delete, and it reports and tells the others.
    await engine.handle(text(13, "Sim", sender=ANA))
    assert (await store.get_transaction(1))["status"] == "void"
    assert transport.to(111)[-1] == f"✅ Lançamento #1 excluído: {LUNCH_LINE}"
    # Bruno is shown what was deleted as its card, like any other change to an entry.
    lunch = card("Sabor Mineiro", "R$ 45,00", "Restaurantes", "Pix", 1, date="01/12/2026")
    assert transport.raw_to(222)[-1] == f"<b>Ana</b>\n✅ Lançamento excluído: Almoço\n{lunch}"
    assert await db.fetchval("SELECT status FROM authorizations") == "executed"
    assert await db.fetchval("SELECT status FROM threads WHERE id = 2") == "cleared"
    done = await db.fetchrow("SELECT tool, ok, user_id FROM audit_log ORDER BY id DESC LIMIT 1")
    assert tuple(done) == ("delete_transaction (authorized)", True, ana.id)

    # The model took no part in the authorization, and the key was kept nowhere.
    assert len(llm.requests) == 3
    assert await db.fetchval("SELECT count(*) FROM inbox") == 2  # the key and the "sim" were never queued
    assert not await key_is_stored(db)


async def test_a_wrong_key_cancels_the_operation(engine, llm, transport, store, db, ana):
    await recorded_lunch(engine, llm)
    llm.queue(use(DELETE))
    await engine.handle(text(11, "apaga o lançamento 1", sender=ANA))

    await engine.handle(text(12, "sim", sender=ANA))  # a yes is not the key
    assert transport.texts[-1] == MSG_AUTH_WRONG_KEY
    assert await db.fetchval("SELECT status FROM authorizations") == "cancelled"
    assert (await store.get_transaction(1))["status"] == "confirmed"

    # It is over: the key now authorizes nothing, and messages go to the model again.
    await engine.handle(text(13, KEY, sender=ANA))
    assert transport.texts[-1] == MSG_STRAY_KEY
    llm.queue(say("Certo."))
    await engine.handle(text(14, "ok", sender=ANA))
    assert transport.texts[-1] == "Certo." and (await store.get_transaction(1))["status"] == "confirmed"


async def test_anything_but_yes_cancels_after_the_key(engine, llm, transport, store, db, ana):
    await recorded_lunch(engine, llm)
    for message_id, answer in ((20, "não"), (30, "simm"), (40, KEY)):
        llm.queue(use(DELETE))
        await engine.handle(text(message_id, "apaga o lançamento 1", sender=ANA))
        await engine.handle(text(message_id + 1, KEY, sender=ANA))
        await engine.handle(text(message_id + 2, answer, sender=ANA))
        assert transport.texts[-1] == MSG_AUTH_CANCELLED
    assert [r["status"] for r in await db.fetch("SELECT status FROM authorizations")] == ["cancelled"] * 3
    assert (await store.get_transaction(1))["status"] == "confirmed"

    # "Sim." with a full stop is still a yes.
    llm.queue(use(DELETE))
    await engine.handle(text(50, "apaga o lançamento 1", sender=ANA))
    await engine.handle(text(51, KEY, sender=ANA))
    await engine.handle(text(52, "Sim.", sender=ANA))
    assert (await store.get_transaction(1))["status"] == "void"


async def test_an_authorization_nobody_gives_expires_with_its_thread(engine, llm, transport, store, db, ana):
    await recorded_lunch(engine, llm)
    llm.queue(use(DELETE))
    await engine.handle(text(11, "apaga o lançamento 1", sender=ANA))
    assert await db.fetchval("SELECT expires_at FROM authorizations") - ago(seconds=0) <= timedelta(minutes=10)

    await db.execute("UPDATE authorizations SET expires_at = ?1", ago(seconds=1))
    await db.execute("UPDATE threads SET waiting_until = ?1 WHERE status = 'open'", ago(seconds=1))
    await engine.handle(text(12, KEY, sender=ANA))  # too late: there is nothing left to authorize
    assert transport.texts[-1] == MSG_STRAY_KEY
    await engine.sweep()
    assert await db.fetchval("SELECT status FROM authorizations") == "expired"
    assert (await store.get_transaction(1))["status"] == "confirmed"

    # A new request can be made afterwards.
    llm.queue(use(DELETE))
    await engine.handle(text(13, "apaga o lançamento 1", sender=ANA))
    assert MSG_AUTH_KEY in transport.texts[-1]


async def test_merging_categories_and_forgetting_a_note_are_authorized_together(engine, llm, transport, store, db, ana):
    llm.queue(
        use(
            ("record_transaction", LUNCH | {"category": "Restaurante"}),
            ("record_transaction", LUNCH | {"amount": 60, "category": "Restaurantes"}),
            ("remember", {"text": "Almoço é sempre no Pix"}),
        ),
        say("✅ 2 gastos registrados com sucesso (#1, #2)."),
    )
    await engine.handle(text(10, "almoços de ontem", sender=ANA))

    # Both requests of one turn become one authorization.
    llm.queue(use(("merge_categories", {"source": "restaurante", "target": "Restaurantes"}), ("forget", {"note_id": 1})))
    await engine.handle(text(11, "junta as categorias e esquece a nota", sender=ANA))
    assert transport.texts[-1] == (
        "⚠️ Operação destrutiva solicitada:\n"
        "• Incorporar a categoria Restaurante (1 lançamentos) à categoria Restaurantes; a categoria Restaurante deixa de existir\n"
        f"• Apagar a nota de memória: Almoço é sempre no Pix\n\n{MSG_AUTH_KEY}"
    )
    assert len(await store.list_categories()) == 2 and len(await store.list_notes()) == 1

    await engine.handle(text(12, KEY, sender=ANA))
    await engine.handle(text(13, "sim", sender=ANA))
    assert transport.texts[-1] == (
        "✅ Categoria Restaurante incorporada a Restaurantes (1 lançamentos)\n"
        "✅ Nota de memória apagada: Almoço é sempre no Pix"
    )
    assert [c["name"] for c in await store.list_categories()] == ["Restaurantes"]
    assert await store.list_notes() == []


async def test_what_was_saved_in_the_same_turn_is_reported_before_the_authorization(engine, llm, transport, store, ana):
    await recorded_lunch(engine, llm)
    uber = {"kind": "expense", "amount": 30, "description": "Uber", "category": "Transporte", "method": "credit_card", "counterparty": "Uber"}
    # The model also tries to ask something: that question would compete with the key, so it is dropped.
    llm.queue(use(("record_transaction", uber), DELETE, ("ask_question", {"question": "Tem certeza?", "options": ["Sim", "Não"]})))
    await engine.handle(text(11, "gastei 30 de uber no crédito e apaga o almoço", sender=ANA))

    # The model wrote nothing: the entry is shown all the same, as its card under a fixed line.
    saved, prompt = transport.texts[-2:]
    assert saved == "✅ Registrei o lançamento."
    assert transport.cards[-1]["text"] == card("Uber", "R$ 30,00", "Transporte", "Crédito", 2)
    assert prompt.startswith("⚠️ Operação destrutiva solicitada:")
    assert await store.open_questions() == [] and "Tem certeza?" not in transport.texts


async def test_an_authorized_operation_whose_target_is_gone_says_so(engine, llm, transport, store, db, ana, bruno):
    await recorded_lunch(engine, llm)
    llm.queue(use(DELETE))
    await engine.handle(text(11, "apaga o lançamento 1", sender=ANA))
    await store.set_transaction_status(1, "void")  # someone else got there first

    await engine.handle(text(12, KEY, sender=ANA))
    await engine.handle(text(13, "sim", sender=ANA))
    assert transport.to(111)[-1] == f"❌ Não foi possível executar: Excluir o lançamento #1: {LUNCH_LINE}, em 01/12/2026"
    assert "excluído" not in transport.to(222)[-1]  # nothing happened, so nobody else is told
    assert await db.fetchval("SELECT ok FROM audit_log ORDER BY id DESC LIMIT 1") == 0


async def test_a_second_request_waits_for_the_first_to_be_decided(engine, llm, transport, store, db, ana):
    await recorded_lunch(engine, llm)
    llm.queue(use(DELETE))
    await engine.handle(text(11, "apaga o lançamento 1", sender=ANA))

    # A message that was already in the queue when the authorization was asked for.
    await store.enqueue(ana.id, 111, 12, text(12, "apaga o 1 logo", sender=ANA).payload())
    llm.queue(use(DELETE), say("⚠️ Há uma operação aguardando autorização."))
    await engine.drain()
    assert "already has another operation waiting" in llm.tool_results()[0]["error"]
    assert await db.fetchval("SELECT count(*) FROM authorizations") == 1


async def test_a_scheduled_task_cannot_destroy_anything(engine, llm, transport, store, ana):
    await recorded_lunch(engine, llm)
    llm.queue(use(DELETE), say("Resumo da semana."))
    await engine.run_task("Scheduled task: send the summary of last week.")
    assert "A scheduled task cannot delete" in llm.tool_results()[0]["error"]
    assert (await store.get_transaction(1))["status"] == "confirmed" and transport.texts[-1] == "Resumo da semana."


async def test_buttons_of_other_threads_still_work_while_an_authorization_waits(engine, llm, transport, store, db, ana):
    llm.queue(
        use(("record_transaction", LUNCH | {"method": "unknown"}), ("ask_question", {"question": "Pix ou cartão?", "options": ["Pix", "Cartão"]})),
        say("✅ Gasto registrado com sucesso (#1)."),
    )
    await engine.handle(text(10, "paguei 45 no almoço", sender=ANA))
    uber = {"kind": "expense", "amount": 30, "description": "Uber", "category": "Transporte", "counterparty": "Uber"}
    llm.route('{"thread": null}')
    llm.queue(use(("record_transaction", uber)), say("✅ Gasto registrado com sucesso (#2)."))
    await engine.handle(text(11, "gastei 30 de uber", sender=ANA))
    llm.route('{"thread": null}')
    llm.queue(use(("delete_transaction", {"transaction_id": 2, "reason": "engano"})))
    await engine.handle(text(12, "apaga o uber", sender=ANA))

    # The router was never offered the thread that waits for the key.
    assert all("[3]" not in asked for asked in llm.routed)
    llm.queue(use(("update_transaction", {"transaction_id": 1, "method": "pix"})), say("✅ Lançamento #1 atualizado."))
    await engine.handle(Inbound(chat_id=111, sender=ANA, button=(1, 0)))
    assert (await store.get_transaction(1))["method"] == "pix"
    assert await db.fetchval("SELECT status FROM authorizations") == "awaiting_key"

    await engine.handle(text(13, KEY, sender=ANA))
    await engine.handle(text(14, "sim", sender=ANA))
    assert (await store.get_transaction(2))["status"] == "void"


async def test_one_person_cannot_answer_for_another(engine, llm, transport, store, db, ana, bruno):
    await recorded_lunch(engine, llm)
    llm.queue(use(DELETE))
    await engine.handle(text(11, "apaga o lançamento 1", sender=ANA))

    # Bruno knows the key too, but the request is Ana's: his key authorizes nothing.
    await engine.handle(text(20, KEY, sender=BRUNO))
    assert transport.to(222)[-1] == MSG_STRAY_KEY
    assert await db.fetchval("SELECT status FROM authorizations") == "awaiting_key"
