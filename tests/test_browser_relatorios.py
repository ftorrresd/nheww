"""The page of the relatórios in a real browser: the list, the form, trying one, and two people at once. What the program does
is in test_relatorios.py."""

# ruff: noqa: F811 - pytest's fixtures are imported, and then asked for by name

from __future__ import annotations

import re

import pytest
from playwright.async_api import Page, expect

from tests.helpers import say
from tests.test_browser import (  # noqa: F401
    COMPUTER,
    PHONE,
    SHOTS,
    accessible,
    bruno,
    casa,
    chromium,
    dev,
    enter,
    go,
    llm,
    new_page,
    playwright,
)
from tests.test_relatorios import at, change, created, listed, remove

pytestmark = pytest.mark.browser

ASKS = "Quanto gastamos, por categoria"


def form(page: Page):
    return page.get_by_role("dialog")


def button(where, name: str):
    return where.get_by_role("button", name=name, exact=True)


async def open_one(page: Page, name: str) -> None:
    await page.get_by_role("list", name="Relatórios").get_by_role("button", name=re.compile(name)).click()


async def test_one_is_created_tried_paused_and_removed(casa, bruno, llm, new_page):
    bruno = await casa.logged_in("Bruno")  # nheww began again, with a model
    page = await new_page(**PHONE)
    await enter(page)
    await go(page, "Relatórios")
    await expect(page.get_by_text("Vocês ainda não têm nenhum.")).to_be_visible()
    await button(page, "Novo relatório").click()
    # Nothing is saved without a name and a text.
    await button(form(page), "Salvar").click()
    await expect(form(page).get_by_label("Nome")).to_be_focused()
    await expect(form(page).get_by_role("alert")).to_have_text("Dê um nome para o relatório.")
    await form(page).get_by_label("Nome").fill("Resumo da semana")
    await button(form(page), "Testar agora").click()
    await expect(form(page).get_by_label("O que contar")).to_be_focused()
    # Each has its own day and hour when nobody says another.
    await expect(form(page).get_by_label("Hora")).to_have_value("08:00")
    await expect(form(page).get_by_label("Dia da semana")).to_have_count(0)
    await form(page).get_by_text("Todo mês", exact=True).click()
    await expect(form(page).get_by_label("Dia do mês")).to_have_value("1")
    await expect(form(page).get_by_text("Conta o que houve no mês anterior, a não ser que você peça outro período.")).to_be_visible()
    await form(page).get_by_text("Toda semana", exact=True).click()
    await expect(form(page).get_by_label("Dia da semana")).to_have_value("0")
    await form(page).get_by_label("O que contar").fill(ASKS)
    llm.queue(say("Vocês gastaram <b>R$ 160,00</b> na semana de 22 a 28 de novembro.\n<pre>Mercado        R$ 115,00\nRestaurantes    R$ 45,00</pre>"))
    await button(form(page), "Testar agora").click()
    await expect(form(page).get_by_role("table")).to_contain_text("R$ 115,00")
    # Its lines stay lines, as in the conversa.
    llm.queue(say("O maior foi o Mercado Bom Cesto.\nO menor foi o Café Aurora."))
    await button(form(page), "Testar de novo").click()
    second = form(page).get_by_text("O menor foi o Café Aurora.")
    await expect(second).to_be_visible()
    assert (await second.inner_text()).splitlines() == ["O maior foi o Mercado Bom Cesto.", "O menor foi o Café Aurora."]
    assert await listed(bruno) == []
    await button(form(page), "Salvar").click()
    await expect(form(page)).to_have_count(0)
    await expect(page.get_by_role("status").filter(has_text="Relatório criado.")).to_have_text("Relatório criado. O primeiro chega no dia 6 de dezembro às 8:00.")
    row = page.get_by_role("list", name="Relatórios").get_by_role("listitem")
    await expect(row).to_contain_text("Todo domingo às 8:00. Próximo: 6 de dezembro")

    await open_one(page, "Resumo da semana")
    await form(page).get_by_label("Pausado").check()
    await button(form(page), "Salvar").click()
    await expect(row).to_contain_text("Pausado")
    [one] = await listed(bruno)
    assert one["paused"] and (one["every"], one["day"], one["time"], one["text"]) == ("week", 0, "08:00", ASKS)

    await open_one(page, "Resumo da semana")
    await button(form(page), "Remover").click()
    await expect(form(page).get_by_role("heading", name="Remover o relatório Resumo da semana?")).to_be_visible()
    await button(form(page), "Voltar").click()
    await button(form(page), "Remover").click()
    await button(form(page), "Remover").click()
    await expect(page.get_by_text("Você removeu o relatório Resumo da semana.")).to_be_visible()
    assert await listed(bruno) == []


async def test_what_two_people_change_at_once_is_chosen_by_the_second(casa, bruno, new_page):
    page = await new_page(**COMPUTER)
    await enter(page)
    one = await created(bruno, name="Gastos do dia")
    await go(page, "Relatórios")
    await open_one(page, "Gastos do dia")
    await form(page).get_by_label("Hora").fill("09:30")
    one = (await change(bruno, one, every="week", day=1, time="07:00", text="Só o mercado")).json()["relatorios"][0]
    await expect(form(page).get_by_role("alert")).to_contain_text("Bruno mudou este relatório enquanto você editava.")
    await expect(form(page).get_by_label("O que contar")).to_have_value("Só o mercado")
    await button(form(page), "Salvar").click()
    await expect(form(page).get_by_text("Escolha primeiro entre o seu e o que a outra pessoa mudou.")).to_be_visible()
    await expect(form(page).get_by_text("Mudou para toda segunda-feira às 7:00")).to_be_visible()
    await button(form(page), "Manter o meu: Quando chega").click()
    await button(form(page), "Salvar").click()
    await expect(form(page)).to_have_count(0)
    [now] = await listed(bruno)
    assert (now["every"], now["day"], now["time"], now["text"]) == ("day", None, "09:30", "Só o mercado")
    # One that is removed under the form.
    await open_one(page, "Gastos do dia")
    await remove(bruno, now)
    await expect(form(page).get_by_role("alert")).to_have_text("Este relatório não está mais na lista.")
    await button(form(page).locator(".buttons"), "Fechar").click()
    await expect(page.get_by_text("Vocês ainda não têm nenhum.")).to_be_visible()


@pytest.mark.parametrize("scheme", ["light", "dark"])
@pytest.mark.parametrize("screen", [PHONE, COMPUTER], ids=["phone", "computer"])
async def test_the_page_and_the_form_are_accessible(casa, bruno, llm, new_page, screen, scheme):
    bruno = await casa.logged_in("Bruno")
    page = await new_page(**screen, color_scheme=scheme)
    await enter(page)

    async def shot(name: str) -> None:
        if SHOTS:
            await page.screenshot(path=f"{SHOTS}/{name}-{'phone' if screen is PHONE else 'computer'}-{scheme}.png")

    async def check(name: str, heading: str) -> None:
        await shot(name)
        await accessible(page, heading, screen, scheme)

    await go(page, "Relatórios")
    await expect(page.get_by_text("Vocês ainda não têm nenhum.")).to_be_visible()
    await check("relatorios-none", "Relatórios")
    await created(bruno, name="Gastos do dia")
    await created(bruno, name="Resumo da semana com as faturas dos cart", every="week", day=0)
    paused = await created(bruno, name="Fechamento do mês", every="month", day=31, time="19:30")
    await change(bruno, paused, paused=True)
    await expect(page.get_by_text("Pausado")).to_be_visible()
    await check("relatorios-list", "Relatórios")
    await open_one(page, "Resumo da semana")
    llm.queue(say("Vocês gastaram <b>R$ 160,00</b> na semana de 22 a 28 de novembro.\n<pre>Mercado        R$ 115,00\nRestaurantes    R$ 45,00</pre>"))
    await check("relatorios-form", "Editar relatório")
    await button(form(page), "Testar agora").click()
    await expect(form(page).get_by_role("table")).to_be_visible()
    await form(page).get_by_role("table").evaluate("e => e.scrollIntoView({block: 'center'})")
    await check("relatorios-try", "Editar relatório")
    await button(form(page), "Remover").click()
    await expect(form(page).get_by_role("heading", name="Remover o relatório")).to_be_visible()
    await shot("relatorios-remove")
    await page.keyboard.press("Escape")
    if screen is PHONE:
        await page.locator(".tabs").get_by_role("link", name="Conversa").click()
    else:
        await go(page, "Conversa")
    llm.queue(say("Ontem vocês gastaram <b>R$ 160,00</b>.\n<pre>Mercado        R$ 115,00\nRestaurantes    R$ 45,00</pre>"))
    await at(casa, "2026-12-02")
    await expect(page.locator(".conversa .message").filter(has_text="Gastos do dia").locator("b.title")).to_have_text("Gastos do dia")
    await shot("relatorios-conversa")
