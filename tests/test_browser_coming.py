"""The coming months in a real browser (#28): the three figures of one, what this month still expects, the
columns, and what is behind a figure. How it is worked out is in test_coming.py."""

# ruff: noqa: F811 - pytest's fixtures are imported, and then asked for by name

from __future__ import annotations

import pytest
from playwright.async_api import expect

from nheww.fixos import Given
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
    new_page,
    playwright,
)
from tests.test_browser_fixos import POWER, RENT, SALARY, fixo
from tests.test_browser_look import MARKS, right
from tests.test_painel import entry
from tests.test_painel_page import figure, heading, month

pytestmark = pytest.mark.browser


@pytest.fixture
async def planned(casa, bruno):
    """1 December. The month has 760,50 out. January: 5.200,00 in, about 2.990,00 committed."""
    fixo(casa, SALARY, "income")
    fixo(casa, RENT)
    fixo(casa, POWER)
    fixo(casa, Given("Academia", "Academia Corpo Ativo", "Saúde", 12, 9000, False), month="2027-03")
    await entry(casa, "460.50")
    await entry(casa, "300", shop="Loja Casa Nova", category="Casa", method="credit_card")
    await entry(casa, "300", "2027-01-01", shop="Loja Casa Nova", category="Casa", method="credit_card")
    await entry(casa, "80", "2027-01-20", shop="Livraria Página Clara", category="Educação")
    return casa


async def go(page, place: str) -> None:
    await page.goto(f"{page.url.split('#')[0]}#/painel/{place}")


async def test_a_coming_month_says_what_is_free_and_each_figure_opens(planned, new_page):
    page = await new_page(**PHONE)
    await enter(page)
    await go(page, "2026-12")
    await page.get_by_role("button", name="Próximo mês").click()
    await expect(heading(page, "Janeiro de 2027")).to_be_visible()
    await expect(page.locator(".summary a")).to_have_text([
        "Fica livre, cerca de R$ 2.210,00", "Deve entrar R$ 5.200,00", "Já comprometido, cerca de R$ 2.990,00",
    ])  # fmt: skip
    await expect(page.get_by_text("Gastos por pessoa")).to_have_count(0)
    await expect(page.get_by_role("list", name="Por categoria")).to_contain_text("cerca de R$ 210,00")
    await figure(page, "Já comprometido").click()
    await expect(heading(page, "Já comprometido")).to_be_focused()
    await expect(page.locator(".total")).to_have_text("Cerca de R$ 2.990,00")
    await expect(page.get_by_text("Janeiro de 2027, 2 lançamentos, 2 previstos")).to_be_visible()
    await expect(page.get_by_role("list", name="Previstos").locator("b")).to_have_text(["Aluguel", "Luz"])
    await expect(page.get_by_role("list", name="Lançamentos").locator(".amount")).to_have_count(2)
    # It is as pale as all that is only expected.
    await go(page, "2027-01")
    pale = await page.locator(".summary").evaluate("e => getComputedStyle(e).backgroundColor")
    await go(page, "2026-12")
    filled = page.locator(".summary:not(.is-pale)")
    await expect(filled).to_be_visible()
    assert pale != await filled.evaluate("e => getComputedStyle(e).backgroundColor")
    assert pale == await page.locator(".until-the-end").evaluate("e => getComputedStyle(e).backgroundColor")
    await go(page, "2027-01/spending")
    # One can be paid ahead from here, and no longer waits.
    await page.get_by_role("button", name="Aluguel").click()
    await page.get_by_role("button", name="Já paguei").click()
    await expect(page.locator(".total")).to_have_text("Cerca de R$ 590,00")


async def test_this_month_says_apart_what_it_still_expects(planned, new_page):
    page = await new_page(**COMPUTER)
    await enter(page)
    await expect(figure(page, "Saiu até hoje, 1º de dezembro R$ 760,50")).to_be_visible()
    await expect(page.get_by_role("heading", name="Até o fim do mês")).to_be_visible()
    await expect(figure(page, "Ainda deve entrar R$ 5.200,00")).to_be_visible()
    await expect(figure(page, "Ainda deve sair, cerca de R$ 2.610,00")).to_be_visible()
    await figure(page, "Deve sobrar, cerca de R$ 1.829,50").click()
    await expect(page.locator(".total")).to_have_text("Cerca de R$ 1.829,50")
    await expect(page.get_by_role("list", name="Previstos").locator("b")).to_have_text(["Salário", "Aluguel", "Luz"])


async def test_the_columns_say_what_happened_and_what_is_expected(planned, new_page):
    page = await new_page(**PHONE)
    await enter(page)
    await go(page, "2026-12")
    now = month(page, "Dezembro de 2026")
    await expect(now).to_have_accessible_name("Dezembro de 2026: R$ 760,50 gastos até agora, e ainda devem sair R$ 2.610,00")
    await expect(now.locator(".grown")).to_have_count(2)
    await expect(now.locator(".sum")).to_have_text("3.371")
    await expect(month(page, "Janeiro de 2027")).to_have_accessible_name("Janeiro de 2027: cerca de R$ 2.990,00 já comprometidos")
    await expect(month(page, "Março de 2027")).to_be_attached()


async def test_a_month_with_nothing_and_one_with_nothing_expected_in(casa, bruno, new_page):
    page = await new_page(**PHONE)
    await enter(page)
    await go(page, "2027-01")
    await expect(page.get_by_text("Nada previsto neste mês.")).to_be_visible()
    fixo(casa, RENT)
    await expect(page.locator(".summary a").first).to_have_text("Já comprometido R$ 2.400,00")
    await expect(figure(page, "Vai faltar R$ 2.400,00")).to_be_visible()


@pytest.mark.parametrize("scheme", ["light", "dark"])
@pytest.mark.parametrize("width", [320, 390, 1280])
async def test_it_fits_and_can_be_read_at_every_width(planned, new_page, width, scheme):
    page = await new_page(viewport={"width": width, "height": 844 if width < 1000 else 900}, color_scheme=scheme)
    await enter(page)
    for place in ("2026-12", "2027-01", "2027-01/spending", "2026-12/still-left"):
        await go(page, place)
        await expect(page.locator(".until-the-end, .expected-ones").first).to_be_visible()
        await right(page)
        assert await page.evaluate(MARKS) == []
        await page.evaluate(AXE.read_text(encoding="utf-8"))
        found = await page.evaluate("axe.run()")
        assert [(v["id"], [n["html"] for n in v["nodes"]]) for v in found["violations"]] == [], place
        if SHOTS:
            name = place.replace("/", "-")
            await page.screenshot(path=f"{SHOTS}/{name}-{width}-{scheme}.png")
            if width == 390:
                await page.set_viewport_size({"width": 390, "height": 1900})
                await page.screenshot(path=f"{SHOTS}/{name}-whole-{scheme}.png")
                await page.set_viewport_size({"width": 390, "height": 844})
