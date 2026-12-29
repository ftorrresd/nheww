"""The look of the app (#57) in a real browser: green for money only, what is close and what is apart, the
order of the Painel, and sizes at every width. How the colours differ is in test_browser_colours.py."""

# ruff: noqa: F811 - pytest's fixtures are imported, and then asked for by name

from __future__ import annotations

import re

import pytest
from playwright.async_api import Locator, Page, expect

from nheww.conversa import StoredConversa
from tests.helpers import say, use
from tests.test_browser import (  # noqa: F401
    COMPUTER,
    PHONE,
    bruno,
    bubble,
    casa,
    chromium,
    dev,
    enter,
    field,
    llm,
    new_page,
    playwright,
    recorded,
    said,
)
from tests.test_browser_colours import busy  # noqa: F401
from tests.test_browser_cotas import made
from tests.test_browser_fixos import POWER, fixo
from tests.test_painel import a_month, entry
from tests.test_painel_page import december, heading  # noqa: F401 - a fixture too

pytestmark = pytest.mark.browser

WIDTHS = [320, 390, 820, 1280]


@pytest.fixture
async def month(casa, bruno):
    """The 18th of December, with cotas, a fixo that is late, other months, and large amounts."""
    casa.pass_time(days=17)
    await a_month(casa)
    await entry(casa, "123456.78", "2026-12-02", shop="Construtora Horizonte Azul e Filhos", category="Casa")
    await entry(casa, "3410", "2026-11-10")
    await entry(casa, "900", "2027-01-05", category="Casa")
    await made(casa, 900, "Restaurantes")
    await made(casa, 100, "Energia")
    fixo(casa, POWER)
    return casa


def line(page: Page, name: str) -> Locator:
    """In the conversa: on a computer the Painel has some of them too."""
    return page.locator(".conversa .entry").filter(has_text=name)


def painel(page: Page) -> Locator:
    return page.locator(".painel")


async def opened(page: Page) -> None:
    await enter(page)
    if (page.viewport_size or {})["width"] < 1000:
        await page.locator(".month-line").click()
    await expect(heading(page, "Dezembro")).to_be_visible()


async def test_the_arrows_go_to_the_period_before_and_after(month, new_page):
    page = await new_page(**PHONE)
    await opened(page)
    before, after = page.get_by_role("button", name="Mês anterior"), page.get_by_role("button", name="Próximo mês")
    await before.click()
    await expect(heading(page, "Novembro")).to_be_visible()
    await expect(before).to_be_focused()  # to go on from there
    await after.click()
    await expect(heading(page, "Dezembro")).to_be_visible()
    await after.click()
    await expect(heading(page, "Janeiro de 2027")).to_be_visible()

    await page.get_by_role("button", name="Ano", exact=True).click()
    await page.get_by_role("button", name="Ano anterior").click()
    await expect(heading(page, "2026")).to_be_visible()
    await page.get_by_role("button", name="Próximo ano").click()
    await expect(heading(page, "2027")).to_be_visible()
    await page.get_by_role("button", name="Semana", exact=True).click()
    await page.get_by_role("button", name="Semana anterior").click()
    await expect(heading(page, "20 a 26 de dezembro")).to_be_visible()
    # Two dates have none before or after them.
    await page.get_by_role("button", name="Datas").click()
    await page.get_by_role("button", name="Ver", exact=True).click()
    await expect(page.get_by_role("button", name=re.compile("anterior|Próxim"))).to_have_count(0)


@pytest.mark.parametrize("screen", [PHONE, COMPUTER], ids=["phone", "computer"])
async def test_the_painel_begins_with_the_total_and_ends_with_the_categorias(month, new_page, screen):
    page = await new_page(**screen)
    await opened(page)
    parts = [
        heading(page, "Dezembro"),
        page.get_by_role("group", name="Período"),
        painel(page).get_by_role("link", name=re.compile("^Saiu")),
        painel(page).get_by_role("link", name=re.compile("^Entrou")),
        page.get_by_role("button", name="Adicionar lançamento"),
        page.get_by_role("heading", name="Cotas"),
        page.get_by_role("heading", name="Fixos"),
        page.get_by_role("heading", name="Gastos por mês"),
        page.get_by_role("heading", name="Gastos por categoria"),
    ]
    tops = [(await one.bounding_box())["y"] for one in parts]
    assert tops == sorted(tops) and len(set(tops)) == len(tops)
    beside = (await page.get_by_role("button", name="Próximo mês").bounding_box())["y"]
    assert abs(beside - tops[0]) < 12
    # The total is the largest thing there is.
    sizes = await painel(page).locator("h1, h2, b, a, button").evaluate_all("all => all.map(e => parseFloat(getComputedStyle(e).fontSize))")
    total = await parts[2].locator("b").evaluate("e => parseFloat(getComputedStyle(e).fontSize)")
    assert total == max(sizes) and sizes.count(total) == 1


async def test_what_is_left_of_a_cota_comes_first_and_a_month_has_its_amount(month, new_page):
    page = await new_page(**PHONE)
    await opened(page)
    food = page.locator(".cota").filter(has_text="Restaurantes")
    assert re.sub(r"\s+", " ", await food.text_content()).strip() == "Restaurantes restam R$ 748,60 R$ 151,40 de R$ 900"
    november = page.get_by_role("group", name="Gastos por mês").get_by_role("button", name="Novembro de 2026")
    await expect(november).to_contain_text("3.410")


# Every ground that is green, with what it is on. Greys lean a little to green: they have next to no colour.
GREEN = """() => [...document.querySelectorAll('body *')].flatMap(e => {
    const found = [getComputedStyle(e).backgroundColor, getComputedStyle(e).color];
    return found.filter(c => {
        const [r, g, b, a = 1] = c.match(/[\\d.]+/g).map(Number);
        return a && g > r && g >= b && (Math.max(r, g, b) - Math.min(r, g, b)) > 24;
    }).length && e.offsetWidth && !e.closest(MONEY) ? [e.outerHTML.slice(0, 160)] : [];
})"""
MONEY = ".line, .is-entry, .month-line, .card, .meter, .months, .money, .amount-field"


async def only_money_is_green(page: Page) -> None:
    assert await page.evaluate(GREEN.replace("MONEY", repr(MONEY))) == []


@pytest.mark.parametrize("scheme", ["light", "dark"])
async def test_green_is_on_money_and_nowhere_else(busy, new_page, scheme):
    page = await new_page(**COMPUTER, color_scheme=scheme)
    await only_money_is_green(page)  # the login
    await enter(page)
    await expect(line(page, "Luz")).to_be_visible()
    await field(page).fill("oi @")
    await only_money_is_green(page)
    await page.keyboard.press("Escape")
    await bubble(page, "caiu o salário").click(button="right")
    await only_money_is_green(page)
    await page.keyboard.press("Escape")
    await page.get_by_role("button", name="Adicionar lançamento").click()
    await expect(page.get_by_label("Valor em reais")).to_be_visible()
    await only_money_is_green(page)
    # The main button of what is about money is green, and any other has the colour of one's own messages.
    save = page.get_by_role("dialog").get_by_role("button", name="Salvar")
    own = await page.locator(".message.mine .bubble").first.evaluate("e => getComputedStyle(e).backgroundColor")
    assert await save.evaluate("e => getComputedStyle(e).backgroundColor") != own
    await page.keyboard.press("Escape")
    for name in ("Adicionar lançamento", "Mês"):
        button = page.get_by_role("button", name=name, exact=True)
        assert await button.evaluate("e => getComputedStyle(e).backgroundColor") == own
    await page.goto("/#conta")
    await expect(page.get_by_role("heading", name="Sua conta")).to_be_visible()
    await only_money_is_green(page)


async def test_a_lancamento_is_close_to_its_message_and_what_is_apart_is_further(casa, llm, bruno, new_page):
    llm.queue(use(("record_transaction", RECORD)), say("-"))
    await said(casa, 2, "bom dia")
    page = await new_page(**PHONE)
    await enter(page)
    await field(page).fill("paguei 45 no almoço no Sabor Mineiro, pix")
    await page.get_by_role("button", name="Enviar").click()
    await expect(line(page, "Sabor Mineiro")).to_be_visible()
    await said(casa, 2, "que delícia")
    await expect(bubble(page, "que delícia")).to_be_visible()
    card = await line(page, "Sabor Mineiro").locator(".line").bounding_box()
    above, below = await page.locator(".mine .bubble").bounding_box(), await bubble(page, "que delícia").bounding_box()
    assert card["x"] == 12 and card["width"] == PHONE["viewport"]["width"] - 24
    assert card["y"] - (above["y"] + above["height"]) == pytest.approx(4, abs=1)
    assert below["y"] - (card["y"] + card["height"]) == pytest.approx(14, abs=1)


RECORD = {
    "kind": "expense", "amount": 45, "description": "Almoço", "counterparty": "Sabor Mineiro", "category": "Restaurantes", "method": "pix",
}  # fmt: skip


async def test_names_are_in_the_ordinary_weight_and_nheww_has_its_mark(casa, bruno, new_page):
    await said(casa, 2, "bom dia")
    await StoredConversa(casa.store).say("Bom dia!")
    page = await new_page(**PHONE)
    await enter(page)
    names = page.locator(".message .who")
    await expect(names).to_have_text(["Bruno", "nheww"])
    for name in await names.all():
        await expect(name).to_have_css("font-weight", "400")
    await expect(names.nth(0).locator("svg")).to_have_count(0)
    await expect(names.nth(1).locator("svg")).to_have_count(1)
    account = page.get_by_role("link", name="Ana, sua conta")
    await expect(account).to_have_text("A")


async def test_the_form_begins_with_the_amount_and_few_options_are_buttons(month, new_page):
    page = await new_page(**PHONE)
    await opened(page)
    await page.get_by_role("button", name="Adicionar lançamento").click()
    form = page.get_by_role("dialog", name="Adicionar lançamento")
    amount = form.get_by_label("Valor em reais")
    first = await amount.bounding_box()
    assert first["y"] < (await form.get_by_role("group", name="Tipo").bounding_box())["y"]
    for name, options in (("Pagamento", ["Pix", "Débito", "Crédito", "Dinheiro"]), ("Quem pagou", ["Ana", "Bruno"])):
        for option in options:
            await expect(form.get_by_role("group", name=name).get_by_role("button", name=option, exact=True)).to_be_visible()
    kinds = form.get_by_role("group", name="Categoria")
    await kinds.get_by_role("button", name="Casa").click()
    await expect(kinds.get_by_role("button", pressed=True)).to_have_text("Casa")
    # Whatever is not among the few is behind the last one, with the way to a new one.
    await kinds.get_by_role("button", name="Outra").click()
    others = kinds.get_by_label("Outra categoria")
    await expect(others).to_be_focused()
    await others.select_option("Saúde")
    await amount.fill("32")
    await form.get_by_label("Quem recebeu").fill("Farmácia Boa Saúde")
    await form.get_by_label("Descrição").fill("Remédio")
    await form.get_by_role("group", name="Pagamento").get_by_role("button", name="Pix").click()
    await form.get_by_role("button", name="Salvar").click()
    await expect(form).to_have_count(0)
    [added] = await month.store.find_transactions(text="Farmácia Boa Saúde")
    assert (added["category"], added["method"], added["amount"]) == ("Saúde", "pix", "32.00")


async def test_what_came_from_another_app_and_what_is_outside_the_cotas_do_not_share_a_style(month, new_page):
    page = await new_page(**PHONE)
    await opened(page)
    await expect(page.locator(".painel a").filter(has_text="Fora das cotas")).to_have_css("display", "flex")
    await page.go_back()
    said = page.locator(".writing > [aria-live]:not(.hidden)")
    await expect(said).to_have_count(1)
    await expect(said).not_to_have_css("display", "flex")


# Where an amount breaks: the lines its text is on, however the browser cut them.
BROKEN = r"""() => {
    const found = [], words = document.createTreeWalker(document.body, NodeFilter.SHOW_TEXT);
    while (words.nextNode()) {
        const { data, parentElement: of } = words.currentNode;
        if (!of.offsetWidth || of.closest('select, .hidden, svg')) continue;
        for (const one of data.matchAll(/(R\$\s)?[+-]?\d[\d.]*,\d\d/g)) {
            const range = document.createRange();
            range.setStart(words.currentNode, one.index);
            range.setEnd(words.currentNode, one.index + one[0].length);
            if (new Set([...range.getClientRects()].map(r => Math.round(r.top))).size > 1) found.push(one[0]);
            const paper = of.closest('.line, .bubble, .card, .month-line')?.getBoundingClientRect();
            if (paper && range.getBoundingClientRect().right > paper.right - 4) found.push(`${one[0]} sticks out`);
        }
    }
    return found;
}"""

# What is cut, lies on something else or sticks out to the side; and what is too small for a finger.
WRONG = """() => {
    const wide = document.documentElement.clientWidth, found = [];
    if (document.documentElement.scrollWidth > wide) found.push('the page scrolls sideways');
    for (const box of document.querySelectorAll('.painel, .messages, .edit, .page'))
        if (box.scrollWidth > box.clientWidth) found.push(`${box.className} scrolls sideways`);
    const seen = [...document.querySelectorAll('button, a, input, select, textarea, b, h1, h2, .amount, .says, .note')]
        .filter(e => e.offsetWidth > 1 && !e.closest('.months, .hidden, [inert]') && e.checkVisibility());
    for (const e of seen) {
        const box = e.getBoundingClientRect();
        if (box.left < -0.5 || box.right > wide + 0.5) found.push(`out: ${e.outerHTML.slice(0, 120)}`);
        if (e.scrollWidth > e.clientWidth + 1 && getComputedStyle(e).overflowX !== 'visible' && e.matches('button, a, h1, h2')) found.push(`cut: ${e.outerHTML.slice(0, 120)}`);
    }
    for (const e of document.querySelectorAll('button, a, input:not([hidden]), select, textarea, summary')) {
        const of = e.type === 'checkbox' ? e.closest('label') : e, box = of.getBoundingClientRect();
        if (e.checkVisibility() && !e.closest('.text, [inert]') && box.width > 1 && (box.height < 43.9 || box.width < 43.9)) found.push(`small: ${of.outerHTML.slice(0, 120)}`);
    }
    return found;
}"""


async def right(page: Page) -> None:
    await page.evaluate("Promise.all(document.getAnimations().map(one => one.finished))")
    assert await page.evaluate(BROKEN) == []
    assert await page.evaluate(WRONG) == []


async def every_screen(page: Page, looks) -> None:
    """What people see most, one after the other."""
    await looks("login")
    await enter(page)
    await expect(line(page, "Luz")).to_be_visible()
    await looks("conversa")
    await line(page, "Construtora").get_by_role("button", expanded=False).click()
    await expect(line(page, "Construtora").get_by_text(re.compile("^Registrado (por|em)"))).to_be_visible()
    await looks("open")
    if (page.viewport_size or {})["width"] < 1000:
        await page.locator(".month-line").click()
    await expect(heading(page, "Dezembro")).to_be_visible()
    await looks("painel")
    await page.get_by_role("button", name="Adicionar lançamento").click()
    await expect(page.get_by_label("Valor em reais")).to_be_visible()
    await looks("adding")
    await page.keyboard.press("Escape")
    await painel(page).get_by_role("link", name=re.compile("^Saiu")).click()
    await expect(heading(page, "Saiu")).to_be_visible()
    await looks("list")
    await page.goto("/#conta")
    await expect(page.get_by_role("list", name="Aparelhos conectados").get_by_role("listitem")).not_to_have_count(0)
    await looks("account")


@pytest.fixture
async def full(busy):
    """All there can be: every kind of line, large amounts, cotas."""
    await recorded(busy, amount="123456.78", counterparty="Construtora Horizonte Azul e Filhos", category="Casa", method="direct_debit")
    await StoredConversa(busy.store).say("Neste mês:\n<pre>Restaurantes   R$ 1.045,00 de R$ 1.900,00\nCasa   R$ 126.456,78 de R$ 200.000,00</pre>")
    await made(busy, 900, "Restaurantes")
    await made(busy, 100000, "Casa")
    await made(busy, 200, "Contas")
    return busy


@pytest.mark.parametrize("width", WIDTHS)
async def test_nothing_is_cut_broken_or_too_small_at_any_width(full, new_page, width):
    page = await new_page(viewport={"width": width, "height": 844}, **({"has_touch": True, "is_mobile": True} if width < 1000 else {}))

    async def looks(_: str) -> None:
        await right(page)

    await every_screen(page, looks)


@pytest.mark.parametrize("width", [390, 1280])
async def test_with_letters_twice_as_large(full, new_page, width):
    page = await new_page(viewport={"width": width, "height": 844})
    browser = await page.context.new_cdp_session(page)
    await browser.send("Page.setFontSizes", {"fontSizes": {"standard": 32, "fixed": 26}})
    await page.reload()
    assert await page.evaluate("getComputedStyle(document.body).fontSize") == "32px"

    async def looks(_: str) -> None:
        await right(page)

    await every_screen(page, looks)


# The drawings: what they are drawn with, on the ground that is seen behind them.
MARKS = """() => {
    const colour = text => text.match(/[\\d.]+/g).map(Number);
    const light = ([r, g, b]) => [r, g, b].map(n => (n /= 255) <= 0.04045 ? n / 12.92 : ((n + 0.055) / 1.055) ** 2.4)
        .reduce((sum, n, i) => sum + n * [0.2126, 0.7152, 0.0722][i], 0);
    const behind = e => {
        for (; e; e = e.parentElement) {
            const c = colour(getComputedStyle(e).backgroundColor);
            if (c.length === 3) return c;
        }
        return [255, 255, 255];
    };
    return [...document.querySelectorAll('svg')].filter(e => !e.matches('.mark') && e.checkVisibility({ opacityProperty: true }) && !e.closest('[aria-disabled=true]')).flatMap(e => {
        const { stroke, fill } = getComputedStyle(e), used = stroke === 'none' ? fill : stroke;
        const [a, b] = [light(colour(used)), light(behind(e))].sort((x, y) => y - x);
        const ratio = (a + 0.05) / (b + 0.05);
        return ratio >= 3 ? [] : [`${ratio.toFixed(2)}: ${e.outerHTML.slice(0, 120)}`];
    });
}"""


@pytest.mark.parametrize("scheme", ["light", "dark"])
async def test_every_drawing_stands_out_from_its_ground(full, new_page, scheme):
    page = await new_page(**PHONE, color_scheme=scheme)

    async def looks(_: str) -> None:
        assert await page.evaluate(MARKS) == []

    await every_screen(page, looks)


async def test_the_bars_of_the_categorias_are_under_the_figures_and_on_one_scale(december, new_page):
    page = await new_page(**PHONE)
    await opened(page)
    rows = page.locator(".shares").first.locator("a")
    # The amounts of all the lists of the Painel end in one column.
    ends = "all => all.map(e => Math.round(e.getBoundingClientRect().right))"
    assert len(set(await page.locator(".painel .shares b, .painel .cota .left, .painel .entry .amount").evaluate_all(ends))) == 1
    found = await rows.evaluate_all("""all => all.map(row => {
        const figure = row.querySelector('b').getBoundingClientRect(), bar = row.querySelector('.bar');
        const cents = Number(row.querySelector('b').textContent.replace(/[^\\d]/g, ''));
        return [bar.getBoundingClientRect().top - figure.bottom, parseFloat(getComputedStyle(bar, '::before').width) / cents];
    })""")
    assert len(found) >= 2 and all(under >= 0 for under, _ in found)
    assert found[1][1] == pytest.approx(found[0][1], rel=0.02)
