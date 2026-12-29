"""Cartões and faturas (#27): on which fatura a purchase falls, what a change of days leaves alone, how
one is paid, and who is told that it is due. Over HTTP, as two phones would, with a scripted model."""

from __future__ import annotations

from datetime import date

import pytest

from nheww.parcelas import plan
from tests.helpers import FakeLLM, excluded, say, use
from tests.phones import PASSWORD, Casa, write
from tests.test_adding import added, sent
from tests.test_entries import opened
from tests.test_fixos import POWER, confirm, go_to, make
from tests.test_painel import painel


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


@pytest.fixture
async def bruno(casa):
    return await casa.logged_in("Bruno")


async def cartoes(phone) -> dict:
    answer = await phone.get("/api/cartoes")
    assert answer.status_code == 200, answer.text
    return answer.json()


async def create(phone, name: str = "Lua Azul", closes: int = 10, due: int = 17, **more):
    return await phone.post("/api/cartoes", json={"name": name, "closes": closes, "due": due, **more})


async def made(phone, *args, **more) -> dict:
    """The cartão, as the Painel gets it."""
    answer = await create(phone, *args, **more)
    assert answer.status_code == 200, answer.text
    return answer.json()["cartoes"][-1]


async def change(phone, cartao: dict, **fields):
    return await phone.patch(f"/api/cartoes/{cartao['id']}", json={"revision": cartao["revision"], **fields})


async def bought(phone, date: str, amount: str = "100", **more) -> dict:
    """A purchase by credit card, with the form."""
    return await added(phone, date=date, amount=amount, method="credit_card", description=f"Compra {date} {amount}", **more)


async def fatura(phone, cartao: dict, month: str) -> dict:
    answer = await phone.get(f"/api/cartoes/{cartao['id']}/faturas/{month}")
    assert answer.status_code == 200, answer.text
    return answer.json()


async def on(phone, cartao: dict, month: str) -> list[str]:
    """The days of what is on the fatura that closes in a month, the latest first."""
    return [one["date"] for one in (await fatura(phone, cartao, month))["entries"]]


def faturas(cartao: dict) -> list[tuple]:
    return [(one["state"], one["closes"], one["due"], one["total"]) for one in cartao["faturas"]]


# --- which fatura -----------------------------------------------------------------------------------


async def test_a_cartao_is_registered_and_both_see_its_open_and_next_fatura(casa, ana, bruno):
    before = casa.db.ledger
    cartao = await made(ana)
    assert (cartao["name"], cartao["closes"], cartao["due"]) == ("Lua Azul", 10, 17)
    assert casa.db.ledger > before  # which is how the other device knows
    await bought(ana, "2026-12-09", "80")
    await bought(ana, "2026-12-10", "45,50")
    [seen] = (await cartoes(bruno))["cartoes"]
    assert faturas(seen) == [("open", "2026-12-10", "2026-12-17", "80,00"), ("coming", "2027-01-10", "2027-01-17", "45,50")]
    assert [one["entries"] for one in seen["faturas"]] == [1, 1]
    assert (await painel(bruno))["cartoes"] == [seen]
    assert (await painel(bruno, "2026-11"))["cartoes"] is None  # they are of now


async def test_one_that_closed_is_there_until_its_due_day(casa, ana):
    cartao = await made(ana)
    await bought(ana, "2026-12-09")
    await go_to(casa, "2026-12-10")
    assert [one["state"] for one in (await cartoes(ana))["cartoes"][0]["faturas"]] == ["closed", "open", "coming"]
    await go_to(casa, "2026-12-17")
    assert (await cartoes(ana))["cartoes"][0]["faturas"][0]["closes"] == "2026-12-10"
    await go_to(casa, "2026-12-18")
    assert (await cartoes(ana))["cartoes"][0]["faturas"][0]["closes"] == "2027-01-10"
    assert await on(ana, cartao, "2026-12") == ["2026-12-09"]  # and it can still be looked at


async def test_what_is_on_a_fatura_and_the_ones_beside_it(casa, ana):
    cartao = await made(ana)
    await bought(ana, "2026-11-10")
    await bought(ana, "2026-12-09")
    seen = await fatura(ana, cartao, "2026-12")
    assert (seen["cartao"], seen["fatura"]["first"], seen["fatura"]["last"]) == ("Lua Azul", "2026-11-10", "2026-12-09")
    assert [one["date"] for one in seen["entries"]] == ["2026-12-09", "2026-11-10"]
    assert (seen["earlier"], seen["later"], seen["fatura"]["total"]) == ("2026-11", "2027-01", "200,00")
    assert (await ana.get("/api/cartoes/99/faturas/2026-12")).status_code == 404


async def test_each_parcela_is_on_a_fatura_of_its_own_across_the_year(casa, ana):
    cartao = await made(ana)
    await bought(ana, "2026-12-10", "300", installments=3)
    assert await on(ana, cartao, "2026-12") == []
    for month, day in (("2027-01", "2026-12-10"), ("2027-02", "2027-01-10"), ("2027-03", "2027-02-10")):
        assert await on(ana, cartao, month) == [day]
    assert (await fatura(ana, cartao, "2027-03"))["fatura"]["total"] == "100,00"


@pytest.mark.parametrize(("closes", "due", "month", "expected"), [
    (31, 7, "2027-02", ("2027-02-28", "2027-03-07")),
    (31, 7, "2028-02", ("2028-02-29", "2028-03-07")),
    (5, 31, "2027-02", ("2027-02-05", "2027-02-28")),
    (28, 5, "2026-12", ("2026-12-28", "2027-01-05")),
    (30, 31, "2027-02", ("2027-02-28", "2027-03-01")),  # never due before it is closed
    (10, 9, "2026-12", ("2026-12-10", "2027-01-09")),
])
async def test_days_that_a_month_does_not_have_and_the_turn_of_the_year(casa, ana, closes, due, month, expected):
    seen = (await fatura(ana, await made(ana, closes=closes, due=due), month))["fatura"]
    assert (seen["closes"], seen["due"]) == expected


async def test_the_last_day_of_a_short_month_is_the_closing_day(casa, ana):
    cartao = await made(ana, closes=31, due=7)
    await bought(ana, "2027-02-27", "80")
    await bought(ana, "2027-02-28", "90")
    assert (await on(ana, cartao, "2027-02"), await on(ana, cartao, "2027-03")) == (["2027-02-27"], ["2027-02-28"])


@pytest.mark.parametrize("day", ["2026-12-29", "2026-12-30", "2026-12-31"])
async def test_no_fatura_has_two_parcelas_of_a_purchase_because_a_month_is_short(casa, ana, day):
    cartao = await made(ana, closes=30, due=7)
    await bought(ana, day, "500", installments=5)
    first = "2026-12" if day < "2026-12-30" else "2027-01"
    months = ["2026-12", "2027-01", "2027-02", "2027-03", "2027-04", "2027-05"]
    begin = months.index(first)
    assert [len(await on(ana, cartao, month)) for month in months] == [int(begin <= n < begin + 5) for n in range(6)]


async def test_an_estorno_lowers_the_fatura_it_falls_on(casa, ana):
    cartao = await made(ana)
    await bought(ana, "2026-11-20", "100")
    await bought(ana, "2026-12-01", "130", kind="refund")
    await excluded(casa.store, (await bought(ana, "2026-12-02", "999"))["entry"]["number"])
    assert (await fatura(ana, cartao, "2026-12"))["fatura"]["total"] == "-30,00"


@pytest.mark.parametrize(("given", "field", "error"), [
    ({"name": " "}, "name", "Dê um nome para o cartão."),
    ({"name": "LUA AZUL"}, "name", "Já existe um cartão com esse nome."),
])
async def test_what_a_cartao_needs(casa, ana, given, field, error):
    await made(ana)
    answer = await create(ana, **{"name": "Outro", **given})
    assert (answer.status_code, answer.json()) == (422, {"field": field, "error": error})
    assert (await create(ana, "Zero", closes=0)).status_code == 422


async def test_a_fatura_is_not_due_on_the_day_it_closes(casa, ana):
    same = {"field": "due", "error": "O vencimento não pode ser no mesmo dia em que a fatura fecha."}
    refused = await create(ana, closes=10, due=10)
    assert (refused.status_code, refused.json()) == (422, same)
    assert (await cartoes(ana))["cartoes"] == []
    cartao = await made(ana)
    for days in ({"closes": 17}, {"due": 10}, {"closes": 3, "due": 3}):
        refused = await change(ana, cartao, **days)
        assert (refused.status_code, refused.json()) == (422, same)
    # One from before this was refused can still have another name.
    casa.db.run("UPDATE cartao_terms SET due = closes")
    [now] = (await change(ana, cartao, name="Lua Nova")).json()["cartoes"]
    assert (now["name"], now["closes"], now["due"]) == ("Lua Nova", 10, 10)


# --- which cartão -----------------------------------------------------------------------------------


async def test_with_one_cartao_what_is_bought_by_credit_card_is_of_it(casa, ana):
    assert (await bought(ana, "2026-12-01", "10"))["cartao"] is None
    cartao = await made(ana)
    detail = await bought(ana, "2026-12-01", "20")
    assert (detail["cartao"], detail["cartao_id"]) == ("Lua Azul", cartao["id"])
    assert detail["fatura"] == {"cartao": cartao["id"], "month": "2026-12", "due": "2026-12-17"}
    assert (await added(ana, amount="30", method="debit_card"))["cartao"] is None
    assert (await added(ana, amount="40", method="credit_card", cartao=None))["cartao"] is None  # another one


async def test_with_two_it_is_of_the_one_that_is_said(casa, ana):
    blue, green = await made(ana), await made(ana, "Folha Verde", 20, 27)
    assert (await ana.get("/api/choices")).json()["cartoes"] == [{"id": one["id"], "name": one["name"]} for one in (blue, green)]
    unsaid = await bought(ana, "2026-12-01", "10")
    assert (unsaid["cartao"], unsaid["fatura"]) == (None, None)
    assert (await cartoes(ana))["loose"] == 1
    assert (await bought(ana, "2026-12-15", "20", cartao=green["id"]))["fatura"]["due"] == "2026-12-27"
    answer = await ana.patch(f"/api/entries/{unsaid['entry']['number']}", json={"revision": unsaid["entry"]["revision"], "cartao": blue["id"]})
    detail = answer.json()
    assert (detail["cartao"], detail["history"][-1]["changes"]) == ("Lua Azul", [{"what": "Cartão", "before": None, "after": "Lua Azul"}])
    assert (await cartoes(ana))["loose"] == 0
    answer = await sent(ana, method="credit_card", cartao=99)
    assert (answer.status_code, answer.json()["field"]) == (422, "cartao")


async def test_a_correction_of_how_it_was_paid_takes_it_on_and_off_the_fatura(casa, ana):
    cartao = await made(ana)
    detail = await added(ana, method="pix")
    for method, days in (("credit_card", ["2026-12-01"]), ("pix", [])):
        answer = await ana.patch(f"/api/entries/{detail['entry']['number']}", json={"revision": detail["entry"]["revision"], "method": method})
        detail = answer.json()
        assert await on(ana, cartao, "2026-12") == days


async def test_all_the_parcelas_are_of_the_cartao_that_the_purchase_is_corrected_to(casa, ana):
    blue, green = await made(ana), await made(ana, "Folha Verde", 10, 17)
    detail = await bought(ana, "2026-12-01", "300", installments=3, cartao=blue["id"])
    change = {"revision": detail["entry"]["revision"], "whole": True, "cartao": green["id"]}
    assert (await ana.patch(f"/api/entries/{detail['entry']['number']}", json=change)).status_code == 200
    for month in ("2026-12", "2027-01", "2027-02"):
        assert (await on(ana, blue, month), len(await on(ana, green, month))) == ([], 1)


async def test_the_next_parcela_from_a_fatura_joins_its_purchase_on_the_same_cartao(casa, ana):
    [blue, green] = [(await made(ana, name))["id"] for name in ("Lua Azul", "Folha Verde")]

    async def line(which: int, day: str, **more) -> dict:
        return await casa.store.insert_transaction(
            kind="expense", amount=100, currency="BRL", occurred_at=casa.now, description="Sofá", counterparty="Loja Azul", method="credit_card",
            plan=plan(10000, 5, which=which, day=date.fromisoformat(day)), user_id=1, created_by=1, **more,
        )  # fmt: skip

    first = await line(1, "2026-10-05", cartao_id=blue)
    other = await line(2, "2026-11-05", cartao_id=green)
    second = await line(2, "2026-11-05")
    assert (second["purchase"], second["card"]) == (first["purchase"], "Lua Azul")
    assert other["purchase"] != first["purchase"]


async def test_the_first_cartao_can_take_what_was_bought_before_it(casa, ana):
    await bought(ana, "2026-12-02", "300", installments=3)
    assert (await cartoes(ana))["loose"] == 1
    cartao = await made(ana, take=True)
    assert cartao["faturas"][0]["total"] == "100,00"
    assert (await cartoes(ana))["loose"] == 0


# --- changing its days, and removing it ---------------------------------------------------------------


async def test_new_days_leave_the_purchases_of_closed_faturas_where_they_are(casa, ana, bruno):
    cartao = await made(ana)
    await bought(ana, "2026-11-05", "10")
    await bought(ana, "2026-11-15", "20")
    await bought(ana, "2026-12-12", "30")
    await bought(ana, "2026-10-28", "600", installments=6)
    await go_to(casa, "2026-12-15")
    before = {month: await fatura(bruno, cartao, month) for month in ("2026-11", "2026-12")}
    answer = await change(ana, cartao, closes=20, due=27)
    [now] = answer.json()["cartoes"]
    assert (now["closes"], now["due"], now["changed_by"]) == (20, 27, "Ana")
    for month, was in before.items():
        seen = await fatura(bruno, cartao, month)
        assert (seen["fatura"], seen["entries"]) == (was["fatura"], was["entries"])
    seen = await fatura(bruno, cartao, "2027-01")
    assert (seen["fatura"]["first"], seen["fatura"]["closes"], seen["fatura"]["due"]) == ("2026-12-10", "2027-01-20", "2027-01-27")
    # One parcela to a fatura, as before: the change skips none and doubles none.
    assert [one["date"] for one in seen["entries"]] == ["2026-12-28", "2026-12-12"]


async def test_days_that_were_typed_wrong_are_right_everywhere_while_nothing_has_closed(casa, ana):
    cartao = await made(ana, closes=1, due=8)
    await bought(ana, "2026-12-01")
    [now] = (await change(ana, cartao, closes=11)).json()["cartoes"]
    assert (now["closes"], now["due"], now["faturas"][0]["closes"], now["faturas"][0]["entries"]) == (11, 8, "2026-12-11", 1)


async def test_of_two_changes_to_a_cartao_the_second_is_shown_the_first(casa, ana, bruno):
    cartao = await made(ana)
    assert (await change(ana, cartao, name="Cartão da Ana")).status_code == 200
    answer = await change(bruno, cartao, closes=12)
    assert (answer.status_code, answer.json()["cartao"]["name"], answer.json()["cartao"]["closes"]) == (409, "Cartão da Ana", 10)


async def test_a_removed_cartao_goes_off_the_list_and_its_lancamentos_stay(casa, ana, bruno):
    cartao = await made(ana)
    number = (await bought(ana, "2026-12-01"))["entry"]["number"]
    spent = (await painel(ana))["spending"]
    remove = f"/api/cartoes/{cartao['id']}/remove"
    assert (await ana.post(remove, json={"revision": cartao["revision"] + 1})).status_code == 409
    assert (await ana.post(remove, json={"revision": cartao["revision"]})).json()["cartoes"] == []
    assert (await bruno.post(remove, json={"revision": cartao["revision"]})).status_code == 404
    detail = await opened(bruno, number)
    assert (detail["cartao"], detail["fatura"], detail["entry"]["excluded"]) == ("Lua Azul", None, False)
    assert (await painel(ana))["spending"] == spent
    # It can still be corrected without losing its cartão, and the name is free again.
    answer = await ana.patch(f"/api/entries/{number}", json={"revision": detail["entry"]["revision"], "cartao": cartao["id"], "amount": "90"})
    assert answer.json()["cartao"] == "Lua Azul"
    again = await made(ana)
    assert again["id"] != cartao["id"] and again["faturas"][0]["entries"] == 0


# --- paying one, and who is told ----------------------------------------------------------------------


async def pay(phone, amount: str, date: str, cartao: dict | None):
    more = {"cartao": cartao["id"]} if cartao else {}
    return await added(phone, kind="transfer", amount=amount, date=date, category="", counterparty="Lua Azul", description="Fatura do cartão", **more)


async def test_paying_a_fatura_is_no_spending_and_says_that_it_was_paid(casa, ana):
    cartao = await made(ana)
    await bought(ana, "2026-12-05", "300")
    await go_to(casa, "2026-12-12")
    before = await painel(ana)
    await pay(ana, "100", "2026-12-12", cartao)
    [paid, *_] = (await cartoes(ana))["cartoes"][0]["faturas"]
    assert (paid["total"], paid["paid"], paid["left"], paid["entries"]) == ("300,00", "100,00", "200,00", 1)
    await pay(ana, "200", "2026-12-12", cartao)
    assert (await cartoes(ana))["cartoes"][0]["faturas"][0]["left"] == "0,00"
    after = await painel(ana)
    assert (after["spending"], after["methods"], after["categories"]) == (before["spending"], before["methods"], before["categories"])
    assert after["spending"] == "300,00"


async def test_a_fatura_is_told_of_at_ten_the_day_before_it_is_due_and_once(casa, ana):
    await made(ana)
    await bought(ana, "2026-12-05", "1234,56")
    _, browser = await casa.notified_phone("Bruno")
    await casa.notify()
    browser.got.clear()
    await go_to(casa, "2026-12-16", 9)
    assert browser.told == []
    await go_to(casa, "2026-12-16", 10)
    assert browser.told == [("nheww", "Lua Azul: a fatura vence amanhã. Pelo que está registrado, são R$ 1.234,56.")]
    await casa.restart()
    await go_to(casa, "2026-12-17", 10)
    assert len(browser.told) == 1


async def test_nheww_that_was_off_the_day_before_tells_it_on_the_due_day_and_not_after(casa, ana):
    await made(ana)
    await made(ana, "Folha Verde", 11, 17)
    await made(ana, "Vazio", 9, 17)
    [blue, green, _] = (await cartoes(ana))["cartoes"]
    await bought(ana, "2026-12-05", "100", cartao=blue["id"])
    await bought(ana, "2026-12-06", "50", cartao=green["id"])
    _, browser = await casa.notified_phone("Bruno")
    await casa.notify()
    browser.got.clear()
    await go_to(casa, "2026-12-17", 11)
    assert browser.told == [("nheww", "Faturas que vencem hoje, pelo que está registrado: Lua Azul, R$ 100,00; Folha Verde, R$ 50,00.")]
    await bought(ana, "2026-12-15", "70", cartao=blue["id"])
    await casa.notify()
    browser.got.clear()
    await go_to(casa, "2027-01-18", 11)
    assert browser.told == []


async def test_nobody_is_told_of_a_fatura_that_was_paid(casa, ana):
    cartao = await made(ana)
    await bought(ana, "2026-12-05", "300")
    await go_to(casa, "2026-12-12")
    await pay(ana, "300", "2026-12-12", cartao)
    _, browser = await casa.notified_phone("Bruno")
    await casa.notify()
    browser.got.clear()
    await go_to(casa, "2026-12-16", 10)
    assert browser.told == []


async def test_a_fixo_is_confirmed_on_the_cartao_of_the_last_time(casa, ana):
    await made(ana)
    green = await made(ana, "Folha Verde")
    fixo = await make(ana, POWER | {"day": 5})
    await confirm(ana, fixo, amount="210")
    [paid] = (await casa.store.find_transactions())
    change = {"revision": 1, "method": "credit_card", "cartao": green["id"]}
    assert (await ana.patch(f"/api/entries/{paid['id']}", json=change)).status_code == 200
    await go_to(casa, "2027-01-05")
    await confirm(ana, fixo, "2027-01", amount="190")
    assert (await casa.store.latest_transactions())[0]["card"] == "Folha Verde"


# --- nheww -------------------------------------------------------------------------------------------

LUNCH = {"kind": "expense", "amount": 45, "description": "Almoço", "counterparty": "Sabor Mineiro", "category": "Restaurantes", "method": "credit_card"}


async def tell(casa, phone, text: str, *turns) -> None:
    casa.llm.queue(*turns)
    await write(phone, text, str(len(casa.llm.requests)))
    await casa.engine.idle()


async def test_with_one_cartao_nheww_asks_nothing(casa, ana):
    await made(ana)
    await tell(casa, ana, "almoço 45 no crédito", use(("record_transaction", LUNCH)), say("-"))
    [told] = casa.llm.tool_results()
    assert told["transaction"]["card"] == "Lua Azul" and "which_card" not in told


async def test_with_two_nheww_records_it_and_is_told_to_ask_which(casa, ana, bruno):
    await made(ana)
    await made(ana, "Folha Verde")
    question = {"question": "Em qual cartão foi o almoço, Ana?", "options": ["Lua Azul", "Folha Verde"], "transaction_id": 1}
    await tell(casa, ana, "almoço 45 no crédito", use(("record_transaction", LUNCH)), use(("ask_question", question)), say("-"))
    told = casa.llm.tool_results()[0]
    assert told["transaction"]["card"] is None
    assert '"Lua Azul", "Folha Verde", "Outro cartão"' in told["which_card"] and "transaction_id" in told["which_card"]
    asked = next(one for one in (await bruno.get("/api/conversa")).json()["items"] if one["question"])
    casa.llm.queue(use(("update_transaction", {"transaction_id": 1, "card": "Folha Verde"})), say("✅ Pronto."))
    answer = await bruno.post("/api/conversa/answer", json={"question": asked["question"]["id"], "option": 1})
    assert answer.status_code < 300, answer.text
    await casa.engine.idle()
    assert "card: not known" in casa.llm.last_context
    assert (await opened(ana))["cartao"] == "Folha Verde"


@pytest.mark.parametrize(("said", "card"), [("cartão lua azul", "Lua Azul"), ("Azul", "Lua Azul"), ("other", None)])
async def test_the_cartao_that_was_said_is_the_registered_one_it_names(casa, ana, said, card):
    await made(ana)
    await made(ana, "Folha Verde")
    await tell(casa, ana, "almoço 45 no azul", use(("record_transaction", LUNCH | {"card": said})), say("-"))
    [told] = casa.llm.tool_results()
    assert told["transaction"]["card"] == card and "which_card" not in told


async def test_a_name_that_is_no_registered_cartao_saves_nothing(casa, ana):
    await made(ana)
    await tell(casa, ana, "almoço 45 no cartão Sol", use(("record_transaction", LUNCH | {"card": "Sol"})), say("❌ Não deu."))
    [told] = casa.llm.tool_results()
    assert not told["ok"] and "Lua Azul" in told["error"] and "other" in told["error"]
    assert await casa.store.find_transactions() == []


async def test_a_cartao_said_without_the_method_is_credit(casa, ana):
    await made(ana)
    await tell(casa, ana, "almoço 45 no Lua Azul", use(("record_transaction", {k: v for k, v in LUNCH.items() if k != "method"} | {"card": "Lua Azul"})), say("-"))
    [told] = casa.llm.tool_results()
    assert (told["transaction"]["method"], told["transaction"]["card"]) == ("credit_card", "Lua Azul")


async def test_a_pending_entry_keeps_the_cartao_until_it_is_recorded(casa, ana):
    await made(ana)
    await made(ana, "Folha Verde")
    known = {"kind": "expense", "amount": 45, "method": "credit_card", "card": "Folha Verde"}
    await tell(casa, ana, "45 no Folha Verde", use(("ask_question", {"question": "Onde foi, Ana?", "entry": known})))
    await tell(casa, ana, "no Sabor Mineiro, almoço", use(("record_transaction", LUNCH | {"pending": 1})), say("-"))
    assert 'card: "Folha Verde"' in casa.llm.last_context
    assert (await opened(ana))["cartao"] == "Folha Verde"


async def test_a_fatura_paid_in_the_conversa_is_a_transfer_that_pays_it(casa, ana):
    await made(ana)
    await bought(ana, "2026-12-05", "300")
    await go_to(casa, "2026-12-12")
    paid = {"kind": "transfer", "amount": 300, "description": "Fatura do cartão", "counterparty": "Lua Azul", "method": "pix", "card": "Lua Azul"}
    await tell(casa, ana, "paguei a fatura do Lua Azul, 300 no pix", use(("record_transaction", paid)), say("-"))
    assert (await cartoes(ana))["cartoes"][0]["faturas"][0]["left"] == "0,00"
    assert (await painel(ana))["spending"] == "300,00"


async def test_nheww_answers_with_the_same_faturas_as_the_painel(casa, ana):
    await made(ana)
    await bought(ana, "2026-12-05", "300", installments=3)
    await bought(ana, "2026-12-11", "50")
    await tell(casa, ana, "@nheww quanto está a fatura?", use(("get_faturas", {})), say("R$ 100,00."))
    [told] = casa.llm.tool_results()
    [card] = told["cards"]
    assert [(one["state"], one["total"], one["due"], [e["amount"] for e in one["entries"]]) for one in card["faturas"]] == [
        ("open", "100.00", "2026-12-17", ["100.00"]), ("coming", "150.00", "2027-01-17", ["100.00", "50.00"]),
    ]  # fmt: skip
    assert "month" in told["note"]
    await tell(casa, ana, "@nheww e a que vence em fevereiro?", use(("get_faturas", {"card": "Lua Azul", "due_in": "2027-02"})), say("R$ 100,00."))
    [told] = casa.llm.tool_results()
    assert [one["due"] for one in told["cards"][0]["faturas"]] == ["2027-02-17"]


async def test_the_model_can_query_the_cartao_of_each_entry(casa, ana):
    await made(ana)
    await bought(ana, "2026-12-05", "300")
    found = await casa.db.query_readonly("SELECT card, sum(spent) FROM ledger GROUP BY 1")
    assert found["rows"] == [["Lua Azul", 300.0]]


async def test_a_casa_without_cartoes_is_told_nothing_of_them(casa, ana):
    await tell(casa, ana, "almoço 45 no crédito", use(("record_transaction", LUNCH)), say("-"))
    assert "# Cards" not in casa.llm.last_context and "which_card" not in casa.llm.tool_results()[0]
    await made(ana)
    await tell(casa, ana, "@nheww oi", say("Oi, Ana."))
    assert '- "Lua Azul" · closes on day 10 · due on day 17' in casa.llm.last_context


async def test_the_notice_of_one_fatura_opens_it_and_the_painel_counts_what_is_on_none(casa, ana):
    _, browser = await casa.notified_phone("Bruno")
    blue = await made(ana)
    await bought(ana, "2026-12-05", "100", cartao=blue["id"])
    await bought(ana, "2026-12-06", "40", cartao=None)
    assert (await painel(ana))["loose"] == 1
    await go_to(casa, "2026-12-16", 10)
    assert browser.got[-1]["address"] == f"#/painel/fatura/{blue['id']}-2026-12"
