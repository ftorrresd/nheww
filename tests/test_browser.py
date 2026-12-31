"""The web app in a real browser: what only a browser can show. It needs the built app (`make web`)
and Playwright's Chromium (`make browser`)."""

from __future__ import annotations

import asyncio
import os
import re
from datetime import datetime
from pathlib import Path

import pytest
from playwright.async_api import Locator, Page, async_playwright, expect

from nheww.conversa import StoredConversa
from nheww.models import Inbound
from nheww.web.app import STATIC
from nheww.web.wire import DevMode
from tests.helpers import BRUNO, FakeLLM, excluded, say, use
from tests.phones import PASSWORD, ServedCasa, write

pytestmark = pytest.mark.browser

GROUND = {"light": "rgb(250, 249, 246)", "dark": "rgb(28, 28, 26)"}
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
        context = await chromium.new_context(**{"base_url": casa.site, "locale": "pt-BR", "timezone_id": "America/Manaus"} | (options or PHONE))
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
    own = (f"{casa.site}/", f"blob:{casa.site}/", "intent:")  # the last is a screen of the phone, and no site
    assert [url for url in asked if not url.startswith(own)] == []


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
    await expect(page.get_by_role("link", name="Buscar na conversa")).to_be_focused()
    await page.keyboard.press("Tab")
    await expect(page.get_by_role("button", name="Adicionar lançamento")).to_be_focused()
    # The rail comes before the page: the places are one Tab from each other, and below them are the mode and the account.
    rail = page.locator(".rail")
    await rail.get_by_role("link", name="Conversa").focus()
    for name in ("Painel", "Lançamentos", "Cotas", "Metas", "Fixos", "Categorias", "Contas e cartões", "Relatórios"):
        await page.keyboard.press("Tab")
        await expect(rail.get_by_role("link", name=name)).to_be_focused()
    for name in ("Claro", "Escuro"):
        await page.keyboard.press("Tab")
        await expect(rail.get_by_role("button", name=name)).to_be_focused()
    await page.keyboard.press("Tab")
    await expect(rail.get_by_role("link", name="Ana Sua conta")).to_be_focused()
    await page.keyboard.press("Enter")
    await expect(page.get_by_role("heading", name="Sua conta")).to_be_focused()
    await page.go_back()
    await expect(page.get_by_role("heading", name="Conversa")).to_be_focused()


async def log_out(page: Page) -> None:
    """From "Sua conta", as a person does it: the button at the top, and yes to its question."""
    await page.get_by_role("button", name="Sair da conta").click()
    await page.get_by_role("alertdialog", name="Sair da conta?").get_by_role("button", name="Sair da conta").click()
    await expect(page.get_by_role("button", name="Entrar")).to_be_visible()


async def test_disconnecting_another_device(casa, new_page):
    lost, page = await new_page(), await new_page()
    await log_in(lost)
    await expect(lost.get_by_role("heading", name="Conversa")).to_be_visible()
    await log_in(page)
    await go(page, "Sua conta")
    devices = page.get_by_role("list", name="Aparelhos conectados").get_by_role("listitem")
    await expect(devices).to_have_count(2)
    await expect(devices.first).to_contain_text("Este aparelho")
    await expect(devices.first.get_by_role("button")).to_have_count(0)  # one logs out at the top of the page
    await expect(devices.last).to_contain_text("Último uso em 01/12/2026, 12:00")

    await devices.last.get_by_role("button", name="Desconectar").click()
    await expect(devices).to_have_count(1)
    await expect(page.get_by_role("status").filter(has_text="Você desconectou")).to_be_visible()
    await expect(page.get_by_role("heading", name="Aparelhos conectados")).to_be_focused()

    # The lost one is sent to the login page by the first thing it asks.
    await go(lost, "Sua conta")
    await expect(lost.get_by_role("button", name="Entrar")).to_be_visible()


async def test_logging_out_leaves_the_other_devices_and_people_as_they_are(casa, bruno, new_page):
    other, page = await new_page(), await new_page()
    await log_in(other)
    await expect(other.get_by_role("heading", name="Conversa")).to_be_visible()
    await log_in(page)
    await go(page, "Sua conta")
    await log_out(page)
    await page.go_back()
    await expect(page.get_by_role("button", name="Entrar")).to_be_visible()
    await expect(field(page)).to_have_count(0)
    await page.reload()
    await expect(page.get_by_role("button", name="Entrar")).to_be_visible()

    await go(other, "Sua conta")
    await expect(other.get_by_role("list", name="Aparelhos conectados").get_by_role("listitem")).to_have_count(1)
    assert (await bruno.get("/api/me")).status_code == 200


@pytest.mark.parametrize("screen", [PHONE, COMPUTER], ids=["phone", "computer"])
async def test_logging_out_with_the_keyboard_asks_first(casa, new_page, screen):
    page = await new_page(**screen)
    await log_in(page)
    await go(page, "Sua conta")
    await expect(page.get_by_role("heading", name="Sua conta")).to_be_focused()
    button = page.get_by_role("button", name="Sair da conta")
    await expect(button).to_be_in_viewport(ratio=1)
    question = page.get_by_role("alertdialog", name="Sair da conta?")
    for cancel in ("Enter", "Escape"):
        await button.focus()
        await page.keyboard.press("Enter")
        await expect(question).to_have_accessible_description("Para entrar de novo neste aparelho, você vai precisar da sua senha.")
        await expect(question.get_by_role("button", name="Cancelar")).to_be_focused()
        await page.keyboard.press(cancel)
        await expect(question).to_have_count(0)
        await expect(button).to_be_focused()
    await page.reload()
    await expect(page.get_by_role("heading", name="Sua conta")).to_be_focused()
    await page.keyboard.press("Tab")
    await expect(button).to_be_focused()  # the first thing of the page
    await page.keyboard.press("Enter")
    await expect(question.get_by_role("button", name="Cancelar")).to_be_focused()
    await page.keyboard.press("Tab")
    await page.keyboard.press("Enter")
    await expect(page.get_by_label("Login")).to_be_focused()


async def test_changing_the_password(new_page):
    page = await new_page()
    await log_in(page)
    await go(page, "Sua conta")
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
    await expect(page.get_by_role("button", name="Entrar")).to_be_visible()
    await page.route("**/api/me", lambda route: route.abort())
    await page.reload()
    await expect(page.get_by_role("alert")).to_contain_text("Não deu para falar com o nheww.")
    await page.unroute("**/api/me")
    await page.get_by_role("button", name="Tentar de novo").click()
    await expect(page.get_by_role("button", name="Entrar")).to_be_visible()


async def test_who_is_logged_in_is_asked_once_and_before_the_app_has_arrived(casa, new_page):
    """On a slow phone the app takes longest to arrive, and nothing can be shown before this is known."""
    page = await new_page(**PHONE, service_workers="block")
    await log_in(page)
    await expect(page.get_by_role("heading", name="Conversa")).to_be_visible()
    asked = []
    page.on("request", lambda request: asked.append(request.url) if request.url.endswith("/api/me") else None)

    async def app_arrives(route) -> None:
        for _ in range(100):
            if asked:
                break
            await asyncio.sleep(0.05)
        asked.append("app")
        await route.continue_()

    await page.context.route("**/assets/app-*.js", app_arrives)
    await page.reload()
    await expect(page.get_by_role("heading", name="Conversa")).to_be_visible()
    assert asked == [f"{casa.site}/api/me", "app"]


async def accessible(page: Page, name: str, screen: dict, scheme: str) -> None:
    """The page with this heading, as it is now, breaks no rule in this mode and at any width."""
    await expect(page.get_by_role("heading", name=name)).to_be_visible()
    await page.evaluate(AXE.read_text(encoding="utf-8"))
    found = await page.evaluate("axe.run()")
    assert [(v["id"], [n["html"] for n in v["nodes"]]) for v in found["violations"]] == [], name
    assert await page.evaluate("getComputedStyle(document.body).backgroundColor") == GROUND[scheme]
    assert await page.evaluate("document.fonts.check('16px \"Public Sans\"')")
    # Touch targets, and nothing wider than the screen, even a narrow one.
    small = """[...document.querySelectorAll('a, button, input:not([hidden])')]
        .map(e => ['checkbox', 'radio'].includes(e.type) ? e.closest('label') : e)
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
    await go(page, "Sua conta")
    await expect(page.get_by_role("list", name="Aparelhos conectados").get_by_role("listitem")).to_have_count(1)
    await check("Sua conta")
    await page.get_by_role("button", name="Sair da conta").click()
    await check("Sair da conta?")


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
    await go(page, "Sua conta")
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


def top(page: Page) -> Locator:
    """The line of the month over the messages, which leads to the Painel."""
    return page.locator(".this-month a")


async def go(page: Page, place: str) -> None:
    """To a place, as a person does it: from the rail or, on a phone, from the tabs, whose last one opens the others."""
    ways = page.locator(".rail")
    if await page.evaluate("innerWidth") < 941:
        if place in ("Conversa", "Painel", "Lançamentos"):
            ways = page.locator(".tabs")
        else:
            await page.get_by_role("button", name="Mais", exact=True).click()
    await ways.get_by_role("link", name=re.compile(f"{place}$")).click()


async def enter(page: Page, *, connected: bool = True) -> None:
    await page.get_by_label("Login").fill("Ana")
    await page.get_by_label("Senha").fill(PASSWORD)
    await page.get_by_role("button", name="Entrar").click()
    await expect(field(page)).to_be_visible()
    if connected:
        await expect(page.get_by_text(re.compile("Conectando…|Sem conexão"))).to_have_count(0)


def field(page: Page) -> Locator:
    return page.get_by_role("textbox", name="Mensagem")


def bubbles(page: Page) -> Locator:
    return page.locator(".message .text")


async def stored(page: Page) -> None:
    """What the page wrote so far is in the device's storage: a few milliseconds, which a person
    never beats. The database takes a new request only after the ones made before it."""
    await page.evaluate("""() => new Promise((done, failed) => {
        const asked = indexedDB.open('nheww');
        asked.onerror = failed;
        asked.onsuccess = () => {
            const all = asked.result.transaction([...asked.result.objectStoreNames], 'readwrite');
            all.oncomplete = () => { asked.result.close(); done(); };
        };
    })""")


async def said(casa, person: int, *texts: str) -> None:
    for text in texts:
        await casa.store.receive(Inbound(person, text=text))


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
    await expect(page.get_by_text("Conte o que entrou e o que saiu")).to_be_visible()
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
    # Each has its name for who hears them. It is seen where the person changes, inside the bubble, and never in one's own.
    assert await page.locator(".message .who").all_inner_texts() == ["Ana", "Bruno", "Bruno"]
    assert await page.locator(".message .who:not(.hidden)").all_inner_texts() == ["Bruno"]
    mine, other = await page.locator(".bubble").nth(0).bounding_box(), await page.locator(".bubble").nth(1).bounding_box()
    assert mine["x"] + mine["width"] > 370 and other["x"] == 56  # beside the letter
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
    await expect(page.get_by_text("Sem conexão")).to_be_visible()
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
    await expect(page.get_by_text("Conte o que entrou e o que saiu")).to_be_visible()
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
    casa.db.run("DELETE FROM inbox")
    casa.db.run("DELETE FROM messages WHERE id > 1")
    await expect(bubbles(page)).to_have_text(["mensagem 1"])


async def test_a_restored_conversa_that_grew_past_the_device_is_opened_again_too(casa, new_page):
    page = await new_page()
    await enter(page)
    await said(casa, 1, *many(1, 3))
    await expect(bubbles(page)).to_have_count(3)
    await casa.stop()
    await casa.start()
    # While the phone slept, the others went on in the conversa of the copy.
    casa.db.run("DELETE FROM inbox")
    casa.db.run("DELETE FROM messages WHERE id > 1")
    await casa.store.set_job_key("restored", "2026-12-01T12:00:00-03:00")
    for text in ("outra 2", "outra 3", "outra 4"):
        await casa.store.add_message(kind="text", text=text)
    await expect(bubbles(page)).to_have_text(["mensagem 1", "outra 2", "outra 3", "outra 4"])


# --- sending --------------------------------------------------------------------------------------


async def test_a_message_whose_answer_was_lost_is_sent_again_and_appears_once(casa, new_page):
    page = await new_page()
    await page.route("**/api/conversa/live*", lambda route: route.abort())  # nothing else tells
    await enter(page, connected=False)
    await expect(page.get_by_text("Conte o que entrou e o que saiu")).to_be_visible()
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
    await stored(page)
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
    await expect(page.get_by_text("Sem conexão")).to_be_visible()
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
    await expect(page.get_by_role("alert")).to_have_text("Esta mensagem é grande demais. Divida em duas.")
    await expect(field(page)).to_have_value("a" * 10_003)

    await page.route("**/api/conversa", lambda route: route.fulfill(status=422, json={"error": "Não deu certo. Feche o nheww, abra de novo e tente outra vez."}))
    await field(page).fill("oi")
    await page.get_by_role("button", name="Enviar").click()
    await expect(page.get_by_role("alert")).to_have_text("Não deu certo. Feche o nheww, abra de novo e tente outra vez.")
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
    await expect(page.locator(".message time").last).to_have_text("12:00")
    casa.pass_time(hours=14)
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
    await expect(newest).to_have_accessible_name("Ver as 2 mensagens novas")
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
    await stored(page)
    await page.reload()
    await expect(bubbles(page).last).to_be_in_viewport()
    await expect(mark).to_have_count(0)


async def test_what_was_missed_while_away_is_marked_and_not_scrolled_past(casa, bruno, new_page):
    await said(casa, 1, *many(1, 40))
    page = await new_page()
    await enter(page)
    await expect(bubbles(page).last).to_be_in_viewport()
    await page.context.set_offline(True)
    await expect(page.get_by_text("Sem conexão")).to_be_visible()
    await said(casa, 2, *many(41, 80))
    await page.context.set_offline(False)
    await expect(bubbles(page)).to_have_count(80)
    await expect(page.locator(".unread")).to_be_in_viewport()
    await expect(page.get_by_text("mensagem 41", exact=True)).to_be_in_viewport()
    await expect(page.get_by_text("mensagem 80", exact=True)).not_to_be_in_viewport()


async def show(page: Page, state: str) -> None:
    await page.evaluate("""state => {
        Object.defineProperty(document, 'hidden', { value: state === 'hidden', configurable: true });
        Object.defineProperty(document, 'visibilityState', { value: state, configurable: true });
        document.dispatchEvent(new Event('visibilitychange'));
    }""", state)


async def test_pages_nobody_looks_at_do_not_fight_for_the_feeds_of_the_device(casa, bruno, new_page):
    """The fourth page takes the feed of the oldest. That one would take the next one's, and so on
    for ever, if it came back before someone looks at it."""
    oldest = await new_page()
    await enter(oldest)
    asked = []
    oldest.on("request", lambda request: "/live" in request.url and asked.append(request.url))
    await show(oldest, "hidden")
    others = [await oldest.context.new_page() for _ in range(3)]
    for page in others:
        await page.goto("/")
        await expect(field(page)).to_be_visible()
        await expect(page.get_by_text("Conectando")).to_have_count(0)
    await expect(oldest.get_by_text("Conectando").or_(oldest.get_by_text("Sem conexão"))).to_have_count(1)
    await said(casa, 2, "oi")
    for page in others:
        await expect(bubbles(page)).to_have_text(["oi"])
    await asyncio.sleep(1.5)  # it tries again after 1 s when someone is looking
    assert asked == []
    await show(oldest, "visible")
    await expect(bubbles(oldest)).to_have_text(["oi"])


async def test_what_arrives_while_the_app_is_not_on_the_screen_is_not_read(casa, bruno, new_page):
    await said(casa, 1, *many(1, 40))
    page = await new_page()
    await enter(page)
    await expect(bubbles(page).last).to_be_in_viewport()

    await show(page, "hidden")
    await said(casa, 2, *many(41, 80))
    await expect(bubbles(page)).to_have_count(80)
    await expect(page.get_by_text("mensagem 41", exact=True)).not_to_be_in_viewport()
    await show(page, "visible")
    await expect(page.locator(".unread")).to_be_in_viewport()
    await expect(page.get_by_text("mensagem 41", exact=True)).to_be_in_viewport()


async def test_going_to_the_account_and_back_loses_nothing(casa, bruno, new_page):
    page = await new_page()
    await enter(page)
    await field(page).fill("rascunho")
    await go(page, "Sua conta")
    await write(bruno, "oi", "1")
    await expect(page.get_by_role("list", name="Aparelhos conectados").get_by_role("listitem")).to_have_count(1)
    await go(page, "Conversa")
    await expect(bubbles(page)).to_have_text(["oi"])
    await expect(field(page)).to_have_value("rascunho")


# --- replying -------------------------------------------------------------------------------------


class Finger:
    """One finger on the screen, as the browser gets it from a real one: it decides by itself
    whether a touch scrolls."""

    def __init__(self, page: Page) -> None:
        self.page = page

    async def _send(self, kind: str, *points: tuple[float, float]) -> None:
        if not hasattr(self, "session"):
            self.session = await self.page.context.new_cdp_session(self.page)
        await self.session.send("Input.dispatchTouchEvent", {"type": kind, "touchPoints": [{"x": x, "y": y} for x, y in points]})

    async def down(self, on: Locator, *, x: float | None = None) -> None:
        box = await on.bounding_box()
        self.x, self.y = x if x is not None else box["x"] + 20, box["y"] + box["height"] / 2
        await self._send("touchStart", (self.x, self.y))

    async def move(self, dx: float, dy: float = 0) -> None:
        """In steps, as a finger moves."""
        for n in range(1, 9):
            await self._send("touchMove", (self.x + dx * n / 8, self.y + dy * n / 8))
        self.x, self.y = self.x + dx, self.y + dy

    async def up(self) -> None:
        await self._send("touchEnd")

    async def slide(self, on: Locator, dx: float, dy: float = 0, **where: float) -> None:
        await self.down(on, **where)
        await self.move(dx, dy)
        await self.up()


def bubble(page: Page, text: str) -> Locator:
    return page.locator(".bubble").filter(has=page.locator(".text").get_by_text(text, exact=True))


def replying(page: Page) -> Locator:
    return page.get_by_role("group", name="Respondendo a")


def quote(page: Page, text: str) -> Locator:
    """The one inside the message with this text."""
    return bubble(page, text).locator(".quote")


async def slid(message: Locator, far: int) -> None:
    """The browser hands a finger's moves over once per frame."""
    async with asyncio.timeout(5):
        while await moved(message) != far:
            await message.page.wait_for_timeout(10)


async def moved(message: Locator) -> float:
    return await message.evaluate("e => new DOMMatrix(getComputedStyle(e).transform).m41")


async def test_sliding_a_message_replies_to_it(casa, bruno, new_page):
    await said(casa, 2, "você busca na escola?")
    page = await new_page()
    await enter(page)
    finger, message = Finger(page), bubble(page, "você busca na escola?")
    await finger.down(message)
    await finger.move(40)
    await slid(message, 40)  # with the finger
    mark = page.locator(".message .reply")
    assert 0.5 < float(await mark.evaluate("e => getComputedStyle(e).opacity")) < 0.9
    await finger.move(80)
    await slid(message, 72)  # and no farther
    await finger.up()
    await expect(replying(page)).to_contain_text("Bruno você busca na escola?")
    await expect(field(page)).to_be_focused()
    await expect(message).to_have_css("transform", "none")

    await page.keyboard.type("busco")
    await page.get_by_role("button", name="Enviar").click()
    await expect(replying(page)).to_have_count(0)
    await expect(quote(page, "busco")).to_have_text("Em resposta a Bruno você busca na escola?")
    await expect(page.get_by_role("img", name="Esperando para enviar")).to_have_count(0)
    await expect(quote(page, "busco")).to_have_count(1)
    assert [i["reply_to"] for i in await casa.store.conversa()] == [None, 1]


async def test_a_slide_that_is_let_go_early_or_taken_back_does_nothing(casa, new_page):
    await said(casa, 1, "oi")
    page = await new_page()
    await enter(page)
    finger, message = Finger(page), bubble(page, "oi")
    await finger.slide(message, 50)
    await finger.down(message)
    await finger.move(70)
    await finger.move(-40)
    await finger.up()
    await expect(message).to_have_css("transform", "none")
    await expect(replying(page)).to_have_count(0)


async def test_scrolling_selecting_and_going_back_come_before_sliding(casa, bruno, new_page):
    await said(casa, 2, *many(1, 40))
    page = await new_page()
    await enter(page)
    await scroll(page, "600")
    finger, message = Finger(page), bubble(page, "mensagem 20")
    top = "e => e.scrollTop"
    before = await page.locator(".messages").evaluate(top)
    # Down, and sideways when it already scrolls.
    await finger.down(message)
    await finger.move(5, 60)
    await finger.move(100, 10)
    assert await moved(message) == 0
    await finger.up()
    async with asyncio.timeout(5):
        while await page.locator(".messages").evaluate(top) >= before - 20:
            await page.wait_for_timeout(20)
    # As much down as sideways; to the left; from the edge of the screen.
    for dx, dy, where in ((70, 60, {}), (-70, 0, {"x": 200}), (100, 0, {"x": 14})):
        await finger.down(message, **where)
        await finger.move(dx, dy)
        assert await moved(message) == 0
        await finger.up()
    # With text selected.
    await message.evaluate("e => getSelection().selectAllChildren(e.querySelector('.text'))")
    await finger.slide(message, 100)
    await expect(replying(page)).to_have_count(0)


async def test_with_less_motion_a_message_goes_back_at_once(casa, new_page):
    await said(casa, 1, "oi")
    page = await new_page(**PHONE, reduced_motion="reduce")
    await enter(page)
    finger, message = Finger(page), bubble(page, "oi")
    await finger.down(message)
    await finger.move(40)
    await slid(message, 40)
    await finger.up()
    assert await message.evaluate("e => [getComputedStyle(e).transitionDuration, e.getAnimations().length]") == ["0s", 0]
    assert await moved(message) == 0


async def test_replying_with_the_mouse_and_with_the_keyboard(casa, bruno, new_page):
    await said(casa, 2, "um", "dois", "três")
    page = await new_page(**COMPUTER)
    await enter(page)
    button = page.get_by_role("button", name="Responder a Bruno: dois")
    await expect(button).to_have_css("opacity", "0")
    await bubble(page, "dois").hover()
    await expect(button).to_have_css("opacity", "1")
    await button.click()
    await expect(replying(page)).to_contain_text("Bruno dois")
    await expect(field(page)).to_be_focused()
    await page.get_by_role("button", name="Não responder a esta mensagem").click()
    await expect(replying(page)).to_have_count(0)
    await expect(field(page)).to_be_focused()

    # One stop of the Tab key before the text field, and the arrows from there.
    await page.keyboard.press("Shift+Tab")
    last = page.get_by_role("button", name="Responder a Bruno: três")
    await expect(last).to_be_focused()
    await expect(last).to_have_css("opacity", "1")
    await page.keyboard.press("ArrowUp")
    await page.keyboard.press("ArrowUp")
    await page.keyboard.press("Enter")
    await expect(replying(page)).to_contain_text("Bruno um")
    await page.keyboard.press("Escape")
    await expect(replying(page)).to_have_count(0)
    await expect(field(page)).to_be_focused()


async def test_a_quote_is_short_and_never_cuts_an_emoji(casa, bruno, new_page):
    family = "👩🏽‍👩🏽‍👧🏽"
    await said(casa, 2, "linha\n\n" + family * 300)
    page = await new_page()
    await enter(page)
    await page.get_by_role("button", name="Responder a Bruno").focus()
    await page.keyboard.press("Enter")
    await field(page).fill("que família")
    await page.get_by_role("button", name="Enviar").click()
    shown = quote(page, "que família")
    assert await shown.locator(".said").inner_text() == "linha " + family * 194 + "…"
    lines = "e => Math.round(e.offsetHeight / parseFloat(getComputedStyle(e).lineHeight))"
    assert await shown.locator(".said").evaluate(lines) == 2


async def test_a_quote_shows_the_original_as_it_is_now(casa, bruno, new_page):
    await said(casa, 2, "antes", *many(1, 60))
    await casa.store.receive(Inbound(2, text="resposta", reply_to=1))
    page = await new_page()
    await enter(page)
    await expect(bubble(page, "antes")).to_have_count(0)  # on a page that is not loaded
    await expect(quote(page, "resposta")).to_contain_text("Bruno antes")
    # No ticket changes a text yet: as the store does it for a lançamento.
    with casa.db.transaction():
        casa.db.run("UPDATE messages SET text = 'depois' WHERE id = 1")
        casa.store._changed(1)
    await expect(quote(page, "resposta")).to_contain_text("Bruno depois")


async def test_a_reply_that_was_not_sent_keeps_its_quote_through_a_reload(casa, bruno, new_page):
    await said(casa, 2, "bem antes", *many(1, 200))
    page = await new_page()
    await enter(page)
    await casa.store.receive(Inbound(2, text="veja", reply_to=1))
    await quote(page, "veja").click()
    await page.get_by_role("button", name="Responder a Bruno: bem antes").focus()
    await page.keyboard.press("Enter")
    await page.route("**/api/conversa", lambda route: route.abort() if route.request.method == "POST" else route.continue_())
    await field(page).fill("guardada")
    await page.get_by_role("button", name="Enviar").click()
    await expect(quote(page, "guardada")).to_contain_text("Bruno bem antes")
    # And the one still being written.
    await page.get_by_role("button", name="Responder a Bruno: veja").focus()
    await page.keyboard.press("Enter")
    await field(page).fill("rascunho")
    await stored(page)
    await page.reload()
    await expect(quote(page, "guardada")).to_contain_text("Bruno bem antes")
    await expect(replying(page)).to_contain_text("Bruno veja")
    await expect(field(page)).to_have_value("rascunho")
    await page.unroute("**/api/conversa")
    await expect(page.get_by_role("img", name="Esperando para enviar")).to_have_count(0, timeout=15_000)
    assert (await casa.store.conversa())[-1]["reply_to"] == 1


async def test_a_reply_that_is_not_accepted_comes_back_with_its_quote(casa, bruno, new_page):
    await said(casa, 2, "oi")
    page = await new_page()
    await enter(page)
    await page.route("**/api/conversa", lambda route: route.fulfill(status=422, json={"error": "Não deu certo. Feche o nheww, abra de novo e tente outra vez."}))
    await Finger(page).slide(bubble(page, "oi"), 80)
    await field(page).fill("oi?")
    await page.get_by_role("button", name="Enviar").click()
    await expect(page.get_by_role("alert")).to_have_text("Não deu certo. Feche o nheww, abra de novo e tente outra vez.")
    await expect(field(page)).to_have_value("oi?")
    await expect(replying(page)).to_contain_text("Bruno oi")


async def test_a_quote_goes_to_the_original_and_marks_it(casa, bruno, new_page):
    await said(casa, 2, *many(1, 40))
    await casa.store.receive(Inbound(2, text="resposta", reply_to=5))
    page = await new_page()
    await enter(page)
    await quote(page, "resposta").click()
    original = bubble(page, "mensagem 5")
    await expect(page.locator(".message.found .text")).to_have_text("mensagem 5")
    await expect(original).to_be_in_viewport()
    await expect(page.locator(".message.found")).to_have_count(0)
    await expect(original).to_be_in_viewport()


async def test_an_original_thousands_of_messages_back(casa, bruno, new_page):
    with casa.db.transaction():
        for text in many(1, 3000):
            casa.store._write(Inbound(2, text=text))
    await casa.store.receive(Inbound(2, text="resposta", reply_to=500))
    page = await new_page()
    asked = []
    page.on("request", lambda request: "/api/conversa/" in request.url and not request.url.endswith("/reached") and "live" not in request.url and asked.append(request.url))
    await enter(page)
    await expect(quote(page, "resposta")).to_be_in_viewport()
    asked.clear()
    await quote(page, "resposta").click()
    original, newest = bubble(page, "mensagem 500"), page.locator("button.newest")
    await expect(original).to_be_in_viewport()
    assert len(asked) == 1, asked  # nothing of what lies in between
    await expect(newest).to_have_accessible_name("Ir para a mensagem mais recente")

    # What arrives is counted, and does not appear among the old ones.
    before = await on_screen(original)
    await write(bruno, "nova", "1")
    await expect(newest).to_have_accessible_name("Ver 1 mensagem nova")
    await expect(bubble(page, "nova")).to_have_count(0)
    assert abs(await on_screen(original) - before) < 1.5

    # Scrolling down goes on from there, without a hole.
    async with asyncio.timeout(5):
        while not await bubble(page, "mensagem 620").count():
            await scroll(page, "e.scrollHeight")
            await page.wait_for_timeout(20)
    shown = await bubbles(page).all_inner_texts()
    first = int(shown[0].split()[1])
    assert shown == many(first, first + len(shown) - 1)
    await expect(newest).to_have_text("1")

    await newest.click()
    await expect(bubble(page, "nova")).to_be_in_viewport()
    await expect(newest).to_have_count(0)
    shown = await bubbles(page).all_inner_texts()
    assert shown[-2:] == ["resposta", "nova"] and shown[-3] == "mensagem 3000"
    # Writing from among the old ones goes to the end as well.
    await quote(page, "resposta").click()
    await expect(original).to_be_in_viewport()
    await field(page).fill("minha")
    await page.get_by_role("button", name="Enviar").click()
    await expect(bubble(page, "minha")).to_be_in_viewport()


async def test_the_old_messages_and_the_newest_become_one_again(casa, bruno, new_page):
    await said(casa, 2, *many(1, 260))
    await casa.store.receive(Inbound(2, text="resposta", reply_to=60))
    page = await new_page()
    await enter(page)
    await quote(page, "resposta").click()
    await expect(bubble(page, "mensagem 60")).to_be_in_viewport()
    async with asyncio.timeout(10):
        while await page.locator("button.newest").count():
            await scroll(page, "e.scrollHeight")
            await page.wait_for_timeout(20)
    await expect(bubble(page, "resposta")).to_be_in_viewport()
    shown = await bubbles(page).all_inner_texts()
    assert shown == [*many(int(shown[0].split()[1]), 260), "resposta"]
    await write(bruno, "nova", "1")  # followed, as always at the end
    await expect(bubble(page, "nova")).to_be_in_viewport()


async def test_an_original_that_cannot_be_loaded_says_why(casa, bruno, new_page):
    await said(casa, 2, *many(1, 200))
    await casa.store.receive(Inbound(2, text="resposta", reply_to=5))
    page = await new_page()
    await enter(page)
    await page.route("**/api/conversa/around*", lambda route: route.abort())
    await quote(page, "resposta").click()
    await expect(page.get_by_role("alert")).to_contain_text("Não deu para falar com o nheww.")
    await expect(bubble(page, "resposta")).to_be_in_viewport()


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
    top = await page.locator(".casa").evaluate("e => e.getBoundingClientRect().top")
    assert top == 60
    # A text of many lines makes the bar higher, and the last message moves with it.
    await field(page).fill("\n".join("linha" for _ in range(12)))
    await _above_the_keyboard(page, 540)
    await page.evaluate("""() => {
        delete visualViewport.height; delete visualViewport.offsetTop;
        visualViewport.dispatchEvent(new Event('resize'));
    }""")
    await expect(page.locator(".casa")).to_have_css("height", "844px")


# --- lançamentos, and nheww at work ---------------------------------------------------------------


async def recorded(casa, person: int = 1, done: str = "registrado", **fields) -> int:
    """A lançamento that nheww shows in the conversa. -> its number."""
    of = {"kind": "expense", "amount": 45, "counterparty": "Sabor Mineiro", "category": "Restaurantes", "method": "pix", "installments": None, "occurred_at": casa.now} | fields
    category, _, _ = await casa.store.resolve_category(of.pop("category"), None)
    entry = await casa.store.insert_transaction(
        **of, currency="BRL", description="Almoço", user_id=person,
        category_ids=[category], notes=None, created_by=person,
    )
    await StoredConversa(casa.store).show_entry(entry["id"], done, person=person)
    return entry["id"]


def line(page: Page, name: str) -> Locator:
    return page.locator(".entry").filter(has_text=name)


async def test_a_lancamento_is_announced_once_also_when_nheww_was_called(casa, llm, bruno, new_page):
    page = await new_page(**PHONE)
    await enter(page)
    log = page.get_by_role("log")
    await log.evaluate("e => { window.spoken = []; new MutationObserver(() => window.spoken.push(e.textContent)).observe(e, { childList: true, characterData: true, subtree: true }); }")
    lunch = ("record_transaction", {"kind": "expense", "amount": 45, "counterparty": "Sabor Mineiro", "category": "Restaurantes", "method": "pix", "description": "Almoço"})
    for n, words in enumerate(["-", "✅ Registrei o almoço, Bruno.", "✅ Registrei o almoço. Criei a categoria Lanches."], 1):
        llm.queue(use((lunch[0], lunch[1] | {"amount": 44 + n})), say(words))
        await casa.store.receive(Inbound(2, text=f"@nheww paguei {44 + n} no Sabor Mineiro, pix"))
        await casa.engine.drain()
        await expect(page.locator(".entry")).to_have_count(n)
    # What nheww wrote is on the screen; only what the line does not say is heard with it.
    await expect(page.get_by_text("✅ Registrei o lançamento.")).to_be_visible()
    spoken = "\n".join(await page.evaluate("window.spoken"))
    assert spoken.count("Lançamento registrado: Sabor Mineiro") == 3
    assert re.findall(r"nheww: .*", spoken) == ["nheww: ✅ Registrei o almoço. Criei a categoria Lanches."]


async def test_a_lancamento_is_one_line_that_opens(casa, bruno, new_page):
    page = await new_page(**PHONE)
    await enter(page)
    await said(casa, 1, "paguei 45 no almoço no Sabor Mineiro, pix")
    number = await recorded(casa)
    button = line(page, "Sabor Mineiro").get_by_role("button", name="Registrado Sabor Mineiro Restaurantes · Pix · Ana R$ 45,00")
    await expect(button).to_have_attribute("aria-expanded", "false")
    await expect(page.locator("dl")).to_have_count(0)
    await expect(page.get_by_role("log")).to_have_text("Lançamento registrado: Sabor Mineiro, R$ 45,00, Restaurantes")
    await button.click()
    await expect(page.locator("dl div")).to_have_text([
        "Data1º de dezembro de 2026", "Hora12:00", "CategoriaRestaurantes", "PagamentoPix", "Quem pagouAna", f"Lançamento#{number}", "DescriçãoAlmoço",
        "Registrado por Ana01/12/2026, 12:00",
    ])
    # Said once: there is a history when something came after that.
    await expect(page.get_by_role("list", name="Histórico")).to_have_count(0)
    # It follows the entry, and stays open.
    await casa.store.update_transaction(number, {"amount": 54, "method": "credit_card", "installments": 3})
    await expect(line(page, "Sabor Mineiro").locator(".amount")).to_contain_text("54,00")
    await expect(page.locator("dl")).to_contain_text("Crédito em 3x de R$ 18,00")
    await excluded(casa.store, number, whole=True)
    await expect(page.get_by_role("img", name="Excluído")).to_be_visible()
    await line(page, "Sabor Mineiro").get_by_role("button", expanded=True).click()
    await expect(page.locator("dl")).to_have_count(0)


async def test_a_lancamento_is_replied_to_by_sliding_it_and_quoted(casa, new_page):
    page = await new_page(**PHONE)
    await enter(page)
    await recorded(casa)
    paper = line(page, "Sabor Mineiro").locator(".line")
    await expect(paper).to_be_visible()
    await Finger(page).slide(paper, 70, x=100)
    await expect(replying(page)).to_contain_text("Sabor Mineiro")
    await expect(replying(page)).to_contain_text("R$ 45,00, Restaurantes")
    await expect(page.locator("dl")).to_have_count(0)  # letting go did not open it
    await field(page).fill("que caro")
    await page.get_by_role("button", name="Enviar").click()
    await expect(quote(page, "que caro")).to_contain_text("R$ 45,00, Restaurantes")


async def test_nheww_at_work_is_seen_at_the_top_and_ends_with_it(casa, new_page):
    page = await new_page(**PHONE)
    await enter(page)
    status = page.locator("header").get_by_role("status")
    await expect(status).to_have_text("Ana")
    casa.store.news.working(1, True)
    await expect(status).to_have_text("nheww está digitando…")
    casa.store.news.working(1, False)
    await expect(status).to_have_text("Ana")
    # When the program stops, nothing of it is left.
    casa.store.news.working(1, True)
    await expect(status).to_have_text("nheww está digitando…")
    await casa.stop()
    await expect(status).to_have_text(re.compile("Conectando…|Sem conexão"))
    await casa.start()
    await expect(status).to_have_text("Ana", timeout=10_000)


@pytest.mark.parametrize("scheme", ["light", "dark"])
@pytest.mark.parametrize("screen", [PHONE, COMPUTER], ids=["phone", "computer"])
async def test_lancamentos_are_accessible(casa, bruno, new_page, screen, scheme):
    await said(casa, 1, "paguei 45 no almoço no Sabor Mineiro, pix")
    await recorded(casa)
    await StoredConversa(casa.store).say("✅ Registrei o almoço, Ana.")
    await said(casa, 2, "caiu o salário", "🍕")
    await recorded(casa, 2, kind="income", amount=5200, counterparty="Horizonte Azul", category="Salário", method="ted")
    await recorded(casa, 2, kind="transfer", amount="1890.35", counterparty="Fatura do cartão Lua Azul com um nome comprido", category="Cartão", method="direct_debit")
    gone = await recorded(casa, counterparty="Café Aurora", amount=8, category="Lanches", done="atualizado")
    await excluded(casa.store, gone)
    page = await new_page(**screen, color_scheme=scheme)
    await enter(page)
    await line(page, "Sabor Mineiro").get_by_role("button", expanded=False).click()
    casa.store.news.working(1, True)
    await expect(page.get_by_text("nheww está digitando…")).to_be_visible()
    await page.evaluate(AXE.read_text(encoding="utf-8"))
    found = await page.evaluate("axe.run()")
    assert [(v["id"], [n["html"] for n in v["nodes"]]) for v in found["violations"]] == []
    await page.set_viewport_size({"width": 320, "height": 568})
    assert await page.evaluate("Math.max(document.documentElement.scrollWidth, document.querySelector('.messages').scrollWidth)") == 320


# --- correcting, excluding and bringing back ------------------------------------------------------


async def open_line(page: Page, name: str = "Sabor Mineiro") -> Locator:
    """Open the line of a lançamento. -> its item, for what is in it."""
    item = line(page, name)
    await item.get_by_role("button", expanded=False).click()
    await expect(item.get_by_text(re.compile("^Registrado (por|em)"))).to_be_visible()
    return item


async def pick(form: Locator, name: str, option: str) -> None:
    """Choose with the button of the option, or in the list behind the last button when it is not one of the few."""
    group = form.get_by_role("group", name=name, exact=True)
    await expect(group).to_be_visible()
    button = group.get_by_role("button", name=option, exact=True)
    if await button.count():
        return await button.click()
    if not await group.get_by_role("combobox").count():
        await group.get_by_role("button", name=re.compile("^Outr[ao]$")).click()
    await group.get_by_role("combobox").select_option(option)


async def file_under(form: Locator, *names: str, new: str = "") -> None:
    """Have these categorias, in this order, and no other: each is a button, and most are behind one more."""
    group = form.get_by_role("group", name="Categorias", exact=True)
    await expect(group).to_be_visible()
    chosen = group.get_by_role("button", pressed=True)
    while await chosen.count():
        await chosen.first.click()
    others = group.get_by_role("button", name="Outras categorias")
    if await others.count():
        await others.click()
    for name in names:
        await group.get_by_role("button", name=name, exact=True).click()
    if new:
        await group.get_by_role("button", name="Nova categoria…").click()
        await expect(group.get_by_label("Nome da nova categoria")).to_be_focused()
        await group.get_by_label("Nome da nova categoria").fill(new)


def picked(form: Locator, name: str) -> Locator:
    return form.get_by_role("group", name=name, exact=True).get_by_role("button", pressed=True)


async def edit(page: Page, name: str = "Sabor Mineiro") -> Locator:
    """Open the form to correct it. -> the dialog."""
    await (await open_line(page, name)).get_by_role("button", name="Editar").click()
    form = page.get_by_role("dialog", name="Editar lançamento")
    await expect(form.get_by_label("Valor em reais")).to_be_visible()
    return form


async def change(casa, number: int, by: int = 2, **changes) -> None:
    """What somebody else saves meanwhile."""
    await casa.store.update_transaction(number, changes, by=by)


async def test_a_lancamento_is_corrected_from_its_line(casa, bruno, new_page):
    await said(casa, 1, "foi caro")
    number = await recorded(casa)
    await recorded(casa, counterparty="Café Aurora", category="Lanches")
    page = await new_page(**PHONE)
    await page.clock.install(time=casa.now)  # "ontem" is the day before that one
    await enter(page)
    form = await edit(page)
    await expect(form.get_by_role("heading")).to_be_focused()  # the keyboard of the phone stays closed
    await expect(form.get_by_label("Parcelas")).to_have_count(0)
    # What cannot be is said at its field, and nothing typed is lost.
    await form.get_by_label("Valor em reais").fill("54 e 30")
    await form.get_by_label("Descrição").fill("Jantar")
    await form.get_by_role("button", name="Salvar").click()
    await expect(form.get_by_role("alert")).to_have_text("Escreva o valor assim: 1.234,56.")
    await expect(form.get_by_label("Valor em reais")).to_be_focused()
    await form.get_by_label("Valor em reais").fill("1054,30")
    await form.get_by_label("Data").fill("2026-11-30")
    await file_under(form, new="Comer fora")
    await pick(form, "Pagamento", "Crédito")
    await form.get_by_label("Parcelas").select_option("3x")
    await pick(form, "Quem pagou", "Bruno")
    await form.get_by_role("button", name="Salvar").click()
    await expect(form).to_have_count(0)
    await expect(line(page, "Sabor Mineiro").locator(".meta")).to_have_text("ontem · Comer fora · Crédito em 3x de R$ 351,43 · Bruno · atualizado")
    await expect(line(page, "Sabor Mineiro").locator(".amount")).to_contain_text("1.054,30")
    await expect(line(page, "Sabor Mineiro").get_by_role("button", name="Editar")).to_be_focused()
    history = page.get_by_role("list", name="Histórico").get_by_role("listitem")
    await expect(history).to_have_count(1)
    await expect(history.last).to_contain_text("Atualizado por Ana")
    await expect(history.last).to_contain_text("Valor: de R$ 45,00 para R$ 1.054,30")
    # Paid another way and at once.
    await page.get_by_role("button", name="Editar a compra").click()
    form = page.get_by_role("dialog", name="Editar a compra")
    await pick(form, "Pagamento", "Pix")
    await form.get_by_label("Parcelas").select_option("À vista")
    await form.get_by_role("button", name="Salvar").click()
    await expect(line(page, "Sabor Mineiro").locator(".meta")).to_have_text("ontem · Comer fora · Pix · Bruno · atualizado")
    assert (await casa.store.get_transaction(number))["installments"] is None


async def test_what_somebody_changes_while_the_form_is_open_is_seen_and_decided(casa, bruno, new_page):
    number = await recorded(casa)
    page = await new_page(**PHONE)
    await enter(page)
    form = await edit(page)
    amount, description = form.get_by_label("Valor em reais", exact=True), form.get_by_label("Descrição", exact=True)
    await amount.fill("50")
    await description.fill("Almoço de sexta")
    await change(casa, number, amount=54, method="cash", description="Almoço com a Ana")
    # What was typed stays, the rest follows, and each dispute shows the other side.
    await expect(form.get_by_text("Bruno mudou este lançamento enquanto você editava")).to_be_visible()
    await expect(picked(form, "Pagamento")).to_have_text("Dinheiro")
    await expect(amount).to_have_value("50")
    await expect(form.get_by_text("Mudou para R$ 54,00")).to_be_visible()
    await form.get_by_role("button", name="Salvar").click()
    await expect(form.get_by_role("alert").filter(has_text="Escolha primeiro")).to_be_visible()
    assert (await casa.store.get_transaction(number))["amount"] == "54.00"
    await form.get_by_role("button", name="Usar Almoço com a Ana: Descrição").click()
    await expect(description).to_have_value("Almoço com a Ana")
    await form.get_by_role("button", name="Manter o meu: Valor em reais").click()
    await form.get_by_role("button", name="Salvar").click()
    await expect(form).to_have_count(0)
    entry = await casa.store.get_transaction(number)
    assert (entry["amount"], entry["method"], entry["description"]) == ("50.00", "cash", "Almoço com a Ana")


async def answered_late(page: Page, address: str, news: str) -> list[str]:
    """What is saved at `address` is answered only after the live feed told of it and the page asked for the
    `news`. -> what was announced as an alert, which goes on being filled."""
    alerts: list[str] = []
    there = asyncio.Event()

    async def late(route) -> None:
        if route.request.method != "PATCH":
            await route.fallback()
            return
        page.on("requestfinished", lambda request: there.set() if news in request.url and request.method == "GET" else None)
        answer = await route.fetch()
        await asyncio.wait_for(there.wait(), 5)
        await page.evaluate("new Promise(done => requestAnimationFrame(() => requestAnimationFrame(done)))")
        alerts.extend(await page.get_by_role("alert").all_inner_texts())
        await route.fulfill(response=answer)

    await page.route(address, late)
    return alerts


async def test_nobody_is_told_that_they_changed_it_themselves(casa, bruno, new_page):
    """The live feed may bring a correction before its own answer."""
    number = await recorded(casa)
    page = await new_page(**PHONE)
    await enter(page)
    form = await edit(page)
    alerts = await answered_late(page, f"**/api/entries/{number}", f"/api/entries/{number}")
    await form.get_by_label("Descrição", exact=True).fill("Almoço de sexta")
    await form.get_by_role("button", name="Salvar").click()
    await expect(form).to_have_count(0)
    assert alerts == [] and (await casa.store.get_transaction(number))["description"] == "Almoço de sexta"


async def test_what_the_feed_did_not_bring_is_learned_when_saving(casa, bruno, new_page):
    number = await recorded(casa)
    page = await new_page(**PHONE)
    await page.route("**/api/conversa/live*", lambda route: route.abort())
    await enter(page, connected=False)
    form = await edit(page)
    await form.get_by_label("Valor em reais", exact=True).fill("50")
    await change(casa, number, amount=54)
    await form.get_by_role("button", name="Salvar").click()
    await expect(form.get_by_text("Mudou para R$ 54,00")).to_be_visible()
    await expect(form.get_by_label("Valor em reais", exact=True)).to_have_value("50")
    assert (await casa.store.get_transaction(number))["amount"] == "54.00"
    # An answer that got lost: what was typed is what it is already, and there is nothing to decide.
    await change(casa, number, by=1, amount=50)
    await form.get_by_role("button", name="Manter o meu: Valor em reais").click()
    await form.get_by_role("button", name="Salvar").click()
    await expect(form).to_have_count(0)


async def test_what_somebody_excludes_while_the_form_is_open_can_be_brought_back_and_saved(casa, bruno, new_page):
    number = await recorded(casa)
    page = await new_page(**PHONE)
    await enter(page)
    form = await edit(page)
    await form.get_by_label("Valor em reais").fill("50")
    await excluded(casa.store, number, BRUNO)
    await expect(form.get_by_text("Bruno excluiu este lançamento enquanto você editava")).to_be_visible()
    await expect(form.get_by_role("button", name="Salvar")).to_have_attribute("aria-disabled", "true")
    await form.get_by_role("button", name="Restaurar").click()
    await form.get_by_role("button", name="Salvar", disabled=False).click()
    await expect(form).to_have_count(0)
    entry = await casa.store.get_transaction(number)
    assert (entry["amount"], entry["status"]) == ("50.00", "confirmed")


async def test_excluding_takes_a_tap_and_a_confirmation_and_can_be_undone(casa, new_page):
    number = await recorded(casa)
    page = await new_page(**PHONE)
    await enter(page)
    item = await open_line(page)
    await item.get_by_role("button", name="Excluir").click()
    asking = item.get_by_role("alertdialog", name="Excluir este lançamento?")
    await expect(asking.get_by_role("button", name="Cancelar")).to_be_focused()
    await page.keyboard.press("Escape")
    await expect(asking).to_have_count(0)
    await expect(item.get_by_role("button", name="Excluir")).to_be_focused()
    assert (await casa.store.get_transaction(number))["status"] == "confirmed"
    await item.get_by_role("button", name="Excluir").click()
    await asking.get_by_role("button", name="Excluir").click()
    await expect(item.get_by_text("Excluído. Dá para restaurar até 31 de dezembro de 2026.")).to_be_visible()
    await expect(item.get_by_role("img", name="Excluído")).to_be_visible()
    undo = item.get_by_role("button", name="Restaurar")
    await expect(undo).to_be_focused()
    await undo.click()
    await expect(item.get_by_role("img", name="Registrado")).to_be_visible()
    await expect(item.get_by_role("listitem")).to_have_count(2)
    assert (await casa.store.get_transaction(number))["status"] == "confirmed"


async def test_the_button_nheww_puts_there_asks_the_person(casa, bruno, new_page):
    number = await recorded(casa)
    await StoredConversa(casa.store).show_entry(number, "a excluir", person=1)
    page = await new_page(**PHONE)
    await enter(page)
    offered = line(page, "Sabor Mineiro").last
    # Somebody corrected it: what is confirmed is how it is on the screen.
    await offered.get_by_role("button", name="Excluir").click()
    await expect(offered.get_by_role("alertdialog")).to_be_visible()
    assert (await casa.store.get_transaction(number))["status"] == "confirmed"
    await offered.get_by_role("alertdialog").get_by_role("button", name="Excluir").click()
    await expect(page.get_by_role("img", name="Excluído")).to_have_count(2)
    # Once it was answered, it is a line like the others: undoing is inside it.
    await expect(offered.get_by_role("button", name="Excluir")).to_have_count(0)
    await said(casa, 2, "certo")  # the newest thing would have its buttons open
    await casa.store.restore_transaction(number, by=2)
    await expect(page.get_by_role("img", name="Registrado")).to_have_count(2)
    await expect(offered.get_by_role("button", name="Excluir")).to_have_count(0)


async def test_without_a_connection_it_says_so_and_keeps_what_was_typed(casa, new_page):
    number = await recorded(casa)
    page = await new_page(**PHONE)
    await enter(page)
    form = await edit(page)
    await form.get_by_label("Valor em reais").fill("50")
    await page.context.set_offline(True)
    await form.get_by_role("button", name="Salvar").click()
    await expect(form.get_by_role("alert")).to_contain_text("Sem conexão com o nheww.")
    await expect(form.get_by_label("Valor em reais")).to_have_value("50")
    await page.context.set_offline(False)
    await form.get_by_role("button", name="Salvar").click()
    await expect(form).to_have_count(0)
    assert (await casa.store.get_transaction(number))["amount"] == "50.00"
    await page.context.set_offline(True)
    item = line(page, "Sabor Mineiro")
    await item.get_by_role("button", name="Excluir").click()
    await item.get_by_role("alertdialog").get_by_role("button", name="Excluir").click()
    await expect(item.get_by_role("alert")).to_contain_text("Sem conexão com o nheww.")
    await page.context.set_offline(False)
    # It does not go by itself later.
    await expect(page.locator("header").get_by_role("status")).to_have_text("Ana", timeout=10_000)
    assert (await casa.store.get_transaction(number))["status"] == "confirmed"


SHOTS = os.environ.get("NHEWW_SHOTS")  # a folder, to look at what these tests see


@pytest.mark.parametrize("scheme", ["light", "dark"])
@pytest.mark.parametrize("screen", [PHONE, COMPUTER], ids=["phone", "computer"])
async def test_correcting_and_excluding_are_accessible(casa, bruno, new_page, screen, scheme):
    await said(casa, 1, "paguei 45 no almoço no Sabor Mineiro, pix")
    number = await recorded(casa)
    offered = await recorded(casa, counterparty="Café Aurora", category="Lanches", amount=8)
    await StoredConversa(casa.store).say("Confirme no lançamento abaixo, Ana.")
    await StoredConversa(casa.store).show_entry(offered, "a excluir", person=1)
    page = await new_page(**screen, color_scheme=scheme)
    await enter(page)

    async def check(name: str) -> None:
        if SHOTS:
            await page.screenshot(path=f"{SHOTS}/{name}-{'phone' if screen is PHONE else 'computer'}-{scheme}.png")
        await page.evaluate(AXE.read_text(encoding="utf-8"))
        found = await page.evaluate("axe.run()")
        assert [(v["id"], [n["html"] for n in v["nodes"]]) for v in found["violations"]] == []
        small = "[...document.querySelectorAll('button, input:not([hidden]), select')].filter(e => e.offsetHeight < 44 || e.offsetWidth < 44).map(e => e.outerHTML)"
        assert await page.evaluate(small) == []
        await page.set_viewport_size({"width": 320, "height": 568})
        wide = "Math.max(...['.messages', '.edit'].map(s => document.querySelector(s)).filter(Boolean).map(e => e.scrollWidth - e.clientWidth), document.documentElement.scrollWidth - 320)"
        assert await page.evaluate(wide) == 0
        if SHOTS and screen is PHONE:
            await page.screenshot(path=f"{SHOTS}/{name}-narrow-{scheme}.png")
        await page.set_viewport_size(screen["viewport"])

    await change(casa, number, method="credit_card")
    item = await open_line(page)
    await expect(item.get_by_role("listitem")).to_have_count(1)
    await check("details")
    await item.get_by_role("button", name="Excluir").click()
    await check("asking")
    await item.get_by_role("button", name="Cancelar").click()
    await item.get_by_role("button", name="Editar").click()
    form = page.get_by_role("dialog")
    await form.get_by_label("Valor em reais", exact=True).fill("quase 50")
    await form.get_by_role("button", name="Outras categorias").click()
    await form.get_by_role("button", name="Nova categoria…").click()
    await check("form")
    await form.get_by_role("button", name="Salvar").click()
    await expect(form.get_by_role("alert")).to_be_visible()
    await change(casa, number, amount=54)
    await expect(form.get_by_text("Mudou para R$ 54,00")).to_be_visible()
    await check("disputed")
    await page.keyboard.press("Escape")
    await expect(form).to_have_count(0)
    await excluded(casa.store, number, BRUNO)
    await expect(item.get_by_role("button", name="Restaurar")).to_be_visible()
    await check("excluded")


# --- pending entries ------------------------------------------------------------------------------

PIX = {"kind": "expense", "amount": 150, "counterparty": "Ronalda", "method": "pix"}
ASK_WHAT = ("ask_question", {"question": "Foi referente a quê?", "options": ["Diarista", "Jardim"], "entry": PIX})
CLEANING = use(("record_transaction", PIX | {"description": "Faxina", "category": "Diarista"}))


@pytest.fixture
async def llm(casa) -> FakeLLM:
    """nheww with a model, which does as it is told here, and a casa with two categorias of its own."""
    casa.llm = FakeLLM()
    await casa.restart()
    for name in ("Diarista", "Jardim"):
        casa.store.add_category(name)
    return casa.llm


async def told(casa, llm, words: str = "pix de 150 pra Ronalda", *asks: tuple[str, dict]) -> None:
    llm.queue(use(*(asks or [ASK_WHAT])))
    await casa.store.receive(Inbound(2, text=words))
    await casa.engine.drain()


async def test_a_pending_lancamento_is_answered_with_a_tap_and_its_card_fills(casa, llm, bruno, new_page):
    page = await new_page(**PHONE)
    await enter(page)
    await told(casa, llm)
    waits = line(page, "Ronalda")
    await expect(waits.get_by_role("img", name="Falta uma informação")).to_be_visible()
    await expect(waits).to_contain_text("Ainda não registrado")
    await expect(waits).to_contain_text("Foi referente a quê?")
    await expect(waits.get_by_role("group", name="Respostas").get_by_role("button")).to_have_text(["Diarista", "Jardim", "Outra resposta"])
    await expect(page.get_by_role("log")).to_have_text("Ronalda, R$ 150,00, ainda não registrado. Foi referente a quê?")
    paper = "getComputedStyle(document.querySelector('.entry .line')).backgroundColor"
    assert await page.evaluate(paper) == "rgba(0, 0, 0, 0)"  # it has no fill yet
    place = await waits.get_attribute("data-place")

    # While nheww is at work on the answer, the line says who gave it.
    release = asyncio.Event()
    turns = [CLEANING, say("-")]

    async def slow(_messages):
        await release.wait()
        return turns.pop(0)

    llm.respond = slow
    await page.evaluate("addEventListener('animationstart', (event) => (window.filled = [...(window.filled ?? []), event.animationName]))")
    await waits.get_by_role("button", name="Diarista").click()
    await expect(waits).to_contain_text("Você respondeu: Diarista")
    await expect(waits.get_by_role("group", name="Respostas")).to_have_count(0)
    release.set()
    done = line(page, "Ronalda")
    await expect(done.get_by_role("button", name="Registrado Ronalda Diarista · Pix · Bruno R$ 150,00")).to_be_visible()
    assert await done.get_attribute("data-place") == place and await page.locator("[data-place]").count() == 2
    await expect(page.get_by_role("log")).to_have_text("Lançamento registrado: Ronalda, R$ 150,00, Diarista")
    await expect(page.locator(".filled")).to_have_count(0)
    assert await page.evaluate("window.filled.filter((name) => name === 'fill').length") == 1
    assert await page.evaluate(paper) == "rgb(255, 255, 255)"
    # It fills once: not when the conversa is opened again.
    await page.reload()
    await expect(line(page, "Ronalda").get_by_role("img", name="Registrado")).to_be_visible()
    await expect(page.locator(".filled")).to_have_count(0)


async def test_with_less_motion_the_card_is_full_at_once(casa, llm, bruno, new_page):
    await told(casa, llm)
    page = await new_page(**PHONE, reduced_motion="reduce")
    await enter(page)
    await page.evaluate("addEventListener('animationstart', () => (window.moved = true))")
    llm.queue(CLEANING, say("-"))
    await page.get_by_role("button", name="Diarista").click()
    await expect(page.locator(".filled .line")).to_have_css("animation-name", "none")
    await expect(page.locator(".filled")).to_have_count(0)
    assert await page.evaluate("window.moved") is None


async def test_another_answer_is_written_as_a_reply_to_the_line(casa, llm, bruno, new_page):
    await told(casa, llm)
    page = await new_page(**COMPUTER)
    await enter(page)
    await page.get_by_role("button", name="Outra resposta").click()
    await expect(field(page)).to_be_focused()
    await expect(replying(page)).to_contain_text("Ronalda R$ 150,00, ainda não registrado")
    llm.queue(CLEANING, say("✅ Registrei a faxina, Ana."))
    await page.keyboard.type("foi a faxina")
    await page.keyboard.press("Enter")
    await expect(bubble(page, "✅ Registrei a faxina, Ana.")).to_be_visible()
    # The quote shows what became of it.
    await expect(quote(page, "foi a faxina")).to_contain_text("R$ 150,00, Diarista")


async def test_a_tap_made_without_a_network_waits_and_goes_when_it_is_back(casa, llm, bruno, new_page):
    await told(casa, llm)
    page = await new_page(**PHONE)
    await enter(page)
    await page.context.set_offline(True)
    await expect(page.locator("header").get_by_role("status")).to_have_text("Sem conexão")
    await page.get_by_role("button", name="Jardim").click()
    await expect(line(page, "Ronalda")).to_contain_text("Você respondeu: Jardim. Vai quando a conexão voltar.")
    await stored(page)
    assert await page.evaluate("""new Promise((resolve) => {
        const asked = indexedDB.open("nheww");
        asked.onsuccess = () => {
            const count = asked.result.transaction("taps").objectStore("taps").count();
            count.onsuccess = () => { asked.result.close(); resolve(count.result); };
        };
    })""") == 1
    llm.queue(use(("record_transaction", PIX | {"description": "Jardim", "category": "Jardim"})), say("-"))
    await page.context.set_offline(False)
    await expect(line(page, "Ronalda").get_by_role("button", name=re.compile("^Registrado Ronalda Jardim"))).to_be_visible(timeout=10_000)


async def test_a_tap_that_was_not_sent_survives_a_reload_and_one_too_late_says_so(casa, llm, bruno, new_page):
    await told(casa, llm)
    page = await new_page(**PHONE)
    await enter(page)
    await page.route("**/api/conversa/answer", lambda route: route.abort())
    await page.get_by_role("button", name="Jardim").click()
    await expect(line(page, "Ronalda")).to_contain_text("Você respondeu: Jardim")
    await stored(page)
    # Bruno answers meanwhile. Hers arrives after it.
    llm.queue(CLEANING, say("-"))
    await bruno.post("/api/conversa/answer", json={"question": 1, "option": 0})
    await casa.engine.idle()
    await page.reload()
    await expect(line(page, "Ronalda")).to_contain_text("Diarista · Pix · Bruno")
    await page.unroute("**/api/conversa/answer")
    await expect(page.get_by_role("alert")).to_have_text("Bruno já respondeu: Diarista.", timeout=10_000)
    assert len(await casa.store.find_transactions()) == 1


async def test_it_is_answered_with_the_keyboard_and_the_focus_stays_on_it(casa, llm, bruno, new_page):
    await told(casa, llm)
    page = await new_page(**COMPUTER)
    await enter(page)
    llm.queue(CLEANING, say("-"))
    await page.get_by_role("button", name="Diarista").focus()
    await page.keyboard.press("Enter")
    now = line(page, "Ronalda").get_by_role("button", name=re.compile("^Registrado"))
    await expect(now).to_be_focused()
    await page.keyboard.press("Enter")
    await expect(page.locator("dl")).to_contain_text("Quem pagouBruno")


async def test_which_of_two_days_it_was_is_answered_with_a_tap(casa, llm, bruno, new_page):
    days = {"date": "2026-11-29", "printed_date": "2026-11-28", "printed_time": "20:14"}
    lunch = PIX | {"counterparty": "Sabor Mineiro", "category": "Restaurantes"} | days
    question = "O comprovante é de 28/11, e não de ontem. Que dia está certo, Ana?"
    await told(casa, llm, "almoço de ontem, 150", ("ask_question", {"question": question, "entry": lunch}))
    page = await new_page(**PHONE)
    await enter(page)
    await line(page, "Sabor Mineiro").get_by_role("button", expanded=False).click()
    await expect(page.locator("dl")).to_contain_text("DataFalta informar")
    if SHOTS:
        await page.screenshot(path=f"{SHOTS}/which-day.png")
    llm.queue(use(("record_transaction", lunch | {"description": "Almoço"})), say("-"))
    await line(page, "Sabor Mineiro").get_by_role("button", name="28/11").click()
    await line(page, "Sabor Mineiro").get_by_role("button", name=re.compile("^Registrado")).click()
    await expect(page.locator("dl")).to_contain_text("28 de novembro")
    [entry] = await casa.store.find_transactions()
    assert (entry["date"], entry["time"]) == ("2026-11-28", "20:14")


async def test_it_is_given_up_from_its_line(casa, llm, bruno, new_page):
    await told(casa, llm)
    page = await new_page(**PHONE)
    await enter(page)
    await line(page, "Ronalda").get_by_role("button", expanded=False).click()
    await expect(page.locator("dl")).to_contain_text("CategoriaFalta informar")
    await page.get_by_role("button", name="Descartar").click()
    gone = line(page, "Ronalda")
    await expect(gone.get_by_role("img", name="Descartado")).to_be_visible()
    await expect(gone).to_contain_text("Descartado por Ana")
    await expect(gone.get_by_role("button", name="Diarista")).to_have_count(0)
    await expect(page.get_by_role("button", name="Descartar")).to_have_count(0)
    assert await casa.store.find_transactions() == []


async def test_any_question_is_answered_with_a_tap(casa, llm, bruno, new_page):
    page = await new_page(**PHONE)
    await enter(page)
    llm.queue(
        use(("record_transaction", PIX | {"description": "Faxina", "category": "Diarista", "method": "unknown"})),
        use(("ask_question", {"question": "Foi no Pix?", "options": ["Pix", "Dinheiro"], "transaction_id": 1})), say("-"),
    )
    await casa.store.receive(Inbound(2, text="150 pra Ronalda, faxina"))
    await casa.engine.drain()
    asked = bubble(page, "Foi no Pix?")
    llm.queue(use(("update_transaction", {"transaction_id": 1, "method": "pix"})), say("-"))
    await asked.get_by_role("button", name="Pix", exact=True).click()
    await expect(asked).to_contain_text("Você respondeu: Pix")
    await expect(line(page, "Ronalda").first).to_contain_text("Diarista · Pix · Bruno")


@pytest.mark.parametrize("scheme", ["light", "dark"])
@pytest.mark.parametrize("screen", [PHONE, COMPUTER], ids=["phone", "computer"])
async def test_pending_lancamentos_are_accessible(casa, llm, bruno, new_page, screen, scheme):
    salary = {"kind": "income", "amount": 5200, "category": "Salário"}
    ask_who = ("ask_question", {"question": "Quem fez o pagamento?", "entry": salary})
    long = ["Mercado e as compras de todos os dias", "Presente de aniversário"]
    ask_long = ("ask_question", {"question": "Foi referente a quê?", "options": long, "entry": {"counterparty": "Loja com um nome comprido que não acaba"}})
    await told(casa, llm, "caiu o salário de 5200, fiz o pix da Ronalda e paguei a loja", ask_who, ask_long, ASK_WHAT)
    coffee = {"kind": "expense", "amount": 8, "counterparty": "Café Aurora"}
    await told(casa, llm, "café 8", ("ask_question", {"question": "Foi o quê?", "options": ["Padaria"], "entry": coffee}))
    await casa.store.discard_at((await casa.store.conversa())[-1]["id"], 2)
    page = await new_page(**screen, color_scheme=scheme)
    await enter(page)
    await expect(page.locator(".pending")).to_have_count(4)

    async def check() -> None:
        await page.evaluate(AXE.read_text(encoding="utf-8"))
        found = await page.evaluate("axe.run()")
        assert [(v["id"], [n["html"] for n in v["nodes"]]) for v in found["violations"]] == []
        small = "[...document.querySelectorAll('button, textarea')].filter(e => e.offsetHeight < 44).map(e => e.outerHTML)"
        assert await page.evaluate(small) == []
        await page.set_viewport_size({"width": 320, "height": 568})
        assert await page.evaluate("Math.max(document.documentElement.scrollWidth, document.querySelector('.messages').scrollWidth)") == 320
        await page.set_viewport_size(screen["viewport"])

    await check()
    if SHOTS:
        await page.screenshot(path=f"{SHOTS}/waits-{screen['viewport']['width']}-{scheme}.png")
    await line(page, "Ronalda").get_by_role("button", expanded=False).click()
    await page.route("**/api/conversa/answer", lambda route: route.abort())
    await line(page, "Loja").get_by_role("button", name="Presente").click()
    await check()
    if SHOTS:
        await page.screenshot(path=f"{SHOTS}/open-{screen['viewport']['width']}-{scheme}.png")


# --- how it looks ---------------------------------------------------------------------------------


@pytest.mark.parametrize("scheme", ["light", "dark"])
@pytest.mark.parametrize("screen", [PHONE, COMPUTER], ids=["phone", "computer"])
async def test_the_conversa_is_accessible(casa, bruno, new_page, screen, scheme):
    casa.now = datetime.fromisoformat("2026-11-30T15:00:00Z")
    await said(casa, 1, "você busca na escola hoje?")
    await said(casa, 2, "busco sim, 17h 👍🏽", "olha isto:\nhttps://example.com/um/endereco/que/nao/acaba/mais/de/tao/comprido/que/ficou")
    casa.now = datetime.fromisoformat("2026-12-01T15:00:00Z")
    await said(casa, 1, "paguei 45 no almoço no Sabor Mineiro 🍲")
    await casa.store.receive(Inbound(2, text="que delícia, também quero ir lá um dia desses", reply_to=4))
    page = await new_page(**screen, color_scheme=scheme)
    await enter(page)
    await quote(page, "que delícia, também quero ir lá um dia desses").click()
    await expect(page.locator(".message.found")).to_have_count(1)
    await page.evaluate(AXE.read_text(encoding="utf-8"))
    assert (await page.evaluate("axe.run()"))["violations"] == []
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
    await page.get_by_role("button", name="Responder a Bruno: mensagem 30").focus()
    await page.keyboard.press("Enter")
    await expect(replying(page)).to_be_visible()
    await check()
