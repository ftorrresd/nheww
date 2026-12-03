import datetime as dt
from decimal import Decimal

import pytest

from nheww.models import Inbound
from nheww.store import StoreError
from tests.helpers import ANA, BRUNO, CARLA, ago, let_in, wall_clock

NOW = dt.datetime.now(dt.UTC)
SOON, PAST = NOW + dt.timedelta(minutes=10), NOW - dt.timedelta(seconds=1)


async def _tx(store, description="Padaria Pão Quente", amount="12.50", day=1, **extra):
    category, _, _ = await store.resolve_category(extra.pop("category", "Alimentação"), None)
    extra.setdefault("occurred_at", dt.datetime(2026, 11, day, 12, 40, tzinfo=store.tz))
    extra.setdefault("counterparty", "Padaria Pão Quente")  # there is no entry without one
    return await store.insert_transaction(
        kind="expense", amount=Decimal(amount), currency="BRL",
        description=description, method="pix", category_id=category, **extra,
    )


async def test_a_person_is_met_then_let_in_by_key_and_name(store, db):
    assert await store.get_user(333) is None
    carla = await store.meet_user(CARLA, 333)
    assert (carla.status, carla.active, carla.name, carla.chat_id) == ("awaiting_key", False, None, 333)
    assert await store.active_users() == []

    # Meeting again changes nothing about where the person stands.
    assert (await store.meet_user(CARLA, 333)).id == carla.id
    # A name cannot be set before the key was accepted.
    assert await store.activate_user(carla.id, "Carla") is None
    await store.accept_key(carla.id)
    assert (await store.get_user(333)).status == "awaiting_name"
    active = await store.activate_user(carla.id, "Carla")
    assert (active.status, active.active, active.name) == ("active", True, "Carla")
    assert [u.name for u in await store.active_users()] == ["Carla"]
    assert (await store.user_by_id(carla.id)).telegram_id == 333

    # Names are unique whatever the letter case; the second person stays where they were.
    bruno = await store.meet_user(BRUNO, 222)
    await store.accept_key(bruno.id)
    assert await store.activate_user(bruno.id, "CARLA") is None
    assert (await store.get_user(222)).status == "awaiting_name"


async def test_wrong_keys_are_counted_and_cleared(store):
    carla = await store.meet_user(CARLA, 333)
    await store.wrong_key(carla.id, None)
    await store.wrong_key(carla.id, SOON)
    blocked = await store.get_user(333)
    assert (blocked.failed_keys, blocked.blocked_until) == (2, SOON)
    await store.unblock(carla.id)
    assert ((await store.get_user(333)).failed_keys, (await store.get_user(333)).blocked_until) == (0, None)
    await store.wrong_key(carla.id, None)
    await store.accept_key(carla.id)
    assert (await store.get_user(333)).failed_keys == 0


async def test_categories_are_matched_ignoring_case_and_accents(store):
    first = await store.resolve_category("Alimentação", "comida em geral")
    again = await store.resolve_category("  alimentacao ", "outra descrição")
    assert first[2] is True and again[2] is False
    assert again[:2] == first[:2]  # same row, original spelling kept
    assert [c["name"] for c in await store.list_categories()] == ["Alimentação"]
    assert await store.get_category("ALIMENTACAO") == {"name": "Alimentação", "entries": 0}
    assert await store.get_category("Lazer") is None


async def test_merging_categories_moves_their_transactions(store):
    await _tx(store, category="Restaurante")
    await _tx(store, category="Restaurantes", day=2)
    result = await store.merge_categories("restaurante", "Restaurantes")
    assert result == {"moved": 1, "into": "Restaurantes", "removed": "Restaurante"}
    assert await store.list_categories() == [{"name": "Restaurantes", "description": None, "uses": 2}]


async def test_renaming_onto_an_existing_category_is_refused(store):
    await store.resolve_category("Mercado", None)
    await store.resolve_category("Feira", None)
    with pytest.raises(StoreError, match="merge_categories"):
        await store.rename_category("Feira", "mercado", None)
    assert (await store.rename_category("Feira", "Hortifruti", None)) == {"name": "Hortifruti"}


async def test_duplicates_are_found_around_the_same_day(store):
    tx = await _tx(store, day=10)
    found = await store.find_duplicates("expense", Decimal("12.50"), dt.date(2026, 11, 11))
    assert [t["id"] for t in found] == [tx["id"]]
    assert await store.find_duplicates("expense", Decimal("12.50"), dt.date(2026, 11, 13)) == []
    assert await store.find_duplicates("income", Decimal("12.50"), dt.date(2026, 11, 10)) == []
    await store.set_transaction_status(tx["id"], "void")
    assert await store.find_duplicates("expense", Decimal("12.50"), dt.date(2026, 11, 10)) == []


async def test_search_ignores_accents_and_follows_edits(store):
    tx = await _tx(store, counterparty="Açougue do Zé")
    assert [t["id"] for t in await store.find_transactions(text="acougue")] == [tx["id"]]
    assert [t["id"] for t in await store.find_transactions(text="PÃO")] == [tx["id"]]
    await store.update_transaction(tx["id"], {"description": "Farmácia"})
    assert await store.find_transactions(text="pão") == []
    assert [t["id"] for t in await store.find_transactions(text="farmacia")] == [tx["id"]]


async def test_entries_carry_who_paid_and_can_be_found_by_person(store, db):
    ana, bruno = await let_in(store, ANA, "Ana"), await let_in(store, BRUNO, "Bruno")
    hers = await _tx(store, user_id=ana.id, created_by=ana.id)
    his = await _tx(store, "Gasolina", day=2, user_id=bruno.id, created_by=ana.id)  # Ana reported Bruno's
    assert (hers["person"], his["person"]) == ("Ana", "Bruno")
    assert [t["id"] for t in await store.find_transactions(user_id=bruno.id)] == [his["id"]]
    assert [tuple(r) for r in await db.fetch("SELECT person, description FROM ledger ORDER BY id")] == [
        ("Ana", "Padaria Pão Quente"), ("Bruno", "Gasolina"),
    ]
    # The tail of the ledger, by when entries were made: the newest first.
    assert [t["id"] for t in await store.latest_transactions(limit=1)] == [his["id"]]
    await store.set_transaction_status(his["id"], "void")
    assert [t["id"] for t in await store.latest_transactions()] == [hers["id"]]


async def test_update_changes_only_what_is_given(store):
    tx = await _tx(store, notes="com gorjeta")
    updated = await store.update_transaction(tx["id"], {"amount": Decimal("54.00"), "method": "credit_card"})
    assert (updated["amount"], updated["method"], updated["notes"]) == ("54.00", "credit_card", "com gorjeta")
    assert await store.update_transaction(999, {"amount": Decimal("1")}) is None
    with pytest.raises(ValueError):
        await store.update_transaction(tx["id"], {"status": "void"})


async def test_an_entry_keeps_when_it_happened_and_when_it_was_reported(store, db):
    late = dt.datetime(2026, 11, 30, 23, 50, tzinfo=store.tz)  # already 1 December in UTC
    reported = dt.datetime(2026, 12, 2, 15, 30, tzinfo=store.tz)
    tx = await _tx(store, occurred_at=late, input_at=reported)
    # Out of the store both are local: the entry's day is the household's, not the server's.
    assert (tx["date"], tx["time"], tx["input_at"]) == ("2026-11-30", "23:50", "2026-12-02 15:30")
    # Stored as the household's wall clock, which is what the model's queries read.
    row = await db.fetchrow("SELECT occurred_on, occurred_at, input_at FROM transactions")
    assert (row["occurred_on"], row["occurred_at"], row["input_at"]) == (dt.date(2026, 11, 30), "2026-11-30 23:50:00", "2026-12-02 15:30:00")
    assert (wall_clock(row["occurred_at"], store.tz), wall_clock(row["input_at"], store.tz)) == (late, reported)

    # Moving the day keeps the hour; moving the hour keeps the day.
    moved = await store.update_transaction(tx["id"], {}, day=dt.date(2026, 11, 28))
    assert (moved["date"], moved["time"]) == ("2026-11-28", "23:50")
    moved = await store.update_transaction(tx["id"], {}, time=dt.time(8, 5))
    assert (moved["date"], moved["time"], moved["input_at"]) == ("2026-11-28", "08:05", "2026-12-02 15:30")
    assert await db.fetchval("SELECT occurred_on FROM transactions") == dt.date(2026, 11, 28)

    # Without an input time the entry is stamped with the moment it is stored.
    now = await _tx(store, description="Outra")
    stamped = wall_clock(await db.fetchval("SELECT input_at FROM transactions WHERE id = ?1", now["id"]), store.tz)
    assert dt.timedelta(0) <= ago(seconds=0) - stamped < dt.timedelta(minutes=1)
    # The most recent entry comes first, by when it happened.
    assert [t["id"] for t in await store.find_transactions()] == [tx["id"], now["id"]]


async def test_voided_transactions_leave_the_ledger_but_can_come_back(store, db):
    tx = await _tx(store)
    await store.set_transaction_status(tx["id"], "void")
    assert await db.fetchval("SELECT count(*) FROM ledger") == 0
    assert await store.find_transactions() == []
    assert len(await store.find_transactions(include_void=True)) == 1
    await store.set_transaction_status(tx["id"], "confirmed")
    assert await db.fetchval("SELECT count(*) FROM ledger") == 1


async def test_the_queue_keeps_arrival_order_and_refuses_a_message_twice(store, ana):
    event = Inbound(chat_id=111, sender=ANA, message_id=10, text="paguei 45")
    first = await store.enqueue(ana.id, 111, 10, event.payload())
    assert await store.enqueue(ana.id, 111, 10, event.payload()) is None  # Telegram delivered it again
    tap = await store.enqueue(ana.id, 111, None, Inbound(chat_id=111, sender=ANA, button=(1, 0)).payload())
    again = await store.enqueue(ana.id, 111, None, Inbound(chat_id=111, sender=ANA, button=(1, 0)).payload())
    assert tap != again  # taps carry no message id, so they are never taken for a redelivery

    job = await store.next_queued()
    assert (job["id"], job["thread_id"], job["route"], job["message_id"]) == (first, None, None, None)
    # The event comes back out of the queue as it went in.
    restored = Inbound.from_queue(job, ANA)
    assert (restored.text, restored.message_id, restored.chat_id, restored.button) == ("paguei 45", 10, 111, None)
    assert Inbound.from_queue({**job, "payload": Inbound(chat_id=111, sender=ANA, button=(7, 2)).payload()}, ANA).button == (7, 2)

    # Each stage is written down, so the event can continue from it; done events leave the queue.
    thread = await store.create_thread(ana.id, 111)
    await store.set_route(first, thread, "new", "no-waiting-thread")
    job = await store.next_queued()
    assert (job["thread_id"], job["route"], job["routed_by"]) == (thread, "new", "no-waiting-thread")
    await store.finish_queued(first)
    assert (await store.next_queued())["id"] == tap and await store.queued_count() == 2


async def test_each_person_has_their_own_line_in_the_queue(store, ana, bruno):
    assert await store.queued_users() == [] and await store.next_queued(ana.id) is None
    hers = await store.enqueue(ana.id, 111, 10, {"text": "um"})
    his = await store.enqueue(bruno.id, 222, 20, {"text": "dois"})
    later = await store.enqueue(ana.id, 111, 11, {"text": "três"})

    # Each person's oldest event, whatever the others have waiting; and the oldest of all.
    assert (await store.next_queued(ana.id))["id"] == hers
    assert (await store.next_queued(bruno.id))["id"] == his
    assert (await store.next_queued())["id"] == hers
    assert await store.queued_users() == [ana.id, bruno.id]

    await store.finish_queued(hers)
    assert (await store.next_queued(ana.id))["id"] == later
    assert await store.queued_users() == [bruno.id, ana.id]  # Bruno has now waited longest
    await store.finish_queued(his)
    await store.finish_queued(later, "failed")
    assert await store.queued_users() == [] and await store.next_queued() is None


async def test_a_thread_waits_is_resumed_and_is_cleared(store, ana, db):
    thread = await store.create_thread(ana.id, 111)
    await store.add_message(thread_id=thread, chat_id=111, direction="in", kind="text", tg_message_id=10, user_id=ana.id, text="fui no mercado")
    question = await store.add_question(thread, None, "Qual foi o valor?", ["100", "200"])
    assert await store.waiting_threads(ana.id, NOW) == []  # being worked on, not waiting

    await store.wait_on_thread(thread, SOON)
    assert await store.waiting_threads(ana.id, NOW) == [
        {"id": thread, "subject": "fui no mercado", "question": "Qual foi o valor?", "options": ["100", "200"]}
    ]
    assert await store.waiting_thread_of(111, 10, NOW) == thread
    assert await store.waiting_thread_of(111, 10, SOON) is None  # at that moment the time is over
    assert await store.waiting_thread_of(222, 10, NOW) is None  # another chat's message 10
    assert await store.next_expiry() == SOON

    await store.resume_thread(thread)  # the person answered: it cannot expire while being worked on
    assert await store.waiting_threads(ana.id, NOW) == [] and await store.next_expiry() is None
    assert await store.expire_threads(SOON + dt.timedelta(hours=1)) == []

    assert await store.clear_thread(thread) is True
    assert await store.clear_thread(thread) is False  # it is closed once
    assert await db.fetchval("SELECT status FROM threads") == "cleared"
    assert (await store.get_question(question))["thread_status"] == "cleared"


async def test_notices_about_a_thread_belong_to_it_but_are_not_part_of_the_conversation(store, ana):
    thread = await store.create_thread(ana.id, 111)
    await store.add_message(thread_id=thread, chat_id=111, direction="out", kind="notice", tg_message_id=900, text="⚠️ Assunto 1: não recebi resposta até 21:40.")
    await store.add_message(thread_id=thread, chat_id=111, direction="in", kind="text", tg_message_id=10, user_id=ana.id, text="fui no mercado")
    await store.add_message(thread_id=thread, chat_id=111, direction="out", kind="text", tg_message_id=901, text="Qual foi o valor?")
    await store.wait_on_thread(thread, SOON)

    # The model reads what was said, not the notices.
    assert [m["text"] for m in await store.thread_transcript(thread)] == ["fui no mercado", "Qual foi o valor?"]
    # A reply to the notice still finds the thread, and the thread's subject is the person's message.
    assert await store.waiting_thread_of(111, 900, NOW) == thread
    assert (await store.waiting_threads(ana.id, NOW))[0]["subject"] == "fui no mercado"


async def test_expiring_a_thread_takes_its_question_and_authorization_with_it(store, ana, bruno, db):
    thread = await store.create_thread(ana.id, 111)
    asked = await store.add_message(thread_id=thread, chat_id=111, direction="out", kind="question", tg_message_id=900, text="Pix ou cartão?")
    await store.attach_question_message(await store.add_question(thread, None, "Pix ou cartão?", ["Pix", "Cartão"]), asked)
    await store.add_authorization(thread, ana.id, [{"tool": "forget", "args": {"note_id": 1}, "summary": "x"}], SOON)
    await store.wait_on_thread(thread, PAST)
    other = await store.create_thread(bruno.id, 222)
    await store.wait_on_thread(other, SOON)
    # A third thread waits on two questions, one with buttons and then one without; a fourth
    # waits on nothing that is stored.
    plain = await store.create_thread(ana.id, 111)
    for tg_id, question, options in ((901, "Mercado ou feira?", ["Mercado", "Feira"]), (902, "Qual foi o valor?", [])):
        typed = await store.add_message(thread_id=plain, chat_id=111, direction="out", kind="question", tg_message_id=tg_id, text=question)
        await store.attach_question_message(await store.add_question(plain, None, question, options), typed)
    await store.wait_on_thread(plain, PAST)
    bare = await store.create_thread(ana.id, 111)
    await store.wait_on_thread(bare, PAST)

    # While the person has a message in the queue, the threads are kept: it may be the answer.
    queued = await store.enqueue(ana.id, 111, 11, {"text": "pix"})
    assert await store.expire_threads(NOW) == []
    await store.finish_queued(queued)

    # Then they go, and each is reported with what its person has to be told: whether an
    # authorization was lost, the last question left unanswered, and every message whose
    # buttons have to be removed. Bruno's thread still has time.
    # Each also says until when it waited, which is what the person is told.
    assert await store.expire_threads(NOW) == [
        {"thread_id": thread, "chat_id": 111, "until": PAST, "authorization": True, "tg_message_id": 900, "buttons": [900]},
        {"thread_id": plain, "chat_id": 111, "until": PAST, "authorization": False, "tg_message_id": 902, "buttons": [901]},
        {"thread_id": bare, "chat_id": 111, "until": PAST, "authorization": False, "tg_message_id": None, "buttons": []},
    ]
    assert await store.expire_threads(NOW) == []  # each is reported once
    assert [tuple(r) for r in await db.fetch("SELECT id, status FROM threads ORDER BY id")] == [
        (thread, "expired"), (other, "open"), (plain, "expired"), (bare, "expired"),
    ]
    assert [r["status"] for r in await db.fetch("SELECT status FROM questions")] == ["expired"] * 3
    assert await db.fetchval("SELECT status FROM authorizations") == "expired"
    assert await store.pending_authorization(ana.id, NOW) is None


async def test_an_authorization_moves_one_step_at_a_time(store, ana, db):
    thread = await store.create_thread(ana.id, 111)
    operations = [{"tool": "delete_transaction", "args": {"transaction_id": 1}, "summary": "Excluir o lançamento #1"}]
    request = await store.add_authorization(thread, ana.id, operations, SOON)
    pending = await store.pending_authorization(ana.id, NOW)
    assert (pending["id"], pending["status"], pending["operations"], pending["thread_id"]) == (request, "awaiting_key", operations, thread)

    # A step cannot be skipped: there is no way from "awaiting_key" straight to "executed".
    assert await store.advance_authorization(request, "awaiting_confirmation", "executed") is False
    later = SOON + dt.timedelta(minutes=5)
    assert await store.advance_authorization(request, "awaiting_key", "awaiting_confirmation", later) is True
    assert (await store.pending_authorization(ana.id, NOW))["expires_at"] == later
    assert await store.advance_authorization(request, "awaiting_confirmation", "executed") is True
    assert await store.advance_authorization(request, "awaiting_confirmation", "executed") is False  # only once
    assert await store.pending_authorization(ana.id, NOW) is None

    # One pending request per person; one whose time ran out makes room for the next.
    stale = await store.add_authorization(thread, ana.id, operations, SOON)
    assert await store.pending_authorization(ana.id, SOON + dt.timedelta(seconds=1)) is None  # by the clock alone
    await db.execute("UPDATE authorizations SET expires_at = ?2 WHERE id = ?1", stale, PAST)
    fresh = await store.add_authorization(thread, ana.id, operations, SOON)
    assert await db.fetchval("SELECT status FROM authorizations WHERE id = ?1", stale) == "expired"
    assert (await store.pending_authorization(ana.id, NOW))["id"] == fresh


async def test_a_file_sent_twice_is_recognised(store, ana):
    assert await store.transactions_for_file("abc") is None
    thread = await store.create_thread(ana.id, 111)
    message = await store.add_message(
        thread_id=thread, chat_id=111, direction="in", kind="media", tg_message_id=1, user_id=ana.id
    )
    await store.add_attachment(message, "image", "file-1", "abc", "leitura")
    assert await store.transactions_for_file("abc") == []
    tx = await _tx(store, thread_id=thread)
    assert await store.transactions_for_file("abc") == [tx["id"]]


async def test_only_an_open_question_can_be_answered(store, ana):
    thread = await store.create_thread(ana.id, 111)
    question = await store.add_question(thread, None, "Qual a forma?", ["Pix", "Crédito"])
    found = await store.get_question(question)
    assert (found["options"], found["user_id"], found["thread_status"]) == (["Pix", "Crédito"], ana.id, "open")
    assert await store.answer_question(question, "Pix") is True
    assert await store.answer_question(question, "Crédito") is False
    assert await store.open_questions() == []
