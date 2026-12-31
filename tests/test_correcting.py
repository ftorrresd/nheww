"""What a conferência does to the ledger (#77): it corrects what was nearly right, adds what nobody told, and leaves to people what
only they can say. Over HTTP, with a model that says what each movimento is. Up to what is right already: test_conferencias.py.
What the bank's words say, and how far apart two amounts may be: test_bankwords.py and test_comparing.py."""

from __future__ import annotations

import asyncio
import json
from datetime import UTC, date, datetime

import pytest

from nheww import exclusion
from nheww.db import Database
from nheww.engine import MSG_CREDITS_BACK, MSG_NO_CREDITS
from nheww.llm import OutOfCredits, Turn
from tests.helpers import (
    FakeLLM,
    excluded,
    is_doubt,
    is_entry,
    is_new,
    movimentos_in,
    rows_with,
    use,
)
from tests.over_http import ana, bruno, casa, with_people  # noqa: F401 - fixtures
from tests.phones import Casa
from tests.test_conferencias import (
    CHEMIST,
    LUNCH,
    Killed,
    begin,
    conta,
    give,
    item,
    items,
    page,
    tell,
)

# ruff: noqa: F811 - pytest's fixtures are imported, and then asked for by name

RONALDA = ("07", "-150.00", "Pix enviado - RONALDA SOUZA", "a4")


def lunch_of(amount: str, day: str = "05", key: str = "a1") -> tuple:
    return (day, f"-{amount}", "Compra no débito - SABOR MINEIRO", key)


def came(seen: dict) -> list[str]:
    return [one["came"] for one in seen["movimentos"]]


def numbers(seen: dict) -> list[int | None]:
    return [one["entry"] and one["entry"]["number"] for one in seen["movimentos"]]


async def entry(phone, number: int) -> dict:
    answer = await phone.get(f"/api/entries/{number}")
    assert answer.status_code == 200, answer.text
    return answer.json()


async def figures(phone, month: str = "2026-11") -> dict:
    seen = (await phone.get(f"/api/painel?period={month}")).json()
    for one in seen["contas"] or ():
        del one["checked_until"]  # this is what a conferência is for (test_several.py)
    return seen


def count(casa) -> int:
    return casa.store.db.value("SELECT count(*) FROM transactions WHERE status = 'confirmed'")


def says(**answers):
    """The model says this of each movimento: SABOR_MINEIRO=lambda m: is_entry(m, 1)."""
    return lambda there: [answers[name.replace(" ", "_")](number) for name, number in there.items()]


# --- what was nearly right ---------------------------------------------------------------------------------


async def test_of_two_amounts_the_banks_is_kept_with_the_words_that_were_told(casa, ana):
    await conta(ana)
    lunch = await tell(casa)
    before = await entry(ana, lunch)
    casa.llm.settles = [says(SABOR_MINEIRO=lambda m: is_entry(m, lunch))]
    seen = await begin(casa, ana, await give(casa, ana, lunch_of("45.90")))
    assert (came(seen), numbers(seen), count(casa)) == (["corrected"], [lunch], 1)
    assert seen["movimentos"][0]["was"] == {"amount": "45,00", "date": None, "kind": None}
    assert seen["conferencia"]["step"] == "finished" and seen["conferencia"]["corrected"] == 1
    after = await entry(ana, lunch)
    assert after["entry"]["amount"] == "45,90"
    same = ("description", "notes", "method_code", "person_id")
    assert {name: after[name] for name in same} == {name: before[name] for name in same}
    assert after["entry"]["category"] == before["entry"]["category"] == "Restaurantes"
    last = after["history"][-1]
    assert (last["done"], last["person"], last["conferencia"]) == ("conferido", None, seen["conferencia"]["id"])
    assert {"what": "Valor", "before": "R$ 45,00", "after": "R$ 45,90"} in last["changes"]


def offered(seen: dict) -> list[int]:
    """The lançamentos that the first question offers."""
    question = seen["questions"][0]
    return [int(one["code"].removeprefix("same:")) for one in [*question["answers"], *question["more"]] if one["code"].startswith("same:")]


# Told of a shop where the bank has 12,00 on the 10th. It is nearly right: 7,00, a few days off.
SOON = lunch_of("12.00", "10")


async def test_one_of_a_day_that_no_extrato_has_may_be_another_and_people_are_asked(casa, ana):
    await conta(ana)
    told = await tell(casa, day="2026-11-07", amount="7")
    before = await entry(ana, told)
    casa.llm.settles = [says(SABOR_MINEIRO=lambda m: is_entry(m, told)), says(SABOR_MINEIRO=lambda m: is_doubt(m, "which", may_be=[told], counterparty="Sabor Mineiro"))]
    seen = await begin(casa, ana, await give(casa, ana, SOON, first="20261108", last="20261117"))
    assert "elsewhere" in casa.llm.settled[1][-1]["content"]  # it was refused
    assert came(seen) == ["waits"] and offered(seen) == [told]
    assert await entry(ana, told) == before


async def test_and_one_of_a_day_after_the_extrato_is_another(casa, ana):
    await conta(ana)
    told = await tell(casa, day="2026-11-14", amount="7")
    before = await entry(ana, told)
    casa.llm.settles = [says(SABOR_MINEIRO=lambda m: is_new(m, "Sabor Mineiro", "Restaurantes"))]
    seen = await begin(casa, ana, await give(casa, ana, SOON, last="20261113"))
    assert (came(seen), count(casa)) == (["added"], 2) and await entry(ana, told) == before


async def test_unless_another_extrato_of_the_conta_has_that_day(casa, ana):
    await conta(ana)
    told = await tell(casa, day="2026-11-07", amount="7")
    casa.llm.settles = [says(FARMACIA_BOA_HORA=lambda m: is_new(m, "Farmácia Boa Hora", "Saúde")), says(SABOR_MINEIRO=lambda m: is_entry(m, told))]
    await begin(casa, ana, await give(casa, ana, CHEMIST, last="20261107"))
    seen = await begin(casa, ana, await give(casa, ana, SOON, key="2", first="20261108", last="20261117"))
    assert (came(seen), numbers(seen)) == (["corrected"], [told])


async def test_far_from_right_is_a_doubt_and_changes_nothing(casa, ana):
    await conta(ana)
    lunch = await tell(casa)
    before, painel = await entry(ana, lunch), await figures(ana)
    casa.llm.settles = [says(SABOR_MINEIRO=lambda m: is_entry(m, lunch)), says(SABOR_MINEIRO=lambda m: is_doubt(m, "which", may_be=[lunch], counterparty="Sabor Mineiro"))]
    seen = await begin(casa, ana, await give(casa, ana, lunch_of("60.00")))
    assert "not near" in casa.llm.settled[1][-1]["content"]  # it was refused, and tried again
    assert (came(seen), seen["conferencia"]["step"], seen["conferencia"]["waits"]) == (["waits"], "asking", 1)
    doubt = seen["movimentos"][0]["doubt"]
    assert doubt["why"] == "which" and offered(seen) == [lunch]
    assert await entry(ana, lunch) == before
    assert await figures(ana) | {"ledger": 0} == painel | {"ledger": 0}


@pytest.mark.parametrize(("told_on", "bank_on", "day", "hour"), [
    ("2026-11-05", "07", "2026-11-05", "12:30"),  # the bank entered it two days later
    ("2026-11-05", "09", "2026-11-09", ""), ("2026-11-06", "05", "2026-11-05", ""),
])  # fmt: skip
async def test_the_day_becomes_the_banks_unless_it_may_have_been_slow(casa, ana, told_on, bank_on, day, hour):
    await conta(ana)
    lunch = await tell(casa, day=told_on)
    revision = (await casa.store.marks([lunch]))[lunch]["revision"]
    assert (await ana.patch(f"/api/entries/{lunch}", json={"revision": revision, "time": "12:30"})).status_code == 200
    casa.llm.settles = [says(SABOR_MINEIRO=lambda m: is_entry(m, lunch))]
    seen = await begin(casa, ana, await give(casa, ana, lunch_of("45.90", bank_on)))
    now = await entry(ana, lunch)
    assert (now["entry"]["date"], now["time"] or "") == (day, hour)
    assert seen["movimentos"][0]["was"] == {"amount": "45,00", "date": None if day == told_on else told_on, "kind": None}


async def test_a_parcela_gets_its_amount_and_the_others_keep_theirs(casa, ana):
    await conta(ana)
    known = {"kind": "expense", "description": "Curso", "counterparty": "Escola Lua", "method": "boleto", "currency": "BRL", "user_id": 1, "created_by": 1}
    category = casa.store.find_category("Restaurantes")["id"]
    first = (await casa.store.insert_transaction(**known, amount="300", occurred_on=date(2026, 11, 5), installments=3, category_ids=[category]))["id"]
    casa.llm.settles = [says(ESCOLA_LUA=lambda m: is_entry(m, first))]
    await begin(casa, ana, await give(casa, ana, ("05", "-101.50", "Pagamento de boleto - ESCOLA LUA", "b1")))
    amounts = [row["amount_cents"] for row in casa.store.db.rows("SELECT amount_cents FROM transactions ORDER BY id")]
    assert amounts == [10150, 10000, 10000]


# --- what nobody told ----------------------------------------------------------------------------------------


async def test_what_nobody_told_becomes_a_lancamento(casa, ana):
    number = await conta(ana)
    casa.llm.settles = [says(
        FARMACIA_BOA_HORA=lambda m: is_new(m, "Farmácia Boa Hora", "Saúde", method="pix"),
        TARIFA_PACOTE=lambda m: is_new(m, "Nubank", "Outros", method="direct_debit", description="Tarifa do pacote"),
    )]  # fmt: skip
    await tell(casa, day="2026-10-02", amount="12", party="Nubank", category="Outros")
    lines = len(await items(ana))
    seen = await begin(casa, ana, await give(casa, ana, CHEMIST, ("10", "-19.90", "TARIFA PACOTE", "t1")))
    assert came(seen) == ["added", "added"] and seen["conferencia"]["step"] == "finished"
    chemist = await entry(ana, seen["movimentos"][0]["entry"]["number"])
    one = chemist["entry"]
    assert (one["amount"], one["date"], one["counterparty"], one["category"], one["kind"]) == ("32,90", "2026-11-06", "Farmácia Boa Hora", "Saúde", "expense")
    assert (chemist["conta_id"], chemist["conta_filled"], chemist["method_code"], chemist["person_id"]) == (number, False, "debit_card", 1)  # the bank says how
    [recorded] = chemist["history"]
    assert (recorded["done"], recorded["person"], recorded["conferencia"]) == ("registrado", None, seen["conferencia"]["id"])
    assert len(await items(ana)) == lines + 2  # the message with the extrato and the conferência: none of the lançamentos
    assert len(casa.llm.settled) == 1 and casa.llm.requests == []


async def test_the_figures_are_the_extratos_less_what_is_pending(casa, ana):
    await conta(ana)
    lunch = await tell(casa)
    casa.llm.settles = [says(
        SABOR_MINEIRO=lambda m: is_entry(m, lunch), FARMACIA_BOA_HORA=lambda m: is_new(m, "Farmácia Boa Hora", "Saúde"),
        RONALDA_SOUZA=lambda m: is_doubt(m, "what_for", counterparty="Ronalda Souza"),
    )]  # fmt: skip
    seen = await begin(casa, ana, await give(casa, ana, lunch_of("45.90"), CHEMIST, RONALDA))
    assert came(seen) == ["corrected", "added", "waits"]
    spent = casa.store.db.value("SELECT sum(amount_cents) FROM transactions WHERE status = 'confirmed' AND kind = 'expense'")
    assert spent == 4590 + 3290 and "78,80" in json.dumps(await figures(ana))
    doubt = seen["movimentos"][2]["doubt"]
    assert (doubt["why"], doubt["counterparty"], doubt["method"], offered(seen)) == ("what_for", "Ronalda Souza", "pix", [])


async def test_the_same_words_need_no_model_the_next_time(casa, ana):
    await conta(ana)
    casa.llm.settles = [says(FARMACIA_BOA_HORA=lambda m: is_new(m, "Farmácia Boa Hora", "Saúde"))]
    await begin(casa, ana, await give(casa, ana, CHEMIST))
    seen = await begin(casa, ana, await give(casa, ana, ("20", "-15.00", CHEMIST[2], "z"), key="2"))
    assert came(seen) == ["added"] and len(casa.llm.settled) == 1
    assert (seen["movimentos"][0]["entry"]["counterparty"], seen["movimentos"][0]["entry"]["category"]) == ("Farmácia Boa Hora", "Saúde")
    near = await tell(casa, day="2026-11-22", amount="70", party="Farmácia Boa Hora", category="Saúde")
    seen = await begin(casa, ana, await give(casa, ana, ("22", "-71.35", CHEMIST[2], "y"), key="3"))
    assert (came(seen), numbers(seen)) == (["corrected"], [near]) and len(casa.llm.settled) == 1


async def test_what_a_person_corrected_is_what_the_words_mean_from_then_on(casa, ana):
    await conta(ana)
    casa.llm.settles = [says(**{"FARMACIA_BOA_HORA": lambda m: is_new(m, "Farmácia Errada", "Saúde"), "FARMACIA_BOA_HORA_2": lambda m: is_new(m, "Farmácia Errada", "Saúde")})]
    seen = await begin(casa, ana, await give(casa, ana, CHEMIST, ("08", "-11.00", CHEMIST[2], "a9")))
    first = numbers(seen)[0]
    revision = (await casa.store.marks([first]))[first]["revision"]
    assert (await ana.patch(f"/api/entries/{first}", json={"revision": revision, "counterparty": "Boa Hora do Centro"})).status_code == 200
    seen = await begin(casa, ana, await give(casa, ana, ("20", "-15.00", CHEMIST[2], "z"), key="2"))
    assert seen["movimentos"][0]["entry"]["counterparty"] == "Boa Hora do Centro" and len(casa.llm.settled) == 1


async def test_a_contraparte_gets_the_categoria_it_always_has(casa, ana):
    await conta(ana)
    await tell(casa, day="2026-10-02", amount="80", party="Farmácia Boa Hora", category="Mercado")
    casa.llm.settles = [says(FARMACIA_BOA_HORA=lambda m: is_new(m, "Farmácia Boa Hora", "Saúde"))]
    seen = await begin(casa, ana, await give(casa, ana, CHEMIST))
    assert seen["movimentos"][0]["entry"]["category"] == "Mercado"


@pytest.mark.parametrize(("text", "why"), [
    ("Pagamento de fatura", "fatura"), ("Compra no débito - LOJA SAQUE", "cash"),
    ("Pix enviado - ANA PRA", "ours"),
])  # fmt: skip
async def test_money_that_is_no_gasto_and_no_receita_is_left_to_people(casa, ana, text, why):
    await conta(ana, holders=["Ana Prado Lima"])
    before = await figures(ana)
    seen = await begin(casa, ana, await give(casa, ana, ("05", "-500.00", text, "x")))
    assert seen["movimentos"][0]["doubt"]["why"] == why and len(casa.llm.settled) == 0 and count(casa) == 0
    assert await figures(ana) | {"ledger": 0} == before | {"ledger": 0}


async def test_a_new_one_that_was_told_in_another_way_is_not_added_again(casa, ana):
    """Told as paid by credit card, or in cash: adding it would count it twice."""
    await conta(ana)
    lunch = await tell(casa, method="credit_card")
    casa.llm.settles = [says(SABOR_MINEIRO=lambda m: is_new(m, "Sabor Mineiro", "Restaurantes"))] * 3
    seen = await begin(casa, ana, await give(casa, ana, LUNCH))
    assert came(seen) == ["waits"] and count(casa) == 1 and len(casa.llm.settled) == 3
    assert (await entry(ana, lunch))["conta"] is None



# --- an answer that cannot be ---------------------------------------------------------------------------------


@pytest.mark.parametrize("wrong", [
    lambda m, lunch, other: [is_entry(m, other)],  # it was never shown that one
    lambda m, lunch, other: [is_entry(m, lunch) | {"amount": 45.9}],  # it has no say in the amount
    lambda m, lunch, other: [is_entry(m, lunch) | {"category": "Mercado"}],
    lambda m, lunch, other: [is_entry(m, lunch) | {"date": "2026-11-01"}],
    lambda m, lunch, other: [is_entry(m, lunch), is_entry(m, lunch)],
    lambda m, lunch, other: [is_entry(m, lunch), is_entry(m + 1, lunch)],
    lambda m, lunch, other: [is_new(m, "Sabor Mineiro", "Restaurantes")],  # the one it was shown is the same
    lambda m, lunch, other: [is_new(m, "Outra Coisa", "Uma que não existe")],
    lambda m, lunch, other: [is_new(m, "Outra Coisa", "Outros")],
    lambda m, lunch, other: [is_new(m, "Outra Coisa", kind="income")],  # it went out
    lambda m, lunch, other: [is_doubt(m, "which", may_be=[other])],
    lambda m, lunch, other: [],
    lambda m, lunch, other: Turn("Pronto!", [], {"role": "assistant", "content": "Pronto!"}),
    lambda m, lunch, other: use(("record_transaction", {"amount": 1})),
])  # fmt: skip
async def test_an_answer_that_cannot_be_changes_nothing_and_is_tried_again(casa, ana, wrong):
    await conta(ana)
    lunch, other = await tell(casa), await tell(casa, day="2026-11-20", amount="45.90", party="Loja Lua")
    before = [await entry(ana, number) for number in (lunch, other)]
    casa.llm.settles = [lambda there: wrong(*there.values(), lunch, other)] * 3
    seen = await begin(casa, ana, await give(casa, ana, lunch_of("45.90")))
    assert len(casa.llm.settled) == 3 and [await entry(ana, number) for number in (lunch, other)] == before
    assert (came(seen), seen["movimentos"][0]["doubt"]["why"], count(casa)) == (["waits"], "unclear", 2)


async def test_what_was_wrong_with_one_costs_the_others_nothing(casa, ana):
    await conta(ana)
    bad = says(SABOR_MINEIRO=lambda m: is_entry(m, 99), FARMACIA_BOA_HORA=lambda m: is_new(m, "Farmácia Boa Hora", "Saúde"))
    casa.llm.settles = [bad, bad, bad, says(FARMACIA_BOA_HORA=lambda m: is_new(m, "Farmácia Boa Hora", "Saúde"))]
    assert came(await begin(casa, ana, await give(casa, ana, LUNCH, CHEMIST))) == ["waits", "added"]


# --- while the model thinks -------------------------------------------------------------------------------------


async def test_what_is_told_while_the_model_thinks_is_not_added_again(casa, ana):
    await conta(ana)

    async def slowly(there):
        await tell(casa, "2026-11-06", "32.90", "Farmácia Boa Hora", category="Saúde")
        return [is_new(there["FARMACIA BOA HORA"], "Farmácia Boa Hora", "Saúde")]

    casa.llm.settles = [slowly]
    seen = await begin(casa, ana, await give(casa, ana, CHEMIST))
    assert (came(seen), count(casa)) == (["right"], 1)


async def test_and_what_is_only_like_it_is_shown_to_the_model_first(casa, ana):
    await conta(ana)
    told = []

    async def slowly(there):
        told.append(await tell(casa, "2026-11-06", "30", "Farmácia Boa Hora", category="Saúde"))
        return [is_new(there["FARMACIA BOA HORA"], "Farmácia Boa Hora", "Saúde")]

    casa.llm.settles = [slowly, says(FARMACIA_BOA_HORA=lambda m: is_entry(m, told[0]))]
    seen = await begin(casa, ana, await give(casa, ana, CHEMIST))
    assert (came(seen), numbers(seen), count(casa)) == (["corrected"], told, 1)


async def test_one_that_changed_meanwhile_is_not_corrected_unseen(casa, ana):
    await conta(ana)
    lunch = await tell(casa)

    async def slowly(there):
        await casa.store.update_transaction(lunch, {"amount": "80"}, by=1)
        return [is_entry(there["SABOR MINEIRO"], lunch)]

    casa.llm.settles = [slowly]
    seen = await begin(casa, ana, await give(casa, ana, lunch_of("45.90")))
    assert came(seen) == ["waits"] and (await entry(ana, lunch))["entry"]["amount"] == "80,00"


async def test_people_may_end_it_while_the_model_thinks(casa, ana):
    await conta(ana)
    given = await give(casa, ana, CHEMIST)

    async def slowly(there):
        await ana.post(f"/api/conferencias/{given['conferencia']['id']}/end")
        return [is_new(there["FARMACIA BOA HORA"], "Farmácia Boa Hora", "Saúde")]

    casa.llm.settles = [slowly]
    assert (await begin(casa, ana, given))["conferencia"]["ended_by"] == "Ana" and count(casa) == 0


# --- the model's runs -----------------------------------------------------------------------------------------------


async def test_the_limit_of_the_day_is_looked_at_before_it_begins_and_not_after(casa, ana):
    await conta(ana)
    given = await give(casa, ana, *(("05", f"-{n}.00", f"Compra - LOJA {chr(64 + n)}Z", f"k{n}") for n in range(1, 26)))
    casa.engine.settings.daily_run_limit = 0
    answer = await ana.post(f"/api/conferencias/{given['conferencia']['id']}/begin")
    assert answer.status_code == 429 and "limite de hoje" in answer.json()["error"]
    assert (await item(ana))["conferencia"]["step"] == "collecting"
    casa.engine.settings.daily_run_limit = 1
    assert (await begin(casa, ana, given))["conferencia"]["waits"] == 25 and len(casa.llm.settled) == 3  # three parts
    assert not await casa.engine.over_the_limit()  # none of them was taken from what people may ask today


async def test_without_credits_it_waits_and_goes_on_when_they_are_back(casa, ana):
    await conta(ana)
    lunch = await tell(casa)
    casa.llm.settles = [OutOfCredits("gone"), says(SABOR_MINEIRO=lambda m: is_entry(m, lunch))]
    seen = await begin(casa, ana, await give(casa, ana, lunch_of("45.90")))
    assert (came(seen), seen["conferencia"]["step"], seen["movimentos"][0]["doubt"]) == (["waits"], "comparing", None)
    casa.llm.route(OutOfCredits("still"))
    for _ in range(3):
        casa.pass_time(hours=1)
        await casa.tick()
        await casa.engine.idle()
    said = [one["text"] for one in await items(ana) if one["text"] in (MSG_NO_CREDITS, MSG_CREDITS_BACK)]
    assert said == [MSG_NO_CREDITS, MSG_CREDITS_BACK]
    assert (await item(ana))["conferencia"]["step"] == "finished" and (await entry(ana, lunch))["entry"]["amount"] == "45,90"


async def test_no_log_has_what_the_model_was_asked_or_answered(casa, ana, caplog):
    """The error of a provider may bring back what was sent to it."""
    await conta(ana)
    casa.llm.settles = [ValueError("no JSON: FARMACIA segredo")]
    await begin(casa, ana, await give(casa, ana, CHEMIST))
    assert "ValueError" in caplog.text and "segredo" not in caplog.text


async def test_a_model_that_does_not_answer_is_asked_again_and_in_the_end_people_are(casa, ana):
    await conta(ana)
    casa.llm.settles = [TimeoutError("slow")] * 5
    given = await give(casa, ana, CHEMIST)
    await begin(casa, ana, given)
    for tries, minutes in enumerate((1, 10, 60, 240), 2):
        casa.pass_time(minutes=minutes - 0.5)
        await casa.tick()
        await casa.engine.idle()
        assert len(casa.llm.settled) == tries - 1
        casa.pass_time(minutes=1)
        await casa.tick()
        await casa.engine.idle()
        assert len(casa.llm.settled) == tries
    now = (await item(ana))["conferencia"]
    assert (now["step"], now["waits"]) == ("asking", 1)


async def test_without_a_model_what_needs_it_is_listed_and_nothing_more(casa, ana):
    await conta(ana)
    lunch = await tell(casa)
    given = await give(casa, ana, LUNCH, CHEMIST)
    casa.engine.available = False  # started again without its key
    seen = await begin(casa, ana, given)
    assert (came(seen), numbers(seen), seen["conferencia"]["step"]) == (["right", "waits"], [lunch, None], "asking")
    assert seen["movimentos"][1]["doubt"] is None and casa.llm.settled == []


# --- what people do with a doubt -----------------------------------------------------------------------------------------


async def doubtful(casa, ana, *movimentos: tuple, **more) -> dict:
    """A conferência with doubts. -> its page."""
    await conta(ana)
    return await begin(casa, ana, await give(casa, ana, *(movimentos or (RONALDA,)), **more))


def form(doubt: dict, **more) -> dict:
    return {
        "key": "form-of-ronalda", "doubt": doubt["id"], "kind": "expense", "amount": "150,00", "date": "2026-11-07", "description": "Faxina",
        "counterparty": "Ronalda", "category": "Casa", "method": "pix", "person": 1,
    } | more  # fmt: skip


async def test_a_person_completes_one(casa, ana, bruno):
    seen = await doubtful(casa, ana)
    [one] = seen["movimentos"]
    before = len(await items(ana))
    answer = await bruno.post("/api/entries", json=form(one["doubt"], amount="999,00"))  # the amount is the bank's
    assert answer.status_code == 201, answer.text
    detail = answer.json()["detail"]
    assert (detail["entry"]["amount"], detail["conta"]) == ("150,00", "Nubank da Ana")
    assert (detail["history"][0]["person"], detail["history"][0]["conferencia"]) == ("Bruno", seen["conferencia"]["id"])
    again = await ana.post("/api/entries", json=form(one["doubt"]))
    assert again.status_code == 200 and again.json()["new"] is False and count(casa) == 1
    now = await page(ana, {"conferencia": seen["conferencia"]})
    assert came(now) == ["added"] and now["conferencia"]["waits"] == 0
    await casa.engine.idle()
    assert (await item(ana))["conferencia"]["step"] == "finished" and len(await items(ana)) == before
    # And Ronalda is known from now on.
    later = await begin(casa, ana, await give(casa, ana, ("21", "-150.00", RONALDA[2], "b4"), key="2"))
    assert later["movimentos"][0]["entry"]["counterparty"] == "Ronalda" and later["movimentos"][0]["entry"]["category"] == "Casa"


@pytest.mark.parametrize(("sent", "field"), [
    ({"kind": "income", "category": ""}, None), ({"method": "credit_card"}, None), ({"method": "cash"}, None), ({"installments": 3}, None),
    ({"date": "2026-11-03"}, "date"), ({"date": "2026-11-08"}, "date"), ({"description": ""}, "description"),
])  # fmt: skip
async def test_and_not_as_something_else_than_the_bank_says(casa, ana, sent, field):
    [one] = (await doubtful(casa, ana))["movimentos"]
    answer = await ana.post("/api/entries", json=form(one["doubt"], **sent))
    assert (answer.status_code, answer.json().get("field")) == (422, field) and count(casa) == 0


async def test_or_throws_it_away(casa, ana, bruno):
    seen = await doubtful(casa, ana)
    doubt = seen["movimentos"][0]["doubt"]
    for phone, status in ((ana, 200), (ana, 200), (bruno, 409)):
        answer = await phone.post(f"/api/conferencias/doubts/{doubt['id']}/tap", json={"code": "leave"})
        assert answer.status_code == status
    await casa.engine.idle()
    assert (await item(ana))["conferencia"]["step"] == "finished"
    assert (await ana.post("/api/entries", json=form(doubt))).status_code == 409 and count(casa) == 0
    assert (await ana.post("/api/conferencias/doubts/77/tap", json={"code": "leave"})).status_code == 404


async def test_one_that_somebody_tells_after_all_waits_no_more(casa, ana):
    seen = await doubtful(casa, ana)
    number = await tell(casa, "2026-11-07", "150", "Ronalda", method="pix")
    await casa.engine.idle()
    now = await page(ana, seen_as(seen))
    assert (came(now), numbers(now), now["conferencia"]["step"]) == (["right"], [number], "finished")
    assert (await ana.post("/api/entries", json=form(seen["movimentos"][0]["doubt"]))).status_code == 404


def seen_as(seen: dict) -> dict:
    return {"conferencia": seen["conferencia"]}


async def test_a_doubt_is_no_pending_lancamento_of_the_conversa(casa, ana):
    await doubtful(casa, ana)
    casa.pass_time(days=1)
    await casa.tick()
    ana = await casa.logged_in("Ana")
    assert [one for one in await items(ana) if one["question"] or one["pending"]] == []
    assert await casa.store.pending_entries() == []


# --- the same extrato again ------------------------------------------------------------------------------------------------


async def test_the_days_of_an_extrato_that_came_before_double_nothing(casa, ana):
    """Every fate of a movimento, in an extrato that has all of them again and one more."""
    shop = ("08", "-70.00", "Compra no débito - LOJA LUA", "a5")
    book = ("09", "-61.00", "Compra no débito - LIVRARIA SOL", "a6")
    casa.llm.settles = [says(
        FARMACIA_BOA_HORA=lambda m: is_new(m, "Farmácia Boa Hora", "Saúde"), LOJA_LUA=lambda m: is_new(m, "Loja Lua", "Casa"),
        RONALDA_SOUZA=lambda m: is_doubt(m, "what_for"), LIVRARIA_SOL=lambda m: is_doubt(m),
    )]  # fmt: skip
    seen = await doubtful(casa, ana, CHEMIST, RONALDA, shop, book)
    assert came(seen) == ["added", "waits", "added", "waits"]
    await excluded(casa.store, numbers(seen)[2])
    await ana.post(f"/api/conferencias/doubts/{seen['movimentos'][3]['doubt']['id']}/tap", json={"code": "leave"})
    await ana.post(f"/api/conferencias/{seen['conferencia']['id']}/end")

    again = await begin(casa, ana, await give(casa, ana, CHEMIST, RONALDA, shop, book, LUNCH, key="2"))
    assert came(again) == ["waits", "right", "waits", "out", "out"]  # the lunch, and then as they were
    assert count(casa) == 1 and len(casa.llm.settled) == 2  # and the model was asked about the lunch alone
    assert list(movimentos_told(casa)) == ["SABOR MINEIRO"]
    # It is asked once: whoever completes it there has completed both.
    assert (await page(ana, seen_as(seen)))["movimentos"][1]["doubt"] is None
    await ana.post("/api/entries", json=form(again["movimentos"][2]["doubt"]))
    assert came(await page(ana, seen_as(seen))) == ["added", "added", "out", "out"] and count(casa) == 2


def movimentos_told(casa) -> dict:
    return movimentos_in(casa.llm.settled[-1][1]["content"])


# --- who is told, and what is erased -----------------------------------------------------------------------------------------


async def test_no_phone_rings_for_what_it_adds_nor_for_a_cota_of_a_month_that_is_over(casa, ana):
    _, browser = await casa.notified_phone("Bruno")
    number = casa.store.find_category("Saúde")["id"]
    assert (await ana.post("/api/cotas", json={"limit": "10", "categories": [number]})).status_code == 200
    casa.now = datetime(2026, 12, 9, 15, tzinfo=UTC)
    await conta(ana)
    given = await give(casa, ana, CHEMIST)
    await casa.notify()
    browser.got.clear()
    casa.llm.settles = [says(FARMACIA_BOA_HORA=lambda m: is_new(m, "Farmácia Boa Hora", "Saúde"))]
    assert came(await begin(casa, ana, given)) == ["added"]
    await casa.notify()
    assert browser.told == [("nheww", "A conferência do extrato terminou, com 1 movimentação conferida.")]


async def test_one_that_is_erased_leaves_nothing_of_itself_and_never_comes_back(casa, ana):
    seen = await doubtful(casa, ana)
    await ana.post("/api/entries", json=form(seen["movimentos"][0]["doubt"], description="Zebra listrada", counterparty="Zebra Azul"))
    await casa.engine.idle()
    await excluded(casa.store, 1)
    exclusion.erase_final(casa.store, datetime(2027, 6, 1, tzinfo=UTC))
    assert rows_with(casa.db, "Zebra Azul", "Zebra listrada", "zebra") == []
    assert came(await page(ana, seen_as(seen))) == ["out"]
    again = await begin(casa, ana, await give(casa, ana, RONALDA, key="2"))
    assert came(again) == ["out"] and count(casa) == 0


# --- a stop ---------------------------------------------------------------------------------------------------------------------


async def test_stopped_anywhere_it_loses_and_doubles_nothing(monkeypatch, tmp_path):
    many = 6

    async def life(dies_at: int | None) -> tuple[bool, list]:
        """The program dies at the nth statement after "Pode conferir", and is started again."""
        casa = Casa(tmp_path / f"life-{dies_at}.db")
        casa.llm = FakeLLM()
        await with_people(casa)
        ana = await casa.logged_in("Ana")
        await conta(ana)
        for n in range(1, many + 1):
            await tell(casa, amount=str(100 * n), party=f"Lugar {'abcdef'[n - 1] * 4}")

        def answer(there):
            given = []
            for name, m in there.items():
                n = "abcdef".index(name[-1].lower()) + 1
                kind = name.split()[0]
                given.append(is_entry(m, n) if kind == "LUGAR" else is_new(m, f"Nova {name[-1] * 4}", "Casa") if kind == "NOVA" else is_doubt(m))
            return given

        casa.llm.settles = [answer] * 20
        rows = [("05", f"-{100 * n + 3}.00", f"Compra - {kind} {'ABCDEF'[n - 1] * 4}", f"{kind}{n}") for n in range(1, many + 1) for kind in ("LUGAR",)]
        rows += [("06", f"-{1000 * n + 3}.00", f"Compra - {kind} {'ABCDEF'[n - 1] * 4}", f"{kind}{n}") for n in range(1, many + 1) for kind in ("NOVA", "QUEM")]
        given = await give(casa, ana, *rows)
        casa.engine._stopping = True  # so that the test says when it begins
        await ana.post(f"/api/conferencias/{given['conferencia']['id']}/begin")
        casa.engine._stopping = False
        left = [dies_at]

        def frail(original):
            def statement(self, sql, *args):
                if left[0] is not None:
                    left[0] -= 1
                    if left[0] < 0:
                        raise Killed
                return original(self, sql, *args)

            return statement

        with monkeypatch.context() as patch:
            for name in ("rows", "run"):
                patch.setattr(Database, name, frail(getattr(Database, name)))
            try:
                casa.engine.compare()
                while tasks := list(casa.engine._attending):
                    await asyncio.gather(*tasks)
            except Killed:
                pass
        died = left[0] is not None and left[0] < 0
        await casa.restart()
        await casa.engine.start()
        await casa.engine.idle()
        seen = await page(ana, given)
        amounts = [row["amount_cents"] for row in casa.db.rows("SELECT amount_cents FROM transactions ORDER BY amount_cents")]
        changes = casa.db.value("SELECT count(*) FROM entry_changes WHERE conferencia_id IS NOT NULL")
        await casa.stop()
        return died, [came(seen), seen["conferencia"]["step"], amounts, changes]

    _, whole = await life(None)
    assert whole[0] == ["corrected"] * many + ["added", "waits"] * many and whole[3] == 2 * many
    at, died = 0, True
    while died:
        died, now = await life(at)
        assert now == whole, f"stopped at statement {at}"
        at += 13
    assert at > 100


async def test_the_same_amount_a_day_later_at_another_shop_is_not_certain(casa, ana):
    """Somebody told a purchase that the bank has not, and the day after it the bank has the same amount from somebody else."""
    await conta(ana)
    toy = await tell(casa, "2026-11-04", party="Loja do Brinquedo")
    casa.llm.settles = [says(SABOR_MINEIRO=lambda m: is_new(m, "Sabor Mineiro", "Restaurantes"))]
    seen = await begin(casa, ana, await give(casa, ana, LUNCH))
    assert (came(seen), count(casa)) == (["added"], 2) and numbers(seen) != [toy]


async def test_but_of_the_same_day_or_with_a_name_in_common_it_is(casa, ana):
    await conta(ana)
    there = [await tell(casa, party="Cantina da Vila"), await tell(casa, amount="63.20", party="Mineiro")]
    seen = await begin(casa, ana, await give(casa, ana, LUNCH, ("06", "-63.20", "Compra no débito - SABOR MINEIRO", "b")))
    assert numbers(seen) == there and casa.llm.settled == []
