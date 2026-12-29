"""The colours of the conversa in a real browser: a lançamento is told from a message at a glance, also by
who does not tell red from green, in light and in dark."""

# ruff: noqa: F811 - pytest's fixtures are imported, and then asked for by name

from __future__ import annotations

import re

import pytest
from playwright.async_api import Locator, Page, expect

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


# What is left of a colour (linear light) without the cones for green, for red, and with all of them:
# Machado, Oliveira and Fernandes, 2009, at full severity.
EYES = {
    "all colours": ((1, 0, 0), (0, 1, 0), (0, 0, 1)),
    "no green": ((0.367322, 0.860646, -0.227968), (0.280085, 0.672501, 0.047413), (-0.011820, 0.042940, 0.968881)),
    "no red": ((0.152286, 1.052583, -0.204868), (0.114503, 0.786281, 0.099216), (-0.003882, -0.048116, 1.051998)),
}


def apart(one: tuple[int, ...], other: tuple[int, ...], eyes: str = "all colours") -> float:
    """How far two colours are from each other: the distance in CIELAB, where 2 can just be seen side by side."""

    def lab(colour: tuple[int, ...]) -> tuple[float, float, float]:
        light = [c / 12.92 if c <= 0.04045 else ((c + 0.055) / 1.055) ** 2.4 for c in (n / 255 for n in colour)]
        r, g, b = (min(1, max(0, sum(m * c for m, c in zip(row, light, strict=True)))) for row in EYES[eyes])
        xyz = (
            (0.4124 * r + 0.3576 * g + 0.1805 * b) / 0.9505,
            0.2126 * r + 0.7152 * g + 0.0722 * b,
            (0.0193 * r + 0.1192 * g + 0.9505 * b) / 1.089,
        )
        x, y, z = (t ** (1 / 3) if t > 0.008856 else 7.787 * t + 16 / 116 for t in xyz)
        return 116 * y - 16, 500 * (x - y), 200 * (y - z)

    return sum((a - b) ** 2 for a, b in zip(lab(one), lab(other), strict=True)) ** 0.5


async def grounds(page: Page) -> dict[str, tuple[int, ...]]:
    return {
        "one's own": await ground(page.locator(".message.mine .bubble")),
        "the others'": await ground(page.locator(".message:not(.mine, .nheww) .bubble")),
        "the conversa": await ground(page.locator(".casa")),
    }


async def edge(of: Locator) -> bool:
    return await of.first.evaluate("e => getComputedStyle(e).boxShadow") != "none"


@pytest.mark.parametrize("scheme", ["light", "dim", "dark"])
async def test_a_lancamento_has_a_colour_no_message_has_and_is_filled_once_it_is_registered(busy, new_page, scheme):
    page = await new_page(**PHONE, color_scheme=scheme)
    await enter(page)
    await expect(line(page, "Luz")).to_be_visible()
    cards = {name: line(page, name).locator(".line") for name in (*FILLED, *EXPECTED, OUT)}
    filled = {await ground(cards[name]) for name in FILLED}
    pale = {await ground(cards[name]) for name in EXPECTED}
    assert len(filled) == len(pale) == 1
    [own], [expected] = filled, pale
    others = await grounds(page)
    for eyes in EYES:
        for name, other in others.items():
            # Whoever sees no green has the light green 9.9 away from the conversa behind it, which no
            # message is; from every message it is further.
            assert apart(own, other, eyes) > (9.5 if name == "the conversa" else 10), f"{name}, {eyes}"
        assert apart(own, expected, eyes) > 9.5, eyes
    # What is expected is told by its edge too, which stands out from all that is around it.
    assert [await edge(cards[name]) for name in FILLED] == [False] * len(FILLED)
    assert [await edge(cards[name]) for name in EXPECTED] == [True] * len(EXPECTED)
    assert await ground(cards[OUT]) == expected and await edge(cards[OUT])
    # And always by its words.
    for name, words in (("Luz", "Previsto para"), ("Loja Verde", "ainda não registrado"), (OUT, "excluído")):
        await expect(cards[name]).to_contain_text(words)


async def test_a_lancamento_that_is_quoted_is_recognised_by_the_same_colour(busy, new_page):
    page = await new_page(**COMPUTER)
    await enter(page)
    own = await ground(line(page, "Sabor Mineiro").locator(".line"))
    assert await ground(quote(page, "foi esse o do cartão?")) == own
    # Of a message it is not.
    await line(page, "Sabor Mineiro").click(button="right")
    menu = page.get_by_role("dialog", name="Opções do lançamento")
    assert await ground(menu.locator("p").filter(has_text="Sabor Mineiro")) == own
    await menu.get_by_role("button", name="Responder").click()
    assert await ground(replying(page)) == own
    await page.get_by_text("caiu o salário").click(button="right")
    await page.get_by_role("button", name="Responder", exact=True).click()
    await expect(replying(page)).to_contain_text("caiu o salário")
    assert await ground(replying(page)) != own
    # And one that is only expected is quoted as that.
    luz = page.locator(".conversa .entry").filter(has_text="Luz")
    await luz.click(button="right")
    await page.get_by_role("button", name="Responder", exact=True).click()
    await expect(replying(page)).to_contain_text("Luz")
    assert await ground(replying(page)) == await ground(luz.locator(".line")) != own


@pytest.mark.parametrize("scheme", ["light", "dim", "dark"])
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
