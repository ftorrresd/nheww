"""The coming months (#28): what a month to come has expected in, committed and free, what this one still
expects until its end, what is behind each figure, and that nheww is told the same. Over HTTP."""

from __future__ import annotations

import pytest

from tests.helpers import FakeLLM, excluded
from tests.phones import PASSWORD, Casa
from tests.test_adding import added
from tests.test_cartoes import bought, fatura, made
from tests.test_fixos import POWER, SALARY, confirm, dismiss, end, go_to, make, month
from tests.test_painel import ask, behind, entry


@pytest.fixture
async def casa(tmp_path):
    """It is 12:00 of 1 December 2026."""
    casa = Casa(tmp_path / "nheww.db")
    casa.llm = FakeLLM()
    await casa.start()
    for name in ("Ana", "Bruno"):
        await casa.identity.set_login(name, PASSWORD)
    yield casa
    await casa.stop()


@pytest.fixture
async def ana(casa):
    return await casa.logged_in("Ana")


def three(seen: dict) -> tuple[str, str, str]:
    return seen["income"], seen["spending"], seen["left"]


async def figures(phone, text: str = "2027-01") -> tuple[str, str, str]:
    """What is expected in, committed and free."""
    return three(await month(phone, text))


async def still(phone, text: str = "2026-12") -> tuple | None:
    found = (await month(phone, text))["still"]
    return found and tuple(found[name]["amount"] for name in ("income", "spending", "left"))


async def under(phone, period: str, of: str) -> tuple[str, list[str], list[str]]:
    """What a figure comes to, with its lançamentos and its previstos."""
    seen = await behind(phone, period, of)
    return seen["amount"], [one["amount"] for one in seen["entries"]], [one["name"] for one in seen["previstos"]]


async def a_casa(casa, phone) -> None:
    """In January: 5.200,00 in; 2.400,00 of rent, 300,00 of a parcela and 80,00 already recorded."""
    await make(phone, SALARY)
    await make(phone)
    await added(phone, date="2026-12-01", amount="900", installments=3, description="Geladeira")
    await entry(casa, "80", "2027-01-20")


# --- a month to come --------------------------------------------------------------------------------


async def test_a_coming_month_shows_what_is_expected_in_committed_and_free(casa, ana):
    await a_casa(casa, ana)
    seen = await month(ana, "2027-01")
    assert (seen["period"]["state"], *three(seen)) == ("coming", "5.200,00", "2.780,00", "2.420,00")
    assert (seen["estimates"], seen["still"]) == ([], None)
    assert await figures(ana, "2027-02") == ("5.200,00", "2.700,00", "2.500,00")
    assert await figures(ana, "2030-06") == ("5.200,00", "2.400,00", "2.800,00")


async def test_a_month_without_anything_has_nothing_committed(casa, ana):
    assert await figures(ana) == ("0,00", "0,00", "0,00")


async def test_more_committed_than_expected_in_is_less_than_nothing(casa, ana):
    await make(ana)
    assert await figures(ana) == ("0,00", "2.400,00", "-2.400,00")


# --- nothing twice -----------------------------------------------------------------------------------


async def test_a_previsto_that_became_a_lancamento_counts_once_where_it_happened(casa, ana):
    rent = await make(ana)
    await go_to(casa, "2026-12-28")
    # The one of January is paid ahead: it went out in December, and January no longer expects it.
    assert (await confirm(ana, rent, "2027-01")).status_code == 204
    assert await figures(ana) == ("0,00", "0,00", "0,00")
    december = await month(ana, "2026-12")
    assert (december["spending"], december["still"]["spending"]["amount"]) == ("2.400,00", "2.400,00")
    [paid] = await casa.store.find_transactions(limit=5)
    await excluded(casa.store, paid["id"])
    assert await figures(ana) == ("0,00", "2.400,00", "-2.400,00")


async def test_one_that_did_not_happen_or_ended_is_not_committed(casa, ana):
    rent, power = await make(ana), await make(ana, POWER)
    await go_to(casa, "2026-12-28")
    assert (await dismiss(ana, rent, "2027-01")).status_code == 204
    assert (await end(ana, power, "2027-02")).status_code == 200
    assert await figures(ana) == ("0,00", "210,00", "-210,00")
    assert await figures(ana, "2027-02") == ("0,00", "2.400,00", "-2.400,00")


async def test_an_estorno_to_come_lowers_what_is_committed(casa, ana):
    await make(ana)
    await entry(casa, "100", "2027-01-08", kind="refund")
    assert await figures(ana) == ("0,00", "2.300,00", "-2.300,00")


async def test_a_fatura_and_its_payment_are_never_added(casa, ana):
    cartao = await made(ana)
    await bought(ana, "2026-12-10", "300", installments=3)
    assert (await fatura(ana, cartao, "2027-01"))["fatura"]["total"] == "100,00"
    assert await figures(ana) == ("0,00", "100,00", "-100,00")
    await entry(casa, "100", "2027-01-17", kind="transfer", shop="Lua Azul", category=None)
    assert await figures(ana) == ("0,00", "100,00", "-100,00")


async def test_a_cota_is_no_commitment(casa, ana):
    await entry(casa, "10", category="Restaurantes")
    [one] = [each["id"] for each in (await ana.get("/api/categories")).json()["categories"] if each["name"] == "Restaurantes"]
    answer = await ana.post("/api/cotas", json={"categories": [one], "limit": "900"})
    assert answer.status_code == 200, answer.text
    assert await figures(ana) == ("0,00", "0,00", "0,00")


# --- what is an estimate -----------------------------------------------------------------------------


async def test_a_figure_with_an_amount_nobody_knows_yet_is_an_estimate(casa, ana):
    await a_casa(casa, ana)
    power = await make(ana, POWER)
    seen = await month(ana, "2027-01")
    assert three(seen) == ("5.200,00", "2.990,00", "2.210,00")
    assert seen["estimates"] == ["spending", "left"]
    assert [(one["name"], one["amount"], one["entries"], one["previstos"], one["estimate"]) for one in seen["categories"]] == [
        ("Casa", "2.400,00", 0, 1, False), ("Restaurantes", "300,00", 1, 0, False), ("Contas", "210,00", 0, 1, True), ("Mercado", "80,00", 1, 0, False),
    ]  # fmt: skip
    assert (seen["people"], seen["methods"]) == ([], [])
    # Once one was paid, that is what the next ones are expected to be. What was paid is no estimate.
    await go_to(casa, "2026-12-10")
    assert (await confirm(ana, power, seen="210,00", amount="250,00")).status_code == 204
    assert (await month(ana, "2027-01"))["spending"] == "3.030,00"
    december = await month(ana, "2026-12")
    assert (december["estimates"], december["still"]["spending"]) == ([], {"amount": "2.400,00", "estimate": False})


# --- this month ------------------------------------------------------------------------------------------


async def test_this_month_says_what_happened_and_what_it_still_expects(casa, ana):
    await a_casa(casa, ana)
    await make(ana, POWER)
    seen = await month(ana, "2026-12")
    assert three(seen) == ("0,00", "300,00", "-300,00")
    assert await still(ana) == ("5.200,00", "2.610,00", "2.290,00")
    assert [seen["still"][name]["estimate"] for name in ("income", "spending", "left")] == [False, True, True]
    await go_to(casa, "2026-12-05")
    for one in seen["previstos"]:
        assert (await confirm(ana, one["fixo"], seen=one["amount"], amount=one["amount"])).status_code == 204
    after = await month(ana, "2026-12")
    # The end of the month is what it was, now that everything happened as expected.
    assert (after["left"], after["still"]) == ("2.290,00", None)


async def test_what_is_late_is_expected_this_month_and_in_no_other(casa, ana):
    await make(ana)
    await go_to(casa, "2027-01-02")
    assert await still(ana, "2027-01") == ("0,00", "4.800,00", "-4.800,00")
    assert await under(ana, "2027-01", "still-spending") == ("4.800,00", [], ["Aluguel", "Aluguel"])
    december = await month(ana, "2026-12")
    assert (december["spending"], december["still"]) == ("0,00", None)
    assert await figures(ana, "2027-02") == ("0,00", "2.400,00", "-2.400,00")


async def test_a_month_begins_to_run_by_the_clock_of_the_casa(casa, ana):
    await make(ana)
    await go_to(casa, "2026-12-31", hour=23)  # January by the clock of the server
    seen = await month(ana, "2027-01")
    assert (seen["period"]["state"], seen["spending"], seen["still"]) == ("coming", "2.400,00", None)
    await go_to(casa, "2027-01-01", hour=0)
    seen = await month(ana, "2027-01")
    assert (seen["period"]["state"], seen["spending"], seen["still"]["spending"]["amount"]) == ("running", "0,00", "4.800,00")


# --- what is behind a figure -------------------------------------------------------------------------


async def test_each_figure_opens_into_what_makes_it_up(casa, ana):
    await a_casa(casa, ana)
    assert await under(ana, "2027-01", "income") == ("5.200,00", [], ["Salário"])
    assert await under(ana, "2027-01", "spending") == ("2.780,00", ["80,00", "300,00"], ["Aluguel"])
    assert await under(ana, "2027-01", "left") == ("2.420,00", ["80,00", "300,00"], ["Salário", "Aluguel"])
    for one in (await month(ana, "2027-01"))["categories"]:
        amount, entries, previstos = await under(ana, "2027-01", one["of"])
        assert (amount, len(entries), len(previstos)) == (one["amount"], one["entries"], one["previstos"])
    assert await under(ana, "2026-12", "spending") == ("300,00", ["300,00"], [])
    assert await under(ana, "2026-12", "still-income") == ("5.200,00", [], ["Salário"])
    assert await under(ana, "2026-12", "still-spending") == ("2.400,00", [], ["Aluguel"])
    assert await under(ana, "2026-12", "still-left") == ("2.500,00", ["300,00"], ["Salário", "Aluguel"])
    refused = await ana.get("/api/painel/entries", params={"period": "2027-01", "of": "still-left"})
    assert refused.status_code == 404


# --- the columns, and longer periods -----------------------------------------------------------------


async def test_the_columns_show_what_is_expected_too(casa, ana):
    await a_casa(casa, ana)
    await make(ana, POWER | {"month": "2027-01"})
    columns = (await month(ana, "2026-12"))["months"][-4:]
    assert [(one["month"], one["state"], one["spending"], one["still"], one["estimate"]) for one in columns] == [
        ("2026-12", "running", "300,00", "2.400,00", False), ("2027-01", "coming", "2.990,00", None, True),
        ("2027-02", "coming", "2.910,00", None, True), ("2027-03", "coming", "2.610,00", None, True),
    ]  # fmt: skip
    assert columns[1]["size"] == 1000 and columns[0]["size"] + columns[0]["still_size"] in (902, 903)
    for one in columns:
        assert (await month(ana, one["month"]))["spending"] == one["spending"]


async def test_a_longer_period_adds_up_what_its_months_have_committed(casa, ana):
    await a_casa(casa, ana)
    year = await month(ana, "2027")
    assert three(year) == ("62.400,00", "29.480,00", "32.920,00")  # 12 rents, 2 parcelas and 80,00
    across = await month(ana, "2026-12-01..2027-01-31")
    assert (across["spending"], across["coming"], across["still"]) == ("300,00", "2.780,00", None)
    assert await under(ana, "2026-12-01..2027-01-31", "coming") == ("2.780,00", ["80,00", "300,00"], ["Aluguel"])
    assert (await month(ana, "week:2027-01-05"))["spending"] == "2.400,00"
    assert (await month(ana, "week:2027-01-12"))["spending"] == "0,00"


# --- nheww's answers ---------------------------------------------------------------------------------


def plain(amount: str) -> str:
    return amount.replace(".", "").replace(",", ".")


async def test_nheww_is_told_what_the_painel_shows_of_a_coming_month(casa, ana):
    await a_casa(casa, ana)
    await make(ana, POWER)
    for period in ("2027-01", "2027-01-01..2027-01-31", "2027"):
        told, seen = await ask(casa, period=period), await month(ana, period)
        assert [told[name] for name in ("expected_income", "committed", "free")] == [plain(one) for one in three(seen)]
        assert told["estimates"] == ["committed", "free"] and "spending" not in told
        assert [one[1] for one in told["committed_by_category"]] == [plain(one["amount"]) for one in seen["categories"]]
    told = await ask(casa, period="2027-01")
    assert told["still_to_be_confirmed"] == [
        {"name": "Salário", "kind": "income", "day": "2027-01-05", "amount": "5200.00"},
        {"name": "Aluguel", "kind": "expense", "day": "2027-01-05", "amount": "2400.00"},
        {"name": "Luz", "kind": "expense", "day": "2027-01-10", "amount": "210.00", "estimate": True},
    ]


async def test_nheww_is_told_what_this_month_still_expects(casa, ana):
    await a_casa(casa, ana)
    told = await ask(casa, period="2026-12")
    assert (told["income"], told["spending"], told["left"]) == ("0.00", "300.00", "-300.00")
    expected = told["still_expected"]
    assert (expected["income"], expected["spending"], expected["left_at_the_end"]) == ("5200.00", "2400.00", "2500.00")
    assert [one["name"] for one in expected["what"]] == ["Salário", "Aluguel"]
    months = (await ask(casa, period="2026-12-01..2027-02-28"))["by_month"]
    assert [(one["month"], one.get("committed")) for one in months] == [("2026-12", None), ("2027-01", "2780.00"), ("2027-02", "2700.00")]


async def test_nheww_can_ask_what_is_committed_in_one_category(casa, ana):
    await a_casa(casa, ana)
    told = await ask(casa, period="2027-01", category="Casa")
    assert told["committed"] == "2400.00" and "free" not in told
    # Nobody knows who will pay the rent.
    told = await ask(casa, period="2027-01", person="Ana")
    assert told["committed"] == "380.00" and "free" not in told and "Fixos" in told["note"]
