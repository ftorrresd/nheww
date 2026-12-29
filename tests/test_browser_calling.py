"""Typing "@" to call somebody (#49), in a real browser. What calls nheww is in test_router.py."""

# ruff: noqa: F811 - pytest's fixtures are imported, and then asked for by name

from __future__ import annotations

import pytest
from playwright.async_api import Page, expect

from nheww.router import names_nheww
from tests.pictures import receipt
from tests.test_browser import (  # noqa: F401
    COMPUTER,
    PHONE,
    SHOTS,
    accessible,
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
    quote,
    replying,
    said,
    stored,
)

pytestmark = pytest.mark.browser


@pytest.fixture
async def casa_of_five(casa, bruno):
    for name in ("Zé Antônio", "Ana Maria"):
        await casa.store.add_person(name)
    return casa


def names(page: Page):
    return page.get_by_role("listbox", name="Quem você quer chamar").get_by_role("option")


async def shows(page: Page, *expected: str) -> None:
    await expect(names(page)).to_have_text(list(expected))


async def cursor(page: Page) -> int:
    return await field(page).evaluate("e => e.selectionStart")


ALL = ("nheww", "Bruno", "Zé Antônio", "Ana Maria")


async def test_an_at_shows_who_can_be_called_and_typing_narrows_it(casa_of_five, new_page):
    page = await new_page(**COMPUTER)
    await enter(page)
    await field(page).focus()
    await page.keyboard.type("@")
    await shows(page, *ALL)  # nheww first, and not Ana, who is writing
    for typed, found in {"n": ("nheww",), "Z": ("Zé Antônio",), "ze": ("Zé Antônio",), "ANTO": ("Zé Antônio",), "zé a": ("Zé Antônio",), "mar": ("Ana Maria",), "x": (), "nto": ()}.items():
        await field(page).fill(f"@{typed}")
        await shows(page, *found)
    for text, there in {"oi @": True, "oi\n@": True, "ana@": False, "ana@br": False, "(@": False, "@ ": False, "@bruno vem": False, "@bruno ": False}.items():
        await field(page).fill("")
        await page.keyboard.insert_text(text)
        await expect(names(page)).to_have_count(4 if there else 0)
    # Where the cursor is decides.
    await field(page).fill("oi @br tudo bem")
    await expect(names(page)).to_have_count(0)
    await field(page).evaluate("e => e.setSelectionRange(6, 6)")
    await shows(page, "Bruno")
    await field(page).blur()
    await expect(names(page)).to_have_count(0)


async def test_picking_with_the_keyboard(casa_of_five, new_page):
    page = await new_page(**COMPUTER)
    await enter(page)
    await field(page).focus()
    await page.keyboard.type("@")
    await expect(names(page).first).to_have_attribute("aria-selected", "true")
    await page.keyboard.press("Enter")
    await expect(field(page)).to_have_value("@nheww ")  # and it was not sent
    assert names_nheww(await field(page).input_value())
    await expect(names(page)).to_have_count(0)
    await page.keyboard.type("e @")
    await page.keyboard.press("ArrowDown")
    await page.keyboard.press("ArrowDown")
    await expect(names(page).nth(2)).to_have_attribute("aria-selected", "true")
    chosen = await field(page).get_attribute("aria-activedescendant")
    assert await page.locator(f"#{chosen}").inner_text() == "Zé Antônio"
    await page.keyboard.press("Tab")
    await expect(field(page)).to_have_value("@nheww e @Zé Antônio ")
    await expect(field(page)).to_be_focused()
    # A second thought: taking letters back shows it again.
    await page.keyboard.press("Backspace")
    await page.keyboard.press("Backspace")
    await shows(page, "Zé Antônio")
    await page.keyboard.press("Enter")
    await page.keyboard.type("@")
    await page.keyboard.press("ArrowUp")  # round to the last
    await page.keyboard.press("Enter")
    await expect(field(page)).to_have_value("@nheww e @Zé Antônio @Ana Maria ")
    await expect(bubbles(page)).to_have_count(0)
    await page.keyboard.press("Enter")
    await expect(bubbles(page).first).to_have_text("@nheww e @Zé Antônio @Ana Maria")
    # A new message begins anew.
    await page.keyboard.type("@")
    await shows(page, *ALL)


async def test_in_the_middle_of_a_message(casa_of_five, new_page):
    page = await new_page(**COMPUTER)
    await enter(page)
    for text, at, value, after in (
        ("oi @br tudo bem", 6, "oi @Bruno tudo bem", 10),  # the space that was there is enough
        ("oi @brtudo bem", 6, "oi @Bruno tudo bem", 10),
        ("oi @bruno, vem", 6, "oi @Bruno , vem", 10),  # the rest of the name goes too
        ("vem @", 5, "vem @nheww ", 11),
        ("@\nvem", 1, "@nheww \nvem", 7),
    ):
        await field(page).fill(text)
        await field(page).evaluate("(e, at) => e.setSelectionRange(at, at)", at)
        await expect(names(page).first).to_be_visible()
        await page.keyboard.press("Enter")
        await expect(field(page)).to_have_value(value)
        assert await cursor(page) == after


async def test_escape_closes_the_list_and_only_then_drops_the_reply(casa_of_five, new_page):
    await said(casa_of_five, 2, "vamos?")
    page = await new_page(**COMPUTER)
    await enter(page)
    await page.locator(".message").hover()
    await page.get_by_role("button", name="Responder a Bruno").click()
    await page.keyboard.type("@b")
    await shows(page, "Bruno")
    await page.keyboard.press("Escape")
    await expect(names(page)).to_have_count(0)
    await expect(replying(page)).to_be_visible()
    await page.keyboard.type("r")  # it stays closed for this one
    await expect(names(page)).to_have_count(0)
    await page.keyboard.press("Escape")
    await expect(replying(page)).to_have_count(0)
    await page.keyboard.type(" @")
    await shows(page, *ALL)


async def test_on_a_phone_a_tap_picks_and_the_keyboard_stays(casa_of_five, new_page):
    await said(casa_of_five, 2, *many(1, 30))
    page = await new_page(**PHONE)
    await enter(page)
    await field(page).tap()
    await page.evaluate("document.addEventListener('focusout', () => (window.left = true))")
    await page.keyboard.type("@")
    await names(page).nth(1).tap()
    await expect(field(page)).to_have_value("@Bruno ")
    await expect(field(page)).to_be_focused()
    assert await page.evaluate("window.left") is None
    # Enter breaks the line there, also with the list open.
    await page.keyboard.type("@")
    await shows(page, *ALL)
    await page.keyboard.press("Enter")
    await expect(field(page)).to_have_value("@Bruno @\n")
    await expect(names(page)).to_have_count(0)
    # It is kept as it is written.
    await field(page).fill("@")
    await names(page).first.tap()
    await stored(page)
    await page.reload()
    await expect(field(page)).to_have_value("@nheww ")


async def test_while_a_letter_is_being_composed_the_keys_are_not_for_the_list(casa_of_five, new_page):
    page = await new_page(**COMPUTER)
    await enter(page)
    await field(page).focus()
    await page.keyboard.type("@")
    session = await page.context.new_cdp_session(page)
    await session.send("Input.imeSetComposition", {"text": "ze", "selectionStart": 2, "selectionEnd": 2})
    await shows(page, "Zé Antônio")
    await field(page).evaluate("e => e.dispatchEvent(new KeyboardEvent('keydown', { key: 'Enter', isComposing: true, bubbles: true, cancelable: true }))")
    await expect(field(page)).to_have_value("@ze")
    await session.send("Input.insertText", {"text": "zé"})
    await expect(field(page)).to_have_value("@zé")
    await shows(page, "Zé Antônio")
    await page.keyboard.press("Enter")
    await expect(field(page)).to_have_value("@Zé Antônio ")


async def test_somebody_who_joins_and_no_internet(casa, bruno, new_page):
    casa.beat = 0.2
    await casa.restart()
    page = await new_page(**COMPUTER)
    await enter(page)
    await field(page).focus()
    await page.keyboard.type("@")
    await shows(page, "nheww", "Bruno")
    await casa.store.add_person("Carla")
    await shows(page, "nheww", "Bruno", "Carla")
    await page.context.set_offline(True)
    await expect(page.get_by_text("Sem conexão")).to_be_visible()
    await page.keyboard.type("c")
    await page.keyboard.press("Enter")
    await expect(field(page)).to_have_value("@Carla ")


async def test_a_screen_reader_hears_of_the_list(casa_of_five, new_page):
    page = await new_page(**COMPUTER)
    await enter(page)
    told = page.locator(".writing > [aria-live].hidden:not(.recording-said)")
    await expect(told).to_have_text("")
    await field(page).focus()
    await page.keyboard.type("@")
    await expect(told).to_have_text("4 nomes para chamar")
    await page.keyboard.type("b")
    await expect(told).to_have_text("1 nome para chamar")
    await page.keyboard.press("Escape")
    await expect(told).to_have_text("Lista de nomes fechada")
    assert await field(page).get_attribute("aria-activedescendant") is None


@pytest.mark.parametrize("scheme", ["light", "dark"])
@pytest.mark.parametrize("screen", [PHONE, COMPUTER], ids=["phone", "computer"])
async def test_the_list_is_whole_and_accessible(casa_of_five, new_page, screen, scheme):
    await said(casa_of_five, 2, *many(1, 30))
    page = await new_page(**screen, color_scheme=scheme)
    await enter(page)
    await field(page).fill("@")
    await shows(page, *ALL)

    async def whole(top: float = 0) -> None:
        # It follows the screen as soon as the browser tells that this changed.
        await page.wait_for_function("""top => {
            const [box, text] = ['.calling', '.writing .box'].map(one => document.querySelector(one).getBoundingClientRect());
            return box.top >= top && box.bottom <= text.top;
        }""", arg=top)

    async def shot(name: str) -> None:
        if SHOTS:
            await page.screenshot(path=f"{SHOTS}/{name}-{screen['viewport']['width']}-{scheme}.png")

    await whole()
    await shot("list")
    await accessible(page, "Conversa", screen, scheme)
    # With a reply and a file waiting, and the keyboard of a phone.
    await page.locator(".message").last.locator(".reply").evaluate("e => e.click()")
    async with page.expect_file_chooser() as chooser:
        await page.get_by_role("button", name="Anexar").click()
        if await page.get_by_role("button", name="Fotos").count():
            await page.get_by_role("button", name="Fotos").click()
    await (await chooser.value).set_files({"name": "nota.jpg", "mimeType": "image/jpeg", "buffer": receipt()})
    await expect(page.locator(".tray li")).to_have_count(1)
    await field(page).focus()
    await shows(page, *ALL)
    if screen is PHONE:
        await page.set_viewport_size({"width": 390, "height": 500})
    await whole()
    await shot("busy")
