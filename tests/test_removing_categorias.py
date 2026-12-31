"""Taking a categoria off the list when a lançamento may have several (#95): what has another only loses it, and people
are asked where the rest goes only when there is some. Merging is in test_categories.py, and what follows a merge
too; here it is only what had both."""

# ruff: noqa: F811 - pytest's fixtures are imported, and then asked for by name

from __future__ import annotations

import pytest

from nheww import categories, removing
from nheww.models import Device
from tests.helpers import ANA, excluded, say, use
from tests.over_http import ana, bruno, casa  # noqa: F401 - fixtures
from tests.phones import write
from tests.test_adding import sent
from tests.test_categories import NONE, entry, items, listed, merge, names, number, tell
from tests.test_entries import corrected, opened
from tests.test_fixos import RENT, make
from tests.test_fixos import listed as fixos_listed

NOTHING = {"lose": NONE, "need": NONE}


async def filed(casa, *its: str, kind: str = "expense", **more) -> int:
    """A lançamento with these categorias, and its line in the conversa."""
    made = await entry(casa, its[0] if its else "Outros", **more)
    await casa.store.update_transaction(made, {"kind": kind, "categories": list(its)})
    return made


async def leaving_of(phone, name: str) -> dict:
    [found] = [one["leaving"] for one in await listed(phone) if one["name"] == name]
    return found


async def remove(phone, name: str, into: str | None = None, seen: dict | None = None):
    given = {"seen": seen or await leaving_of(phone, name), "into": into and await number(phone, into)}
    return await phone.post(f"/api/categories/{await number(phone, name)}/remove", json=given)


async def its(phone, one: int) -> list[str]:
    return (await opened(phone, one))["entry"]["categories"]


async def test_what_has_another_only_loses_it_and_the_rest_goes_where_the_person_says(casa, ana, bruno):
    both, back, alone, income, other = [
        await filed(casa, "Restaurantes", "Delivery"),
        await filed(casa, "Delivery", kind="refund"),
        await filed(casa, "Delivery"),
        await filed(casa, "Delivery", kind="income"),
        await filed(casa, "Delivery", "Mercado", "Casa"),
    ]
    gone, gone_with_two = await filed(casa, "Delivery"), await filed(casa, "Delivery", "Saúde")
    for one in (gone, gone_with_two):
        await excluded(casa.store, one)
    assert await leaving_of(ana, "Delivery") == {"lose": {"entries": 3, "others": 1, "fixos": 0}, "need": {"entries": 2, "others": 1, "fixos": 0}}

    nowhere = await remove(ana, "Delivery")
    assert (nowhere.status_code, nowhere.json()["error"]) == (422, "Escolha para onde vai o que ficaria sem categoria.")
    assert (await remove(ana, "Delivery", "Delivery")).status_code == 422
    assert await its(ana, alone) == ["Delivery"]

    answer = await remove(ana, "Delivery", "Casa")
    assert answer.status_code == 200, answer.text
    assert "Delivery" not in [one["name"] for one in answer.json()["categories"]]
    assert [await its(bruno, one) for one in (both, back, alone, income, other)] == [["Restaurantes"], ["Casa"], ["Casa"], [], ["Mercado", "Casa"]]
    for one in (gone, gone_with_two):
        await ana.post(f"/api/entries/{one}/restore")
    assert [await its(ana, one) for one in (gone, gone_with_two)] == [["Casa"], ["Saúde"]]
    assert casa.store.find_category("delivery")["name"] == "Casa"  # the old name leads where they went
    assert (await remove(ana, "Restaurantes", "Casa", NOTHING)).status_code in (409, 422)


async def test_nobody_is_asked_when_nothing_needs_another(casa, ana):
    dinner, income = await filed(casa, "Restaurantes", "Delivery"), await filed(casa, "Delivery", kind="income")
    assert (await leaving_of(ana, "Delivery"))["need"] == NONE
    assert (await remove(ana, "Delivery", "Casa")).status_code == 422  # and nothing goes anywhere
    assert (await remove(ana, "Delivery")).status_code == 200
    assert [await its(ana, one) for one in (dinner, income)] == [["Restaurantes"], []]
    assert casa.store.find_category("Delivery") is None
    # One that nothing has.
    assert (await remove(ana, "Assinaturas")).status_code == 200


async def test_with_other_numbers_by_then_nothing_is_done(casa, ana, bruno):
    dinner = await filed(casa, "Restaurantes", "Delivery")
    seen = await leaving_of(ana, "Delivery")
    # As many as before, but this one needs another now.
    await casa.store.update_transaction(dinner, {"categories": ["Delivery"]})
    for into in (None, "Casa"):
        answer = await remove(ana, "Delivery", into, seen)
        assert answer.status_code == 409 and "Confira de novo" in answer.json()["error"]
    assert await its(ana, dinner) == ["Delivery"]
    # The app of before takes off only what nothing has.
    assert (await ana.delete(f"/api/categories/{await number(ana, 'Delivery')}")).status_code == 409
    assert (await remove(ana, "Delivery", "Casa")).status_code == 200
    delivery = 3
    assert (await bruno.post(f"/api/categories/{delivery}/remove", json={"seen": NOTHING, "into": None})).status_code == 404


async def test_a_purchase_in_parcelas_is_one_and_needs_another_if_one_of_them_does(casa, ana):
    first = await entry(casa, "Delivery", 300, installments=3)
    parcelas = [one["id"] for one in await casa.store.parcelas(first)]
    await casa.store.update_transaction(parcelas[1], {"categories": ["Delivery", "Casa"]})
    assert await leaving_of(ana, "Delivery") == NOTHING | {"need": NONE | {"entries": 1}}
    assert (await remove(ana, "Delivery", "Mercado")).status_code == 200
    assert [one["categories"] for one in await casa.store.parcelas(first)] == [["Mercado"], ["Casa"], ["Mercado"]]


async def test_fixos_of_every_month_and_the_buttons_follow(casa, ana):
    for name, its_own in (("Aluguel", ["Casa", "Contas"]), ("Luz", ["Contas"])):
        fixo = {key: value for key, value in RENT.items() if key != "category"} | {"name": name, "categories": its_own}
        await make(ana, fixo)
    offer = {"name": "Academia", "kind": "expense", "counterparty": "Academia Lua", "category": "Contas", "day": 10, "amount": 90}
    await tell(casa, ana, "@nheww todo mês 90 de academia, em contas", "a", use(("save_fixo", offer)), say("É só confirmar no botão abaixo, Ana."))
    assert await leaving_of(ana, "Contas") == {"lose": NONE | {"fixos": 1}, "need": NONE | {"fixos": 1}}
    assert (await remove(ana, "Contas", "Outros")).status_code == 200
    assert {one["name"]: one["categories"] for one in await fixos_listed(ana)} == {"Aluguel": ["Casa"], "Luz": ["Outros"]}
    offered = (await items(ana))[-1]
    assert "em Outros" in offered["text"] and offered["fixo"]
    # A merge says the new name on the button too, and with nothing left to give the fixo it goes.
    await merge(ana, "Outros", "Saúde", seen=1)
    assert "em Saúde" in (await items(ana))[-1]["text"]
    fixo = [one for one in await fixos_listed(ana) if one["name"] == "Luz"][0]
    assert fixo["categories"] == ["Saúde"]


async def test_a_button_for_a_fixo_goes_with_its_only_categoria(casa, ana):
    offer = {"name": "Academia", "kind": "expense", "counterparty": "Academia Lua", "category": "Saúde", "day": 10, "amount": 90}
    await tell(casa, ana, "@nheww todo mês 90 de academia, em saúde", "a", use(("save_fixo", offer)), say("É só confirmar no botão abaixo, Ana."))
    assert (await remove(ana, "Saúde")).status_code == 200
    offered = (await items(ana))[-1]
    assert (offered["text"], offered["fixo"]) == ("Ana removeu a categoria Saúde. O fixo Academia não foi criado.", None)


@pytest.mark.parametrize("kind", ["expense", "income"])
async def test_what_waits_and_its_question_follow(casa, ana, kind):
    asked = {"question": "De que foi?", "options": ["Delivery", "Mercado"], "entry": {"kind": kind, "amount": 33, "category": "Delivery"}}
    casa.llm.queue(use(("ask_question", asked)))
    await write(ana, "33 ontem", "a")
    await casa.engine.idle()
    needs = kind == "expense"
    assert await leaving_of(ana, "Delivery") == NOTHING | {"need" if needs else "lose": NONE | {"others": 1}}
    assert (await remove(ana, "Delivery", "Casa" if needs else None)).status_code == 200
    waits = (await items(ana))[-1]
    assert waits["pending"]["category"] == ("Casa" if needs else None)
    assert waits["question"]["options"] == (["Casa", "Mercado"] if needs else ["Delivery", "Mercado"])


async def test_the_history_says_the_new_name_only_of_what_went_there(casa, ana):
    moved, stays = await entry(casa, "Mercado"), await entry(casa, "Mercado")
    await casa.store.update_transaction(moved, {"categories": ["Delivery"]}, by=1)
    await casa.store.update_transaction(stays, {"categories": ["Mercado", "Delivery"]}, by=1)
    assert (await remove(ana, "Delivery", "Casa")).status_code == 200

    async def said(one: int) -> list[str]:
        return [change["after"] for done in (await opened(ana, one))["history"] for change in done["changes"]]

    before = [change["before"] for done in (await opened(ana, moved))["history"] for change in done["changes"]]
    assert (before, await said(moved)) == (["Mercado"], ["Casa"])
    assert "Casa" not in " ".join(filter(None, await said(stays)))


async def test_its_cota_follows(casa, ana):
    await filed(casa, "Restaurantes", "Delivery", amount=50)
    await filed(casa, "Delivery", amount=20)
    ids = {one["name"]: one["id"] for one in await listed(ana)}
    for name in ("Restaurantes", "Delivery"):
        assert (await ana.post("/api/cotas", json={"limit": "100", "categories": [ids[name]]})).status_code == 200
    assert (await remove(ana, "Delivery", "Casa")).status_code == 200
    cotas = (await ana.get("/api/painel?period=2026-12")).json()["cotas"]["each"]
    assert {one["name"]: one["spent"] for one in cotas} == {"Restaurantes": "50,00", "Casa": "20,00"}
    # Without anything to go elsewhere it ends.
    await filed(casa, "Restaurantes", "Mercado", amount=5)
    assert (await remove(ana, "Restaurantes", "Casa")).status_code == 200
    cotas = (await ana.get("/api/painel?period=2026-12")).json()["cotas"]["each"]
    assert {one["name"]: one["spent"] for one in cotas} == {"Casa": "70,00"}


async def test_merging_leaves_one_that_had_both_with_it_once(casa, ana):
    dinner = await filed(casa, "Restaurantes", "Casa", "Delivery")
    assert (await merge(ana, "Delivery", "Restaurantes")).status_code == 200
    assert await its(ana, dinner) == ["Restaurantes", "Casa"]


async def test_a_stop_at_any_point_leaves_all_of_it_or_none(casa, ana):
    await filed(casa, "Restaurantes", "Delivery")
    await filed(casa, "Delivery")
    ids = {one["name"]: one["id"] for one in await listed(ana)}
    await ana.post("/api/cotas", json={"limit": "100", "categories": [ids["Delivery"]]})
    whole = "\n".join(casa.db.conn.iterdump())
    device = Device(1, ANA, "Chrome no Android", casa.now, casa.now)
    seen = removing.of_each(casa.db)[ids["Delivery"]]
    run, rows = casa.db.run, casa.db.rows

    class Stopped(BaseException):
        pass

    for stop in range(1, 300):
        left = stop

        def failing(do, left_to=stop):
            def done(sql, *args):
                nonlocal left
                left -= 1
                if left == 0:
                    raise Stopped
                return do(sql, *args)

            return done

        casa.db.run, casa.db.rows = failing(run), failing(rows)
        try:
            categories.remove(casa.store, ids["Delivery"], device, seen, ids["Casa"])
            break
        except Stopped:
            pass
        finally:
            casa.db.run, casa.db.rows = run, rows
        assert "\n".join(casa.db.conn.iterdump()) == whole
    assert stop > 20 and "Delivery" not in await names(ana)
    assert await its(ana, 1) == ["Restaurantes"] and await its(ana, 2) == ["Casa"]


# --- a form that was open meanwhile ------------------------------------------------------------------------

LOST = {"field": "categories", "error": "A categoria Delivery não existe mais. Escolha outra."}


async def test_a_form_that_was_open_does_not_bring_it_back(casa, ana, bruno):
    lunch = await filed(casa, "Restaurantes", "Delivery")
    assert (await remove(bruno, "Delivery")).status_code == 200
    now = (await opened(ana, lunch))["entry"]
    for answer in (
        await corrected(ana, now, categories=["Restaurantes", "Delivery"], new_categories=[]),
        await corrected(ana, now, categories=["Delivery", "Viagem"], new_categories=["Viagem"]),
        await sent(ana, categories=["Delivery"], new_categories=[]),
    ):
        assert (answer.status_code, answer.json()) == (422, LOST)
    assert "Delivery" not in await names(ana) and "Viagem" not in await names(ana)
    assert await its(ana, lunch) == ["Restaurantes"]


async def test_one_that_a_person_wrote_in_the_form_is_new_whatever_was_there_before(casa, ana, bruno):
    lunch = await filed(casa, "Restaurantes", "Delivery")
    assert (await remove(bruno, "Delivery")).status_code == 200
    now = (await opened(ana, lunch))["entry"]
    assert (await corrected(ana, now, categories=["Restaurantes", "delivery"], new_categories=["delivery"])).status_code == 200
    assert (await sent(ana, amount="12", categories=["Viagem"], new_categories=["Viagem"])).status_code == 201
    assert await its(ana, lunch) == ["Restaurantes", "delivery"] and "Viagem" in await names(ana)


async def test_in_a_form_that_was_open_a_merged_one_is_the_one_it_went_to(casa, ana, bruno):
    lunch = await filed(casa, "Casa")
    assert (await merge(bruno, "Delivery", "Restaurantes")).status_code == 200
    now = (await opened(ana, lunch))["entry"]
    assert (await corrected(ana, now, categories=["Delivery", "Restaurantes"], new_categories=[])).status_code == 200
    assert await its(ana, lunch) == ["Restaurantes"] and "Delivery" not in await names(ana)
