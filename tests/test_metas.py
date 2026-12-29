"""Metas (#29): what the casa saves for, money put into one and taken out of it, and what that does to what
is left of a month. Over HTTP, as two phones would, with a scripted model."""

from __future__ import annotations

import asyncio
import itertools

import pytest

from tests.helpers import FakeLLM, rows_with, say, use
from tests.phones import PASSWORD, Casa, write
from tests.pictures import receipt
from tests.test_files import send
from tests.test_fixos import RENT, SALARY, go_to, make, month
from tests.test_painel import behind, entry

KEYS = itertools.count(1)
TRIP = {"name": "Viagem", "amount": "5.000,00", "until": "2027-07-31"}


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


async def listed(phone) -> list[dict]:
    answer = await phone.get("/api/metas")
    assert answer.status_code == 200, answer.text
    return answer.json()["metas"]


async def the(phone, name: str = "Viagem") -> dict:
    [found] = [one for one in await listed(phone) if one["name"] == name]
    return found


async def create(phone, **more) -> dict:
    given = TRIP | more
    answer = await phone.post("/api/metas", json=given)
    assert answer.status_code == 200, answer.text
    return await the(phone, given["name"])


async def change(phone, meta: dict, **fields):
    return await phone.patch(f"/api/metas/{meta['id']}", json={"revision": meta["revision"], **fields})


async def remove(phone, meta: dict, **seen):
    return await phone.post(f"/api/metas/{meta['id']}/remove", json={"revision": meta["revision"], "saved": meta["saved"], **seen})


async def move(phone, meta: dict, amount: str, what: str = "in", **more):
    given = {"key": f"form-{next(KEYS):05d}", "what": what, "amount": amount, "date": "2026-12-01", "time": "12:00"}
    return await phone.post(f"/api/metas/{meta['id']}/savings", json=given | more)


async def moved(phone, meta: dict, amount: str, what: str = "in", **more) -> dict:
    """-> what was put in or taken out, as its details have it."""
    answer = await move(phone, meta, amount, what, **more)
    assert answer.status_code == 201, answer.text
    return answer.json()


async def lines(phone) -> list[tuple]:
    """What the conversa shows of the metas, in order, and whatever else nheww says there."""
    items = (await phone.get("/api/conversa")).json()["items"]
    return [
        (one["name"], one["what"], one["amount"], one["person"], *(["excluded"] if one["excluded"] else []))
        if (one := item["saving"])
        else item["text"]
        for item in items
    ]


async def figures(phone, text: str = "2026-12") -> tuple:
    seen = await month(phone, text)
    return seen["income"], seen["spending"], seen["left"], seen["saved"]


# --- making one, and putting money in it ------------------------------------------------------------


async def test_a_meta_says_how_much_was_saved_and_how_much_is_missing(casa, ana, bruno):
    before = casa.db.ledger
    trip = await create(ana)
    assert casa.db.ledger > before  # which is how the other device knows
    assert (trip["amount"], trip["saved"], trip["missing"], trip["size"], trip["state"]) == ("5.000,00", "0,00", "5.000,00", 0, "going")
    await moved(ana, trip, "1.200,00")
    seen = await the(bruno)
    assert (seen["saved"], seen["missing"], seen["size"]) == ("1.200,00", "3.800,00", 240)
    # The Painel has them too, in the month that runs and in no other.
    assert [one["saved"] for one in (await month(bruno, "2026-12"))["metas"]] == ["1.200,00"]
    assert (await month(bruno, "2026-11"))["metas"] is None


async def test_what_a_meta_lacks_is_refused_in_words(casa, ana):
    for given, field, error in (
        ({"name": " "}, "name", "Dê um nome para a meta."),
        ({"amount": "0"}, "amount", "O valor precisa ser maior que zero."),
        ({"amount": "cinco"}, "amount", "Escreva o valor assim: 1.234,56."),
        ({"until": "2026-11-30"}, "date", "Esse dia já passou. Escolha outro ou deixe sem data."),
    ):
        answer = await ana.post("/api/metas", json=TRIP | given)
        assert (answer.status_code, answer.json()) == (422, {"field": field, "error": error})
    await create(ana)
    again = await ana.post("/api/metas", json=TRIP | {"name": "VIAGEM"})
    assert (again.status_code, again.json()) == (422, {"field": "name", "error": "Já existe uma meta com esse nome."})


async def test_money_put_in_and_taken_out_is_in_the_conversa_and_is_no_lancamento(casa, ana, bruno):
    trip = await create(ana, until=None)
    await moved(ana, trip, "300")
    await moved(bruno, trip, "120,50", "out")
    assert (await the(ana))["saved"] == "179,50"
    assert await lines(ana) == [("Viagem", "in", "300,00", "Ana"), ("Viagem", "out", "120,50", "Bruno")]
    assert await casa.store.find_transactions() == []
    assert (await casa.db.query_readonly("SELECT count(*) FROM ledger"))["rows"] == [[0]]


async def test_they_lower_and_raise_what_is_left_and_nothing_else(casa, ana):
    trip = await create(ana)
    await entry(casa, "1000", kind="income")
    await entry(casa, "400")
    await moved(ana, trip, "300")
    assert await figures(ana) == ("1.000,00", "400,00", "300,00", "300,00")
    await moved(ana, trip, "100", "out")
    assert await figures(ana) == ("1.000,00", "400,00", "400,00", "200,00")
    seen = await month(ana, "2026-12")
    assert (seen["entries"], [one["amount"] for one in seen["categories"]]) == (2, ["400,00"])
    # Each in the month it happened.
    await moved(ana, trip, "50", date="2026-11-30", time="")
    assert await figures(ana, "2026-11") == ("0,00", "0,00", "-50,00", "50,00")
    assert await figures(ana) == ("1.000,00", "400,00", "400,00", "200,00")
    assert await figures(ana, "2026") == ("1.000,00", "400,00", "350,00", "250,00")
    assert (await month(ana, "2026-10"))["saved"] is None


async def test_what_is_left_opens_into_what_was_saved_too(casa, ana):
    trip = await create(ana)
    await entry(casa, "1000", kind="income")
    await moved(ana, trip, "300")
    await moved(ana, trip, "100", "out")
    left = await behind(ana, "2026-12", "left")
    assert (left["amount"], [one["amount"] for one in left["entries"]]) == ("800,00", ["1.000,00"])
    assert [(one["what"], one["amount"]) for one in left["savings"]] == [("out", "100,00"), ("in", "300,00")]
    saved = await behind(ana, "2026-12", "saved")
    assert (saved["amount"], saved["count"], len(saved["savings"])) == ("200,00", 0, 2)
    assert (await behind(ana, "2026-12", "income"))["savings"] == []


async def test_what_this_month_has_at_its_end_is_less_what_was_saved(casa, ana):
    trip = await create(ana)
    await make(ana, SALARY)
    await make(ana, RENT)
    await moved(ana, trip, "300")
    seen = await month(ana, "2026-12")
    assert (seen["left"], seen["still"]["left"]["amount"]) == ("-300,00", "2.500,00")
    assert (await behind(ana, "2026-12", "still-left"))["amount"] == "2.500,00"
    # A month to come has only what is expected: nobody saved in it yet.
    assert await figures(ana, "2027-01") == ("5.200,00", "2.400,00", "2.800,00", None)


# --- never more out than there is ---------------------------------------------------------------------


async def test_nobody_takes_out_more_than_there_is(casa, ana, bruno):
    trip = await create(ana)
    put = await moved(ana, trip, "300")
    more = await move(bruno, trip, "300,01", "out")
    assert (more.status_code, more.json()) == (422, {"field": "amount", "error": "Esta meta só tem R$ 300,00."})
    assert (await move(bruno, await create(ana, name="Carro"), "1", "out")).json()["error"] == "Ainda não tem dinheiro nesta meta."
    await moved(bruno, trip, "200", "out")
    # Nor by making smaller what was put in, or excluding it.
    smaller = await ana.patch(f"/api/savings/{put['number']}", json={"revision": put["revision"], "amount": "199,99"})
    assert (smaller.status_code, smaller.json()["error"]) == (422, "Já saiu dinheiro desta meta: o valor precisa ser pelo menos R$ 200,00.")
    gone = await ana.post(f"/api/savings/{put['number']}/exclude", json={"revision": put["revision"]})
    assert (gone.status_code, gone.json()["error"]) == (
        409, "Vocês já tiraram uma parte deste dinheiro da meta. Exclua primeiro o que foi tirado.",
    )  # fmt: skip
    assert (await the(ana))["saved"] == "100,00"


async def test_of_two_who_take_out_the_same_money_one_is_refused(casa, ana, bruno):
    trip = await create(ana)
    await moved(ana, trip, "300")
    answers = await asyncio.gather(move(ana, trip, "200", "out"), move(bruno, trip, "250", "out"))
    assert sorted(one.status_code for one in answers) == [201, 422]
    assert (await the(ana))["saved"] in ("100,00", "50,00")


async def test_a_form_that_is_sent_twice_counts_once(casa, ana):
    trip = await create(ana)
    first = await move(ana, trip, "300", key="form-the-same")
    again = await move(ana, trip, "300", key="form-the-same")
    assert (first.status_code, again.status_code) == (201, 200)
    assert again.json()["number"] == first.json()["number"]
    assert (await the(ana))["saved"] == "300,00" and len(await lines(ana)) == 1


async def test_one_that_looks_told_already_is_asked_about(casa, ana, bruno):
    trip = await create(ana)
    first = await moved(ana, trip, "300")
    alike = await move(bruno, trip, "300", date="2026-11-30")
    assert alike.status_code == 409
    assert [one["number"] for one in alike.json()["alike"]] == [first["number"]]
    assert (await the(ana))["saved"] == "300,00"
    await moved(bruno, trip, "300", seen=[first["number"]])
    await moved(bruno, trip, "300", "out")  # the other way is another thing
    assert (await the(ana))["saved"] == "300,00"


# --- when it happened ---------------------------------------------------------------------------------


async def test_it_has_the_day_and_the_hour_it_happened(casa, ana):
    trip = await create(ana)
    put = await moved(ana, trip, "300", date="2026-11-28", time="09:30")
    assert (put["date"], put["time"]) == ("2026-11-28", "09:30")
    assert (await moved(ana, trip, "10", date="2026-11-28", time=""))["time"] is None
    ahead = await move(ana, trip, "20", date="2026-12-02")
    assert (ahead.status_code, ahead.json()) == (422, {"field": "date", "error": "Esse dia ainda não chegou."})
    later = await move(ana, trip, "20", time="12:01")
    assert (later.status_code, later.json()) == (422, {"field": "time", "error": "Essa hora ainda não chegou."})
    assert (await move(ana, trip, "20", date="")).json() == {"field": "date", "error": "Escolha o dia."}


# --- how much a month ---------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("today", "until", "before", "now", "plan"),
    [
        # 5.000 in 8 months, from December to July.
        ("2026-12-01", "2027-07-31", None, None, ("going", "625,00", "625,00", False)),
        # Part of what December asks for is there.
        ("2026-12-10", "2027-07-31", None, "200", ("going", "625,00", "425,00", False)),
        # All of it, and more: the seven others share the rest.
        ("2026-12-10", "2027-07-31", None, "800", ("going", "600,00", None, True)),
        # What was saved in the months before lowers it.
        ("2026-12-10", "2027-07-31", "1000", None, ("going", "500,00", "500,00", False)),
        # Nothing can be saved in July for the first of July.
        ("2027-05-10", "2027-07-01", None, None, ("going", "2.500,00", "2.500,00", False)),
        # In the last month, all that is missing, up to the day itself.
        ("2027-07-31", "2027-07-31", "1000", "500", ("going", "3.500,00", "3.500,00", False)),
        ("2027-08-01", "2027-07-31", "1000", None, ("late", None, None, False)),
        # Divided to the cent above, so that the last month is not short.
        ("2027-05-10", "2027-07-31", None, None, ("going", "1.666,67", "1.666,67", False)),
        ("2026-12-10", None, None, "200", ("going", None, None, False)),
        ("2026-12-10", "2027-07-31", None, "5000", ("reached", None, None, False)),
        ("2027-08-01", "2027-07-31", None, "5000", ("reached", None, None, False)),
    ],
)
async def test_one_with_a_date_says_how_much_a_month_it_needs(casa, ana, today, until, before, now, plan):
    trip = await create(ana, until=until)
    if before:
        await moved(ana, trip, before, date="2026-11-10")
    await go_to(casa, today)
    ana = await casa.logged_in("Ana")
    if now:
        await moved(ana, trip, now, date=today)
    seen = await the(ana)
    assert (seen["state"], seen["per_month"], seen["this_month"], seen["from_next"]) == plan


# --- reaching it --------------------------------------------------------------------------------------

REACHED = "✅ Vocês alcançaram a meta Viagem, de R$ 5.000,00."


async def test_reaching_the_amount_is_announced_once(casa, ana, bruno):
    trip = await create(ana)
    await moved(ana, trip, "4.999,99")
    assert REACHED not in await lines(ana)
    await moved(bruno, trip, "0,01")
    assert (await lines(ana))[-1] == REACHED
    assert ((await the(ana))["state"], (await the(ana))["size"]) == ("reached", 1000)
    # Neither by saving more, nor by going below and back.
    await moved(ana, trip, "10")
    await moved(ana, trip, "1.000", "out")
    await moved(ana, trip, "1.001")
    assert (await lines(ana)).count(REACHED) == 1


async def test_a_higher_amount_is_another_meta(casa, ana):
    trip = await create(ana)
    await moved(ana, trip, "5.000")
    assert (await change(ana, await the(ana), amount="6.000")).status_code == 200
    await moved(ana, trip, "1.000")
    assert [one for one in await lines(ana) if isinstance(one, str)] == [REACHED, REACHED.replace("5.000", "6.000")]


async def test_an_amount_typed_wrong_takes_the_announcement_back(casa, ana):
    trip = await create(ana)
    put = await moved(ana, trip, "30.000")
    assert (await lines(ana))[-1] == REACHED
    await ana.patch(f"/api/savings/{put['number']}", json={"revision": put["revision"], "amount": "300"})
    assert (await lines(ana))[-1] == "Ainda falta dinheiro para a meta Viagem: um valor foi corrigido."
    await moved(ana, trip, "4.700")
    assert (await lines(ana))[-1] == REACHED


# --- correcting, excluding ------------------------------------------------------------------------------


async def test_a_mistake_is_corrected_and_everybody_sees_who_did_it(casa, ana, bruno):
    trip = await create(ana)
    put = await moved(ana, trip, "3.000")
    answer = await bruno.patch(f"/api/savings/{put['number']}", json={"revision": put["revision"], "amount": "300", "date": "2026-11-30", "time": ""})
    assert answer.status_code == 200, answer.text
    seen = answer.json()
    assert (seen["amount"], seen["date"], seen["time"], seen["edited"]) == ("300,00", "2026-11-30", None, True)
    assert [(one["done"], one["person"], one["by_nheww"]) for one in seen["history"]] == [("registrado", "Ana", False), ("atualizado", "Bruno", False)]
    assert seen["history"][1]["changes"] == [
        {"what": "Valor", "before": "R$ 3.000,00", "after": "R$ 300,00"},
        {"what": "Data", "before": "01/12/2026", "after": "30/11/2026"},
        {"what": "Hora", "before": "12:00", "after": None},
    ]
    assert await lines(ana) == [("Viagem", "in", "300,00", "Ana")]
    assert await figures(ana) == ("0,00", "0,00", "0,00", None)
    assert (await figures(ana, "2026-11"))[2:] == ("-300,00", "300,00")
    # Whoever still has the one of before does not write over it.
    late = await ana.patch(f"/api/savings/{put['number']}", json={"revision": put["revision"], "amount": "350"})
    assert late.status_code == 409 and late.json()["now"]["amount"] == "300,00"


async def test_one_goes_to_another_meta_with_a_correction(casa, ana):
    trip, car = await create(ana), await create(ana, name="Carro")
    put = await moved(ana, trip, "300")
    answer = await ana.patch(f"/api/savings/{put['number']}", json={"revision": put["revision"], "meta": car["id"]})
    assert answer.json()["history"][-1]["changes"] == [{"what": "Meta", "before": "Viagem", "after": "Carro"}]
    assert ((await the(ana))["saved"], (await the(ana, "Carro"))["saved"]) == ("0,00", "300,00")
    assert await lines(ana) == [("Carro", "in", "300,00", "Ana")]


async def test_excluding_is_undone_within_30_days_and_then_final(casa, ana, bruno):
    trip = await create(ana)
    put = await moved(ana, trip, "347,19")
    gone = await bruno.post(f"/api/savings/{put['number']}/exclude", json={"revision": put["revision"]})
    assert (gone.status_code, gone.json()["excluded"], gone.json()["restorable_until"]) == (200, True, "2026-12-31")
    assert (await the(ana))["saved"] == "0,00" and await figures(ana) == ("0,00", "0,00", "0,00", None)
    assert await lines(ana) == [("Viagem", "in", "347,19", "Ana", "excluded")]
    refused = await ana.patch(f"/api/savings/{put['number']}", json={"revision": gone.json()["revision"], "amount": "1"})
    assert refused.status_code == 409
    assert (await ana.post(f"/api/savings/{put['number']}/restore")).status_code == 200
    assert (await the(ana))["saved"] == "347,19"
    await bruno.post(f"/api/savings/{put['number']}/exclude", json={"revision": (await ana.get(f"/api/savings/{put['number']}")).json()["revision"]})
    await go_to(casa, "2027-01-01")
    assert rows_with(casa.db, "347,19", "34719") == []
    ana = await casa.logged_in("Ana")
    assert await lines(ana) == ["O valor da meta que estava aqui foi excluído e apagado de vez."]
    assert (await ana.get(f"/api/savings/{put['number']}")).status_code == 404


async def test_what_was_taken_out_comes_back_only_if_there_is_enough(casa, ana):
    trip = await create(ana)
    put = await moved(ana, trip, "300")
    out = await moved(ana, trip, "300", "out")
    out = (await ana.post(f"/api/savings/{out['number']}/exclude", json={"revision": out["revision"]})).json()
    await ana.post(f"/api/savings/{put['number']}/exclude", json={"revision": put["revision"]})
    back = await ana.post(f"/api/savings/{out['number']}/restore")
    assert (back.status_code, back.json()["error"]) == (409, "Esta meta não tem mais dinheiro suficiente.")


# --- changing and removing a meta -----------------------------------------------------------------------


async def test_a_meta_is_changed_and_its_lines_follow_its_name(casa, ana, bruno):
    trip = await create(ana)
    await moved(ana, trip, "300")
    answer = await change(bruno, trip, name="Viagem de julho", amount="4.000", until=None)
    [seen] = answer.json()["metas"]
    assert (seen["name"], seen["amount"], seen["until"], seen["saved"], seen["changed_by"]) == ("Viagem de julho", "4.000,00", None, "300,00", "Bruno")
    assert await lines(ana) == [("Viagem de julho", "in", "300,00", "Ana")]
    late = await change(ana, trip, amount="9.000")
    assert late.status_code == 409 and late.json()["meta"]["amount"] == "4.000,00"


async def test_removing_one_gives_its_money_back_to_the_month(casa, ana, bruno):
    trip = await create(ana)
    await moved(ana, trip, "700", date="2026-11-10")
    await moved(ana, trip, "200")
    # With another amount in it than the person was told of, nothing is done.
    late = await remove(bruno, trip)
    assert late.status_code == 409 and late.json()["meta"]["saved"] == "900,00"
    assert (await remove(bruno, await the(bruno))).json()["metas"] == []
    assert (await figures(ana, "2026-11"))[2:] == ("-700,00", "700,00")
    assert (await figures(ana))[2:] == ("700,00", "-700,00")
    assert (await lines(ana))[-1] == ("Viagem", "out", "900,00", "Bruno")
    [*_, last] = (await ana.get("/api/conversa")).json()["items"]
    assert last["saving"]["closing"]
    # What is left of it says what happened, and changes no more.
    seen = (await ana.get(f"/api/savings/{last['saving']['number']}")).json()
    fixed = await ana.post(f"/api/savings/{seen['number']}/exclude", json={"revision": seen["revision"]})
    assert (fixed.status_code, fixed.json()["error"]) == (409, "A meta Viagem foi removida. Não dá mais para mudar o que está nela.")
    assert (await move(ana, trip, "10")).status_code == 404
    await create(ana)  # its name is free


async def test_an_empty_one_goes_without_a_word(casa, ana):
    assert (await remove(ana, await create(ana))).json()["metas"] == []
    assert await lines(ana) == []


# --- who is told ----------------------------------------------------------------------------------------


async def test_the_other_person_is_told_once(casa, ana):
    _, his = await casa.notified_phone("Bruno")
    _, hers = await casa.notified_phone("Ana")
    trip = await create(ana)
    put = await moved(ana, trip, "300")
    await casa.notify()
    await casa.notify()
    assert his.told == [("Ana", "Guardou R$ 300,00 na meta Viagem")]
    his.got.clear()
    await moved(ana, trip, "50", "out", date="2026-11-30")
    await casa.notify()
    await ana.patch(f"/api/savings/{put['number']}", json={"revision": put["revision"], "amount": "350"})
    await casa.notify()
    revision = (await ana.get(f"/api/savings/{put['number']}")).json()["revision"]
    await moved(ana, trip, "4.700")
    await casa.notify()
    await ana.post(f"/api/savings/{put['number']}/exclude", json={"revision": revision})
    await casa.notify()
    await ana.post(f"/api/savings/{put['number']}/restore")
    await casa.notify()
    await remove(ana, await the(ana))
    await casa.notify()
    assert [body for _, body in his.told] == [
        "Tirou R$ 50,00 da meta Viagem, em 30 de novembro",
        "Atualizou o que foi guardado na meta Viagem: R$ 350,00",
        "Guardou R$ 4.700,00 na meta Viagem, que foi alcançada",
        "Excluiu o que foi guardado na meta Viagem: R$ 350,00",
        "Restaurou o que foi guardado na meta Viagem: R$ 350,00",
        "Removeu a meta Viagem. Os R$ 5.000,00 dela voltam a ficar livres",
    ]
    assert hers.told == []
    assert his.got[0]["place"] == (await ana.get("/api/conversa")).json()["items"][1]["id"]


# --- told in the conversa -------------------------------------------------------------------------------

PUT = {"meta": "Viagem", "what": "in", "amount": 300}


async def told(casa, phone, text: str, *turns) -> int:
    """A message, and what the model does with it. -> its place."""
    casa.llm.queue(*turns)
    answer = await write(phone, text, f"{next(KEYS):05d}")
    assert answer.status_code == 201, answer.text
    await casa.engine.idle()
    assert not casa.llm.script
    return answer.json()["id"]


async def said(phone) -> list:
    """The conversa without what people wrote."""
    items = (await phone.get("/api/conversa")).json()["items"]
    return [(one["name"], one["what"], one["amount"], one["person"]) if (one := item["saving"]) else item["text"] for item in items if item["author"] is None]


async def test_what_was_told_goes_into_the_meta_and_not_into_the_ledger(casa, ana, bruno):
    _, his = await casa.notified_phone("Bruno")
    await create(ana)
    place = await told(casa, ana, "guardei 300 pra viagem", use(("move_meta_money", PUT)), say("-"))
    assert await said(ana) == [("Viagem", "in", "300,00", "Ana")]
    assert (await the(ana))["saved"] == "300,00" and await casa.store.find_transactions() == []
    result = casa.llm.tool_results()[-1]
    assert (result["meta"]["missing"], result["meta"]["still_needed_this_month"], result["your_reply"]) == ("4700.00", "325.00", '"-"')
    await casa.notify()
    assert his.told == [("Ana", "Guardou R$ 300,00 na meta Viagem")]
    seen = (await ana.get("/api/savings/1")).json()
    assert (seen["date"], seen["time"], seen["history"][0]["by_nheww"]) == ("2026-12-01", "12:00", True)
    # Its message can be deleted, and what it came to stays.
    assert (await ana.get(f"/api/conversa/came?place={place}")).json() == {"entries": 0, "pending": 0, "savings": 1}
    await ana.post("/api/conversa/delete", json={"place": place})
    assert (await the(ana))["saved"] == "300,00"
    assert rows_with(casa.db, "guardei 300") == []


async def test_whoever_calls_nheww_gets_a_word(casa, ana):
    await create(ana)
    await told(casa, ana, "nheww, guardei 300 pra viagem", use(("move_meta_money", PUT)), say(""))
    assert await said(ana) == [("Viagem", "in", "300,00", "Ana"), "✅ Anotei na meta."]


async def test_money_comes_back_out_but_never_more_than_there_is(casa, ana):
    await moved(ana, await create(ana), "300")
    out = PUT | {"what": "out", "date": "2026-11-30", "person": "Bruno"}
    await told(casa, ana, "tiramos 500 da viagem ontem", use(("move_meta_money", out | {"amount": 500})), say("Não dá, Ana: a meta tem R$ 300,00."))
    assert "has 300.00" in casa.llm.tool_results()[-1]["error"]
    await told(casa, ana, "então o Bruno tirou 300", use(("move_meta_money", out)), say("-"))
    assert (await said(ana))[-1] == ("Viagem", "out", "300,00", "Bruno")
    assert (await the(ana))["saved"] == "0,00"


async def test_which_meta_it_was_is_asked_and_it_was_put_in_when_it_was_told(casa, ana, bruno):
    await create(ana)
    await create(ana, name="Carro")
    wrong = use(("move_meta_money", PUT | {"meta": "poupança"}))
    asks = use(("ask_question", {"question": "Foi para qual meta, Ana?", "options": ["Viagem", "Carro"]}))
    await told(casa, ana, "guardei 300", wrong, asks)
    assert "They are: 'Viagem', 'Carro'" in casa.llm.tool_results()[-1]["error"]
    assert [one["saved"] for one in await listed(ana)] == ["0,00", "0,00"]
    casa.pass_time(minutes=7)
    [asked] = [one for one in (await ana.get("/api/conversa")).json()["items"] if one["question"]]
    casa.llm.queue(use(("move_meta_money", PUT | {"meta": "Carro"})), say("-"))
    await bruno.post("/api/conversa/answer", json={"question": asked["question"]["id"], "option": 1})
    await casa.engine.idle()
    assert (await the(ana, "Carro"))["saved"] == "300,00"
    assert (await ana.get("/api/savings/1")).json()["time"] == "12:00"


async def test_the_same_money_is_not_told_twice(casa, ana):
    await create(ana)
    lunch = {"kind": "transfer", "amount": 300, "description": "Aplicação", "counterparty": "Banco Aurora"}
    # The model calls it an entry too, or the bank's receipt comes later.
    await told(casa, ana, "guardei 300 pra viagem", use(("move_meta_money", PUT)), use(("record_transaction", lunch | {"kind": "expense", "category": "Outros"})), say("-"))
    assert "already in the meta 'Viagem', as S1" in casa.llm.tool_results()[-1]["error"]
    await told(casa, ana, "olha o comprovante da aplicação de 300", use(("record_transaction", lunch)), say("Já está na meta."))
    assert "already in the meta" in casa.llm.tool_results()[-1]["error"]
    assert await casa.store.find_transactions() == []
    # Told again, a person says whether it is more of it.
    await told(casa, ana, "guardei 300 pra viagem", use(("move_meta_money", PUT)), say("-"))
    assert casa.llm.tool_results()[-1]["status"] == "possible_duplicate"
    assert (await the(ana))["saved"] == "300,00"
    await told(casa, ana, "sim, são outros 300", use(("move_meta_money", PUT | {"allow_duplicate": True})), say("-"))
    assert (await the(ana))["saved"] == "600,00"
    # A fatura of the same amount is another thing, and so is a transfer of another day.
    await ana.post("/api/cartoes", json={"name": "Aurora", "closes": 10, "due": 17})
    await told(casa, ana, "paguei a fatura de 300", use(("record_transaction", lunch | {"card": "Aurora"})), say("-"))
    await told(casa, ana, "apliquei 300 dia 20", use(("record_transaction", lunch | {"date": "2026-11-20"})), say("-"))
    assert len(await casa.store.find_transactions()) == 2


async def test_what_was_told_wrong_is_corrected_by_telling(casa, ana, bruno):
    await create(ana)
    await create(ana, name="Carro")
    await told(casa, ana, "guardei 3000 pra viagem", use(("move_meta_money", PUT | {"amount": 3000})), say("-"))
    await told(casa, ana, "nheww, foram 300, e pro carro", use(("correct_meta_money", {"saving": "S1", "amount": 300, "meta": "carro"})), say("✅ Pronto, Ana: são R$ 300,00 na meta Carro."))
    assert await said(ana) == [("Carro", "in", "300,00", "Ana"), "✅ Pronto, Ana: são R$ 300,00 na meta Carro."]
    # A reply to its line is not a call to nheww, and nheww knows what it is about.
    [line] = [one["id"] for one in (await ana.get("/api/conversa")).json()["items"] if one["saving"]]
    casa.llm.queue(use(("stay_quiet", {})), say("-"))
    await bruno.post("/api/conversa", json={"key": "a-reply-1", "text": "boa!", "reply_to": line})
    await casa.engine.idle()
    assert "(S1)" in casa.llm.last_context and "The new message does not call you." in casa.llm.last_context
    assert len(await said(ana)) == 2


async def test_a_meta_is_created_and_changed_by_asking(casa, ana):
    new = {"name": "Viagem", "amount": 5000, "until": "2027-07-31"}
    await told(casa, ana, "nheww, queremos guardar 5 mil até julho para viajar", use(("save_meta", new)), say("São R$ 625,00 por mês até julho, Ana."))
    assert casa.llm.tool_results()[-1]["meta"]["needed_a_month"] == "625.00"
    assert await said(ana) == ["São R$ 625,00 por mês até julho, Ana.", "✅ Meta criada: Viagem, R$ 5.000,00 até 31/07/2027."]
    await told(casa, ana, "nheww, muda pra 6 mil, sem data", use(("save_meta", {"meta": "viagem", "amount": 6000, "until": "none"})), say("-"))
    seen = await the(ana)
    assert (seen["amount"], seen["until"]) == ("6.000,00", None)
    await told(casa, ana, "nheww, cria a meta viagem", use(("save_meta", {"name": "viagem", "amount": 100})), say("Já existe, Ana."))
    assert "already" in casa.llm.tool_results()[-1]["error"]


async def test_a_file_without_a_word_moves_nothing(casa, ana):
    await create(ana)
    casa.llm.queue(use(("move_meta_money", PUT)), say("-"))
    await send(ana, receipt(), key="a-file-1")
    await casa.engine.idle()
    assert "Nothing was done: the new message is a file" in casa.llm.tool_results()[-1]["error"]
    assert (await the(ana))["saved"] == "0,00"


async def test_no_tool_removes_a_meta_or_excludes_what_is_in_it(casa, ana):
    await moved(ana, await create(ana), "300")
    await told(casa, ana, "nheww, apaga a meta da viagem", say("Isso é com vocês, Ana: toque em Metas, no Painel."))
    names = {one["function"]["name"] for one in casa.llm.tools}
    assert {name for name in names if "meta" in name} == {"save_meta", "move_meta_money", "correct_meta_money"}


async def test_nheww_knows_the_metas_and_what_was_put_in_them(casa, ana):
    await told(casa, ana, "nheww, bom dia", say("Bom dia, Ana."))
    assert "# Metas" not in casa.llm.last_context
    await moved(ana, await create(ana), "200")
    await entry(casa, "1000", kind="income")
    await told(casa, ana, "nheww, quanto sobrou?", use(("get_figures", {"period": "2026-12"})), say("Sobraram R$ 800,00."))
    assert '- "Viagem" · to save: 5000.00 · saved: 200.00 · missing: 4800.00 · until 2027-07-31 · needs 625.00 a month · still 425.00 of it this month' in casa.llm.last_context
    assert '- S1 · 2026-12-01 12:00 · 200.00 put into "Viagem" · Ana' in casa.llm.last_context
    result = casa.llm.tool_results()[-1]
    assert (result["income"], result["left"], result["put_into_metas"]) == ("1000.00", "800.00", "200.00")
    await told(casa, ana, "nheww, e com mercado?", use(("get_figures", {"period": "2026-12", "category": "Mercado"})), say("Nada."))
    assert "put_into_metas" not in casa.llm.tool_results()[-1]
    # Of a year, in the month it happened.
    await told(casa, ana, "nheww, e no ano?", use(("get_figures", {"period": "2026"})), say("R$ 800,00."))
    assert casa.llm.tool_results()[-1]["by_month"][-1]["put_into_metas"] == "200.00"


async def test_one_person_s_money_in_the_metas_is_theirs(casa, ana, bruno):
    trip = await create(ana)
    await moved(ana, trip, "200")
    await moved(bruno, trip, "50")
    await told(casa, ana, "nheww, e o Bruno?", use(("get_figures", {"period": "2026-12", "person": "Bruno"})), say("R$ 50,00."))
    assert casa.llm.tool_results()[-1]["put_into_metas"] == "50.00"


async def test_what_was_put_in_is_found_in_the_conversa(casa, ana):
    trip = await create(ana, name="Viagem à praia")
    await told(casa, ana, "guardei uma grana pra praia, 300", use(("move_meta_money", PUT | {"meta": "praia"})), say("-"))
    await moved(ana, trip, "40", "out")

    async def found(words: str) -> list[tuple]:
        results = (await ana.post("/api/conversa/search", json={"words": words})).json()["results"]
        return [tuple("".join(span["text"] for span in one[name]) for name in ("title", "amount")) + (one["state"],) for one in results]

    # One result for it and the message it came from.
    assert await found("praia") == [("Viagem à praia", "R$ 40,00", None), ("Viagem à praia", "R$ 300,00", None)]
    assert await found("grana") == [("", "", None)]
    assert await found("300") == [("Viagem à praia", "R$ 300,00", None)]
    await change(ana, trip, name="Verão")
    assert await found("verao 40") == [("Verão", "R$ 40,00", None)]
    seen = (await ana.get("/api/savings/1")).json()
    out = (await ana.get("/api/savings/2")).json()
    await ana.post("/api/savings/2/exclude", json={"revision": out["revision"]})
    await ana.post("/api/savings/1/exclude", json={"revision": seen["revision"]})
    assert await found("300") == [("Verão", "R$ 300,00", "excluded")]


async def test_what_was_excluded_leaves_nothing_of_what_the_model_was_told(casa, ana):
    await create(ana)
    await told(casa, ana, "guardei um dinheiro pra viagem", use(("move_meta_money", PUT | {"amount": 347.19})), use(("get_figures", {"period": "2026-12"})), say("-"))
    await told(casa, ana, "nheww, foi ontem", use(("correct_meta_money", {"saving": "S1", "amount": 347.18})), say("✅ Pronto, Ana."))
    seen = (await ana.get("/api/savings/1")).json()
    await ana.post("/api/savings/1/exclude", json={"revision": seen["revision"]})
    await go_to(casa, "2027-01-01")
    assert rows_with(casa.db, "347.1", "347,1", "3471") == []


async def test_what_was_recorded_before_a_stop_is_not_recorded_again(casa, ana):
    await create(ana)
    turns, recorded = [use(("move_meta_money", PUT))], asyncio.Event()

    async def stops(messages):
        if turns:
            return turns.pop()
        recorded.set()
        await asyncio.Event().wait()  # the program stops here

    casa.llm.respond = stops
    await write(ana, "guardei 300 pra viagem", "before-stop")
    await asyncio.wait_for(recorded.wait(), 5)
    casa.llm.respond = None
    await casa.restart()
    casa.llm.queue(use(("move_meta_money", PUT)), say("-"))
    await casa.engine.start()
    await casa.engine.idle()
    assert "already recorded this one" in casa.llm.tool_results()[-1]["status"]
    assert (await the(ana))["saved"] == "300,00" and len(await said(ana)) == 1
