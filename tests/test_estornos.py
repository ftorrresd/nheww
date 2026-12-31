"""Estornos: money that a shop gave back lowers what was spent, and is no income (#35). What the
Painel shows, what nheww is told, and what can be done to one, over HTTP. The words on the screen are in
test_browser_estornos.py."""

from __future__ import annotations

import json
from datetime import timedelta

import pytest

from nheww import documents
from nheww.conversa import StoredConversa
from nheww.tools import RunState, Toolbox
from tests.helpers import FakeLLM, excluded, say, use
from tests.over_http import ana  # noqa: F401 - a fixture
from tests.phones import PASSWORD, Casa, write
from tests.test_painel import ask, behind, casa, cents, entry, painel, query, said, shares  # noqa: F401

# ruff: noqa: F811 - pytest's fixtures are imported, and then asked for by name


async def a_coat_given_back(casa) -> int:
    """In November a coat of 350,00; in December 80,00 of clothes, and 200,00 back for the coat."""
    await entry(casa, "350", "2026-11-20", shop="Loja Azul", category="Roupas", method="credit_card", person=2)
    await entry(casa, "5000", kind="income", shop="Horizonte Azul", category=None, method="ted")
    await entry(casa, "300")
    await entry(casa, "80", shop="Loja Azul", category="Roupas", method="credit_card", person=2)
    return await entry(casa, "200", kind="refund", shop="Loja Azul", category="Roupas", method="credit_card", person=2)


# --- the figures -----------------------------------------------------------------------------------


async def test_an_estorno_lowers_what_was_spent_in_its_month_and_is_no_income(casa, ana):
    await a_coat_given_back(casa)
    seen = await painel(ana)
    assert (seen["income"], seen["spending"], seen["left"], seen["entries"]) == ("5.000,00", "180,00", "4.820,00", 4)
    assert shares(seen["categories"]) == [("Mercado", "300,00", 1), ("Roupas", "-120,00", 2)]
    assert shares(seen["people"]) == [("Ana", "300,00", 1), ("Bruno", "-120,00", 2)]
    assert shares(seen["methods"]) == [("Pix", "300,00", 1), ("Crédito", "-120,00", 2)]
    assert (await painel(ana, "2026-11"))["spending"] == "350,00"  # the month of the purchase stays as it was
    assert (await painel(ana, "2026"))["spending"] == "530,00"


async def test_the_lists_behind_the_figures_have_it_and_add_up(casa, ana):
    await a_coat_given_back(casa)
    seen = await painel(ana)
    figures = {name: seen[name] for name in ("income", "spending", "left")}
    figures |= {part["of"]: part["amount"] for part in seen["categories"] + seen["people"] + seen["methods"]}
    for of, amount in figures.items():
        found = await behind(ana, "2026-12", of)
        signs = {"expense": 1, "refund": -1, "income": 1}
        if of == "left":
            signs = {"expense": -1, "refund": 1, "income": 1}
        assert found["amount"] == amount, of
        assert sum(signs[one["kind"]] * cents(one["amount"]) for one in found["entries"]) == cents(amount), of
    assert "refund" not in {one["kind"] for one in (await behind(ana, "2026-12", "income"))["entries"]}


async def test_a_month_with_more_back_than_spent_has_no_column(casa, ana):
    await entry(casa, "100", "2026-11-10")
    await entry(casa, "50", "2026-10-10")
    await entry(casa, "30", "2026-12-01", kind="refund")
    seen = await painel(ana)
    assert [(m["spending"], m["size"]) for m in seen["months"][-3:]] == [("50,00", 500), ("100,00", 1000), ("-30,00", 0)]
    assert seen["this_month"]["spending"] == "-30,00"
    assert (seen["spending"], seen["left"]) == ("-30,00", "30,00")
    assert [(part["amount"], part["size"]) for part in seen["categories"]] == [("-30,00", 0)]


async def test_an_estorno_of_a_coming_month_is_only_known_until_then(casa, ana):
    await entry(casa, "100")
    await entry(casa, "40", "2027-01-05", kind="refund")
    assert ((await painel(ana))["spending"], (await painel(ana, "2026-12-01..2027-01-31"))["coming"]) == ("100,00", "-40,00")
    casa.pass_time(days=31)
    assert (await painel(ana, "2027-01"))["spending"] == "-40,00"


async def test_nheww_is_told_the_same_figures(casa, ana):
    await a_coat_given_back(casa)
    for period in ("2026-12", "2026-11", "2026"):
        told, seen = await ask(casa, period=period), await painel(ana, period)
        assert [told[name] for name in ("income", "spending", "left")] == [said(seen[name]) for name in ("income", "spending", "left")]
        assert [amount for _, amount in told["spending_by_category"]] == [said(part["amount"]) for part in seen["categories"]]
        [[spent, received]] = await query(casa, f"SELECT round(sum(spent), 2), round(sum(received), 2) FROM ledger WHERE occurred_on LIKE '{period}%'")
        assert (f"{spent:.2f}", f"{received:.2f}") == (told["spending"], told["income"])
    assert (await ask(casa, period="2026-12", categories=["Roupas"]))["spending"] == "-120.00"
    assert "gave back" in (await ask(casa, period="2026-12"))["note"]
    assert "gave back" not in (await ask(casa, period="2026-11")).get("note", "")


# --- told to nheww -----------------------------------------------------------------------------------

BACK = {"kind": "refund", "amount": 200, "description": "Casaco devolvido", "counterparty": "Loja Azul", "category": "Roupas", "method": "credit_card"}


@pytest.fixture
async def talking(tmp_path):
    casa = Casa(tmp_path / "nheww.db")
    casa.llm = FakeLLM()
    await casa.start()
    for name in ("Ana", "Bruno"):
        await casa.identity.set_login(name, PASSWORD)
    casa.store.add_category("Roupas")
    yield casa
    await casa.stop()


async def items(phone) -> list[dict]:
    return (await phone.get("/api/conversa")).json()["items"]


async def tell(casa, phone, text: str, key: str, *turns) -> None:
    casa.llm.queue(*turns)
    assert (await write(phone, text, key)).status_code == 201
    await casa.engine.idle()


async def tool(casa, name: str, **arguments) -> dict:
    """What one tool answers nheww, in a conversation with Ana."""
    people = await casa.store.people()
    run = RunState(await casa.store.create_thread(1), people[0], casa.now.astimezone(casa.db.tz))
    return json.loads(await Toolbox(casa.store, casa.engine.settings, run, people).call(name, json.dumps(arguments)))


async def test_a_shop_gave_money_back_and_the_conversa_has_a_line_for_it(talking):
    ana, (bruno, his) = await talking.logged_in(), await talking.notified_phone("Bruno")
    await tell(talking, ana, "a loja devolveu 200 do casaco", "a", use(("record_transaction", BACK)), say("-"))
    line = (await items(bruno))[-1]["entry"]
    assert (line["kind"], line["counterparty"], line["amount"], line["category"], line["method"]) == ("refund", "Loja Azul", "200,00", "Roupas", "Crédito")
    await talking.notify()
    assert his.told[-1] == ("Ana", "Registrou Loja Azul, R$ 200,00 de estorno")


async def test_without_a_categoria_nothing_is_recorded_and_it_waits_for_the_answer(talking):
    refused = await tool(talking, "record_transaction", **{**BACK, "category": None})
    assert refused["ok"] is False and "needs its category" in refused["error"]
    ana, (_, his) = await talking.logged_in(), await talking.notified_phone("Bruno")
    known = {name: BACK[name] for name in ("kind", "amount", "counterparty")}
    question = {"question": "Isso que a Loja Azul devolveu era de quê?", "options": ["Roupas", "Casa"], "entry": known}
    await tell(talking, ana, "a Loja Azul me devolveu 200", "a", use(("ask_question", question)))
    waits = (await items(ana))[-1]
    assert (waits["pending"]["kind"], waits["pending"]["amount"]) == ("refund", "200,00")
    assert (await painel(ana))["spending"] == "0,00"
    talking.pass_time(days=1)
    await talking.tick()
    assert his.told[-1][1].startswith("Ainda não registrei Loja Azul, R$ 200,00 de estorno.")
    await tell(talking, ana, "o da Loja Azul era de roupas", "b", use(("record_transaction", BACK | {"pending": 1})), say("-"))
    assert (await painel(ana))["categories"][0]["amount"] == "-200,00"


async def test_an_income_that_was_an_estorno_all_along_needs_a_categoria_too(talking):
    ana = await talking.logged_in()
    number = await entry(talking, "200", kind="income", shop="Loja Azul", category=None)
    refused = await tool(talking, "update_transaction", transaction_id=number, kind="refund")
    assert "needs its category" in refused["error"]
    assert (await tool(talking, "update_transaction", transaction_id=number, kind="refund", categories=["Roupas"]))["ok"]
    seen = await painel(ana)
    assert (seen["income"], seen["spending"]) == ("0,00", "-200,00")
    [change] = (await ana.get(f"/api/entries/{number}")).json()["history"][-1:]
    assert {"what": "Tipo", "before": "Receita", "after": "Estorno"} in change["changes"]


async def test_the_purchase_it_gives_back_is_no_duplicate_of_it_and_another_estorno_is(talking):
    await entry(talking, "200", shop="Loja Azul", category="Roupas")
    assert (await tool(talking, "record_transaction", **BACK))["ok"]
    assert (await tool(talking, "record_transaction", **BACK))["status"] == "possible_duplicate"


async def test_it_is_an_estorno_wherever_the_program_lists_it(talking):
    number = await entry(talking, "200", kind="refund", shop="Loja Azul", category="Roupas")
    [told] = [await talking.store.get_transaction(number)]
    assert documents.entry_line(told).endswith("R$ 200,00 · Roupas · estorno")


async def test_so_is_money_that_only_changed_place(talking):
    number = await entry(talking, "200", kind="transfer", shop="Bruno", category=None)
    [told] = [await talking.store.get_transaction(number)]
    assert documents.entry_line(told).endswith("R$ 200,00 · transferência interna")


# --- in people's hands -------------------------------------------------------------------------------


async def test_it_is_corrected_excluded_and_restored_like_any_other(talking):
    ana = await talking.logged_in()
    number = await entry(talking, "200", kind="refund", shop="Loja Azul", category="Roupas")
    await StoredConversa(talking.store).show_entry(number, "registrado", person=1)

    async def look() -> dict:
        return (await ana.get(f"/api/entries/{number}")).json()

    answer = await ana.patch(f"/api/entries/{number}", json={"revision": (await look())["entry"]["revision"], "amount": "150", "category": "Casa", "counterparty": "Loja Verde", "person": 2})
    assert answer.status_code == 200, answer.text
    changed = {one["what"]: one["after"] for one in answer.json()["history"][-1]["changes"]}
    assert (changed["Quem devolveu"], changed["Quem recebeu"]) == ("Loja Verde", "Bruno")
    seen = await painel(ana)
    assert (seen["categories"][0]["name"], seen["people"][0]["name"], seen["spending"]) == ("Casa", "Bruno", "-150,00")
    await excluded(talking.store, number)
    assert (await painel(ana))["spending"] == "0,00"
    assert (await ana.post(f"/api/entries/{number}/restore")).status_code == 200
    assert (await painel(ana))["spending"] == "-150,00"


# --- of a purchase in parcelas -------------------------------------------------------------------------


async def fridge(casa) -> int:
    """300,00 a month since October, ten times."""
    category = (await casa.store.resolve_category("Casa"))[0]
    saved = await casa.store.insert_transaction(
        kind="expense", amount=3000, currency="BRL", occurred_at=casa.now - timedelta(days=52), description="Geladeira",
        counterparty="Loja Casa Nova", method="credit_card", user_id=1, category_ids=[category], installments=10, created_by=1,
    )
    return saved["id"]


async def test_a_credit_for_the_whole_purchase_leaves_its_parcelas_where_they_are(talking):
    ana, number = await talking.logged_in(), await fridge(talking)
    credit = BACK | {"amount": 3000, "counterparty": "Loja Casa Nova", "category": "Casa"}
    assert (await tool(talking, "record_transaction", **credit))["ok"]
    seen = await painel(ana)
    assert (seen["spending"], (await painel(ana, "2027-01"))["spending"]) == ("-2.700,00", "300,00")
    assert (await talking.store.get_transaction(number, whole=True))["amount"] == "3000.00"


async def test_parcelas_that_will_not_be_charged_are_taken_off_the_purchase(talking):
    """Three were charged. No figure of a month that is over changes, so nobody is asked about them."""
    ana, number = await talking.logged_in(), await fridge(talking)
    fewer = {"transaction_id": number, "installments": 3, "amount": 300, "amount_is": "each"}
    assert (await tool(talking, "update_transaction", **fewer))["ok"]
    assert [(await painel(ana, month))["spending"] for month in ("2026-10", "2026-11", "2026-12", "2027-01")] == ["300,00", "300,00", "300,00", "0,00"]


async def test_taking_off_parcelas_of_months_that_are_over_is_asked_about(talking):
    number = await fridge(talking)
    for fewer in ({"installments": 1, "amount": 300}, {"installments": 3, "amount": 250}):
        refused = await tool(talking, "update_transaction", transaction_id=number, amount_is="each", **fewer)
        assert "months that are over" in refused["error"]
