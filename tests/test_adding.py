"""Adding a lançamento with the form of the app, which needs no model (#22): what it refuses, what it
warns of, and what everyone sees of it. The form itself is in test_browser_list.py."""

# ruff: noqa: F811 - pytest's fixtures are imported, and then asked for by name

from __future__ import annotations

import asyncio
from datetime import timedelta
from itertools import count

import pytest

from nheww import exclusion
from nheww.llm import OutOfCredits
from tests import test_fixos as fixos
from tests.helpers import FakeLLM, excluded, rows_with, say, use
from tests.phones import write
from tests.test_entries import opened
from tests.test_full_list import found, shops
from tests.test_painel import ana, casa, entry, painel  # noqa: F401 - fixtures too

LUNCH = {
    "kind": "expense", "amount": "45", "date": "2026-12-01", "description": "Almoço", "counterparty": "Sabor Mineiro",
    "category": "Restaurantes", "method": "pix", "person": 1,
}  # fmt: skip
_keys = count()


async def sent(phone, **fields):
    return await phone.post("/api/entries", json={"key": f"formulario-{next(_keys)}", **LUNCH, **fields})


async def added(phone, **fields) -> dict:
    answer = await sent(phone, **fields)
    assert answer.status_code == 201, answer.text
    assert answer.json()["new"]
    return answer.json()["detail"]


async def items(phone) -> list[dict]:
    return (await phone.get("/api/conversa")).json()["items"]


async def test_it_is_in_the_ledger_and_its_line_in_the_conversa_under_who_added_it(casa, ana):
    bruno = await casa.logged_in("Bruno")
    before = casa.db.ledger
    detail = await added(ana, amount="1.234,56", person=2, date="2026-11-30")
    line = detail["entry"]
    assert (line["amount"], line["counterparty"], line["category"], line["method"], line["date"], line["person"]) == ("1.234,56", "Sabor Mineiro", "Restaurantes", "Pix", "2026-11-30", "Bruno")
    assert detail["description"] == "Almoço" and casa.db.ledger > before
    [item] = await items(bruno)
    assert (item["by"], item["author"], item["text"]) == ({"id": 1, "name": "Ana"}, None, "")
    assert item["entry"] == line | {"done": "registrado"}
    [made] = detail["history"]
    assert (made["done"], made["person"], made["by_nheww"], made["at"]) == ("registrado", "Ana", False, "2026-12-01T15:00:00Z")
    assert (await painel(bruno, "2026-11"))["spending"] == "1.234,56"


async def test_what_nheww_records_has_no_name_over_it(casa, ana):
    casa.llm = casa.engine.llm = FakeLLM()
    await casa.restart()
    casa.llm.queue(use(("record_transaction", {k: v for k, v in LUNCH.items() if k != "person"} | {"amount": 45})), say("-"))
    await write(ana, "almoço 45 no pix", "a")
    await casa.engine.idle()
    assert [item["by"] for item in await items(ana) if item["entry"]] == [None]


class Broken(FakeLLM):
    async def chat(self, messages, tools):
        raise OutOfCredits("none")

    async def classify(self, instructions, content):
        raise ConnectionError("no answer")


@pytest.mark.parametrize("model", [None, Broken])
async def test_everything_works_without_the_model(casa, ana, model):
    casa.llm = model and model()
    await casa.restart()
    await write(ana, "@nheww oi", "a")
    await casa.engine.idle()
    number = (await added(ana))["entry"]["number"]
    detail = await opened(ana, number)
    change = {"revision": detail["entry"]["revision"], "amount": "54"}
    assert (await ana.patch(f"/api/entries/{number}", json=change)).status_code == 200
    seen = await found(ana, words="almoco")
    assert seen["totals"]["spent"] == "54,00"
    gone = {"revision": seen["entries"][0]["revision"]}
    assert (await ana.post(f"/api/entries/{number}/exclude", json=gone)).status_code == 200
    assert (await found(ana, words="almoco"))["count"] == 0
    assert (await ana.post(f"/api/entries/{number}/restore")).status_code == 200


@pytest.mark.parametrize(
    ("fields", "field", "error"),
    [
        *(({"amount": amount}, "amount", "Escreva o valor assim: 1.234,56.") for amount in ("", "1,234.56", "12,345", "1.23.4", "-5", "45 reais", "quarenta", "4 5", "1e3", "٤٥")),
        ({"amount": "0,00"}, "amount", "O valor precisa ser maior que zero."),
        ({"date": ""}, "date", "Escolha o dia."),
        ({"date": "2026-02-30"}, "date", "Escolha o dia."),
        ({"date": "0026-12-01"}, "date", "Confira o ano."),
        ({"counterparty": "  "}, "counterparty", "Escreva quem recebeu ou pagou."),
        ({"description": ""}, "description", "Escreva o que foi."),
        ({"category": ""}, "category", "Escolha uma categoria."),
        ({"amount": "0,05", "method": "credit_card", "installments": 10}, "amount", "O valor é baixo demais para dividir em tantas parcelas."),
    ],
)
async def test_what_misses_or_is_unclear_is_refused_beside_its_field_and_never_waits(casa, ana, fields, field, error):
    answer = await sent(ana, **fields)
    assert (answer.status_code, answer.json()) == (422, {"field": field, "error": error})
    assert (await found(ana))["count"] == 0
    assert (await casa.store.pending_entries(), await items(ana)) == ([], [])


@pytest.mark.parametrize("fields", [{"person": 9}, {"kind": "income", "installments": 3}, {"kind": "refund", "installments": 3}, {"installments": 3, "left": 4}, {"left": 2}, {"kind": "x"}, {"key": "x"}])
async def test_what_the_form_cannot_send_is_refused_too(casa, ana, fields):
    assert (await sent(ana, **fields)).status_code == 422
    assert (await found(ana))["count"] == 0


@pytest.mark.parametrize(("typed", "amount"), [("45", "45,00"), ("1.234,56", "1.234,56"), ("1.234", "1.234,00"), ("R$ 9,9", "9,90"), ("45.90", "45,90")])
async def test_amounts_are_typed_as_people_write_them(casa, ana, typed, amount):
    assert (await added(ana, amount=typed))["entry"]["amount"] == amount


async def test_income_and_transfers_may_have_no_categoria(casa, ana):
    for kind in ("income", "transfer"):
        assert (await added(ana, kind=kind, category=""))["entry"]["category"] is None


async def test_an_estorno_lowers_the_spending_and_needs_its_categoria(casa, ana):
    await added(ana, amount="200")
    assert (await sent(ana, kind="refund", category="")).json()["field"] == "category"
    await added(ana, kind="refund", amount="200")  # of the same amount, and no duplicate
    seen = await found(ana)
    assert (seen["totals"]["spent"], seen["count"]) == ("0,00", 2)
    await added(ana, kind="refund", amount="50")
    assert (await found(ana, kind="refund"))["totals"]["spent"] == "-250,00"


async def test_a_new_categoria_is_one_a_person_chose(casa, ana):
    assert (await added(ana, category="Aquário"))["entry"]["category"] == "Aquário"
    assert "Aquário" in (await ana.get("/api/choices")).json()["categories"]


async def test_the_hour_is_the_one_it_was_added_at(casa, ana):
    number = (await added(ana, date="2026-11-30"))["entry"]["number"]
    assert (await casa.store.get_transaction(number))["time"] == "12:00"
    assert (await ana.get("/api/choices")).json()["today"] == "2026-12-01"


# --- in parcelas ----------------------------------------------------------------------------------


async def test_a_purchase_in_parcelas_is_one_line_and_a_row_a_month(casa, ana):
    detail = await added(ana, amount="1.000,00", method="credit_card", installments=3)
    assert [(one["amount"], one["date"]) for one in detail["purchase"]] == [("333,34", "2026-12-01"), ("333,33", "2027-01-01"), ("333,33", "2027-02-01")]
    assert (detail["entry"]["whole"], detail["entry"]["amount"]) == (True, "1.000,00")
    [item] = await items(ana)
    assert item["entry"] == detail["entry"] | {"done": "registrado"}
    assert (await found(ana))["totals"] | {"moved": None} == {"spent": "333,34", "to_pay": "666,66", "received": None, "moved": None, "to_receive": None, "to_move": None}


@pytest.mark.parametrize(("amount", "each"), [("3.000", False), ("300", True)])
async def test_faltam_4_de_10_records_the_ones_still_to_be_paid(casa, ana, amount, each):
    detail = await added(ana, amount=amount, each=each, method="credit_card", installments=10, left=4, date="2026-12-10")
    assert [(one["which"], one["amount"], one["date"]) for one in detail["purchase"]] == [(7, "300,00", "2026-12-10"), (8, "300,00", "2027-01-10"), (9, "300,00", "2027-02-10"), (10, "300,00", "2027-03-10")]
    assert detail["entry"]["method"] == "Crédito, parcelas 7 a 10 de 10, de R$ 300,00"


# --- twice ----------------------------------------------------------------------------------------


async def test_a_probable_duplicate_is_a_warning_that_can_be_overruled(casa, ana):
    number = await entry(casa, "45", "2026-11-30", shop="Sabor Mineiro", person=2)
    answer = await sent(ana)
    assert answer.status_code == 409
    warned = answer.json()
    assert warned["error"] == "Parece que este lançamento já foi registrado."
    assert [(one["number"], one["person"], one["date"]) for one in warned["alike"]] == [(number, "Bruno", "2026-11-30")]
    assert (await found(ana))["count"] == 1 and await items(ana) == []
    # Of the ones that were seen, and of no other: somebody may add one more meanwhile.
    newer = await entry(casa, "45", shop="Sabor Mineiro", person=2)
    again = (await sent(ana, seen=[number])).json()
    assert sorted(one["number"] for one in again["alike"]) == [number, newer]
    await added(ana, seen=[number, newer])
    assert (await found(ana))["count"] == 3


async def test_two_people_who_add_the_same_at_once_are_warned(casa, ana):
    bruno = await casa.logged_in("Bruno")
    answers = await asyncio.gather(sent(ana), sent(bruno, person=2))
    assert sorted(answer.status_code for answer in answers) == [201, 409]
    assert (await found(ana))["count"] == 1


async def test_a_purchase_that_nheww_recorded_is_a_duplicate_too(casa, ana):
    purchase = {"amount": "3.000", "method": "credit_card", "installments": 10}
    await added(ana, **purchase)
    [alike] = (await sent(ana, **purchase)).json()["alike"]
    assert (alike["amount"], alike["whole"]) == ("3.000,00", True)


async def test_the_same_form_sent_twice_is_recorded_once(casa, ana):
    answers = await asyncio.gather(*(sent(ana, key="o-mesmo-formulario") for _ in range(3)))
    assert sorted(answer.status_code for answer in answers) == [200, 200, 201]
    assert len({str(answer.json()["detail"]) for answer in answers}) == 1
    await casa.restart()  # and much later, in another nheww
    casa.pass_time(hours=1)
    later = await sent(ana, key="o-mesmo-formulario", amount="54")
    assert (later.status_code, later.json()["new"], later.json()["detail"]["entry"]["amount"]) == (200, False, "45,00")
    assert ((await found(ana))["count"], len(await items(ana))) == (1, 1)


async def test_a_form_whose_lancamento_is_gone_for_good_does_not_bring_it_back(casa, ana):
    number = (await added(ana, key="o-mesmo-formulario", counterparty="Zebra Azul", description="Tinta especial"))["entry"]["number"]
    await excluded(casa.store, number)
    exclusion.erase_final(casa.store, casa.now + timedelta(days=60))
    assert rows_with(casa.db, "Zebra", "zebra", "Tinta", "tinta") == []
    assert (await sent(ana, key="o-mesmo-formulario")).status_code == 404
    [item] = await items(ana)
    assert (item["by"], item["entry"], item["text"]) == (None, None, exclusion.ERASED)


async def test_nothing_is_half_done_when_it_fails_in_the_middle(casa, ana, monkeypatch):
    async def fails(*args, **more):
        raise RuntimeError

    monkeypatch.setattr(casa.store, "add_message", fails)
    with pytest.raises(RuntimeError):
        await sent(ana, category="Aquário")
    monkeypatch.undo()
    assert (await found(ana))["count"] == 0
    assert "Aquário" not in (await ana.get("/api/choices")).json()["categories"]


# --- everyone else --------------------------------------------------------------------------------


async def test_the_other_person_is_notified_and_whoever_added_it_is_not(casa):
    ana, own = await casa.notified_phone("Ana")
    _, theirs = await casa.notified_phone("Bruno")
    await added(ana)
    await casa.notify()
    assert (own.told, theirs.told) == ([], [("Ana", "Registrou Sabor Mineiro, R$ 45,00")])
    assert theirs.got[0]["place"] == (await items(ana))[0]["id"]


async def test_nheww_knows_of_it_when_somebody_talks_about_it(casa, ana):
    casa.llm = FakeLLM()
    await casa.restart()
    bruno = await casa.logged_in("Bruno")
    number = (await added(ana))["entry"]["number"]
    casa.pass_time(minutes=1)
    casa.llm.queue(use(("update_transaction", {"transaction_id": number, "amount": 54})), say("✅ Corrigi."))
    await write(bruno, "foi 54, não 45", "a")
    await casa.engine.idle()
    # The first step, which decides whether it is for nheww, and then the run itself.
    assert "Ana: " in casa.llm.routed[0] and f"#{number}" in casa.llm.routed[0]
    talk = casa.llm.last_context.split("# Said in the chat")[1]
    assert "[Ana, 2026-12-01 12:00; already handled]" in talk and "Almoço" in talk and f"#{number}" in talk
    assert (await opened(ana, number))["entry"]["amount"] == "54,00"
    assert shops(await found(ana)) == ["Sabor Mineiro"]


# --- what was expected ----------------------------------------------------------------------------

AGREED = {"amount": "2.400", "date": "2026-12-05", "description": "Aluguel de dezembro", "counterparty": "Imobiliária Sol", "category": "Casa"}


@pytest.fixture
async def due(casa, ana):
    """It is 12:00 of 5 December, and the line of the rent waits in the conversa."""
    fixo = await fixos.make(ana)
    await fixos.go_to(casa, "2026-12-05")
    await write(ana, "bom dia", "a")  # something after it
    return fixo


async def waiting_lines(phone) -> list[tuple]:
    return await fixos.lines(phone)


async def test_what_surely_was_expected_is_settled_and_has_one_line(casa, ana, due):
    bruno, theirs = await casa.notified_phone("Bruno")
    [before] = [item["id"] for item in await items(ana) if item["previsto"]]
    answer = (await sent(ana, **AGREED, key="o-mesmo-formulario")).json()
    assert (answer["new"], answer["expected"]) == (True, "Era o previsto do dia 05/12: Aluguel.")
    [line] = [item for item in await items(bruno) if item["entry"]]
    assert (line["id"], line["previsto"], line["by"]["name"]) == (before, None, "Ana")
    assert await waiting_lines(ana) == [("Imobiliária Sol", "recorded", "2026-12-05", "2.400,00")]
    assert await fixos.expected(ana, "2026-12") == [("Aluguel", "confirmed", "2026-12-05", "2.400,00")]
    assert [one["done"] for one in answer["detail"]["history"]] == ["registrado"]
    again = await sent(ana, **AGREED, key="o-mesmo-formulario")
    assert (again.status_code, again.json()) == (200, answer | {"new": False})
    await casa.notify()
    assert ("Ana", "Registrou Imobiliária Sol, R$ 2.400,00") in theirs.told
    assert theirs.got[-1]["place"] == before
    assert (await fixos.confirm(bruno, due)).status_code == 409


async def test_one_paid_before_its_line_is_there_gets_a_line_of_its_own(casa, ana):
    await fixos.make(ana)
    await added(ana, **AGREED | {"date": "2026-12-01"})
    assert await waiting_lines(ana) == [("Imobiliária Sol", "recorded", "2026-12-01", "2.400,00")]
    await fixos.go_to(casa, "2026-12-05")
    assert len(await waiting_lines(ana)) == 1


async def test_what_perhaps_was_expected_is_asked_and_it_is(casa, ana, due):
    other = AGREED | {"amount": "2.450"}
    answer = await sent(ana, **other)
    assert answer.status_code == 409
    [one] = answer.json()["previstos"]
    assert (one["name"], one["amount"], answer.json()["alike"]) == ("Aluguel", "2.400,00", [])
    assert (await found(ana))["count"] == 0
    await added(ana, **other, previsto={"fixo": due, "month": "2026-12"})
    assert await waiting_lines(ana) == [("Imobiliária Sol", "recorded", "2026-12-05", "2.450,00")]


async def test_or_it_is_another_and_the_previsto_goes_on_waiting(casa, ana, due):
    await added(ana, **AGREED | {"amount": "150"}, not_previstos=[{"fixo": due, "month": "2026-12"}])
    assert [line[1] for line in await waiting_lines(ana)] == ["waiting", "recorded"]


async def test_one_confirmed_while_the_person_was_asked_is_a_probable_duplicate(casa, ana, due):
    bruno = await casa.logged_in("Bruno")
    assert (await fixos.confirm(bruno, due)).status_code < 300
    it = {"previsto": {"fixo": due, "month": "2026-12"}}
    [alike] = (await sent(ana, **AGREED | {"amount": "2.450"}, **it)).json()["alike"]
    assert alike["amount"] == "2.400,00"
    await added(ana, **AGREED | {"amount": "2.450"}, **it, seen=[alike["number"]])
    assert [line[3] for line in await waiting_lines(ana)] == ["2.400,00", "2.450,00"]


async def test_one_that_somebody_said_there_was_none_of_is_told(casa, ana, due):
    bruno = await casa.logged_in("Bruno")
    await fixos.dismiss(bruno, due)
    answer = await sent(ana, **AGREED | {"amount": "2.450"}, previsto={"fixo": due, "month": "2026-12"})
    assert (answer.status_code, answer.json()["error"]) == (409, "Bruno já disse que não teve: Aluguel, 05/12.")


async def test_the_tap_and_the_form_at_once_record_one(casa, ana, due):
    bruno = await casa.logged_in("Bruno")
    answers = await asyncio.gather(sent(ana, **AGREED), fixos.confirm(bruno, due))
    assert 409 in [answer.status_code for answer in answers]
    assert (await found(ana))["count"] == 1 and len(await waiting_lines(ana)) == 1


async def test_nheww_reads_it_when_it_was_added_not_where_its_line_is(casa, ana, due):
    casa.pass_time(days=2)  # the line of the previsto is out of what nheww reads by now
    casa.llm = FakeLLM()
    await casa.restart()
    await added(ana, **AGREED)
    casa.pass_time(minutes=1)
    casa.llm.queue(say("-"))
    await write(ana, "@nheww foi 2.450", "b")
    await casa.engine.idle()
    talk = casa.llm.last_context.split("# Said in the chat")[1]
    assert "[Ana, 2026-12-07 12:00; already handled]" in talk and "Aluguel de dezembro" in talk
