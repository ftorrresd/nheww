"""A purchase in parcelas in a real browser: its line, its months, and what is done to one parcela or
to all of them. How it is divided and counted is in test_parcelas.py."""

# ruff: noqa: F811 - pytest's fixtures are imported, and then asked for by name

from __future__ import annotations

import re

import pytest
from playwright.async_api import Locator, Page, expect

from tests.test_browser import (  # noqa: F401
    AXE,
    COMPUTER,
    PHONE,
    SHOTS,
    bruno,
    casa,
    chromium,
    dev,
    enter,
    line,
    new_page,
    open_line,
    playwright,
    recorded,
)
from tests.test_painel_page import figure, heading, month

pytestmark = pytest.mark.browser

SHOP = "Loja Azul"


def listed(page: Page) -> Locator:
    """Its lines in the Painel: the one in the conversa is there too, behind it."""
    return page.locator(".painel .entry").filter(has_text=SHOP)


async def opened(item: Locator) -> Locator:
    await item.get_by_role("button", expanded=False).click()
    await expect(item.get_by_text(re.compile("^Registrado (por|em)"))).to_be_visible()
    return item


async def fridge(casa) -> int:
    """3.000,00 in ten, since October: it is 1 December."""
    today = casa.now
    casa.now = today.replace(month=10, day=10)
    number = await recorded(casa, amount=3000, counterparty=SHOP, category="Casa", method="credit_card", installments=10)
    casa.now = today
    return number


async def test_the_line_of_a_purchase_leads_to_its_months(casa, bruno, new_page):
    await fridge(casa)
    page = await new_page(**PHONE)
    await enter(page)
    await expect(line(page, SHOP)).to_have_count(1)
    await expect(line(page, SHOP).locator(".meta")).to_have_text("Casa, Crédito em 10x de R$ 300,00")
    item = await open_line(page, SHOP)
    await item.get_by_text("Ver as 10 parcelas").click()
    await expect(item.locator(".purchase li")).to_have_count(10)
    await item.get_by_role("link", name="5ª, 10/02/2027, a vencer R$ 300,00").click()
    await expect(heading(page, "Já comprometido")).to_be_visible()
    await expect(listed(page).locator(".meta")).to_have_text("Casa, Crédito, parcela 5 de 10, a vencer")
    await expect(listed(page).get_by_role("img", name="Ainda não chegou")).to_be_visible()
    await page.get_by_role("link", name="Painel").click()
    await expect(month(page, "Fevereiro de 2027")).to_have_accessible_name("Fevereiro de 2027: R$ 300,00 já comprometidos")
    await page.get_by_role("button", name="Ano").click()
    await expect(figure(page, "Já comprometido R$ 2.100,00")).to_be_visible()


async def test_a_running_year_says_apart_what_is_still_to_come(casa, new_page):
    await fridge(casa)
    casa.pass_time(days=31)
    page = await new_page(**PHONE)
    await enter(page)
    await page.goto(page.url.split("#")[0] + "#/painel/2027")
    await expect(figure(page, "Saiu até hoje, 1º de janeiro R$ 300,00")).to_be_visible()
    await figure(page, "Próximos meses R$ 1.800,00").click()
    await expect(heading(page, "Próximos meses")).to_be_focused()
    await expect(listed(page)).to_have_count(6)


async def test_one_parcela_or_the_purchase_is_corrected_and_the_months_that_are_over_are_told(casa, new_page):
    number = await fridge(casa)
    page = await new_page(**PHONE)
    await enter(page)
    await (await open_line(page, SHOP)).get_by_role("button", name="Editar a compra").click()
    form = page.get_by_role("dialog", name="Editar a compra")
    told = form.get_by_text("também vão mudar")
    await form.get_by_label("Descrição").fill("Geladeira nova")
    await expect(told).to_have_count(0)
    await form.get_by_label("Valor da compra em reais").fill("2.000")
    await expect(told).to_have_text("Os gastos de outubro e novembro de 2026 também vão mudar.")
    await form.get_by_label("Parcelas").select_option("4x")
    await form.get_by_role("button", name="Salvar").click()
    await expect(form).to_have_count(0)
    await expect(line(page, SHOP).locator(".meta")).to_have_text("Casa, Crédito em 4x de R$ 500,00, atualizado")

    # From one of them, in its month: that one, unless the person says otherwise.
    await page.goto(page.url.split("#")[0] + "#/painel/2026-12/spending")
    await (await opened(listed(page))).get_by_role("button", name="Editar").click()
    form = page.get_by_role("dialog")
    await expect(form.get_by_label("Só esta parcela")).to_be_checked()
    await expect(form.get_by_label("Parcelas", exact=True)).to_have_count(0)
    await form.get_by_label("Descrição").fill("Freezer")
    await form.get_by_label("Valor em reais").fill("510")
    await form.get_by_label("A compra toda (4 parcelas)").check()
    await expect(form.get_by_label("Valor da compra em reais")).to_have_value("2.000,00")
    await expect(form.get_by_label("Descrição")).to_have_value("Freezer")
    await form.get_by_label("Só esta parcela").check()
    await form.get_by_label("Valor em reais").fill("510")
    await form.get_by_role("button", name="Salvar").click()
    await expect(form).to_have_count(0)
    await expect(listed(page).locator(".amount")).to_contain_text("510,00")
    purchase = await casa.store.get_transaction(number, whole=True)
    assert (purchase["amount"], purchase["description"]) == ("2010.00", "Geladeira nova")


async def test_a_lancamento_of_a_month_that_is_over_is_divided_and_that_is_told(casa, new_page):
    today, casa.now = casa.now, casa.now.replace(month=11, day=10)
    await recorded(casa, method="credit_card")
    casa.now = today
    page = await new_page(**PHONE)
    await enter(page)
    await (await open_line(page)).get_by_role("button", name="Editar").click()
    form = page.get_by_role("dialog")
    await form.get_by_label("Parcelas").select_option("3x")
    await expect(form.get_by_role("status")).to_have_text("Os gastos de novembro de 2026 também vão mudar.")


async def test_one_parcela_or_the_purchase_is_excluded_and_brought_back(casa, new_page):
    number = await fridge(casa)
    page = await new_page(**PHONE)
    await enter(page)
    await page.goto(page.url.split("#")[0] + "#/painel/2026-12/spending")
    item = await opened(listed(page))
    await item.get_by_role("button", name="Excluir").click()
    asking = page.get_by_role("alertdialog", name="Excluir só esta parcela ou a compra toda?")
    await expect(asking.get_by_role("button", name="Manter")).to_be_focused()
    await asking.get_by_role("button", name="Excluir esta parcela").click()
    await expect(item.get_by_text("Excluído. Dá para desfazer até")).to_be_visible()
    assert (await casa.store.get_transaction(number, whole=True))["amount"] == "2700.00"
    await item.get_by_role("button", name="Desfazer a exclusão").click()
    await item.get_by_role("button", name="Excluir").click()
    await asking.get_by_role("button", name="Excluir a compra toda").click()
    await expect(item.get_by_text("As 10 parcelas voltam juntas.")).to_be_visible()
    assert (await casa.store.get_transaction(number, whole=True))["status"] == "void"
    await item.get_by_role("button", name="Desfazer a exclusão").click()
    await expect(item.get_by_role("button", name="Excluir")).to_be_focused()
    assert (await casa.store.get_transaction(number, whole=True))["amount"] == "3000.00"


@pytest.mark.parametrize("scheme", ["light", "dim", "dark"])
@pytest.mark.parametrize("screen", [PHONE, COMPUTER], ids=["phone", "computer"])
async def test_parcelas_are_accessible(casa, new_page, screen, scheme):
    await fridge(casa)
    page = await new_page(**screen, color_scheme=scheme)
    await enter(page)
    name = "phone" if screen is PHONE else "computer"

    async def check(what: str) -> None:
        await page.evaluate("Promise.all(document.getAnimations().map(a => a.finished))")
        await page.evaluate(AXE.read_text(encoding="utf-8"))
        if SHOTS:
            await page.screenshot(path=f"{SHOTS}/{what}-{name}-{scheme}.png")
        found = await page.evaluate("axe.run()")
        assert [(v["id"], [n["html"] for n in v["nodes"]]) for v in found["violations"]] == [], what
        small = "[...document.querySelectorAll('button, .purchase a, .purchase summary, .scope label, select')].filter(e => e.offsetHeight && e.offsetHeight < 44).map(e => e.outerHTML)"
        assert await page.evaluate(small) == []
        await page.set_viewport_size({"width": 320, "height": 568})
        wide = "Math.max(...['.messages', '.edit', '.painel'].map(s => document.querySelector(s)).filter(Boolean).map(e => e.scrollWidth - e.clientWidth), document.documentElement.scrollWidth - 320)"
        assert await page.evaluate(wide) == 0
        await page.set_viewport_size(screen["viewport"])

    await check("line")
    item = await open_line(page, SHOP)
    await item.locator(".purchase summary").click()
    await item.locator(".purchase li").last.scroll_into_view_if_needed()
    await check("purchase")
    await item.get_by_role("button", name="Excluir").click()
    await check("exclude-whole")
    await item.get_by_role("button", name="Manter").click()
    await item.get_by_role("button", name="Editar a compra").click()
    form = page.get_by_role("dialog")
    await form.get_by_label("Valor da compra em reais").fill("2.000")
    await form.get_by_role("status").scroll_into_view_if_needed()
    await check("edit-whole")
    await form.get_by_role("button", name="Cancelar").click()
    base = page.url.split("#")[0]
    await page.goto(base + "#/painel/2027-02")
    await expect(heading(page, "Fevereiro de 2027")).to_be_visible()
    await check("coming-month")
    await page.goto(base + "#/painel/2027-02/spending")
    row = await opened(listed(page))
    await check("coming-parcela")
    await row.get_by_role("button", name="Excluir").click()
    await check("exclude-one")
    await row.get_by_role("button", name="Manter").click()
    await row.get_by_role("button", name="Editar").click()
    await expect(form.get_by_label("Só esta parcela")).to_be_checked()
    await check("edit-one")
    await form.get_by_role("button", name="Cancelar").click()
    casa.pass_time(days=31)
    await page.goto(base + "#/painel/2027")
    await expect(figure(page, "Próximos meses")).to_be_visible()
    await check("year")
