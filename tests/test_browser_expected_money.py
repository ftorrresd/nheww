"""What an extrato confirms, adds up and links (#85), in a real browser: the line of a previsto in the conversa, the page of the conferência,
the Painel and the form. What nheww does is in test_expected_money.py."""

# ruff: noqa: F811 - pytest's fixtures are imported, and then asked for by name

from __future__ import annotations

from datetime import date

import pytest
from playwright.async_api import Page, expect

from nheww.metas import Metas
from tests.helpers import FakeLLM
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
    new_page,
    playwright,
)
from tests.test_browser_cartoes import button
from tests.test_browser_conferencias import NAME, give, item, part
from tests.test_browser_contas import conta
from tests.test_browser_fixos import RENT, SALARY, fixo
from tests.test_browser_look import right
from tests.test_browser_metas import meta

pytestmark = pytest.mark.browser

ROWS = [
    ("20261205", "5200.00", "Transferência recebida - HORIZONTE AZUL SERVICOS"),
    ("20261205", "-2400.00", "Pix enviado - IMOBILIARIA SOL LTDA"),
    ("20261208", "-300.00", "Aplicação RDB"),
    ("20261209", "-450.00", "Aplicação RDB"),
    *((f"202612{day:02}", "0.27", "RENDIMENTOS") for day in range(1, 13)),
    ("20261212", "-0.31", "IR S/ RENDIMENTOS"),
]


@pytest.fixture
async def expecting(casa, bruno):
    """The 12th: the rent and the salary wait in the conversa since the 5th, and there is money told for a meta."""
    casa.llm = FakeLLM()
    await casa.restart()
    conta(casa)
    fixo(casa, RENT)
    fixo(casa, SALARY, "income")
    casa.pass_time(days=4)
    await casa.tick()
    casa.pass_time(days=7)
    Metas(casa.store).put(meta(casa), 30000, date(2026, 12, 7), None, person=1, by=1)
    return casa


async def compared(casa, page: Page) -> None:
    await give(casa, page, *ROWS, first="20261201", last="20261212", bank="999", org="Banco Lua S.A.", agency="0417", number="83261-5")
    await button(item(page), "Pode conferir").click()
    await expect(item(page)).to_contain_text("Tudo conferido: 1 já estava certo, 4 incluídos.")


@pytest.mark.parametrize("scheme", ["light", "dark"])
@pytest.mark.parametrize("screen", [PHONE, COMPUTER], ids=["phone", "computer"])
async def test_what_is_confirmed_added_up_and_linked_reads_well(expecting, new_page, screen, scheme):
    page = await new_page(**screen, color_scheme=scheme)

    async def looks(name: str) -> None:
        await right(page)
        if SHOTS:
            size = "phone" if screen is PHONE else "computer"
            await page.screenshot(path=f"{SHOTS}/{name}-{size}-{scheme}.png", animations="disabled")

    await enter(page)
    await compared(expecting, page)
    rent = page.locator(".message.entry").filter(has_text="Imobiliária Sol").first
    await expect(rent).to_contain_text("2.400,00")
    await expect(rent).not_to_contain_text("adicionou")
    await looks("conversa")
    await rent.scroll_into_view_if_needed()
    await looks("line")

    await item(page).get_by_role("link", name="Ver a conferência").click()
    added = part(page, "Incluídos")
    await expect(added.locator(".message")).to_have_count(4)
    await expect(added).to_contain_text("Rendimentos: soma de 13 movimentações, 1º a 12 de dezembro")
    await expect(part(page, "Já estavam certos")).to_contain_text("Viagem")
    await expect(part(page, "Já estavam certos")).to_contain_text("No extrato: Aplicação RDB. Vocês contaram no dia 7 de dezembro")
    await looks("page")
    await page.get_by_role("heading", name="Já estavam certos").evaluate("one => one.scrollIntoView()")
    await looks("page-end")
    await accessible(page, NAME, screen, scheme)

    yields = added.locator(".message").filter(has_text="soma de 13")
    await yields.get_by_role("button", expanded=False).click()
    await button(yields, "Editar").click()
    form = page.get_by_role("dialog")
    await expect(form).to_contain_text("Soma de 13 movimentações do extrato.")
    await expect(form).to_contain_text("É o dia da última movimentação somada.")
    await looks("form")
    await page.keyboard.press("Escape")

    await page.goto(f"{page.url.partition('#')[0]}#/painel")
    await expect(page.get_by_text("5.202,93").first).to_be_visible()
    await looks("painel")


async def test_what_undoing_it_says(expecting, new_page):
    page = await new_page(**PHONE)
    await enter(page)
    await compared(expecting, page)
    await item(page).get_by_role("link", name="Ver a conferência").click()
    await button(page, "Desfazer conferência").click()
    await expect(page.get_by_role("alertdialog")).to_contain_text("4 lançamentos que vieram do extrato saem.")
    await button(page, "Desfazer").click()
    await expect(page.get_by_role("status").filter(has_text="Desfeita por Ana em")).to_be_visible()
    await expect(part(page, "No extrato").locator(".message")).to_have_count(len(ROWS))
