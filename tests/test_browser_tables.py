"""The tables nheww writes in its answers (#51), in a real browser."""

# ruff: noqa: F811 - pytest's fixtures are imported, and then asked for by name

from __future__ import annotations

import pytest
from playwright.async_api import Locator, Page, expect

from nheww.conversa import StoredConversa
from nheww.models import Inbound
from nheww.text import to_html
from tests.test_browser import (  # noqa: F401
    COMPUTER,
    PHONE,
    SHOTS,
    accessible,
    casa,
    chromium,
    dev,
    enter,
    new_page,
    playwright,
    quote,
    said,
)
from tests.test_browser_menu import action, hold, menu

pytestmark = pytest.mark.browser

LONG = "Mercado, feira e tudo o que se compra para a casa durante a semana"
# As a model aligns them: badly, with one space or with many, with leaders, a rule and a total.
SPENDING = f"""Em novembro vocês gastaram <b>R$ 1.236.103,40</b>, por categoria:
<pre>Restaurantes   R$ 890,00
{LONG} R$ 1.234.567,90
Casa                    R$ 45,50
Loja 24 ........ R$ 600,00
Roupas  -R$ 200,00
-----------------------
Total R$ 1.236.103,40</pre>
Mercado foi o maior."""
MONTHS = """<pre>Categoria      Outubro      Novembro   Parte
Mercado   R$ 1.100,00  R$ 1.234,56   62%
Farmácia  -   R$ 45,00  2%
Total   R$ 1.100,00   R$ 1.279,56</pre>"""


async def says(casa, text: str) -> None:
    await StoredConversa(casa.store).say(to_html(text))


def rows(page: Page, table: int = 0) -> Locator:
    return page.get_by_role("table").nth(table).get_by_role("row")


async def cells(page: Page, table: int = 0) -> list[list[str]]:
    return await rows(page, table).evaluate_all("all => all.map(row => [...row.children].map(cell => cell.textContent))")


ENDS = """all => all.map(cell => { const range = document.createRange(); range.selectNodeContents(cell);
    return Math.round(range.getBoundingClientRect().right) })"""


@pytest.mark.parametrize("scheme", ["light", "dim", "dark"])
@pytest.mark.parametrize("screen", [PHONE, COMPUTER], ids=["phone", "computer"])
async def test_the_amounts_end_at_the_same_place(casa, new_page, screen, scheme):
    await says(casa, SPENDING)
    await says(casa, MONTHS)
    page = await new_page(**screen, color_scheme=scheme)
    await enter(page)
    assert await cells(page) == [
        ["Restaurantes", "R$ 890,00"], [LONG, "R$ 1.234.567,90"], ["Casa", "R$ 45,50"], ["Loja 24", "R$ 600,00"],
        ["Roupas", "-R$ 200,00"], ["Total", "R$ 1.236.103,40"],
    ]  # fmt: skip
    assert await cells(page, 1) == [
        ["Categoria", "Outubro", "Novembro", "Parte"], ["Mercado", "R$ 1.100,00", "R$ 1.234,56", "62%"],
        ["Farmácia", "-", "R$ 45,00", "2%"], ["Total", "R$ 1.100,00", "R$ 1.279,56", ""],
    ]  # fmt: skip
    for width in (320, 390, screen["viewport"]["width"]):
        await page.set_viewport_size({"width": width, "height": 700})
        ends = await page.get_by_role("table").first.get_by_role("cell").evaluate_all(ENDS)
        assert len(set(ends)) == 1, width
        for column in (0, 1):
            last = await rows(page, 1).evaluate_all("(all, n) => all.map(row => row.children[n + 1]).filter(cell => cell.textContent)", column)
            assert len(last) == 4
            ends = await rows(page, 1).evaluate_all(f"(all, n) => ({ENDS})(all.map(row => row.children[n + 1]))", column)
            assert len(set(ends)) == 1, (width, column)
        # Nothing is wider than its bubble, and no figure is broken.
        if SHOTS:
            await page.screenshot(path=f"{SHOTS}/tables-{width}-{'touch' if screen is PHONE else 'mouse'}-{scheme}.png")
        out = """() => [...document.querySelectorAll('.messages, .bubble, .bubble td')]
            .filter(e => e.scrollWidth > e.clientWidth + 1).map(e => e.outerHTML)"""
        assert await page.evaluate(out) == []
        lines = """all => all.map(e => { const range = document.createRange(); range.selectNodeContents(e); return range.getClientRects().length })"""
        assert max(await page.locator("td").evaluate_all(lines)) == 1
    await page.set_viewport_size(screen["viewport"])
    await accessible(page, "Conversa", screen, scheme)


async def test_a_screen_reader_gets_each_name_with_its_amount(casa, new_page):
    await says(casa, MONTHS)
    page = await new_page(**PHONE)
    await enter(page)
    await expect(page.get_by_role("columnheader")).to_have_text(["Categoria", "Outubro", "Novembro", "Parte"])
    await expect(page.get_by_role("rowheader")).to_have_text(["Mercado", "Farmácia", "Total"])


async def test_without_a_block_wide_gaps_are_a_table_too(casa, new_page):
    await says(casa, "Os maiores:\nSabor Mineiro     R$ 45,00\nLoja Azul   R$ 1.200,00\nNada mais.")
    await says(casa, "Em outubro foram R$ 90,00\nEm novembro foram R$ 120,00")
    await said(casa, 1, "pão    3,00\nleite  12,00")  # people's messages stay as they typed them
    page = await new_page(**PHONE)
    await enter(page)
    await expect(page.locator(".bubble")).to_have_count(3)
    await expect(page.get_by_role("table")).to_have_count(1)
    assert await cells(page) == [["Sabor Mineiro", "R$ 45,00"], ["Loja Azul", "R$ 1.200,00"]]
    assert await page.locator(".bubble .text").last.inner_text() == "pão    3,00\nleite  12,00"


async def test_spaces_after_the_currency_sign_belong_to_the_figure(casa, new_page):
    # As the real model wrote them
    await says(casa, """Neste ano, até hoje:
<pre>Janeiro     R$   800,45
Fevereiro   R$   877,15
Março       R$   760,50</pre>""")
    await says(casa, """<pre>Março (até 18/03)     R$ 760,50
Fevereiro (até 18/02) R$ 575,90</pre>""")
    await says(casa, "Janeiro     R$   800,45\nFevereiro   R$ 1.877,15")
    await says(casa, """<pre>Abril   -R$   45,00   R$      -
Maio    R$  -  45,00  R$    300,00 de R$   500,00
Junho   - R$   45,00  R$  5,00</pre>""")
    place = (await casa.store.conversa())[0]["id"]
    await casa.store.receive(Inbound(1, text="obrigada", reply_to=place))
    page = await new_page(**PHONE)
    await enter(page)
    await expect(page.get_by_role("table")).to_have_count(4)
    assert await cells(page) == [["Janeiro", "R$ 800,45"], ["Fevereiro", "R$ 877,15"], ["Março", "R$ 760,50"]]
    assert await cells(page, 1) == [["Março (até 18/03)", "R$ 760,50"], ["Fevereiro (até 18/02)", "R$ 575,90"]]
    assert await cells(page, 2) == [["Janeiro", "R$ 800,45"], ["Fevereiro", "R$ 1.877,15"]]
    assert await cells(page, 3) == [
        ["Abril", "-R$ 45,00", "R$ -"], ["Maio", "R$ -45,00", "R$ 300,00 de R$ 500,00"], ["Junho", "-R$ 45,00", "R$ 5,00"],
    ]  # fmt: skip
    await expect(quote(page, "obrigada")).to_contain_text("Neste ano, até hoje: Janeiro R$ 800,45; Fevereiro R$ 877,15; Março R$ 760,50")
    if SHOTS:
        await page.locator(".messages").evaluate("e => e.scrollTop = 0")
        await page.screenshot(path=f"{SHOTS}/tables-real-390.png")


async def test_what_was_used_of_a_cota_is_one_figure(casa, new_page):
    await says(casa, "<pre>Mercado   R$ 300,00 de R$ 500,00   60%\nRestaurantes e bares R$ 1.250,00 de R$ 1.000,00 125%\nTotal  R$ 1.550,00</pre>")
    page = await new_page(**PHONE)
    await enter(page)
    assert await cells(page) == [
        ["Mercado", "R$ 300,00 de R$ 500,00", "60%"],
        ["Restaurantes e bares", "R$ 1.250,00 de R$ 1.000,00", "125%"], ["Total", "R$ 1.550,00", ""],
    ]  # fmt: skip
    for width in (320, 390):
        await page.set_viewport_size({"width": width, "height": 700})
        if SHOTS:
            await page.screenshot(path=f"{SHOTS}/tables-cotas-{width}.png")
        out = "() => [...document.querySelectorAll('.messages, .bubble, .bubble td')].filter(e => e.scrollWidth > e.clientWidth + 1).length"
        assert await page.evaluate(out) == 0


async def test_a_block_that_is_no_table_and_markup_are_shown_as_text(casa, new_page):
    await says(casa, "O texto da nota:\n<pre>CNPJ 00.000\n  Rua   das Flores, sem número &lt;img src=x&gt;</pre>")
    await says(casa, '<pre><img src=x onerror="alert(1)">  R$ 1,00\n<b>Casa</b>  R$ 2,00</pre>')
    page = await new_page(**PHONE)
    await enter(page)
    await expect(page.locator(".text pre")).to_have_text("CNPJ 00.000\n  Rua   das Flores, sem número <img src=x>", use_inner_text=True)
    assert await cells(page) == [['<img src=x onerror="alert(1)">', "R$ 1,00"], ["Casa", "R$ 2,00"]]
    await expect(page.locator(".messages img:not([role])")).to_have_count(0)


async def test_copied_quoted_and_in_the_menu(casa, new_page):
    await says(casa, "Novembro:\n<pre>Mercado    R$ 1,00\nCasa  R$ 20,00</pre>\nSó isso.")
    await casa.store.receive(Inbound(1, text="obrigada", reply_to=1))
    page = await new_page(**PHONE, permissions=["clipboard-read", "clipboard-write"])
    await enter(page)
    await expect(quote(page, "obrigada")).to_have_text("Em resposta a nheww Novembro: Mercado R$ 1,00; Casa R$ 20,00. Só isso.")
    await hold(page, page.locator(".bubble").first)
    await expect(menu(page).get_by_role("row")).to_have_count(2)
    if SHOTS:
        await page.screenshot(path=f"{SHOTS}/menu.png")
    await action(page, "Copiar").tap()
    assert await page.evaluate("navigator.clipboard.readText()") == "Novembro:\nMercado    R$ 1,00\nCasa  R$ 20,00\nSó isso."
    # Selected by hand on a computer: a line for each row, and a tab between name and amount.
    page = await new_page(**COMPUTER)
    await enter(page)
    selected = "() => { getSelection().selectAllChildren(document.querySelector('.bubble table')); return getSelection().toString() }"
    assert (await page.evaluate(selected)).strip() == "Mercado\tR$ 1,00\nCasa\tR$ 20,00"
