"""Cotas that join others (#97): "Lazer" over the ones of Restaurantes and of Transporte, with a name, a limit and warnings of its
own. Over HTTP, as two phones would; the others are in test_cotas.py."""

from __future__ import annotations

import pytest

from tests.over_http import ana, bruno  # noqa: F401 - fixtures
from tests.test_cotas import (  # noqa: F401 - some are fixtures
    casa,
    change,
    cotas,
    created,
    file,
    ids,
    merge,
    phones,
    remove,
    shown,
    told,
    warned,
    with_several,
)
from tests.test_painel import behind, cents, entry, painel

# ruff: noqa: F811 - pytest's fixtures are imported, and then asked for by name


async def join(phone, name: str, limit: str, *parts: dict):
    return await phone.post("/api/cotas/join", json={"name": name, "limit": limit, "cotas": [one["id"] for one in parts]})


async def joined(phone, name: str, limit: str, *parts: dict) -> dict:
    answer = await join(phone, name, limit, *parts)
    assert answer.status_code == 200, answer.text
    return answer.json()["cotas"][-1]


async def named(phone, name: str) -> dict:
    [one] = [one for one in (await cotas(phone))["cotas"] if one["name"] == name]
    return one


async def joins(phone, month: str | None = None) -> dict[str, list[str]]:
    seen = (await painel(phone, month))["cotas"]
    return {one["name"]: one["joins"] for one in seen["each"] if one["joins"]} if seen else {}


@pytest.fixture
async def lazer(casa, ana):
    """Over two cotas, of 800 and of 500."""
    food, transport = await created(ana, "800", "Restaurantes"), await created(ana, "500", "Transporte")
    return await joined(ana, "Lazer", "1.000", food, transport)


# --- what counts ------------------------------------------------------------------------------------


async def test_a_gasto_in_two_of_its_cotas_counts_once_and_the_list_adds_up(casa, ana, bruno):
    await with_several(casa, ana)
    food, transport = (await cotas(ana))["cotas"]
    await created(ana, "100", "Mercado")
    lazer = await joined(ana, "Lazer", "700", food, transport)
    assert (lazer["name"], lazer["limit"], lazer["cotas"], lazer["categories"]) == ("Lazer", "700,00", [food["id"], transport["id"]], [])
    assert await shown(bruno) == [
        ("Restaurantes e Delivery", "260,00", "500,00", "240,00"),
        ("Transporte", "135,00", "300,00", "165,00"),
        ("Mercado", "57,00", "100,00", "43,00"),
        ("Lazer", "265,00", "700,00", "435,00"),
    ]
    assert await joins(bruno) == {"Lazer": ["Restaurantes e Delivery", "Transporte"]}
    seen = await painel(ana)
    listed = await behind(ana, "2026-12", seen["cotas"]["each"][-1]["of"])
    assert (listed["name"], listed["amount"], listed["count"]) == ("Lazer", "265,00", 6)
    signs = {"refund": -1}
    assert sum(signs.get(one["kind"], 1) * cents(one["amount"]) for one in listed["entries"]) == 26500
    # All of them together are the three that join none: 292 of 900.
    assert (seen["cotas_now"]["spent"], seen["cotas_now"]["limit"]) == ("292,00", "900,00")
    assert seen["cotas"]["outside"] is None and seen["cotas"]["in_two"] is True


async def test_that_a_gasto_is_in_two_cotas_is_said_only_when_one_is(casa, ana, lazer):
    dinner = await entry(casa, "50", category="Restaurantes")
    assert (await painel(ana))["cotas"]["in_two"] is False  # also with one that joins the two
    await file(casa, dinner, "Restaurantes", "Transporte")
    assert (await painel(ana))["cotas"]["in_two"] is True


async def test_a_cota_may_be_in_more_than_one(casa, ana, lazer):
    food, home = await named(ana, "Restaurantes"), await created(ana, "300", "Casa")
    await joined(ana, "Dia a dia", "900", food, home)
    await entry(casa, "50", category="Restaurantes")
    await entry(casa, "7", category="Casa")
    assert (await shown(ana))[-2:] == [("Lazer", "50,00", "1.000,00", "950,00"), ("Dia a dia", "57,00", "900,00", "843,00")]


# --- the form ---------------------------------------------------------------------------------------


async def test_what_the_form_refuses(casa, ana, lazer):
    food, transport = await named(ana, "Restaurantes"), await named(ana, "Transporte")
    home = await created(ana, "300", "Casa")
    for name, limit, parts, field, error in (
        ("", "10", (food, home), "name", "Dê um nome para a cota."),
        (" lázer ", "10", (food, home), "name", "Já existe uma cota com o nome Lazer."),
        ("casa", "10", (food, home), "name", "Já existe uma cota com o nome Casa."),
        ("Outra", "", (food, home), "limit", "Escreva o valor assim: 1.234,56."),
        ("Outra", "10", (), "cotas", "Escolha pelo menos duas cotas."),
        ("Outra", "10", (food, food), "cotas", "Escolha pelo menos duas cotas."),
        ("Outra", "10", (food, {"id": 99}), "cotas", "Uma das cotas não existe mais. Confira a lista."),
        ("Outra", "10", (lazer, home), "cotas", "Lazer já junta outras cotas. Escolha as que ela junta."),
    ):
        answer = await join(ana, name, limit, *parts)
        assert (answer.status_code, answer.json()) == (422, {"field": field, "error": error})
    assert len((await cotas(ana))["cotas"]) == 4
    # Its own name is no other one, and it cannot join itself.
    assert (await change(ana, lazer, name="LAZER")).status_code == 200
    lazer = await named(ana, "LAZER")
    assert (await change(ana, lazer, cotas=[food["id"], lazer["id"]])).json()["field"] == "cotas"
    # Neither becomes the other sort.
    assert (await change(ana, lazer, categories=await ids(ana, "Casa"))).status_code == 422
    for fields in ({"name": "Comida"}, {"cotas": [transport["id"], home["id"]]}):
        assert (await change(ana, food, **fields)).status_code == 422
    assert await joins(ana) == {"LAZER": ["Restaurantes", "Transporte"]}


async def test_a_cota_of_categorias_made_later_does_not_take_its_name(casa, ana, lazer):
    casa.store.add_category("Lazer")
    taken = {"field": "categories", "error": "A cota Lazer, que junta outras, já tem esse nome. Mude o nome dela antes."}
    answer = await ana.post("/api/cotas", json={"limit": "100", "categories": await ids(ana, "Lazer")})
    assert (answer.status_code, answer.json()) == (422, taken)
    home = await created(ana, "300", "Casa")
    answer = await change(ana, home, categories=await ids(ana, "Lazer"))
    assert (answer.status_code, answer.json()) == (422, taken)
    # With another categoria it is called by both.
    assert (await change(ana, home, categories=await ids(ana, "Casa", "Lazer"))).status_code == 200
    assert (await change(ana, lazer, name="Diversão")).status_code == 200
    await created(ana, "100", "Mercado")
    assert len((await cotas(ana))["cotas"]) == 5


async def test_one_that_came_to_have_its_name_still_changes(casa, ana, lazer):
    """A categoria may be renamed to anything, and its cota with it."""
    home = await created(ana, "300", "Casa")
    await casa.store.rename_category("Casa", "Lazer", None)
    assert (await change(ana, home, limit="400", categories=await ids(ana, "Lazer"))).status_code == 200


async def test_of_two_who_change_it_at_once_the_second_is_told(ana, bruno, lazer):
    assert (await change(bruno, lazer, limit="1100")).status_code == 200
    answer = await change(ana, lazer, name="Passeios")
    assert (answer.status_code, answer.json()["cota"]["limit"]) == (409, "1.100,00")
    assert (await change(ana, answer.json()["cota"], name="Passeios")).status_code == 200
    assert (await shown(bruno))[-1] == ("Passeios", "0,00", "1.100,00", "1.100,00")


# --- the months -------------------------------------------------------------------------------------


async def test_a_change_counts_from_this_month_on(casa, ana, lazer):
    await entry(casa, "50", category="Restaurantes")
    await entry(casa, "7", category="Casa")
    home = await created(ana, "300", "Casa")
    december = ("Lazer", "50,00", "1.000,00", "950,00")
    casa.pass_time(days=31)  # January
    assert (await change(ana, lazer, name="Passeios", limit="200", cotas=[home["id"], lazer["cotas"][0]])).status_code == 200
    assert (await shown(ana))[-1] == ("Passeios", "0,00", "200,00", "200,00")
    assert await joins(ana) == {"Passeios": ["Restaurantes", "Casa"]}
    assert (await shown(ana, "2026-12"))[-1] == december
    assert await joins(ana, "2026-12") == {"Lazer": ["Restaurantes", "Transporte"]}
    # Removed, it is still in the months before, and the ones it joined go on.
    await remove(ana, await named(ana, "Passeios"))
    assert [one[0] for one in await shown(ana)] == ["Restaurantes", "Transporte", "Casa"]
    assert (await shown(ana, "2026-12"))[-1] == december
    assert (await behind(ana, "2026-12", f"cota:{lazer['id']}"))["amount"] == "50,00"


async def test_one_that_is_removed_leaves_it_and_it_ends_with_the_last(casa, ana, bruno, lazer):
    await entry(casa, "50", category="Restaurantes")
    casa.pass_time(days=31)
    await entry(casa, "20", "2027-01-05", category="Restaurantes")
    await entry(casa, "30", "2027-01-05", category="Transporte")
    assert (await remove(bruno, await named(ana, "Restaurantes"))).status_code == 200
    assert (await shown(ana))[-1] == ("Lazer", "30,00", "1.000,00", "970,00")
    assert (await change(ana, lazer, limit="1")).status_code == 409  # a form that was open hears of it
    # With one left it can still be changed, but for joining fewer than two.
    left = await named(ana, "Lazer")
    assert left["changed_by"] == "Bruno"
    assert (await change(ana, left, limit="400")).status_code == 200
    left = await named(ana, "Lazer")
    assert (await change(ana, left, cotas=left["cotas"])).json()["error"] == "Escolha pelo menos duas cotas."
    answer = await remove(ana, await named(ana, "Transporte"))
    assert (answer.status_code, answer.json()["cotas"]) == (200, [])
    assert (await change(ana, left, limit="1")).status_code == 404
    assert (await shown(ana, "2026-12"))[-1] == ("Lazer", "50,00", "1.000,00", "950,00")
    assert await joins(ana, "2026-12") == {"Lazer": ["Restaurantes", "Transporte"]}


async def test_one_whose_cotas_were_made_and_removed_in_the_same_month_leaves_nothing(casa, ana, lazer):
    for name in ("Restaurantes", "Transporte"):
        assert (await remove(ana, await named(ana, name))).status_code == 200
    assert (await painel(ana))["cotas"]["each"] == []
    assert (await joined(ana, "Lazer", "10", await created(ana, "5", "Casa"), await created(ana, "5", "Saúde")))["name"] == "Lazer"


# --- when a categoria goes ----------------------------------------------------------------------------


async def test_it_follows_the_categorias_that_are_merged_or_removed(casa, ana, lazer):
    await entry(casa, "10", category="Restaurantes")
    await entry(casa, "20", category="Transporte")
    await entry(casa, "40", category="Delivery")
    # Into one that is in no cota: that takes the place.
    await merge(ana, "Restaurantes", "Delivery")
    assert (await shown(ana))[-1] == ("Lazer", "70,00", "1.000,00", "930,00")
    assert await joins(ana) == {"Lazer": ["Delivery", "Transporte"]}
    # Into one of another of its cotas: the first ends, and leaves it.
    of = {one["name"]: one["cota"] for one in (await ana.get("/api/categories")).json()["categories"]}
    assert of["Delivery"]["joined_by"] == [{"name": "Lazer", "alone": False}]
    await merge(ana, "Delivery", "Transporte")
    assert await shown(ana) == [("Transporte", "70,00", "500,00", "430,00"), ("Lazer", "70,00", "1.000,00", "930,00")]
    # Into one of a cota that is not in it: nothing is left in it, and it ends.
    await created(ana, "300", "Casa")
    of = {one["name"]: one["cota"] for one in (await ana.get("/api/categories")).json()["categories"]}
    assert of["Transporte"]["joined_by"] == [{"name": "Lazer", "alone": True}]
    await merge(ana, "Transporte", "Casa")
    assert await shown(ana) == [("Casa", "70,00", "300,00", "230,00")]


async def test_a_categoria_taken_off_the_list_takes_its_cota_out_of_it(casa, ana, lazer):
    for name, there in (("Restaurantes", {"Lazer": ["Transporte"]}), ("Transporte", {})):
        [number] = await ids(ana, name)
        assert (await ana.delete(f"/api/categories/{number}")).status_code == 200
        assert await joins(ana) == there


async def test_the_past_months_follow_each_as_it_was(casa, ana, lazer):
    await entry(casa, "10", category="Restaurantes")
    await entry(casa, "20", category="Transporte")
    await entry(casa, "40", category="Casa")
    casa.pass_time(days=31)  # January: Casa has a cota of its own from here on
    await created(ana, "300", "Casa")
    await merge(ana, "Restaurantes", "Casa")
    assert await joins(ana, "2026-12") == {"Lazer": ["Casa", "Transporte"]}
    assert (await shown(ana, "2026-12"))[-1] == ("Lazer", "70,00", "1.000,00", "930,00")
    assert await joins(ana) == {"Lazer": ["Transporte"]}


# --- who is told, and what nheww is --------------------------------------------------------------------


async def test_it_warns_as_the_others_do(casa, phones):
    ana, hers, his = phones
    lazer = await joined(ana, "Lazer", "100", await created(ana, "800", "Restaurantes"), await created(ana, "500", "Transporte"))
    dinner = await entry(casa, "45", category="Restaurantes")
    await file(casa, dinner, "Restaurantes", "Transporte")
    await casa.notify()
    assert warned(his) == []  # 45 of 100: once, and not 90
    await entry(casa, "40", category="Transporte")
    await casa.notify()
    near = "A cota Lazer está perto do limite: restam R$ 15,00 de R$ 100,00."
    assert warned(hers) == warned(his) == [near]
    await entry(casa, "20", category="Restaurantes")
    await casa.notify()
    assert warned(his) == [near, "A cota Lazer passou do limite: R$ 105,00 de R$ 100,00."]
    # What a person does to it tells nobody.
    await change(ana, lazer, limit="110")
    await casa.notify()
    assert len(warned(his)) == 2


async def test_nheww_is_told_its_limit_its_use_and_what_is_left(casa, ana, lazer):
    dinner = await entry(casa, "60", category="Restaurantes")
    await file(casa, dinner, "Restaurantes", "Transporte")
    lazer = {"name": "Lazer", "joins": ["Restaurantes", "Transporte"], "limit": "1000.00", "spent": "60.00", "left": "940.00"}
    seen = await told(casa, "2026-12")
    assert seen["cotas"][-1] == lazer and len(seen["cotas"]) == 3
    assert seen["cotas_together"] == {"limit": "1300.00", "spent": "60.00", "left": "1240.00"}
    # Asked about one categoria: its cota, and the one that joins it.
    of_one = await told(casa, "2026-12", categories=["Transporte"])
    assert [one.get("name") for one in of_one["cotas"]] == [None, "Lazer"] and "cotas_together" not in of_one
    assert (await told(casa, "2026-12", categories=["Mercado"]))["cotas"] == []
