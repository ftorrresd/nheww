"""The Painel beside the conversa on a computer, which can be closed and opened (#53). Over the conversa, on a
phone, and what is in it: test_painel_page.py."""

# ruff: noqa: F811 - pytest's fixtures are imported, and then asked for by name

from __future__ import annotations

import re

import pytest
from playwright.async_api import Locator, Page, expect

from tests.pictures import receipt
from tests.test_browser import (  # noqa: F401
    COMPUTER,
    accessible,
    bruno,
    casa,
    chromium,
    dev,
    enter,
    field,
    many,
    new_page,
    on_screen,
    playwright,
    said,
    stored,
)
from tests.test_browser_files import choose, file, tray
from tests.test_browser_parcelas import SHOP, fridge
from tests.test_painel import entry
from tests.test_painel_page import december, figure, heading, month, top  # noqa: F401 - a fixture too

pytestmark = pytest.mark.browser

NARROW = {"width": 900, "height": 800}


def switch(page: Page) -> Locator:
    """The line with the spending of the month, at the top of the conversa."""
    return page.get_by_role("navigation", name="Painel").get_by_role("button", name="Gastos em dezembro R$ 760,50")


def pane(page: Page) -> Locator:
    return page.get_by_role("region", name="Painel")


def close(page: Page) -> Locator:
    return pane(page).get_by_role("button", name="Fechar o Painel")


async def width(page: Page) -> float:
    return (await page.locator(".conversa").bounding_box())["width"]


async def test_it_closes_and_the_line_of_the_month_opens_and_closes_it(december, new_page):
    await said(december, 2, "uma mensagem comprida " * 40)
    page = await new_page(**COMPUTER)
    await enter(page)
    await expect(pane(page)).to_be_visible()
    await expect(switch(page)).to_have_attribute("aria-expanded", "true")
    arrow = switch(page).locator("path")
    to_close = await arrow.get_attribute("d")

    await close(page).click()
    await expect(pane(page)).to_have_count(0)
    await expect(switch(page)).to_be_focused()
    await expect(switch(page)).to_have_attribute("aria-expanded", "false")
    assert await arrow.get_attribute("d") != to_close
    assert await width(page) == 1280
    assert (await page.locator(".bubble").bounding_box())["width"] < 620  # about 80 letters

    await switch(page).click()
    await expect(heading(page, "Dezembro")).to_be_visible()
    await expect(switch(page)).to_be_focused()
    await switch(page).click()
    await expect(pane(page)).to_have_count(0)


async def test_it_opens_again_where_it_was(december, new_page):
    for n in range(40):
        await entry(december, f"{n + 1}", "2026-11-10")
    page = await new_page(**COMPUTER)
    await enter(page)
    await month(page, "Novembro de 2026").click()
    await figure(page, "Saiu").click()
    await expect(page.locator(".painel .entry").last).to_be_attached()
    await page.locator(".painel").evaluate("e => { e.scrollTop = 500 }")
    await page.wait_for_function("document.querySelector('.painel').scrollTop === 500")
    await switch(page).click()
    await expect(pane(page)).to_have_count(0)
    await switch(page).click()
    await expect(heading(page, "Saiu")).to_be_visible()
    await expect(page.locator(".painel .note").first).to_contain_text("ovembro")
    assert await page.locator(".painel").evaluate("e => e.scrollTop") == 500
    await expect(switch(page)).to_be_focused()  # and not the list
    # And back in it leads to the figures, as before.
    await pane(page).get_by_role("link", name="Painel", exact=True).click()
    await expect(heading(page, "Novembro")).to_be_visible()


async def test_the_device_remembers_and_only_this_one(december, new_page):
    page, other = await new_page(**COMPUTER), await new_page(**COMPUTER)
    await enter(page)
    await enter(other)
    await month(page, "Novembro de 2026").click()
    await expect(heading(page, "Novembro")).to_be_visible()
    await close(page).click()
    await stored(page)
    await page.reload()
    await expect(switch(page)).to_have_attribute("aria-expanded", "false")
    await expect(pane(page)).to_have_count(0)
    await other.reload()
    await expect(pane(other)).to_be_visible()
    await switch(page).click()
    await expect(heading(page, "Novembro")).to_be_visible()  # where it was, also after that
    await stored(page)
    await page.reload()
    await expect(pane(page)).to_be_visible()


async def test_a_link_into_it_opens_it(casa, bruno, new_page):
    await fridge(casa)
    page = await new_page(**COMPUTER)
    await enter(page)
    await close(page).click()
    line = page.locator(".conversa .entry").filter(has_text=SHOP)
    await line.get_by_role("button", expanded=False).click()
    await line.get_by_text("Ver as 10 parcelas").click()
    await line.get_by_role("link", name=re.compile("^1ª")).click()
    await expect(heading(page, "Saiu")).to_be_focused()
    await stored(page)
    await page.reload()
    await expect(pane(page)).to_be_visible()


async def test_closing_and_opening_it_loses_nothing_of_the_conversa(december, new_page):
    await said(december, 2, *[f"{text} {'e mais palavras ' * (n % 9)}" for n, text in enumerate(many(1, 45))])
    page = await new_page(viewport={"width": 1000, "height": 800})
    await enter(page)
    await field(page).fill("mercado 1")
    await choose(page, file("cupom.jpg", receipt()))
    await expect(tray(page)).to_have_count(1)
    message = page.locator(".message").filter(has_text=re.compile("mensagem 20 "))
    await message.evaluate("e => { e.closest('.messages').scrollTop = e.offsetTop }")
    for shown in (0, 1):
        await switch(page).click()
        await expect(pane(page)).to_have_count(shown)
        await page.evaluate("new Promise(done => requestAnimationFrame(() => requestAnimationFrame(done)))")
        assert await on_screen(message) == pytest.approx(0, abs=2)
        await expect(field(page)).to_have_value("mercado 1")
        await expect(tray(page)).to_have_count(1)


async def test_the_choice_outlives_a_narrow_window(december, new_page):
    page = await new_page(**COMPUTER)
    await enter(page)
    await figure(page, "Saiu").click()
    await close(page).click()
    await page.set_viewport_size(NARROW)
    await expect(field(page)).to_be_visible()  # the conversa, and nothing over it
    # There it is what it is on a phone: a page over the conversa, which "back" leaves.
    await top(page).click()
    await expect(page.locator(".painel[role=main]")).to_be_visible()
    await expect(page.get_by_role("button", name="Fechar o Painel")).to_have_count(0)
    await page.go_back()
    await expect(field(page)).to_be_visible()
    await page.set_viewport_size(COMPUTER["viewport"])
    await expect(switch(page)).to_have_attribute("aria-expanded", "false")
    await expect(pane(page)).to_have_count(0)


async def test_it_closes_and_opens_with_the_keyboard_alone(december, new_page):
    page = await new_page(**COMPUTER)
    await enter(page)
    await figure(page, "Energia").focus()
    await page.keyboard.press("Enter")
    await expect(heading(page, "Energia")).to_be_focused()
    await close(page).focus()
    await page.keyboard.press("Enter")
    await expect(pane(page)).to_have_count(0)
    await expect(switch(page)).to_be_focused()
    await page.keyboard.press("Space")
    await expect(heading(page, "Energia")).to_be_visible()
    await expect(switch(page)).to_be_focused()


async def test_its_button_never_lies_on_what_is_in_it(december, new_page):
    for _ in range(30):
        await entry(december, "10")
    page = await new_page(**COMPUTER)
    await enter(page)
    await figure(page, "Saiu").click()
    await expect(page.locator(".painel .entry").last).to_be_attached()
    box = await close(page).bounding_box()
    await page.locator(".painel").evaluate("e => { e.scrollTop = 300 }")
    under = "([x, y]) => document.elementFromPoint(x, y).closest('.close') === null"
    assert await page.evaluate(under, [box["x"] + 22, box["y"] + 22])
    await top(page).click()  # still at hand
    await expect(pane(page)).to_have_count(0)


@pytest.mark.parametrize("scheme", ["light", "dark"])
async def test_closed_and_open_it_is_accessible(december, new_page, scheme):
    page = await new_page(**COMPUTER, color_scheme=scheme)
    await enter(page)
    await figure(page, "Saiu").click()
    await expect(close(page)).to_be_visible()
    await accessible(page, "Saiu", COMPUTER, scheme)
    await close(page).click()
    await expect(pane(page)).to_have_count(0)
    await accessible(page, "Casa", COMPUTER, scheme)
