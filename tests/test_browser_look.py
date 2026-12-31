"""The look of the app (#59) in a real browser: the ways to the places, the wordmark, strong colour in few places, what is
close and what is apart, the order of the Painel, and sizes at every width. How a lançamento is told from a message is in
test_browser_colours.py."""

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
    go,
    llm,
    new_page,
    playwright,
    recorded,
    said,
    top,
)
from tests.test_browser_colours import busy  # noqa: F401
from tests.test_browser_cotas import made
from tests.test_browser_fixos import POWER, fixo
from tests.test_painel import a_month, entry
from tests.test_painel_page import december, heading  # noqa: F401 - a fixture too

pytestmark = pytest.mark.browser

WIDTHS = [320, 390, 620, 621, 760, 768, 940, 941, 1024, 1440]  # both sides of every width where something moves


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
    await top(page).click()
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


async def test_the_painel_begins_with_the_total_and_ends_with_the_categorias_on_a_phone(month, new_page):
    page = await new_page(**PHONE)
    await opened(page)
    parts = [
        heading(page, "Dezembro"),
        page.get_by_role("group", name="Período"),
        painel(page).get_by_role("link", name=re.compile("^Saiu")),
        painel(page).get_by_role("link", name=re.compile("^Entrou")),
        *(page.get_by_role("heading", name=name, exact=True) for name in ("Gastos por mês", "Cotas", "Fixos", "Gastos por categoria")),
    ]
    tops = [(await one.bounding_box())["y"] for one in parts]
    assert tops == sorted(tops) and len(set(tops)) == len(tops)
    beside = (await page.get_by_role("button", name="Próximo mês").bounding_box())["y"]
    assert abs(beside - tops[0]) < 12
    # The total is the largest thing there is.
    sizes = await painel(page).locator("h1, h2, b, a, button").evaluate_all("all => all.map(e => parseFloat(getComputedStyle(e).fontSize))")
    total = await parts[2].locator("b").evaluate("e => parseFloat(getComputedStyle(e).fontSize)")
    assert total == max(sizes) and sizes.count(total) == 1


async def test_on_a_computer_the_cotas_are_beside_what_the_month_spent(month, new_page):
    page = await new_page(**COMPUTER)
    await opened(page)
    spent, cotas, categorias = [
        await painel(page).locator(one).first.bounding_box() for one in (".panel", "section:has(> .head > h2:text-is('Cotas'))", ".shares")
    ]
    assert cotas["y"] == pytest.approx(spent["y"], abs=1)  # the first thing of each column
    assert cotas["x"] >= spent["x"] + spent["width"] + 14 and spent["width"] > cotas["width"]
    assert categorias["x"] < cotas["x"] and categorias["y"] > spent["y"] + spent["height"]


async def test_what_is_left_of_a_cota_comes_first_and_a_month_has_its_amount(month, new_page):
    page = await new_page(**PHONE)
    await opened(page)
    food = page.locator(".cota").filter(has_text="Restaurantes")
    assert re.sub(r"\s+", " ", await food.text_content()).strip() == "Restaurantes restam R$ 748,60 R$ 151,40 de R$ 900"
    november = page.get_by_role("group", name="Gastos por mês").get_by_role("button", name="Novembro de 2026")
    await expect(november).to_contain_text("3.410")


# Every ground with a strong colour, by what has it.
STRONG = """() => [...new Set([...document.querySelectorAll('body *')].flatMap(e => {
    const [r, g, b, a = 1] = getComputedStyle(e).backgroundColor.match(/[\\d.]+/g).map(Number);
    const strong = a && Math.max(r, g, b) - Math.min(r, g, b) > 60;
    return strong && e.checkVisibility() && !e.closest('[inert]') && !e.matches(HERE) ? [e.outerHTML.slice(0, 160)] : [];
}))]"""
HERE = ".used, .bar, .grown"  # how much there is of something, and the month that is shown


async def is_quiet(page: Page) -> None:
    assert await page.evaluate(STRONG.replace("HERE", repr(HERE))) == []


@pytest.mark.parametrize("scheme", ["light", "dark"])
async def test_strong_colour_is_in_few_places(busy, new_page, scheme):
    page = await new_page(**COMPUTER, color_scheme=scheme)
    await is_quiet(page)  # the login
    await enter(page)
    await expect(line(page, "Luz")).to_be_visible()
    await field(page).fill("oi @")
    await is_quiet(page)
    await page.keyboard.press("Escape")
    await bubble(page, "caiu o salário").click(button="right")
    await is_quiet(page)
    await page.keyboard.press("Escape")
    await page.get_by_role("button", name="Adicionar lançamento").click()
    await expect(page.get_by_label("Valor em reais")).to_be_visible()
    await is_quiet(page)
    await page.keyboard.press("Escape")
    await top(page).click()
    await expect(heading(page, "Dezembro")).to_be_visible()
    await is_quiet(page)
    await go(page, "Sua conta")
    await expect(page.get_by_role("heading", name="Sua conta")).to_be_visible()
    await is_quiet(page)


async def test_nothing_has_a_gradient_and_figures_of_one_width_are_where_they_line_up(busy, new_page):
    page = await new_page(**COMPUTER)
    await enter(page)
    assert await page.evaluate("[...document.querySelectorAll('*')].filter(e => getComputedStyle(e).backgroundImage.includes('gradient')).length") == 0
    # Amounts under each other have figures of one width; those in a sentence do not.
    of = "e => getComputedStyle(e).fontVariantNumeric"
    assert await line(page, "Sabor Mineiro").locator(".amount").evaluate(of) == "tabular-nums"
    assert await page.locator(".nheww .text strong").first.evaluate(of) == "normal"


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
    assert card["x"] == 16 and card["width"] == PHONE["viewport"]["width"] - 32
    assert card["y"] - (above["y"] + above["height"]) == pytest.approx(10, abs=1)
    assert below["y"] - (card["y"] + card["height"]) >= 23
    assert above["width"] <= card["width"] * 0.88 + 1


RECORD = {
    "kind": "expense", "amount": 45, "description": "Almoço", "counterparty": "Sabor Mineiro", "category": "Restaurantes", "method": "pix",
}  # fmt: skip


async def test_a_person_has_a_bubble_with_their_name_and_a_letter_beside_it_and_nheww_has_its_star_and_none(casa, bruno, new_page):
    await said(casa, 2, "bom dia", "tudo bem?")
    await StoredConversa(casa.store).say("Bom dia!")
    page = await new_page(**PHONE)
    await enter(page)
    names = page.locator(".message .who:not(.hidden)")
    await expect(names).to_have_text(["Bruno", re.compile("^nheww")])
    first, second, answer = (bubble(page, words) for words in ("bom dia", "tudo bem?", "Bom dia!"))
    await expect(first.locator(".who")).to_have_text("Bruno")
    # Of several one after the other the name is in the first, and the letter beside the last.
    letters = page.locator(".message .avatar")
    await expect(letters).to_have_count(1)
    await expect(letters).to_have_attribute("data-letter", "B")
    letter, last = await letters.bounding_box(), await second.bounding_box()
    assert (letter["width"], letter["height"]) == (32, 32) and letter["x"] + letter["width"] < last["x"]
    assert letter["y"] + letter["height"] == pytest.approx(last["y"] + last["height"], abs=1)
    await expect(names.nth(1).locator(".star")).to_have_count(1)
    assert await first.evaluate("e => getComputedStyle(e).backgroundColor") == "rgb(255, 255, 255)"
    await expect(answer).to_have_css("background-color", "rgba(0, 0, 0, 0)")


# --- the ways to the places ------------------------------------------------------------------------


TABS = ["Conversa", "Painel", "Lançamentos", "Mais"]


@pytest.mark.parametrize("width", [320, 940])
async def test_below_941_px_the_places_are_tabs_at_the_foot(month, new_page, width):
    page = await new_page(viewport={"width": width, "height": 700}, has_touch=True, is_mobile=True)
    await enter(page)
    await expect(page.locator(".rail")).to_have_count(0)
    tabs = page.get_by_role("navigation", name="Menu principal")
    every = tabs.locator("a, button")
    await expect(every).to_have_text(TABS)
    boxes = [await one.bounding_box() for one in await every.all()]
    assert all(box["y"] + box["height"] == 700 and box["width"] >= 44 and box["height"] >= 44 for box in boxes)
    # Each name is whole, also "Lançamentos" on the narrowest phone.
    assert await every.locator("span").evaluate_all("all => all.every(e => e.scrollWidth <= e.parentElement.clientWidth)")
    # The text field is over them.
    writing = await page.locator(".writing").bounding_box()
    assert writing["y"] + writing["height"] <= boxes[0]["y"]
    for name in TABS[:3]:
        await tabs.get_by_role("link", name=name).click()
        await expect(tabs.locator("[aria-current]")).to_have_text([name])
        await expect(tabs.locator("[aria-current]")).to_have_attribute("aria-current", "page")


async def test_mais_opens_the_menu_with_every_place_and_is_marked_in_those_that_have_no_tab(month, new_page):
    page = await new_page(**PHONE)
    await enter(page)
    more = page.get_by_role("button", name="Mais", exact=True)
    for name in ("Cotas", "Metas", "Fixos", "Categorias", "Contas e cartões", "Relatórios", "Sua conta"):
        await more.click()
        menu = page.get_by_role("dialog", name="Menu")
        await menu.get_by_role("link", name=re.compile(f"{name}$")).click()
        await expect(menu).to_have_count(0)
        await expect(page.get_by_role("heading", name=name, exact=True, level=1)).to_be_focused()
        await expect(page).to_have_title(f"{name} · nheww")
        await expect(more).to_have_attribute("aria-current", "true")
        await expect(page.locator(".tabs [aria-current]")).to_have_count(1)
        await more.click()
        await expect(menu.locator("[aria-current=page]")).to_have_accessible_name(re.compile(f"{name}$"))
        await menu.get_by_role("button", name="Fechar o menu").click()
        await expect(more).to_be_focused()


async def test_from_941_px_on_the_places_are_beside_the_page(month, new_page):
    page = await new_page(viewport={"width": 941, "height": 800})
    await enter(page)
    await expect(page.locator(".tabs")).to_have_count(0)
    rail = page.get_by_role("navigation", name="Menu principal")
    await expect(rail.get_by_role("link")).to_have_text(["Conversa", "Painel", "Lançamentos", "Cotas", "Metas", "Fixos", "Categorias", "Contas e cartões", "Relatórios", re.compile(r"Ana\s+Sua conta")])
    for name in ("Cotas", "Metas", "Fixos", "Categorias", "Contas e cartões", "Relatórios", "Painel", "Conversa"):
        await rail.get_by_role("link", name=name).click()
        await expect(rail.locator("[aria-current]")).to_have_text([name])
        await expect(page.get_by_role("heading", name="Dezembro" if name == "Painel" else name, exact=True, level=1)).to_be_focused()


async def test_the_tabs_make_room_for_the_keyboard_and_come_back(casa, new_page):
    page = await new_page(**PHONE)
    await enter(page)
    await field(page).click()
    await expect(page.locator(".tabs")).to_be_visible()  # no keyboard is there yet
    await page.set_viewport_size({"width": 390, "height": 500})  # an Android phone makes the page smaller
    await expect(page.locator(".tabs")).to_be_hidden()
    writing = await page.locator(".writing").bounding_box()
    assert writing["y"] + writing["height"] == 500
    await page.set_viewport_size(PHONE["viewport"])
    await expect(page.locator(".tabs")).to_be_visible()


async def test_the_wordmark_is_in_the_login_the_header_and_the_rail_and_goes_with_the_mode(casa, new_page):
    phone, computer = await new_page(**PHONE, color_scheme="light"), await new_page(**COMPUTER, color_scheme="dark")
    drawn = "e => [getComputedStyle(e.querySelector('path')).fill, getComputedStyle(e.querySelector('circle')).fill]"
    light, dark = ["rgb(29, 29, 27)", "rgb(229, 67, 37)"], ["rgb(248, 246, 241)", "rgb(255, 103, 74)"]

    async def right(page: Page, where: str, colours: list[str]) -> None:
        logo = page.locator(f"{where} svg").first
        await expect(logo).to_have_accessible_name("nheww")
        assert await logo.evaluate(drawn) == colours
        # Nothing is over it, or as near as the height of its letters is thick.
        box = await logo.bounding_box()
        assert box["width"] >= 96 and box["x"] >= 16

    await right(phone, ".login", light)
    await right(computer, ".login", dark)
    await enter(phone)
    await enter(computer)
    await right(phone, ".header", light)
    await right(computer, ".rail", dark)
    await expect(computer.locator(".header .logo")).to_have_count(0)


async def test_every_categoria_has_a_drawing_also_one_that_people_make(casa, new_page):
    await recorded(casa, counterparty="Bom Cesto", category="Mercado")
    await recorded(casa, counterparty="Clínica Patas", category="Veterinário do gato")
    await recorded(casa, counterparty="Loja do Zé", category="Xpto")
    page = await new_page(**PHONE)
    await enter(page)
    drawings = [await line(page, name).locator(".kind svg").inner_html() for name in ("Bom Cesto", "Clínica Patas", "Loja do Zé")]
    assert len(set(drawings)) == 3 and all(drawings)
    # The same in the list of the categorias, where the name says which it is.
    await page.goto("/#/painel/2026-12/categorias")
    row = page.locator(".kept-list li").filter(has_text="Mercado")
    assert await row.locator(".kind svg").inner_html() == drawings[0]
    await expect(row.locator(".kind")).to_have_attribute("aria-hidden", "true")


async def test_the_keyboard_of_a_small_phone_leaves_most_of_the_screen_to_the_conversa(busy, new_page):
    page = await new_page(viewport={"width": 320, "height": 568}, has_touch=True, is_mobile=True)
    await enter(page)
    await field(page).click()
    await page.set_viewport_size({"width": 320, "height": 260})  # an Android phone makes the page smaller
    await expect(page.locator("header")).to_be_hidden()
    assert (await page.locator(".messages").bounding_box())["height"] > 130
    await expect(field(page)).to_be_in_viewport(ratio=1)
    await page.set_viewport_size({"width": 320, "height": 568})
    await expect(page.locator("header")).to_be_visible()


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
    kinds = form.get_by_role("group", name="Categorias")
    await kinds.get_by_role("button", name="Casa").click()
    await expect(kinds.get_by_role("button", pressed=True)).to_have_text("Casa")
    # Whatever is not among the few is behind the last one, with the way to a new one.
    more = kinds.get_by_role("button", name="Outras categorias")
    await more.click()
    await expect(kinds.get_by_role("button", name="Nova categoria…")).to_be_visible()
    await kinds.get_by_role("button", name="Casa").click()
    await kinds.get_by_role("button", name="Saúde").click()
    await kinds.get_by_role("button", name="Menos categorias").click()
    await expect(kinds.get_by_role("button", pressed=True)).to_have_text("Saúde")  # what was chosen stays in sight
    await amount.fill("32")
    await form.get_by_label("Quem recebeu").fill("Farmácia Boa Saúde")
    await form.get_by_label("Descrição").fill("Remédio")
    await form.get_by_role("group", name="Pagamento").get_by_role("button", name="Pix").click()
    await form.get_by_role("button", name="Salvar").click()
    await expect(form).to_have_count(0)
    [added] = await month.store.find_transactions(text="Farmácia Boa Saúde")
    assert (added["categories"], added["method"], added["amount"]) == (["Saúde"], "pix", "32.00")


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
            const paper = of.closest('.conversa .line, .message:not(.nheww) .bubble, .this-month')?.getBoundingClientRect();
            if (paper && range.getBoundingClientRect().right > paper.right - 4) found.push(`${one[0]} sticks out`);
        }
    }
    return found;
}"""

# What is cut, lies on something else or sticks out to the side; and what is too small for a finger.
WRONG = """() => {
    const wide = document.documentElement.clientWidth, found = [];
    if (document.documentElement.scrollWidth > wide) found.push('the page scrolls sideways');
    for (const box of document.querySelectorAll('.messages, .edit, .page, .rail, .tabs, .header'))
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
    await page.evaluate("Promise.all(document.getAnimations().map(one => one.finished.catch(() => {})))")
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
    await top(page).click()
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
    assert await page.evaluate("getComputedStyle(document.documentElement).fontSize") == "32px"

    async def looks(_: str) -> None:
        await right(page)

    await every_screen(page, looks)
    # The names of the places are whole words.
    lines = "all => all.map(e => Math.round(e.getBoundingClientRect().height / parseFloat(getComputedStyle(e).lineHeight)))"
    assert await page.locator(".places li span" if width == 1280 else ".tabs span").evaluate_all(lines) == ([1] * 7 + [2, 1] if width == 1280 else [1] * 4)  # "Contas e", "cartões"


@pytest.mark.parametrize("scheme", ["light", "dark"])
@pytest.mark.parametrize("chosen", ["light", "dark"])  # in the app, which may be the other one
async def test_where_the_system_takes_the_colours_away_every_word_is_still_there(full, new_page, scheme, chosen):
    page = await new_page(**COMPUTER, color_scheme=scheme, forced_colors="active")
    await page.evaluate("chosen => localStorage.setItem('nheww-theme', chosen)", chosen)
    await page.reload()

    # What is filled keeps its own two colours, which the system chose, and nothing is drawn in that of its ground.
    same = """() => [...document.querySelectorAll('.main, .round, .choice button, :is(.places, .tabs) :is(a, button, a *), .logo path')].filter(e => {
        if (!e.checkVisibility()) return false;
        const { color, fill } = getComputedStyle(e), ink = e.matches('path') ? fill : color;
        const pill = getComputedStyle(e, '::before'); // the ground of a pill is there
        if (pill.content !== 'none' && !/^rgba.*, 0\\)$/.test(pill.backgroundColor)) return ink === pill.backgroundColor;
        let ground = e;
        while (ground && /^rgba.*, 0\\)$/.test(getComputedStyle(ground).backgroundColor)) ground = ground.parentElement;
        return ink === (ground ? getComputedStyle(ground).backgroundColor : 'rgb(255, 255, 255)');
    }).map(e => e.outerHTML.slice(0, 100))"""

    async def looks(_: str) -> None:
        assert await page.evaluate(same) == []
        await right(page)

    await every_screen(page, looks)


# The drawings: what they are drawn with, on the ground that is seen behind them.
MARKS = """() => {
    const colour = text => text.match(/[\\d.]+/g).map(n => text.startsWith('color(') ? n * 255 : Number(n)); // of a mix
    const light = ([r, g, b]) => [r, g, b].map(n => (n /= 255) <= 0.04045 ? n / 12.92 : ((n + 0.055) / 1.055) ** 2.4)
        .reduce((sum, n, i) => sum + n * [0.2126, 0.7152, 0.0722][i], 0);
    const behind = e => {
        for (; e; e = e.parentElement) {
            const c = colour(getComputedStyle(e).backgroundColor);
            if (c.length === 3) return c;
        }
        return [255, 255, 255];
    };
    return [...document.querySelectorAll('svg')].filter(e => !e.closest('.logo') && e.checkVisibility({ opacityProperty: true }) && !e.closest('[aria-disabled=true]')).flatMap(e => {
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


# How far inside its ground a row that is open has what is in it: at the left the drawing, at the right the arrow.
ROOM = """row => {
    const line = row.querySelector('.line'), ground = line.getBoundingClientRect(), of = row.getBoundingClientRect();
    const at = what => line.querySelector(what).getBoundingClientRect();
    const seen = Math.max(ground.left, of.left); // a row draws nothing outside itself
    return [at('.kind').left - seen, Math.min(ground.right, of.right) - at('.opens').right, at('.kind').left, at('.amount').right].map(Math.round);
}"""


@pytest.mark.parametrize("size", [PHONE, COMPUTER])
async def test_a_receipt_has_room_inside_and_a_row_of_a_list_does_not_move_when_it_opens(december, new_page, size):
    await recorded(december)
    page = await new_page(**size, reduced_motion="reduce")
    await enter(page)
    row = page.locator(".conversa .entry").last
    await row.locator(".line > button").click()
    left, right = (await row.evaluate(ROOM))[:2]
    assert left == right >= 14
    await page.goto("/#/painel/2026-12/spending")
    row = page.locator(".page .entry").first
    before = await row.evaluate(ROOM)
    await row.locator(".line > button").click()
    await expect(row.get_by_role("button", name="Editar")).to_be_visible()
    assert await row.evaluate(ROOM) == before  # nothing moved


@pytest.mark.parametrize("size", [PHONE, COMPUTER])
async def test_the_arrows_of_the_painel_are_inside_the_column_as_in_the_lists(december, new_page, size):
    fixo(december, POWER)
    page = await new_page(**size)
    await enter(page)
    # The amounts leave room for the arrow, which is inside, and those of all the lists of a page are in one column.
    room = """() => [...new Set([...document.querySelectorAll('.painel .entry')].map(e => {
        let panel = e.parentElement;
        while (getComputedStyle(panel).borderRightWidth === '0px') panel = panel.parentElement;
        const end = panel.getBoundingClientRect().right, arrow = e.querySelector('.opens').getBoundingClientRect().right;
        return [arrow - e.querySelector('.amount').getBoundingClientRect().right, end - arrow].map(Math.round).join(' ');
    }))]"""
    inside = 19 if size is PHONE else 25  # with the line around it
    for place in ("2026-12", "2027-01", "2027-01/spending", "2026-12/spending"):
        await page.goto(f"/#/painel/{place}")
        await expect(page.locator(".painel .entry").first).to_be_visible()
        assert await page.evaluate(room) == [f"24 {inside}"], place


async def test_the_bars_of_the_categorias_are_under_the_figures_and_on_one_scale(december, new_page):
    page = await new_page(**PHONE)
    await opened(page)
    rows = page.locator(".shares").first.locator("a")
    # The amounts of the cotas and of the lists of figures end in one column.
    ends = "all => all.map(e => Math.round(e.getBoundingClientRect().right))"
    assert len(set(await page.locator(".painel .shares b, .painel .cota .left").evaluate_all(ends))) == 1
    found = await rows.evaluate_all("""all => all.map(row => {
        const figure = row.querySelector('b').getBoundingClientRect(), bar = row.querySelector('.bar');
        const cents = Number(row.querySelector('b').textContent.replace(/[^\\d]/g, ''));
        return [bar.getBoundingClientRect().top - figure.bottom, parseFloat(getComputedStyle(bar).getPropertyValue('--part')) / cents];
    })""")
    assert len(found) >= 2 and all(under >= 0 for under, _ in found)
    assert found[1][1] == pytest.approx(found[0][1], rel=0.02)


# --- what gives way on a narrow screen ----------------------------------------------------------------


LONG = "Manutenção e reformas do apartamento"


@pytest.mark.parametrize("width", [320, 390])
async def test_the_amount_goes_below_long_words_and_stays_beside_short_ones(casa, new_page, width):
    casa.store.add_category(LONG)
    await recorded(casa, amount="1234.56", counterparty="Pinturas Horizonte", category=LONG)
    await recorded(casa, amount=32, counterparty="Feira", category="Mercado")
    page = await new_page(**PHONE | {"viewport": {"width": width, "height": 844}})
    await enter(page)

    async def of(name: str) -> tuple[dict, dict, int]:
        row = line(page, name)
        lines = await row.locator(".what").evaluate("""e => new Set([...e.children].flatMap(one => {
            const range = document.createRange(); range.selectNodeContents(one);
            return [...range.getClientRects()].map(r => Math.round(r.top / 8));
        })).size""")
        return await row.locator(".what").bounding_box(), await row.locator(".amount").bounding_box(), lines

    words, amount, lines = await of("Pinturas Horizonte")
    assert words["y"] + words["height"] + 3.5 <= amount["y"] and lines <= 3
    ends = amount["x"] + amount["width"]
    words, amount, _ = await of("Feira")
    assert words["y"] < amount["y"] + amount["height"] / 2 < words["y"] + words["height"]
    assert amount["x"] + amount["width"] == pytest.approx(ends, abs=0.5)  # one column all the same


@pytest.mark.parametrize("width", [320, 390, 768, 1024, 1366])
async def test_the_months_are_seen_whole(month, new_page, width):
    page = await new_page(viewport={"width": width, "height": 844})
    await opened(page)
    seen = """box => {
        const [from, to] = [box.getBoundingClientRect().left, box.getBoundingClientRect().right];
        const all = [...box.children].map(e => e.getBoundingClientRect()).filter(r => r.right > from + 0.5 && r.left < to - 0.5);
        return [all.length, all.every(r => r.left >= from && r.right <= to + 0.5)];
    }"""
    months = page.locator(".months")
    count, whole = await months.evaluate(seen)
    assert count >= 4 and whole
    await expect(months.locator("[aria-pressed=true]")).to_be_in_viewport(ratio=1)


async def test_a_long_form_has_its_ways_out_at_hand_also_over_a_keyboard(casa, new_page):
    page = await new_page(**PHONE | {"viewport": {"width": 320, "height": 568}})
    await enter(page)
    await page.get_by_role("button", name="Adicionar lançamento").click()
    form = page.locator(".edit")
    outs = [form.get_by_role("button", name=name, exact=True) for name in ("Fechar", "Salvar", "Cancelar")]
    for top_at in (0, 200, 9999):
        await form.evaluate("(e, top) => e.scrollTo(0, top)", top_at)
        for one in outs:
            await expect(one).to_be_in_viewport(ratio=1)
            box = await one.bounding_box()
            assert min(box["width"], box["height"]) >= 44
    await outs[1].click()  # nothing is filled in: it goes back to the first field, which comes with its label
    await expect(form.get_by_text("Escreva o valor assim: 1.234,56.")).to_be_visible()
    title, label = await form.locator(".head").bounding_box(), await form.get_by_text("Valor em reais").bounding_box()
    assert label["y"] >= title["y"] + title["height"]
    # An iPhone lays its keyboard over the page, and pushes it up.
    await page.evaluate("""() => {
        Object.defineProperty(visualViewport, 'height', { value: 330, configurable: true });
        Object.defineProperty(visualViewport, 'offsetTop', { value: 40, configurable: true });
        visualViewport.dispatchEvent(new Event('resize'));
    }""")
    await expect(form).to_have_js_property("offsetHeight", 330 - 16)
    for one in outs:
        box = await one.bounding_box()
        assert box["y"] >= 40 and box["y"] + box["height"] <= 40 + 330
    await outs[0].click()
    await expect(form).to_have_count(0)


async def test_nothing_floats_over_a_question(casa, bruno, new_page):
    await recorded(casa)
    await said(casa, 2, *(f"mensagem {n}" for n in range(12)))
    page = await new_page(**PHONE | {"viewport": {"width": 320, "height": 568}})
    await enter(page)
    row = line(page, "Sabor Mineiro")
    await page.locator(".messages").evaluate("e => e.scrollTo(0, 0)")
    await expect(page.locator(".newest")).to_be_visible()
    await row.locator(".line > button").click()
    await row.get_by_role("button", name="Excluir").click()
    await expect(row.get_by_role("alertdialog")).to_contain_text("Sabor Mineiro, R$ 45,00.")
    await expect(page.locator(".newest")).to_be_hidden()
    await row.get_by_role("button", name="Cancelar").click()
    await expect(page.locator(".newest")).to_be_visible()


async def test_the_line_of_the_month_is_one_line_on_the_smallest_phone_and_read_out_whole(month, new_page):
    page = await new_page(**PHONE | {"viewport": {"width": 320, "height": 568}})
    await enter(page)
    await expect(top(page)).to_have_accessible_name(re.compile("^Cotas de dezembro"))
    await expect(page.locator(".short-name")).to_be_visible()
    assert (await top(page).bounding_box())["height"] <= 50
    await page.set_viewport_size(PHONE["viewport"])
    await expect(page.locator(".short-name")).to_be_hidden()
