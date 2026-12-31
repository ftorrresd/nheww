"""Parcelas on a fatura (#83): which purchase each is of, what is recorded of one that nobody told, what a later fatura and an earlier one do to it, what
is asked when one does not come, its estornos, and undoing. Over HTTP, as in test_faturas.py. What the words of a bank say: test_cardwords.py."""

from __future__ import annotations

import pytest

from tests.helpers import is_doubt, is_entry, is_new
from tests.over_http import ana, bruno, casa  # noqa: F401 - fixtures
from tests.test_adding import added
from tests.test_asking import labels, tap
from tests.test_cartoes import bought, fatura
from tests.test_conferencias import begin, page
from tests.test_correcting import came, count, entry, figures
from tests.test_fatura_files import read, table
from tests.test_faturas import checked, lua_azul, the_fatura
from tests.test_fixos import confirm, go_to, make
from tests.test_undoing import change, ledger, told_of, undo

# ruff: noqa: F811 - pytest's fixtures are imported, and then asked for by name

MONTHS = {  # of a fatura that closes on the 28th: its first day, and its last
    "2026-09": ("20260828", "20260927"), "2026-10": ("20260928", "20261027"), "2026-11": ("20261028", "20261127"),
    "2026-12": ("20261128", "20261227"), "2027-01": ("20261228", "20270127"), "2027-02": ("20270128", "20270227"),
}
FRIDGE = "MAGALU *GELADEIRA SAO PAULO"


def of(month: str, *lines: tuple, total: float | None = None, **more) -> str:
    """The closed fatura of a month."""
    first, last = MONTHS[month]
    total = -sum(float(line[1]) for line in lines) if total is None else total
    return the_fatura(*lines, total=total, first=first, last=last, **more)


def third(which: int = 3, amount: str = "300.00", day: str = "20260910", shop: str = FRIDGE, count: int = 10) -> tuple:
    return (day, f"-{amount}", f"{shop} {which:02}/{count:02}")


def knows(shop: str = "Magalu", category: str = "Casa", description: str = "Geladeira"):
    """The model says that all it is asked about are new purchases of this shop."""
    return lambda there: [is_new(m, shop, category, description=description, method="credit_card") for m in there.values()]


async def fridge(phone, date: str = "2026-09-10", amount: str = "3000", shop: str = "Magalu", **more) -> int:
    """Told with the form, in ten times unless it says otherwise."""
    return (await bought(phone, date, amount, counterparty=shop, **{"installments": 10, **more}))["entry"]["number"]


async def parcelas(phone, number: int) -> list[tuple]:
    detail = (await phone.get(f"/api/entries/{number}", params={"whole": "1"})).json()
    return [(one["which"], one["amount"], one["date"]) for one in detail["purchase"] if not one["excluded"]]


def purchases(casa) -> int:
    return casa.db.value("SELECT count(DISTINCT purchase_id) FROM transactions WHERE status = 'confirmed'")


async def spent(phone, *months: str) -> list[str]:
    return [(await figures(phone, month))["spending"] for month in months]


# --- which purchase it is -------------------------------------------------------------------------------------------


@pytest.mark.parametrize("shop", ["Magalu", "Loja Azul"], ids=["the same shop", "another name for it"])
async def test_a_purchase_that_was_told_has_its_parcela_on_the_fatura(casa, ana, shop):
    cartao = await lua_azul(ana)
    told = await fridge(ana, shop=shop)
    before = await parcelas(ana, told)
    seen = await checked(casa, ana, of("2026-11", third()))
    assert (came(seen), seen["conferencia"]["step"], count(casa)) == (["right"], "finished", 10)
    assert seen["movimentos"][0]["entry"]["method"] == "Crédito, parcela 3 de 10"
    assert await parcelas(ana, told) == before and before[2] == (3, "300,00", "2026-11-10")
    now = await fatura(ana, cartao, "2026-11")
    assert (now["fatura"]["total"], [one["amount"] for one in now["entries"]], now["not_there"]) == ("300,00", ["300,00"], [])


# --- nobody told it ---------------------------------------------------------------------------------------------------


async def test_one_that_nobody_told_is_recorded_with_those_to_come(casa, ana):
    cartao = await lua_azul(ana)
    before = await spent(ana, "2026-09", "2026-10", "2026-11", "2026-12", "2027-06", "2027-07")
    casa.llm.settles = [knows()]
    seen = await checked(casa, ana, of("2026-11", third()))
    [one] = seen["movimentos"]
    assert (one["came"], one["follow"], count(casa), purchases(casa)) == ("added", 7, 8, 1)
    number = one["entry"]["number"]
    assert [(n, day) for n, _, day in await parcelas(ana, number)] == [
        (3, "2026-11-10"), (4, "2026-12-10"), (5, "2027-01-10"), (6, "2027-02-10"), (7, "2027-03-10"), (8, "2027-04-10"), (9, "2027-05-10"), (10, "2027-06-10")]
    assert before == ["0,00"] * 6
    assert await spent(ana, "2026-09", "2026-10", "2026-11", "2026-12") == ["0,00", "0,00", "300,00", "300,00"]
    assert [(await fatura(ana, cartao, month))["fatura"]["total"] for month in ("2026-10", "2026-11", "2026-12", "2027-06", "2027-07")] == ["0,00", "300,00", "300,00", "300,00", "0,00"]
    detail = await entry(ana, number)
    assert (detail["unknown_parcelas"], detail["description"]) == ([1, 2], "Geladeira")


async def test_the_number_of_one_is_in_the_name_of_none(casa, ana):
    """The model says the words of the bank back."""
    await lua_azul(ana)
    casa.llm.settles = [knows("Magalu 03/10", description="Geladeira (Parcela 03 de 10)")]
    seen = await checked(casa, ana, of("2026-11", third()))
    detail = await entry(ana, seen["movimentos"][0]["entry"]["number"])
    assert (seen["movimentos"][0]["entry"]["counterparty"], detail["description"]) == ("Magalu", "Geladeira")


async def test_the_next_fatura_confirms_one_and_corrects_its_cents(casa, ana):
    cartao = await lua_azul(ana)
    casa.llm.settles = [knows()]
    number = (await checked(casa, ana, of("2026-10", third(2, "300.00"))))["movimentos"][0]["entry"]["number"]
    seen = await checked(casa, ana, of("2026-11", third(3, "300.04")), key="2")
    assert (came(seen), count(casa), purchases(casa)) == (["corrected"], 9, 1)
    assert [(n, amount) for n, amount, _ in await parcelas(ana, number)][:3] == [(2, "300,00"), (3, "300,04"), (4, "300,00")]
    assert [(await fatura(ana, cartao, month))["fatura"]["total"] for month in ("2026-10", "2026-11", "2026-12")] == ["300,00", "300,04", "300,00"]


async def test_an_earlier_fatura_sent_later_adds_the_parcela_it_has(casa, ana):
    cartao = await lua_azul(ana)
    casa.llm.settles = [knows()]
    number = (await checked(casa, ana, of("2026-11", third())))["movimentos"][0]["entry"]["number"]
    assert (await entry(ana, number))["unknown_parcelas"] == [1, 2]
    seen = await checked(casa, ana, of("2026-10", third(2, "300.03")), key="2")
    assert (came(seen), seen["movimentos"][0]["follow"], count(casa), purchases(casa)) == (["added"], 0, 9, 1)
    assert (await parcelas(ana, number))[:2] == [(2, "300,03", "2026-10-10"), (3, "300,00", "2026-11-10")]
    assert (await fatura(ana, cartao, "2026-10"))["fatura"]["total"] == "300,03"
    assert (await entry(ana, number))["unknown_parcelas"] == [1]


@pytest.mark.parametrize("day", ["20260910", "20261110", "20261028"], ids=["of the purchase", "of the parcela", "the first of the cycle"])
async def test_each_parcela_is_on_the_fatura_that_has_it(casa, ana, day):
    cartao = await lua_azul(ana)
    casa.llm.settles = [knows()]
    await checked(casa, ana, of("2026-11", third(day=day)))
    assert [(await fatura(ana, cartao, month))["fatura"]["total"] for month in ("2026-10", "2026-11", "2026-12", "2027-01", "2027-06", "2027-07")] == ["0,00", "300,00", "300,00", "300,00", "300,00", "0,00"]


async def test_several_faturas_at_once_are_one_purchase(casa, ana):
    await lua_azul(ana)
    casa.llm.settles = [knows()]
    seen = await checked(casa, ana, of("2026-11", third(3)), of("2026-10", third(2)), of("2026-09", third(1)))
    assert (sorted(came(seen)), count(casa), purchases(casa), seen["conferencia"]["step"]) == (["added", "right", "right"], 10, 1, "finished")


# --- two that are equal -----------------------------------------------------------------------------------------------


@pytest.mark.parametrize("told", [0, 1, 2])
async def test_two_equal_purchases_stay_two(casa, ana, told):
    cartao = await lua_azul(ana)
    for n in range(told):
        await fridge(ana, date=f"2026-09-{10 + 2 * n}", seen=[1])
    casa.llm.settles = [knows()]
    await checked(casa, ana, of("2026-10", third(2), third(2)))
    assert purchases(casa) == 2
    for n, (month, which) in enumerate([("2026-11", 3), ("2026-09", 1)], 2):
        seen = await checked(casa, ana, of(month, third(which), third(which)), key=str(n))
        assert (seen["conferencia"]["step"], purchases(casa)) == ("finished", 2)
        assert (await fatura(ana, cartao, month))["fatura"]["total"] == "600,00"
    assert count(casa) == 20
    assert await spent(ana, "2026-12") == ["600,00"]


# --- the sum ------------------------------------------------------------------------------------------------------------


async def test_the_sum_of_the_fatura_counts_the_parcela(casa, ana):
    await lua_azul(ana)
    await fridge(ana)
    seen = await checked(casa, ana, of("2026-11", third(), total=300))
    assert seen["conferencia"]["extratos"][0]["off"] == "0,00"


# --- told in another way -----------------------------------------------------------------------------------------------------


async def test_a_purchase_told_whole_is_divided(casa, ana):
    await lua_azul(ana)
    told = await fridge(ana, installments=1)
    before = await ledger(casa, ana)
    seen = await checked(casa, ana, of("2026-09", third(1, "300.00")))
    assert (came(seen), count(casa), purchases(casa)) == (["corrected"], 10, 1)
    assert [(n, amount) for n, amount, _ in await parcelas(ana, told)] == [(n, "300,00") for n in range(1, 11)]
    assert await spent(ana, "2026-10", "2026-11") == ["300,00", "300,00"]
    await undo(ana, seen)
    assert await ledger(casa, ana) == before


async def test_one_parcela_told_alone_is_asked_about(casa, ana):
    await lua_azul(ana)
    told = await fridge(ana, date="2026-11-10", amount="300", installments=1)
    before = await ledger(casa, ana)
    casa.llm.settles = [lambda there: [is_entry(m, told) for m in there.values()]]
    seen = await checked(casa, ana, of("2026-11", third()))
    [question] = seen["questions"]
    assert question["said"] == "Parcela 3 de 10 de uma compra em Magalu Geladeira Sao Paulo: R$ 300,00, em 10/09. É da compra Magalu, R$ 300,00, 10/11, que já está registrada?"
    assert labels(question) == ["É essa", "É outra compra"]
    asked = casa.llm.settled[0][1]["content"]
    assert "installment 3 of 10" in asked and f"E{told} |" in asked  # it knows that the amount is of one parcela
    await tap(ana, question, f"same:{told}")
    assert [n for n, _, _ in await parcelas(ana, told)] == [3, 4, 5, 6, 7, 8, 9, 10]
    await undo(ana, seen)
    assert await ledger(casa, ana) == before


async def test_another_number_of_parcelas_is_asked_about(casa, ana):
    await lua_azul(ana)
    told = await fridge(ana, installments=12)
    before = await ledger(casa, ana)
    casa.llm.settles = [lambda there: [is_doubt(m, "which", may_be=[told]) for m in there.values()]]
    seen = await checked(casa, ana, of("2026-11", third()))
    [question] = seen["questions"]
    assert question["by_tap"]
    await tap(ana, question, f"same:{told}")
    assert [(n, amount) for n, amount, _ in await parcelas(ana, told)] == [(n, "300,00") for n in range(1, 11)]
    assert await spent(ana, "2026-11", "2026-12") == ["300,00", "300,00"]
    await undo(ana, seen)
    assert await ledger(casa, ana) == before


async def test_juros_are_of_the_parcela_that_has_them(casa, ana):
    await lua_azul(ana)
    told = await fridge(ana)
    seen = await checked(casa, ana, of("2026-11", third(amount="310.00")))
    assert came(seen) == ["corrected"]
    assert [amount for _, amount, _ in await parcelas(ana, told)][1:4] == ["300,00", "310,00", "300,00"]


async def test_one_that_a_person_excluded_stays_out(casa, ana):
    await lua_azul(ana)
    told = await fridge(ana)
    revision = (await casa.store.marks([told], whole=True))[told]["revision"]
    answer = await ana.post(f"/api/entries/{told}/exclude", json={"revision": revision, "whole": True})
    assert answer.status_code == 200, answer.text
    seen = await checked(casa, ana, of("2026-11", third()))
    assert (came(seen), purchases(casa)) == (["out"], 0)


# --- one that did not come -----------------------------------------------------------------------------------------------

OTHER = ("20261105", "-45.90", "POSTO DO SOL")


async def without_the_third(casa, phone, **more) -> tuple[int, dict]:
    """The fatura of November should have 3 of 10, and has it not."""
    told = await fridge(phone, **more)
    casa.llm.settles = [knows("Posto do Sol", "Transporte", "Gasolina")]
    return told, await checked(casa, phone, of("2026-11", OTHER))


async def test_a_parcela_that_is_not_there_is_asked_about(casa, ana):
    cartao = await lua_azul(ana)
    told, seen = await without_the_third(casa, ana)
    assert (seen["conferencia"]["step"], seen["conferencia"]["not_come"], seen["conferencia"]["waits"]) == ("asking", 1, 0)
    [question] = seen["questions"]
    assert question["said"] == "A parcela 3 de 10 de Magalu, R$ 300,00, não veio na fatura de novembro. O que aconteceu?"
    assert (labels(question), question["by_tap"]) == (["Ainda vai vir", "Já foi paga antes", "A compra foi cancelada"], True)
    # Until somebody says so nothing changes.
    assert await spent(ana, "2026-11", "2026-12") == ["345,90", "300,00"]
    now = await fatura(ana, cartao, "2026-11")
    assert (now["fatura"]["total"], now["not_there"]) == ("45,90", [told + 2])


async def test_it_is_still_to_come(casa, ana):
    cartao = await lua_azul(ana)
    told, seen = await without_the_third(casa, ana)
    before = await parcelas(ana, told)
    done = await tap(ana, seen["questions"][0], "later")
    assert (done["said"], done["conferencia"]["step"]) == ("Passei as parcelas 3 a 10 um mês para a frente.", "finished")
    now = await parcelas(ana, told)
    assert [day for _, _, day in now][:4] == ["2026-09-10", "2026-10-10", "2026-12-10", "2027-01-10"]
    assert [(await fatura(ana, cartao, month))["fatura"]["total"] for month in ("2026-12", "2027-07", "2027-08")] == ["300,00", "300,00", "0,00"]
    # It comes with the next one, and is the same purchase.
    later = await checked(casa, ana, of("2026-12", third()), key="2")
    assert (came(later), later["conferencia"]["step"], purchases(casa)) == (["right"], "finished", 1)
    assert await parcelas(ana, told) == now
    await undo(ana, later)
    await undo(ana, seen)
    assert await parcelas(ana, told) == before


async def test_a_second_fatura_without_it_asks_again(casa, ana):
    await lua_azul(ana)
    _, seen = await without_the_third(casa, ana)
    await tap(ana, seen["questions"][0], "later")
    await go_to(casa, "2027-01-02")
    casa.llm.settles = [knows("Posto do Sol", "Transporte", "Gasolina")]
    again = await checked(casa, ana, of("2026-12", ("20261205", "-50.00", "POSTO DO SOL")), key="2")
    assert [one["said"] for one in again["questions"]] == ["A parcela 3 de 10 de Magalu, R$ 300,00, não veio na fatura de dezembro. O que aconteceu?"]


async def test_the_purchase_was_cancelled(casa, ana):
    await lua_azul(ana)
    told, seen = await without_the_third(casa, ana)
    before = await ledger(casa, ana)
    done = await tap(ana, seen["questions"][0], "cancelled")
    assert (done["said"], done["conferencia"]["step"]) == ("Excluí as parcelas 3 a 10.", "finished")
    assert [n for n, _, _ in await parcelas(ana, told)] == [1, 2]
    assert await spent(ana, "2026-10", "2026-11", "2026-12") == ["300,00", "45,90", "0,00"]
    await undo(ana, seen)
    assert len(await parcelas(ana, told)) == 10
    assert len(before["transactions"]) == 11


async def test_it_was_paid_before_on_a_fatura_that_nobody_sent(casa, ana):
    cartao = await lua_azul(ana)
    told, seen = await without_the_third(casa, ana)
    done = await tap(ana, seen["questions"][0], "ahead")
    asks = done["conferencia"]["asks"]
    assert (asks["said"].partition("novembro. ")[2], labels(asks)) == ("O que foi pago antes?", ["Só esta parcela", "Todas, da 3 à 10"])
    asks = (await tap(ana, asks, "ahead:rest"))["conferencia"]["asks"]
    assert (asks["said"].partition("novembro. ")[2], labels(asks)) == ("Em qual fatura foram pagas as parcelas da 3 à 10?", ["Nesta mesma", "Na de outubro", "Na de setembro"])
    done = await tap(ana, asks, "paid:2026-10")
    assert (done["said"], done["conferencia"]["step"]) == ("Passei as parcelas 3 a 10 para aquela fatura.", "finished")
    assert (await fatura(ana, cartao, "2026-10"))["fatura"]["total"] == "2.700,00"
    assert await spent(ana, "2026-10", "2026-11", "2026-12") == ["2.700,00", "45,90", "0,00"]
    await undo(ana, seen)
    assert await spent(ana, "2026-10", "2026-11", "2026-12") == ["300,00", "300,00", "300,00"]


async def test_it_was_paid_before_on_a_fatura_that_has_the_money(casa, ana):
    await lua_azul(ana)
    told, seen = await without_the_third(casa, ana)
    asks = (await tap(ana, seen["questions"][0], "ahead"))["conferencia"]["asks"]
    asks = (await tap(ana, asks, "ahead:one"))["conferencia"]["asks"]
    done = await tap(ana, asks, "paid:2026-11")
    assert done["said"] == "Excluí a parcela 3."
    assert [n for n, _, _ in await parcelas(ana, told)] == [1, 2, 4, 5, 6, 7, 8, 9, 10]


async def test_an_open_fatura_asks_nothing(casa, ana):
    """The parcela of 10 December may still come."""
    await lua_azul(ana)
    await fridge(ana)
    casa.llm.settles = [knows("Posto do Sol", "Transporte", "Gasolina")]
    seen = await checked(casa, ana, the_fatura(("20261129", *OTHER[1:]), total=45.90, first="20261128", last="20261130"))
    assert seen["conferencia"]["extratos"][0]["fatura"]["open"] is True
    assert (came(seen), seen["questions"], seen["conferencia"]["step"]) == (["added"], [], "finished")


async def test_one_that_does_not_add_up_asks_nothing_of_it(casa, ana):
    """What is missing in its sum may be the parcela."""
    await lua_azul(ana)
    await fridge(ana)
    rows = b"Data;Onde;Valor\n12/11/2026;POSTO DO SOL;45,90\nTotal da fatura;;345,90\n"
    stated = [{"what": "total", "line": 3, "value": "345,90"}, {"what": "previous", "line": 3, "value": "0,00"}]
    columns = table(day=1, texts=[2], amount=3, first_line=2, last_line=2, stated=stated)
    seen = await read(casa, ana, rows, "fatura-2026-12-05.csv", columns, columns, columns)
    [extrato] = seen["conferencia"]["extratos"]
    assert (extrato["held"], extrato["off"]) == (True, "-300,00")
    casa.llm.settles = [knows("Posto do Sol", "Transporte", "Gasolina")]
    answer = await ana.post(f"/api/conferencias/extratos/{extrato['id']}/go-on")
    assert answer.status_code == 204, answer.text
    await casa.engine.idle()
    after = await begin(casa, ana, seen)
    assert (came(after), after["conferencia"]["not_come"], after["questions"]) == (["added"], 0, [])


async def test_a_question_of_a_parcela_takes_no_words_and_no_form(casa, ana):
    await lua_azul(ana)
    _, seen = await without_the_third(casa, ana)
    [question] = seen["questions"]
    await tap(ana, question, "leave", status=409)
    answer = await ana.post(f"/api/conferencias/doubts/{question['id']}/write", json={"text": "foi cancelada"})
    assert answer.status_code == 422


async def test_the_phones_are_told_of_it(casa, ana):
    """Nothing else waits, and the conferência is ended without an answer."""
    await lua_azul(ana)
    _, browser = await casa.notified_phone("Bruno")
    _, seen = await without_the_third(casa, ana)
    await casa.notify()
    assert browser.told[-1] == ("nheww", "Conferi a fatura e tenho 1 pergunta para vocês.")
    assert (await ana.post(f"/api/conferencias/{seen['conferencia']['id']}/end")).status_code == 200
    await casa.notify()
    assert browser.told[-1] == ("nheww", "A conferência da fatura terminou, com 1 movimentação conferida. 1 ficou por responder.")


async def test_what_is_told_meanwhile_settles_it(casa, ana):
    """It was excluded in the app: nothing is left to ask."""
    await lua_azul(ana)
    told, seen = await without_the_third(casa, ana)
    revision = (await casa.store.marks([told], whole=True))[told]["revision"]
    assert (await ana.post(f"/api/entries/{told}/exclude", json={"revision": revision, "whole": True})).status_code == 200
    assert (await page(ana, seen))["questions"] == []


# --- paid at once ------------------------------------------------------------------------------------------------------------


async def test_what_was_left_is_paid_at_once(casa, ana):
    cartao = await lua_azul(ana)
    told = await fridge(ana)
    before = await ledger(casa, ana)
    seen = await checked(casa, ana, of("2026-11", ("20261105", "-2300.00", "ANTECIPACAO DE PARCELAS MAGALU")))
    [question] = seen["questions"]
    assert question["said"].endswith("É o pagamento adiantado das parcelas 3 a 10 de Magalu?")
    assert (labels(question), question["by_tap"]) == (["Sim", "Não, foi outra coisa"], True)
    await tap(ana, question, question["answers"][0]["code"])
    assert (await parcelas(ana, told))[2:] == [(3, "2.300,00", "2026-11-05")]
    assert (await fatura(ana, cartao, "2026-11"))["fatura"]["total"] == "2.300,00"
    assert await spent(ana, "2026-11", "2026-12") == ["2.300,00", "0,00"]
    await undo(ana, seen)
    assert await ledger(casa, ana) == before


# --- estornos -----------------------------------------------------------------------------------------------------------------


@pytest.mark.parametrize("known", ["told", "from the fatura"])
async def test_an_estorno_of_all_of_it(casa, ana, known):
    await lua_azul(ana)
    if known == "told":
        await fridge(ana)
    casa.llm.settles = [knows()]
    await checked(casa, ana, of("2026-10", third(2)))
    casa.llm.settles = []
    seen = await checked(casa, ana, of("2026-11", third(), ("20261112", "3000.00", "ESTORNO MAGALU *GELADEIRA SAO PAULO")), key="2")
    back = next(one for one in seen["movimentos"] if one["way"] == "in")
    assert (back["came"], back["entry"]["kind"], back["entry"]["amount"]) == ("added", "refund", "3.000,00")
    of_it = (await entry(ana, back["entry"]["number"]))["refund_of"]
    assert of_it["counterparty"] == "Magalu"
    assert await spent(ana, "2026-11") == ["-2.700,00"]


async def test_an_estorno_month_by_month(casa, ana):
    await lua_azul(ana)
    await fridge(ana)
    numbers = []
    for n, (month, which) in enumerate([("2026-10", 2), ("2026-11", 3)], 1):
        day = MONTHS[month][0][:6] + "29" if month == "2026-10" else "20261105"
        seen = await checked(casa, ana, of(month, third(which), (day, "300.00", f"ESTORNO MAGALU *GELADEIRA SAO PAULO {which:02}/10")), key=str(n))
        back = next(one for one in seen["movimentos"] if one["way"] == "in")
        assert (back["came"], back["follow"]) == ("added", 0)
        numbers.append((await entry(ana, back["entry"]["number"]))["refund_of"]["method"])
    assert numbers == ["Crédito, parcela 2 de 10", "Crédito, parcela 3 de 10"]
    assert await spent(ana, "2026-12") == ["300,00"]


# --- undoing --------------------------------------------------------------------------------------------------------------------


async def test_undoing_takes_out_the_parcelas_to_come_too(casa, ana):
    await lua_azul(ana)
    before = await ledger(casa, ana)
    casa.llm.settles = [knows()]
    seen = await checked(casa, ana, of("2026-11", third()))
    assert told_of(await page(ana, seen)) == {"back": 0, "out": 1, "changed": 0, "elsewhere": 0}
    await undo(ana, seen)
    now = await ledger(casa, ana)
    assert (now["transactions"], now["purchases"], now["painel"]) == (before["transactions"], before["purchases"], before["painel"])


@pytest.mark.parametrize("first", ["2026-11", "2026-10"])
async def test_undoing_one_leaves_what_the_other_fatura_has(casa, ana, first):
    """As if that one had never been sent, whichever came first."""
    await lua_azul(ana)
    casa.llm.settles = [knows()]
    lines = {"2026-10": third(2), "2026-11": third(3)}
    [second] = lines.keys() - {first}
    one = await checked(casa, ana, of(first, lines[first]))
    other = await checked(casa, ana, of(second, lines[second]), key="2")
    await undo(ana, one)
    [kept] = [each["entry"]["number"] for each in (await page(ana, other))["movimentos"]]
    left = {"2026-10": 2, "2026-11": 3}[second]
    assert [n for n, _, _ in await parcelas(ana, kept)] == list(range(left, 11))
    await undo(ana, other)
    assert count(casa) == 0


async def test_undoing_the_second_keeps_the_purchase(casa, ana):
    await lua_azul(ana)
    casa.llm.settles = [knows()]
    await checked(casa, ana, of("2026-10", third(2)))
    before = await ledger(casa, ana)
    await undo(ana, await checked(casa, ana, of("2026-11", third(3, "300.04")), key="2"))
    assert await ledger(casa, ana) == before


# --- what people say -----------------------------------------------------------------------------------------------------------


async def test_a_doubt_is_answered_once_for_the_purchase(casa, ana):
    """Three faturas at once, and the model does not know the shop."""
    await lua_azul(ana)
    casa.llm.settles = [lambda there: [is_doubt(m, "what_for", counterparty="Magalu") for m in there.values()]]
    seen = await checked(casa, ana, of("2026-10", third(2)), of("2026-11", third(3)))
    [question] = seen["questions"]
    assert question["said"] == "Parcela 2 de 10 de uma compra em Magalu: R$ 300,00, em 10/09. Foi de quê?"
    code = next(one["code"] for one in question["answers"] if one["label"].startswith("Casa")) if any(one["label"].startswith("Casa") for one in question["answers"]) else next(one["code"] for one in question["more"] if one["label"].startswith("Casa"))
    done = await tap(ana, question, code)
    assert (done["conferencia"]["step"], count(casa), purchases(casa)) == ("finished", 9, 1)


async def test_the_form_records_those_to_come(casa, ana):
    await lua_azul(ana)
    casa.llm.settles = [lambda there: [is_doubt(m) for m in there.values()]]
    seen = await checked(casa, ana, of("2026-11", third()))
    doubt = seen["movimentos"][0]["doubt"]["id"] if "id" in seen["movimentos"][0]["doubt"] else seen["questions"][0]["id"]
    await added(ana, doubt=doubt, amount="300,00", date="2026-09-10", counterparty="Magalu", description="Geladeira", category="Casa", method="credit_card")
    now = await page(ana, seen)
    assert (came(now), now["movimentos"][0]["follow"], count(casa)) == (["added"], 7, 8)
    assert (await figures(ana, "2026-12"))["spending"] == "300,00"


async def test_a_person_corrected_it_and_it_stays(casa, ana):
    await lua_azul(ana)
    casa.llm.settles = [knows()]
    seen = await checked(casa, ana, of("2026-11", third()))
    number = seen["movimentos"][0]["entry"]["number"]
    await change(casa, ana, number, description="Fogão")
    await undo(ana, seen)
    assert len(await parcelas(ana, number)) == 8


async def test_the_day_that_the_purchase_goes_on(casa, ana):
    """The next month begins with its parcela where it was expected."""
    await lua_azul(ana)
    casa.llm.settles = [knows()]
    await checked(casa, ana, of("2026-11", third()))
    await go_to(casa, "2027-01-05")
    assert await spent(ana, "2027-01") == ["300,00"]


# --- the purchase that is known from its third parcela on ----------------------------------------------------------------------------


async def brought(casa, phone) -> int:
    await lua_azul(phone)
    casa.llm.settles = [knows()]
    return (await checked(casa, phone, of("2026-11", third())))["movimentos"][0]["entry"]["number"]


async def test_it_is_excluded_and_brought_back_whole(casa, ana):
    number = await brought(casa, ana)
    months = ("2026-11", "2026-12")
    assert [(await figures(ana, month))["spending"] for month in months] == ["300,00", "300,00"]
    there = await parcelas(ana, number)
    revision = (await casa.store.marks([number], whole=True))[number]["revision"]
    assert (await ana.post(f"/api/entries/{number}/exclude", json={"revision": revision, "whole": True})).status_code == 200
    assert (count(casa), await spent(ana, *months)) == (0, ["0,00", "0,00"])
    assert (await ana.post(f"/api/entries/{number}/restore", params={"whole": "1"})).status_code == 200
    assert (await parcelas(ana, number), await spent(ana, *months)) == (there, ["300,00", "300,00"])


async def test_undoing_takes_the_months_to_come_back_to_the_cent(casa, ana):
    await lua_azul(ana)
    months = ("2026-10", "2026-11", "2026-12", "2027-01")
    before = (await ledger(casa, ana))["painel"]
    casa.llm.settles = [knows()]
    seen = await checked(casa, ana, of("2026-11", third(amount="299.99")))
    assert await spent(ana, *months) == ["0,00", "299,99", "299,99", "299,99"]
    await undo(ana, seen)
    assert (await spent(ana, *months), (await ledger(casa, ana))["painel"]) == (["0,00"] * 4, before)


async def test_a_parcela_that_is_a_fixo_stays_the_fixo(casa, ana):
    """What they pay each month was told as a fixo: its lançamento is of the fatura, and no purchase is made of it."""
    cartao = await lua_azul(ana)
    course = await make(ana, name="Curso", counterparty="Escola Lua", category="Educação", amount="300,00", day=10)
    await go_to(casa, "2026-12-10")
    assert (await confirm(ana, course, seen="300,00")).status_code == 204
    await go_to(casa, "2026-12-29")
    casa.db.run("UPDATE transactions SET method = 'credit_card', cartao_id = ?1", cartao["id"])
    seen = await checked(casa, ana, of("2026-12", ("20261210", "-300.00", "ESCOLA LUA 03/10")))
    assert (came(seen), count(casa)) == (["right"], 1)
    assert (await fatura(ana, cartao, "2026-12"))["fatura"]["total"] == "300,00"
