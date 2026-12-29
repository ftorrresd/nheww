"""What shows beside a message and a lançamento under the mouse (#50), in a real browser: the arrow, the
face and the reply. What the menu does is in test_browser_menu.py."""

# ruff: noqa: F811 - pytest's fixtures are imported, and then asked for by name

from __future__ import annotations

import re

import pytest
from playwright.async_api import Locator, Page, expect

from tests.helpers import excluded
from tests.test_browser import (  # noqa: F401
    COMPUTER,
    PHONE,
    SHOTS,
    accessible,
    bruno,
    bubble,
    casa,
    chromium,
    dev,
    enter,
    field,
    line,
    llm,
    new_page,
    playwright,
    recorded,
    replying,
    said,
    told,
)
from tests.test_browser_menu import menu, pill
from tests.test_painel import entry
from tests.test_reactions import react

pytestmark = pytest.mark.browser

LONG = "Mercadinho e Hortifruti da Esquina do Largo da Matriz"
NARROW = PHONE | {"viewport": {"width": 320, "height": 568}}


def faces(page: Page) -> Locator:
    return page.get_by_role("dialog", name="Reagir")


async def drawn(page: Page) -> dict:
    """Where the reactions are, once they are seen."""
    await expect(faces(page)).to_be_visible()
    await page.evaluate("new Promise(done => requestAnimationFrame(() => requestAnimationFrame(done)))")
    return await faces(page).locator(".faces").bounding_box()


def arrow(item: Locator) -> Locator:
    return item.locator(".opens")


async def middle(what: Locator) -> tuple[float, float]:
    box = await what.bounding_box()
    return box["x"] + box["width"] / 2, box["y"] + box["height"] / 2


async def test_the_arrow_of_a_lancamento_opens_it_and_closes_it(casa, new_page):
    await recorded(casa)
    page = await new_page(**COMPUTER)
    await enter(page)
    item = line(page, "Sabor Mineiro")
    await expect(arrow(item)).to_have_css("opacity", "0")
    await item.hover()
    await expect(arrow(item)).to_have_css("opacity", "1")
    await expect(arrow(item)).to_have_css("transform", "none")
    await page.mouse.click(*await middle(arrow(item)))
    await expect(item.locator("dl")).to_be_visible()
    await expect(page.locator("dialog")).to_have_count(0)  # also what is left of it for a moment
    await expect(item.get_by_role("button", expanded=True)).to_have_count(1)
    await page.mouse.move(5, 5)
    await expect(arrow(item)).to_have_css("opacity", "1")  # it says that it can be closed
    await expect(arrow(item)).to_have_css("transform", "matrix(-1, 0, 0, -1, 0, 0)")
    await page.mouse.click(*await middle(arrow(item)))
    await expect(item.locator("dl")).to_have_count(0)
    # One button opens it, and nothing else on the line does the same.
    names = await item.get_by_role("button").evaluate_all("all => all.map(e => e.getAttribute('aria-label') ?? 'the line')")
    assert names == ["the line", "Reagir ao lançamento Sabor Mineiro, R$ 45,00", "Responder ao lançamento Sabor Mineiro, R$ 45,00"]


async def test_the_face_opens_the_reactions_alone(casa, bruno, new_page):
    await said(casa, 2, "busco sim, 17h")
    await recorded(casa)
    page = await new_page(**COMPUTER)
    await enter(page)
    for item, name in ((page.locator('[data-place="1"]'), "Reagir à mensagem de Bruno: busco sim, 17h"), (line(page, "Sabor Mineiro"), "Reagir ao lançamento Sabor Mineiro, R$ 45,00")):
        face = page.get_by_role("button", name=name)
        await expect(face).to_have_css("opacity", "0")
        await item.hover()
        await expect(face).to_have_css("opacity", "1")
        await face.click()
        labels = await faces(page).locator(".choices").locator("button, input").evaluate_all("all => all.map(e => e.getAttribute('aria-label'))")
        assert labels == [*(f"Reagir com {one}" for one in ("👍", "❤️", "😂", "😮", "😢", "🙏")), "Outro emoji"]
        await faces(page).get_by_role("button", name="Reagir com 😂").click()
        await expect(faces(page)).to_have_count(0)
        await expect(item.locator(".pill")).to_have_text("😂")
        await item.hover()
        await face.click()
        await faces(page).get_by_role("button", name="Tirar a reação 😂").click()
        await expect(item.locator(".pill")).to_have_count(0)


async def test_the_arrow_of_a_message_and_the_right_button_open_the_menu_without_reactions(casa, bruno, new_page):
    await said(casa, 2, "busco sim, 17h")
    await recorded(casa)
    page = await new_page(**COMPUTER)
    await enter(page)
    await bubble(page, "busco sim, 17h").hover()
    await page.get_by_role("button", name="Opções da mensagem de Bruno: busco sim, 17h").click()
    buttons = menu(page).locator(".choices button")
    await expect(buttons).to_have_text(["Responder", "Copiar"])
    await page.keyboard.press("Escape")
    await expect(page.locator("dialog")).to_have_count(0)  # also what is left of it for a moment
    await bubble(page, "busco sim, 17h").click(button="right")
    await expect(buttons).to_have_text(["Responder", "Copiar"])
    await page.keyboard.press("Escape")
    await expect(page.locator("dialog")).to_have_count(0)  # also what is left of it for a moment
    await line(page, "Sabor Mineiro").click(button="right")
    await expect(buttons).to_have_text(["Responder", "Editar"])


async def test_everything_on_a_lancamento_with_the_keyboard_alone(casa, bruno, new_page):
    await recorded(casa)
    await said(casa, 2, "que bom", "e a luz?")
    page = await new_page(**COMPUTER)
    await enter(page)
    # From the last message: its three buttons, and up to the ones of the lançamento.
    await field(page).focus()
    await page.keyboard.press("Shift+Tab")
    await expect(page.get_by_role("button", name="Responder a Bruno: e a luz?")).to_be_focused()
    await page.keyboard.press("ArrowLeft")
    await expect(page.get_by_role("button", name="Reagir à mensagem de Bruno: e a luz?")).to_be_focused()
    await page.keyboard.press("ArrowLeft")
    await expect(page.get_by_role("button", name="Opções da mensagem de Bruno: e a luz?")).to_be_focused()
    await page.keyboard.press("ArrowUp")
    await page.keyboard.press("ArrowUp")  # it has no menu button of its own
    face = page.get_by_role("button", name="Reagir ao lançamento")
    await expect(face).to_be_focused()
    await expect(face).to_have_css("opacity", "1")
    await page.keyboard.press("Enter")
    await expect(faces(page).get_by_role("button", name="Reagir com 👍")).to_be_focused()
    await page.keyboard.press("Enter")
    await expect(pill(page)).to_have_text("👍")
    await expect(face).to_be_focused()
    await page.keyboard.press("ArrowRight")
    await expect(page.get_by_role("button", name="Responder ao lançamento")).to_be_focused()
    await page.keyboard.press("Enter")
    await expect(replying(page)).to_contain_text("Sabor Mineiro")
    # Open it, and to "Editar".
    await line(page, "Sabor Mineiro").get_by_role("button", expanded=False).focus()
    await page.keyboard.press("Enter")
    await expect(page.locator("dl")).to_be_visible()
    await page.keyboard.press("Tab")
    await expect(page.get_by_role("button", name="Editar")).to_be_focused()
    await page.keyboard.press("Enter")
    await expect(page.get_by_role("dialog", name="Editar lançamento")).to_be_visible()


async def test_a_pending_one_opens_by_its_arrow_too(casa, llm, bruno, new_page):
    await told(casa, llm)
    page = await new_page(**COMPUTER)
    await enter(page)
    item = line(page, "Ronalda")
    await item.hover()
    await page.mouse.click(*await middle(arrow(item)))
    await expect(item.locator("dl")).to_be_visible()
    await expect(item.get_by_role("button", name="Reagir ao lançamento pendente Ronalda")).to_have_count(1)
    await expect(item.get_by_role("button", name="Opções")).to_have_count(0)


@pytest.mark.parametrize("scheme", ["light", "dim", "dark"])
@pytest.mark.parametrize("screen", [PHONE, NARROW, COMPUTER, {"viewport": {"width": 400, "height": 700}}], ids=["phone", "narrow", "computer", "narrow-window"])
async def test_the_amounts_form_a_column_whatever_shows_beside_them(casa, llm, bruno, new_page, screen, scheme):
    await recorded(casa)
    await recorded(casa, counterparty=LONG, amount="1890.35", method="direct_debit")
    await recorded(casa, kind="refund", amount=200, counterparty="Loja Azul", category="Roupas", method="credit_card")
    await recorded(casa, amount=3000, counterparty="Loja Verde", category="Casa", method="credit_card", installments=10)
    gone = await recorded(casa, counterparty="Café Aurora", amount=8, category="Lanches", done="atualizado")
    await excluded(casa.store, gone)
    await told(casa, llm)
    await react(bruno, 2, "👍")
    page = await new_page(**screen, color_scheme=scheme)
    await enter(page)
    await expect(page.locator(".line .amount")).to_have_count(6)
    mouse = "has_touch" not in screen
    ends = "() => [...document.querySelectorAll('.line .amount')].map(e => Math.round(e.getBoundingClientRect().right))"
    before = await page.evaluate(ends)
    assert len(set(before)) == 1
    box = await page.locator(".messages").bounding_box()
    for item in await page.locator(".entry").all():
        if mouse:
            await item.hover()
        assert await page.evaluate(ends) == before
        around = [await one.bounding_box() for one in (item.locator(".react"), item.locator(".reply"), item.locator(".amount"), arrow(item))]
        if not mouse or screen["viewport"]["width"] < 600:  # they are not in a row with the amount
            around = around[2:]
        if not mouse:
            await expect(arrow(item)).to_have_css("opacity", "1")
        for left, right in zip(around, around[1:], strict=False):
            assert left["x"] + left["width"] <= right["x"] + 0.5
        assert around[-1]["x"] + around[-1]["width"] <= box["x"] + box["width"]
        # Drawn on the colour of the card, both of them, where they are inside it.
        for one in (".react", ".reply") if screen["viewport"]["width"] >= 600 else ():
            await expect(item.locator(f"{one} svg")).to_have_css("background-color", "rgba(0, 0, 0, 0)")
    if SHOTS:
        name = f"{SHOTS}/lines-{screen['viewport']['width']}-{'mouse' if mouse else 'touch'}-{scheme}"
        await line(page, LONG).hover() if mouse else None
        await page.wait_for_timeout(300)
        await page.screenshot(path=f"{name}.png")
        if mouse:
            await line(page, LONG).locator(".react").click()
            await page.wait_for_timeout(200)
            await page.screenshot(path=f"{name}-faces.png")
            await page.keyboard.press("Escape")
        await line(page, "Sabor Mineiro").get_by_role("button", expanded=False).click()
        await page.wait_for_timeout(300)
        await page.screenshot(path=f"{name}-open.png")
    if mouse:
        await line(page, LONG).locator(".react").focus()
        await page.keyboard.press("Enter")
        row = await drawn(page)
        assert row["x"] >= 0 and row["x"] + row["width"] <= screen["viewport"]["width"] and row["y"] >= 0
        await accessible(page, "Conversa", screen, scheme)


async def test_the_lines_of_the_painel_open_the_same_way(casa, bruno, new_page):
    await entry(casa, "320", shop="Loja Azul")
    page = await new_page(**COMPUTER)
    await enter(page)
    await page.goto(page.url.split("#")[0] + "#/painel/2026-12/spending")
    item = page.locator(".entries .entry")
    await item.hover()
    await expect(arrow(item)).to_have_css("opacity", "1")
    row, small = await item.bounding_box(), await arrow(item).bounding_box()
    assert small["x"] + small["width"] <= row["x"] + row["width"] <= 1280  # what is outside the row is not drawn
    if SHOTS:
        await page.screenshot(path=f"{SHOTS}/painel.png")
    await page.mouse.click(*await middle(arrow(item)))
    await expect(item.locator("dl")).to_be_visible()
    await page.mouse.click(*await middle(arrow(item)))
    await expect(item.locator("dl")).to_have_count(0)
    assert await item.get_by_role("button").count() == 1


async def test_the_reactions_of_the_first_message_stay_on_the_screen(casa, bruno, new_page):
    await said(casa, 2, "oi")
    page = await new_page(**COMPUTER)
    await enter(page)
    await page.set_viewport_size({"width": 1280, "height": 300})
    await bubble(page, "oi").hover()
    await page.get_by_role("button", name=re.compile("^Reagir")).click()
    row = await drawn(page)
    face = await page.locator(".react").bounding_box()
    assert row["y"] >= 0 and row["y"] + row["height"] <= 300
    assert row["y"] + row["height"] <= face["y"] or row["y"] >= face["y"] + face["height"]
