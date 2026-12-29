"""A lançamento is told from a message at a glance, in a real browser: by its shape and its words, so also by who does not
tell one colour from another, in light and in dark (#55, #59)."""

# ruff: noqa: F811 - pytest's fixtures are imported, and then asked for by name

from __future__ import annotations

import re

import pytest
from playwright.async_api import Locator, expect

from nheww.conversa import StoredConversa
from nheww.models import Inbound
from tests.helpers import excluded
from tests.pictures import receipt
from tests.test_adding import added
from tests.test_browser import (  # noqa: F401
    AXE,
    COMPUTER,
    PHONE,
    bruno,
    casa,
    chromium,
    dev,
    enter,
    field,
    line,
    new_page,
    on_screen,
    playwright,
    quote,
    recorded,
    replying,
    said,
)
from tests.test_browser_estornos import COAT, pending
from tests.test_browser_fixos import POWER, fixo
from tests.test_files import send

pytestmark = pytest.mark.browser

FILLED = ["Sabor Mineiro", "Horizonte Azul", "Loja Azul", "Fogão Bom", "Padaria Sol"]  # registered
EXPECTED = ["Loja Verde", "Luz"]  # it waits for a detail, or for somebody to confirm it
OUT = "Café Aurora"  # excluded


@pytest.fixture
async def busy(casa, bruno):
    """Messages of all three, a picture, and every kind of line."""
    await said(casa, 1, "paguei 45 no almoço no Sabor Mineiro, pix")
    await recorded(casa)
    await said(casa, 2, "que delícia, da próxima eu vou junto")
    await StoredConversa(casa.store).say("Neste mês vocês gastaram R$ 45,00 em restaurantes.")
    await said(casa, 2, "caiu o salário")
    await recorded(casa, 2, kind="income", amount=5200, counterparty="Horizonte Azul", category="Salário", method="ted")
    await send(bruno, receipt(height=330), text="a loja devolveu o casaco")
    await recorded(casa, 2, **COAT)
    await said(casa, 1, "comprei o fogão novo, em 10x")
    await recorded(casa, amount=3000, counterparty="Fogão Bom", category="Casa", method="credit_card", installments=10)
    gone = await recorded(casa, counterparty="Café Aurora", amount=8, category="Lanches")
    await excluded(casa.store, gone)
    await added(bruno, counterparty="Padaria Sol", amount="12")  # by hand: the line says who
    await pending(casa)
    fixo(casa, POWER)
    casa.pass_time(days=4)
    await casa.tick()
    [lunch] = [item["id"] for item in await casa.store.conversa() if item["entry"] and item["entry"]["counterparty"] == "Sabor Mineiro"]
    await casa.store.receive(Inbound(2, text="foi esse o do cartão?", reply_to=lunch))
    return casa


async def ground(of: Locator) -> tuple[int, ...]:
    """The colour that is seen behind it."""
    colour = await of.first.evaluate("e => getComputedStyle(e).backgroundColor")
    red, green, blue, *see_through = re.findall(r"[\d.]+", colour)
    assert not see_through, f"{colour} lets what is behind it through"
    return int(red), int(green), int(blue)


async def edge(of: Locator) -> str:
    return (await drawn(of))["edge"]


async def drawn(of: Locator) -> dict:
    """What there is to see of it when all the colours are taken away."""
    return await of.first.evaluate("""e => {
        const { borderTopStyle, borderTopWidth, borderTopLeftRadius, borderBottomLeftRadius, borderBottomRightRadius } = getComputedStyle(e);
        const kind = e.querySelector('.kind');
        return {
            edge: borderTopWidth === '0px' ? 'none' : borderTopStyle,
            corners: [borderTopLeftRadius, borderBottomLeftRadius, borderBottomRightRadius],
            drawing: kind && (kind.classList.contains('hollow') ? 'a line' : 'filled'),
            wide: Math.round(e.getBoundingClientRect().width),
            struck: [...e.querySelectorAll('.what b, .amount')].map(one => getComputedStyle(one).textDecorationLine),
        };
    }""")


# What happened to it, or did not yet: over the receipt, or at its drawing.
SAID = {
    "Sabor Mineiro": "Gasto registrado",
    "Horizonte Azul": "Receita registrada",
    "Loja Azul": "Estorno registrado",
    "Loja Verde": "Falta um detalhe",
    "Luz": "Previsto para",
    OUT: "Excluído",
}


@pytest.mark.parametrize("screen", [PHONE, COMPUTER], ids=["phone", "computer"])
async def test_a_lancamento_is_told_from_a_message_without_any_colour_and_its_state_too(busy, new_page, screen):
    page = await new_page(**screen)
    await enter(page)
    await expect(line(page, "Luz")).to_be_visible()
    cards = {name: await drawn(line(page, name).locator(".line")) for name in (*FILLED, *EXPECTED, OUT)}
    # A receipt has an edge, one kind of corner and one width; a message has none of them, and one corner is its own.
    assert len({card["wide"] for card in cards.values()}) == 1
    for name, card in cards.items():
        assert len(set(card["corners"])) == 1, name
        assert card["edge"] == ("dashed" if name in EXPECTED else "solid"), name
        assert card["drawing"] == ("filled" if name in FILLED else "a line"), name
        assert set(card["struck"]) == {"line-through" if name == OUT else "none"}, name
    for whose in (".mine", ".others"):
        message = await drawn(page.locator(f".message{whose} .bubble"))
        assert message["edge"] == "none" and len(set(message["corners"])) == 2 and message["drawing"] is None
        assert "3px" in message["corners"]
    answer = await drawn(page.locator(".message.nheww .bubble"))
    assert answer["edge"] == "none" and set(answer["corners"]) == {"0px"}
    for name, words in SAID.items():
        await expect(line(page, name).locator(".line")).to_contain_text(words)


@pytest.mark.parametrize("scheme", ["light", "dark"])
async def test_one_s_own_messages_and_those_of_the_others_have_their_own_ground(busy, new_page, scheme):
    page = await new_page(**PHONE, color_scheme=scheme)
    await enter(page)
    own, others = await ground(page.locator(".message.mine .bubble")), await ground(page.locator(".message.others .bubble"))
    assert len({own, others, await ground(page.locator(".casa"))}) == 3
    # The others' are on paper, as a receipt is.
    assert await ground(line(page, "Sabor Mineiro").locator(".line")) == others


async def test_several_lancamentos_of_one_message_are_one_receipt(casa, bruno, new_page):
    await said(casa, 1, "mercado 120 e farmácia 32, no pix")
    for shop, category in (("Bom Cesto", "Mercado"), ("Boa Saúde", "Saúde")):
        await recorded(casa, counterparty=shop, category=category)
    page = await new_page(**PHONE)
    await enter(page)
    titles = page.locator(".conversa .happened b")
    await expect(titles).to_have_text(["Gastos registrados"])
    first, second = [await line(page, name).locator(".line").bounding_box() for name in ("Bom Cesto", "Boa Saúde")]
    assert first["y"] + first["height"] == pytest.approx(second["y"], abs=1)
    assert (first["x"], first["width"]) == (second["x"], second["width"])


async def test_only_the_newest_lancamento_has_its_buttons_open(busy, new_page):
    await recorded(busy, counterparty="Bom Cesto", category="Mercado")
    page = await new_page(**PHONE)
    await enter(page)
    edit = page.locator(".conversa .entry").get_by_role("button", name="Editar")
    await expect(edit).to_have_count(1)
    newest = line(page, "Bom Cesto")
    await newest.get_by_role("button", name="Excluir").click()
    await expect(newest.get_by_text("Excluir este lançamento?")).to_be_visible()
    await newest.get_by_role("button", name="Cancelar").click()
    await expect(newest.get_by_role("button", name="Excluir")).to_be_focused()
    await said(busy, 2, "anotado")  # it is not the newest thing any more
    await expect(page.get_by_text("anotado", exact=True)).to_be_visible()
    await expect(edit).to_have_count(1)  # but what somebody is at does not go from under them
    await page.get_by_role("textbox", name="Mensagem").focus()
    await said(busy, 2, "beleza")
    await expect(edit).to_have_count(0)


async def test_a_lancamento_that_is_quoted_is_a_piece_of_paper_there_too(busy, new_page):
    page = await new_page(**COMPUTER)
    await enter(page)
    assert await edge(quote(page, "foi esse o do cartão?")) == "solid"
    await line(page, "Sabor Mineiro").click(button="right")
    menu = page.get_by_role("dialog", name="Opções do lançamento")
    await menu.get_by_role("button", name="Responder").click()
    assert await edge(replying(page)) == "solid"
    # A message is not.
    await page.get_by_text("caiu o salário").click(button="right")
    await page.get_by_role("button", name="Responder", exact=True).click()
    await expect(replying(page)).to_contain_text("caiu o salário")
    assert await edge(replying(page)) == "none"
    # And one that is only expected is quoted as that.
    await page.locator(".conversa .entry").filter(has_text="Luz").click(button="right")
    await page.get_by_role("button", name="Responder", exact=True).click()
    await expect(replying(page)).to_contain_text("Luz")
    assert await edge(replying(page)) == "dashed"


@pytest.mark.parametrize("scheme", ["light", "dark"])
@pytest.mark.parametrize("screen", [PHONE, COMPUTER], ids=["phone", "computer"])
async def test_all_that_is_on_a_lancamento_can_be_read(busy, new_page, screen, scheme):
    page = await new_page(**screen, color_scheme=scheme)
    await enter(page)
    await page.evaluate(AXE.read_text(encoding="utf-8"))

    async def check() -> None:
        # What moves or fades is not of its colour yet.
        await page.evaluate("Promise.all(document.getAnimations().map(one => one.finished.catch(() => {})))")
        found = await page.evaluate("axe.run()")
        assert [(v["id"], [n["html"] for n in v["nodes"]]) for v in found["violations"]] == []

    lunch, power = line(page, "Sabor Mineiro"), line(page, "Luz")
    own = await ground(lunch.locator(".line"))
    await lunch.get_by_role("button", expanded=False).click()
    await expect(lunch.get_by_text(re.compile("^Registrado (por|em)"))).to_be_visible()
    await line(page, "Loja Verde").get_by_role("button", expanded=False).click()
    await line(page, "Café Aurora").get_by_role("button", expanded=False).click()
    await line(page, "Fogão Bom").get_by_role("button", expanded=False).click()
    await line(page, "Fogão Bom").get_by_text("Ver as 10 parcelas").click()
    await power.get_by_role("button", name="Já paguei").click()
    await power.get_by_role("button", name="Registrar").click()
    await expect(power.get_by_role("alert")).to_be_visible()
    await check()
    await lunch.get_by_role("button", name="Excluir").click()
    await lunch.locator(".meta").first.hover()
    assert await ground(lunch.locator(".line")) == own  # open and with the mouse over it: one thing
    await check()
    # The one that somebody was brought to is marked, and still read.
    await quote(page, "foi esse o do cartão?").click()
    await expect(lunch).to_have_class(re.compile("found"))
    await check()
    if screen is COMPUTER:
        await lunch.locator(".meta").first.click(button="right")
        await expect(page.get_by_role("dialog", name="Opções do lançamento")).to_be_visible()
        await check()


async def test_with_high_contrast_a_lancamento_still_has_an_edge(busy, new_page):
    page = await new_page(**PHONE, forced_colors="active")
    await enter(page)
    paper = line(page, "Sabor Mineiro").locator(".line")
    await expect(paper).to_have_css("border", re.compile("^1px solid"))
    await expect(line(page, "Luz").locator(".line")).to_have_css("border", re.compile("^1px dashed"))
    assert (await paper.bounding_box())["width"] == PHONE["viewport"]["width"] - 32
