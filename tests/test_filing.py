"""Several categorias, given in the app (#93): over HTTP, as the forms of a lançamento and of a fixo send them, and what the
Painel, the history and a conferência make of them. The forms themselves are in test_browser_filing.py."""

# ruff: noqa: F811 - pytest's fixtures are imported, and then asked for by name

from __future__ import annotations

import pytest

from tests.helpers import FakeLLM, excluded, say, use
from tests.over_http import ana, bruno, casa  # noqa: F401 - fixtures
from tests.phones import write
from tests.test_adding import added, items, sent
from tests.test_conferencias import begin, conta, give
from tests.test_entries import corrected, opened
from tests.test_faturas import SHOES, bought, checked, lua_azul, the_fatura
from tests.test_fixos import POWER, RENT, change, confirm, go_to, listed, make
from tests.test_painel import behind, painel

TRIP = ["Restaurantes", "Lazer"]
OLD = {"key": "formulario-de-antes", "kind": "expense", "amount": "45", "date": "2026-12-01", "description": "Almoço", "counterparty": "Café Aurora", "method": "pix", "person": 1}


def amounts(parts: list[dict]) -> dict[str, str]:
    return {one["name"]: one["amount"] for one in parts}


async def told(phone, number: int) -> list[tuple]:
    """What the last thing in the history of a lançamento says that changed."""
    return [(one["what"], one["before"], one["after"]) for one in (await opened(phone, number))["history"][-1]["changes"]]


# --- the figures ---------------------------------------------------------------------------------------------------


async def test_a_dinner_with_two_is_whole_in_each_and_once_in_every_total(casa, ana):
    line = (await added(ana, amount="100", categories=TRIP))["entry"]
    assert (line["categories"], line["category"]) == (TRIP, "Restaurantes, Lazer")
    await added(ana, amount="30", categories=["Mercado"], person=2, method="cash")
    seen = await painel(ana)
    assert (seen["spending"], seen["entries"], seen["this_month"]["spending"]) == ("130,00", 2, "130,00")
    assert amounts(seen["categories"]) == {"Restaurantes": "100,00", "Lazer": "100,00", "Mercado": "30,00"}
    assert amounts(seen["people"]) == {"Ana": "100,00", "Bruno": "30,00"}
    assert amounts(seen["methods"]) == {"Pix": "100,00", "Dinheiro": "30,00"}
    for part in seen["categories"][:2]:
        found = await behind(ana, "2026-12", part["of"])
        assert (found["amount"], found["count"], [one["number"] for one in found["entries"]]) == ("100,00", 1, [line["number"]])


async def test_the_painel_says_that_they_can_add_up_to_more_only_when_something_there_has_several(casa, ana):
    await added(ana)
    # What came in and what was moved are in none of the bars.
    await added(ana, kind="income", categories=["Outros", "Lazer"], counterparty="Horizonte Azul")
    assert not (await painel(ana))["several"]
    dinner = (await added(ana, amount="100", categories=TRIP))["entry"]
    assert (await painel(ana))["several"] and (await painel(ana, "2026"))["several"]
    assert not (await painel(ana, "2026-11"))["several"]
    await excluded(casa.store, dinner["number"])
    assert not (await painel(ana))["several"]
    # Of a month that has not begun the fixos count too.
    await make(ana, SCHOOL := RENT | {"name": "Escola", "category": "Outros"}, month="2027-01")
    assert not (await painel(ana, "2027-01"))["several"]
    [school] = await listed(ana)
    assert (await change(ana, school["id"], SCHOOL, month="2027-01", categories=["Outros", "Casa"])).status_code == 200
    seen = await painel(ana, "2027-01")
    assert seen["several"] and amounts(seen["categories"]) == {"Outros": "2.400,00", "Casa": "2.400,00"}


# --- the form ------------------------------------------------------------------------------------------------------


async def test_the_history_says_which_came_and_which_went(casa, ana):
    entry = (await added(ana))["entry"]

    async def now(*names: str) -> list[tuple]:
        nonlocal entry
        answer = await corrected(ana, entry, categories=list(names))
        assert answer.status_code == 200, answer.text
        entry = answer.json()["entry"]
        assert entry["categories"] == list(names)
        return await told(ana, entry["number"])

    assert await now("Restaurantes", "Lazer") == [("Categoria adicionada", None, "Lazer")]
    assert await now("Restaurantes", "Lazer", "Casa", "Saúde") == [("Categorias adicionadas", None, "Casa, Saúde")]
    assert await now("Mercado", "Lazer") == [("Categoria adicionada", None, "Mercado"), ("Categorias retiradas", None, "Restaurantes, Casa, Saúde")]
    assert await now("Lazer", "Mercado") == [("Ordem das categorias", "Mercado, Lazer", "Lazer, Mercado")]
    assert await now("Lazer") == [("Categoria retirada", None, "Mercado")]
    assert await now("Casa") == [("Categoria", "Lazer", "Casa")]


async def test_two_people_who_change_them_at_once_lose_nothing_without_a_word(casa, ana, bruno):
    before = (await added(ana))["entry"]
    assert (await corrected(bruno, before, categories=["Restaurantes", "Lazer"])).status_code == 200
    late = await corrected(ana, before, categories=["Restaurantes", "Casa"])
    assert late.status_code == 409
    now = late.json()["now"]["entry"]
    assert now["categories"] == TRIP
    assert (await corrected(ana, now, categories=[*TRIP, "Casa"])).json()["entry"]["categories"] == [*TRIP, "Casa"]


async def test_a_new_one_goes_with_others_and_none_is_there_twice(casa, ana):
    made = (await added(ana, categories=["Restaurantes", "Viagem", "restaurantes"]))["entry"]
    assert made["categories"] == ["Restaurantes", "Viagem"]
    refused = await corrected(ana, made, categories=["Restaurantes", " "])
    assert (refused.status_code, refused.json()["field"]) == (422, "categories")
    assert (await opened(ana, made["number"]))["entry"] == made


async def test_what_came_in_can_have_none_again(casa, ana):
    pay = (await added(ana, kind="income", categories=["Outros"]))["entry"]
    answer = await corrected(ana, pay, categories=[])
    assert answer.json()["entry"]["categories"] == [] and await told(ana, pay["number"]) == [("Categoria", "Outros", None)]
    refused = await corrected(ana, answer.json()["entry"], kind="expense", categories=[])
    assert refused.json() == {"field": "categories", "error": "Escolha uma categoria."}


async def test_the_parcelas_of_a_purchase_have_the_same_ones(casa, ana):
    bed = (await added(ana, amount="300", categories=TRIP, method="credit_card", installments=3))["entry"]
    detail = await opened(ana, bed["number"])
    each = [(await opened(ana, one["number"]))["entry"]["categories"] for one in detail["purchase"]]
    assert each == [TRIP] * 3
    whole = (await ana.get(f"/api/entries/{bed['number']}?whole=1")).json()["entry"]
    assert (await corrected(ana, whole, whole=True, categories=["Lazer", "Casa"])).status_code == 200
    assert [(await opened(ana, one["number"]))["entry"]["categories"] for one in detail["purchase"]] == [["Lazer", "Casa"]] * 3


# --- fixos ---------------------------------------------------------------------------------------------------------


async def test_the_confirmed_previsto_of_a_fixo_has_all_of_them(casa, ana):
    rent = await make(ana, RENT, categories=["Casa", "Outros"])
    await make(ana, POWER)
    assert {one["name"]: one["categories"] for one in await listed(ana)} == {"Aluguel": ["Casa", "Outros"], "Luz": ["Contas"]}
    await go_to(casa, "2026-12-05")
    assert [one["previsto"]["categories"] for one in await items(ana) if one["previsto"]] == [["Casa", "Outros"]]
    assert (await confirm(ana, rent)).status_code == 204
    [entry] = [one["entry"] for one in await items(ana) if one["entry"]]
    assert entry["categories"] == ["Casa", "Outros"]


# --- the bank ------------------------------------------------------------------------------------------------------


async def test_a_conferencia_keeps_what_people_gave(casa, ana):
    account = await conta(ana)
    lunch = (await added(ana, amount="45", date="2026-11-05", method="debit_card", categories=TRIP, conta=account))["entry"]
    await begin(casa, ana, await give(casa, ana, ("06", "-45.00", "Compra no débito - SABOR MINEIRO", "a1")))
    detail = await opened(ana, lunch["number"])
    assert detail["history"][-1]["done"] == "conferido" and detail["entry"]["categories"] == TRIP


async def test_an_estorno_begins_with_all_those_of_its_purchase(casa, ana):
    await lua_azul(ana)
    shoes = (await bought(ana, "2026-11-20", "199,90", counterparty="Loja Lua", categories=["Lazer", "Casa"]))["entry"]
    assert shoes["categories"] == ["Lazer", "Casa"]
    seen = await checked(casa, ana, the_fatura(SHOES, ("25", "199.90", "ESTORNO LOJA LUA"), total=0))
    [back] = [one["entry"] for one in seen["movimentos"] if one["way"] == "in"]
    assert back["categories"] == ["Lazer", "Casa"]
    assert (await opened(ana, back["number"]))["refund_of"]["number"] == shoes["number"]
    assert set(amounts((await painel(ana, "2026-11"))["categories"]).values()) == {"0,00"}


# --- an app of before, and nheww, who know one ---------------------------------------------------------------------


async def test_an_app_of_before_goes_on_with_one_and_takes_none_away(casa, ana):
    """It is open on a phone while the server is already another."""
    [one, two] = [
        (await ana.post("/api/entries", json=OLD | {"category": "Mercado"})).json()["detail"]["entry"],
        (await added(ana, amount="100", categories=TRIP))["entry"],
    ]

    async def old(entry: dict, **fields):
        return await ana.patch(f"/api/entries/{entry['number']}", json={"revision": entry["revision"], **fields})

    assert one["categories"] == ["Mercado"]
    assert (await old(one, category="Casa")).json()["entry"]["categories"] == ["Casa"]
    refused = await old(two, category="Casa")
    said = "Este lançamento tem mais de uma categoria. Para mudar, feche o nheww e abra de novo."
    assert (refused.status_code, refused.json()) == (422, {"field": "category", "error": said})
    # Everything else of it can be changed.
    two = (await old(two, amount="50", category="Restaurantes, Lazer")).json()["entry"]
    assert (two["amount"], two["categories"]) == ("50,00", TRIP)
    # What it had not seen comes first.
    late = await ana.patch(f"/api/entries/{two['number']}", json={"revision": two["revision"] - 1, "category": "Casa"})
    assert late.status_code == 409
    income = (await added(ana, kind="income", categories=[]))["entry"]
    assert (await old(income, kind="expense")).json() == {"field": "category", "error": "Escolha uma categoria."}


async def test_nor_from_a_fixo_of_which_it_sends_everything(casa, ana):
    rent = await make(ana, RENT, categories=["Casa", "Outros"])
    given = {name: value for name, value in RENT.items() if name not in ("kind", "category")}
    answer = await ana.patch(f"/api/fixos/{rent}", json=given | {"category": "Casa, Outros", "amount": "2.500,00"})
    assert [(one["amount"], one["categories"]) for one in answer.json()["fixos"]] == [("2.500,00", ["Casa", "Outros"])]
    refused = await ana.patch(f"/api/fixos/{rent}", json=given | {"category": "Lazer"})
    said = "Este fixo tem mais de uma categoria. Para mudar, feche o nheww e abra de novo."
    assert (refused.status_code, refused.json()) == (422, {"field": "category", "error": said})


@pytest.mark.parametrize(("category", "then"), [("Restaurantes, Lazer", TRIP), ("Casa", ["Casa"])])
async def test_nheww_gives_back_what_it_reads_and_loses_none(casa, ana, category, then):
    casa.llm = casa.engine.llm = FakeLLM()
    await casa.restart()
    ana = await casa.logged_in("Ana")
    entry = (await added(ana, categories=TRIP))["entry"]
    casa.llm.queue(use(("update_transaction", {"transaction_id": entry["number"], "category": category, "amount": 50})), say("-"))
    await write(ana, "foram 50", "a")
    await casa.engine.idle()
    assert (await opened(ana, entry["number"]))["entry"]["categories"] == then


async def test_the_same_form_sent_twice_is_one(casa, ana):
    same = {"key": "formulario-repetido", "categories": TRIP}
    first, again = await sent(ana, **same), await sent(ana, **same)
    assert (first.status_code, again.status_code) == (201, 200)
    assert again.json()["detail"]["entry"] == first.json()["detail"]["entry"]
