"""Estornos in a real browser: the words that tell one from a purchase, and a categoria, a person or a month
that got back more than was spent. What the figures are is in test_estornos.py."""

# ruff: noqa: F811 - pytest's fixtures are imported, and then asked for by name

from __future__ import annotations

import pytest
from playwright.async_api import expect

from nheww.conversa import StoredConversa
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
from tests.test_painel import entry
from tests.test_painel_page import figure, heading, month

pytestmark = pytest.mark.browser

SHOP = "Loja Azul"
COAT = {"kind": "refund", "amount": 200, "counterparty": SHOP, "category": "Roupas", "method": "credit_card"}


async def pending(casa) -> None:
    draft = {"kind": "refund", "amount": "90.00", "counterparty": "Loja Verde", "date": "2026-12-01", "currency": "BRL"}
    thread = await casa.store.create_thread(1)
    await StoredConversa(casa.store).ask("Isso que a Loja Verde devolveu era de quê, Ana?", ["Roupas", "Casa"], draft=draft, person=1, thread_id=thread, told_at=casa.now)


async def test_the_line_says_in_words_that_it_is_an_estorno(casa, bruno, new_page):
    await recorded(casa, **COAT)
    page = await new_page(**PHONE)
    await enter(page)
    await expect(line(page, SHOP).locator(".meta")).to_have_text("Estorno, Roupas, Crédito")
    await expect(line(page, SHOP).get_by_role("button", expanded=False)).to_have_accessible_name("Registrado Loja Azul Estorno, Roupas, Crédito devolvido, R$ 200,00")
    await expect(line(page, SHOP).get_by_role("button", name="Responder ao lançamento Loja Azul, R$ 200,00 de estorno")).to_have_count(1)
    await expect(line(page, SHOP).get_by_role("button", name="Reagir ao lançamento Loja Azul, R$ 200,00 de estorno")).to_have_count(1)
    item = await open_line(page, SHOP)
    await expect(item.get_by_role("term").filter(has_text="Quem recebeu")).to_be_visible()
    await item.get_by_role("button", name="Editar").click()
    await expect(page.get_by_role("dialog").get_by_label("Quem devolveu")).to_have_value(SHOP)
    await expect(page.get_by_role("dialog").get_by_label("Parcelas")).to_have_count(0)


async def test_more_back_than_spent_is_said_in_words(casa, new_page):
    await entry(casa, "300", "2026-11-10")
    await entry(casa, "80", shop=SHOP, category="Roupas")
    await entry(casa, "200", kind="refund", shop=SHOP, category="Roupas")
    page = await new_page(**PHONE)
    await enter(page)
    top = page.get_by_role("navigation", name="Painel").get_by_role("link")
    await expect(top).to_have_accessible_name("De volta em dezembro R$ 120,00")
    if SHOTS:
        await page.screenshot(path=f"{SHOTS}/top-phone-light.png")
    await top.click()
    await expect(page.locator(".summary .spending")).to_have_text("Voltou até hoje, 1º de dezembro R$ 120,00")
    await expect(figure(page, "Roupas")).to_be_visible()
    await expect(figure(page, "Sobra até agora R$ 120,00")).to_be_visible()
    for part in ("Roupas", "Ana", "Pix"):
        await expect(figure(page, part)).to_have_accessible_name(f"{part} voltou R$ 120,00")
    await expect(month(page, "Dezembro de 2026")).to_have_accessible_name("Dezembro de 2026: voltou R$ 120,00")
    assert "-" not in await page.locator(".painel").inner_text()
    await figure(page, "Roupas").click()
    await expect(page.locator(".total")).to_have_text("voltou R$ 120,00")
    await expect(page.get_by_text("Dezembro, 2 lançamentos. Os estornos (+) passaram do que foi gasto")).to_be_visible()


async def test_a_list_with_an_estorno_says_that_it_is_taken_off(casa, new_page):
    await entry(casa, "300", shop=SHOP, category="Roupas")
    await entry(casa, "200", kind="refund", shop=SHOP, category="Roupas")
    page = await new_page(**PHONE)
    await enter(page)
    await page.goto(page.url.split("#")[0] + "#/painel/2026-12/spending")
    await expect(heading(page, "Saiu")).to_be_visible()
    await expect(page.locator(".total")).to_have_text("R$ 100,00")
    await expect(page.get_by_text("Dezembro, 2 lançamentos. Os estornos (+) já estão descontados")).to_be_visible()


@pytest.mark.parametrize("scheme", ["light", "dark"])
@pytest.mark.parametrize("screen", [PHONE, COMPUTER], ids=["phone", "computer"])
async def test_estornos_are_accessible(casa, bruno, new_page, screen, scheme):
    for when, amount in (("2026-07-10", "220"), ("2026-08-10", "310"), ("2026-09-10", "150"), ("2026-11-10", "300")):
        await entry(casa, amount, when)
    await entry(casa, "90", "2026-10-10", kind="refund", shop=SHOP, category="Roupas")
    await entry(casa, "210.40", shop="Energia do Vale", category="Contas", method="boleto", person=2)
    await recorded(casa, amount=80, counterparty=SHOP, category="Roupas", method="credit_card")
    await recorded(casa, **COAT)
    await pending(casa)
    page = await new_page(**screen, color_scheme=scheme)
    await enter(page)

    async def check(name: str) -> None:
        await page.evaluate(AXE.read_text(encoding="utf-8"))
        found = await page.evaluate("axe.run()")
        assert [(v["id"], [n["html"] for n in v["nodes"]]) for v in found["violations"]] == []
        assert await page.evaluate("document.documentElement.scrollWidth <= innerWidth")
        if SHOTS:
            await page.screenshot(path=f"{SHOTS}/{name}-{'phone' if screen is PHONE else 'computer'}-{scheme}.png")

    await line(page, SHOP).last.get_by_role("button", expanded=False).click()
    await check("line")
    base = page.url.split("#")[0]
    await page.goto(base + "#/painel")
    await expect(figure(page, "Roupas voltou R$ 120,00")).to_be_visible()
    await check("painel")
    await month(page, "Outubro de 2026").click()
    await expect(page.locator(".summary .spending")).to_be_visible()
    await check("month")
    await page.goto(base + "#/painel/2026-12")
    await figure(page, "Roupas").click()
    await expect(page.locator(".total")).to_be_visible()
    await check("behind")
