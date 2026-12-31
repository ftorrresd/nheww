"""The full list of lançamentos over HTTP: searched, filtered, and added up (#22). The page itself is in
test_browser_list.py, and the form that adds one in test_adding.py."""

# ruff: noqa: F811 - pytest's fixtures are imported, and then asked for by name

from __future__ import annotations

import time

import pytest

from tests.helpers import FakeLLM, excluded, use
from tests.over_http import ana  # noqa: F401 - a fixture
from tests.phones import write
from tests.test_painel import a_month, casa, entry  # noqa: F401 - a fixture too

NOBODY = {"spent": None, "received": None, "moved": None, "to_pay": None, "to_receive": None, "to_move": None}


async def asked(phone, **wanted):
    return await phone.post("/api/painel/search", json=wanted)


async def found(phone, **wanted) -> dict:
    answer = await asked(phone, **wanted)
    assert answer.status_code == 200, answer.text
    return answer.json()


def shops(answer: dict) -> list[str]:
    return [line["counterparty"] for line in answer["entries"]]


def totals(answer: dict) -> dict:
    return {name: amount for name, amount in answer["totals"].items() if amount is not None}


async def test_everything_is_there_the_latest_first_with_what_it_comes_to(casa, ana):
    await a_month(casa)
    await entry(casa, "50", "2024-02-29", shop="Loja Azul")
    seen = await found(ana)
    assert shops(seen)[-1] == "Loja Azul" and seen["count"] == len(seen["entries"]) == 7
    assert totals(seen) == {"spent": "810,50", "received": "5.200,00", "moved": "1.000,00"}
    assert (seen["period"], seen["pending"]) == (None, [])


@pytest.mark.parametrize("words", ["acai", "AÇAÍ", "açai  na", "tigela", "TIGÉLA", "com granola", "granola acai"])
async def test_it_is_found_by_any_words_of_it_whatever_the_accents_and_capitals(casa, ana, words):
    number = await entry(casa, "18", shop="Açaí na Praça")
    await casa.store.update_transaction(number, {"description": "Tigela grande", "notes": "com granola"})
    await entry(casa, "30")
    assert shops(await found(ana, words=words)) == ["Açaí na Praça"]


@pytest.mark.parametrize(("words", "shop"), [("100%", "Suco 100% Fruta"), ("a_b", "Loja a_b"), ("\\", "Loja \\ Cia"), ("d'ajuda", "Bar d'Ajuda"), ('"x"', 'Loja "X"')])
async def test_what_is_typed_means_only_itself(casa, ana, words, shop):
    for name in ("Suco 100% Fruta", "Loja a_b", "Loja \\ Cia", "Bar d'Ajuda", 'Loja "X"', "Loja 100 aXb"):
        await entry(casa, "10", shop=name)
    assert shops(await found(ana, words=words)) == [shop]


async def test_the_filters_are_combined_and_each_can_be_what_was_not_said(casa, ana):
    await a_month(casa)
    await entry(casa, "20", "2026-11-30", shop="Sabor Mineiro", category="Restaurantes")
    ids = {one["name"]: str(one["id"]) for one in await casa.store.list_categories()}
    meals = {"category": ids["Restaurantes"]}
    assert (await found(ana, **meals))["count"] == 3
    assert totals(await found(ana, **meals, period="2026-12")) == {"spent": "151,40"}
    assert totals(await found(ana, **meals, period="2026-12", person="2")) == {"spent": "64,90"}
    assert totals(await found(ana, **meals, method="unknown", words="sabor")) == {"spent": "64,90"}
    assert (await found(ana, **meals, person="2", method="pix"))["count"] == 0
    assert totals(await found(ana, kind="income")) == {"received": "5.200,00"}
    assert totals(await found(ana, kind="transfer")) == {"moved": "1.000,00"}
    await entry(casa, "7", category=None, shop="Sem nada")
    casa.db.run("UPDATE transactions SET user_id = NULL WHERE amount_cents = 700")
    assert shops(await found(ana, category="none", person="none")) == ["Sem nada"]


async def test_of_two_categorias_what_has_both_is_shown_and_added_up(casa, ana):
    trip = {"Restaurantes": "120", "Viagem": "300"}
    for name, amount in trip.items():
        await entry(casa, amount, category=name)
    dinner = await entry(casa, "80", shop="Sabor Mineiro", category="Restaurantes")
    await casa.store.update_transaction(dinner, {"categories": ["Restaurantes", "Viagem"]})
    ids = {one["name"]: str(one["id"]) for one in await casa.store.list_categories()}
    both = [ids["Viagem"], ids["Restaurantes"]]
    seen = await found(ana, categories=both)
    assert (shops(seen), seen["count"], totals(seen)) == (["Sabor Mineiro"], 1, {"spent": "80,00"})
    assert totals(await found(ana, categories=both[:1])) == {"spent": "380,00"}
    assert totals(await found(ana, category=both[0])) == {"spent": "380,00"}  # as an app of before asks
    assert (await found(ana, categories=[*both, ids["Mercado"]]))["count"] == 0
    assert (await found(ana, categories=both, period="2026-11"))["count"] == 0
    gone = await asked(ana, categories=[both[0], "99"])
    assert (gone.status_code, gone.json()["error"]) == (404, "Uma destas categorias não existe mais. Escolha outra.")


async def test_an_excluded_one_is_neither_there_nor_in_the_total(casa, ana):
    await excluded(casa.store, await entry(casa, "999"))
    seen = await found(ana, words="mercado")
    assert (seen["count"], seen["entries"], seen["totals"]) == (0, [], NOBODY)


async def test_a_purchase_is_a_row_a_month_and_what_is_to_come_is_told_apart(casa, ana):
    today, casa.now = casa.now, casa.now.replace(month=10, day=10)
    await casa.store.insert_transaction(kind="expense", amount=1000, installments=10, currency="BRL", occurred_at=casa.now, description="Geladeira", category_ids=[casa.store.find_category("Casa")["id"]], counterparty="Loja Azul", method="credit_card", user_id=1, created_by=1)
    casa.now = today
    await entry(casa, "500", "2027-01-05", kind="income", shop="Horizonte Azul", category="Salário")
    seen = await found(ana, words="azul")
    assert totals(seen) == {"spent": "300,00", "to_pay": "700,00", "to_receive": "500,00"}
    # What counts by now, the latest first; then what is to come, the nearest first.
    dates = [line["date"][:7] for line in seen["entries"]]
    assert dates == ["2026-12", "2026-11", "2026-10", "2027-01", "2027-01", *(f"2027-{month:02d}" for month in range(2, 8))]
    assert seen["entries"][0]["method"] == "Crédito, parcela 3 de 10"
    assert totals(await found(ana, words="geladeira", period="2026-11-01..2027-01-31")) == {"spent": "200,00", "to_pay": "100,00"}
    assert totals(await found(ana, words="geladeira", period="coming")) == {"to_pay": "700,00"}
    assert (await found(ana, words="geladeira", period="2027"))["period"]["text"] == "2027"


async def test_what_waits_for_a_detail_is_not_there_and_that_is_said(casa, ana):
    casa.engine.llm = casa.llm = FakeLLM()
    await casa.restart()
    casa.llm.queue(use(("ask_question", {"question": "Quem recebeu?", "entry": {"kind": "expense", "amount": 45, "category": "Mercado", "description": "Compras"}})))
    before = casa.db.ledger
    await write(ana, "gastei 45 em compras", "a")
    await casa.engine.idle()
    [waiting] = await casa.store.pending_entries()
    assert casa.db.ledger > before  # so that devices ask again
    seen = await found(ana)
    assert (seen["count"], seen["pending"]) == (0, [waiting["message_id"]])
    for may_be in ({"words": "compras"}, {"kind": "expense"}, {"period": "2026-12"}, {"person": "1"}, {"method": "pix"}):
        assert (await found(ana, **may_be))["pending"], may_be
    for is_not in ({"words": "aluguel"}, {"kind": "income"}, {"period": "2026-11"}, {"period": "coming"}, {"person": "2"}, {"category": "none"}):
        assert not (await found(ana, **is_not))["pending"], is_not


async def test_a_list_can_be_long_and_the_total_is_of_all_of_it(casa, ana):
    for _ in range(12):
        await entry(casa, "1")
    seen = await found(ana, size=5)
    assert (len(seen["entries"]), seen["count"], totals(seen)) == (5, 12, {"spent": "12,00"})


@pytest.mark.parametrize(("wanted", "status"), [({"category": "99"}, 404), ({"person": "99"}, 404), ({"category": "x"}, 422), ({"categories": ["x"]}, 422), ({"categories": ["1"] * 21}, 422), ({"method": "x"}, 422), ({"kind": "x"}, 422), ({"period": "x"}, 422), ({"size": 0}, 422), ({"words": "a" * 201}, 422)])
async def test_a_filter_that_makes_no_sense_is_refused_in_words(casa, ana, wanted, status):
    answer = await asked(ana, **wanted)
    assert answer.status_code == status and answer.json()["error"]


async def test_what_is_searched_is_in_no_address_and_in_no_log(casa, ana, caplog):
    caplog.set_level(0)
    await found(ana, words="segredo")
    await asked(ana, words="segredo", category="99")
    await asked(ana, words="segredo" * 100)
    assert "segredo" not in caplog.text
    assert (await ana.get("/api/painel/search", params={"words": "x"})).status_code == 405


async def many(casa, count: int) -> None:
    """Purchases of 1,00 over many years, and one with "Açaí" in its words."""
    await entry(casa, "10", shop="Açaí na Praça")
    casa.db.run(
        "WITH RECURSIVE n(i) AS (SELECT 1 UNION ALL SELECT i + 1 FROM n WHERE i < ?1)"
        " INSERT INTO transactions (kind, amount_cents, occurred_at, occurred_on, recorded_at, description, counterparty_id, search, user_id)"
        " SELECT 'expense', 100, date('2026-12-01', '-' || (i / 10) || ' days') || ' 10:00:00', date('2026-12-01', '-' || (i / 10) || ' days'),"
        " now(), 'Compra', 1, 'compra ' || i, 1 FROM n",
        count,
    )
    casa.db.run("INSERT INTO entry_changes (transaction_id, done, at) SELECT id, 'registrado', now() FROM transactions WHERE id > 1")


async def test_many_years_of_lancamentos_are_searched_at_once(casa, ana):
    await many(casa, 20000)
    begun = time.process_time()
    assert (await found(ana, words="acai"))["count"] == 1
    assert (await found(ana, words="compra"))["count"] == 20000
    assert time.process_time() - begun < 1  # some 50 ms on a computer at rest


async def test_the_whole_ledger_is_read_in_its_order_and_a_part_of_it_by_an_index(casa, ana):
    """Going through all of it by an index jumps to one lançamento at a time, and takes eight times as long."""
    asked: list[str] = []

    def plans() -> list[str]:
        """How SQLite went through the lançamentos, for each thing it was asked."""
        steps = [casa.db.rows(f"EXPLAIN QUERY PLAN {sql}") for sql in asked]
        return [step["detail"] for of in steps for step in of if step["detail"].split()[1] in ("t", "transactions")]

    await many(casa, 1000)
    casa.db._conn.set_trace_callback(lambda sql: asked.append(sql) if "json_each" not in sql and "FROM transactions" in sql else None)
    await found(ana, words="acai")
    await ana.get("/api/cartoes")
    await casa.store.counterparties()
    await casa.store.counterparty_habits()
    casa.db._conn.set_trace_callback(None)
    assert set(plans()) == {"SCAN t", "SCAN transactions"}
    asked.clear()
    casa.db._conn.set_trace_callback(lambda sql: asked.append(sql) if "FROM transactions t" in sql else None)
    await found(ana, words="acai", period="2026-12")
    casa.db._conn.set_trace_callback(None)
    assert "USING INDEX" in plans()[0]
