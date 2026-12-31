"""Cotas (#24): how they are made and changed, what counts in them, what past months say, and who is
told when one is nearly used up. Over HTTP, as two phones would."""

from __future__ import annotations

import asyncio
from datetime import UTC, datetime

import pytest

from nheww.conversa import StoredConversa
from tests.helpers import FakeLLM, excluded
from tests.over_http import ana, bruno  # noqa: F401 - fixtures
from tests.phones import PASSWORD, Casa
from tests.test_adding import added, sent
from tests.test_fixos import confirm, make
from tests.test_painel import ask, behind, cents, entry, painel

# ruff: noqa: F811 - pytest's fixtures are imported, and then asked for by name


@pytest.fixture
async def casa(tmp_path):
    casa = Casa(tmp_path / "nheww.db")
    casa.llm = FakeLLM()
    await casa.start()
    for name in ("Ana", "Bruno"):
        await casa.identity.set_login(name, PASSWORD)
    casa.pass_time(days=17)  # the 18th of December, at noon
    yield casa
    await casa.stop()


async def cotas(phone) -> dict:
    answer = await phone.get("/api/cotas")
    assert answer.status_code == 200, answer.text
    return answer.json()


async def ids(phone, *names: str) -> list[int]:
    known = {one["name"]: one["id"] for one in (await cotas(phone))["categories"]}
    return [known[name] for name in names]


async def create(phone, limit: str, *names: str):
    return await phone.post("/api/cotas", json={"limit": limit, "categories": await ids(phone, *names)})


async def created(phone, limit: str, *names: str) -> dict:
    """The cota, as the form gets it."""
    answer = await create(phone, limit, *names)
    assert answer.status_code == 200, answer.text
    return max(answer.json()["cotas"], key=lambda one: one["id"])


async def change(phone, cota: dict, **fields):
    return await phone.patch(f"/api/cotas/{cota['id']}", json={"revision": cota["revision"], **fields})


async def remove(phone, cota: dict):
    return await phone.post(f"/api/cotas/{cota['id']}/remove", json={"revision": cota["revision"]})


async def shown(phone, month: str | None = None) -> list[tuple]:
    """The cotas of a month in the Painel: name, spent, limit and what is left."""
    seen = (await painel(phone, month))["cotas"]
    return [(one["name"], one["spent"], one["limit"], one["left"]) for one in seen["each"]] if seen else []


# --- making one, and what counts --------------------------------------------------------------------


async def test_one_is_made_over_some_categorias_and_both_see_what_it_has_used(casa, ana, bruno):
    await entry(casa, "86.50", category="Restaurantes")
    await entry(casa, "60", category="Delivery", person=2)
    await entry(casa, "400")
    before = casa.db.ledger
    cota = await created(ana, "900", "Restaurantes", "Delivery")
    assert (cota["name"], cota["limit"]) == ("Restaurantes e Delivery", "900,00")
    assert casa.db.ledger > before  # which is how the other device knows
    assert await shown(bruno) == [("Restaurantes e Delivery", "146,50", "900,00", "753,50")]


async def test_what_counts_is_what_was_spent_in_the_month(casa, ana):
    await created(ana, "1000", "Restaurantes")
    await entry(casa, "100", category="Restaurantes")
    await entry(casa, "30", "2026-12-30", category="Restaurantes")
    await entry(casa, "7", "2026-11-30", category="Restaurantes")
    await entry(casa, "7", "2027-01-01", category="Restaurantes")
    await entry(casa, "500", kind="income", category="Restaurantes")
    await entry(casa, "500", kind="transfer", category="Restaurantes")
    await entry(casa, "20", kind="refund", category="Restaurantes")
    gone = await entry(casa, "300", category="Restaurantes")
    await excluded(casa.store, gone)
    draft = {"kind": "expense", "amount": "90.00", "categories": ["Restaurantes"], "date": "2026-12-18", "currency": "BRL"}
    thread = await casa.store.create_thread(1)
    await StoredConversa(casa.store).ask("Onde foi?", [], draft=draft, person=1, thread_id=thread, told_at=casa.now)
    assert await shown(ana) == [("Restaurantes", "110,00", "1.000,00", "890,00")]
    await ana.post(f"/api/entries/{gone}/restore")
    assert await shown(ana) == [("Restaurantes", "410,00", "1.000,00", "590,00")]


async def test_estornos_can_leave_more_than_the_limit(casa, ana):
    await created(ana, "300", "Casa")
    await entry(casa, "50", kind="refund", category="Casa")
    assert await shown(ana) == [("Casa", "-50,00", "300,00", "350,00")]


@pytest.mark.parametrize(
    ("spent", "state", "left"),
    [("79.99", "under", "20,01"), ("80", "near", "20,00"), ("99.99", "near", "0,01"), ("100", "over", "0,00"), ("100.01", "over", "-0,01")],
)
async def test_it_changes_at_80_and_at_100_per_cent_to_the_cent(casa, ana, spent, state, left):
    await created(ana, "100", "Casa")
    await entry(casa, spent, category="Casa")
    seen = (await painel(ana))["cotas"]
    [one] = seen["each"]
    assert (one["state"], one["left"]) == (state, left)
    assert one["size"] <= 1000


async def test_what_is_in_no_cota_is_said_and_can_be_seen(casa, ana):
    await created(ana, "900", "Restaurantes", "Delivery")
    await entry(casa, "10", category="Restaurantes")
    await entry(casa, "20", category="Delivery")
    await entry(casa, "400")
    await entry(casa, "7", category=None)
    seen = await painel(ana)
    outside = seen["cotas"]["outside"]
    assert (outside["name"], outside["amount"], outside["entries"]) == ("Mercado e Sem categoria", "407,00", 2)
    one = seen["cotas"]["each"][0]
    # Every figure opens the lançamentos it is the sum of.
    for of, amount, name in ((f"cota:{one['id']}", one["spent"], one["name"]), (outside["of"], outside["amount"], "Fora das cotas")):
        listed = await behind(ana, "2026-12", of)
        assert (listed["name"], listed["amount"], listed["count"]) == (name, amount, 2)
        assert sum(cents(entry["amount"]) for entry in listed["entries"]) == cents(amount)
    for nothing in ("cota:99", "cota:", "cota:x", "cota:-1"):
        assert (await ana.get("/api/painel/entries", params={"period": "2026-12", "of": nothing})).status_code == 404


async def with_several(casa, ana) -> None:
    """December, with a gasto of each sort that two cotas can meet: in both categorias of one, in the two cotas, in one and in
    no other, in none; an estorno and a parcela that are in the two; and two cotas over them."""

    async def one(amount: str, *names: str, kind: str = "expense") -> None:
        number = await entry(casa, amount, category=names[0], kind=kind)
        await file(casa, number, *names)

    await one("100", "Restaurantes", "Delivery")
    await one("40", "Restaurantes", "Transporte")
    await one("30", "Mercado", "Restaurantes", "Saúde")
    await one("5", "Casa", "Transporte")
    await one("20", "Mercado")
    await one("7", "Mercado", "Casa")
    await one("10", "Transporte", "Restaurantes", kind="refund")
    bought = (await sent(ana, amount="300", category="Delivery", installments=3)).json()["detail"]["entry"]["number"]
    await file(casa, bought, "Delivery", "Transporte", "Casa")
    await created(ana, "500", "Restaurantes", "Delivery")
    await created(ana, "300", "Transporte")


async def file(casa, number: int, *names: str) -> None:
    its = [(await casa.store.resolve_category(name))[0] for name in names]
    await casa.store.update_transaction(number, {"category_ids": its}, whole=True)


async def test_a_gasto_counts_whole_in_each_cota_and_once_in_one_that_has_two_of_its_categorias(casa, ana):
    await with_several(casa, ana)
    food, transport = ("Restaurantes e Delivery", "260,00", "500,00", "240,00"), ("Transporte", "135,00", "300,00", "165,00")
    assert await shown(ana) == [food, transport]
    seen = await painel(ana)
    # The line of the month has each once, and so it is less than the two of them.
    now = seen["cotas_now"]
    assert (now["spent"], now["limit"], now["left"]) == ("265,00", "800,00", "535,00")
    outside = seen["cotas"]["outside"]
    assert (outside["name"], outside["amount"], outside["entries"]) == ("Mercado e Casa", "27,00", 2)
    assert seen["spending"] == "292,00"  # which is the two together
    one, other = seen["cotas"]["each"]
    for of, amount, count in ((one["of"], one["spent"], 5), (other["of"], other["spent"], 4), (outside["of"], outside["amount"], 2)):
        listed = await behind(ana, "2026-12", of)
        assert (listed["amount"], listed["count"]) == (amount, count)
        signs = {"refund": -1}
        assert sum(signs.get(entry["kind"], 1) * cents(entry["amount"]) for entry in listed["entries"]) == cents(amount)
    # The parcela of January, once that month begins, and December as it was.
    casa.pass_time(days=31)
    assert await shown(ana) == [("Restaurantes e Delivery", "100,00", "500,00", "400,00"), ("Transporte", "100,00", "300,00", "200,00")]
    assert (await painel(ana, "2026-12"))["cotas_now"]["spent"] == "100,00"
    assert await shown(ana, "2026-12") == [food, transport]


async def test_the_top_of_the_conversa_sums_them_whatever_the_period_that_is_open(casa, ana):
    await entry(casa, "400")
    assert (await painel(ana))["cotas_now"] is None
    await created(ana, "500", "Restaurantes")
    await created(ana, "300", "Delivery", "Casa")
    await entry(casa, "450", category="Restaurantes")
    await entry(casa, "190", category="Casa")
    for period in (None, "2026-11", "2026"):
        now = (await painel(ana, period))["cotas_now"]
        assert (now["spent"], now["limit"], now["left"], now["size"], now["state"]) == ("640,00", "800,00", "160,00", 800, "near")
    # Of a week, a year or a month that did not begin there are none to show.
    for period in ("week:2026-12-18", "2026", "2027-01", "2026-12-01..2026-12-31"):
        assert (await painel(ana, period))["cotas"] is None


async def test_how_far_the_month_is(casa, ana):
    assert (await painel(ana))["month_gone"] == 580  # the 18th of 31 days


# --- the form ---------------------------------------------------------------------------------------


async def test_a_categoria_is_in_one_cota_only_and_the_app_says_which(casa, ana, bruno):
    food = await created(ana, "900", "Restaurantes", "Delivery")
    answer = await create(bruno, "300", "Casa", "Delivery")
    assert answer.status_code == 422
    assert answer.json() == {"field": "categories", "error": "Delivery já está na cota de Restaurantes e Delivery."}
    market = await created(bruno, "300", "Casa")
    answer = await change(bruno, market, categories=await ids(bruno, "Casa", "Restaurantes"))
    assert answer.json()["error"] == "Restaurantes já está na cota de Restaurantes e Delivery."
    assert len((await cotas(ana))["cotas"]) == 2
    # Once it is out of the one it can go into the other.
    assert (await change(ana, food, categories=await ids(ana, "Restaurantes"))).status_code == 200
    assert (await change(bruno, market, categories=await ids(bruno, "Casa", "Delivery"))).status_code == 200


@pytest.mark.parametrize(
    ("limit", "error"),
    [("", "Escreva o valor assim: 1.234,56."), ("mil", "Escreva o valor assim: 1.234,56."), ("0,00", "O valor precisa ser maior que zero.")],
)
async def test_a_limit_is_an_amount(ana, limit, error):
    assert (await create(ana, limit, "Casa")).json() == {"field": "limit", "error": error}
    cota = await created(ana, "R$ 1.234,56", "Casa")
    assert cota["limit"] == "1.234,56"
    assert (await change(ana, cota, limit=limit)).json() == {"field": "limit", "error": error}


async def test_a_cota_has_a_categoria(ana):
    assert (await create(ana, "100")).json() == {"field": "categories", "error": "Escolha pelo menos uma categoria."}
    cota = await created(ana, "100", "Casa")
    assert (await change(ana, cota, categories=[])).json()["field"] == "categories"
    gone = await ana.post("/api/cotas", json={"limit": "100", "categories": [999]})
    assert gone.json() == {"field": "categories", "error": "Uma das categorias não existe mais. Confira a lista."}


async def test_of_two_who_change_it_at_once_the_second_is_told(casa, ana, bruno):
    cota = await created(ana, "900", "Restaurantes")
    assert (await change(bruno, cota, limit="1000")).status_code == 200
    answer = await change(ana, cota, categories=await ids(ana, "Restaurantes", "Casa"))
    assert answer.status_code == 409
    now = answer.json()["cota"]
    assert (now["limit"], now["changed_by"], now["revision"] > cota["revision"]) == ("1.000,00", "Bruno", True)
    assert answer.json()["error"] == "Esta cota mudou enquanto você olhava. Confira como ficou."
    assert (await remove(ana, cota)).status_code == 409
    assert (await change(ana, now, categories=await ids(ana, "Restaurantes", "Casa"))).status_code == 200
    assert await shown(bruno) == [("Restaurantes e Casa", "0,00", "1.000,00", "1.000,00")]


async def test_removing_touches_no_lancamento_and_one_that_is_gone_is_said(casa, ana, bruno):
    await entry(casa, "50", category="Casa")
    cota = await created(ana, "100", "Casa")
    answer = await remove(ana, cota)
    assert (answer.status_code, answer.json()["cotas"]) == (200, [])
    seen = await painel(bruno)
    assert (seen["cotas"]["each"], seen["cotas"]["outside"], seen["cotas_now"], seen["spending"]) == ([], None, None, "50,00")
    for answer in (await remove(bruno, cota), await change(bruno, cota, limit="50")):
        assert (answer.status_code, answer.json()) == (404, {"error": "Esta cota não existe mais."})


async def test_nobody_without_a_login_sees_or_changes_them(casa):
    stranger = casa.phone()
    assert (await stranger.get("/api/cotas")).status_code == 401
    assert (await stranger.post("/api/cotas", json={"limit": "1", "categories": [1]})).status_code == 401


# --- the months -------------------------------------------------------------------------------------


async def test_a_change_counts_from_this_month_on(casa, ana):
    await entry(casa, "50", "2026-11-10", category="Casa")
    await entry(casa, "10", "2026-12-10", category="Delivery")
    cota = await created(ana, "100", "Delivery", "Casa")
    assert (await painel(ana, "2026-11"))["cotas"] is None  # there was none
    casa.pass_time(days=31)  # January
    december = [("Delivery e Casa", "10,00", "100,00", "90,00")]
    assert await shown(ana, "2026-12") == december
    assert await shown(ana) == [("Delivery e Casa", "0,00", "100,00", "100,00")]
    assert (await change(ana, cota, limit="200", categories=await ids(ana, "Casa"))).status_code == 200
    assert await shown(ana) == [("Casa", "0,00", "200,00", "200,00")]
    assert await shown(ana, "2026-12") == december
    await create(ana, "70", "Delivery")
    assert await shown(ana, "2026-12") == december
    # Twice in the same month: the last one counts.
    [cota, _] = (await cotas(ana))["cotas"]
    await change(ana, cota, limit="250")
    casa.pass_time(days=31)
    assert await shown(ana) == [("Casa", "0,00", "250,00", "250,00"), ("Delivery", "0,00", "70,00", "70,00")]
    [cota, _] = (await cotas(ana))["cotas"]
    await remove(ana, cota)
    assert await shown(ana) == [("Delivery", "0,00", "70,00", "70,00")]
    assert await shown(ana, "2027-01") == [("Casa", "0,00", "250,00", "250,00"), ("Delivery", "0,00", "70,00", "70,00")]
    assert await shown(ana, "2026-12") == december
    listed = await behind(ana, "2026-12", f"cota:{cota['id']}")
    assert (listed["name"], listed["amount"]) == ("Delivery e Casa", "10,00")


async def test_a_new_name_of_a_categoria_is_the_name_of_the_cota(casa, ana):
    await created(ana, "100", "Restaurantes")
    [food] = await ids(ana, "Restaurantes")
    await ana.patch(f"/api/categories/{food}", json={"name": "Comer fora", "description": ""})
    assert (await shown(ana))[0][0] == "Comer fora"


# --- when a categoria goes into another ---------------------------------------------------------------


async def merge(phone, name: str, into: str):
    listed = (await phone.get("/api/categories")).json()["categories"]
    [old] = [one for one in listed if one["name"] == name]
    [target] = await ids(phone, into)
    answer = await phone.post(f"/api/categories/{old['id']}/merge", json={"into": target, "seen": old["entries"] + old["others"]})
    assert answer.status_code == 200, answer.text


async def spent_in_december(casa) -> None:
    for name, amount in (("Delivery", "10"), ("Restaurantes", "20"), ("Mercado", "40")):
        await entry(casa, amount, category=name)


async def test_one_merged_into_a_categoria_without_a_cota_leaves_it_its_place(casa, ana):
    await spent_in_december(casa)
    await created(ana, "100", "Delivery", "Mercado")
    await created(ana, "50", "Casa")
    await merge(ana, "Delivery", "Restaurantes")
    assert (await shown(ana))[0] == ("Restaurantes e Mercado", "70,00", "100,00", "30,00")
    await merge(ana, "Casa", "Contas")  # its only one
    assert (await shown(ana))[1] == ("Contas", "0,00", "50,00", "50,00")


async def test_one_merged_within_its_cota_changes_nothing_of_it(casa, ana):
    await spent_in_december(casa)
    await created(ana, "100", "Delivery", "Restaurantes")
    await merge(ana, "Delivery", "Restaurantes")
    assert await shown(ana) == [("Restaurantes", "30,00", "100,00", "70,00")]


async def test_one_merged_into_a_categoria_of_another_cota_counts_there(casa, ana):
    await spent_in_december(casa)
    both = await created(ana, "100", "Delivery", "Mercado")
    await created(ana, "50", "Restaurantes")
    await merge(ana, "Delivery", "Restaurantes")
    assert await shown(ana) == [("Mercado", "40,00", "100,00", "60,00"), ("Restaurantes", "30,00", "50,00", "20,00")]
    assert (await change(ana, both, limit="1")).status_code == 409  # a form that was open hears of it
    # And with its only one it ends: no spending is left in it, and no limit changes by itself.
    await merge(ana, "Mercado", "Restaurantes")
    assert await shown(ana) == [("Restaurantes", "70,00", "50,00", "-20,00")]


async def test_the_past_months_follow_each_as_it_was(casa, ana):
    await spent_in_december(casa)
    first = await created(ana, "100", "Delivery")
    casa.pass_time(days=31)  # January: the other one has a cota of its own from here on
    await created(ana, "50", "Restaurantes")
    casa.pass_time(days=28)  # February
    assert (await change(ana, first, limit="200")).status_code == 200
    await merge(ana, "Delivery", "Restaurantes")
    assert await shown(ana, "2026-12") == [("Restaurantes", "30,00", "100,00", "70,00")]
    assert await shown(ana, "2027-01") == [("Restaurantes", "0,00", "50,00", "50,00")]
    assert await shown(ana) == [("Restaurantes", "0,00", "50,00", "50,00")]


async def test_a_categoria_taken_off_the_list_leaves_its_cota(casa, ana):
    await created(ana, "100", "Casa", "Saúde")
    await created(ana, "50", "Assinaturas")
    for name in ("Casa", "Assinaturas"):
        [number] = await ids(ana, name)
        assert (await ana.delete(f"/api/categories/{number}")).status_code == 200
    assert await shown(ana) == [("Saúde", "0,00", "100,00", "100,00")]


async def test_the_list_of_categorias_says_which_cota_each_is_in(casa, ana):
    both = await created(ana, "100", "Delivery", "Mercado")
    own = await created(ana, "50", "Casa")
    of = {one["name"]: one["cota"] for one in (await ana.get("/api/categories")).json()["categories"]}
    assert of["Delivery"] == of["Mercado"] == {"id": both["id"], "name": "Delivery e Mercado", "alone": False, "joined_by": []}
    assert of["Casa"] == {"id": own["id"], "name": "Casa", "alone": True, "joined_by": []}
    assert of["Contas"] is None


# --- who is told --------------------------------------------------------------------------------------


@pytest.fixture
async def phones(casa):
    """What Ana's and Bruno's phones were told of the cotas."""
    ana, hers = await casa.notified_phone("Ana")
    _, his = await casa.notified_phone("Bruno")
    return ana, hers, his


def of_cotas(phone) -> list[str]:
    return [body for title, body in phone.told if title == "nheww"]


NEAR = "A cota de Restaurantes está perto do limite: restam R$ 15,00 de R$ 100,00."


async def test_each_person_is_told_once_at_80_and_once_at_100(casa, phones):
    ana, hers, his = phones
    await created(ana, "100", "Restaurantes")
    await entry(casa, "79", category="Restaurantes")
    await casa.notify()
    assert of_cotas(hers) == of_cotas(his) == []
    lunch = await entry(casa, "6", category="Restaurantes")
    await casa.notify()
    assert of_cotas(hers) == of_cotas(his) == [NEAR]  # whoever recorded it too
    assert (his.got[-1]["address"], his.got[-1]["place"]) == ("#/painel", None)
    # Below it and past it again: not in this month, and not after a restart.
    await excluded(casa.store, lunch)
    await casa.notify()
    await casa.restart()
    await ana.post(f"/api/entries/{lunch}/restore")
    await casa.notify()
    assert of_cotas(his) == [NEAR]
    await entry(casa, "15", category="Restaurantes")
    await entry(casa, "0.50", category="Restaurantes")
    await casa.notify()
    await entry(casa, "30", category="Restaurantes")
    await casa.notify()
    assert of_cotas(hers) == of_cotas(his) == [NEAR, "A cota de Restaurantes passou do limite: R$ 100,50 de R$ 100,00."]
    assert len({one["tag"] for one in his.got if one["title"] == "nheww"}) == 1  # the second takes its place
    # The next month is another one.
    casa.pass_time(days=31)
    await entry(casa, "85", "2027-01-10", category="Restaurantes")
    await casa.notify()
    assert of_cotas(his)[2:] == [NEAR]


async def test_one_that_crosses_both_at_once_is_told_once_for_the_higher(casa, phones):
    ana, _, his = phones
    await created(ana, "100", "Restaurantes")
    lunch = await entry(casa, "100", category="Restaurantes")
    await casa.notify()
    said = ["A cota de Restaurantes acabou: R$ 100,00 de R$ 100,00."]
    assert of_cotas(his) == said
    await excluded(casa.store, lunch)
    await entry(casa, "85", category="Restaurantes")
    await casa.notify()
    assert of_cotas(his) == said


def warned(phone) -> list[str]:
    """The same, without the news of the lançamentos that got another categoria."""
    return [body for body in of_cotas(phone) if body.startswith("A cota")]


async def test_a_gasto_that_crosses_two_cotas_is_told_once_for_each(casa, phones):
    ana, hers, his = phones
    await created(ana, "100", "Restaurantes", "Delivery")
    await created(ana, "45", "Transporte")
    dinner = await entry(casa, "45", category="Restaurantes")
    await file(casa, dinner, "Restaurantes", "Delivery")
    await casa.notify()
    assert warned(his) == []  # 45 of 100: once, and not 90
    trip = await entry(casa, "40", category="Restaurantes")
    await file(casa, trip, "Restaurantes", "Transporte")
    await casa.notify()
    await casa.notify()
    said = [
        "A cota de Restaurantes e Delivery está perto do limite: restam R$ 15,00 de R$ 100,00.",
        "A cota de Transporte está perto do limite: restam R$ 5,00 de R$ 45,00.",
    ]
    assert sorted(warned(hers)) == sorted(warned(his)) == said
    assert len({one["tag"] for one in his.got if one["body"] in said}) == 2  # neither takes the place of the other


async def test_two_at_the_same_moment_are_told_of_once(casa, phones):
    ana, _, his = phones
    await created(ana, "100", "Restaurantes")
    await asyncio.gather(
        entry(casa, "45", category="Restaurantes"), casa.notifications.look(),
        entry(casa, "45", category="Restaurantes", person=2), casa.notifications.look(),
    )
    await casa.notify()
    assert of_cotas(his) == ["A cota de Restaurantes está perto do limite: restam R$ 10,00 de R$ 100,00."]


async def test_one_added_with_the_form_or_a_previsto_that_was_paid_tells_too(casa, phones):
    ana, hers, his = phones
    await created(ana, "100", "Restaurantes")
    await added(ana, amount="85")
    await casa.notify()
    assert of_cotas(hers) == of_cotas(his) == [NEAR]
    month = casa.now.strftime("%Y-%m")
    lunches = await make(ana, name="Marmita", counterparty="Sabor Mineiro", category="Restaurantes", amount="15,00", month=month)
    await casa.notify()
    assert of_cotas(hers) == [NEAR]  # what is only expected counts for nothing
    assert (await confirm(ana, lunches, month, "15,00")).status_code == 204
    await casa.notify()
    assert of_cotas(hers) == of_cotas(his) == [NEAR, "A cota de Restaurantes acabou: R$ 100,00 de R$ 100,00."]


async def test_a_past_or_a_coming_month_tells_nobody(casa, phones):
    ana, _, his = phones
    cota = await created(ana, "100", "Restaurantes")
    casa.pass_time(days=31)
    await entry(casa, "500", "2026-12-20", category="Restaurantes")
    await entry(casa, "500", "2027-02-20", category="Restaurantes")
    await casa.notify()
    assert of_cotas(his) == []
    assert (await painel(ana, "2026-12"))["cotas"]["each"][0]["state"] == "over"
    assert cota["id"]


async def test_what_a_person_does_to_the_cotas_tells_nobody(casa, phones):
    ana, _, his = phones
    await entry(casa, "85", category="Restaurantes")
    await entry(casa, "20", category="Delivery")
    cota = await created(ana, "100", "Restaurantes")  # past 80% from the start
    await casa.notify()
    assert (await change(ana, cota, limit="85")).status_code == 200  # and now at 100%
    await casa.notify()
    [cota] = (await cotas(ana))["cotas"]
    await change(ana, cota, limit="110")
    await merge(ana, "Delivery", "Restaurantes")  # 105 of 110
    await casa.notify()
    await entry(casa, "1", category="Restaurantes")
    await casa.notify()
    assert of_cotas(his) == []
    await entry(casa, "10", category="Restaurantes")
    await casa.notify()
    assert of_cotas(his) == ["A cota de Restaurantes passou do limite: R$ 116,00 de R$ 110,00."]


async def test_one_that_went_below_without_anybody_being_told_is_told_when_it_gets_there(casa, phones):
    ana, _, his = phones
    await entry(casa, "85", category="Restaurantes")
    cota = await created(ana, "100", "Restaurantes")
    await change(ana, cota, limit="200")
    await casa.notify()
    await entry(casa, "80", category="Restaurantes")
    await casa.notify()
    assert of_cotas(his) == ["A cota de Restaurantes está perto do limite: restam R$ 35,00 de R$ 200,00."]


async def test_a_crossing_right_before_somebody_changes_the_cota_is_still_told(casa, phones):
    ana, _, his = phones
    cota = await created(ana, "100", "Restaurantes")
    await entry(casa, "85", category="Restaurantes")
    await change(ana, cota, limit="101")
    await casa.notify()
    assert of_cotas(his) == ["A cota de Restaurantes está perto do limite: restam R$ 16,00 de R$ 101,00."]


async def test_what_a_month_begins_with_is_told_in_the_morning(casa, phones):
    ana, _, his = phones
    await created(ana, "100", "Casa")
    await entry(casa, "90", "2027-01-20", category="Casa")  # a parcela, say
    casa.now = datetime(2027, 1, 1, 3, 5, tzinfo=UTC)  # five past midnight
    seconds = await casa.notifications.look()
    await casa.notifications.idle()
    assert of_cotas(his) == [] and seconds <= 3600
    casa.now = datetime(2027, 1, 1, 13, 0, tzinfo=UTC)
    await casa.notify()
    assert of_cotas(his) == ["A cota de Casa está perto do limite: restam R$ 10,00 de R$ 100,00."]


async def test_a_stop_between_marking_and_sending_never_tells_twice(casa, phones, monkeypatch):
    ana, _, his = phones
    await created(ana, "100", "Restaurantes")
    await entry(casa, "85", category="Restaurantes")
    monkeypatch.setattr(casa.notifications, "send", lambda *_, **__: None)
    await casa.notify()
    await casa.restart()
    await casa.notify()
    assert of_cotas(his) == []


async def test_whoever_is_looking_at_the_conversa_is_told_too_because_it_does_not_say_it(casa, phones):
    ana, hers, _ = phones
    await created(ana, "100", "Restaurantes")
    assert (await ana.put("/api/on-screen", json={"page": "a-page-1", "showing": True})).status_code == 204
    await entry(casa, "85", category="Restaurantes")
    await casa.notify()
    assert of_cotas(hers) == [NEAR]


# --- what nheww is told -------------------------------------------------------------------------------


async def told(casa, period: str, **asked) -> dict:
    return await ask(casa, period=period, **asked)


async def test_nheww_is_told_the_figures_the_painel_shows(casa, ana):
    assert (await told(casa, "2026-12"))["cotas"] == []
    await created(ana, "900", "Restaurantes", "Delivery")
    await created(ana, "50", "Casa")
    await entry(casa, "146.50", category="Restaurantes")
    await entry(casa, "60", category="Casa")
    await entry(casa, "7")
    food = {"categories": ["Restaurantes", "Delivery"], "limit": "900.00", "spent": "146.50", "left": "753.50"}
    house = {"categories": ["Casa"], "limit": "50.00", "spent": "60.00", "over_by": "10.00"}
    assert (await told(casa, "2026-12"))["cotas"] == [food, house]
    # Asked about one categoria, or about one person: a cota is the whole casa's.
    assert (await told(casa, "2026-12", categories=["Delivery"], person="Ana"))["cotas"] == [food]
    without = await told(casa, "2026-12", categories=["Mercado"])
    assert without["cotas"] == [] and "no cota" in without["note"]
    # Where the Painel shows none, nothing is said of any.
    for period in ("2026", "2027-01", "week:2026-12-18"):
        assert "cotas" not in await told(casa, period)


async def test_nheww_is_told_all_the_cotas_together_with_each_gasto_once(casa, ana):
    await with_several(casa, ana)
    told_now = await told(casa, "2026-12")
    assert [one["spent"] for one in told_now["cotas"]] == ["260.00", "135.00"]
    assert told_now["cotas_together"] == {"limit": "800.00", "spent": "265.00", "left": "535.00"}
    # Of one categoria there is its cota, and nothing to put together.
    of_one = await told(casa, "2026-12", categories=["Transporte"])
    assert [one["spent"] for one in of_one["cotas"]] == ["135.00"] and "cotas_together" not in of_one
