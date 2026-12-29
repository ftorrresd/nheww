"""Loading the rest of the conversa while scrolling (#52), in a real browser: one round for each time the
person gets to an end. What stays where on the screen is in test_browser.py too."""

# ruff: noqa: F811 - pytest's fixtures are imported, and then asked for by name

from __future__ import annotations

import asyncio
import re

import pytest
from playwright.async_api import Page, expect

from nheww.models import Inbound
from tests.test_browser import (  # noqa: F401
    COMPUTER,
    PHONE,
    Finger,
    bruno,
    bubble,
    bubbles,
    casa,
    chromium,
    dev,
    enter,
    many,
    new_page,
    on_screen,
    playwright,
    quote,
    said,
    scroll,
)

pytestmark = pytest.mark.browser

SCREENS = pytest.mark.parametrize("screen", [PHONE, COMPUTER], ids=["phone", "computer"])
LOADING = "Carregando mensagens mais antigas…"


class Rounds:
    """What the page asks for. Each waits for `let`, or goes on at once when `held` is false."""

    def __init__(self, held: bool = False) -> None:
        self.asked: list[str] = []
        self.held, self.fails = held, False
        self.gate = asyncio.Event()

    def let(self) -> None:
        self.gate.set()

    async def __call__(self, route) -> None:
        self.asked.append(route.request.url)
        if self.held:
            await self.gate.wait()
            self.gate.clear()
        await (route.abort() if self.fails else route.continue_())

    async def reach(self, page: Page, count: int) -> None:
        async with asyncio.timeout(5):
            while len(self.asked) < count:
                await page.wait_for_timeout(10)


async def watched(page: Page, which: str = "older", **how) -> Rounds:
    rounds = Rounds(**how)
    await page.route(f"**/api/conversa/{which}*", rounds)
    return rounds


async def quiet(page: Page) -> None:
    """Long enough for several rounds, each some 20 ms here."""
    await page.wait_for_timeout(500)


async def over_the_messages(page: Page) -> None:
    box = await page.locator(".messages").bounding_box()
    await page.mouse.move(box["x"] + box["width"] / 2, box["y"] + box["height"] / 2)


@SCREENS
async def test_the_very_top_brings_one_round_and_the_message_stays(casa, bruno, new_page, screen):
    await said(casa, 2, *many(1, 230))  # the name is above the first one only
    page = await new_page(**screen)
    rounds = await watched(page, held=True)
    await enter(page)
    await expect(bubbles(page)).to_have_count(50)
    for number, first in ((1, 181), (2, 131), (3, 81), (4, 31)):
        await scroll(page, "0")
        await expect(page.get_by_text(LOADING)).to_be_in_viewport()
        read = page.get_by_text(f"mensagem {first}", exact=True)
        await rounds.reach(page, number)
        before = await on_screen(read)
        rounds.let()
        await expect(bubbles(page)).to_have_count(min(230, 50 + 50 * number))
        assert abs(await on_screen(read) - before) < 1.5
        await quiet(page)
        assert len(rounds.asked) == number
    # The first message of the conversa: there is nothing more to load.
    await expect(page.get_by_text(LOADING)).to_have_count(0)
    await scroll(page, "0")
    await quiet(page)
    assert len(rounds.asked) == 4


async def test_the_home_key_and_the_wheel(casa, new_page):
    await said(casa, 1, *many(1, 300))
    page = await new_page(**COMPUTER)
    rounds = await watched(page)
    await enter(page)
    await page.locator(".messages").focus()
    await page.keyboard.press("Home")
    await rounds.reach(page, 1)
    await expect(bubbles(page)).to_have_count(100)
    await quiet(page)
    assert len(rounds.asked) == 1
    await over_the_messages(page)
    await page.mouse.wheel(0, -20_000)
    await rounds.reach(page, 2)
    await expect(bubbles(page)).to_have_count(150)
    await quiet(page)
    assert len(rounds.asked) == 2


async def test_scrolling_up_slowly_never_meets_the_top(casa, new_page):
    await said(casa, 1, *many(1, 160))
    page = await new_page(**PHONE)
    rounds = await watched(page)
    await enter(page)
    tops = []
    async with asyncio.timeout(15):
        while await bubbles(page).count() < 160:
            tops.append(await page.locator(".messages").evaluate("e => (e.scrollTop -= 120)"))
            await page.wait_for_timeout(30)
    assert min(tops) > 0
    assert len(rounds.asked) == 3


async def test_rounds_that_do_not_fill_the_screen_go_on_until_they_do(casa, new_page):
    await said(casa, 1, *many(1, 300))
    page = await new_page(viewport={"width": 1280, "height": 7000})
    rounds = await watched(page)
    await enter(page)
    await expect(bubbles(page)).to_have_count(150)
    await quiet(page)
    assert len(rounds.asked) == 2


@SCREENS
async def test_a_round_that_fails_is_asked_for_again_only_by_scrolling(casa, new_page, screen):
    await said(casa, 1, *many(1, 200))
    page = await new_page(**screen)
    rounds = await watched(page)
    rounds.fails = True
    await enter(page)
    await scroll(page, "0")
    await rounds.reach(page, 1)
    await quiet(page)
    await said(casa, 1, "uma que chega")  # drawing the page again is no scroll
    await expect(bubble(page, "uma que chega")).to_have_count(1)
    await quiet(page)
    assert len(rounds.asked) == 1
    # At the very top nothing moves any more, and going up is still noticed: once for each time.
    if screen is PHONE:
        finger = Finger(page)
        await finger.down(bubbles(page).nth(3))
        for _ in range(5):
            await finger.move(0, 15)
        await finger.up()
    else:
        await over_the_messages(page)
        for _ in range(5):
            await page.mouse.wheel(0, -60)
    await rounds.reach(page, 2)
    await quiet(page)
    assert len(rounds.asked) == 2
    rounds.fails = False
    await scroll(page, "30")
    await scroll(page, "0")
    await expect(bubbles(page)).to_have_count(101)
    await quiet(page)
    assert len(rounds.asked) == 3


async def test_a_round_that_fails_on_a_screen_it_does_not_fill(casa, new_page):
    await said(casa, 1, *many(1, 200))
    page = await new_page(viewport={"width": 1280, "height": 7000})
    rounds = await watched(page)
    rounds.fails = True
    await enter(page)
    await rounds.reach(page, 1)
    await said(casa, 1, "uma que chega")
    await expect(bubble(page, "uma que chega")).to_have_count(1)
    await quiet(page)
    assert len(rounds.asked) == 1
    rounds.fails = False
    await over_the_messages(page)
    await page.mouse.wheel(0, -60)
    await expect(bubbles(page)).to_have_count(151)


@SCREENS
async def test_newer_ones_follow_the_same_rule(casa, bruno, new_page, screen):
    await said(casa, 2, *many(1, 400))
    await casa.store.receive(Inbound(2, text="resposta", reply_to=60))
    page = await new_page(**screen)
    rounds = await watched(page, "newer")
    await enter(page)
    await quote(page, "resposta").click()
    await expect(bubble(page, "mensagem 60")).to_be_in_viewport()
    await quiet(page)
    assert rounds.asked == []
    rounds.fails = True
    await scroll(page, "e.scrollHeight")
    await rounds.reach(page, 1)
    await quiet(page)
    assert len(rounds.asked) == 1
    rounds.fails = False
    for number, last in ((2, 160), (3, 210)):
        await scroll(page, "e.scrollTop - 30")
        await scroll(page, "e.scrollHeight")
        await expect(bubble(page, f"mensagem {last}")).to_have_count(1)
        await quiet(page)
        assert len(rounds.asked) == number
    await expect(page.get_by_text(re.compile("mais novas"))).to_have_count(1)
