"""A purchase in parcelas (#25): how it is divided, how it counts, and all that people and nheww can
do with it, from the app and by asking."""

from __future__ import annotations

import asyncio
import json
import sqlite3
from datetime import date

import pytest

from nheww import exclusion
from nheww.conversa import StoredConversa
from nheww.parcelas import plan, split
from nheww.tools import RunState, Toolbox
from tests.helpers import FakeLLM, say, use
from tests.phones import PASSWORD, Casa, write
from tests.test_entries import lines, opened

# --- dividing --------------------------------------------------------------------------------------


@pytest.mark.parametrize(("cents", "count", "parts"), [
    (300000, 10, [30000] * 10),
    (100000, 3, [33334, 33333, 33333]),
    (100001, 7, [14291, 14285, 14285, 14285, 14285, 14285, 14285]),
    (10, 10, [1] * 10),
])
def test_the_first_parcela_takes_the_extra_cents_and_the_sum_is_exact(cents, count, parts):
    assert split(cents, count) == parts and sum(parts) == cents


def test_less_than_a_cent_each_is_no_purchase_in_parcelas():
    with pytest.raises(ValueError):
        split(9, 10)


def days(made) -> list[str]:
    return [str(one.day) for one in made.parcelas]


def test_a_day_a_month_does_not_have_is_its_last_day_and_the_next_months_return_to_it():
    made = plan(60000, 6, day=date(2026, 10, 31))
    assert days(made) == ["2026-10-31", "2026-11-30", "2026-12-31", "2027-01-31", "2027-02-28", "2027-03-31"]
    assert days(plan(60000, 3, day=date(2027, 12, 29))) == ["2027-12-29", "2028-01-29", "2028-02-29"]


def of(made) -> list[tuple]:
    return [(one.number, str(one.day), one.cents) for one in made.parcelas]


def test_what_was_said_can_be_the_whole_each_parcela_or_what_is_left():
    day = date(2026, 12, 12)
    last_two = [(2, "2026-12-12", 33333), (3, "2027-01-12", 33333)]
    assert of(plan(100000, 3, day=day, left=2)) == last_two
    assert of(plan(33333, 3, day=day, left=2, amount_is="each")) == last_two
    assert of(plan(66667, 3, day=day, left=2, amount_is="left")) == [(2, "2026-12-12", 33334), (3, "2027-01-12", 33333)]
    assert plan(30000, 10, day=day, amount_is="each").total == 300000


def test_one_parcela_is_its_own_amount_and_keeps_the_day_of_the_purchase():
    [third] = plan(30000, 10, day=date(2026, 12, 5), which=3).parcelas
    assert (third.number, third.cents, str(third.day)) == (3, 30000, "2026-12-05")
    # A fatura may carry the day of the purchase on the line of every parcela.
    bought = plan(30000, 10, bought_on=date(2026, 8, 31), which=2)
    assert (days(bought), bought.month, bought.day_of_month) == (["2026-09-30"], "2026-08", 31)


@pytest.mark.parametrize("wrong", [{"which": 11}, {"left": 11}, {"which": 2, "left": 3}, {"amount_is": "left"}, {"which": 2, "amount_is": "total"}])
def test_what_cannot_be_is_refused(wrong):
    with pytest.raises(ValueError):
        plan(30000, 10, day=date(2026, 12, 5), **wrong)


# --- told to nheww ---------------------------------------------------------------------------------


@pytest.fixture
async def casa(tmp_path):
    casa = Casa(tmp_path / "nheww.db")  # it is 1 December 2026
    casa.llm = FakeLLM()
    await casa.start()
    for name in ("Ana", "Bruno"):
        await casa.identity.set_login(name, PASSWORD)
    yield casa
    await casa.stop()


FRIDGE = {"kind": "expense", "amount": 3000, "installments": 10, "description": "Geladeira", "category": "Casa", "method": "credit_card", "counterparty": "Loja Azul"}


async def told(casa, phone, text: str, *turns) -> None:
    casa.llm.queue(*turns)
    casa.sent = getattr(casa, "sent", 0) + 1
    answer = await write(phone, f"@nheww {text}", f"parcelas-{casa.sent}")
    assert answer.status_code == 201, answer.text
    await casa.engine.idle()
    assert not casa.llm.script


async def recorded(casa, phone, text: str = "geladeira 3.000 em 10x no cartão", **fields) -> None:
    await told(casa, phone, text, use(("record_transaction", FRIDGE | fields)), say("✅ Registrei."))


async def tool(casa, name: str, **args) -> dict:
    """What nheww is answered, asked by Ana in a conversation of its own."""
    [ana, *_] = people = await casa.store.people()
    run = RunState(await casa.store.create_thread(ana.id), ana, casa.now.astimezone(casa.db.tz))
    return json.loads(await Toolbox(casa.store, casa.engine.settings, run, people).call(name, json.dumps(args)))


async def month(phone, period: str, of: str = "spending") -> list[tuple]:
    """The lançamentos behind a figure: amount, day and what is said of how it was paid."""
    answer = await phone.get("/api/painel/entries", params={"period": period, "of": of})
    assert answer.status_code == 200, answer.text
    return [(one["amount"], one["date"], one["method"]) for one in answer.json()["entries"]]


async def spending(phone, *periods: str) -> list[str]:
    return [(await painel(phone, period))["spending"] for period in periods]


async def painel(phone, period: str) -> dict:
    answer = await phone.get("/api/painel", params={"period": period})
    assert answer.status_code == 200, answer.text
    return answer.json()


async def purchase(phone, number: int = 1) -> list[tuple]:
    return [(one["which"], one["amount"], one["date"], one["excluded"]) for one in (await opened(phone, number, whole=True))["purchase"]]


async def exclude(phone, number: int, *, whole: bool = False):
    revision = (await opened(phone, number, whole=whole))["entry"]["revision"]
    return await phone.post(f"/api/entries/{number}/exclude", json={"revision": revision, "whole": whole})


async def test_a_purchase_in_ten_is_ten_lancamentos_and_one_line(casa):
    ana, bruno = await casa.logged_in(), await casa.logged_in("Bruno")
    await recorded(casa, ana)
    [line] = await lines(bruno)
    assert (line["amount"], line["method"], line["whole"], line["parcelas"]) == ("3.000,00", "Crédito em 10x de R$ 300,00", True, 10)
    assert await month(ana, "2026-12") == [("300,00", "2026-12-01", "Crédito, parcela 1 de 10")]
    assert await month(ana, "2027-01") == [("300,00", "2027-01-01", "Crédito, parcela 2 de 10")]
    assert await month(ana, "2027-09") == [("300,00", "2027-09-01", "Crédito, parcela 10 de 10")]
    assert await month(ana, "2027-10") == []
    detail = await opened(ana, line["number"], whole=True)
    assert [(one["which"], one["state"]) for one in detail["purchase"]] == [(1, "running"), *((n, "coming") for n in range(2, 11))]
    assert [one["done"] for one in detail["history"]] == ["registrado"]
    [third] = [one["number"] for one in detail["purchase"] if one["which"] == 3]
    assert (await opened(ana, third))["entry"]["method"] == "Crédito, parcela 3 de 10"


async def test_an_uneven_amount_adds_up_to_the_cent(casa):
    ana = await casa.logged_in()
    await recorded(casa, ana, "1.000 em 3x", amount=1000, installments=3, date="2026-11-30")
    assert await purchase(ana) == [(1, "333,34", "2026-11-30", False), (2, "333,33", "2026-12-30", False), (3, "333,33", "2027-01-30", False)]
    assert [(line["amount"], line["method"]) for line in await lines(ana)] == [("1.000,00", "Crédito em 3x de R$ 333,33")]


async def test_what_is_left_of_a_purchase_under_way(casa):
    ana = await casa.logged_in()
    await recorded(casa, ana, "300 por mês, faltam 4 de 10", amount=300, amount_is="each", installments_left=4)
    assert await purchase(ana) == [(n, "300,00", f"{month}-01", False) for n, month in ((7, "2026-12"), (8, "2027-01"), (9, "2027-02"), (10, "2027-03"))]
    [line] = await lines(ana)
    assert (line["amount"], line["method"]) == ("1.200,00", "Crédito, parcelas 7 a 10 de 10, de R$ 300,00")
    # Nobody knows the others, so it cannot be divided again.
    assert (await opened(ana, whole=True))["divisible"] is False
    refused = await ana.patch("/api/entries/1", json={"revision": line["revision"], "whole": True, "installments": 5})
    assert refused.status_code == 409 and await purchase(ana) != []


async def test_a_parcela_of_a_fatura_is_that_one_and_the_next_fatura_has_the_next(casa):
    ana = await casa.logged_in()
    line = {"installment": 3, "amount": 300, "allow_duplicate": False}
    await recorded(casa, ana, "fatura de dezembro", **line, purchase_date="2026-10-05")
    assert await purchase(ana) == [(3, "300,00", "2026-12-05", False)]
    casa.pass_time(days=31)
    # The next one says another day, which is the one of the fatura.
    await recorded(casa, ana, "fatura de janeiro", **line | {"installment": 4}, date="2027-01-10")
    assert await purchase(ana) == [(3, "300,00", "2026-12-05", False), (4, "300,00", "2027-01-10", False)]
    assert [(one["amount"], one["method"]) for one in await lines(ana)] == [("300,00", "Crédito, parcela 3 de 10"), ("300,00", "Crédito, parcela 4 de 10")]
    # The same line once more is a repeat.
    again = await tool(casa, "record_transaction", **FRIDGE | line | {"installment": 4, "date": "2027-01-12"})
    assert again["status"] == "possible_duplicate"
    # And one of another purchase, of another amount, is not of this one.
    await recorded(casa, ana, "outra", amount=150, installment=5, date="2027-01-10")
    assert len(await purchase(ana)) == 2


async def test_a_line_of_a_fatura_is_a_repeat_of_the_parcela_there_already_is(casa):
    ana = await casa.logged_in()
    await recorded(casa, ana, amount=1000, installments=3)
    casa.pass_time(days=35)
    found = await tool(casa, "record_transaction", **FRIDGE | {"amount": "333.33", "installments": 3, "installment": 2, "date": "2027-01-20", "counterparty": "LOJA AZUL SA"})
    assert found["status"] == "possible_duplicate"
    assert [(one["installment"], one["amount"]) for one in found["candidates"]] == [(2, "333.33")]


@pytest.mark.parametrize(("first", "second"), [({}, {"installments": None}), ({"installments": None}, {}), ({}, {"amount": 300, "amount_is": "each"})])
async def test_a_purchase_told_twice_is_a_repeat_with_parcelas_or_without(casa, first, second):
    ana = await casa.logged_in()
    await recorded(casa, ana, **first)
    found = await tool(casa, "record_transaction", **FRIDGE | second)
    assert found["status"] == "possible_duplicate" and [one["amount"] for one in found["candidates"]] == ["3000.00"]


# --- the figures -----------------------------------------------------------------------------------


async def test_one_parcela_recorded_before_nheww_stopped_is_shown_alone_when_it_can_do_no_more(casa):
    ana = await casa.logged_in()
    await recorded(casa, ana, amount=300, installment=2, date="2026-11-01")
    at_it = asyncio.Event()

    async def slow(messages):
        if messages[-1]["role"] != "tool":
            return use(("record_transaction", FRIDGE | {"amount": 300, "installment": 3}))
        at_it.set()
        await asyncio.Event().wait()

    casa.llm.respond = slow
    await write(ana, "@nheww e a terceira", "b")
    await asyncio.wait_for(at_it.wait(), 5)
    casa.llm = None  # it starts again without a model
    await casa.restart()
    await casa.engine.start()
    await casa.engine.idle()
    assert [(one["amount"], one["whole"]) for one in await lines(ana)][1:] == [("300,00", False)]


async def test_a_coming_parcela_is_in_its_month_and_not_in_what_was_spent(casa):
    ana = await casa.logged_in()
    await recorded(casa, ana, date="2026-12-15")  # the day did not come, and its month did
    assert await spending(ana, "2026-12", "2027-01") == ["300,00", "300,00"]
    assert (await painel(ana, "2026-12"))["coming"] is None
    assert {one["month"]: one["state"] for one in (await painel(ana, "2026-12"))["months"]}["2027-03"] == "coming"
    casa.pass_time(days=31)  # 1 January
    seen = await painel(ana, "2027")
    assert (seen["spending"], seen["coming"], seen["entries"]) == ("300,00", "2.400,00", 1)
    assert [share["amount"] for share in seen["categories"]] == ["300,00"]
    assert len(await month(ana, "2027")) == 1 and len(await month(ana, "2027", "coming")) == 8
    assert (await painel(ana, "2028"))["coming"] is None


async def test_nheww_is_told_what_is_coming_apart(casa):
    await recorded(casa, await casa.logged_in())
    casa.pass_time(days=31)
    year = await tool(casa, "get_figures", period="2027")
    assert (year["spending"], year["coming"]) == ("300.00", "2400.00")
    assert [one.get("state") for one in year["by_month"]] == [None, *["coming"] * 8]
    ahead = await tool(casa, "get_figures", period="2027-02")
    assert (ahead["state"], ahead["committed"]) == ("coming", "300.00") and "coming" not in ahead
    asked = await tool(casa, "query_ledger", sql="SELECT sum(spent), sum(coming), count(DISTINCT purchase), max(installment), max(installments) FROM ledger")
    assert list(asked["rows"][0].values() if isinstance(asked["rows"][0], dict) else asked["rows"][0]) == [600.0, 2400.0, 1, 10, 10]


async def test_a_search_finds_a_purchase_once_by_the_parcela_of_now(casa):
    await recorded(casa, await casa.logged_in())
    casa.pass_time(days=40)
    found = await tool(casa, "find_transactions", text="geladeira")
    assert [one["installment"] for one in found["transactions"]] == [2]
    found = await tool(casa, "find_transactions", text="geladeira", date_from="2027-05-01")
    assert [one["installment"] for one in found["transactions"]] == [6]


# --- correcting ------------------------------------------------------------------------------------


async def test_one_parcela_is_corrected_alone(casa):
    ana = await casa.logged_in()
    await recorded(casa, ana)
    [line] = await lines(ana)
    second = (await opened(ana, whole=True))["purchase"][1]["number"]
    answer = await ana.patch(f"/api/entries/{second}", json={"revision": line["revision"], "amount": "310", "date": "2027-01-05"})
    assert answer.status_code == 200, answer.text
    assert await spending(ana, "2026-12", "2027-01", "2027-02") == ["300,00", "310,00", "300,00"]
    [line] = await lines(ana)
    assert (line["amount"], line["method"], line["edited"]) == ("3.010,00", "Crédito em 10x", True)
    # The purchase says which one was corrected, and the others know nothing of it.
    assert [(one["done"], one["parcela"]) for one in (await opened(ana, whole=True))["history"]] == [("registrado", None), ("atualizado", 2)]
    assert [one["done"] for one in (await opened(ana, 1))["history"]] == ["registrado"]


async def test_the_whole_purchase_is_corrected_also_in_the_months_that_are_over(casa):
    ana = await casa.logged_in()
    await recorded(casa, ana, amount=1000, installments=4, date="2026-10-31")
    [line] = await lines(ana)
    answer = await ana.patch("/api/entries/1", json={"revision": line["revision"], "whole": True, "amount": "1.000,01", "category": "Eletrodomésticos"})
    assert [one["amount"] for one in answer.json()["purchase"]] == ["250,01", "250,00", "250,00", "250,00"]
    entry = answer.json()["entry"]
    # Another day for the first moves them all, and short months are short for them too.
    answer = await ana.patch("/api/entries/1", json={"revision": entry["revision"], "whole": True, "date": "2026-11-30"})
    assert [one["date"] for one in answer.json()["purchase"]] == ["2026-11-30", "2026-12-30", "2027-01-30", "2027-02-28"]
    assert await spending(ana, "2026-10", "2026-11") == ["0,00", "250,01"]
    changed = answer.json()["history"][1]["changes"]
    assert [(one["what"], one["before"], one["after"]) for one in changed] == [("Valor", "R$ 1.000,00", "R$ 1.000,01"), ("Categoria", "Casa", "Eletrodomésticos")]
    assert len((await opened(ana, 3))["history"]) == 3


async def test_the_number_of_parcelas_is_corrected_and_what_pointed_at_one_still_points(casa):
    ana = await casa.logged_in()
    await recorded(casa, ana, installments=None)
    [line] = await lines(ana)
    answer = await ana.patch("/api/entries/1", json={"revision": line["revision"], "installments": 3, "amount": "100"})
    assert await purchase(ana) == [(1, "33,34", "2026-12-01", False), (2, "33,33", "2027-01-01", False), (3, "33,33", "2027-02-01", False)]
    third = answer.json()["purchase"][2]["number"]
    answer = await ana.patch(f"/api/entries/{third}", json={"revision": answer.json()["entry"]["revision"], "description": "Outra"})
    await StoredConversa(casa.store).show_entry(third, "atualizado", person=1, whole=False)
    answer = await ana.patch("/api/entries/1", json={"revision": answer.json()["entry"]["revision"], "whole": True, "installments": 2})
    assert await purchase(ana) == [(1, "50,00", "2026-12-01", False), (2, "50,00", "2027-01-01", False)]
    assert (await ana.get(f"/api/entries/{third}")).status_code == 404
    assert [one["number"] for one in await lines(ana)] == [1, 1]
    # And it was not in parcelas after all.
    answer = await ana.patch("/api/entries/1", json={"revision": answer.json()["entry"]["revision"], "whole": True, "installments": None})
    [line, _] = await lines(ana)
    assert (line["amount"], line["method"], line["parcelas"], line["whole"]) == ("100,00", "Crédito", 0, False)
    assert await spending(ana, "2026-12", "2027-01") == ["100,00", "0,00"]
    assert [one["done"] for one in answer.json()["history"]] == ["registrado", *["atualizado"] * 4]


async def test_too_little_for_so_many_is_said_at_the_amount(casa):
    ana = await casa.logged_in()
    await recorded(casa, ana)
    [line] = await lines(ana)
    answer = await ana.patch("/api/entries/1", json={"revision": line["revision"], "whole": True, "amount": "0,09"})
    assert (answer.status_code, answer.json()["field"]) == (422, "amount")
    assert (await lines(ana))[0] == line


async def test_who_looks_at_one_parcela_sees_that_another_was_changed(casa):
    ana, bruno = await casa.logged_in(), await casa.logged_in("Bruno")
    await recorded(casa, ana)
    [seen] = await lines(ana)
    second = (await opened(ana, whole=True))["purchase"][1]["number"]
    assert (await ana.patch(f"/api/entries/{second}", json={"revision": seen["revision"], "amount": "1"})).status_code == 200
    late = await bruno.patch("/api/entries/1", json={"revision": seen["revision"], "whole": True, "amount": "5"})
    assert (late.status_code, late.json()["now"]["entry"]["amount"]) == (409, "2.701,00")
    late = await bruno.post("/api/entries/1/exclude", json={"revision": seen["revision"], "whole": True})
    assert late.status_code == 409 and (await lines(ana))[0]["excluded"] is False


async def test_nheww_asks_which_and_before_changing_months_that_are_over(casa):
    ana = await casa.logged_in()
    await recorded(casa, ana, date="2026-10-10")
    assert "whole" in (await tool(casa, "update_transaction", transaction_id=1, amount=2000))["error"]
    held = await tool(casa, "update_transaction", transaction_id=1, amount=2000, whole=True)
    assert held["ok"] is False and "2026-10, 2026-11" in held["error"]
    assert await spending(ana, "2026-10") == ["300,00"]
    agreed = await tool(casa, "update_transaction", transaction_id=1, amount=250, amount_is="each", whole=True, months_over=True)
    assert (agreed["transaction"]["amount"], agreed["transaction"]["each"]) == ("2500.00", "250.00")
    assert await spending(ana, "2026-10", "2027-01") == ["250,00", "250,00"]
    # What changes no figure needs no question.
    assert (await tool(casa, "update_transaction", transaction_id=1, counterparty="Loja Verde", whole=True))["ok"]


# --- excluding -------------------------------------------------------------------------------------


async def test_one_parcela_or_all_are_excluded_and_come_back_together(casa):
    ana, bruno = await casa.logged_in(), await casa.logged_in("Bruno")
    await recorded(casa, ana, installments=3)
    second = (await opened(ana, whole=True))["purchase"][1]["number"]
    assert (await exclude(ana, second)).status_code == 200
    [line] = await lines(bruno)
    assert (line["amount"], line["method"], line["excluded"], line["parcelas"]) == ("2.000,00", "Crédito, parcelas 1 e 3 de 3, de R$ 1.000,00", False, 2)
    answer = await exclude(ana, 1, whole=True)
    assert (answer.json()["entry"]["excluded"], answer.json()["together"], answer.json()["entry"]["amount"]) == (True, 2, "3.000,00")
    assert await spending(ana, "2026-12", "2027-01", "2027-02") == ["0,00"] * 3
    # What was excluded together comes back together: the second went before.
    answer = await bruno.post("/api/entries/1/restore", params={"whole": 1})
    assert [one["excluded"] for one in answer.json()["purchase"]] == [False, True, False]
    assert (await bruno.post(f"/api/entries/{second}/restore")).json()["entry"]["excluded"] is False
    assert await spending(ana, "2026-12", "2027-01", "2027-02") == ["1.000,00"] * 3
    done = [(one["done"], one["parcela"]) for one in (await opened(ana, whole=True))["history"]]
    assert done == [("registrado", None), ("excluído", 2), ("excluído", None), ("restaurado", None), ("restaurado", 2)]


async def test_nheww_offers_one_or_the_purchase_and_brings_all_back(casa):
    ana = await casa.logged_in()
    await recorded(casa, ana)
    await told(casa, ana, "apaga a geladeira", use(("offer_exclusion", {"transaction_id": 1, "whole": True})), say("Confirme abaixo."))
    await told(casa, ana, "apaga a primeira parcela", use(("offer_exclusion", {"transaction_id": 1})), say("Confirme abaixo."))
    offered = [(one["whole"], one["amount"], one["done"]) for one in (await lines(ana))[1:]]
    assert offered == [(True, "3.000,00", "a excluir"), (False, "300,00", "a excluir")]
    await exclude(ana, 1, whole=True)
    assert [one["done"] for one in (await lines(ana))[1:]] == ["excluído"] * 2
    await told(casa, ana, "traz de volta", use(("restore_transaction", {"transaction_id": 1})), say("✅ Restaurei."))
    assert [(one["excluded"], one["whole"]) for one in await lines(ana)][-1] == (False, True)
    assert not any(one[3] for one in await purchase(ana))


async def after_a_month(casa) -> None:
    casa.pass_time(days=32)
    exclusion.erase_final(casa.store, casa.now)


async def everything(casa) -> str:
    return "\n".join(line for line in sqlite3.connect(casa.db.path).iterdump())


async def test_a_purchase_is_gone_for_good_and_leaves_nothing_of_itself(casa):
    ana = await casa.logged_in()
    await recorded(casa, ana, "comprei uma coisa", description="Violoncelo", counterparty="Loja Zebra", installments=4)
    detail = await opened(ana, whole=True)
    answer = await ana.patch("/api/entries/1", json={"revision": detail["entry"]["revision"], "whole": True, "installments": 3})
    assert answer.status_code == 200
    second = answer.json()["purchase"][1]["number"]
    await exclude(ana, second)
    await after_a_month(casa)
    # One is gone: the others go on, and the line of the purchase with them.
    assert [one[0] for one in await purchase(ana)] == [1, 3]
    [line] = await lines(ana)
    assert line["amount"] == "2.000,00"
    await exclude(ana, 1, whole=True)
    await after_a_month(casa)
    assert await lines(ana) == [] and (await ana.get("/api/entries/1")).status_code == 404
    left = await everything(casa)
    assert "Zebra" not in left and "Violoncelo" not in left


async def test_the_first_parcela_can_go_and_the_line_stays(casa):
    ana = await casa.logged_in()
    await recorded(casa, ana, installments=3)
    await exclude(ana, 1)
    [line] = await lines(ana)
    assert (line["amount"], line["excluded"]) == ("2.000,00", False)
    await after_a_month(casa)
    [line] = await lines(ana)
    assert (line["number"], line["amount"], line["parcelas"]) == (2, "2.000,00", 2)
    assert (await opened(ana, 2, whole=True))["purchase"][0]["which"] == 2


# --- what waits for a detail, stops in the middle, or is told by two -------------------------------


async def test_a_pending_entry_that_is_in_parcelas_shows_them_and_becomes_them(casa):
    ana = await casa.logged_in()
    known = {"kind": "expense", "amount": 300, "amount_is": "each", "installments": 10, "description": "Geladeira"}
    await told(casa, ana, "geladeira em 10x de 300", use(("ask_question", {"question": "Onde foi?", "entry": known})))
    [pending] = [item["pending"] for item in (await ana.get("/api/conversa")).json()["items"] if item["pending"]]
    assert (pending["amount"], pending["method"]) == ("3.000,00", "Em 10x de R$ 300,00")
    await told(casa, ana, "foi na Loja Azul, no cartão", use(("record_transaction", FRIDGE | {"installments": None, "pending": 1})), say("✅ Registrei."))
    [line] = await lines(ana)
    assert (line["amount"], line["method"]) == ("3.000,00", "Crédito em 10x de R$ 300,00") and len(await purchase(ana)) == 10


async def test_a_purchase_is_recorded_whole_or_not_at_all(casa, monkeypatch):
    ana = await casa.logged_in()
    add, made = casa.store._add_row, []

    def breaks(columns):
        made.append(1)
        if len(made) == 5:
            raise OSError("the program stops here")
        return add(columns)

    monkeypatch.setattr(casa.store, "_add_row", breaks)
    assert (await tool(casa, "record_transaction", **FRIDGE))["ok"] is False
    monkeypatch.undo()
    assert await spending(ana, "2026-12", "2027-01") == ["0,00", "0,00"]
    assert (await tool(casa, "record_transaction", **FRIDGE))["ok"] is True


async def test_a_run_taken_up_again_knows_the_purchase_it_recorded(casa):
    ana, *_ = people = await casa.store.people()
    thread = await casa.store.create_thread(ana.id)
    now = casa.now.astimezone(casa.db.tz)
    first = Toolbox(casa.store, casa.engine.settings, RunState(thread, ana, now), people)
    said = json.dumps(FRIDGE | {"amount": 300, "amount_is": "each"})
    assert json.loads(await first.call("record_transaction", said))["ok"]
    again = RunState(thread, ana, now, before=await casa.store.thread_transactions(thread))
    answer = json.loads(await Toolbox(casa.store, casa.engine.settings, again, people).call("record_transaction", said))
    assert (answer["ok"], answer["transaction"]["id"]) == (True, 1) and "already recorded" in answer["status"]
    assert len(await casa.store.parcelas(1)) == 10


# --- what was there before -------------------------------------------------------------------------


async def test_a_lancamento_from_before_stays_as_it_was_until_its_number_is_corrected(casa):
    ana = await casa.logged_in()
    await recorded(casa, ana, installments=None)
    casa.db.run("UPDATE transactions SET installments = 10")  # as the program before wrote it
    [line] = await lines(ana)
    assert (line["amount"], line["method"], line["parcelas"]) == ("3.000,00", "Crédito em 10x", 0)
    assert await spending(ana, "2026-12", "2027-01") == ["3.000,00", "0,00"]
    answer = await ana.patch("/api/entries/1", json={"revision": line["revision"], "installments": 5})
    assert answer.json()["entry"]["method"] == "Crédito em 5x de R$ 600,00"
    assert await spending(ana, "2026-12", "2027-01") == ["600,00", "600,00"]


# --- told to the others ----------------------------------------------------------------------------


async def test_a_purchase_gives_one_notification_and_one_for_each_thing_done_to_it(casa):
    ana = await casa.logged_in()
    bruno, his = await casa.notified_phone("Bruno")
    await recorded(casa, ana)
    await casa.notify()
    assert his.told == [("Ana", "Registrou Loja Azul, R$ 3.000,00")]
    [line] = [item["id"] for item in (await bruno.get("/api/conversa")).json()["items"] if item["entry"]]
    third = (await opened(ana, whole=True))["purchase"][2]["number"]
    await exclude(ana, third)
    await casa.notify()
    await exclude(ana, 1, whole=True)
    await casa.notify()
    assert [text for _, text in his.told[1:]] == ["Excluiu Loja Azul, R$ 300,00, de 1º de fevereiro de 2027", "Excluiu Loja Azul, R$ 3.000,00"]
    # All of them open at the line of the purchase.
    assert [one["place"] for one in his.got] == [line] * 3


# --- its categoria ---------------------------------------------------------------------------------


async def test_a_purchase_moves_whole_when_its_categoria_is_merged(casa):
    ana, bruno = await casa.logged_in(), await casa.logged_in("Bruno")
    await recorded(casa, ana, category="Outros")
    second = (await opened(ana, whole=True))["purchase"][1]["number"]
    seen = (await opened(ana, whole=True))["entry"]["revision"]
    changed = await ana.patch("/api/entries/1", json={"revision": seen, "whole": True, "category": "Mercado"})
    changed = await ana.patch("/api/entries/1", json={"revision": changed.json()["entry"]["revision"], "whole": True, "category": "Outros"})
    assert changed.status_code == 200
    await exclude(ana, second)  # one that is excluded holds its categoria too
    listed = (await ana.get("/api/categories")).json()["categories"]
    [old], [new] = ([one for one in listed if one["name"] == name] for name in ("Outros", "Casa"))
    assert (old["entries"], old["others"]) == (1, 0)  # a purchase is one
    assert (await ana.delete(f"/api/categories/{old['id']}")).status_code == 409  # nothing is left behind
    before = (await bruno.get("/api/conversa")).json()["at"]
    answer = await ana.post(f"/api/categories/{old['id']}/merge", json={"into": new["id"], "seen": 1})
    assert answer.status_code == 200, answer.text
    [line] = await lines(bruno)
    assert line["category"] == "Casa" and 1 in [item["entry"]["id"] for item in await casa.store.conversa(before) if item["entry"]]
    assert {one["category"] for one in await casa.store.parcelas(1)} == {"Casa"}
    for number, whole in ((1, True), (3, False)):
        told = [change for one in (await opened(ana, number, whole=whole))["history"] for change in one["changes"]]
        assert [(one["before"], one["after"]) for one in told] == [("Casa", "Mercado"), ("Mercado", "Casa")]
    assert (await ana.post(f"/api/entries/{second}/restore")).json()["entry"]["category"] == "Casa"


async def test_a_parcela_that_had_a_value_of_its_own_changes_with_the_whole_and_that_is_kept(casa):
    ana = await casa.logged_in()
    await recorded(casa, ana)
    [line] = await lines(ana)
    second = (await opened(ana, whole=True))["purchase"][1]["number"]
    await ana.patch(f"/api/entries/{second}", json={"revision": line["revision"], "category": "Mercado"})
    [line] = await lines(ana)
    answer = await ana.patch("/api/entries/1", json={"revision": line["revision"], "whole": True, "category": "Casa"})
    assert answer.json()["entry"]["revision"] > line["revision"]
    assert {one["category"] for one in await casa.store.parcelas(1)} == {"Casa"}
