"""Relatórios made and changed by asking in the conversa (#103): what is done at once, when it comes if nobody says, what waits for a
button, and what is only a question of now. Over HTTP, with the scripted model. What comes of each is in test_relatorios.py."""

from __future__ import annotations

import pytest

from tests.helpers import say, use
from tests.over_http import ana, bruno, casa  # noqa: F401 - fixtures
from tests.test_asked_for import asks, last, refused
from tests.test_fixos import items, told
from tests.test_relatorios import asked, at, came, change, created, listed, remove

# ruff: noqa: F811 - pytest's fixtures are imported, and then asked for by name

MARKET = {"name": "Mercado", "text": "Quanto gastamos com mercado", "every": "week"}
SUNDAYS = "todo domingo me conta quanto gastamos com mercado"


async def when(phone) -> list[tuple]:
    return [(one["name"], one["every"], one["day"], one["time"], one["paused"]) for one in await listed(phone)]


# --- a new one -------------------------------------------------------------------------------------------


async def test_one_is_created_at_once_and_its_line_says_when_the_first_comes(casa, ana, bruno):
    result = await asks(casa, ana, SUNDAYS, "save_relatorio", **MARKET)
    assert result["your_reply"].startswith('"-"')
    [one] = await listed(bruno)
    assert (one["text"], one["created_by"]) == ("Quanto gastamos com mercado", "Ana")
    assert await when(bruno) == [("Mercado", "week", 0, "08:00", False)]
    assert await last(bruno) == (
        "✅ Relatório criado: Mercado, todo domingo às 8:00. O primeiro chega no dia 6 de dezembro.",
        {"of": "relatorio", "id": one["id"], "removing": False},
    )
    # And it does come then, to everybody.
    casa.llm.queue(say("Vocês gastaram <b>R$ 115,00</b> com mercado."))
    await at(casa, "2026-12-06")
    assert (await came(bruno))[-1] == "Mercado\nVocês gastaram R$ 115,00 com mercado."


@pytest.mark.parametrize(
    ("said", "given", "line"),
    [
        ("todo dia me conta os gastos", {"every": "day"}, "todo dia às 8:00. O primeiro chega no dia 2 de dezembro."),
        ("todo mês me conta os gastos", {"every": "month"}, "todo dia 1º às 8:00. O primeiro chega no dia 1º de janeiro de 2027."),
        ("toda sexta às 7 da noite me conta os gastos", {"every": "week", "day": 5, "time": "19:00"}, "toda sexta-feira às 19:00. O primeiro chega no dia 4 de dezembro."),
        ("todo dia à uma da tarde me conta os gastos", {"every": "day", "time": "13:00"}, "todo dia às 13:00. O primeiro chega no dia 1º de dezembro."),
        ("no último dia de cada mês, às nove, me conta os gastos", {"every": "month", "day": 31, "time": "09:00"},
         "todo dia 31 às 9:00. O primeiro chega no dia 31 de dezembro. Nos meses mais curtos, chega no último dia."),
    ],
)  # fmt: skip
async def test_it_comes_when_they_say_and_otherwise_as_suggested(casa, ana, said, given, line):
    await asks(casa, ana, said, "save_relatorio", name="Gastos", text="Quanto gastamos", **given)
    assert (await last(ana))[0] == f"✅ Relatório criado: Gastos, {line}"


@pytest.mark.parametrize(
    "said",
    ["me conta os gastos todos os dias", "aos domingos quero saber dos gastos", "uma vez por semana me conta os gastos", "a cada mês, os gastos",
     "quero um relatório dos gastos de sexta", "toda noite me conta os gastos", "resumo semanal dos gastos, por favor"],
)  # fmt: skip
async def test_again_and_again_is_said_in_many_ways(casa, ana, said):
    await asks(casa, ana, said, "save_relatorio", name="Gastos", text="Quanto gastamos", every="week")
    assert len(await listed(ana)) == 1


@pytest.mark.parametrize("given", [{"time": "09:00"}, {"day": 5}])
async def test_a_day_or_an_hour_that_nobody_said_is_not_made_up(casa, ana, given):
    await asks(casa, ana, SUNDAYS, "save_relatorio", **MARKET | given)
    assert "they did not say" in refused(casa) and await listed(ana) == []


@pytest.mark.parametrize("said", ["quanto gastamos esta semana?", "me conta quanto gastamos na semana", "me conta domingo quanto gastamos com mercado"])
async def test_a_question_of_now_creates_nothing(casa, ana, said):
    await asks(casa, ana, said, "save_relatorio", **MARKET)
    assert "again and again" in refused(casa) and await listed(ana) == []


async def test_what_is_missing_is_asked_for_and_nothing_is_done_before(casa, ana):
    question = {"question": "De quanto em quanto tempo, Ana?", "options": ["Todo dia", "Toda semana", "Todo mês"]}
    await told(casa, ana, "quero um relatório do mercado", use(("save_relatorio", {"name": "Mercado", "text": "Quanto gastamos com mercado"})), use(("ask_question", question)))
    assert "how often" in refused(casa) and await listed(ana) == []
    # Nor does the model choose it.
    await asks(casa, ana, "faz um relatório do mercado", "save_relatorio", **MARKET)
    assert "how often" in refused(casa) and await listed(ana) == []
    await asks(casa, ana, "toda semana", "save_relatorio", **MARKET)
    assert await when(ana) == [("Mercado", "week", 0, "08:00", False)]


async def test_with_ten_on_nothing_is_created_and_the_model_is_told_why(casa, ana):
    for n in range(10):
        await created(ana, name=f"Relatório {n}")
    await asks(casa, ana, SUNDAYS, "save_relatorio", **MARKET)
    assert "10 relatorios come already" in refused(casa) and len(await listed(ana)) == 10
    # A paused one makes room, and does not come back when that is taken.
    await asks(casa, ana, "pausa o Relatório 0", "save_relatorio", relatorio="Relatório 0", paused=True)
    await asks(casa, ana, SUNDAYS, "save_relatorio", **MARKET)
    await asks(casa, ana, "volta com o Relatório 0", "save_relatorio", relatorio="Relatório 0", paused=False)
    assert "10 relatorios come already" in refused(casa) and len(await listed(ana)) == 11


async def test_one_of_the_same_name_is_not_made_twice(casa, ana):
    await created(ana, name="Mercado", every="week")
    await asks(casa, ana, SUNDAYS, "save_relatorio", **MARKET)
    assert "'Mercado' already" in refused(casa) and len(await listed(ana)) == 1


# --- changing, pausing -----------------------------------------------------------------------------------


async def test_one_changes_at_once_and_the_line_says_what_it_was(casa, ana, bruno):
    one = await created(ana, name="Mercado", every="week", day=0)
    await asks(casa, bruno, "passa o relatório de domingo para as 10", "save_relatorio", relatorio="mercado", time="10:00")
    assert await last(ana) == (
        "✅ Relatório alterado: Mercado. Quando: antes todo domingo às 8:00, agora todo domingo às 10:00. O próximo chega no dia 6 de dezembro.",
        {"of": "relatorio", "id": one["id"], "removing": False},
    )
    assert await when(ana) == [("Mercado", "week", 0, "10:00", False)]
    # What was not spoken of stays: the hour, when the day changes.
    await asks(casa, ana, "melhor toda segunda", "save_relatorio", relatorio="Mercado", day=1)
    assert await when(ana) == [("Mercado", "week", 1, "10:00", False)]
    await asks(casa, ana, "melhor todo mês", "save_relatorio", relatorio="Mercado", every="month")
    assert await when(ana) == [("Mercado", "month", 1, "10:00", False)]
    await asks(casa, ana, "chama de Feira e conta só o total", "save_relatorio", relatorio="Mercado", name="Feira", text="Só o total")
    assert (await last(ana))[0] == (
        '✅ Relatório alterado: Feira. Nome: antes Mercado, agora Feira. O que conta: antes "Quanto a gente gastou ontem, por categoria", agora "Só o total".'
    )
    await asks(casa, ana, "chama de Feira", "save_relatorio", relatorio="Feira", name="Feira")
    assert "it is so already" in refused(casa)


async def test_an_hour_nobody_said_changes_nothing(casa, ana):
    await created(ana, name="Mercado", every="week", day=0)
    await asks(casa, ana, "muda o horário do relatório do mercado", "save_relatorio", relatorio="Mercado", time="10:00")
    assert "they did not say" in refused(casa) and await when(ana) == [("Mercado", "week", 0, "08:00", False)]


async def test_a_day_for_one_of_every_day_needs_how_often(casa, ana):
    await created(ana, name="Gastos")
    await asks(casa, ana, "o relatório Gastos só na sexta", "save_relatorio", relatorio="Gastos", day=5)
    assert "every" in refused(casa) and await when(ana) == [("Gastos", "day", None, "08:00", False)]


async def test_one_is_paused_and_goes_on_at_once(casa, ana):
    one = await created(ana, name="Mercado", every="week", day=0)
    await asks(casa, ana, "pausa o relatório do mercado", "save_relatorio", relatorio="Mercado", paused=True)
    assert await last(ana) == ("✅ Relatório pausado: Mercado.", {"of": "relatorio", "id": one["id"], "removing": False})
    assert await when(ana) == [("Mercado", "week", 0, "08:00", True)]
    await asks(casa, ana, "pode voltar com ele, às 9", "save_relatorio", relatorio="Mercado", paused=False, time="09:00")
    assert (await last(ana))[0] == (
        "✅ Relatório ativo de novo: Mercado. Quando: antes todo domingo às 8:00, agora todo domingo às 9:00. O próximo chega no dia 6 de dezembro."
    )


async def test_what_somebody_changed_meanwhile_stays(casa, ana, bruno):
    one = await created(ana, name="Mercado", every="week", day=0)

    async def respond(messages):
        if len(casa.llm.requests) == 1:
            assert (await change(bruno, one, text="Só o total")).status_code == 200
            return use(("save_relatorio", {"relatorio": "Mercado", "time": "10:00"}))
        return say("-")

    casa.llm.respond = respond
    await told(casa, ana, "o relatório do mercado agora é às 10")
    [now] = await listed(ana)
    assert (now["text"], now["time"]) == ("Só o total", "10:00")
    assert (await change(bruno, one, name="Feira")).status_code == 409


async def test_one_that_is_not_there_is_not_changed(casa, ana):
    await asks(casa, ana, "pausa o relatório do lazer", "save_relatorio", relatorio="Lazer", paused=True)
    assert "no relatorio yet" in refused(casa)
    await created(ana, name="Mercado")
    await asks(casa, ana, "pausa o relatório do lazer", "save_relatorio", relatorio="Lazer", paused=True)
    assert "'Mercado'" in refused(casa) and not (await listed(ana))[0]["paused"]


async def test_the_model_knows_the_ones_there_are(casa, ana):
    await told(casa, ana, "nheww, bom dia", say("Bom dia, Ana."))
    assert "# Relatórios" not in asked(casa)
    await created(ana, name="Mercado", every="week", day=0)
    await change(ana, await created(ana, name="Mês", every="month", day=1), paused=True)
    await told(casa, ana, "nheww, quando vem o relatório?", say("No domingo, às 8:00."))
    known = asked(casa).split("# Relatórios")[1].split("\n# ")[0]
    assert '- "Mercado" · every week, day 0, at 08:00 · next 2026-12-06 · tells "Quanto a gente gastou ontem, por categoria"' in known
    assert '- "Mês" · every month, day 1, at 08:00 · paused · tells' in known


# --- removing --------------------------------------------------------------------------------------------


async def test_one_is_removed_with_the_button_alone(casa, ana, bruno):
    one = await created(ana, name="Mercado")
    result = await asks(casa, ana, "não quero mais o relatório do mercado", "offer_removal", what="relatorio", name="mercado")
    assert result["ok"] and len(await listed(ana)) == 1
    assert await last(bruno) == ("Remover o relatório Mercado?", {"of": "relatorio", "id": one["id"], "removing": True})
    assert (await remove(bruno, one)).status_code == 200
    assert await last(ana) == ("Bruno removeu o relatório Mercado.", None)
    await asks(casa, ana, "não quero mais o relatório do mercado", "offer_removal", what="relatorio", name="Mercado")
    assert refused(casa) and (await items(ana))[-1]["opens"] is None
