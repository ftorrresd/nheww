import datetime as dt
from decimal import Decimal

import pytest

from nheww.store import StoreError
from tests.helpers import ANA, CHAT


async def _tx(store, description="Padaria Pão Quente", amount="12.50", day=1, **extra):
    category, _, _ = await store.resolve_category(extra.pop("category", "Alimentação"), None)
    extra.setdefault("occurred_at", dt.datetime(2026, 11, day, 12, 40, tzinfo=store.tz))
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
    row = await db.fetchrow("SELECT occurred_on, occurred_at, input_at FROM transactions")
    assert (row["occurred_on"], row["occurred_at"], row["input_at"]) == (dt.date(2026, 11, 30), late, reported)

    # Moving the day keeps the hour; moving the hour keeps the day.
    moved = await store.update_transaction(tx["id"], {}, day=dt.date(2026, 11, 28))
    assert (moved["date"], moved["time"]) == ("2026-11-28", "23:50")
    moved = await store.update_transaction(tx["id"], {}, time=dt.time(8, 5))
    assert (moved["date"], moved["time"], moved["input_at"]) == ("2026-11-28", "08:05", "2026-12-02 15:30")
    assert await db.fetchval("SELECT occurred_on FROM transactions") == dt.date(2026, 11, 28)

    # Without an input time the entry is stamped with the moment it is stored.
    now = await _tx(store, description="Outra")
    assert await db.fetchval("SELECT now() - input_at < interval '1 minute' FROM transactions WHERE id = $1", now["id"])
    # The most recent entry comes first, by when it happened.
    assert [t["id"] for t in await store.find_transactions()] == [tx["id"], now["id"]]


async def test_the_latest_conversation_is_found_only_while_it_is_fresh(store, db):
    now = dt.datetime.now(store.tz)
    assert await store.recent_thread(CHAT, now - dt.timedelta(minutes=10)) is None
    first, second = await store.create_thread(CHAT), await store.create_thread(CHAT)
    for thread in (first, second):
        await store.add_message(thread_id=thread, chat_id=CHAT, direction="in", kind="text", text="oi")
    assert await store.recent_thread(CHAT, now - dt.timedelta(minutes=10)) == second
    assert await store.recent_thread(-9999, now - dt.timedelta(minutes=10)) is None  # another chat
    await db.execute("UPDATE messages SET created_at = now() - interval '11 minutes'")
    assert await store.recent_thread(CHAT, now - dt.timedelta(minutes=10)) is None


async def test_voided_transactions_leave_the_ledger_but_can_come_back(store, db):
    tx = await _tx(store)
    await store.set_transaction_status(tx["id"], "void")
    assert await db.fetchval("SELECT count(*) FROM ledger") == 0
    assert await store.find_transactions() == []
    assert len(await store.find_transactions(include_void=True)) == 1
    await store.set_transaction_status(tx["id"], "confirmed")
    assert await db.fetchval("SELECT count(*) FROM ledger") == 1


async def test_a_file_sent_twice_is_recognised(store):
    assert await store.transactions_for_file("abc") is None
    member = await store.upsert_member(ANA)
    thread = await store.create_thread(CHAT)
    message = await store.add_message(
        thread_id=thread, chat_id=CHAT, direction="in", kind="media", tg_message_id=1, member_id=member.id
    )
    await store.add_attachment(message, "image", "file-1", "abc", "leitura")
    assert await store.transactions_for_file("abc") == []
    tx = await _tx(store, thread_id=thread)
    assert await store.transactions_for_file("abc") == [tx["id"]]


async def test_only_an_open_question_can_be_answered(store):
    member = await store.upsert_member(ANA)
    thread = await store.create_thread(CHAT)
    question = await store.add_question(thread, member.id, None, "Qual a forma?", ["Pix", "Crédito"])
    assert (await store.get_question(question))["options"] == ["Pix", "Crédito"]
    assert await store.answer_question(question, "Pix", member.id) is True
    assert await store.answer_question(question, "Crédito", member.id) is False
    assert await store.open_questions() == []
