import datetime as dt
from decimal import Decimal

import pytest

from nheww.models import Attachment, Inbound
from nheww.store import StoreError, TooLate
from tests.helpers import ANA, BRUNO, ago, let_in, wall_clock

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
    with pytest.raises(StoreError, match="already exists"):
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
    ana, bruno = await let_in(store, ANA), await let_in(store, BRUNO)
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


async def test_a_person_is_known_by_a_name_nobody_else_has(store):
    agata = await store.add_person("  Ágata   Lima ")
    assert (agata.id, agata.name) == (1, "Ágata Lima")
    for taken in ("Ágata Lima", "ÁGATA LIMA", "ágata  lima"):
        with pytest.raises(StoreError, match="already a person called"):
            await store.add_person(taken)
    for unusable in ("", "   ", "42", "x" * 41):
        with pytest.raises(StoreError, match="A name has letters"):
            await store.add_person(unusable)
    ana = await store.add_person("Ana")
    assert await store.people() == [agata, ana] and await store.person(ana.id) == ana
    assert await store.person(99) is None


async def test_the_queue_keeps_arrival_order_and_refuses_a_message_twice(store, ana, bruno):
    event = Inbound(ana.id, key="10", text="paguei 45")
    first = await store.receive(event)
    assert await store.receive(event) is None  # the device sent it again
    assert await store.receive(Inbound(bruno.id, key="10", text="oi")) is not None  # another person's 10
    await store.add_question(await store.create_thread(bruno.id), "Pix?", ["Sim", "Não"], user_id=bruno.id)
    tap = await store.receive(Inbound(ana.id, button=(1, 0)))
    assert await store.receive(Inbound(ana.id, button=(1, 0))) is None  # and so with a tap

    job = await store.next_queued(ana.id)
    assert (job["id"], job["thread_id"], job["route"], job["message_id"]) == (first.id, None, None, first.message_id)
    # The event comes back out of the queue as it went in.
    assert Inbound.from_queue(job) == event

    # Each stage is written down, so the event can continue from it; done events leave the queue.
    thread = await store.create_thread(ana.id)
    await store.set_route(first.id, thread, "new", "no-waiting-thread")
    job = await store.next_queued(ana.id)
    assert (job["thread_id"], job["route"], job["routed_by"]) == (thread, "new", "no-waiting-thread")
    await store.finish_queued(first.id)
    job = await store.next_queued(ana.id)
    assert job["id"] == tap.id and Inbound.from_queue(job).button == (1, 0)
    assert await store.queued_count() == 2


async def test_each_person_has_their_own_line_in_the_queue(store, ana, bruno):
    assert await store.queued_users() == [] and await store.next_queued(ana.id) is None
    hers = (await store.receive(Inbound(ana.id, text="um"))).id
    his = (await store.receive(Inbound(bruno.id, text="dois"))).id
    later = (await store.receive(Inbound(ana.id, text="três"))).id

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


async def test_a_thread_waits_is_resumed_and_is_cleared(store, ana, bruno, db):
    thread = await store.create_thread(ana.id)
    said = await store.add_message(thread_id=thread, direction="in", kind="text", user_id=ana.id, text="fui no mercado")
    asked = await store.add_question(thread, "Qual foi o valor?", ["100", "200"], user_id=ana.id)
    assert await store.waiting_threads(NOW) == []  # being worked on, not waiting

    await store.wait_on_thread(thread, SOON)
    [waits] = await store.waiting_threads(NOW)
    assert (waits["id"], waits["subject"], waits["question"]) == (thread, "fui no mercado", "Qual foi o valor?")
    assert (waits["options"], waits["person"]) == (["100", "200"], "Ana")
    assert await store.waiting_thread_of(said, NOW, said) == thread
    assert await store.waiting_thread_of(said, SOON, said) is None  # at that moment the time is over
    assert await store.next_expiry() == SOON

    await store.resume_thread(thread)  # the person answered: it cannot expire while being worked on
    assert await store.waiting_threads(NOW) == [] and await store.next_expiry() is None
    assert await store.expire_threads(SOON + dt.timedelta(hours=1)) == []

    assert await store.clear_thread(thread) is True
    assert await store.clear_thread(thread) is False  # it is closed once
    assert await db.fetchval("SELECT status FROM threads") == "cleared"
    [question] = await store.open_questions(thread)
    assert (question["message_id"], question["thread_status"]) == (asked, "cleared")


async def test_notices_about_a_thread_belong_to_it_but_are_not_part_of_the_conversation(store, ana):
    thread = await store.create_thread(ana.id)
    notice = await store.add_message(thread_id=thread, kind="notice", text="⚠️ Assunto 1: não recebi resposta até 21:40.")
    await store.add_message(thread_id=thread, direction="in", kind="text", user_id=ana.id, text="fui no mercado")
    await store.add_message(thread_id=thread, kind="text", text="Qual foi o valor?")
    tx = await _tx(store, thread_id=thread)
    await store.add_message(thread_id=thread, kind="entry", transaction_id=tx["id"], done="registrado")
    await store.wait_on_thread(thread, SOON)

    # The model reads what was said, not the notices nor the entries shown.
    assert [m["text"] for m in await store.thread_transcript(thread)] == ["fui no mercado", "Qual foi o valor?"]
    # A reply to the notice still finds the thread, and the thread's subject is the person's message.
    assert await store.waiting_thread_of(notice, NOW, notice) == thread
    assert (await store.waiting_threads(NOW))[0]["subject"] == "fui no mercado"


async def test_expiring_a_thread_takes_its_questions_with_it(store, ana, bruno, db):
    thread = await store.create_thread(ana.id)
    asked = await store.add_question(thread, "Pix ou cartão?", ["Pix", "Cartão"], user_id=ana.id)
    await store.wait_on_thread(thread, PAST)
    other = await store.create_thread(bruno.id)
    await store.wait_on_thread(other, SOON)
    # A third thread waits on two questions; a fourth waits on nothing that is stored.
    plain = await store.create_thread(ana.id)
    await store.add_question(plain, "Mercado ou feira?", ["Mercado", "Feira"], user_id=ana.id)
    last = await store.add_question(plain, "Qual foi o valor?", [], user_id=ana.id)
    await store.wait_on_thread(plain, PAST)
    bare = await store.create_thread(ana.id)
    await store.wait_on_thread(bare, PAST)

    # While anyone has a message in the queue, the threads are kept: it may be the answer.
    queued = await store.receive(Inbound(bruno.id, text="pix"))
    assert await store.expire_threads(NOW) == []
    await store.finish_queued(queued.id)

    # Then they go, and each is reported with what has to be said of it: until when it waited,
    # and the last question left unanswered. Bruno's thread still has time.
    assert await store.expire_threads(NOW) == [
        {"thread_id": thread, "user_id": ana.id, "until": PAST, "question": asked},
        {"thread_id": plain, "user_id": ana.id, "until": PAST, "question": last},
        {"thread_id": bare, "user_id": ana.id, "until": PAST, "question": None},
    ]
    assert await store.expire_threads(NOW) == []  # each is reported once
    assert [tuple(r) for r in await db.fetch("SELECT id, status FROM threads ORDER BY id")] == [
        (thread, "expired"), (other, "open"), (plain, "expired"), (bare, "expired"),
    ]
    assert [r["status"] for r in await db.fetch("SELECT status FROM questions")] == ["expired"] * 3


async def test_a_file_sent_twice_is_recognised(store, ana):
    photo = [Attachment("image", "abc")]
    first = await store.receive(Inbound(ana.id, key="1", attachments=photo))
    thread = await store.create_thread(ana.id)
    await store.set_route(first.id, thread, "new", "no-waiting-thread")
    again = await store.receive(Inbound(ana.id, key="2", attachments=photo))
    # Not by the message that brings it, nor by one whose file nobody managed to read.
    assert await store.transactions_for_file("abc", first.message_id) is None
    assert await store.transactions_for_file("abc", again.message_id) is None
    [kept] = await store.attachments(first.message_id)
    await store.keep_readings([(kept["id"], "leitura", None)])
    assert await store.transactions_for_file("abc", again.message_id) == []
    tx = await _tx(store, thread_id=thread)
    assert await store.transactions_for_file("abc", again.message_id) == [tx["id"]]
    assert await store.transactions_for_file("another", again.message_id) is None


async def test_only_an_open_question_can_be_answered(store, ana):
    thread = await store.create_thread(ana.id)
    await store.add_question(thread, "Qual a forma?", ["Pix", "Crédito"], user_id=ana.id)
    [found] = await store.open_questions()
    question = found["id"]
    assert (found["options"], found["user_id"], found["thread_status"]) == (["Pix", "Crédito"], ana.id, "open")
    assert await store.receive(Inbound(ana.id, button=(question, 0))) is not None
    with pytest.raises(TooLate, match=r"^Você já respondeu: Pix\.$"):
        await store.receive(Inbound(ana.id, button=(question, 1)))
    for nothing in ((question, 2), (question, -1), (99, 0)):
        with pytest.raises(StoreError):
            await store.receive(Inbound(ana.id, button=nothing))
    assert await store.open_questions() == []


async def test_the_conversa_is_one_sequence_of_what_was_added_and_what_changed(store, ana, bruno):
    # Two people write, nheww records an entry and asks about it: one place each, in order.
    first = await store.receive(Inbound(ana.id, key="a", text="paguei 45 no almoço\ncom a Carla"))
    second = await store.receive(Inbound(bruno.id, key="b", text="oi", reply_to=first.message_id))
    thread = await store.create_thread(ana.id)
    tx = await _tx(store, thread_id=thread)
    shown = await store.add_message(kind="entry", user_id=ana.id, thread_id=thread, transaction_id=tx["id"], done="registrado")
    asked = await store.add_question(thread, "Pix ou cartão?", ["Pix", "Cartão"], user_id=ana.id, about=tx["id"], show=False)
    items = await store.conversa()
    assert [(i["id"], i["person"], i["kind"]) for i in items] == [
        (first.message_id, "Ana", "text"), (second.message_id, "Bruno", "text"), (shown, "Ana", "entry"), (asked, "Ana", "question"),
    ]
    assert items[0]["text"] == "paguei 45 no almoço\ncom a Carla" and items[1]["reply_to"] == first.message_id
    assert (items[2]["done"], items[2]["entry"]["amount"]) == ("registrado", "12.50")
    assert items[3]["question"]["options"] == ["Pix", "Cartão"] and items[3]["question"]["status"] == "open"
    seen = items[-1]["changed"]
    assert await store.conversa(seen) == []

    # Changes are announced in the same sequence, after everything seen, and keep their place.
    # The entry is a reference: it is the ledger's, as it is now.
    await store.update_transaction(tx["id"], {"amount": Decimal("54")})
    [question] = await store.open_questions()
    tap = await store.receive(Inbound(ana.id, button=(question["id"], 0)))
    third = await store.receive(Inbound(bruno.id, key="c", text="e o meu?"))
    news = await store.conversa(seen)
    assert [i["id"] for i in news] == [shown, tap.message_id, asked, third.message_id]
    del news[1]  # the tap itself, which the app shows on the question
    assert news[0]["entry"]["amount"] == "54.00"
    assert (news[1]["question"]["status"], news[1]["question"]["answer"]) == ("answered", "Pix")
    assert third.message_id > asked and [i["changed"] for i in news] == sorted(i["changed"] for i in news)

    # So is a new name for its category, and an entry that leaves the ledger or comes back.
    seen = news[-1]["changed"]
    await store.rename_category("Alimentação", "Comida", None)
    [renamed] = await store.conversa(seen)
    assert (renamed["id"], renamed["entry"]["category"]) == (shown, "Comida")
    seen = renamed["changed"]
    await store.set_transaction_status(tx["id"], "void")
    [gone] = await store.conversa(seen)
    assert (gone["id"], gone["entry"]["status"]) == (shown, "void")


async def test_a_message_takes_its_turn_in_a_thread_when_it_is_worked_on(store, ana):
    # Ana sends two messages in a row; nheww asks about the first, and the second, which was
    # waiting in the queue, is the answer. In the conversa it came before the question.
    first = await store.receive(Inbound(ana.id, key="1", text="paguei 45 no almoço"))
    second = await store.receive(Inbound(ana.id, key="2", text="foi no pix"))
    thread = await store.create_thread(ana.id)
    await store.set_route(first.id, thread, "new", "no-waiting-thread")
    asked = await store.add_question(thread, "Pix ou cartão?", [], user_id=ana.id)
    await store.set_route(second.id, thread, "continuation", "model")
    after = await store.add_message(kind="text", text="✅ Atualizei.", user_id=ana.id, thread_id=thread)
    assert [m["text"] for m in await store.thread_transcript(thread)] == ["paguei 45 no almoço", "Pix ou cartão?", "foi no pix", "✅ Atualizei."]
    assert [i["id"] for i in await store.conversa()] == [first.message_id, second.message_id, asked, after]
