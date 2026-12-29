"""Light and dark (#56, #59): the device's setting until somebody chooses, and the choice from then on, on this
device alone. That each page can be read in both is also checked where the page is."""

# ruff: noqa: F811 - pytest's fixtures are imported, and then asked for by name

from __future__ import annotations

import pytest
from playwright.async_api import Locator, Page, expect

from tests.phones import PASSWORD
from tests.pictures import receipt
from tests.test_browser import (  # noqa: F401
    COMPUTER,
    GROUND,
    PHONE,
    accessible,
    bruno,
    casa,
    chromium,
    dev,
    enter,
    go,
    log_in,
    new_page,
    playwright,
    top,
)
from tests.test_browser_colours import busy  # noqa: F401
from tests.test_files import send
from tests.test_installed import installed, opened_again
from tests.test_painel_page import figure

pytestmark = pytest.mark.browser

OTHER = {"light": "dark", "dark": "light"}


def to(page: Page, theme: str) -> Locator:
    """In the rail or, on a phone, in the menu."""
    return page.locator(".modes").get_by_role("button", name={"light": "Claro", "dark": "Escuro"}[theme])


async def choose(page: Page, theme: str) -> None:
    menu = page.get_by_role("button", name="Mais", exact=True)
    if on_a_phone := await menu.count() > 0:
        await menu.click()
    await to(page, theme).click()
    await expect(to(page, theme)).to_have_attribute("aria-pressed", "true")
    if on_a_phone:
        await page.keyboard.press("Escape")


async def looks(page: Page) -> str:
    """Which one the whole page is in: what it is drawn on, what the browser draws, and the bar of the system."""
    ground, browsers, bars = await page.evaluate("""() => [
        getComputedStyle(document.body).backgroundColor,
        getComputedStyle(document.documentElement).colorScheme,
        [...document.querySelectorAll('meta[name=theme-color]')].filter(m => !m.media || matchMedia(m.media).matches).map(m => m.content),
    ]""")
    [name] = [name for name, colour in GROUND.items() if colour == ground]
    assert browsers == ("dark" if name == "dark" else "light")
    red, green, blue = (int(bars[0][n : n + 2], 16) for n in (1, 3, 5))
    assert f"rgb({red}, {green}, {blue})" == ground
    return name


@pytest.mark.parametrize("scheme", ["light", "dark"])
@pytest.mark.parametrize("screen", [PHONE, COMPUTER], ids=["phone", "computer"])
async def test_one_press_changes_all_of_it_whatever_the_device_is_set_to(busy, new_page, screen, scheme):
    page = await new_page(**screen, color_scheme=scheme)
    await enter(page)
    assert await looks(page) == scheme
    if screen is PHONE:
        await page.get_by_role("button", name="Mais", exact=True).click()
    await expect(page.locator(".modes [aria-pressed=true]")).to_have_accessible_name({"light": "Claro", "dark": "Escuro"}[scheme])
    for one in (OTHER[scheme], scheme, OTHER[scheme]):
        await to(page, one).click()
        # At once: nothing fades from one to the other.
        assert await page.evaluate("document.getAnimations().length") == 0
        assert await looks(page) == one
        await expect(to(page, one)).to_be_focused()
        await expect(to(page, one)).to_have_attribute("aria-pressed", "true")
    if screen is PHONE:
        await page.keyboard.press("Escape")

    await accessible(page, "Conversa", screen, OTHER[scheme])
    await top(page).click()
    await figure(page, "Saiu").click()
    await accessible(page, "Saiu", screen, OTHER[scheme])
    await go(page, "Sua conta")
    await accessible(page, "Sua conta", screen, OTHER[scheme])


async def test_until_somebody_presses_it_the_device_decides(casa, new_page):
    page = await new_page(**PHONE, color_scheme="light")
    await enter(page)
    await page.emulate_media(color_scheme="dark")  # as the phone does in the evening
    await expect(page.locator("html")).to_have_attribute("data-theme", "dark")
    assert await looks(page) == "dark"
    assert await page.evaluate("localStorage.length") == 0

    await choose(page, "light")
    await page.emulate_media(color_scheme="light")
    await page.emulate_media(color_scheme="dark")
    assert await looks(page) == "light"


async def test_the_account_says_which_is_in_use_and_goes_back_to_the_device(casa, new_page):
    page = await new_page(**PHONE, color_scheme="light")
    await enter(page)
    await go(page, "Sua conta")
    looks_like = page.get_by_role("group", name="Aparência")
    now = page.locator("#looks")
    await expect(looks_like.get_by_role("button", pressed=True)).to_have_text("Igual ao aparelho")
    await expect(now).to_have_text("Em uso: claro, como está no aparelho.")
    await looks_like.get_by_role("button", name="Escuro").click()
    assert await looks(page) == "dark"
    await expect(now).to_have_text("Em uso: escuro, só neste aparelho.")
    await expect(looks_like.get_by_role("button", pressed=True)).to_have_text("Escuro")
    await expect(looks_like.get_by_role("button")).to_have_text(["Igual ao aparelho", "Claro", "Escuro"])
    await looks_like.get_by_role("button", name="Igual ao aparelho").click()
    assert await looks(page) == "light"
    await page.emulate_media(color_scheme="dark")
    await expect(now).to_have_text("Em uso: escuro, como está no aparelho.")
    assert await looks(page) == "dark"


FRAMES = """
    window.frames_ = [];
    const look = () => {
        if (document.body) frames_.push(getComputedStyle(document.body).backgroundColor);
        requestAnimationFrame(look);
    };
    requestAnimationFrame(look);
"""


async def test_the_other_one_is_never_seen_first_also_without_internet_and_at_the_login(casa, bruno, new_page):
    page, other = await new_page(**PHONE, color_scheme="light"), await new_page(**PHONE, color_scheme="light")
    await page.context.add_init_script(FRAMES)
    await enter(page)
    await enter(other)
    await choose(page, "dark")
    await installed(page)

    async def only_dark() -> None:
        assert await page.evaluate("[...new Set(frames_)]") == [GROUND["dark"]]
        assert await looks(page) == "dark"

    await page.reload()
    await expect(page.locator("header h1")).to_be_visible()
    await only_dark()
    await casa.stop()
    page = await opened_again(page)
    await expect(page.locator("header h1")).to_be_visible()
    await only_dark()
    await casa.start()

    await go(page, "Sua conta")
    await page.get_by_role("button", name="Sair neste aparelho").click()
    await expect(page.get_by_role("button", name="Entrar")).to_be_visible()
    await page.reload()
    await expect(page.get_by_role("button", name="Entrar")).to_be_visible()
    await only_dark()
    await accessible(page, "Entrar no nheww", PHONE, "dark")
    # Another device has not heard of it.
    await other.reload()
    assert await looks(other) == "light"


async def test_it_is_known_before_the_app_itself_is_there(casa, new_page):
    page = await new_page(**PHONE, color_scheme="light")
    await enter(page)
    await choose(page, "dark")
    await installed(page)
    await page.evaluate("navigator.serviceWorker.getRegistration().then(one => one.unregister())")
    await page.route("**/assets/app-*.js", lambda route: route.abort())
    await page.reload()
    assert await page.locator("#app").inner_html() == ""
    assert await looks(page) == "dark"


async def test_other_tabs_of_the_device_change_too(casa, new_page):
    page = await new_page(**PHONE, color_scheme="light")
    await enter(page)
    tab = await page.context.new_page()
    await tab.goto("/")
    await expect(tab.locator("header h1")).to_be_visible()
    await choose(tab, "dark")
    await expect(page.locator("header h1")).to_be_visible()
    assert await looks(page) == "dark"


async def test_with_the_keyboard(casa, new_page):
    page = await new_page(**COMPUTER, color_scheme="light")
    await enter(page)
    await to(page, "light").focus()
    await page.keyboard.press("Tab")
    await page.keyboard.press("Enter")
    assert await looks(page) == "dark"
    await page.keyboard.press("Shift+Tab")
    await page.keyboard.press("Space")
    assert await looks(page) == "light"


@pytest.mark.parametrize("theme", ["light", "dark"])
async def test_what_somebody_chose_stays_and_what_nobody_knows_is_not_followed(casa, new_page, theme):
    page = await new_page(**PHONE, color_scheme=OTHER[theme])
    await page.evaluate("theme => localStorage.setItem('nheww-theme', theme)", theme)
    await page.reload()
    assert await looks(page) == theme
    await page.evaluate("localStorage.setItem('nheww-theme', 'sépia')")  # nothing it knows: the device decides
    await page.reload()
    assert await looks(page) == OTHER[theme]


async def test_whoever_had_the_dim_one_which_is_gone_gets_light(casa, new_page):
    page = await new_page(**PHONE, color_scheme="dark")
    await page.evaluate("localStorage.setItem('nheww-theme', 'dim')")
    await page.reload()
    assert await looks(page) == "light"
    await enter(page)
    await go(page, "Sua conta")
    await expect(page.get_by_role("group", name="Aparência").get_by_role("button", pressed=True)).to_have_text("Claro")


async def test_the_header_has_room_on_the_narrowest_phone_with_a_long_name(casa, new_page):
    name = "Maria Aparecida das Dores de Albuquerque"
    await casa.identity.set_login(name, PASSWORD)
    page = await new_page(viewport={"width": 320, "height": 568}, has_touch=True, is_mobile=True)
    await page.get_by_label("Login").fill(name)
    await page.get_by_label("Senha").fill(PASSWORD)
    await page.get_by_role("button", name="Entrar").click()
    await expect(page.get_by_role("button", name="Mais", exact=True)).to_be_visible()
    sizes = await page.evaluate("""() => {
        const header = document.querySelector('header'), logo = header.querySelector('.logo').getBoundingClientRect();
        return {
            across: document.documentElement.scrollWidth,
            logo: logo.width,
            names: header.querySelector('.status').getBoundingClientRect().left - logo.right,
            high: header.getBoundingClientRect().height,
            pressed: [...header.querySelectorAll('button, a')].map(e => e.getBoundingClientRect()).map(b => [b.width >= 44, b.height >= 44, b.right <= 320]),
        };
    }""")
    assert sizes["across"] == 320 and sizes["high"] <= 63
    assert sizes["logo"] >= 96 and sizes["names"] >= 8  # the name of somebody is cut, never the logo
    assert sizes["pressed"] == [[True, True, True]] * 2  # the search and adding


async def test_a_picture_that_is_open_a_menu_and_a_form_follow_the_device_too(casa, bruno, new_page):
    """With one of them open the button is out of reach, and the device can still change."""
    await send(bruno, receipt(), text="olha o cupom")
    page = await new_page(**COMPUTER, color_scheme="light")
    await enter(page)
    await page.get_by_text("olha o cupom").click(button="right")
    words = page.get_by_role("dialog").get_by_role("button", name="Responder")
    light = await words.evaluate("e => getComputedStyle(e).color")
    await page.emulate_media(color_scheme="dark")
    await expect(page.locator("html")).to_have_attribute("data-theme", "dark")
    assert await words.evaluate("e => getComputedStyle(e).color") != light


async def test_the_login_page_follows_it_too(new_page):
    page = await new_page(**PHONE, color_scheme="dark")
    await expect(page.get_by_role("button", name="Entrar")).to_be_visible()
    assert await looks(page) == "dark"
    await log_in(page)
    await expect(page.locator("header h1")).to_be_visible()
