"""Fixos and previstos (#26): what the casa pays or receives every month, what each month expects of it,
and that one previsto comes to one lançamento. Over HTTP, as two phones would, with a scripted model."""

from __future__ import annotations

import re
import time
from dataclasses import replace
from datetime import UTC, datetime
from pathlib import Path

import pytest

from nheww import previstos
from nheww.models import Attachment, Inbound
from tests.helpers import FakeFiles, excluded, rows_with, say, use
from tests.over_http import ana, bruno, casa, filed  # noqa: F401 - fixtures
from tests.pdfs import pdf
from tests.phones import write

# ruff: noqa: F811 - pytest's fixtures are imported, and then asked for by name

RENT = {
    "kind": "expense", "name": "Aluguel", "counterparty": "Imobiliária Sol", "category": "Casa",
    "day": 5, "amount": "2.400,00", "varies": False, "month": "2026-12",
}  # fmt: skip
POWER = RENT | {"name": "Luz", "counterparty": "Energia do Vale", "category": "Contas", "day": 10, "amount": "210,00", "varies": True}
SALARY = RENT | {"kind": "income", "name": "Salário", "counterparty": "Horizonte Azul", "category": "", "amount": "5.200,00"}


async def go_to(casa, day: str, hour: int = 12) -> None:
    """The clock of the casa, which is three hours behind UTC, and what the scheduler does then."""
    casa.now = datetime.fromisoformat(f"{day}T{hour:02d}:00-03:00").astimezone(UTC)
    await casa.tick()


async def listed(phone) -> list[dict]:
    return (await phone.get("/api/fixos")).json()["fixos"]


async def make(phone, fixo: dict = RENT, **more) -> int:
    answer = await phone.post("/api/fixos", json=filed(fixo | more))
    assert answer.status_code == 200, answer.text
    [found] = [one["id"] for one in answer.json()["fixos"] if one["name"] == (fixo | more)["name"]]
    return found


async def items(phone) -> list[dict]:
    return (await phone.get("/api/conversa")).json()["items"]


async def lines(phone) -> list[tuple]:
    """The previstos and the lançamentos that the conversa shows, in order."""
    out = []
    for one in await items(phone):
        if one["previsto"]:
            out.append((one["previsto"]["name"], one["previsto"]["state"], one["previsto"]["date"], one["previsto"]["amount"]))
        elif one["entry"]:
            out.append((one["entry"]["counterparty"], "excluded" if one["entry"]["excluded"] else "recorded", one["entry"]["date"], one["entry"]["amount"]))
    return out


async def month(phone, text: str) -> dict:
    return (await phone.get(f"/api/painel?period={text}")).json()


async def expected(phone, text: str) -> list[tuple]:
    return [(one["name"], one["state"], one["date"], one["amount"]) for one in (await month(phone, text))["previstos"]]


async def confirm(phone, fixo: int, month: str = "2026-12", seen: str = "2.400,00", **more):
    return await phone.post("/api/previstos/confirm", json={"fixo": fixo, "month": month, "seen": seen, **more})


async def dismiss(phone, fixo: int, month: str = "2026-12"):
    return await phone.post("/api/previstos/dismiss", json={"fixo": fixo, "month": month})


async def change(phone, number: int, fixo: dict = RENT, **more):
    given = {name: value for name, value in filed(fixo | more).items() if name != "kind"}
    return await phone.patch(f"/api/fixos/{number}", json=given)


async def end(phone, number: int, month: str):
    return await phone.post(f"/api/fixos/{number}/end", json={"month": month})


async def ledger(casa) -> list[tuple]:
    return [
        (one["counterparty"], one["amount"], one["date"])
        for one in await casa.store.find_transactions(limit=50)
    ]


# --- a previsto on its day ---------------------------------------------------------------------------


async def test_on_its_day_the_previsto_is_in_the_conversa_and_confirming_it_records_it(casa, ana, bruno):
    rent = await make(ana)
    await go_to(casa, "2026-12-04")
    assert await lines(ana) == []
    await go_to(casa, "2026-12-05")
    assert await lines(ana) == [("Aluguel", "waiting", "2026-12-05", "2.400,00")]
    assert (await month(ana, "2026-12"))["spending"] == "0,00"
    [before] = await items(ana)

    assert (await confirm(bruno, rent)).status_code == 204
    # It is a lançamento like any other now, in the same place.
    [after] = await items(ana)
    assert after["id"] == before["id"] and after["previsto"] is None
    entry = after["entry"]
    assert (entry["counterparty"], entry["amount"], entry["category"], entry["date"], entry["person"], entry["done"]) == (
        "Imobiliária Sol", "2.400,00", "Casa", "2026-12-05", "Bruno", "registrado",
    )  # fmt: skip
    painel = await month(ana, "2026-12")
    assert painel["spending"] == "2.400,00" and painel["previstos"][0]["by"] == "Bruno"
    assert (await ana.get(f"/api/entries/{entry['number']}")).json()["description"] == "Aluguel"


async def test_two_taps_record_one(casa, ana, bruno):
    rent = await make(ana)
    await go_to(casa, "2026-12-05")
    assert (await confirm(ana, rent)).status_code == 204
    late = await confirm(bruno, rent)
    assert (late.status_code, late.json()) == (409, {"error": "Ana já confirmou: Aluguel, 05/12."})
    assert (await confirm(ana, rent)).status_code == 204  # the same tap, sent again
    assert (await dismiss(bruno, rent)).status_code == 409
    assert await ledger(casa) == [("Imobiliária Sol", "2400.00", "2026-12-05")]


async def test_one_that_varies_is_estimated_by_the_last_one_and_asks_for_the_real_amount(casa, ana):
    power = await make(ana, POWER)
    await go_to(casa, "2026-12-10")
    asked = await confirm(ana, power, seen="210,00")
    assert (asked.status_code, asked.json()) == (422, {"field": "amount", "error": "Escreva quanto foi."})
    assert (await confirm(ana, power, seen="210,00", amount="0")).status_code == 422
    assert (await confirm(ana, power, seen="210,00", amount="198,75")).status_code == 204
    await go_to(casa, "2027-01-10")
    assert await lines(ana) == [("Energia do Vale", "recorded", "2026-12-10", "198,75"), ("Luz", "waiting", "2027-01-10", "198,75")]
    assert (await items(ana))[-1]["previsto"]["estimate"]
    # Corrected, it is the corrected one that counts.
    number = (await items(ana))[0]["entry"]["number"]
    await casa.store.update_transaction(number, {"amount": "205.10"}, by=1)
    assert (await items(ana))[-1]["previsto"]["amount"] == "205,10"
    # Told anew what it is about, it is that until one was paid.
    await change(ana, power, POWER, month="2027-01", amount="300,00")
    assert (await items(ana))[-1]["previsto"]["amount"] == "300,00"


async def test_one_that_varies_is_still_estimated_by_the_last_one_after_it_is_changed(casa, ana):
    power = await make(ana, POWER)
    await go_to(casa, "2026-12-10")
    await confirm(ana, power, seen="210,00", amount="198,75")
    # The form shows what it is about now, and sends that back with what was changed.
    [shown] = await listed(ana)
    assert shown["amount"] == "198,75"
    changed = await change(ana, power, POWER, month="2027-01", amount="198,75", day=12, name="Conta de luz")
    assert changed.json()["fixos"][0]["amount"] == "198,75"
    assert await expected(ana, "2027-01") == [("Conta de luz", "waiting", "2027-01-12", "198,75")]
    # It is not the amount somebody said: corrected, the last one is followed.
    await casa.store.update_transaction(1, {"amount": "205.10"}, by=1)
    assert await expected(ana, "2027-01") == [("Conta de luz", "waiting", "2027-01-12", "205,10")]
    # Nor when nheww is asked for the change.
    await told(casa, ana, "a luz agora vence dia 14", use(("save_fixo", {"fixo": power, "day": 14})), say("-"))
    assert await expected(ana, "2027-01") == [("Conta de luz", "waiting", "2027-01-14", "205,10")]
    # What somebody says it is about counts until one was paid.
    await change(ana, power, POWER, month="2027-01", amount="300,00")
    assert (await expected(ana, "2027-01"))[0][3] == "300,00"


async def test_nothing_that_happened_has_one_that_nobody_confirmed(casa, ana):
    await make(ana)
    await make(ana, SALARY)
    await go_to(casa, "2026-12-20")
    for text in ("2026-12", "2026"):
        painel = await month(ana, text)
        assert (painel["income"], painel["spending"], painel["left"], painel["coming"], painel["entries"]) == ("0,00", "0,00", "0,00", None, 0)
    assert (await casa.db.query_readonly("SELECT count(*) FROM ledger"))["rows"] == [[0]]


async def test_none_this_month_leaves_the_fixo_as_it_is(casa, ana, bruno):
    rent = await make(ana)
    await go_to(casa, "2026-12-05")
    assert (await dismiss(bruno, rent)).status_code == 204
    assert await lines(ana) == [("Aluguel", "dismissed", "2026-12-05", "2.400,00")]
    assert (await items(ana))[0]["previsto"]["by"] == "Bruno"
    refused = await confirm(ana, rent)
    assert (refused.status_code, refused.json()["error"]) == (409, "Bruno já disse que não teve: Aluguel, 05/12.")
    await go_to(casa, "2027-01-05")
    assert (await lines(ana))[1:] == [("Aluguel", "waiting", "2027-01-05", "2.400,00")]
    assert await ledger(casa) == []


async def test_whoever_said_so_by_mistake_takes_it_back(casa, ana):
    rent = await make(ana)
    await go_to(casa, "2026-12-05")
    await dismiss(ana, rent)
    assert (await ana.post("/api/previstos/expect", json={"fixo": rent, "month": "2026-12"})).status_code == 204
    assert await lines(ana) == [("Aluguel", "waiting", "2026-12-05", "2.400,00")]
    assert (await confirm(ana, rent)).status_code == 204


async def test_what_nobody_confirmed_stays_as_late_and_is_not_asked_again(casa, ana):
    rent = await make(ana)
    for day in range(5, 32):
        await go_to(casa, f"2026-12-{day:02d}")
    assert await lines(ana) == [("Aluguel", "waiting", "2026-12-05", "2.400,00")]
    await go_to(casa, "2027-01-02")
    # In the month that begins the Painel still has it, and its own month too.
    assert await expected(ana, "2027-01") == [("Aluguel", "waiting", "2026-12-05", "2.400,00"), ("Aluguel", "waiting", "2027-01-05", "2.400,00")]
    assert await expected(ana, "2026-12") == [("Aluguel", "waiting", "2026-12-05", "2.400,00")]
    # Confirmed only now, it happened now, and it is December's that does not wait any more.
    assert (await confirm(ana, rent)).status_code == 204
    entry = await casa.store.get_transaction(1)
    now = casa.db.clock().astimezone(casa.store.tz)
    assert (entry["date"], entry["time"]) == ("2027-01-02", f"{now:%H:%M}")
    assert (await month(ana, "2026-12"))["spending"] == "0,00"
    january = await month(ana, "2027-01")
    assert (january["spending"], january["still"]["spending"]["amount"]) == ("2.400,00", "2.400,00")
    assert await expected(ana, "2026-12") == [("Aluguel", "confirmed", "2026-12-05", "2.400,00")]
    assert ("Aluguel", "waiting", "2027-01-05", "2.400,00") in await expected(ana, "2027-01")
    assert [one for one in await expected(ana, "2027-01") if one[1] == "waiting" and one[2] < "2027"] == []


async def test_nheww_that_was_off_shows_it_when_it_is_back_once(casa, ana):
    await make(ana)
    await make(ana, POWER)
    casa.now = datetime(2027, 1, 7, 15, tzinfo=UTC)
    await casa.restart()
    await casa.tick()
    there = [("Aluguel", "waiting", "2026-12-05", "2.400,00"), ("Luz", "waiting", "2026-12-10", "210,00"), ("Aluguel", "waiting", "2027-01-05", "2.400,00")]
    assert await lines(ana) == there
    await casa.restart()
    await casa.tick()
    assert await lines(ana) == there


async def test_the_scheduler_wakes_when_the_day_begins_in_the_casa(casa, ana):
    await casa.tick()
    await make(ana)  # it was asleep for a month
    assert casa.scheduler._wake.is_set()
    await go_to(casa, "2026-12-04", hour=21)  # past midnight in UTC
    assert await lines(ana) == []
    wait = await casa.tick()
    while not await lines(ana):
        casa.pass_time(seconds=wait)
        wait = await casa.tick()
    assert casa.now == datetime(2026, 12, 5, 3, tzinfo=UTC)


async def test_a_day_the_month_does_not_have_is_its_last(casa, ana):
    await make(ana, day=31)
    days = [(await expected(ana, text))[0][2] for text in ("2027-01", "2027-02", "2027-03", "2027-04", "2028-02")]
    assert days == ["2027-01-31", "2027-02-28", "2027-03-31", "2027-04-30", "2028-02-29"]


async def test_one_paid_before_its_day_is_of_the_day_it_was_paid(casa, ana):
    rent = await make(ana)
    await go_to(casa, "2026-12-03")
    assert (await confirm(ana, rent)).status_code == 204
    # The conversa had no line of it yet: the lançamento gets one, and its day brings nothing.
    assert await lines(ana) == [("Imobiliária Sol", "recorded", "2026-12-03", "2.400,00")]
    await go_to(casa, "2026-12-05")
    assert len(await lines(ana)) == 1
    assert (await confirm(ana, rent, "2027-02")).status_code == 409  # too soon for that one
    assert (await confirm(ana, rent, "2027-01")).status_code == 204


async def test_an_income_is_of_whoever_received_the_last_one(casa, ana, bruno):
    salary = await make(ana, SALARY)
    await go_to(casa, "2026-12-05")
    await confirm(ana, salary, seen="5.200,00")
    await go_to(casa, "2027-01-05")
    await confirm(bruno, salary, "2027-01", seen="5.200,00")
    assert [one["entry"]["person"] for one in await items(ana)] == ["Ana", "Ana"]
    assert (await month(ana, "2027-01"))["income"] == "5.200,00"


async def test_nothing_is_recorded_with_an_amount_that_is_not_the_one_they_saw(casa, ana, bruno):
    rent = await make(ana)
    await go_to(casa, "2026-12-05")
    await change(bruno, rent, amount="2.600,00")
    answer = await confirm(ana, rent, seen="2.400,00")
    assert (answer.status_code, answer.json()["error"]) == (409, "O valor mudou enquanto você olhava. Confira de novo.")
    assert await ledger(casa) == []


# --- excluded, and brought back ------------------------------------------------------------------------


async def test_the_previsto_of_an_excluded_lancamento_waits_again_until_it_is_restored(casa, ana, bruno):
    rent = await make(ana)
    await go_to(casa, "2026-12-05")
    await confirm(ana, rent)
    number = (await items(ana))[0]["entry"]["number"]
    await excluded(casa.store, number)
    await casa.tick()
    assert await lines(ana) == [("Imobiliária Sol", "excluded", "2026-12-05", "2.400,00")]
    assert await expected(ana, "2026-12") == [("Aluguel", "waiting", "2026-12-05", "2.400,00")]
    assert (await ana.post(f"/api/entries/{number}/restore")).status_code == 200
    assert (await expected(ana, "2026-12"))[0][1] == "confirmed"

    # Excluded for good, and confirmed anew: the one that counts is the new one.
    await excluded(casa.store, number)
    assert (await confirm(bruno, rent)).status_code == 204
    assert [line[1] for line in await lines(ana)] == ["excluded", "recorded"]
    await go_to(casa, "2027-01-20")
    assert await ledger(casa) == [("Imobiliária Sol", "2400.00", "2026-12-05")]
    assert (await expected(ana, "2026-12"))[0][1] == "confirmed"


async def test_one_that_was_erased_for_good_leaves_the_fixo_whole(casa, ana):
    rent = await make(ana)
    await go_to(casa, "2026-12-05")
    await confirm(ana, rent)
    await excluded(casa.store, (await items(ana))[0]["entry"]["number"])
    await go_to(casa, "2027-01-20")
    assert await ledger(casa) == [] and casa.db.value("SELECT count(*) FROM transactions") == 0
    assert (await listed(ana))[0]["counterparty"] == "Imobiliária Sol"
    assert [one[:3] for one in await expected(ana, "2027-01")] == [("Aluguel", "waiting", "2026-12-05"), ("Aluguel", "waiting", "2027-01-05")]


# --- the fixo -------------------------------------------------------------------------------------------


async def test_the_list_has_the_ones_that_go_on(casa, ana, bruno):
    await make(ana, POWER)
    await make(bruno)
    assert [(one["name"], one["day"], one["amount"], one["varies"], one["first"], one["last"]) for one in await listed(ana)] == [
        ("Aluguel", 5, "2.400,00", False, "2026-12", None), ("Luz", 10, "210,00", True, "2026-12", None),
    ]  # fmt: skip


@pytest.mark.parametrize(("given", "field", "error"), [
    ({"name": " "}, "name", "Dê um nome para o fixo."),
    ({"name": "aluguel"}, "name", "Já existe o fixo Aluguel."),
    ({"name": "Outro", "counterparty": ""}, "counterparty", "Escreva quem recebe ou quem paga."),
    ({"name": "Outro", "amount": "dois mil"}, "amount", "Escreva o valor assim: 1.234,56."),
    ({"name": "Outro", "category": ""}, "categories", "Escolha uma categoria."),
    ({"name": "Outro", "category": "Iates"}, "categories", "Esta categoria não está mais na lista. Escolha outra."),
])  # fmt: skip
async def test_what_a_fixo_needs(casa, ana, given, field, error):
    await make(ana)
    answer = await ana.post("/api/fixos", json=filed(RENT | given))
    assert (answer.status_code, answer.json()) == (422, {"field": field, "error": error})
    assert len(await listed(ana)) == 1


@pytest.mark.parametrize("given", [{"day": 0}, {"day": 32}, {"month": "2026-13"}, {"kind": "transfer"}])
async def test_what_no_fixo_can_be(ana, given):
    assert (await ana.post("/api/fixos", json=filed(RENT | given))).status_code == 422


async def test_a_change_counts_from_its_month_on(casa, ana):
    rent = await make(ana)
    await go_to(casa, "2026-12-05")
    await confirm(ana, rent)
    answer = await change(ana, rent, month="2027-02", amount="2.600,00", day=8)
    assert answer.status_code == 200 and answer.json()["fixos"][0]["changes"] == "2027-02"
    assert await expected(ana, "2026-12") == [("Aluguel", "confirmed", "2026-12-05", "2.400,00")]
    assert await expected(ana, "2027-01") == [("Aluguel", "waiting", "2027-01-05", "2.400,00")]
    assert await expected(ana, "2027-02") == [("Aluguel", "waiting", "2027-02-08", "2.600,00")]
    # A change from an earlier month on is of the later ones too.
    await change(ana, rent, month="2027-01", amount="2.500,00")
    assert (await expected(ana, "2027-02"))[0][2:] == ("2027-02-05", "2.500,00")
    assert (await change(ana, rent, month="2026-11")).status_code == 409


async def test_a_change_reaches_the_one_that_waits_and_not_what_is_late_from_before(casa, ana):
    rent = await make(ana)
    await go_to(casa, "2027-01-06")
    await change(ana, rent, month="2027-01", amount="2.600,00", day=20)
    assert await lines(ana) == [("Aluguel", "waiting", "2026-12-05", "2.400,00"), ("Aluguel", "waiting", "2027-01-20", "2.600,00")]
    await go_to(casa, "2027-01-20")
    assert len(await lines(ana)) == 2  # it is there already


async def test_ending_one_counts_from_its_month_on_and_touches_no_lancamento(casa, ana, bruno):
    rent = await make(ana)
    await go_to(casa, "2026-12-05")
    await confirm(ana, rent)
    assert (await end(bruno, rent, "2027-02")).json()["fixos"][0]["last"] == "2027-01"
    assert len(await expected(ana, "2027-01")) == 1 and await expected(ana, "2027-02") == []
    await go_to(casa, "2027-01-06")
    # Then from this month on, with its previsto in the conversa.
    assert (await end(bruno, rent, "2027-01")).json()["fixos"] == []
    assert (await items(ana))[-1]["text"] == "Bruno encerrou o fixo Aluguel. Não conto mais com ele."
    assert (await confirm(ana, rent, "2027-01")).status_code == 409
    assert await ledger(casa) == [("Imobiliária Sol", "2400.00", "2026-12-05")]
    assert (await end(ana, rent, "2027-01")).status_code == 404
    # The name is free again.
    await make(ana, month="2027-02")


async def test_what_is_late_goes_on_waiting_after_the_fixo_ended(casa, ana):
    rent = await make(ana)
    await go_to(casa, "2027-01-02")
    await end(ana, rent, "2027-01")
    assert await expected(ana, "2027-01") == [("Aluguel", "waiting", "2026-12-05", "2.400,00")]
    assert (await confirm(ana, rent)).status_code == 204


async def test_whoever_makes_a_fixo_of_what_was_paid_this_month_already_is_not_asked_for_it(casa, ana):
    await casa.store.insert_transaction(
        kind="expense", amount=2400, currency="BRL", occurred_at=casa.now, description="Aluguel de dezembro",
        counterparty="Imobiliária Sol", method="pix", user_id=1, category_ids=[(await casa.store.resolve_category("Casa"))[0]], created_by=1,
    )  # fmt: skip
    await make(ana)
    await go_to(casa, "2026-12-05")
    assert await lines(ana) == []
    assert (await expected(ana, "2026-12"))[0][1] == "confirmed"


async def paid_on_the_first(casa, *categories: str) -> None:
    await casa.store.insert_transaction(
        kind="expense", amount=2400, currency="BRL", occurred_at=casa.now, description="Dezembro",
        counterparty="Imobiliária Sol", method="pix", user_id=1, category_ids=[(await casa.store.resolve_category(one))[0] for one in categories], created_by=1,
    )  # fmt: skip


@pytest.mark.parametrize(
    ("payments", "of", "state"),
    [
        ([["Casa"]], ["Casa", "Mercado"], "confirmed"),  # one of the two has a categoria more
        ([["Casa", "Mercado"]], ["Casa"], "confirmed"),
        ([["Casa", "Mercado"], ["Casa"]], ["Casa"], "confirmed"),  # and the one that has the same comes first
        ([["Casa"], ["Mercado"]], ["Casa", "Mercado"], "waiting"),  # it may be either
        ([["Lazer"]], ["Casa", "Mercado"], "waiting"),
    ],
)
async def test_what_was_paid_already_may_have_a_categoria_more_or_less(casa, ana, payments, of, state):
    for each in payments:
        await paid_on_the_first(casa, *each)
    answer = await ana.post("/api/fixos", json=filed(RENT) | {"categories": of})
    assert answer.status_code == 200
    assert (await expected(ana, "2026-12"))[0][1] == state


async def test_a_categoria_that_is_merged_takes_its_fixos_along(casa, ana):
    await make(ana)
    ids = {one["name"]: one for one in (await ana.get("/api/categories")).json()["categories"]}
    assert (ids["Casa"]["entries"], ids["Casa"]["others"], ids["Casa"]["fixos"]) == (0, 0, 1)
    casa_, contas = ids["Casa"]["id"], ids["Contas"]["id"]
    assert (await ana.delete(f"/api/categories/{casa_}")).status_code == 409
    assert (await ana.post(f"/api/categories/{casa_}/merge", json={"into": contas, "seen": 0})).status_code == 409
    assert (await ana.post(f"/api/categories/{casa_}/merge", json={"into": contas, "seen": 1})).status_code == 200
    assert (await listed(ana))[0]["category"] == "Contas"


# --- notifications -------------------------------------------------------------------------------------


async def test_an_expense_is_told_at_ten_the_day_before_and_once(casa, ana):
    _, phone = await casa.notified_phone("Bruno")
    await make(ana)
    await make(ana, SALARY)
    await go_to(casa, "2026-12-04", hour=9)
    assert phone.told == []
    casa.pass_time(seconds=await casa.tick())
    assert casa.now == datetime(2026, 12, 4, 13, tzinfo=UTC)
    await casa.tick()
    assert phone.told == [("nheww", "Aluguel vence amanhã: R$ 2.400,00.")]  # and nothing of the salary
    await casa.restart()
    for day in ("2026-12-04", "2026-12-05", "2026-12-06"):
        await go_to(casa, day)
    assert len(phone.told) == 1


async def test_nobody_is_told_of_one_that_is_settled_already(casa, ana):
    _, phone = await casa.notified_phone("Bruno")
    rent, power = await make(ana), await make(ana, POWER, day=5)
    await go_to(casa, "2026-12-03")
    await confirm(ana, rent)
    await dismiss(ana, power)
    await casa.notify()
    phone.got.clear()  # the lançamento
    await go_to(casa, "2026-12-04")
    assert phone.told == []


async def test_several_on_one_day_are_one_notification(casa, ana):
    _, phone = await casa.notified_phone("Bruno")
    await make(ana)
    await make(ana, POWER, day=5)
    await go_to(casa, "2026-12-04")
    assert phone.told == [("nheww", "Vencem amanhã: Aluguel, R$ 2.400,00; Luz, cerca de R$ 210,00.")]


async def test_nheww_that_was_off_the_day_before_tells_it_on_the_day_and_not_after(casa, ana):
    _, phone = await casa.notified_phone("Bruno")
    await make(ana)
    await make(ana, POWER)
    await go_to(casa, "2026-12-05")
    assert phone.told == [("nheww", "Aluguel vence hoje: R$ 2.400,00.")]
    assert phone.got[-1]["place"] == (await items(ana))[0]["id"]
    await go_to(casa, "2026-12-11")
    assert len(phone.told) == 1


async def test_what_a_fixo_came_to_stays_of_its_kind(casa, ana):
    await confirm(ana, await make(ana))
    detail = (await ana.get("/api/entries/1")).json()
    assert detail["kind_stays"]
    refused = await ana.patch("/api/entries/1", json={"revision": detail["entry"]["revision"], "kind": "transfer"})
    assert (refused.status_code, refused.json()["error"]) == (409, "Não dá para mudar o tipo deste lançamento.")
    # Nor does nheww change it.
    casa.llm.queue(use(("update_transaction", {"transaction_id": 1, "kind": "transfer"})), say("-"))
    await write(ana, "@nheww o aluguel foi transferência", "k")
    await casa.engine.idle()
    assert (await ana.get("/api/entries/1")).json()["entry"]["kind"] == "expense"


async def test_whoever_confirms_is_told_of_to_the_other_as_with_any_lancamento(casa, ana):
    rent = await make(ana)
    await go_to(casa, "2026-12-05")
    _, phone = await casa.notified_phone("Bruno")
    await confirm(ana, rent)
    await casa.notify()
    assert phone.told == [("Ana", "Registrou Imobiliária Sol, R$ 2.400,00")]
    assert phone.got[-1]["place"] == (await items(ana))[0]["id"]


# --- asked of nheww in the conversa ----------------------------------------------------------------------

OFFER = {
    "name": "Aluguel", "kind": "expense", "amount": 2400, "counterparty": "Imobiliária Sol",
    "category": "Casa", "day": 5,
}  # fmt: skip


async def told(casa, phone, text: str, *turns) -> None:
    """A message, and what the model does with it."""
    casa.llm.queue(*turns)
    casa.sent = getattr(casa, "sent", 0) + 1
    assert (await write(phone, text, f"{casa.sent:04d}")).status_code == 201
    await casa.engine.idle()
    assert not casa.llm.script


async def take(phone, accepted: bool = True):
    [place] = [one["id"] for one in await items(phone) if one["fixo"]]
    return await phone.post("/api/fixos/offer", json={"place": place, "accepted": accepted})


async def texts(phone) -> list[str]:
    return [one["text"] for one in await items(phone) if one["text"]]


async def test_nheww_offers_a_fixo_and_a_person_creates_it(casa, ana, bruno):
    await told(casa, ana, "pago 2.400 de aluguel todo dia 5", use(("save_fixo", OFFER)), say("Confirme abaixo, Ana."))
    offer = (await items(ana))[-1]
    assert (offer["fixo"], offer["text"]) == (
        "create", "Criar o fixo Aluguel? R$ 2.400,00 todo dia 5 para Imobiliária Sol, em Casa, a partir de dezembro de 2026.",
    )  # fmt: skip
    assert await listed(ana) == [] and await ledger(casa) == []
    assert (await take(bruno)).status_code == 204
    said = (await items(ana))[-1]
    assert (said["fixo"], said["text"]) == (
        None, "Bruno criou o fixo Aluguel: R$ 2.400,00 todo dia 5 para Imobiliária Sol, em Casa, a partir de dezembro de 2026.",
    )  # fmt: skip
    assert [one["name"] for one in await listed(ana)] == ["Aluguel"]
    again = await ana.post("/api/fixos/offer", json={"place": offer["id"], "accepted": True})
    assert (again.status_code, again.json()["error"]) == (409, "Isso já está resolvido. Veja na conversa como ficou.")
    assert len(await listed(ana)) == 1


async def test_one_that_nobody_wants_leaves_nothing(casa, ana):
    await told(casa, ana, "todo mês pago 2.400 de aluguel", use(("save_fixo", OFFER)), say("Se quiser, é só confirmar."))
    assert (await take(ana, False)).status_code == 204
    assert (await texts(ana))[-1] == "O fixo Aluguel não foi criado." and await listed(ana) == []


@pytest.mark.parametrize("missing", ["amount", "category", "day", "name", "kind"])
async def test_what_a_fixo_lacks_is_asked(casa, ana, missing):
    lacking = {name: value for name, value in OFFER.items() if name != missing}
    await told(casa, ana, "aluguel todo mês", use(("save_fixo", lacking)), use(("ask_question", {"question": "Quanto é o aluguel, Ana?"})))
    refused = casa.llm.tool_results()[-1]
    assert not refused["ok"] and missing in refused["error"]
    assert (await texts(ana))[-1] == "Quanto é o aluguel, Ana?" and await listed(ana) == []


async def test_after_its_day_a_new_one_begins_in_the_next_month(casa, ana):
    casa.pass_time(days=9)
    await told(casa, ana, "pago 2.400 de aluguel todo dia 5", use(("save_fixo", OFFER)), say("-"))
    assert (await items(ana))[-1]["text"].endswith("a partir de janeiro de 2027.")
    # Pressed only months later, it does not begin in the past.
    casa.pass_time(days=80)
    await take(ana)
    assert (await listed(ana))[0]["first"] == "2027-02"


async def offered_change(casa, rent: int) -> None:
    """A button of before nheww changed one by itself (#98), which nobody has pressed yet."""
    [fixo] = previstos.fixos(casa.db)
    said = previstos.offer_said("change", fixo.kind, replace(fixo.terms[0], cents=260000), "2027-03")
    await casa.store.offer_fixo("change", "2027-03", said, fixo=rent, terms={"cents": 260000}, user_id=1)


async def test_nheww_offers_to_end_one_and_an_old_button_still_changes_one(casa, ana):
    rent = await make(ana)
    await offered_change(casa, rent)
    assert (await items(ana))[-1]["text"] == "Mudar o fixo Aluguel? Fica assim: R$ 2.600,00 todo dia 5 para Imobiliária Sol, em Casa, a partir de março de 2027."
    # Somebody changes it meanwhile: the button says what it would be now.
    await change(ana, rent, day=8)
    assert "R$ 2.600,00 todo dia 8" in (await items(ana))[-1]["text"]
    await take(ana)
    assert await expected(ana, "2027-02") == [("Aluguel", "waiting", "2027-02-08", "2.400,00")]
    assert await expected(ana, "2027-03") == [("Aluguel", "waiting", "2027-03-08", "2.600,00")]

    await told(casa, ana, "o aluguel acaba em abril", use(("offer_removal", {"what": "fixo", "name": f"F{rent}", "from_month": "2027-05"})), say("-"))
    assert (await items(ana))[-1]["text"] == "Encerrar o fixo Aluguel? Não conto mais com ele a partir de maio de 2027."
    assert (await listed(ana))[0]["last"] is None
    await take(ana)
    assert (await listed(ana))[0]["last"] == "2027-04"


async def test_an_offer_for_one_that_ended_goes_with_it(casa, ana):
    rent = await make(ana)
    await offered_change(casa, rent)
    await end(ana, rent, "2026-12")
    assert (await items(ana))[-1]["fixo"] is None


def test_only_the_modules_of_the_fixos_write_them():
    source = Path(__file__).parents[1] / "src" / "nheww"
    writes = {file.stem for file in source.rglob("*.py") if re.search(r"(INTO fixos|INTO fixo_terms|UPDATE fixos)\b", file.read_text())}
    assert writes == {"fixos", "ending"}


async def test_none_this_month_said_in_the_conversa(casa, ana):
    rent = await make(ana)
    await go_to(casa, "2026-12-05")
    await told(casa, ana, "não teve aluguel este mês", use(("dismiss_previsto", {"previsto": f"F{rent} 2026-12"})), say("Certo, Ana."))
    assert (await expected(ana, "2026-12"))[0][1] == "dismissed"
    assert (await texts(ana))[-1] == "✅ Aluguel, previsto para 05/12: não teve em dezembro."


# --- told in the conversa, and matched ---------------------------------------------------------------------

PAID = {
    "kind": "expense", "amount": 2400, "counterparty": "Imobiliária Sol", "category": "Casa", "description": "Aluguel",
    "method": "pix",
}  # fmt: skip


async def test_a_payment_told_before_the_tap_is_the_previsto(casa, ana, bruno):
    rent = await make(ana)
    await go_to(casa, "2026-12-05")
    await told(casa, ana, "paguei o aluguel, 2.400 no pix", use(("record_transaction", PAID)), say("-"))
    # Its line is the one that waited, and nheww says that it was that one.
    assert await lines(ana) == [("Imobiliária Sol", "recorded", "2026-12-05", "2.400,00")]
    assert (await items(ana))[-1]["text"] == "✅ Era o previsto do dia 05/12: Aluguel."
    assert (await confirm(bruno, rent)).json()["error"] == "Ana já confirmou: Aluguel, 05/12."
    assert await ledger(casa) == [("Imobiliária Sol", "2400.00", "2026-12-05")]


async def test_one_told_before_its_day_has_a_line_of_its_own(casa, ana):
    await make(ana)
    await go_to(casa, "2026-12-02")
    await told(casa, ana, "paguei o aluguel", use(("record_transaction", PAID)), say("-"))
    assert await lines(ana) == [("Imobiliária Sol", "recorded", "2026-12-02", "2.400,00")]
    await go_to(casa, "2026-12-05")
    assert len(await lines(ana)) == 1


async def test_one_that_varies_is_matched_with_the_amount_it_came_to(casa, ana):
    await make(ana, POWER)
    await go_to(casa, "2026-12-10")
    bill = PAID | {"amount": 198.75, "counterparty": "Energia do Vale", "category": "Contas", "description": "Conta de luz"}
    await told(casa, ana, "luz 198,75 no pix", use(("record_transaction", bill)), say("-"))
    assert await expected(ana, "2026-12") == [("Luz", "confirmed", "2026-12-10", "198,75")]


@pytest.mark.parametrize(("day", "paid"), [
    ("2026-12-05", {"amount": 2450}),  # another amount
    ("2026-12-28", {}),  # another day
    ("2027-01-05", {}),  # two that fit: December is late
    ("2026-12-05", {"counterparty": "Dona Marta"}),  # the same but for whom it was paid to
])  # fmt: skip
async def test_when_it_is_not_certain_nheww_asks(casa, ana, day, paid):
    rent = await make(ana)
    await go_to(casa, day)
    question = {"question": "É o aluguel previsto, Ana?", "options": ["Sim, é ele", "Não, é outro"], "entry": PAID | paid}
    await told(casa, ana, "paguei o aluguel", use(("record_transaction", PAID | paid)), use(("ask_question", question)))
    refused = casa.llm.tool_results()[-1]
    assert refused["status"] == "possible_previsto" and refused["candidates"][0]["previsto"] == f"F{rent} 2026-12"
    # Saying that it is without having asked does not do.
    assert await ledger(casa) == []
    [asked] = [one["question"]["id"] for one in await items(ana) if one["question"]]
    casa.llm.queue(use(("record_transaction", PAID | paid | {"pending": "P1", "previsto": f"F{rent} 2026-12"})), say("-"))
    assert (await ana.post("/api/conversa/answer", json={"question": asked, "option": 0})).status_code == 200
    await casa.engine.idle()
    assert len(await ledger(casa)) == 1
    assert (await expected(ana, "2026-12"))[0][1] == "confirmed"


async def test_it_is_asked_about_also_with_a_categoria_more_and_the_shop_by_another_name(casa, ana):
    await make(ana)
    await go_to(casa, "2026-12-05")
    other = PAID | {"counterparty": "Sol Imóveis", "description": "Mensalidade", "category": "Casa", "more_categories": ["Mercado"]}
    question = {"question": "É o aluguel previsto, Ana?", "entry": other}
    await told(casa, ana, "2.400 pra Sol Imóveis, de casa e mercado", use(("record_transaction", other)), use(("ask_question", question)))
    assert casa.llm.tool_results()[-1]["status"] == "possible_previsto" and await ledger(casa) == []


async def test_it_is_not_the_previsto_because_the_model_says_so(casa, ana):
    rent = await make(ana)
    await go_to(casa, "2026-12-05")
    sure = PAID | {"amount": 2450, "previsto": f"F{rent} 2026-12"}
    await told(casa, ana, "paguei 2.450 pra imobiliária", use(("record_transaction", sure)), use(("ask_question", {"question": "É o aluguel?", "entry": PAID | {"amount": 2450}})))
    assert casa.llm.tool_results()[-1]["status"] == "possible_previsto" and await ledger(casa) == []


async def test_another_payment_leaves_the_previsto_waiting(casa, ana):
    await make(ana)
    await go_to(casa, "2026-12-05")
    await told(casa, ana, "paguei 80 de taxa pra imobiliária, não é o aluguel", use(("record_transaction", PAID | {"amount": 80, "description": "Taxa", "previsto": "0"})), say("-"))
    assert await ledger(casa) == [("Imobiliária Sol", "80.00", "2026-12-05")]
    assert (await expected(ana, "2026-12"))[0][1] == "waiting"
    # And what has nothing to do with it is not compared with it.
    await told(casa, ana, "mercado 200", use(("record_transaction", PAID | {"amount": 200, "counterparty": "Bom Cesto", "category": "Mercado", "description": "Mercado"})), say("-"))
    assert len(await ledger(casa)) == 2


async def test_a_message_that_arrives_after_the_tap_is_not_recorded_again(casa, ana, bruno):
    rent = await make(ana)
    await go_to(casa, "2026-12-20")
    await confirm(bruno, rent)  # that is when it happened, as far as nheww knows
    for day in ("2026-12-20", "2026-12-16", "2026-12-05"):
        await told(casa, ana, "paguei o aluguel, 2.400", use(("record_transaction", PAID | {"date": day})), say("Já estava registrado, Ana."))
        refused = casa.llm.tool_results()[-1]
        assert refused["status"] == "possible_duplicate" and refused["candidates"][0]["date"] == "2026-12-20", day
    assert len(await ledger(casa)) == 1


async def test_told_late_with_its_day_it_is_of_that_day(casa, ana):
    await make(ana)
    await go_to(casa, "2026-12-10")
    await told(casa, ana, "paguei o aluguel dia 7", use(("record_transaction", PAID | {"date": "2026-12-07"})), say("-"))
    assert await ledger(casa) == [("Imobiliária Sol", "2400.00", "2026-12-07")]
    assert await expected(ana, "2026-12") == [("Aluguel", "confirmed", "2026-12-05", "2.400,00")]


async def test_the_tap_during_the_run_counts_and_the_message_does_not(casa, ana, bruno):
    rent = await make(ana)
    await go_to(casa, "2026-12-05")

    async def respond(messages):
        if len(casa.llm.requests) == 1:
            assert (await confirm(bruno, rent)).status_code == 204
            return use(("record_transaction", PAID))
        return say("Já estava registrado, Ana.")

    casa.llm.respond = respond
    await told(casa, ana, "paguei o aluguel, 2.400")
    assert len(await ledger(casa)) == 1


async def test_what_the_model_is_told_of_fixos(casa, ana):
    rent = await make(ana)
    await make(ana, SALARY, day=30)
    await go_to(casa, "2026-12-08")
    await told(casa, ana, "oi, nheww", say("Boa tarde, Ana."))
    shown = casa.llm.last_context
    line = next(one for one in shown.splitlines() if one.startswith(f"- F{rent} "))
    assert '"Aluguel"' in line and "2400.00" in line and "2026-12 on 2026-12-05 (late)" in line
    assert "2026-12-30" not in shown  # more than two weeks away


async def test_the_words_of_a_deleted_message_go_from_what_it_asked_for(casa, ana):
    await told(casa, ana, "pago 2.400 de aluguel todo dia 5", use(("save_fixo", OFFER)), say("-"))
    [mine] = [one["id"] for one in await items(ana) if one["author"]]
    assert (await ana.post("/api/conversa/delete", json={"place": mine})).status_code == 200
    assert (await items(ana))[-1]["fixo"] is None
    assert rows_with(casa.db, "Imobiliária") == []


async def test_what_was_confirmed_from_a_message_stays_when_it_is_deleted(casa, ana):
    await make(ana)
    await go_to(casa, "2026-12-05")
    await told(casa, ana, "paguei o aluguel", use(("record_transaction", PAID)), say("-"))
    [mine] = [one["id"] for one in await items(ana) if one["author"]]
    assert (await ana.get(f"/api/conversa/came?place={mine}")).json() == {"entries": 1, "pending": 0, "savings": 0}
    await ana.post("/api/conversa/delete", json={"place": mine})
    assert (await expected(ana, "2026-12"))[0][1] == "confirmed" and len(await listed(ana)) == 1


async def test_a_receipt_and_a_statement_are_matched_too(casa, ana):
    """What nheww reads is compared as what people say is; and a line it is not sure of is asked about."""
    await make(ana)
    await make(ana, POWER)
    await go_to(casa, "2026-12-12")
    casa.engine.files = files = FakeFiles()
    files["fatura"] = pdf([["05/12 IMOBILIARIA SOL 2.400,00", "10/12 ENERGIA DO VALE 900,00"] + [f"{n % 9 + 1:02d}/12 LOJA {n} {n},00" for n in range(1, 60)]])

    async def respond(messages):
        if len(messages) > 2 or "# Lines to handle now" not in messages[1]["content"]:
            refused = [one for one in casa.llm.tool_results() if one.get("status") == "possible_previsto"]
            if refused and sum(one["role"] == "assistant" for one in messages) == 1:
                assert "set_lines_aside" in refused[0]["hint"]
                return use(("set_lines_aside", {"lines": "2", "reason": "needs_person", "note": "pode ser a luz prevista para 10/12"}))
            return say("✅ Registrei o extrato, Ana.")
        paid = {"receipt": 1, "method": "pix"}
        return use(
            ("record_transaction", PAID | paid | {"date": "2026-12-05", "lines": "1"}),
            ("record_transaction", PAID | paid | {"date": "2026-12-10", "lines": "2", "amount": 900, "counterparty": "Energia do Vale", "description": "Energia", "category": "Contas"}),
            ("set_lines_aside", {"lines": "3-61", "reason": "not_an_entry"}),
        )

    casa.llm.respond = respond
    await casa.engine.receive(Inbound(1, key="pdf", text="@nheww registra", attachments=(Attachment("document", "fatura", format="pdf"),)))
    await casa.engine.idle()
    assert await ledger(casa) == [("Imobiliária Sol", "2400.00", "2026-12-05")]
    assert [one[:2] for one in await expected(ana, "2026-12")] == [("Aluguel", "confirmed"), ("Luz", "waiting")]
    said = "\n".join(await texts(ana))
    assert "Era o previsto do dia 05/12: Aluguel." in said and "pode ser a luz prevista" in said


async def test_what_was_asked_about_is_erased_with_the_lancamento(casa, ana):
    rent = await make(ana)
    await go_to(casa, "2026-12-05")
    zebra = PAID | {"amount": 2451.37, "notes": "Com a multa"}
    await told(casa, ana, "paguei o aluguel", use(("record_transaction", zebra)), use(("ask_question", {"question": "É o aluguel?", "options": ["Sim", "Não"]})))
    casa.llm.queue(use(("record_transaction", zebra | {"previsto": f"F{rent} 2026-12"})), say("-"))
    [asked] = [one["question"]["id"] for one in await items(ana) if one["question"]]
    await ana.post("/api/conversa/answer", json={"question": asked, "option": 0})
    await casa.engine.idle()
    assert rows_with(casa.db, "2451.37", "multa") != []
    await excluded(casa.store, casa.db.value("SELECT max(id) FROM transactions"))
    await go_to(casa, "2027-01-20")
    assert rows_with(casa.db, "2451.37", "245137", "multa") == []


# --- after many years -----------------------------------------------------------------------------


async def test_ten_years_of_fixos_are_worked_out_at_once(casa, ana):
    """Twenty fixos since 2017, each confirmed every month but two of them once: only what still waits is
    worked out, however much was settled before it."""
    for number in range(20):
        await make(ana, POWER, name=f"Conta {number}", day=1 + number)
    casa.db.run("UPDATE fixos SET first = '2017-01'")
    with casa.db.transaction():
        casa.db.run("PRAGMA defer_foreign_keys = ON")
        for table in ("fixo_terms", "fixo_categories"):
            casa.db.run(f"UPDATE {table} SET month = '2017-01'")
    casa.db.run(
        "WITH RECURSIVE n(i) AS (SELECT 0 UNION ALL SELECT i + 1 FROM n WHERE i < 118)"
        " INSERT INTO previstos (fixo_id, month, dismissed, settled_by)"
        " SELECT f.id, strftime('%Y-%m', '2017-01-01', '+' || i || ' months'), 1, 1 FROM fixos f, n"
        " WHERE NOT (f.id IN (3, 8) AND i = 30)"
    )
    # The last one that was paid is the estimate of the next, also when it was long ago.
    [paid] = [casa.db.value(
        "INSERT INTO transactions (kind, amount_cents, occurred_on, recorded_at, description, counterparty_id, search)"
        " VALUES ('expense', 19990, '2018-02-10', now(), 'Luz', 1, 'luz') RETURNING id"
    )]  # fmt: skip
    casa.db.run("UPDATE previstos SET dismissed = 0, transaction_id = ?1 WHERE fixo_id = 1 AND month = '2018-02'", paid)
    seen = await expected(ana, "2026-12")
    assert seen[:2] == [("Conta 2", "waiting", "2019-07-03", "210,00"), ("Conta 7", "waiting", "2019-07-08", "210,00")]
    assert seen[2] == ("Conta 0", "waiting", "2026-12-01", "199,90") and len(seen) == 22
    assert (await expected(ana, "2018-01"))[0][3] == "210,00"
    begun = time.process_time()
    for _ in range(10):
        await month(ana, "2026-12")
    assert time.process_time() - begun < 0.6  # some 200 ms on a computer at rest
