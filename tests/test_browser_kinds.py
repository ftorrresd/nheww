"""What the form says of the four types of a lançamento, and where the app names one of them (#90), in a real browser."""

# ruff: noqa: F811 - pytest's fixtures are imported, and then asked for by name

from __future__ import annotations

import pytest
from playwright.async_api import Locator, Page, expect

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
    recorded,
    said,
)
from tests.test_browser_look import right

pytestmark = pytest.mark.browser

WHAT_EACH_IS = {
    "Gasto": "Dinheiro que saiu para pagar ou comprar alguma coisa. Conta como gasto.",
    "Receita": "Dinheiro que entrou, como o salário ou a parte que um amigo pagou. Conta como receita.",
    "Transferência interna": "Dinheiro que só mudou de lugar. Não conta como gasto nem como receita.",
    "Estorno": "Dinheiro que uma loja ou empresa devolveu. Diminui os gastos e não conta como receita.",
}


def button(page: Page | Locator, name: str) -> Locator:
    return page.get_by_role("button", name=name, exact=True)


@pytest.mark.parametrize("scheme", ["light", "dark"])
@pytest.mark.parametrize("screen", [PHONE, COMPUTER], ids=["phone", "computer"])
async def test_one_sentence_says_what_the_chosen_type_is(casa, new_page, screen, scheme):
    page = await new_page(**screen, color_scheme=scheme)
    await enter(page)
    await button(page, "Adicionar lançamento").click()
    types = page.get_by_role("dialog").get_by_role("group", name="Tipo")
    await expect(types.get_by_role("button")).to_have_text(list(WHAT_EACH_IS))
    for name, sentence in WHAT_EACH_IS.items():
        await button(types, name).click()
        # With the group for who comes to it, and at once for who has just chosen.
        await expect(types).to_have_accessible_description(sentence)
        await expect(types.locator("[aria-live=polite]")).to_have_text(sentence)
        if SHOTS:
            size = "phone" if screen is PHONE else "computer"
            await page.screenshot(path=f"{SHOTS}/kind-{name.split()[0]}-{size}-{scheme}.png", animations="disabled")
    await right(page)
    await accessible(page, "Conversa", screen, scheme)


async def test_the_type_and_the_way_to_pay_have_each_their_name(casa, new_page):
    # The money of one only changed place, by Pix. The other left by a bank transfer, and it is a gasto.
    await recorded(casa, counterparty="Bruno", kind="transfer", method="pix")
    await said(casa, 1, "e o almoço, 45")
    await recorded(casa, counterparty="Sabor Mineiro", method="bank_transfer")
    page = await new_page(**PHONE)
    await enter(page)
    lines = page.locator(".message.entry")
    await expect(lines.nth(0)).to_contain_text("Transferência interna registrada")
    await expect(lines.nth(0)).to_contain_text("Transferência interna · Restaurantes · Pix")
    await expect(lines.nth(1)).to_contain_text("Gasto registrado")
    await expect(lines.nth(1)).to_contain_text("Restaurantes · Transferência · Ana")

    await page.goto(page.url.split("#")[0] + "#/painel/tudo/lancamentos")
    await button(page, "Filtros").click()
    await expect(page.get_by_label("Tipo").locator("option")).to_have_text(["Todos", "Gastos", "Receitas", "Transferências internas", "Estornos"])
    methods = await page.get_by_label("Pagamento").locator("option").all_text_contents()
    assert "Transferência" in methods and "Transferência interna" not in methods


@pytest.mark.parametrize("width", [320, 390, 768, 941, 1280])
async def test_the_chosen_type_is_whole_in_the_filters(casa, new_page, width):
    page = await new_page(viewport={"width": width, "height": 800})
    await enter(page)
    await page.goto(page.url.split("#")[0] + "#/painel/tudo/lancamentos")
    await button(page, "Filtros").click()
    chosen = page.get_by_label("Tipo")
    await chosen.select_option("transfer")
    # A list says nothing of what it cuts: the words are measured in its own letters. The arrow takes some 20 px.
    room = """e => { const looks = getComputedStyle(e), pen = document.createElement("canvas").getContext("2d");
        pen.font = `${looks.fontWeight} ${looks.fontSize} ${looks.fontFamily}`;
        return e.clientWidth - parseFloat(looks.paddingLeft) - parseFloat(looks.paddingRight) - 20
            - pen.measureText(e.selectedOptions[0].text).width }"""
    assert await chosen.evaluate(room) >= 0
    await right(page)
