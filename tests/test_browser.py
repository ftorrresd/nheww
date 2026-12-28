"""The web app in a real browser: what only a browser can show. It needs the built app (`make web`)
and Playwright's Chromium (`make browser`)."""

from __future__ import annotations

from pathlib import Path

import pytest
from playwright.async_api import Page, async_playwright, expect

from nheww.web.app import STATIC
from nheww.web.wire import DevMode
from tests.phones import PASSWORD, ServedCasa

pytestmark = pytest.mark.browser

AXE = Path(__file__).parents[1] / "web" / "node_modules" / "axe-core" / "axe.min.js"
PHONE = {"viewport": {"width": 390, "height": 844}, "has_touch": True, "is_mobile": True}
COMPUTER = {"viewport": {"width": 1280, "height": 800}}


@pytest.fixture(scope="session")
async def playwright():
    if not (STATIC / "index.html").exists():
        pytest.fail("The web app is not built: run `make web`.")
    async with async_playwright() as playwright:
        yield playwright


@pytest.fixture(scope="session")
async def chromium(playwright):
    browser = await playwright.chromium.launch()
    yield browser
    await browser.close()


@pytest.fixture
def dev() -> DevMode | None:
    """Not in dev mode, unless a test says so."""
    return None


@pytest.fixture
async def casa(tmp_path, dev):
    casa = ServedCasa(tmp_path / "nheww.db", dev=dev)
    await casa.start()
    await casa.identity.set_login("Ana", PASSWORD)
    yield casa
    await casa.stop()


@pytest.fixture
async def new_page(chromium, casa):
    """Opens the app as a browser that has never been here. At the end: nothing was asked of any
    other site, and the page broke none of its own rules."""
    contexts, asked, broken = [], [], []

    async def open_page(**options) -> Page:
        context = await chromium.new_context(base_url=casa.site, locale="pt-BR", timezone_id="America/Manaus", **options or PHONE)
        contexts.append(context)
        page = await context.new_page()
        page.set_default_timeout(5000)
        page.on("request", lambda request: asked.append(request.url))
        page.on("pageerror", lambda error: broken.append(str(error)))
        page.on("console", lambda message: "Content Security Policy" in message.text and broken.append(message.text))
        await page.goto("/")
        return page

    yield open_page
    for context in contexts:
        await context.close()
    assert broken == []
    assert [url for url in asked if not url.startswith(f"{casa.site}/")] == []


async def log_in(page: Page, password: str = PASSWORD) -> None:
    await page.get_by_label("Login").fill("Ana")
    await page.get_by_label("Senha").fill(password)
    await page.get_by_role("button", name="Entrar").click()


async def test_a_person_is_still_logged_in_after_closing_the_browser_and_a_server_restart(playwright, casa, tmp_path):
    async def browser():
        return await playwright.chromium.launch_persistent_context(tmp_path / "profile", base_url=casa.site)

    first = await browser()
    page = first.pages[0]
    await page.goto("/")
    await log_in(page)
    await expect(page.get_by_role("heading", name="Conversa")).to_be_visible()
    assert await page.evaluate("document.cookie") == ""  # out of reach of the page's scripts
    await first.close()
    await casa.restart()

    second = await browser()
    page = second.pages[0]
    await page.goto("/")
    await expect(page.get_by_role("heading", name="Conversa")).to_be_visible()
    await second.close()


async def test_with_the_keyboard_only(new_page):
    page = await new_page(**COMPUTER)
    await expect(page.get_by_label("Login")).to_be_focused()
    await page.keyboard.type("ana")
    await page.keyboard.press("Tab")
    await page.keyboard.type("não é esta")
    await page.keyboard.press("Enter")
    # The mistake is announced, and the field it is in is ready to be typed again.
    await expect(page.get_by_role("alert")).to_have_text("Login ou senha incorretos.")
    await expect(page.get_by_label("Senha")).to_be_focused()
    await page.keyboard.press("ControlOrMeta+a")
    await page.keyboard.type(PASSWORD)
    await page.keyboard.press("Enter")

    # Each page says where one is: its heading has the focus, and the tab its name.
    await expect(page.get_by_role("heading", name="Conversa")).to_be_focused()
    await expect(page).to_have_title("Conversa · nheww")
    await page.keyboard.press("Tab")
    await expect(page.get_by_role("link", name="Ana, sua conta")).to_be_focused()
    await page.keyboard.press("Enter")
    await expect(page.get_by_role("heading", name="Sua conta")).to_be_focused()
    await page.go_back()
    await expect(page.get_by_role("heading", name="Conversa")).to_be_focused()


async def test_disconnecting_another_device_and_then_this_one(casa, new_page):
    lost, page = await new_page(), await new_page()
    await log_in(lost)
    await expect(lost.get_by_role("heading", name="Conversa")).to_be_visible()
    await log_in(page)
    await page.get_by_role("link", name="Ana, sua conta").click()
    devices = page.get_by_role("list", name="Aparelhos conectados").get_by_role("listitem")
    await expect(devices).to_have_count(2)
    await expect(devices.first).to_contain_text("Este aparelho")
    await expect(devices.last).to_contain_text("Último uso em 01/12/2026, 11:00")

    await devices.last.get_by_role("button", name="Desconectar").click()
    await expect(devices).to_have_count(1)
    await expect(page.get_by_role("status").filter(has_text="foi desconectado")).to_be_visible()
    await expect(page.get_by_role("heading", name="Aparelhos conectados")).to_be_focused()

    # The lost one is sent to the login page by the first thing it asks.
    await lost.get_by_role("link", name="Ana, sua conta").click()
    await expect(lost.get_by_role("button", name="Entrar")).to_be_visible()

    await devices.first.get_by_role("button", name="Sair").click()
    await expect(page.get_by_role("button", name="Entrar")).to_be_visible()
    await page.reload()
    await expect(page.get_by_role("button", name="Entrar")).to_be_visible()


async def test_changing_the_password(new_page):
    page = await new_page()
    await log_in(page)
    await page.get_by_role("link", name="Ana, sua conta").click()
    await page.get_by_label("Senha atual").fill("não é esta")
    await page.get_by_label("Senha nova").fill("margarida branca")
    await page.get_by_role("button", name="Trocar a senha").click()
    await expect(page.get_by_role("alert")).to_have_text("A senha atual está incorreta.")
    await expect(page.get_by_label("Senha atual")).to_be_focused()
    await page.get_by_label("Senha atual").fill(PASSWORD)
    await page.get_by_role("button", name="Trocar a senha").click()
    await expect(page.get_by_role("status").filter(has_text="Senha trocada.")).to_be_visible()
    await expect(page.get_by_label("Senha nova")).to_have_value("")

    other = await new_page()
    await log_in(other, "margarida branca")
    await expect(other.get_by_role("heading", name="Conversa")).to_be_visible()


async def test_without_a_connection_it_says_so_and_tries_again(casa, new_page):
    page = await new_page()
    await log_in(page)
    await expect(page.get_by_role("heading", name="Conversa")).to_be_visible()
    await page.route("**/api/me", lambda route: route.abort())
    await page.reload()
    await expect(page.get_by_role("alert")).to_contain_text("Não consegui falar com o nheww.")
    await page.unroute("**/api/me")
    await page.get_by_role("button", name="Tentar de novo").click()
    await expect(page.get_by_role("heading", name="Conversa")).to_be_visible()


async def accessible(page: Page, name: str, screen: dict, scheme: str) -> None:
    """The page with this heading, as it is now, breaks no rule in this mode and at any width."""
    await expect(page.get_by_role("heading", name=name)).to_be_visible()
    await page.evaluate(AXE.read_text(encoding="utf-8"))
    found = await page.evaluate("axe.run()")
    assert [(v["id"], [n["html"] for n in v["nodes"]]) for v in found["violations"]] == [], name
    ground = await page.evaluate("getComputedStyle(document.body).backgroundColor")
    assert ground == {"light": "rgb(255, 255, 255)", "dark": "rgb(20, 24, 29)"}[scheme]
    assert await page.evaluate("document.fonts.check('17px Figtree')")
    # Touch targets, and nothing wider than the screen, even a narrow one.
    small = """[...document.querySelectorAll('a, button, input')]
        .map(e => e.type === 'checkbox' ? e.closest('label') : e)
        .filter(e => e.offsetHeight < 44).map(e => e.outerHTML)"""
    assert await page.evaluate(small) == []
    await page.set_viewport_size({"width": 320, "height": 568})
    assert await page.evaluate("document.documentElement.scrollWidth") == 320
    await page.set_viewport_size(screen["viewport"])


@pytest.mark.parametrize("scheme", ["light", "dark"])
@pytest.mark.parametrize("screen", [PHONE, COMPUTER], ids=["phone", "computer"])
async def test_every_page_is_accessible_in_light_and_dark(new_page, screen, scheme):
    page = await new_page(**screen, color_scheme=scheme)

    async def check(name: str) -> None:
        await accessible(page, name, screen, scheme)

    await check("Entrar no nheww")
    await log_in(page, "não é esta")
    await expect(page.get_by_role("alert")).to_be_visible()
    await check("Entrar no nheww")
    await log_in(page)
    await check("Conversa")
    await page.get_by_role("link", name="Ana, sua conta").click()
    await expect(page.get_by_role("listitem")).to_have_count(1)
    await check("Sua conta")


@pytest.mark.parametrize("dev", [DevMode(logins=["Ana", "Bruno"], password=PASSWORD, assistant=False)], ids=["without-the-key"])
@pytest.mark.parametrize("scheme", ["light", "dark"])
@pytest.mark.parametrize("screen", [PHONE, COMPUTER], ids=["phone", "computer"])
async def test_dev_mode_shows_on_every_page_and_says_who_can_log_in(casa, new_page, screen, scheme):
    page = await new_page(**screen, color_scheme=scheme)
    line = page.get_by_role("complementary", name="Modo de desenvolvimento")

    async def check(name: str) -> None:
        await accessible(page, name, screen, scheme)
        await expect(line).to_be_in_viewport()
        await expect(line).to_contain_text("O nheww está indisponível")
        # The line takes its own room: the page fits in what is left.
        assert await page.evaluate("document.documentElement.scrollHeight <= innerHeight")

    await check("Entrar no nheww")
    await expect(page.get_by_text(f"Entre como Ana ou Bruno, com a senha {PASSWORD}.")).to_be_visible()
    await log_in(page)
    await check("Conversa")
    await casa.restart()
    await page.reload()
    await page.get_by_role("link", name="Ana, sua conta").click()
    await check("Sua conta")


async def test_outside_dev_mode_nothing_says_dev_mode(new_page):
    page = await new_page()
    await expect(page.get_by_role("button", name="Entrar")).to_be_visible()
    await expect(page.get_by_role("complementary")).to_have_count(0)
    await expect(page.get_by_text("Entre como")).to_have_count(0)
