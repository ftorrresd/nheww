"""Previstos, metas and yields on an extrato (#85): what a conferência knows without asking, because the casa expects it, told it for a
meta, or has it from the bank month after month. Over HTTP, with a scripted model. The rest of a conferência: test_correcting.py."""

from __future__ import annotations

import pytest

from tests.helpers import excluded, is_new
from tests.over_http import ana, bruno, casa  # noqa: F401 - fixtures
from tests.test_asking import code, tap
from tests.test_conferencias import begin, conta, give, items, page, tell
from tests.test_correcting import came, count, entry, figures, numbers, says, seen_as
from tests.test_fixos import POWER, RENT, SALARY, confirm, expected, go_to, make, month
from tests.test_metas import create, moved, the
from tests.test_undoing import change, ledger, undo

# ruff: noqa: F811 - pytest's fixtures are imported, and then asked for by name

RENT_PAID = ("05", "-2400.00", "Pix enviado - IMOBILIARIA SOL", "r")


@pytest.fixture
async def ana(casa):
    """In November, with a conta."""
    await go_to(casa, "2026-11-03")
    phone = await casa.logged_in("Ana")
    await conta(phone)
    return phone


# --- previstos ------------------------------------------------------------------------------------------------------


async def test_a_previsto_that_fits_is_confirmed_and_its_line_is_the_one_of_the_lancamento(casa, ana):
    await make(ana, RENT, month="2026-11")
    await go_to(casa, "2026-11-06")
    [line] = [one for one in await items(ana) if one["previsto"]]
    before = await ledger(casa, ana)
    seen = await begin(casa, ana, await give(casa, ana, ("06", "-2400.00", "Pix enviado - IMOBILIARIA SOL LTDA", "r")))
    assert (came(seen), seen["conferencia"]["step"], casa.llm.settled) == (["added"], "finished", [])
    assert await expected(ana, "2026-11") == [("Aluguel", "confirmed", "2026-11-05", "2.400,00")]
    made = await entry(ana, numbers(seen)[0])
    assert (made["entry"]["counterparty"], made["entry"]["category"], made["description"], made["method_code"]) == ("Imobiliária Sol", "Casa", "Aluguel", "pix")
    [there] = [one for one in await items(ana) if one["id"] == line["id"]]
    assert there["entry"]["number"] == numbers(seen)[0] and not there["previsto"] and there["by"] is None
    assert (await figures(ana))["spending"] == "2.400,00"
    await undo(ana, seen)
    [there] = [one for one in await items(ana) if one["id"] == line["id"]]
    assert there | {"changed": 0} == line | {"changed": 0} and await ledger(casa, ana) == before


async def test_a_salary_is_confirmed_in_the_same_way(casa, ana):
    await make(ana, SALARY, month="2026-11")
    seen = await begin(casa, ana, await give(casa, ana, ("05", "5200.00", "Transferência recebida - HORIZONTE AZUL SERVICOS", "s")))
    assert came(seen) == ["added"] and seen["movimentos"][0]["entry"]["kind"] == "income"
    assert await expected(ana, "2026-11") == [("Salário", "confirmed", "2026-11-05", "5.200,00")]
    assert (await figures(ana))["income"] == "5.200,00"


async def test_one_that_varies_is_confirmed_with_what_it_came_to(casa, ana):
    """Its amount says little, so the words of the bank alone are not enough: the model says who it is."""
    await make(ana, POWER, month="2026-11")
    casa.llm.settles = [says(ENERG_VALE_SA=lambda m: is_new(m, "Energia do Vale", "Contas", method="direct_debit"))]
    seen = await begin(casa, ana, await give(casa, ana, ("12", "-198.75", "DEB AUTOM - ENERG VALE SA", "p")))
    assert came(seen) == ["added"] and await expected(ana, "2026-11") == [("Luz", "confirmed", "2026-11-10", "198,75")]
    assert '"Energia do Vale"' in casa.llm.settled[0][-1]["content"]  # it knows whom the casa pays


@pytest.mark.parametrize(("day", "amount"), [("05", "2650.00"), ("18", "2400.00")])
async def test_one_that_may_be_it_is_asked_about(casa, ana, day, amount):
    await make(ana, RENT, month="2026-11")
    casa.llm.settles = [says(IMOBILIARIA_SOL=lambda m: is_new(m, "Imobiliária Sol", "Casa"))]
    seen = await begin(casa, ana, await give(casa, ana, (day, f"-{amount}", RENT_PAID[2], "r")))
    [question] = seen["questions"]
    assert came(seen) == ["waits"] and count(casa) == 0 and "É o fixo Aluguel, previsto para 05/11?" in question["said"]
    await tap(ana, question, code(question, "Sim"))
    assert [one[1] for one in await expected(ana, "2026-11")] == ["confirmed"] and count(casa) == 1


async def test_what_somebody_confirmed_on_another_day_is_corrected_and_not_doubled(casa, ana):
    fixo = await make(ana, RENT, month="2026-11")
    await go_to(casa, "2026-11-19")
    assert (await confirm(ana, fixo, "2026-11")).status_code == 204
    before = await ledger(casa, ana)
    seen = await begin(casa, ana, await give(casa, ana, RENT_PAID))
    assert (came(seen), count(casa)) == (["corrected"], 1)
    assert await expected(ana, "2026-11") == [("Aluguel", "confirmed", "2026-11-05", "2.400,00")]
    assert (await entry(ana, numbers(seen)[0]))["entry"]["date"] == "2026-11-05"
    await undo(ana, seen)
    assert await ledger(casa, ana) == before


@pytest.mark.parametrize("day", ["2026-11-10", "2026-11-24"])
async def test_and_one_with_an_estimate_gets_the_real_amount(casa, ana, day):
    fixo = await make(ana, POWER, month="2026-11")
    await go_to(casa, day)
    assert (await confirm(ana, fixo, "2026-11", seen="210,00", amount="210,00")).status_code == 204
    seen = await begin(casa, ana, await give(casa, ana, ("10", "-287.31", "DEB AUTOM - ENERGIA DO VALE", "p")))
    assert (came(seen), count(casa)) == (["corrected"], 1)
    assert await expected(ana, "2026-11") == [("Luz", "confirmed", "2026-11-10", "287,31")]


async def test_the_rent_of_another_month_is_not_taken_for_it(casa, ana):
    """November's was confirmed late, on the day before December's is paid."""
    fixo = await make(ana, RENT, month="2026-11")
    await go_to(casa, "2026-12-03")
    assert (await confirm(ana, fixo, "2026-11")).status_code == 204
    late = casa.db.value("SELECT max(id) FROM transactions")
    seen = await begin(casa, ana, await give(casa, ana, ("20261204", *RENT_PAID[1:]), first="20261201", last="20261204"))
    [question] = seen["questions"]
    assert came(seen) == ["waits"] and "É o mesmo que Imobiliária Sol" in question["said"]
    await tap(ana, question, "other")
    assert await expected(ana, "2026-12") == [("Aluguel", "confirmed", "2026-12-05", "2.400,00")]
    assert (await entry(ana, late))["entry"]["date"] == "2026-12-03" and count(casa) == 2


# --- yields ---------------------------------------------------------------------------------------------------------

YIELDS = [(f"{day:02}", "0.10", "RENDIMENTOS", f"y{day}") for day in range(1, 31)]


async def the_yield(phone, seen: dict) -> dict:
    """The one lançamento that all of its yields are."""
    [number] = {one["entry"]["number"] for one in seen["movimentos"] if one["entry"]}
    return await entry(phone, number)


async def test_the_yields_of_a_month_are_one_lancamento_with_their_sum(casa, ana):
    seen = await begin(casa, ana, await give(casa, ana, *YIELDS))
    assert (set(came(seen)), seen["conferencia"]["step"], seen["conferencia"]["added"], count(casa)) == ({"added"}, "finished", 1, 1)
    assert casa.llm.settled == [] and seen["questions"] == []
    one = await the_yield(ana, seen)
    assert (one["entry"]["kind"], one["entry"]["counterparty"], one["description"], one["entry"]["amount"], one["entry"]["date"], one["conta"]) == (
        "income", "Nubank", "Rendimento de novembro", "3,00", "2026-11-30", "Nubank da Ana",
    )  # fmt: skip
    assert (await figures(ana))["income"] == "3,00"


@pytest.mark.parametrize("second", [YIELDS, YIELDS[15:], YIELDS[10:], YIELDS[10:20]], ids=["the month", "the rest", "overlapping", "inside"])
async def test_another_extrato_of_the_month_adds_only_what_was_not_counted(casa, ana, second):
    first = await begin(casa, ana, await give(casa, ana, *YIELDS[:15], last="20261115"))
    assert (await the_yield(ana, first))["entry"]["amount"] == "1,50"
    since = f"202611{second[0][0]}"
    given = await give(casa, ana, *second, key="2", first=since, last=f"202611{second[-1][0]}")
    seen = await begin(casa, ana, given)
    amount, day = ("2,00", "20") if second == YIELDS[10:20] else ("3,00", "30")
    one = await the_yield(ana, seen)
    assert (one["entry"]["amount"], one["entry"]["date"], count(casa)) == (amount, f"2026-11-{day}", 1)
    assert set(came(seen)) == ({"added"} if second[0][0] == "16" else {"added", "right"}) and seen["conferencia"]["added"] == 1
    # Sent once more, it has nothing new.
    again = await begin(casa, ana, await give(casa, ana, *second, key="3", first=since, last=f"202611{second[-1][0]}"))
    assert set(came(again)) == {"right"} and again["conferencia"]["right"] == 1 and (await figures(ana))["income"] == amount


async def test_each_month_and_each_conta_has_its_own(casa, ana):
    await conta(ana, name="Lua da Ana", bank="Banco Lua", number="777-1")
    october = ("20261031", "0.40", "RENDIMENTOS", "o")
    await begin(casa, ana, await give(casa, ana, october, *YIELDS[:3], first="20261001"))
    await begin(casa, ana, await give(casa, ana, ("04", "7.00", "REND PAGO APLIC AUT MAIS", "z"), key="2", bank="999", org="Banco Lua", number="777-1"))
    assert ((await month(ana, "2026-10"))["income"], (await figures(ana))["income"], count(casa)) == ("0,40", "7,30", 3)


@pytest.mark.parametrize("text", ["IR S/ RENDIMENTO", "IRRF", "IOF S/ APLICACAO", "IMPOSTO DE RENDA RETIDO NA FONTE", "ESTORNO DE RENDIMENTO"])
async def test_tax_on_a_line_of_its_own_and_a_yield_that_is_taken_back_are_part_of_it(casa, ana, text):
    seen = await begin(casa, ana, await give(casa, ana, ("10", "-0.45", text, "t"), ("10", "2.00", "RENDIMENTOS", "a"), ("20", "1.00", "RENDIMENTOS", "b")))
    assert (await the_yield(ana, seen))["entry"]["amount"] == "2,55" and count(casa) == 1 and casa.llm.settled == []


async def test_the_iof_of_a_limit_is_a_gasto(casa, ana):
    casa.llm.settles = [says(**{"IOF_S/_UTILIZACAO_LIMITE": lambda m: is_new(m, "Nubank", "Contas", description="IOF")})]
    seen = await begin(casa, ana, await give(casa, ana, ("10", "-0.45", "IOF S/ UTILIZACAO LIMITE", "t"), ("10", "2.00", "RENDIMENTOS", "a")))
    assert [one["entry"]["amount"] for one in seen["movimentos"]] == ["0,45", "2,00"]


@pytest.mark.parametrize("text", ["IR S/ RENDIMENTO", "IR APLICACAO CDB"])
async def test_a_tax_with_no_yield_to_take_it_from_is_a_gasto(casa, ana, text):
    casa.llm.settles = [lambda there: [is_new(m, "Nubank", "Contas", description="Imposto") for m in there.values()]]
    seen = await begin(casa, ana, await give(casa, ana, ("10", "-0.45", text, "t")))
    assert (seen["movimentos"][0]["entry"]["kind"], seen["movimentos"][0]["entry"]["amount"]) == ("expense", "0,45")


async def test_what_would_leave_a_month_below_zero_stays_out_of_the_sum(casa, ana):
    """No lançamento is of less than nothing. A person says what it was."""
    seen = await begin(casa, ana, await give(casa, ana, ("02", "0.50", "RENDIMENTOS", "a"), ("03", "-9.00", "ESTORNO DE RENDIMENTO", "b")))
    assert came(seen) == ["added", "waits"] and (await the_yield(ana, seen))["entry"]["amount"] == "0,50"
    [question] = seen["questions"]
    assert question["said"] == "Saída de R$ 9,00, em 03/11. O banco pegou de volta um rendimento?"


async def test_a_yield_that_somebody_had_told_becomes_the_one_of_the_month(casa, ana):
    told = await tell(casa, "2026-11-28", "3.50", "Nubank", kind="income", category=None, method="other")
    await change(casa, ana, told, description="Rendimento da conta")
    before = await ledger(casa, ana)
    seen = await begin(casa, ana, await give(casa, ana, *YIELDS))
    one = await the_yield(ana, seen)
    assert (one["entry"]["number"], one["entry"]["amount"], one["description"], count(casa)) == (told, "3,00", "Rendimento da conta", 1)
    assert set(came(seen)) == {"corrected"} and seen["movimentos"][0]["was"]["amount"] == "3,50" and seen["conferencia"]["corrected"] == 1
    await undo(ana, seen)
    assert await ledger(casa, ana) == before


async def test_what_a_person_made_of_it_is_left(casa, ana):
    first = await begin(casa, ana, await give(casa, ana, *YIELDS[:15], last="20261115"))
    number = (await the_yield(ana, first))["entry"]["number"]
    await change(casa, ana, number, amount="9,99", description="Rendeu isto")
    seen = await begin(casa, ana, await give(casa, ana, *YIELDS, key="2"))
    one = await the_yield(ana, seen)
    assert (one["entry"]["amount"], one["description"], one["entry"]["date"], count(casa)) == ("9,99", "Rendeu isto", "2026-11-30", 1)
    assert one["bank"]["amount"] == "3,00" and one["bank"]["adds_up"] == 30


async def test_one_that_a_person_excluded_does_not_come_back(casa, ana):
    first = await begin(casa, ana, await give(casa, ana, *YIELDS[:15], last="20261115"))
    await excluded(casa.store, numbers(first)[0])
    seen = await begin(casa, ana, await give(casa, ana, *YIELDS, key="2"))
    assert set(came(seen)) == {"out"} and count(casa) == 0


async def test_undoing_takes_the_yields_out(casa, ana):
    before = await ledger(casa, ana)
    seen = await begin(casa, ana, await give(casa, ana, *YIELDS))
    await undo(ana, seen)
    assert count(casa) == 0 and (await ledger(casa, ana))["painel"] == before["painel"]


@pytest.mark.parametrize("overlap", [False, True])
@pytest.mark.parametrize("which", [0, 1])
async def test_undoing_one_of_two_leaves_the_sum_of_the_other(casa, ana, which, overlap):
    first = await begin(casa, ana, await give(casa, ana, *YIELDS[:15], last="20261115"))
    start = 10 if overlap else 15
    second = await begin(casa, ana, await give(casa, ana, *YIELDS[start:], key="2", first=f"202611{start + 1}"))
    those = [first, second]
    told = (await page(ana, seen_as(those[which])))["undoing"]
    assert [told[name] for name in ("back", "out", "elsewhere", "less")] == ([1, 0, 0, 0] if which else [0, 0, 0, 1])
    await undo(ana, those[which])
    left = await page(ana, seen_as(those[1 - which]))
    one = await the_yield(ana, left)
    expected_sum = "1,50" if which else ("2,00" if overlap else "1,50")
    assert (one["entry"]["amount"], one["entry"]["date"], count(casa)) == (expected_sum, "2026-11-15" if which else "2026-11-30", 1)
    await undo(ana, those[1 - which])
    assert count(casa) == 0 and (await figures(ana))["income"] == "0,00"


async def test_of_three_the_first_can_go_and_then_the_last(casa, ana):
    given = []
    for key, part in enumerate((YIELDS[:10], YIELDS[10:20], YIELDS[20:])):
        given.append(await begin(casa, ana, await give(casa, ana, *part, key=str(key), first=f"202611{part[0][0]}", last=f"202611{part[-1][0]}")))
    await undo(ana, given[0])
    assert (await figures(ana))["income"] == "2,00"
    await undo(ana, given[2])
    one = await the_yield(ana, await page(ana, seen_as(given[1])))
    assert (one["entry"]["amount"], one["entry"]["date"]) == ("1,00", "2026-11-20")
    await undo(ana, given[1])
    assert count(casa) == 0


async def test_when_only_the_tax_is_left_it_is_asked_about(casa, ana):
    first = await begin(casa, ana, await give(casa, ana, ("02", "5.00", "RENDIMENTOS", "a"), last="20261115"))
    second = await begin(casa, ana, await give(casa, ana, ("20", "-0.50", "IR S/ RENDIMENTO", "t"), key="2", first="20261116"))
    assert (await figures(ana))["income"] == "4,50"
    await undo(ana, first)
    seen = await page(ana, seen_as(second))
    assert came(seen) == ["waits"] and count(casa) == 0 and len(seen["questions"]) == 1


# --- metas ----------------------------------------------------------------------------------------------------------


@pytest.mark.parametrize(("what", "amount", "text"), [("in", "-300.00", "Aplicação RDB"), ("out", "120.00", "Resgate RDB"), ("in", "-300.00", "Pix enviado - ANA PRADO LIMA")])
async def test_money_told_for_a_meta_is_linked_and_the_meta_does_not_change(casa, ana, what, amount, text):
    await go_to(casa, "2026-12-01")
    await conta(ana, name="Lua da Ana", bank="Banco Lua", number="777-1", holders=["Ana Prado Lima"])
    meta = await create(ana)
    await moved(ana, meta, "500,00", date="2026-11-01")
    told = await moved(ana, meta, amount.strip("-"), what, date="2026-11-03")
    before, painel = await the(ana), await month(ana, "2026-11")
    seen = await begin(casa, ana, await give(casa, ana, ("05", amount, text, "m")))
    [one] = seen["movimentos"]
    assert (one["came"], one["entry"], seen["conferencia"]["right"], seen["conferencia"]["step"], count(casa)) == ("right", None, 1, "finished", 0)
    assert (one["saving"]["number"], one["saving"]["name"], one["saving"]["what"]) == (told["number"], "Viagem", what)
    assert await the(ana) == before and await month(ana, "2026-11") | {"ledger": 0} == painel | {"ledger": 0}
    await undo(ana, seen)
    assert await the(ana) == before and (await page(ana, seen_as(seen)))["movimentos"][0]["saving"] is None


@pytest.mark.parametrize("told", [{"amount": "300,01"}, {"date": "2026-11-01"}, {"date": "2026-11-06"}, {"what": "out"}, None])
async def test_what_nobody_told_for_a_meta_is_a_transferencia(casa, ana, told):
    await go_to(casa, "2026-12-01")
    meta = await create(ana)
    await moved(ana, meta, "900,00", date="2026-10-01")
    if told:
        await moved(ana, meta, **({"amount": "300,00", "date": "2026-11-05"} | told))
    before = await the(ana)
    seen = await begin(casa, ana, await give(casa, ana, ("05", "-300.00", "Aplicação RDB", "m"), ("09", "50.00", "RESGATE CDB", "n")))
    assert came(seen) == ["added", "added"] and seen["questions"] == [] and casa.llm.settled == []
    one, back = [await entry(ana, number) for number in numbers(seen)]
    assert (one["entry"]["kind"], one["entry"]["counterparty"], one["description"], one["conta"], one["to_conta"]) == ("transfer", "Nubank", "Aplicação", "Nubank da Ana", None)
    assert (back["entry"]["kind"], back["description"], back["conta"], back["to_conta"]) == ("transfer", "Resgate", None, "Nubank da Ana")
    assert await the(ana) == before and (await month(ana, "2026-11"))["spending"] == "0,00"


async def test_one_that_was_told_once_is_one_movimento_and_the_same_one_on_every_extrato(casa, ana):
    await go_to(casa, "2026-12-01")
    meta = await create(ana)
    told = (await moved(ana, meta, "300,00", date="2026-11-05"))["number"]
    twice = [("05", "-300.00", "Aplicação RDB", "m"), ("05", "-300.00", "Aplicação RDB", "n")]
    first = await begin(casa, ana, await give(casa, ana, *twice))
    assert sorted(came(first)) == ["added", "right"] and count(casa) == 1
    again = await begin(casa, ana, await give(casa, ana, *twice, key="2"))
    assert came(again) == ["right", "right"] and count(casa) == 1
    await undo(ana, first)
    [saved] = [one["saving"]["number"] for one in (await page(ana, seen_as(again)))["movimentos"] if one["saving"]]
    assert saved == told and count(casa) == 1


async def test_a_meta_told_while_it_is_asked_about_answers_it(casa, ana):
    await go_to(casa, "2026-12-01")
    await conta(ana, name="Lua da Ana", bank="Banco Lua", number="777-1", holders=["Ana Prado Lima"])
    seen = await begin(casa, ana, await give(casa, ana, ("05", "-300.00", "Pix enviado - ANA PRADO LIMA", "m")))
    assert len(seen["questions"]) == 1
    await moved(ana, await create(ana), "300,00", date="2026-11-05")
    await casa.engine.idle()
    seen = await page(ana, seen_as(seen))
    assert came(seen) == ["right"] and seen["movimentos"][0]["saving"]["name"] == "Viagem" and seen["conferencia"]["step"] == "finished"


async def test_the_extrato_of_the_poupanca_has_the_other_side_of_it(casa, ana):
    await go_to(casa, "2026-12-01")
    await conta(ana, name="Poupança", bank="Banco Lua", number="777-1", kind="savings")
    await moved(ana, await create(ana), "300,00", date="2026-11-05")
    seen = await begin(casa, ana, await give(casa, ana, ("05", "300.00", "Aplicação poupança", "m"), bank="999", org="Banco Lua", number="777-1", kind="SAVINGS"))
    assert came(seen) == ["right"] and seen["movimentos"][0]["saving"]["name"] == "Viagem"
    seen = await begin(casa, ana, await give(casa, ana, ("05", "-300.00", "Aplicação poupança", "m"), key="2"))
    assert came(seen) == ["right"] and seen["movimentos"][0]["saving"]["name"] == "Viagem"


async def test_one_that_is_excluded_from_the_meta_leaves_the_movimento_out(casa, ana):
    await go_to(casa, "2026-12-01")
    meta = await create(ana)
    told = (await moved(ana, meta, "300,00", date="2026-11-05"))
    seen = await begin(casa, ana, await give(casa, ana, ("05", "-300.00", "Aplicação RDB", "m")))
    now = (await ana.get(f"/api/savings/{told['number']}")).json()
    assert (await ana.post(f"/api/savings/{told['number']}/exclude", json={"revision": now["revision"]})).status_code == 200
    assert came(await page(ana, seen_as(seen))) == ["out"] and count(casa) == 0
