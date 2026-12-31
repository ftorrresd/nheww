"""Several categorias in the conversa (#94): nheww chooses one by itself, and adds others only when a message, an answer or a memória
names them; adding, taking away and replacing are told apart; and it answers for one, for two at once and for each. Over HTTP, with a
scripted model that does what its test says, also what it should not."""

from __future__ import annotations

import pytest

from tests.helpers import FakeLLM, excluded, is_new, say, use
from tests.over_http import ana, bruno, with_people  # noqa: F401 - fixtures
from tests.phones import Casa, write
from tests.test_conferencias import begin, conta, give
from tests.test_correcting import says
from tests.test_fixos import OFFER, listed, make, take

# ruff: noqa: F811 - pytest's fixtures are imported, and then asked for by name

DINNER = {"kind": "expense", "amount": 100, "description": "Jantar", "counterparty": "Sabor Mineiro", "category": "Restaurantes", "method": "pix"}
BOTH = DINNER | {"more_categories": ["Viagem"]}


@pytest.fixture
async def casa(tmp_path):
    casa = Casa(tmp_path / "nheww.db")
    casa.llm = FakeLLM()
    await with_people(casa)
    for name in ("Viagem", "Presentes", "Viagem ao Chile"):
        casa.store.add_category(name)
    yield casa
    await casa.stop()


async def told(casa, phone, text: str, *turns) -> dict:
    """A message, and what the model does with it. -> what the last tool said."""
    casa.llm.queue(*turns)
    casa.sent = getattr(casa, "sent", 0) + 1
    assert (await write(phone, text, f"{casa.sent:04d}")).status_code == 201
    await casa.engine.idle()
    assert not casa.llm.script
    return (casa.llm.tool_results() or [{}])[-1]  # a question ends the run


async def recorded(casa, phone, text: str, **fields) -> dict:
    return await told(casa, phone, f"@nheww {text}", use(("record_transaction", DINNER | fields)), say("-"))


async def corrected(casa, phone, text: str, **fields) -> dict:
    return await told(casa, phone, f"@nheww {text}", use(("update_transaction", {"transaction_id": 1} | fields)), say("-"))


async def has(casa, number: int = 1) -> list[str]:
    return (await casa.store.get_transaction(number))["categories"]


async def count(casa) -> int:
    return casa.db.value("SELECT count(*) FROM transactions")


# --- one by itself, and the others when somebody names them --------------------------------------------------------


async def test_a_dinner_on_a_trip_is_in_both(casa, ana):
    assert (await recorded(casa, ana, "jantar no Sabor Mineiro, 100, foi na viagem", more_categories=["viagem"]))["ok"]
    assert await has(casa) == ["Restaurantes", "Viagem"]
    [line] = [one["entry"] for one in (await ana.get("/api/conversa")).json()["items"] if one["entry"]]
    assert line["category"] == "Restaurantes, Viagem"


async def test_with_no_mention_there_is_no_second_one_also_when_the_contraparte_had_two(casa, ana):
    await recorded(casa, ana, "jantar no Sabor Mineiro, 100, foi na viagem", more_categories=["Viagem"])
    casa.pass_time(days=1)
    refused = await recorded(casa, ana, "jantar no Sabor Mineiro, 80", amount=80, more_categories=["Viagem"])
    assert not refused["ok"] and "'Viagem'" in refused["error"].replace('"', "'")
    assert await count(casa) == 1
    # What the model is told of the past does not look like one thing.
    assert '- "Sabor Mineiro" | 1 | expense in "Restaurantes" (1), expense in "Viagem" (1)' in casa.llm.requests[-1][1]["content"]
    assert (await recorded(casa, ana, "jantar no Sabor Mineiro, 80", amount=80))["ok"]
    assert await has(casa, 2) == ["Restaurantes"]


@pytest.mark.parametrize(
    ("words", "names"),
    [("100 no Sabor Mineiro, foi nas viagens", True), ("100 no Sabor Mineiro, lá no Chile", False), ("100 no Sabor Mineiro com o viajante", False)],
)
async def test_a_name_is_known_in_the_singular_and_in_the_plural(casa, ana, words, names):
    assert (await recorded(casa, ana, words, more_categories=["Viagem"]))["ok"] is names


async def test_the_occasion_in_the_place_of_what_it_was_is_told_how_to_turn_them(casa, ana):
    refused = await recorded(casa, ana, "jantar no Sabor Mineiro, 100, foi na viagem", category="Viagem", more_categories=["Restaurantes"])
    assert not refused["ok"] and "'Restaurantes' in `category` and 'Viagem' in more_categories" in refused["error"]
    refused = await recorded(casa, ana, "jantar no Sabor Mineiro, 100", category="Presentes", more_categories=["Restaurantes"])
    assert not refused["ok"] and "other way" not in refused["error"] and await count(casa) == 0


async def test_a_memoria_names_them_too(casa, ana):
    await casa.store.add_note("O que é do Sabor Mineiro é sempre presente", 1)
    assert (await recorded(casa, ana, "100 no Sabor Mineiro", more_categories=["Presentes"]))["ok"]
    assert await has(casa) == ["Restaurantes", "Presentes"]


async def test_what_was_said_is_not_lost_while_something_is_missing(casa, ana, bruno):
    so_far = {"kind": "expense", "amount": 100, "category": "Restaurantes", "more_categories": ["Viagem"]}
    question = use(("ask_question", {"question": "Onde foi o jantar, Ana?", "entry": so_far}))
    await told(casa, ana, "@nheww jantar de 100, foi na viagem", question)
    [shown] = [one["pending"] for one in (await ana.get("/api/conversa")).json()["items"] if one["pending"]]
    assert shown["category"] == "Restaurantes, Viagem"
    # The answer names neither, and the model says nothing of them.
    casa.llm.route("continuation")
    silent = {name: value for name, value in DINNER.items() if name != "category"}
    assert (await told(casa, ana, "Sabor Mineiro", use(("record_transaction", silent)), say("-")))["ok"]
    assert await has(casa) == ["Restaurantes", "Viagem"]


async def test_a_question_holds_no_second_one_that_nobody_named(casa, ana):
    so_far = {"kind": "expense", "amount": 100, "category": "Restaurantes", "more_categories": ["Viagem"]}
    refused = await told(casa, ana, "@nheww jantar de 100", use(("ask_question", {"question": "Onde foi?", "entry": so_far})), say("-"))
    assert not refused["ok"] and casa.db.value("SELECT count(*) FROM pending_entries") == 0


async def test_a_question_sent_back_beside_another_is_asked_too(casa, ana):
    pix = {"kind": "expense", "amount": 150, "counterparty": "Marlene", "method": "pix"}
    what = {"question": "O Pix para a Marlene foi de quê, Ana?", "entry": pix}
    where = {"question": "Onde foi o jantar, Ana?", "entry": {"kind": "expense", "amount": 100, "category": "Restaurantes"}}
    await told(casa, ana, "@nheww pix de 150 pra Marlene e jantar de 100", use(("ask_question", what), ("ask_question", where)),
               use(("ask_question", what | {"options": ["Casa", "Presentes"]})))  # fmt: skip
    asked = [one["text"] for one in (await ana.get("/api/conversa")).json()["items"] if one["author"] is None]
    assert sorted(asked) == ["O Pix para a Marlene foi de quê, Ana?", "Onde foi o jantar, Ana?"]


async def test_one_that_is_not_on_the_list_is_not_created_by_a_guess(casa, ana):
    refused = await recorded(casa, ana, "100 no Sabor Mineiro, foi no congresso", more_categories=["Congresso"])
    assert not refused["ok"] and "not on the list" in refused["error"] and await count(casa) == 0
    assert (await recorded(casa, ana, "100 no Sabor Mineiro, põe na categoria congresso também", more_categories=["Congresso"]))["ok"]
    assert await has(casa) == ["Restaurantes", "Congresso"]
    refused = await corrected(casa, ana, "isso foi na formatura", add_category="Formatura")
    assert not refused["ok"] and await has(casa) == ["Restaurantes", "Congresso"]


async def test_what_is_written_in_a_file_names_none(casa, ana):
    """A memória or a message does. The words of a receipt are of a shop."""
    casa.db.run("INSERT INTO messages (id, changed, turn, direction, user_id, kind, text) VALUES (900, 0, 1, 'in', 1, 'media', 'olha')")
    casa.db.run("INSERT INTO attachments (message_id, kind, file, extracted, sent_at) VALUES (900, 'image', 'x.jpg', 'VIAGEM', now())")
    assert "VIAGEM" not in casa.store.said_by_people([], 900, [])


async def test_what_was_said_of_another_a_moment_ago_counts_only_when_the_message_points_back(casa, ana):
    await recorded(casa, ana, "jantar no Sabor Mineiro, 100, foi na viagem", more_categories=["Viagem"])
    lunch = {"amount": 45, "description": "Almoço", "counterparty": "Café Aurora", "more_categories": ["Viagem"]}
    assert not (await recorded(casa, ana, "almoço de 45 no Café Aurora", **lunch))["ok"]
    assert (await recorded(casa, ana, "almoço de 45 no Café Aurora, esse também", **lunch))["ok"]
    assert await has(casa, 2) == ["Restaurantes", "Viagem"]


# --- adding, taking away, replacing --------------------------------------------------------------------------------


async def test_one_more_keeps_the_other(casa, ana):
    await recorded(casa, ana, "jantar no Sabor Mineiro, 100")
    assert (await corrected(casa, ana, "o jantar também foi na viagem", add_category="Viagem"))["ok"]
    assert await has(casa) == ["Restaurantes", "Viagem"]
    refused = await corrected(casa, ana, "o jantar foi ontem", add_category="Presentes")
    assert not refused["ok"] and await has(casa) == ["Restaurantes", "Viagem"]


async def test_one_is_taken_away_and_the_other_stays(casa, ana):
    await recorded(casa, ana, "jantar no Sabor Mineiro, 100, na viagem", more_categories=["Viagem"])
    assert (await corrected(casa, ana, "esse não foi na viagem", remove_category="Viagem"))["ok"]
    assert await has(casa) == ["Restaurantes"]
    # The last one does not go without another in its place.
    refused = await corrected(casa, ana, "tira de restaurantes", remove_category="Restaurantes")
    assert not refused["ok"] and await has(casa) == ["Restaurantes"]
    assert not (await corrected(casa, ana, "tira de presentes", remove_category="Presentes"))["ok"]
    assert (await corrected(casa, ana, "não foi restaurante, foi compra de comida", remove_category="Restaurantes", add_category="Mercado"))["ok"]
    assert await has(casa) == ["Mercado"]


async def test_one_in_the_place_of_another_loses_none_that_nobody_spoke_of(casa, ana):
    await recorded(casa, ana, "jantar no Sabor Mineiro, 100, na viagem", more_categories=["Viagem"])
    refused = await corrected(casa, ana, "foi compra de comida", categories=["Mercado"])
    assert not refused["ok"] and "Viagem" in refused["error"] and await has(casa) == ["Restaurantes", "Viagem"]
    refused = await corrected(casa, ana, "foi compra de comida", categories=["Mercado", "Viagem", "Presentes"])
    assert not refused["ok"] and await has(casa) == ["Restaurantes", "Viagem"]
    assert (await corrected(casa, ana, "foi compra de comida", categories=["Mercado", "Viagem"]))["ok"]
    assert await has(casa) == ["Mercado", "Viagem"]
    # Somebody spoke of both.
    assert (await corrected(casa, ana, "não foi mercado nem viagem, foi presente", categories=["Presentes"]))["ok"]
    assert await has(casa) == ["Presentes"]


async def test_a_receita_may_be_left_with_none(casa, ana):
    await recorded(casa, ana, "caíram 100", kind="income", category="Presentes")
    assert (await corrected(casa, ana, "não foi presente", remove_category="Presentes"))["ok"] and await has(casa) == []


# --- what has several already --------------------------------------------------------------------------------------


async def test_an_estorno_takes_all_that_its_purchase_has(casa, ana):
    await recorded(casa, ana, "jantar no Sabor Mineiro, 100, na viagem", more_categories=["Viagem"])
    casa.pass_time(days=1)
    assert (await recorded(casa, ana, "o Sabor Mineiro devolveu 40", kind="refund", amount=40))["ok"]
    assert await has(casa, 2) == ["Restaurantes", "Viagem"]


async def test_a_payment_of_a_fixo_has_all_that_people_gave_it(casa, ana):
    offer = OFFER | {"more_categories": ["Presentes"]}
    await told(casa, ana, "pago 2.400 de aluguel todo dia 5", use(("save_fixo", offer)), say("-"))
    assert await listed(ana) == [] and not casa.llm.tool_results()[-1]["ok"]  # nobody named it
    await told(casa, ana, "pago 2.400 de aluguel todo dia 5, é casa e presente", use(("save_fixo", offer)), say("-"))
    assert (await take(ana)).status_code == 204
    assert (await listed(ana))[0]["category"] == "Casa, Presentes"
    paid = {"kind": "expense", "amount": 2400, "description": "Aluguel", "counterparty": "Imobiliária Sol", "category": "Casa", "method": "pix"}
    assert (await told(casa, ana, "@nheww paguei o aluguel", use(("record_transaction", paid)), say("-")))["ok"]
    assert await has(casa) == ["Casa", "Presentes"]


async def test_a_fixo_gets_one_more_and_keeps_the_other(casa, ana):
    rent = await make(ana)
    more = {"fixo": rent, "more_categories": ["Presentes"]}
    await told(casa, ana, "@nheww o aluguel também é presente", use(("save_fixo", more)), say("-"))
    assert (await listed(ana))[0]["category"] == "Casa, Presentes"


async def test_a_conferencia_adds_one_where_the_contraparte_had_two(casa, ana):
    await conta(ana)
    for n, day in enumerate(("2026-10-05", "2026-10-12")):
        await recorded(casa, ana, "jantar no Sabor Mineiro, na viagem", amount=70 + n, date=day, more_categories=["Viagem"])
    casa.llm.settles = [says(SABOR_MINEIRO=lambda m: is_new(m, "Sabor Mineiro", "Mercado"))]
    seen = await begin(casa, ana, await give(casa, ana, ("05", "-45.00", "Compra no débito - SABOR MINEIRO", "a1")))
    assert seen["movimentos"][0]["entry"]["category"] == "Restaurantes"


async def test_a_conferencia_gives_a_second_one_that_a_memoria_names(casa, ana):
    await conta(ana)
    await casa.store.add_note("O que é do Sabor Mineiro é também presente", 1)
    guess, right = (is_new(0, "Sabor Mineiro", "Restaurantes", more_categories=[name]) for name in ("Viagem", "Presentes"))
    casa.llm.settles = [says(SABOR_MINEIRO=lambda m: guess | {"movimento": m}), says(SABOR_MINEIRO=lambda m: right | {"movimento": m})]
    seen = await begin(casa, ana, await give(casa, ana, ("05", "-45.00", "Compra no débito - SABOR MINEIRO", "a1")))
    assert seen["movimentos"][0]["entry"]["category"] == "Restaurantes, Presentes"


# --- what nheww answers --------------------------------------------------------------------------------------------


@pytest.fixture
async def trip(casa, ana):
    """160,00 spent: 100 in both, 40 only of the trip, 20 only of a restaurant."""
    await recorded(casa, ana, "jantar na viagem", more_categories=["Viagem"])
    await recorded(casa, ana, "ônibus", amount=40, counterparty="Rota Sul", category="Viagem")
    await recorded(casa, ana, "café", amount=20, counterparty="Café Aurora")


async def figures(casa, phone, **asked) -> dict:
    return await told(casa, phone, "@nheww quanto foi?", use(("get_figures", {"period": "2026-12"} | asked)), say("Foi isso."))


async def test_two_categorias_at_once_count_what_has_both(casa, ana, trip):
    seen = await figures(casa, ana, categories=["Restaurantes", "viagem"])
    assert (seen["spending"], seen["entries"]) == ("100.00", 1)
    assert (await figures(casa, ana, categories=["Restaurantes"]))["spending"] == "120.00"
    found = await told(casa, ana, "@nheww quais?", use(("find_transactions", {"categories": ["Restaurantes", "Viagem"]})), say("Esse."))
    assert [one["id"] for one in found["transactions"]] == [1]


async def test_by_categoria_they_are_the_figures_of_the_painel_and_no_total_of_them(casa, ana, trip):
    seen = await figures(casa, ana)
    panel = (await ana.get("/api/painel?period=2026-12")).json()
    told_ = {name: amount.replace(".", ",") for name, amount in seen["spending_by_category"]}
    assert told_ == {one["name"]: one["amount"] for one in panel["categories"]} == {"Viagem": "140,00", "Restaurantes": "120,00"}
    assert seen["spending"] == "160.00" and "without a total" in seen["note"]


async def asked(casa, sql: str) -> list:
    return (await casa.db.query_readonly(sql))["rows"]


async def test_the_query_asks_for_one_for_both_and_for_each(casa, ana, trip):
    await recorded(casa, ana, "passagem", amount=7, counterparty="Rota Sul", category="Viagem ao Chile")
    casa.store.add_category("Restaurantes, bares")
    await recorded(casa, ana, "bar", amount=3, counterparty="Bar Lua", category="Restaurantes, bares")
    one = "id IN (SELECT entry FROM filed WHERE category = '{}')"
    total = "SELECT sum(spent), count(*) FROM ledger WHERE "
    assert await asked(casa, total + one.format("Viagem")) == [[140, 2]]  # and not the one to Chile
    assert await asked(casa, total + one.format("restaurantes")) == [[120, 2]]
    assert await asked(casa, total + one.format("Viagem") + " AND " + one.format("Restaurantes")) == [[100, 1]]
    assert await asked(casa, total + "id IN (SELECT entry FROM filed WHERE category IN ('Viagem', 'Restaurantes'))") == [[160, 3]]
    each = "SELECT category, sum(spent) FROM ledger JOIN filed ON entry = id GROUP BY category ORDER BY 2 DESC"
    assert await asked(casa, each) == [["Viagem", 140], ["Restaurantes", 120], ["Viagem ao Chile", 7], ["Restaurantes, bares", 3]]
    assert await asked(casa, "SELECT all_categories, count(*) FROM ledger WHERE id = 1") == [["Restaurantes, Viagem", 1]]


async def test_a_query_that_takes_the_names_for_one_is_refused_and_not_answered_wrongly(casa, ana, trip):
    refused = await told(casa, ana, "@nheww quanto?", use(("query_ledger", {"sql": "SELECT sum(spent) FROM ledger WHERE category = 'Viagem'"})), say("-"))
    assert not refused["ok"] and "category" in refused["error"]


async def test_the_query_sees_nothing_of_an_excluded_one(casa, ana, trip):
    await excluded(casa.store, 1)
    assert await asked(casa, "SELECT count(*) FROM filed WHERE entry = 1") == [[0]]
    assert await asked(casa, "SELECT count(*) FROM filed") == [[2]]
