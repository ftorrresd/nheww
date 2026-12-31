"""The arrows that bring back what one sent (#91), in a real browser. What the program gives for it is in
test_conversa.py."""

# ruff: noqa: F811 - pytest's fixtures are imported, and then asked for by name

from __future__ import annotations

import asyncio

import pytest
from playwright.async_api import Page, expect

from tests.phones import write
from tests.pictures import receipt
from tests.test_browser import (  # noqa: F401
    COMPUTER,
    PHONE,
    bruno,
    bubbles,
    casa,
    chromium,
    dev,
    enter,
    field,
    many,
    new_page,
    playwright,
    replying,
    said,
    stored,
)

pytestmark = pytest.mark.browser


async def arrows(page: Page, key: str, *expected: str) -> None:
    """Each press leaves this in the field."""
    for text in expected:
        await page.keyboard.press(key)
        await expect(field(page)).to_have_value(text)


async def cursor(page: Page) -> int:
    return await field(page).evaluate("e => e.selectionStart")


async def at_a_computer(new_page) -> Page:
    page = await new_page(**COMPUTER)
    await enter(page)
    await field(page).focus()
    return page


async def test_up_goes_back_through_what_i_sent_and_down_comes_forward(casa, bruno, new_page):
    ana = await casa.logged_in()  # another aparelho of hers
    page = await at_a_computer(new_page)
    await arrows(page, "ArrowUp", "")  # nothing was ever sent
    await page.keyboard.type("mercado 120")
    await page.keyboard.press("Enter")
    await expect(bubbles(page)).to_have_count(1)
    await write(ana, "farmácia 30", "a")
    await write(bruno, "é do Bruno", "a")
    await expect(bubbles(page)).to_have_count(3)
    await arrows(page, "ArrowUp", "farmácia 30", "mercado 120", "mercado 120")
    assert await cursor(page) == len("mercado 120")
    await arrows(page, "ArrowDown", "farmácia 30", "", "")

    # It is a new message, and the old one stays.
    await arrows(page, "ArrowUp", "farmácia 30", "mercado 120")
    await page.keyboard.type(",50")
    await page.keyboard.press("Enter")
    await expect(field(page)).to_have_value("")
    await expect(bubbles(page)).to_have_text(["mercado 120", "farmácia 30", "é do Bruno", "mercado 120,50"])
    await arrows(page, "ArrowUp", "mercado 120,50", "farmácia 30")


async def test_older_ones_than_what_is_loaded_come_too(casa, bruno, new_page):
    await said(casa, 1, *many(1, 50))
    await said(casa, 2, *(f"do Bruno {n}" for n in range(60)))
    page = await at_a_computer(new_page)
    await expect(bubbles(page)).to_have_count(50)  # none of them hers
    back = many(1, 50)[::-1]
    await arrows(page, "ArrowUp", *back, back[-1])
    await arrows(page, "ArrowDown", *back[-2::-1], "")
    await expect(bubbles(page)).to_have_count(50)  # the conversa stayed as it was
    # The older messages that are loaded now are not there twice.
    await page.locator(".messages").evaluate("e => { e.scrollTop = 0; }")
    await expect(bubbles(page)).to_have_count(100)
    await field(page).focus()
    await arrows(page, "ArrowUp", *back)


async def test_what_comes_late_changes_nothing_that_was_typed_meanwhile(casa, bruno, new_page):
    await said(casa, 1, "antiga")
    await said(casa, 2, *many(1, 60))
    page = await at_a_computer(new_page)
    held = []

    async def hold(route) -> None:
        held.append(route)

    await page.route("**/api/conversa/mine*", hold)
    await page.keyboard.press("ArrowUp")
    async with asyncio.timeout(5):
        while not held:
            await page.wait_for_timeout(20)
    await page.keyboard.type("oi")
    async with page.expect_response("**/api/conversa/mine*"):
        await held[0].continue_()
    await page.wait_for_timeout(100)
    await expect(field(page)).to_have_value("oi")


async def test_pressing_again_while_older_ones_are_on_their_way_loses_nothing(casa, bruno, new_page):
    await said(casa, 1, "mais antiga", "antiga")
    await said(casa, 2, *many(1, 60))
    page = await at_a_computer(new_page)
    held = []

    async def hold(route) -> None:
        held.append(route)

    await page.route("**/api/conversa/mine*", hold)
    await page.keyboard.press("ArrowUp")
    await page.keyboard.press("ArrowUp")
    async with asyncio.timeout(5):
        while not held:
            await page.wait_for_timeout(20)
    await page.wait_for_timeout(100)
    for route in held:
        await route.continue_()
    await expect(field(page)).to_have_value("antiga")
    assert len(held) == 1
    await arrows(page, "ArrowUp", "mais antiga")


async def test_what_waits_to_be_sent_was_sent_too(casa, new_page):
    await said(casa, 1, "antes")
    page = await at_a_computer(new_page)
    await expect(bubbles(page)).to_have_count(1)
    await page.context.set_offline(True)
    await expect(page.get_by_text("Sem conexão")).to_be_visible()
    for text in ("uma", "duas"):
        await page.keyboard.type(text)
        await page.keyboard.press("Enter")
    await arrows(page, "ArrowUp", "duas", "uma")
    # It is sent while the person is at it.
    await page.context.set_offline(False)
    await expect(page.get_by_role("img", name="Esperando para enviar")).to_have_count(0)
    await arrows(page, "ArrowUp", "antes")
    await arrows(page, "ArrowDown", "uma", "duas", "")


async def test_without_a_connection_it_says_why_it_goes_no_further(casa, new_page):
    await said(casa, 1, *many(1, 60))
    page = await at_a_computer(new_page)
    await expect(bubbles(page)).to_have_count(50)
    await page.context.set_offline(True)
    await arrows(page, "ArrowUp", *many(11, 60)[::-1], "mensagem 11")
    await expect(page.get_by_role("alert")).to_contain_text("Não deu para falar com o nheww.")


async def test_what_the_arrow_did_not_bring_keeps_its_arrows(casa, new_page):
    await said(casa, 1, "uma", "duas")
    page = await at_a_computer(new_page)
    await expect(bubbles(page)).to_have_count(2)
    await page.keyboard.type("oi")
    await arrows(page, "ArrowUp", "oi", "oi")
    await arrows(page, "ArrowDown", "oi")
    await field(page).fill(" ")
    await arrows(page, "ArrowUp", " ")
    # A text that was brought and then changed is the person's own, also when it says the same again.
    await field(page).fill("")
    await arrows(page, "ArrowUp", "duas")
    await page.keyboard.type("x")
    await arrows(page, "ArrowUp", "duasx")
    await field(page).fill("duas")
    await arrows(page, "ArrowUp", "duas")
    # With another key held, or an accent being composed, an arrow is for something else.
    await field(page).fill("")
    for held in ("Shift", "Control", "Alt", "Meta"):
        await arrows(page, f"{held}+ArrowUp", "")
    await field(page).evaluate("e => e.dispatchEvent(new KeyboardEvent('keydown', { key: 'ArrowUp', isComposing: true, bubbles: true, cancelable: true }))")
    await expect(field(page)).to_have_value("")


async def test_the_arrows_go_along_the_lines_before_another_message(casa, new_page):
    long = "comprei " + "pão e leite " * 30 + "hoje"  # no line break, and several lines on the screen
    await said(casa, 1, "primeira", "um\ndois", long, "a\n\nb", "última")
    page = await at_a_computer(new_page)
    await expect(bubbles(page)).to_have_count(5)
    await arrows(page, "ArrowUp", "última", "a\n\nb", "a\n\nb", "a\n\nb")
    assert await cursor(page) <= 1  # in its first line
    await arrows(page, "ArrowDown", "a\n\nb", "a\n\nb", "última")
    await arrows(page, "ArrowUp", "a\n\nb", "a\n\nb", "a\n\nb", long)

    lines = await field(page).evaluate("e => Math.round((e.scrollHeight - 17) / parseFloat(getComputedStyle(e).lineHeight))")
    assert lines > 2
    was = await cursor(page)
    for _ in range(lines - 1):
        await arrows(page, "ArrowUp", long)
        assert await cursor(page) < was
        was = await cursor(page)
    await arrows(page, "ArrowUp", "um\ndois", "um\ndois", "primeira")
    # And from its first line down to its last.
    await arrows(page, "ArrowDown", "um\ndois", long)
    await field(page).evaluate("e => e.setSelectionRange(0, 0)")
    await arrows(page, "ArrowDown", *[long] * (lines - 1), "a\n\nb")
    # With some of it selected an arrow only leaves the selection.
    await page.keyboard.press("ControlOrMeta+a")
    await arrows(page, "ArrowDown", "a\n\nb")


async def test_the_list_of_names_keeps_its_arrows(casa, bruno, new_page):
    await said(casa, 1, "antes", "vem @Bruno")
    page = await at_a_computer(new_page)
    await expect(bubbles(page)).to_have_count(2)
    names = page.get_by_role("listbox", name="Quem você quer chamar").get_by_role("option")
    await page.keyboard.type("@")
    await page.keyboard.press("ArrowDown")
    await expect(names.nth(1)).to_have_attribute("aria-selected", "true")
    await arrows(page, "ArrowUp", "@")
    await expect(names.first).to_have_attribute("aria-selected", "true")
    # A name in a text that was brought opens no list, which would take the arrows and Enter.
    await field(page).fill("")
    await arrows(page, "ArrowUp", "vem @Bruno")
    await expect(names).to_have_count(0)
    await arrows(page, "ArrowUp", "antes")
    await arrows(page, "ArrowDown", "vem @Bruno")
    await page.keyboard.press("Enter")
    await expect(bubbles(page)).to_have_text(["antes", "vem @Bruno", "vem @Bruno"])
    # Once it is changed it is a text like any other.
    await arrows(page, "ArrowUp", "vem @Bruno")
    await page.keyboard.type(" e @")
    await expect(names).to_have_count(2)


async def test_deleted_messages_and_files_are_not_brought_back(casa, bruno, new_page):
    await said(casa, 1, "fica", "apagada antiga")
    await said(casa, 2, *many(1, 60))
    page = await at_a_computer(new_page)
    async with page.expect_file_chooser() as chooser:
        await page.get_by_role("button", name="Anexar").click()
    await (await chooser.value).set_files({"name": "nota.jpg", "mimeType": "image/jpeg", "buffer": receipt()})
    await expect(page.locator(".tray li")).to_have_count(1)
    await expect(page.get_by_role("button", name="Enviar")).to_be_enabled()  # the picture is ready
    await field(page).focus()
    await arrows(page, "ArrowUp", "apagada antiga")
    await expect(page.locator(".tray li")).to_have_count(1)  # what waits to go with the message stays
    await field(page).fill("olha a nota")
    async with page.expect_response("**/api/conversa"):
        await page.keyboard.press("Enter")
    await expect(page.locator(".tray li")).to_have_count(0)
    ana = await casa.logged_in()
    recent = (await write(ana, "apagada agora", "a")).json()["id"]
    await expect(bubbles(page).last).to_have_text("apagada agora")
    # The older ones are here already when one of them is deleted.
    await arrows(page, "ArrowUp", "apagada agora", "olha a nota", "apagada antiga")
    await expect(page.locator(".tray li")).to_have_count(0)
    for place in (recent, 2):
        assert (await ana.post("/api/conversa/delete", json={"place": place})).status_code == 200
    await expect(page.get_by_text("Mensagem apagada")).to_have_count(1)
    await arrows(page, "ArrowUp", "fica")
    await arrows(page, "ArrowDown", "olha a nota", "")


async def test_the_draft_and_the_reply_stay(casa, bruno, new_page):
    await said(casa, 2, "vamos?")
    await said(casa, 1, "vamos sim")
    page = await at_a_computer(new_page)
    await page.locator(".message").first.hover()
    await page.get_by_role("button", name="Responder a Bruno").click()
    await arrows(page, "ArrowUp", "vamos sim")
    await expect(replying(page)).to_contain_text("vamos?")
    # What is in the field is kept, whoever put it there.
    await stored(page)
    await page.reload()
    await expect(field(page)).to_have_value("vamos sim")
    await expect(replying(page)).to_contain_text("vamos?")
    # It is not known any more that the arrow brought it: it is a draft like any other.
    await field(page).focus()
    await arrows(page, "ArrowUp", "vamos sim")
    await field(page).fill("")
    await arrows(page, "ArrowUp", "vamos sim")
    await arrows(page, "ArrowDown", "")
    await expect(replying(page)).to_contain_text("vamos?")
    await arrows(page, "ArrowUp", "vamos sim")
    await page.keyboard.press("Enter")
    await expect(page.locator(".message .quote")).to_have_count(1)


async def test_on_a_phone_the_arrows_are_of_the_field(casa, new_page):
    await said(casa, 1, "uma")
    page = await new_page(**PHONE)
    await enter(page)
    await expect(bubbles(page)).to_have_count(1)
    await field(page).focus()
    await arrows(page, "ArrowUp", "")
