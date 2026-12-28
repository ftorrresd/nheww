"""The list of categorias (#23): what a new casa starts with, how the two people change it, and that
nheww uses nothing that is not on it. Over HTTP, as two phones would, with a scripted model."""

from __future__ import annotations

import re
from pathlib import Path

import pytest

from nheww import categories
from nheww.conversa import StoredConversa
from nheww.models import Device
from tests.helpers import ANA, FakeLLM, excluded, say, use
from tests.phones import PASSWORD, Casa, write

START = [
    "Mercado", "Restaurantes", "Delivery", "Casa", "Contas", "Transporte", "Saúde", "Educação",
    "Diversão com a criança", "Assinaturas", "Outros",
]  # fmt: skip


@pytest.fixture
async def casa(tmp_path):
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
    answer = await phone.get("/api/categories")
    assert answer.status_code == 200, answer.text
    return answer.json()["categories"]


async def names(phone) -> list[str]:
    return [one["name"] for one in await listed(phone)]


async def number(phone, name: str) -> int:
    [found] = [one["id"] for one in await listed(phone) if one["name"] == name]
    return found


# --- the list, and changing it ----------------------------------------------------------------------


async def test_a_new_casa_starts_with_a_short_list_that_says_what_belongs_where(casa, ana):
    assert await names(ana) == START
    for one in await listed(ana):
        assert one["description"] and one["entries"] == one["others"] == 0
    # It is the casa's from then on: a start of the program adds nothing.
    await casa.restart()
    assert await names(ana) == START


async def entry(casa, category: str, amount: int = 45, counterparty: str = "Sabor Mineiro", person: int = 1, **more) -> int:
    """A lançamento, and its line in the conversa. -> its number."""
    of, _, _ = await casa.store.resolve_category(category)
    made = await casa.store.insert_transaction(
        kind="expense", amount=amount, currency="BRL", occurred_at=casa.now, input_at=casa.now, description="Almoço",
        counterparty=counterparty, method="pix", user_id=person, category_id=of, created_by=person, **more,
    )  # fmt: skip
    await StoredConversa(casa.store).show_entry(made["id"], "registrado", person=person)
    return made["id"]


async def add(phone, name: str, description: str = ""):
    return await phone.post("/api/categories", json={"name": name, "description": description})


async def merge(phone, name: str, into: str, seen: int | None = None):
    [old] = [one for one in await listed(phone) if one["name"] == name]
    seen = old["entries"] + old["others"] if seen is None else seen
    return await phone.post(f"/api/categories/{old['id']}/merge", json={"into": await number(phone, into), "seen": seen})


async def items(phone) -> list[dict]:
    return (await phone.get("/api/conversa")).json()["items"]


async def lines(phone) -> list[tuple]:
    """The lançamentos in the conversa, by number, and the categoria each says."""
    return [(one["entry"]["number"], one["entry"]["category"]) for one in await items(phone) if one["entry"]]


async def test_either_person_adds_one_and_the_other_can_choose_it(casa, ana, bruno):
    answer = await add(bruno, "  Bicho   de estimação ", "Ração, veterinário")
    assert answer.status_code == 200
    [made] = [one for one in answer.json()["categories"] if one["name"] == "Bicho de estimação"]
    assert made["description"] == "Ração, veterinário"
    assert "Bicho de estimação" in (await ana.get("/api/choices")).json()["categories"]


@pytest.mark.parametrize("name", ["saude", "SAÚDE", " Saúde "])
async def test_names_that_differ_in_accents_or_capitals_are_the_same_categoria(casa, ana, name):
    answer = await add(ana, name)
    assert (answer.status_code, answer.json()) == (422, {"field": "name", "error": "Já existe a categoria Saúde."})
    casa_, outros = await number(ana, "Casa"), await number(ana, "Outros")
    clash = await ana.patch(f"/api/categories/{casa_}", json={"name": name, "description": ""})
    assert clash.status_code == 422 and "junte as duas" in clash.json()["error"]
    assert await names(ana) == START
    # Its own name written another way is no clash.
    assert (await ana.patch(f"/api/categories/{outros}", json={"name": "OUTROS", "description": ""})).status_code == 200
    assert (await names(ana))[-1] == "OUTROS"


@pytest.mark.parametrize("name", ["", "  ", "\u0301"])
async def test_a_categoria_has_a_name(ana, name):
    assert (await add(ana, name)).json() == {"field": "name", "error": "Dê um nome para a categoria."}
    assert await names(ana) == START


async def test_a_new_name_shows_everywhere(casa, ana, bruno):
    lunch = await entry(casa, "Mercado")
    await casa.store.update_transaction(lunch, {"category": "Restaurantes"}, by=1)
    before = casa.db.ledger
    answer = await bruno.patch(f"/api/categories/{await number(bruno, 'Restaurantes')}", json={"name": "Comer fora", "description": "Bar e restaurante"})
    assert answer.status_code == 200
    assert (await listed(ana))[0] | {"id": 0} == {"id": 0, "name": "Comer fora", "description": "Bar e restaurante", "entries": 1, "others": 0, "fixos": 0, "cota": None}
    assert await lines(ana) == [(lunch, "Comer fora")]
    [_, corrected] = (await ana.get(f"/api/entries/{lunch}")).json()["history"]
    assert corrected["changes"] == [{"what": "Categoria", "before": "Mercado", "after": "Comer fora"}]
    assert (await ana.get("/api/painel")).json()["categories"][0]["name"] == "Comer fora"
    assert casa.db.ledger > before  # which is how the other device knows
    # Whoever still says the old name, a memory note of nheww's or a form that was open, finds it.
    assert casa.store.find_category("restaurantes")["name"] == "Comer fora"


# --- merging, and taking one off --------------------------------------------------------------------


async def test_merging_moves_everything_and_leaves_one(casa, ana, bruno):
    kept, moved = await entry(casa, "Restaurantes"), await entry(casa, "Delivery", 60, "Zebra Azul")
    corrected = await entry(casa, "Delivery", 70, "Zebra Azul")
    await casa.store.update_transaction(corrected, {"category": "Restaurantes"}, by=1)
    await casa.store.update_transaction(corrected, {"category": "Mercado"}, by=1)
    gone = await entry(casa, "Delivery", 80, "Zebra Azul")
    await excluded(casa.store, gone)
    casa.llm.queue(use(("ask_question", {"question": "Foi para a casa?", "options": ["Delivery", "Restaurantes"], "entry": {"kind": "expense", "amount": 33, "category": "Delivery"}})))
    await write(bruno, "paguei 33", "a")
    await casa.engine.idle()
    [delivery] = [one for one in await listed(ana) if one["name"] == "Delivery"]
    assert (delivery["entries"], delivery["others"]) == (1, 2)

    answer = await merge(ana, "Delivery", "Restaurantes")
    assert answer.status_code == 200
    assert "Delivery" not in [one["name"] for one in answer.json()["categories"]]
    [left] = [one for one in await listed(ana) if one["name"] == "Restaurantes"]
    assert (left["entries"], left["others"]) == (2, 2)
    assert await lines(bruno) == [(kept, "Restaurantes"), (moved, "Restaurantes"), (corrected, "Mercado"), (gone, "Restaurantes")]
    asked = (await items(bruno))[-1]
    assert asked["pending"]["category"] == "Restaurantes" and asked["question"]["options"] == ["Restaurantes", "Restaurantes"]
    # The history says the name there is, and not that something went from it to itself.
    history = (await ana.get(f"/api/entries/{corrected}")).json()["history"]
    assert [one["changes"] for one in history] == [[], [], [{"what": "Categoria", "before": "Restaurantes", "after": "Mercado"}]]
    # What nheww knows of who is usually paid for what followed too.
    [habit] = [one for one in await casa.store.counterparty_habits() if one["name"] == "Zebra Azul"]
    assert {use["category"] for use in habit["uses"]} == {"Restaurantes", "Mercado"}
    await bruno.post(f"/api/entries/{gone}/restore")
    assert (gone, "Restaurantes") in await lines(bruno)
    assert casa.store.find_category("DELIVERY")["name"] == "Restaurantes"


async def test_what_a_name_led_to_follows_a_second_merge_until_somebody_uses_the_name_again(casa, ana):
    await merge(ana, "Delivery", "Restaurantes")
    await merge(ana, "Restaurantes", "Mercado")
    assert casa.store.find_category("delivery")["name"] == "Mercado"
    assert (await add(ana, "Delivery")).status_code == 200
    assert casa.store.find_category("delivery")["name"] == "Delivery"


async def test_nothing_moves_when_it_is_not_what_the_person_was_told(casa, ana):
    await entry(casa, "Delivery")
    answer = await merge(ana, "Delivery", "Restaurantes", seen=0)
    assert answer.status_code == 409 and "Confira de novo" in answer.json()["error"]
    assert await lines(ana) == [(1, "Delivery")]


async def test_merging_again_when_the_answer_was_lost_does_nothing_more(casa, ana):
    await entry(casa, "Delivery")
    delivery, food, market = [await number(ana, name) for name in ("Delivery", "Restaurantes", "Mercado")]
    first, again = [await ana.post(f"/api/categories/{delivery}/merge", json={"into": food, "seen": 1}) for _ in range(2)]
    assert (first.status_code, again.status_code) == (200, 404)
    assert (await ana.post(f"/api/categories/{market}/merge", json={"into": delivery, "seen": 0})).status_code == 404
    assert (await ana.post(f"/api/categories/{market}/merge", json={"into": market, "seen": 0})).status_code == 422
    assert await lines(ana) == [(1, "Restaurantes")] and "Mercado" in await names(ana)


async def test_a_stop_at_any_point_of_a_merge_leaves_all_of_it_or_none(casa, ana):
    await entry(casa, "Delivery")
    await casa.store.update_transaction(1, {"category": "Mercado"}, by=1)
    await casa.store.update_transaction(1, {"category": "Delivery"}, by=1)
    await casa.store.offer_merge(await number(ana, "Delivery"), await number(ana, "Restaurantes"), user_id=1)
    whole = "\n".join(casa.db.conn.iterdump())
    delivery, food = await number(ana, "Delivery"), await number(ana, "Restaurantes")
    device = Device(1, ANA, "Chrome no Android", casa.now, casa.now)
    run, ran = casa.db.run, 0

    class Stopped(BaseException):
        pass

    for stop in range(1, 50):
        left = stop

        def failing(sql, *args):
            nonlocal left
            left -= 1
            if left == 0:
                raise Stopped
            return run(sql, *args)

        casa.db.run = failing
        try:
            categories.merge(casa.store, delivery, food, device, 1)
            break
        except Stopped:
            ran += 1
        finally:
            casa.db.run = run
        assert "\n".join(casa.db.conn.iterdump()) == whole
    assert ran > 5 and await lines(ana) == [(1, "Restaurantes")]


async def test_one_in_use_leaves_only_with_a_place_for_what_it_has(casa, ana):
    await entry(casa, "Delivery")
    await excluded(casa.store, await entry(casa, "Saúde"))
    for name in ("Delivery", "Saúde"):
        assert (await ana.delete(f"/api/categories/{await number(ana, name)}")).status_code == 409
    unused = await number(ana, "Assinaturas")
    assert (await ana.delete(f"/api/categories/{unused}")).status_code == 200
    assert (await ana.delete(f"/api/categories/{unused}")).status_code == 404
    assert sorted(await names(ana)) == sorted(set(START) - {"Assinaturas"})


async def test_only_a_device_that_is_logged_in_reaches_the_list(casa):
    stranger = casa.phone()
    asked = [("GET", "", None), ("POST", "", {"name": "X", "description": ""}), ("DELETE", "/1", None), ("POST", "/1/merge", {"into": 2, "seen": 0})]
    for method, where, body in asked:
        assert (await stranger.request(method, f"/api/categories{where}", json=body)).status_code == 401


def test_nothing_that_runs_the_model_knows_how_to_merge():
    source = Path(categories.__file__).parent
    knows = {str(file.relative_to(source)) for file in source.rglob("*.py") if re.search(r"^\s*(from|import) .*\bcategories\b", file.read_text(), re.M)}
    assert knows == {"web/categories.py", "web/app.py"}
    deletes = {file.stem for file in source.rglob("*.py") if "DELETE FROM categories" in file.read_text()}
    assert deletes == {"categories"}


# --- what nheww may use -----------------------------------------------------------------------------

KIBBLE = {"kind": "expense", "amount": 80, "counterparty": "Zebra Azul", "method": "pix"}
ASK_WHERE_IT_GOES = ("ask_question", {
    "question": "Em qual categoria fica a ração?", "options": ["Mercado", "Casa"], "new_category": "Animais", "entry": KIBBLE | {"description": "Ração"},
})  # fmt: skip
FOOD = KIBBLE | {"description": "Ração", "category": "Animais", "category_description": "Ração e veterinário"}


async def tell(casa, phone, text: str, key: str, *turns, route: str | None = None) -> None:
    if route:
        casa.llm.route(route)
    casa.llm.queue(*turns)
    answer = await write(phone, text, key)
    assert answer.status_code == 201, answer.text
    await casa.engine.idle()


async def test_what_fits_nowhere_waits_and_nheww_adds_nothing_by_itself(casa, ana):
    await tell(casa, ana, "@nheww 80 de ração na Zebra Azul, pix", "a", use(("record_transaction", FOOD)), use(ASK_WHERE_IT_GOES))
    [refused] = casa.llm.tool_results()
    assert "not on the list" in refused["error"] and all(name in refused["error"] for name in START)
    asked = (await items(ana))[-1]
    assert asked["question"]["options"] == ["Mercado", "Casa", "Criar a categoria Animais"]
    assert (asked["pending"]["counterparty"], asked["pending"]["category"]) == ("Zebra Azul", None)
    assert await names(ana) == START and await casa.store.find_transactions() == []


@pytest.mark.parametrize("who", ["Ana", "Bruno"])
async def test_the_answer_with_the_new_one_creates_it_whoever_answers(casa, ana, bruno, who):
    await tell(casa, ana, "@nheww 80 de ração na Zebra Azul, pix", "a", use(ASK_WHERE_IT_GOES))
    asked = (await items(ana))[-1]
    casa.llm.queue(use(("record_transaction", FOOD)), say("-"))
    phone = ana if who == "Ana" else bruno
    assert (await phone.post("/api/conversa/answer", json={"question": asked["question"]["id"], "option": 2})).status_code == 200
    await casa.engine.idle()
    [made] = [one for one in await listed(ana) if one["name"] == "Animais"]
    assert (made["description"], made["entries"]) == ("Ração e veterinário", 1)
    [_, line, told] = await items(ana)
    assert line["id"] == asked["id"] and line["entry"]["category"] == "Animais"
    assert told["text"] == "✅ Categoria Animais criada"  # the list is everyone's
    # From then on it is one of the list.
    await tell(casa, ana, "@nheww mais 30 de ração na Zebra Azul, pix", "b", use(("record_transaction", FOOD | {"amount": 30})), say("✅ Registrei a ração, Ana."))
    assert [one["name"] for one in await listed(ana)].count("Animais") == 1


async def test_answering_with_one_of_the_list_creates_nothing(casa, ana):
    await tell(casa, ana, "@nheww 80 de ração na Zebra Azul, pix", "a", use(ASK_WHERE_IT_GOES))
    asked = (await items(ana))[-1]
    casa.llm.queue(use(("record_transaction", FOOD | {"category": "casa"})), say("-"))
    await ana.post("/api/conversa/answer", json={"question": asked["question"]["id"], "option": 1})
    await casa.engine.idle()
    assert (await items(ana))[-1]["entry"]["category"] == "Casa" and sorted(await names(ana)) == sorted(START)


@pytest.mark.parametrize(
    ("text", "category", "created"),
    [
        ("@nheww 80 na Zebra Azul no pix, categoria bichos de casa", "Bichos de casa", True),
        ("@nheww 80 de ração na Zebra Azul, pix", "Ração", False),  # said, and not as a categoria
        ("@nheww 80 na Zebra Azul no pix, em qual categoria fica?", "Animais", False),
    ],
)
async def test_a_person_may_name_a_new_one_themselves(casa, ana, text, category, created):
    await tell(casa, ana, text, "a", use(("record_transaction", FOOD | {"category": category})), say("-"))
    assert (category in await names(ana)) is created
    assert len(await casa.store.find_transactions()) == created


async def test_a_correction_is_held_to_the_list_too(casa, ana):
    await entry(casa, "Casa")
    to = lambda name: use(("update_transaction", {"transaction_id": 1, "category": name}))  # noqa: E731
    await tell(casa, ana, "@nheww isso foi ração", "a", to("Animais"), say("Em qual fica?"))
    assert casa.llm.tool_results()[0]["ok"] is False and await lines(ana) == [(1, "Casa")]
    await tell(casa, ana, "@nheww põe o almoço na categoria animais", "b", to("Animais"), say("✅ Mudei a categoria, Ana."))
    assert (await lines(ana))[-1] == (1, "Animais") and (await items(ana))[-1]["text"] == "✅ Categoria Animais criada"


async def test_only_an_expense_needs_a_categoria(casa, ana):
    income = {"kind": "income", "amount": 3200, "description": "Salário", "counterparty": "Horizonte Azul", "method": "ted"}
    nowhere = {key: value for key, value in FOOD.items() if key != "category"}
    await tell(casa, ana, "@nheww caiu o salário, e 80 de ração", "a", use(("record_transaction", income), ("record_transaction", nowhere)), say("✅ Registrei o salário, Ana."))
    assert [result["ok"] for result in casa.llm.tool_results()] == [True, False]
    assert await lines(ana) == [(1, None)]
    # It is one no more once it is said to be an expense.
    await tell(casa, ana, "@nheww isso foi um gasto", "b", use(("update_transaction", {"transaction_id": 1, "kind": "expense"})), say("Em qual categoria?"))
    assert casa.llm.tool_results()[0]["ok"] is False


# --- asked to merge ---------------------------------------------------------------------------------


async def test_asked_to_merge_nheww_only_places_the_button(casa, ana, bruno):
    await entry(casa, "Delivery")
    offer = ("offer_merge", {"category": "delivery", "into": "Restaurantes"})
    await tell(casa, ana, "@nheww junta delivery com restaurantes", "a", use(offer), say("Confirme abaixo, Ana."))
    offered = (await items(bruno))[-1]
    assert offered["text"] == "Juntar Delivery com Restaurantes? Fica tudo em Restaurantes." and offered["author"] is None
    assert offered["merge"] == {"source": await number(ana, "Delivery"), "into": await number(ana, "Restaurantes")}
    # Saying yes to nheww is not the confirmation.
    await tell(casa, ana, "@nheww sim, pode juntar", "b", use(offer), say("Confirme no botão, Ana."))
    assert await lines(ana) == [(1, "Delivery")] and "Delivery" in await names(ana)
    # A new name shows on the button that waits, and pressing one is answered on all of them.
    await ana.patch(f"/api/categories/{offered['merge']['into']}", json={"name": "Comer fora", "description": ""})
    assert (await items(bruno))[-1]["text"] == "Juntar Delivery com Comer fora? Fica tudo em Comer fora."
    assert (await merge(bruno, "Delivery", "Comer fora")).status_code == 200
    ended = [one for one in await items(ana) if one["text"] == "Bruno juntou Delivery com Comer fora. Ficou tudo em Comer fora."]
    assert len(ended) == 2 and all(one["merge"] is None for one in ended)
    assert await lines(ana) == [(1, "Comer fora")]


async def test_a_button_for_one_that_is_gone_says_so(casa, ana):
    await casa.store.offer_merge(await number(ana, "Delivery"), await number(ana, "Outros"), user_id=1)
    await ana.delete(f"/api/categories/{await number(ana, 'Outros')}")
    [offered] = await items(ana)
    assert (offered["text"], offered["merge"]) == ("Ana removeu a categoria Outros.", None)


async def test_what_cannot_be_merged_is_not_offered(casa, ana):
    offers = [("offer_merge", {"category": one, "into": other}) for one, other in (("Lanches", "Casa"), ("Casa", "CASA"))]
    await tell(casa, ana, "@nheww junta", "a", use(*offers), say("Não encontrei essas categorias, Ana."))
    assert [result["ok"] for result in casa.llm.tool_results()] == [False, False]
    assert all(one["merge"] is None for one in await items(ana))


async def test_a_button_the_model_says_nothing_of_is_explained(casa, ana):
    await tell(casa, ana, "@nheww junta casa com contas", "a", use(("offer_merge", {"category": "Casa", "into": "Contas"})), say(""))
    assert [one["text"] for one in await items(ana)][1:] == ["Para juntar, toque em Juntar e confirme.", "Juntar Casa com Contas? Fica tudo em Contas."]
