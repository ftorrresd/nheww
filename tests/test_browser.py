"""The web app in a real browser: what only a browser can show. It needs the built app (`make web`)
and Playwright's Chromium (`make browser`)."""

from __future__ import annotations

import asyncio
import re
from datetime import datetime
from pathlib import Path

import pytest
from playwright.async_api import Locator, Page, async_playwright, expect

from nheww.models import Inbound
from nheww.web.app import STATIC
from nheww.web.wire import DevMode
from tests.phones import PASSWORD, ServedCasa, write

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
    await expect(page.get_by_role("heading", name="Casa")).to_be_visible()
    assert await page.evaluate("document.cookie") == ""  # out of reach of the page's scripts
    await first.close()
    await casa.restart()

    second = await browser()
    page = second.pages[0]
    await page.goto("/")
    await expect(page.get_by_role("heading", name="Casa")).to_be_visible()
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
    await expect(page.get_by_role("heading", name="Casa")).to_be_focused()
    await expect(page).to_have_title("Casa · nheww")
    await page.keyboard.press("Tab")
    await expect(page.get_by_role("link", name="Ana, sua conta")).to_be_focused()
    await page.keyboard.press("Enter")
    await expect(page.get_by_role("heading", name="Sua conta")).to_be_focused()
    await page.go_back()
    await expect(page.get_by_role("heading", name="Casa")).to_be_focused()


async def test_disconnecting_another_device_and_then_this_one(casa, new_page):
    lost, page = await new_page(), await new_page()
    await log_in(lost)
    await expect(lost.get_by_role("heading", name="Casa")).to_be_visible()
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
    await expect(other.get_by_role("heading", name="Casa")).to_be_visible()


async def test_without_a_connection_it_says_so_and_tries_again(casa, new_page):
    page = await new_page()
    await log_in(page)
    await expect(page.get_by_role("heading", name="Casa")).to_be_visible()
    await page.route("**/api/me", lambda route: route.abort())
    await page.reload()
    await expect(page.get_by_role("alert")).to_contain_text("Não consegui falar com o nheww.")
    await page.unroute("**/api/me")
    await page.get_by_role("button", name="Tentar de novo").click()
    await expect(page.get_by_role("heading", name="Casa")).to_be_visible()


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
    await check("Casa")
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
    await check("Casa")
    await casa.restart()
    await page.reload()
    await page.get_by_role("link", name="Ana, sua conta").click()
    await check("Sua conta")


async def test_outside_dev_mode_nothing_says_dev_mode(new_page):
    page = await new_page()
    await expect(page.get_by_role("button", name="Entrar")).to_be_visible()
    await expect(page.get_by_role("complementary")).to_have_count(0)
    await expect(page.get_by_text("Entre como")).to_have_count(0)


# --- the conversa ---------------------------------------------------------------------------------


@pytest.fixture
async def bruno(casa):
    """Bruno's phone, without a screen."""
    await casa.identity.set_login("Bruno", PASSWORD)
    return await casa.logged_in("Bruno")


async def enter(page: Page, *, connected: bool = True) -> None:
    await page.get_by_label("Login").fill("Ana")
    await page.get_by_label("Senha").fill(PASSWORD)
    await page.get_by_role("button", name="Entrar").click()
    await expect(field(page)).to_be_visible()
    if connected:
        await expect(page.get_by_text("Conectando…")).to_have_count(0)


def field(page: Page) -> Locator:
    return page.get_by_role("textbox", name="Mensagem")


def bubbles(page: Page) -> Locator:
    return page.locator(".message .text")


async def said(casa, person: int, *texts: str) -> None:
    for text in texts:
        await casa.store.write(Inbound(person, text=text))


def many(first: int, last: int) -> list[str]:
    return [f"mensagem {n}" for n in range(first, last + 1)]


async def on_screen(message: Locator) -> float | None:
    """How far from the top of the messages it is; None when no part of it can be seen."""
    return await message.evaluate("""e => {
        const box = e.closest('.messages').getBoundingClientRect(), own = e.getBoundingClientRect();
        return own.bottom <= box.top || own.top >= box.bottom ? null : own.top - box.top;
    }""")


async def scroll(page: Page, top: str) -> None:
    await page.locator(".messages").evaluate(f"e => {{ e.scrollTop = {top}; }}")


# --- live -----------------------------------------------------------------------------------------


async def test_two_people_write_to_each_other(casa, bruno, new_page):
    page = await new_page()
    await enter(page)
    await expect(page.get_by_text("Nenhuma mensagem ainda.")).to_be_visible()
    await expect(page.get_by_text("Ana e Bruno")).to_be_visible()
    await field(page).fill("mercado 120\n  farmácia 30\n<b>oi</b> 👩🏽‍👩🏽‍👧🏽 🇧🇷")
    await page.get_by_role("button", name="Enviar").click()
    await expect(field(page)).to_have_value("")
    await expect(field(page)).to_be_focused()  # so the keyboard stays open
    await write(bruno, "certo", "1")
    await write(bruno, "e a luz?", "2")
    await expect(bubbles(page)).to_have_count(3)
    # As typed: every line, and nothing taken for markup.
    assert await bubbles(page).first.inner_text() == "mercado 120\n  farmácia 30\n<b>oi</b> 👩🏽‍👩🏽‍👧🏽 🇧🇷"
    # A name where the person changes, and not on the next line.
    assert await page.locator(".message strong").all_inner_texts() == ["Ana", "Bruno"]
    mine, other = await page.locator(".bubble").nth(0).bounding_box(), await page.locator(".bubble").nth(1).bounding_box()
    assert mine["x"] + mine["width"] > 370 and other["x"] < 20
    await expect(page.get_by_role("log")).to_have_text("Bruno: e a luz?")


async def test_a_device_that_is_disconnected_goes_to_the_login_page_by_itself(casa, new_page):
    page = await new_page()
    await enter(page)
    ana = await casa.identity.store.person(1)
    [device] = await casa.identity.devices(ana)
    await casa.identity.disconnect(ana, device.id)
    await expect(page.get_by_role("button", name="Entrar")).to_be_visible()


async def test_it_catches_up_after_nheww_restarts(casa, bruno, new_page):
    page = await new_page()
    await enter(page)
    await said(casa, 2, "antes")
    await expect(bubbles(page)).to_have_text(["antes"])
    await casa.stop()
    await expect(page.get_by_text("Conectando…")).to_be_visible()
    await casa.start()
    await said(casa, 2, "durante")
    await expect(bubbles(page)).to_have_text(["antes", "durante"])


async def test_a_connection_that_went_silent_is_given_up_and_made_again(casa, bruno, new_page):
    page = await new_page()
    await page.clock.install()
    asked = []

    async def swallowed(route) -> None:
        asked.append(route)
        if len(asked) > 1:
            await route.continue_()  # the first is never answered: a phone that changed networks

    await page.route("**/api/conversa/live*", swallowed)
    await enter(page, connected=False)
    await expect(page.get_by_text("Nenhuma mensagem ainda.")).to_be_visible()
    await said(casa, 2, "oi")
    await page.clock.run_for(30_000)
    assert len(asked) == 1 and await bubbles(page).count() == 0
    await page.clock.run_for(12_000)
    await expect(bubbles(page)).to_have_text(["oi"])


async def test_a_restored_copy_of_the_database_is_opened_again(casa, new_page):
    page = await new_page()
    await enter(page)
    await said(casa, 1, *many(1, 3))
    await expect(bubbles(page)).to_have_count(3)
    await casa.stop()
    await casa.start()
    casa.db.run("DELETE FROM messages WHERE id > 1")
    await expect(bubbles(page)).to_have_text(["mensagem 1"])


# --- sending --------------------------------------------------------------------------------------


async def test_a_message_whose_answer_was_lost_is_sent_again_and_appears_once(casa, new_page):
    page = await new_page()
    await page.route("**/api/conversa/live*", lambda route: route.abort())  # nothing else tells
    await enter(page, connected=False)
    await expect(page.get_by_text("Nenhuma mensagem ainda.")).to_be_visible()
    sent = []

    async def lose_the_answer(route) -> None:
        if route.request.method == "POST":
            sent.append(route.request.post_data)
            await route.fetch()  # it arrived
            if len(sent) == 1:
                return await route.abort()
        await route.continue_()

    await page.route("**/api/conversa", lose_the_answer)
    await field(page).fill("oi")
    await page.get_by_role("button", name="Enviar").click()
    await expect(page.get_by_role("img", name="Esperando para enviar")).to_have_count(0)
    await expect(bubbles(page)).to_have_text(["oi"])
    assert len(sent) == 2 and sent[0] == sent[1]
    assert [i["text"] for i in await casa.store.conversa()] == ["oi"]


async def test_what_was_not_sent_survives_a_reload_and_goes_in_order(casa, bruno, new_page):
    page = await new_page()
    await enter(page)
    await page.route("**/api/conversa", lambda route: route.abort() if route.request.method == "POST" else route.continue_())
    for text in ("um", "dois", "três"):
        await field(page).fill(text)
        await page.get_by_role("button", name="Enviar").click()
    await field(page).fill("ainda escrevendo")
    await expect(page.get_by_role("img", name="Esperando para enviar")).to_have_count(3)
    await write(bruno, "oi", "1")
    await page.reload()
    await expect(bubbles(page)).to_have_text(["oi", "um", "dois", "três"])
    await expect(field(page)).to_have_value("ainda escrevendo")
    await expect(page.get_by_role("img", name="Esperando para enviar")).to_have_count(3)
    await page.unroute("**/api/conversa")
    await expect(page.get_by_role("img", name="Esperando para enviar")).to_have_count(0, timeout=15_000)
    assert [i["text"] for i in await casa.store.conversa()] == ["oi", "um", "dois", "três"]
    await page.reload()
    await expect(bubbles(page)).to_have_text(["oi", "um", "dois", "três"])


async def test_without_a_network_it_waits_and_goes_when_it_is_back(casa, new_page):
    page = await new_page()
    await enter(page)
    await page.context.set_offline(True)
    await expect(page.get_by_text("Conectando…")).to_be_visible()
    await field(page).fill("sem sinal")
    await page.get_by_role("button", name="Enviar").click()
    await expect(bubbles(page)).to_have_text(["sem sinal"])  # at once
    await said(casa, 1, "do outro aparelho")
    await page.context.set_offline(False)
    await expect(bubbles(page)).to_have_text(["do outro aparelho", "sem sinal"])
    await expect(page.get_by_role("img", name="Esperando para enviar")).to_have_count(0)


async def test_a_message_that_cannot_be_accepted_goes_back_to_be_written(casa, new_page):
    page = await new_page()
    await enter(page)
    await field(page).fill("a" * 10_003)
    await page.get_by_role("button", name="Enviar").click()
    await expect(page.get_by_role("alert")).to_have_text("A mensagem passa do tamanho máximo em 3 caracteres. Divida-a em duas.")
    await expect(field(page)).to_have_value("a" * 10_003)

    await page.route("**/api/conversa", lambda route: route.fulfill(status=422, json={"error": "Pedido inválido."}))
    await field(page).fill("oi")
    await page.get_by_role("button", name="Enviar").click()
    await expect(page.get_by_role("alert")).to_have_text("Pedido inválido.")
    await expect(field(page)).to_have_value("oi")
    await expect(bubbles(page)).to_have_count(0)


async def test_enter_sends_on_a_computer_and_breaks_the_line_on_a_phone(new_page):
    computer, phone = await new_page(**COMPUTER), await new_page()
    for page in (computer, phone):
        await enter(page)
        await field(page).focus()
        await page.keyboard.type("um")
        await page.keyboard.press("Shift+Enter")
        await page.keyboard.type("dois")
        await page.keyboard.press("Enter")
    await expect(field(phone)).to_have_value("um\ndois\n")
    await expect(field(computer)).to_have_value("")
    assert await bubbles(computer).inner_text() == "um\ndois"


# --- reading --------------------------------------------------------------------------------------


async def test_addresses_are_links_that_open_outside(casa, new_page):
    await said(casa, 1, "veja (https://example.com/a_(b)?q=1&r=2), www.example.com. e não javascript:alert(1) nem <a href=x>")
    page = await new_page()
    await enter(page)
    links = bubbles(page).get_by_role("link")
    assert await links.evaluate_all("all => all.map(a => [a.textContent, a.href, a.target, a.rel])") == [
        ["https://example.com/a_(b)?q=1&r=2", "https://example.com/a_(b)?q=1&r=2", "_blank", "noopener noreferrer"],
        ["www.example.com", "https://www.example.com/", "_blank", "noopener noreferrer"],
    ]


async def test_days_are_told_apart_and_change_at_midnight(casa, new_page):
    for day, text in (("2025-12-31", "ano passado"), ("2026-11-29", "domingo"), ("2026-11-30", "ontem"), ("2026-12-01", "hoje")):
        casa.now = datetime.fromisoformat(f"{day}T15:00:00Z")
        await said(casa, 1, text)
    page = await new_page()
    await page.clock.install(time=casa.now)
    await enter(page)
    days = page.locator(".day")
    await expect(days).to_have_text(["31 de dezembro de 2025", "29 de novembro", "Ontem", "Hoje"])
    await expect(page.locator(".message time").last).to_have_text("11:00")
    await page.clock.fast_forward("14:00:00")
    await expect(days).to_have_text(["31 de dezembro de 2025", "29 de novembro", "30 de novembro", "Ontem"])


async def test_older_messages_load_on_the_way_back_to_the_first(casa, new_page):
    await said(casa, 1, *many(1, 200))
    page = await new_page()
    asked = []
    page.on("request", lambda request: "/older" in request.url and asked.append(request.url))
    await enter(page)
    await expect(bubbles(page).last).to_be_in_viewport()
    assert asked == [] and await bubbles(page).count() == 50  # what has to be read, and no more
    first = page.get_by_text("mensagem 1", exact=True)
    async with asyncio.timeout(5):
        while not await first.count():
            await scroll(page, "0")
            await page.wait_for_timeout(20)
    await expect(page.get_by_text("Carregando mensagens mais antigas…")).to_have_count(0)
    assert await bubbles(page).all_inner_texts() == many(1, 200)


async def test_a_page_of_older_messages_leaves_the_one_being_read_where_it_is(casa, new_page):
    await said(casa, 1, *many(1, 200))
    page = await new_page()
    held = []

    async def hold(route) -> None:
        held.append(route)

    await page.route("**/api/conversa/older*", hold)
    await enter(page)
    await expect(bubbles(page)).to_have_count(50)
    await scroll(page, "200")
    read = page.get_by_text("mensagem 157", exact=True)
    before = await on_screen(read)
    assert before is not None
    async with asyncio.timeout(5):
        while not held:
            await page.wait_for_timeout(20)
    await held[0].continue_()
    await expect(bubbles(page)).to_have_count(100)
    assert abs(await on_screen(read) - before) < 1.5
    # Nor does a new one move it.
    await said(casa, 1, "nova")
    await expect(bubbles(page)).to_have_count(101)
    assert abs(await on_screen(read) - before) < 1.5


async def test_new_messages_are_followed_at_the_end_and_counted_away_from_it(casa, bruno, new_page):
    await said(casa, 1, *many(1, 40))
    page = await new_page()
    await enter(page)
    newest = page.locator("button.newest")
    await write(bruno, "no fim", "1")
    await expect(page.get_by_text("no fim", exact=True)).to_be_in_viewport()
    await expect(newest).to_have_count(0)

    await scroll(page, "e.scrollHeight - e.clientHeight - 700")
    await expect(newest).to_have_accessible_name("Ir para a mensagem mais recente")
    for n in ("2", "3"):
        await write(bruno, f"longe {n}", n)
    await expect(newest).to_have_accessible_name("Ir para as 2 mensagens novas")
    await expect(newest).to_have_text("2")
    await newest.click()
    await expect(page.get_by_text("longe 3", exact=True)).to_be_in_viewport()
    await expect(newest).to_have_count(0)

    # Writing goes to the end from anywhere.
    await scroll(page, "0")
    await field(page).fill("minha")
    await page.get_by_role("button", name="Enviar").click()
    await expect(page.get_by_text("minha", exact=True)).to_be_in_viewport()


async def test_it_opens_at_the_first_unread_message(casa, bruno, new_page):
    await said(casa, 1, *many(1, 5))
    page = await new_page()
    await enter(page)
    await expect(bubbles(page)).to_have_count(5)
    await expect(page.locator(".unread")).to_have_count(0)  # a new device: nothing is news
    await page.goto("about:blank")
    await said(casa, 2, *many(6, 80))
    await page.goto(casa.site)
    mark = page.locator(".unread")
    await expect(mark).to_have_text("Mensagens não lidas")
    await expect(bubbles(page)).to_have_count(80)
    assert await mark.evaluate("e => e.nextElementSibling.querySelector('.text').textContent") == "mensagem 6"
    assert 0 <= await on_screen(mark) < 60
    unread = page.locator("button.newest")
    count = int(await unread.inner_text())
    assert 50 < count < 75  # the ones on the screen are read
    await unread.click()
    await expect(unread).to_have_count(0)
    await page.reload()
    await expect(bubbles(page).last).to_be_in_viewport()
    await expect(mark).to_have_count(0)


async def test_what_was_missed_while_away_is_marked_and_not_scrolled_past(casa, bruno, new_page):
    await said(casa, 1, *many(1, 40))
    page = await new_page()
    await enter(page)
    await expect(bubbles(page).last).to_be_in_viewport()
    await page.context.set_offline(True)
    await expect(page.get_by_text("Conectando…")).to_be_visible()
    await said(casa, 2, *many(41, 80))
    await page.context.set_offline(False)
    await expect(bubbles(page)).to_have_count(80)
    await expect(page.locator(".unread")).to_be_in_viewport()
    await expect(page.get_by_text("mensagem 41", exact=True)).to_be_in_viewport()
    await expect(page.get_by_text("mensagem 80", exact=True)).not_to_be_in_viewport()


async def test_what_arrives_while_the_app_is_not_on_the_screen_is_not_read(casa, bruno, new_page):
    await said(casa, 1, *many(1, 40))
    page = await new_page()
    await enter(page)
    await expect(bubbles(page).last).to_be_in_viewport()

    async def show(state: str) -> None:
        await page.evaluate("""state => {
            Object.defineProperty(document, 'hidden', { value: state === 'hidden', configurable: true });
            Object.defineProperty(document, 'visibilityState', { value: state, configurable: true });
            document.dispatchEvent(new Event('visibilitychange'));
        }""", state)

    await show("hidden")
    await said(casa, 2, *many(41, 80))
    await expect(bubbles(page)).to_have_count(80)
    await expect(page.get_by_text("mensagem 41", exact=True)).not_to_be_in_viewport()
    await show("visible")
    await expect(page.locator(".unread")).to_be_in_viewport()
    await expect(page.get_by_text("mensagem 41", exact=True)).to_be_in_viewport()


async def test_going_to_the_account_and_back_loses_nothing(casa, bruno, new_page):
    page = await new_page()
    await enter(page)
    await field(page).fill("rascunho")
    await page.get_by_role("link", name="Ana, sua conta").click()
    await write(bruno, "oi", "1")
    await expect(page.get_by_role("listitem")).to_have_count(1)
    await page.get_by_role("link", name="Conversa").click()
    await expect(bubbles(page)).to_have_text(["oi"])
    await expect(field(page)).to_have_value("rascunho")


# --- the keyboard of a phone ----------------------------------------------------------------------


async def _above_the_keyboard(page: Page, bottom: float) -> None:
    """The text bar ends above `bottom`, and the last message right above the text bar."""
    async with asyncio.timeout(5):
        while True:
            text, last = await field(page).bounding_box(), await page.locator(".bubble").last.bounding_box()
            if text["y"] + text["height"] <= bottom and 0 <= text["y"] - last["y"] - last["height"] < 40:
                return
            await page.wait_for_timeout(20)


async def test_the_keyboard_covers_neither_the_text_bar_nor_the_last_message(casa, new_page):
    await said(casa, 1, *many(1, 40))
    page = await new_page()
    await enter(page)
    # Android makes the page smaller.
    await field(page).focus()
    await page.set_viewport_size({"width": 390, "height": 500})
    await _above_the_keyboard(page, 500)
    await page.set_viewport_size(PHONE["viewport"])
    # An iPhone says that less of the page can be seen, and may push it up.
    await page.evaluate("""() => {
        Object.defineProperty(visualViewport, 'height', { value: 480, configurable: true });
        Object.defineProperty(visualViewport, 'offsetTop', { value: 60, configurable: true });
        visualViewport.dispatchEvent(new Event('resize'));
    }""")
    await _above_the_keyboard(page, 540)
    top = await page.locator(".conversa").evaluate("e => e.getBoundingClientRect().top")
    assert top == 60
    # A text of many lines makes the bar higher, and the last message moves with it.
    await field(page).fill("\n".join("linha" for _ in range(12)))
    await _above_the_keyboard(page, 540)
    await page.evaluate("""() => {
        delete visualViewport.height; delete visualViewport.offsetTop;
        visualViewport.dispatchEvent(new Event('resize'));
    }""")
    await expect(page.locator(".conversa")).to_have_css("height", "844px")


# --- how it looks ---------------------------------------------------------------------------------


@pytest.mark.parametrize("scheme", ["light", "dark"])
@pytest.mark.parametrize("screen", [PHONE, COMPUTER], ids=["phone", "computer"])
async def test_the_conversa_is_accessible(casa, bruno, new_page, screen, scheme):
    casa.now = datetime.fromisoformat("2026-11-30T15:00:00Z")
    await said(casa, 1, "você busca na escola hoje?")
    await said(casa, 2, "busco sim, 17h 👍🏽", "olha isto:\nhttps://example.com/um/endereco/que/nao/acaba/mais/de/tao/comprido/que/ficou")
    casa.now = datetime.fromisoformat("2026-12-01T15:00:00Z")
    await said(casa, 1, "paguei 45 no almoço no Sabor Mineiro 🍲")
    page = await new_page(**screen, color_scheme=scheme)
    await enter(page)
    await page.goto("about:blank")
    await said(casa, 2, *many(1, 30))
    await page.goto(casa.site)
    await expect(page.locator(".unread")).to_be_visible()
    await page.route("**/api/conversa", lambda route: route.abort() if route.request.method == "POST" else route.continue_())

    async def check() -> None:
        await page.evaluate(AXE.read_text(encoding="utf-8"))
        found = await page.evaluate("axe.run()")
        assert [(v["id"], [n["html"] for n in v["nodes"]]) for v in found["violations"]] == []
        small = "[...document.querySelectorAll('a:not(.text a), button, textarea')].filter(e => e.offsetHeight < 44).map(e => e.outerHTML)"
        assert await page.evaluate(small) == []
        await page.set_viewport_size({"width": 320, "height": 568})
        assert await page.evaluate("Math.max(document.documentElement.scrollWidth, document.querySelector('.messages').scrollWidth)") == 320
        await page.set_viewport_size(screen["viewport"])

    await expect(page.locator("button.newest")).to_be_visible()
    await check()
    await field(page).fill("vou ao mercado,\nprecisa de algo?")
    await page.get_by_role("button", name="Enviar").click()
    await expect(page.get_by_role("img", name=re.compile("Esperando"))).to_be_visible()
    await field(page).fill("e outra")
    await check()
