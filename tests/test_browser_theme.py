"""Light and dark (#56): the device's setting until somebody chooses, and the choice from then on, on this
device alone. That each page can be read in both is also checked where the page is."""

# ruff: noqa: F811 - pytest's fixtures are imported, and then asked for by name

from __future__ import annotations

import pytest
from playwright.async_api import Locator, Page, expect

from tests.phones import PASSWORD
from tests.pictures import receipt
from tests.test_browser import (  # noqa: F401
    COMPUTER,
    PHONE,
    accessible,
    bruno,
    casa,
    chromium,
    dev,
    enter,
    log_in,
    new_page,
    playwright,
)
from tests.test_browser_colours import busy  # noqa: F401
from tests.test_files import send
from tests.test_installed import installed, opened_again
from tests.test_painel_page import figure, top

pytestmark = pytest.mark.browser

GROUND = {"light": "rgb(255, 255, 255)", "dark": "rgb(20, 24, 29)"}
OTHER = {"light": "dark", "dark": "light"}


def to(page: Page, theme: str) -> Locator:
    """The button in the top bar, which is called after what it does."""
    name = {"light": "Mudar para o modo claro", "dark": "Mudar para o modo escuro"}[theme]
    return page.locator("header").get_by_role("button", name=name)


async def looks(page: Page) -> str:
    """Which one the whole page is in: what it is drawn on, what the browser draws, and the bar of the system."""
    ground, browsers, bars = await page.evaluate("""() => [
        getComputedStyle(document.body).backgroundColor,
        getComputedStyle(document.documentElement).colorScheme,
        [...document.querySelectorAll('meta[name=theme-color]')].filter(m => !m.media || matchMedia(m.media).matches).map(m => m.content),
    ]""")
    [name] = [name for name, colour in GROUND.items() if colour == ground]
    assert browsers == name
    red, green, blue = (int(bars[0][n : n + 2], 16) for n in (1, 3, 5))
    assert f"rgb({red}, {green}, {blue})" == ground
    return name


@pytest.mark.parametrize("scheme", ["light", "dark"])
@pytest.mark.parametrize("screen", [PHONE, COMPUTER], ids=["phone", "computer"])
async def test_one_press_changes_all_of_it_whatever_the_device_is_set_to(busy, new_page, screen, scheme):
    page = await new_page(**screen, color_scheme=scheme)
    await enter(page)
    assert await looks(page) == scheme
    wall = page.locator(".messages")
    before = await wall.evaluate("e => getComputedStyle(e).backgroundColor")
    await to(page, OTHER[scheme]).click()
    # At once: nothing fades from one to the other.
    assert await page.evaluate("document.getAnimations().length") == 0
    assert await looks(page) == OTHER[scheme]
    assert await wall.evaluate("e => getComputedStyle(e).backgroundColor") != before
    await expect(to(page, scheme)).to_be_focused()
    said = {"light": "Modo claro ativado.", "dark": "Modo escuro ativado."}
    await expect(page.locator("header [aria-live]")).to_have_text(said[OTHER[scheme]])

    await accessible(page, "Casa", screen, OTHER[scheme])
    await top(page).click() if screen is PHONE else None
    await figure(page, "Saiu").click()
    await accessible(page, "Saiu", screen, OTHER[scheme])
    await page.goto("/#conta")
    await accessible(page, "Sua conta", screen, OTHER[scheme])


async def test_until_somebody_presses_it_the_device_decides(casa, new_page):
    page = await new_page(**PHONE, color_scheme="light")
    await enter(page)
    await page.emulate_media(color_scheme="dark")  # as the phone does in the evening
    await expect(to(page, "light")).to_be_visible()
    assert await looks(page) == "dark"
    assert await page.evaluate("localStorage.length") == 0

    await to(page, "light").click()
    await page.emulate_media(color_scheme="light")
    await page.emulate_media(color_scheme="dark")
    assert await looks(page) == "light"


async def test_the_account_says_which_is_in_use_and_goes_back_to_the_device(casa, new_page):
    page = await new_page(**PHONE, color_scheme="light")
    await enter(page)
    await page.get_by_role("link", name="Ana, sua conta").click()
    looks_like = page.get_by_role("group", name="Aparência")
    now = page.locator("#looks")
    await expect(looks_like.get_by_role("button", pressed=True)).to_have_text("Igual ao aparelho")
    await expect(now).to_have_text("Em uso: modo claro, como está no aparelho.")
    await looks_like.get_by_role("button", name="Escuro").click()
    assert await looks(page) == "dark"
    await expect(now).to_have_text("Em uso: modo escuro, só neste aparelho.")
    await expect(looks_like.get_by_role("button", pressed=True)).to_have_text("Escuro")
    await looks_like.get_by_role("button", name="Igual ao aparelho").click()
    assert await looks(page) == "light"
    await page.emulate_media(color_scheme="dark")
    await expect(now).to_have_text("Em uso: modo escuro, como está no aparelho.")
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
    await to(page, "dark").click()
    await installed(page)

    async def only_dark() -> None:
        assert await page.evaluate("[...new Set(frames_)]") == [GROUND["dark"]]
        assert await looks(page) == "dark"

    await page.reload()
    await expect(to(page, "light")).to_be_visible()
    await only_dark()
    await casa.stop()
    page = await opened_again(page)
    await expect(to(page, "light")).to_be_visible()
    await only_dark()
    await casa.start()

    await page.get_by_role("link", name="Ana, sua conta").click()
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
    await to(page, "dark").click()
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
    await expect(to(tab, "dark")).to_be_visible()
    await to(tab, "dark").click()
    await expect(to(page, "light")).to_be_visible()
    assert await looks(page) == "dark"


async def test_with_the_keyboard(casa, new_page):
    page = await new_page(**COMPUTER, color_scheme="light")
    await enter(page)
    await to(page, "dark").focus()
    await page.keyboard.press("Enter")
    assert await looks(page) == "dark"
    await page.keyboard.press("Space")
    assert await looks(page) == "light"


async def test_there_is_room_for_it_and_for_one_more_with_a_long_name(casa, new_page):
    name = "Maria Aparecida das Dores de Albuquerque"
    await casa.identity.set_login(name, PASSWORD)
    page = await new_page(viewport={"width": 320, "height": 568}, has_touch=True, is_mobile=True)
    await page.get_by_label("Login").fill(name)
    await page.get_by_label("Senha").fill(PASSWORD)
    await page.get_by_role("button", name="Entrar").click()
    await expect(to(page, "dark")).to_be_visible()
    # The magnifying glass of the search (#54) comes beside it.
    await page.evaluate("""() => {
        const button = document.querySelector('header button');
        button.before(button.cloneNode(true));
    }""")
    sizes = await page.evaluate("""() => {
        const header = document.querySelector('header'), title = header.querySelector('h1');
        return {
            across: document.documentElement.scrollWidth,
            title: title.getBoundingClientRect().width - title.firstChild.parentElement.scrollWidth,
            high: header.getBoundingClientRect().height,
            pressed: [...header.querySelectorAll('button, a')].map(e => e.getBoundingClientRect()).map(b => [b.width >= 44, b.height >= 44, b.right <= 320]),
        };
    }""")
    assert sizes["across"] == 320 and sizes["title"] >= -1 and sizes["high"] <= 62
    assert sizes["pressed"] == [[True, True, True]] * 3
    await expect(page.get_by_role("link", name=f"{name}, sua conta")).to_be_visible()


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
    await expect(to(page, "light")).to_be_visible()
