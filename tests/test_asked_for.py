"""Categorias, cotas, fixos and metas made and changed by asking in the conversa (#98): what is done at once, what waits for
what is missing or for a button, the line that says it, and what is no request at all. Over HTTP, with the scripted model."""

from __future__ import annotations

import re
from pathlib import Path

import pytest

from tests.helpers import say, use
from tests.over_http import ana, bruno, casa  # noqa: F401 - fixtures
from tests.test_cotas import change as change_cota
from tests.test_cotas import cotas, created
from tests.test_cotas import remove as remove_cota
from tests.test_fixos import OFFER, change, expected, items, listed, make, take, told
from tests.test_joint_cotas import joined
from tests.test_metas import listed as metas
from tests.test_metas import remove as remove_meta

# ruff: noqa: F811 - pytest's fixtures are imported, and then asked for by name


async def categories(phone) -> dict[str, dict]:
    return {one["name"]: one for one in (await phone.get("/api/categories")).json()["categories"]}


async def limits(phone) -> dict[str, str]:
    return {one["name"]: one["limit"] for one in (await cotas(phone))["cotas"]}


async def last(phone) -> tuple[str, dict | None]:
    """What the last line says, and what it opens."""
    one = (await items(phone))[-1]
    return one["text"], one["opens"]


def refused(casa) -> str:
    result = casa.llm.tool_results()[-1]
    assert not result["ok"], result
    return result["error"]


async def asks(casa, phone, text: str, tool: str, /, **args) -> dict:
    """Somebody asks for something, and the model calls the tool. -> what the tool said."""
    await told(casa, phone, text, use((tool, args)), say("-"))
    return casa.llm.tool_results()[-1]


# --- categorias ------------------------------------------------------------------------------------------


async def test_a_categoria_is_created_at_once_and_its_line_opens_it(casa, ana, bruno):
    await asks(casa, ana, "cria a categoria Viagem", "save_category", name="Viagem")
    made = (await categories(ana))["Viagem"]
    assert await last(bruno) == ("✅ Categoria Viagem criada", {"of": "category", "id": made["id"], "removing": False})


async def test_a_categoria_named_in_the_answer_is_created(casa, ana):
    question = {"question": "Como ela vai se chamar?"}
    await told(casa, ana, "quero uma categoria nova", use(("save_category", {})), use(("ask_question", question)))
    before, asked = await categories(ana), (await items(ana))[-1]["id"]
    casa.llm.queue(use(("save_category", {"name": "Viagem"})), say("-"))
    await ana.post("/api/conversa", json={"key": "the-answer", "text": "Viagem", "reply_to": asked})
    await casa.engine.idle()
    assert (await categories(ana)).keys() - before.keys() == {"Viagem"}


async def test_no_categoria_is_made_that_nobody_asked_for(casa, ana):
    before = await categories(ana)
    await asks(casa, ana, "estamos pensando na viagem", "save_category", name="Viagem")
    assert "nobody asked" in refused(casa) and await categories(ana) == before


async def test_a_categoria_that_is_there_is_not_made_twice(casa, ana):
    before = await categories(ana)
    await asks(casa, ana, "cria a categoria restaurantes", "save_category", name="restaurantes")
    assert "there is a category 'Restaurantes' already" in refused(casa) and await categories(ana) == before


async def test_a_categoria_changes_and_the_line_says_what_it_was(casa, ana):
    number = (await categories(ana))["Restaurantes"]["id"]
    await asks(casa, ana, "muda a categoria Restaurantes para Comer fora", "save_category", category="Restaurantes", name="Comer fora")
    assert await last(ana) == ("✅ Categoria Restaurantes renomeada para Comer fora", {"of": "category", "id": number, "removing": False})
    await asks(casa, ana, "em Comer fora entra bar também", "save_category", category="Comer fora", description="Restaurante e bar")
    text, _ = await last(ana)
    assert re.fullmatch(r"✅ Categoria alterada: Comer fora\. Descrição: antes .+, agora \"Restaurante e bar\"\.", text)
    await asks(casa, ana, "e bar", "save_category", category="Comer fora", description="Restaurante e bar")
    assert "it is so already" in refused(casa)


# --- cotas -----------------------------------------------------------------------------------------------


async def test_a_cota_is_created_at_once_and_its_line_opens_it(casa, ana, bruno):
    result = await asks(casa, ana, "no máximo 800 por mês com restaurantes", "save_cota", limit=800, categories=["Restaurantes"])
    assert result["your_reply"].startswith('"-"')
    [cota] = (await cotas(bruno))["cotas"]
    assert (cota["name"], cota["limit"], cota["changed_by"]) == ("Restaurantes", "800,00", "Ana")
    assert await last(bruno) == ("✅ Cota criada: Restaurantes, R$ 800,00 por mês.", {"of": "cota", "id": cota["id"], "removing": False})


@pytest.mark.parametrize("said", ["no máximo oitocentos por mês com restaurantes", "restaurantes: R$ 800,00 por mês", "cota de 0,8 mil pra restaurantes"])
async def test_the_limit_is_known_however_it_is_said(casa, ana, said):
    await asks(casa, ana, said, "save_cota", limit=800, categories=["Restaurantes"])
    assert await limits(ana) == {"Restaurantes": "800,00"}


async def test_a_limit_nobody_said_is_asked_for_and_nothing_is_done_before(casa, ana):
    question = {"question": "De quanto por mês, Ana?"}
    await told(
        casa, ana, "põe uma cota pra restaurantes", use(("save_cota", {"limit": 500, "categories": ["Restaurantes"]})),
        use(("ask_question", question)),
    )  # fmt: skip
    assert "they did not say the limit" in refused(casa) and await limits(ana) == {}
    await asks(casa, ana, "700", "save_cota", limit=700, categories=["Restaurantes"])
    assert await limits(ana) == {"Restaurantes": "700,00"}


async def test_nothing_is_done_in_the_turn_that_asks(casa, ana):
    """What it asked about is not done with what it guessed."""
    calls = ("ask_question", {"question": "De quanto?"}), ("save_cota", {"limit": 800, "categories": ["Restaurantes"]}), ("save_category", {"name": "Viagem"})
    await told(casa, ana, "cria a categoria Viagem com cota, uns 800", use(*calls))
    assert await limits(ana) == {} and "Viagem" not in await categories(ana)


async def test_a_wish_to_spend_less_sets_nothing(casa, ana):
    await asks(casa, ana, "precisamos gastar menos com restaurante", "save_cota", limit=600, categories=["Restaurantes"])
    assert "only talk" in refused(casa) and await limits(ana) == {}


async def test_a_categoria_with_a_cota_gets_no_other(casa, ana):
    await created(ana, "700", "Restaurantes")
    await asks(casa, ana, "faz uma cota de 800 pra restaurantes", "save_cota", limit=800, categories=["Restaurantes"])
    assert "'Restaurantes', 700.00 a month" in refused(casa) and await limits(ana) == {"Restaurantes": "700,00"}


async def test_a_cota_changes_and_the_line_says_what_it_was(casa, ana):
    cota = await created(ana, "800", "Restaurantes")
    await asks(casa, ana, "a cota de restaurantes agora é 900, com o delivery junto", "save_cota", cota="Restaurantes", limit=900, categories=["Delivery"])
    text, opens = await last(ana)
    assert text == (
        "✅ Cota alterada: Restaurantes e Delivery. Limite: antes R$ 800,00, agora R$ 900,00."
        " Categorias: antes Restaurantes, agora Restaurantes e Delivery."
    )
    assert opens["id"] == cota["id"]
    await asks(casa, ana, "tira o delivery da cota", "save_cota", cota="Delivery", leave_out=["Delivery"])
    assert (await last(ana))[0] == "✅ Cota alterada: Restaurantes. Categorias: antes Restaurantes e Delivery, agora Restaurantes."
    await asks(casa, ana, "tira restaurantes da cota", "save_cota", cota="Restaurantes", leave_out=["Restaurantes"])
    assert "offer_removal" in refused(casa)
    await asks(casa, ana, "a cota de restaurantes é 900", "save_cota", cota="Restaurantes", limit=900)
    assert "it is so already" in refused(casa)
    # And nobody who has it open is told that it changed.
    assert (await cotas(ana))["cotas"][0]["revision"] == cota["revision"] + 2


async def test_what_somebody_changed_meanwhile_stays(casa, ana, bruno):
    cota = await created(ana, "800", "Restaurantes")

    async def respond(messages):
        if len(casa.llm.requests) == 1:
            answer = await change_cota(bruno, cota, limit="850")
            assert answer.status_code == 200
            return use(("save_cota", {"cota": "Restaurantes", "categories": ["Delivery"]}))
        return say("-")

    casa.llm.respond = respond
    await told(casa, ana, "põe o delivery na cota de restaurantes")
    assert await limits(ana) == {"Restaurantes e Delivery": "850,00"}
    # Whoever had the form open is shown what changed, and nothing is lost.
    assert (await change_cota(bruno, cota, limit="700")).status_code == 409


async def test_one_that_joins_others_takes_the_sum_of_theirs_and_says_so(casa, ana):
    await created(ana, "800", "Restaurantes")
    await created(ana, "500", "Mercado")
    await asks(casa, ana, "junta as cotas de restaurantes e mercado numa cota Comida", "save_cota", name="Comida", joins=["Restaurantes", "Mercado"])
    assert (await last(ana))[0] == "✅ Cota criada: Comida, R$ 1.300,00 por mês, a soma dos limites de Restaurantes e Mercado."
    assert (await limits(ana))["Comida"] == "1.300,00"
    await asks(casa, ana, "a cota Comida agora é 1.200", "save_cota", cota="cota Comida", limit=1200)
    assert (await last(ana))[0] == "✅ Cota alterada: Comida. Limite: antes R$ 1.300,00, agora R$ 1.200,00."


async def test_one_that_joins_others_has_a_name_that_they_said(casa, ana):
    await created(ana, "800", "Restaurantes")
    await created(ana, "500", "Mercado")
    await asks(casa, ana, "junta as cotas de restaurantes e mercado", "save_cota", name="Comida", joins=["Restaurantes", "Mercado"])
    assert "how it is to be called" in refused(casa) and len(await limits(ana)) == 2
    await joined(ana, "Comida", "1000", *(await cotas(ana))["cotas"])
    await asks(casa, ana, "junta restaurantes e mercado em Comida, 1.100", "save_cota", name="Comida", limit=1100, joins=["Restaurantes", "Mercado"])
    assert "a cota called 'Comida' already" in refused(casa)


async def test_a_cota_that_is_nearly_used_up_is_remarked_on(casa, ana):
    entry = {"kind": "expense", "amount": 90, "counterparty": "Sabor Mineiro", "category": "Restaurantes", "description": "Jantar", "method": "pix"}
    await asks(casa, ana, "jantar 90 no Sabor Mineiro no pix", "record_transaction", **entry)
    result = await asks(casa, ana, "no máximo 100 por mês com restaurantes", "save_cota", limit=100, categories=["Restaurantes"])
    assert result["cota"]["spent"] == "90.00" and "how much of it" in result["your_reply"]


# --- fixos -----------------------------------------------------------------------------------------------

GYM = {"asked": True, "name": "Academia", "kind": "expense", "amount": 90, "category": "Saúde", "day": 10}


async def test_a_fixo_that_was_asked_for_is_created_at_once(casa, ana, bruno):
    await asks(casa, ana, "a academia é 90 todo dia 10", "save_fixo", **GYM)
    [fixo] = await listed(bruno)
    assert (fixo["name"], fixo["amount"], fixo["day"], fixo["counterparty"]) == ("Academia", "90,00", 10, "Academia")
    assert await last(bruno) == (
        "✅ Fixo criado: Academia, R$ 90,00 todo dia 10, em Saúde, a partir de dezembro de 2026.",
        {"of": "fixo", "id": fixo["id"], "removing": False},
    )


@pytest.mark.parametrize("asked", [False, True])  # and also when the model takes the habit for an order
async def test_a_fixo_that_nheww_only_suggests_waits_for_the_button(casa, ana, asked):
    await asks(casa, ana, "todo mês pago 90 de academia, dia 10", "save_fixo", **GYM | {"asked": asked})
    assert await listed(ana) == [] and (await items(ana))[-1]["fixo"] == "create"
    assert (await take(ana)).status_code == 204 and len(await listed(ana)) == 1


async def test_a_habit_with_an_order_in_it_is_a_fixo_at_once(casa, ana):
    await asks(casa, ana, "coloca nos fixos: pago 90 de academia todo dia 10", "save_fixo", **GYM)
    assert [one["name"] for one in await listed(ana)] == ["Academia"]


async def test_what_looks_like_an_order_is_looked_at_once_more(casa, ana):
    offered = GYM | {"asked": False}
    await told(casa, ana, "@nheww academia 90 todo dia 10", use(("save_fixo", offered)), use(("save_fixo", offered)), say("É só confirmar no botão abaixo, Ana."))
    assert "asked=true" in casa.llm.tool_results()[0]["error"]
    assert await listed(ana) == [] and "create" in [one["fixo"] for one in await items(ana)]


async def test_what_a_habit_lacks_is_asked_for_too(casa, ana):
    await asks(casa, ana, "todo mês pago 90 de academia", "save_fixo", **GYM | {"asked": False, "day": None})
    assert "Ask with ask_question" in refused(casa) and "only talk" not in refused(casa) and await listed(ana) == []


async def test_what_a_fixo_lacks_makes_no_pending_entry(casa, ana):
    entry = {"kind": "expense", "amount": 90, "counterparty": "Academia", "category": "Saúde"}
    await told(casa, ana, "põe a academia nos fixos, 90", use(("ask_question", {"question": "Em que dia do mês ela é paga, Ana?", "entry": entry})))
    [question] = [one for one in await items(ana) if one["author"] is None]
    assert question["text"].startswith("Em que dia") and question["pending"] is None


async def test_a_day_and_an_amount_nobody_said_are_asked_for_together(casa, ana):
    await asks(casa, ana, "põe a academia nos fixos", "save_fixo", **GYM)
    assert "the amount nor the day of the month" in refused(casa) and await listed(ana) == []


async def test_a_fixo_of_the_same_name_is_not_made_twice(casa, ana):
    await make(ana)
    await asks(casa, ana, "aluguel é fixo, 2.500 todo dia 5", "save_fixo", **OFFER | {"asked": True, "amount": 2500})
    assert "there is a fixo called 'Aluguel' already (F1, 2400.00 on day 5)" in refused(casa) and len(await listed(ana)) == 1


async def test_a_fixo_changes_at_once_and_the_line_says_what_it_was(casa, ana):
    rent = await make(ana)
    await asks(casa, ana, "o aluguel vai pra 2.600 em março", "save_fixo", fixo=f"F{rent}", amount=2600, from_month="2027-03")
    assert await last(ana) == (
        "✅ Fixo alterado: Aluguel. Valor: antes R$ 2.400,00, agora R$ 2.600,00. Vale a partir de março de 2027.",
        {"of": "fixo", "id": rent, "removing": False},
    )
    # What is to change later still does, whoever set it.
    await asks(casa, ana, "o aluguel agora é todo dia 8", "save_fixo", fixo=rent, day=8)
    assert (await last(ana))[0] == "✅ Fixo alterado: Aluguel. Dia: antes 5, agora 8. O que já estava marcado para março de 2027 continua."
    assert await expected(ana, "2027-02") == [("Aluguel", "waiting", "2027-02-08", "2.400,00")]
    assert await expected(ana, "2027-03") == [("Aluguel", "waiting", "2027-03-08", "2.600,00")]


async def test_a_fixo_keeps_what_was_changed_in_the_app_meanwhile(casa, ana, bruno):
    rent = await make(ana)
    await change(bruno, rent, day=7)
    await asks(casa, ana, "o aluguel subiu pra 2.600", "save_fixo", fixo=rent, amount=2600)
    [now] = await listed(ana)
    assert (now["amount"], now["day"]) == ("2.600,00", 7)


# --- metas -----------------------------------------------------------------------------------------------


async def test_a_meta_is_created_and_changed_in_the_same_way(casa, ana):
    await asks(casa, ana, "queremos juntar 5 mil pra viagem até julho", "save_meta", name="Viagem", amount=5000, until="2027-07-31")
    [meta] = await metas(ana)
    assert await last(ana) == ("✅ Meta criada: Viagem, R$ 5.000,00 até 31/07/2027.", {"of": "meta", "id": meta["id"], "removing": False})
    await asks(casa, ana, "a viagem vai ser 6 mil, sem data", "save_meta", meta="Viagem", amount=6000, until="none")
    assert (await last(ana))[0] == (
        "✅ Meta alterada: Viagem. Valor: antes R$ 5.000,00, agora R$ 6.000,00. Data: antes 31/07/2027, agora sem data."
    )


async def test_a_meta_has_the_amount_that_they_said(casa, ana):
    await asks(casa, ana, "um dia a gente faz essa viagem", "save_meta", name="Viagem", amount=5000)
    assert "the amount" in refused(casa) and await metas(ana) == []


# --- a change that nobody asked for ------------------------------------------------------------------------


@pytest.mark.parametrize(("said", "more", "unsaid"), [
    ("a academia agora é 95", {"amount": 95, "day": 20}, "that day"),
    ("a academia agora é 95", {"amount": 95, "name": "Outro nome"}, "the name 'Outro nome'"),
    ("a academia agora é 95", {"amount": 95, "counterparty": "Loja Azul"}, "who is paid now"),
    ("a academia agora é dia 20", {"day": 20, "amount": 95}, "another amount"),
])  # fmt: skip
async def test_a_fixo_changes_in_what_they_said_and_nothing_else(casa, ana, said, more, unsaid):
    gym = await make(ana, name="Academia", counterparty="Academia", amount="90,00", day=10)
    before = await listed(ana)
    asked = {name: value for name, value in more.items() if name in ("day" if "dia" in said else "amount",)}
    await told(casa, ana, said, use(("save_fixo", {"fixo": gym} | more)), use(("save_fixo", {"fixo": gym} | asked)), say("-"))
    [no, yes] = casa.llm.tool_results()
    assert f"they did not say {unsaid}" in no["error"] and yes["ok"]
    changed = {name for name in ("name", "amount", "day", "counterparty") if (await listed(ana))[0][name] != before[0][name]}
    assert changed == asked.keys()


async def test_several_things_of_a_fixo_change_at_once(casa, ana):
    gym = await make(ana, name="Academia", counterparty="Academia", amount="90,00", day=10)
    await asks(casa, ana, "a academia agora é a Smart, 95 reais, todo dia vinte", "save_fixo", fixo=gym, name="Academia Smart", counterparty="Smart", amount=95, day=20)
    [now] = await listed(ana)
    assert (now["name"], now["counterparty"], now["amount"], now["day"]) == ("Academia Smart", "Smart", "95,00", 20)


@pytest.mark.parametrize("more", [{"name": "Comida fora"}, {"description": "Bares e padarias"}])
async def test_a_question_changes_no_categoria(casa, ana, more):
    before = await categories(ana)
    await asks(casa, ana, "nheww, quanto foi em restaurantes?", "save_category", category="Restaurantes", **more)
    assert "they did not say" in refused(casa) and await categories(ana) == before


async def test_a_yes_to_the_name_that_nheww_proposed_is_enough(casa, ana):
    question = {"question": "Quer que a categoria Restaurantes passe a ser Comida fora, Ana?", "options": ["Sim", "Não"]}
    await told(casa, ana, "nheww, essa categoria Restaurantes tá estranha", use(("ask_question", question)))
    asked = (await items(ana))[-1]["id"]
    casa.llm.queue(use(("save_category", {"category": "Restaurantes", "name": "Comida fora"})), say("-"))
    await ana.post("/api/conversa", json={"key": "the-answer", "text": "pode ser", "reply_to": asked})
    await casa.engine.idle()
    assert "Comida fora" in await categories(ana)


@pytest.mark.parametrize(("said", "given", "ok"), [
    ("a meta da viagem agora é 6 mil", {"amount": 6000, "until": "2027-07-31"}, False),
    ("a meta da viagem agora é 6 mil", {"amount": 6000, "name": "Europa"}, False),
    ("a viagem agora é pra julho", {"until": "2027-07-31"}, True),
    ("a viagem é só daqui a dois anos, e vai custar 6 mil", {"until": "2028-12-01", "amount": 6000}, True),
    ("a viagem agora é pra Europa", {"name": "Viagem pra Europa"}, True),
])  # fmt: skip
async def test_a_meta_changes_in_what_they_said_and_nothing_else(casa, ana, said, given, ok):
    await asks(casa, ana, "queremos juntar 5 mil pra viagem", "save_meta", name="Viagem", amount=5000)
    before = await metas(ana)
    result = await asks(casa, ana, said, "save_meta", meta="Viagem", **given)
    assert result["ok"] is ok and (await metas(ana) != before) is ok


async def test_a_new_meta_has_no_date_that_nobody_said(casa, ana):
    await asks(casa, ana, "queremos juntar 5 mil pra viagem", "save_meta", name="Viagem", amount=5000, until="2027-07-31")
    assert "did not say when" in refused(casa) and await metas(ana) == []


# --- what waits for a button -----------------------------------------------------------------------------


async def test_a_cota_is_removed_with_the_button_alone(casa, ana, bruno):
    cota = await created(ana, "800", "Restaurantes")
    result = await asks(casa, ana, "tira a cota de restaurantes", "offer_removal", what="cota", name="Restaurantes")
    assert result["ok"] and await limits(ana) == {"Restaurantes": "800,00"}
    assert await last(bruno) == ("Remover a cota de Restaurantes?", {"of": "cota", "id": cota["id"], "removing": True})
    # Either of the two removes it, once. For the other there is no button any more.
    assert (await remove_cota(bruno, cota)).status_code == 200
    assert await last(ana) == ("Bruno removeu a cota de Restaurantes.", None)
    assert (await remove_cota(ana, cota)).status_code == 404


async def test_the_button_for_a_cota_goes_with_its_categoria(casa, ana):
    await asks(casa, ana, "cria a categoria Viagem", "save_category", name="Viagem")
    await created(ana, "800", "Viagem")
    await asks(casa, ana, "tira a cota da viagem", "offer_removal", what="cota", name="Viagem")
    number = (await categories(ana))["Viagem"]["id"]
    assert (await ana.request("DELETE", f"/api/categories/{number}")).status_code == 200
    assert await last(ana) == ("Esta cota não existe mais.", None)


async def test_a_categoria_and_a_meta_are_removed_with_the_button_alone(casa, ana):
    await asks(casa, ana, "cria a categoria Viagem", "save_category", name="Viagem")
    await asks(casa, ana, "remove a categoria Viagem", "offer_removal", what="category", name="Viagem")
    number = (await categories(ana))["Viagem"]["id"]
    assert await last(ana) == ("Remover a categoria Viagem?", {"of": "category", "id": number, "removing": True})
    await ana.request("DELETE", f"/api/categories/{number}")
    assert await last(ana) == ("Ana removeu a categoria Viagem.", None)

    await asks(casa, ana, "juntar 500 pra geladeira", "save_meta", name="Geladeira", amount=500)
    [meta] = await metas(ana)
    await asks(casa, ana, "tira a meta da geladeira", "offer_removal", what="meta", name="Geladeira")
    assert (await last(ana))[0] == "Remover a meta Geladeira?" and len(await metas(ana)) == 1
    assert (await remove_meta(ana, meta)).status_code == 200
    assert await last(ana) == ("Ana removeu a meta Geladeira.", None)


async def test_a_fixo_ends_with_the_button_alone(casa, ana):
    rent = await make(ana)
    await asks(casa, ana, "o aluguel acaba em abril", "offer_removal", what="fixo", name=f"F{rent}", from_month="2027-05")
    assert (await items(ana))[-1]["fixo"] == "end" and (await listed(ana))[0]["last"] is None
    await take(ana)
    assert (await listed(ana))[0]["last"] == "2027-04"


async def test_the_button_goes_with_the_message_that_asked_for_it(casa, ana):
    await created(ana, "800", "Restaurantes")
    await asks(casa, ana, "tira a cota de restaurantes", "offer_removal", what="cota", name="Restaurantes")
    [mine] = [one["id"] for one in await items(ana) if one["author"]]
    assert (await ana.post("/api/conversa/delete", json={"place": mine})).status_code == 200
    assert await last(ana) == ("A mensagem foi apagada, e o botão que ela pediu também.", None)


@pytest.mark.parametrize("call", [("cota", "Lazer"), ("category", "Lazer"), ("meta", "Lazer"), ("relatorio", "Lazer"), ("fixo", "F9"), ("fixo", "Lazer")])
async def test_there_is_no_button_for_what_is_not_there(casa, ana, call):
    await asks(casa, ana, "tira isso", "offer_removal", what=call[0], name=call[1])
    assert refused(casa) and (await items(ana))[-1]["opens"] is None


def test_nheww_has_no_way_to_remove_or_end_anything():
    """Whatever the model is told, what it can reach only shows the button."""
    source = Path(__file__).parents[1] / "src" / "nheww"
    knows = {file.stem for file in source.rglob("*.py") if re.search(r"^\s*(from|import) [^(\n]*(\([^)]*)?\bending\b", file.read_text(), re.M)}
    assert knows == {"fixos"}  # of the HTTP interface
    calls = {file.relative_to(source).as_posix() for file in source.rglob("*.py") if re.search(r"\b(cotas|contas|cartoes|kept|relatorios)\.remove\b|\bremove_meta\b", file.read_text())}
    assert "web/cotas.py" in calls and {one for one in calls if not one.startswith("web/")} == {"exclusion.py"}
