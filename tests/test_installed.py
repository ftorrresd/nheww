"""The app on a device: opening without internet, what it keeps there and when that goes, one
version replacing another, and installing. In a real browser, like test_browser.py."""

# ruff: noqa: F811 - pytest's fixtures are imported, and then asked for by name

from __future__ import annotations

import asyncio
import contextlib
import json
import os
import re
import shutil
import subprocess
from pathlib import Path

import pytest
from playwright.async_api import Error, Page, expect

from nheww.models import Inbound
from nheww.web import app, guard
from nheww.web.wire import DevMode
from tests.phones import IPHONE, PASSWORD
from tests.test_browser import (  # noqa: F401
    AXE,
    COMPUTER,
    PHONE,
    bruno,
    bubbles,
    casa,
    chromium,
    dev,
    enter,
    field,
    go,
    log_out,
    many,
    new_page,
    playwright,
    said,
    stored,
)

pytestmark = pytest.mark.browser

WEB = Path(__file__).parents[1] / "web"
INSTRUCTIONS = Path(__file__).parents[1] / "docs" / "INSTALAR.md"


async def installed(page: Page) -> None:
    """The service worker has everything it needs to open the app by itself."""
    await page.wait_for_function("navigator.serviceWorker.controller?.state === 'activated'")


async def until(page: Page, true: str) -> None:
    """Wait for a promise of the page to give true. (Playwright's own wait takes any promise for true.)"""
    async with asyncio.timeout(15):
        while True:
            with contextlib.suppress(Error):  # the app was just changing version
                if await page.evaluate(true):
                    return
            await page.wait_for_timeout(20)


async def opened_again(page: Page) -> Page:
    """The app closed, and opened from its icon."""
    context = page.context
    await page.close()
    page = await context.new_page()
    page.set_default_timeout(5000)
    await page.goto("/")
    return page


# --- without internet -----------------------------------------------------------------------------


async def test_without_internet_it_opens_with_the_last_messages_and_says_so(casa, bruno, new_page):
    page = await new_page()
    await enter(page)
    await said(casa, 2, "chegou a conta de luz", "vence dia 10")
    await expect(bubbles(page)).to_have_count(2)
    await installed(page)
    await casa.stop()
    page = await opened_again(page)
    await expect(bubbles(page)).to_have_text(["chegou a conta de luz", "vence dia 10"])
    await expect(page.get_by_role("status")).to_have_text("Sem conexão")
    await casa.start()
    await said(casa, 2, "já paguei")
    await expect(bubbles(page)).to_have_text(["chegou a conta de luz", "vence dia 10", "já paguei"], timeout=15_000)
    await expect(page.get_by_role("status")).to_have_text("Ana e Bruno")


async def test_what_is_written_without_internet_survives_closing_the_app_and_is_sent_once(casa, new_page):
    page = await new_page()
    await enter(page)
    await installed(page)
    await casa.stop()
    await field(page).fill("mercado 120")
    await page.get_by_role("button", name="Enviar").click()
    await field(page).fill("e a farm")
    await stored(page)
    page = await opened_again(page)
    await expect(bubbles(page)).to_have_text(["mercado 120"])
    await expect(page.get_by_role("img", name="Esperando para enviar")).to_be_visible()
    await expect(field(page)).to_have_value("e a farm")

    await casa.start()
    await expect(page.get_by_role("img", name="Esperando para enviar")).to_have_count(0, timeout=15_000)
    page = await opened_again(page)
    await expect(bubbles(page)).to_have_text(["mercado 120"])
    await expect(page.get_by_role("status")).to_have_text("Ana")
    assert [item["text"] for item in await casa.store.conversa()] == ["mercado 120"]


async def test_without_internet_a_reply_still_shows_what_it_quotes(casa, bruno, new_page):
    await said(casa, 2, "bem antes", *many(1, 60))
    await casa.store.receive(Inbound(2, text="veja", reply_to=1))
    page = await new_page()
    await enter(page)
    quoted = page.locator(".message .quote")
    await expect(quoted).to_contain_text("Bruno bem antes")
    await installed(page)
    await stored(page)
    await casa.stop()
    page = await opened_again(page)
    quoted = page.locator(".message .quote")
    await expect(quoted).to_contain_text("Bruno bem antes")
    await expect(bubbles(page)).to_have_count(50)
    await quoted.click()  # too far back to be here
    await expect(page.get_by_role("alert")).to_contain_text("Veja se você está com internet")
    await casa.start()


async def test_when_the_network_never_answers_it_opens_with_what_it_has(casa, new_page):
    await said(casa, 1, "oi")
    page = await new_page()
    await enter(page)
    await expect(bubbles(page)).to_have_count(1)
    await stored(page)
    await page.clock.install()
    await page.route("**/api/**", lambda route: None)
    await page.reload()
    await expect(page.locator("main[aria-busy]")).to_be_attached()
    await page.clock.run_for(5_000)
    await expect(bubbles(page)).to_have_text(["oi"])
    await expect(page.get_by_role("status")).to_have_text("Conectando…")  # not as if it were fresh


async def test_no_answer_of_the_program_goes_through_the_service_worker(casa, new_page):
    page = await new_page()
    await enter(page)
    await installed(page)
    answers = []
    page.on("response", lambda answer: answers.append((answer.url.removeprefix(casa.site), answer.from_service_worker)))
    await page.reload()
    await expect(page.get_by_role("status")).to_have_text("Ana")
    assert ("/", True) in answers and ("/api/me", False) in answers
    assert {kept for url, kept in answers if url.startswith("/api/")} == {False}
    files = await page.evaluate("""async () => {
        const all = await Promise.all((await caches.keys()).map(async name => (await caches.open(name)).keys()));
        return all.flat().map(request => new URL(request.url).pathname);
    }""")
    assert "/" in files and all(file == "/" or file.startswith("/assets/") for file in files)


# --- what goes when the person does -----------------------------------------------------------------


async def on_the_device(page: Page) -> str:
    """Everything the app keeps in this browser, as text."""
    return await page.evaluate("""async () => {
        const database = await new Promise((done, failed) => {
            const asked = indexedDB.open('nheww');
            asked.onsuccess = () => done(asked.result);
            asked.onerror = failed;
        });
        const read = name => new Promise(done => {
            const asked = database.transaction(name).objectStore(name).getAll();
            asked.onsuccess = () => done(asked.result);
        });
        const stores = await Promise.all([...database.objectStoreNames].map(read));
        database.close();
        return JSON.stringify([...stores.flat(), ...Object.entries(localStorage), ...Object.entries(sessionStorage)]);
    }""")


async def with_things_unsent(casa, page: Page) -> None:
    await said(casa, 1, "o segredo da casa")
    await enter(page)
    await expect(bubbles(page)).to_have_count(1)
    await installed(page)
    await page.context.route("**/api/conversa", lambda route: route.abort() if route.request.method == "POST" else route.continue_())
    for text in ("um segredo", "outro segredo"):
        await field(page).fill(text)
        await page.get_by_role("button", name="Enviar").click()
    await field(page).fill("rascunho secreto")
    await stored(page)
    assert (await on_the_device(page)).count("segredo") == 3


async def test_logging_out_says_what_was_not_sent_and_leaves_nothing_for_the_next_person(casa, bruno, new_page):
    page = await new_page()
    await with_things_unsent(casa, page)
    await go(page, "Sua conta")
    button = page.get_by_role("button", name="Sair da conta")
    await button.click()
    question = page.get_by_role("alertdialog", name="Sair da conta?")
    await expect(question).to_contain_text("2 mensagens ainda não foram enviadas e vão se perder.")
    await question.get_by_role("button", name="Cancelar").click()
    await expect(question).to_have_count(0)
    await expect(button).to_be_focused()
    assert "um segredo" in await on_the_device(page)

    await log_out(page)
    assert await on_the_device(page) == "[]"
    await page.context.unroute("**/api/conversa")
    casa.pass_time(seconds=10)  # Ana is not seen writing any more
    await page.get_by_label("Login").fill("Bruno")
    await page.get_by_label("Senha").fill(PASSWORD)
    await page.get_by_role("button", name="Entrar").click()
    await expect(page.get_by_role("status")).to_have_text("Ana e Bruno")
    await expect(bubbles(page)).to_have_text(["o segredo da casa"])  # from the casa, not the device
    await expect(field(page)).to_have_value("")


async def test_what_was_written_in_another_tab_while_it_asked_is_not_lost_in_silence(casa, new_page):
    page = await new_page()
    await with_things_unsent(casa, page)
    await go(page, "Sua conta")
    button = page.get_by_role("button", name="Sair da conta")
    await button.click()
    question = page.get_by_role("alertdialog", name="Sair da conta?")
    await expect(question).to_contain_text("2 mensagens ainda não foram enviadas")
    other = await page.context.new_page()
    await other.goto(page.url.partition("#")[0])
    await field(other).fill("terceiro segredo")
    await other.get_by_role("button", name="Enviar").click()
    await stored(other)
    await question.get_by_role("button", name="Sair da conta").click()
    await expect(question).to_contain_text("3 mensagens ainda não foram enviadas e vão se perder.")
    assert "terceiro segredo" in await on_the_device(page)
    await question.get_by_role("button", name="Sair da conta").click()
    await expect(page.get_by_label("Login")).to_be_visible()


async def test_without_a_connection_nobody_is_logged_out(casa, new_page):
    page = await new_page()
    await with_things_unsent(casa, page)
    await go(page, "Sua conta")
    await page.context.set_offline(True)
    question = page.get_by_role("alertdialog", name="Sair da conta?")
    await page.get_by_role("button", name="Sair da conta").click()
    await question.get_by_role("button", name="Sair da conta").click()
    await expect(question.get_by_role("alert")).to_have_text("Não deu para sair da conta. Veja se você está com internet.")
    await expect(question.get_by_role("button", name="Sair da conta")).to_be_focused()  # to try again
    assert "um segredo" in await on_the_device(page)
    await question.get_by_role("button", name="Cancelar").click()
    await expect(page.get_by_role("alert").filter(has_text="Não deu para sair")).to_have_count(0)

    # Still logged in, here and for the program; and once there is internet it works.
    page = await opened_again(page)
    await expect(bubbles(page)).to_have_count(3)
    await page.context.set_offline(False)
    await page.reload()
    await go(page, "Sua conta")
    await log_out(page)
    assert await on_the_device(page) == "[]"


@pytest.mark.parametrize("how", ["disconnected", "password reset"])
async def test_a_device_that_was_offline_is_cleared_when_it_finds_itself_disconnected(casa, new_page, how):
    page = await new_page()
    await with_things_unsent(casa, page)
    await page.context.route("**/api/**", lambda route: route.abort())  # no internet
    page = await opened_again(page)
    await expect(bubbles(page)).to_have_count(3)
    if how == "disconnected":
        ana = await casa.identity.store.person(1)
        [device] = await casa.identity.devices(ana)
        await casa.identity.disconnect(ana, device.id)
    else:
        await casa.identity.set_login("Ana", "margarida branca")
    await page.context.unroute_all()
    await expect(page.get_by_role("button", name="Entrar")).to_be_visible(timeout=15_000)
    assert await on_the_device(page) == "[]"
    assert [item["text"] for item in await casa.store.conversa()] == ["o segredo da casa"]


async def test_a_disconnected_device_with_internet_shows_nothing_it_kept(casa, new_page):
    page = await new_page()
    await with_things_unsent(casa, page)
    await page.goto("about:blank")
    await casa.identity.set_login("Ana", "margarida branca")
    seen = []
    await page.expose_function("seen", seen.append)
    await page.add_init_script("""new MutationObserver(() => {
        if (document.body?.innerText.includes('segredo')) window.seen(document.body.innerText);
    }).observe(document, { childList: true, subtree: true })""")
    await page.goto(casa.site)
    await expect(page.get_by_role("button", name="Entrar")).to_be_visible()
    assert seen == []


async def test_logging_out_empties_the_other_tabs_too(casa, new_page):
    page = await new_page()
    await with_things_unsent(casa, page)
    other = await page.context.new_page()
    await other.goto("/")
    await expect(bubbles(other)).to_have_count(3)
    await go(page, "Sua conta")
    await log_out(page)
    await expect(other.get_by_role("button", name="Entrar")).to_be_visible()
    assert await on_the_device(page) == "[]"
    assert [item["text"] for item in await casa.store.conversa()] == ["o segredo da casa"]


async def test_a_tab_that_was_not_told_puts_nothing_back(casa, new_page):
    page = await new_page()
    await enter(page)
    asleep = await page.context.new_page()
    await asleep.add_init_script("window.BroadcastChannel = class { postMessage() {} }")
    await asleep.goto("/")
    await expect(asleep.get_by_role("status")).to_have_text("Ana")
    await asleep.route("**/api/**", lambda route: route.abort())
    await go(page, "Sua conta")
    await log_out(page)
    await expect(asleep.get_by_role("status")).to_have_text("Sem conexão")
    await field(asleep).fill("um segredo")
    await asleep.get_by_role("button", name="Enviar").click()
    await stored(asleep)
    assert await on_the_device(page) == "[]"


# --- nheww began again ------------------------------------------------------------------------------

# A device as the last app of before left it (#73): its storage was at version 3.
OF_BEFORE = """() => new Promise((done, failed) => {
    indexedDB.deleteDatabase('nheww');
    const asked = indexedDB.open('nheww', 3);
    asked.onupgradeneeded = () => {
        const make = (name, keyPath) => asked.result.createObjectStore(name, keyPath && { keyPath });
        const person = { id: 1, name: 'Ana' };
        const kept = make('kept');
        kept.put({ person, login: 'de antes' }, 'owner');
        kept.put({ at: 7, revision: 7, restored: 0, items: [], quoted: [], people: [person], earlier: false }, 'last');
        kept.put('um rascunho secreto', 'draft');
        make('waiting', 'key').put({ key: 'de-antes', text: 'um segredo', at: Date.now() });
        make('taps', 'place').put({ place: 5, question: 5, option: 0, at: Date.now() });
        make('chosen', 'original');
        make('raw', 'key');
        make('shared', 'key').put({ key: 's', at: Date.now(), person: 1, text: 'um link secreto', files: [] });
    };
    asked.onsuccess = () => { asked.result.close(); done(); };
    asked.onerror = failed;
})"""


@pytest.mark.parametrize("internet", [True, False])
async def test_a_phone_from_before_nheww_began_again_goes_to_the_login_with_nothing_of_the_old_conversa(casa, new_page, internet):
    page = await new_page()
    await until(page, "navigator.serviceWorker.controller?.state === 'activated'")
    await page.goto("/api/me")  # the site without the app
    await page.evaluate(OF_BEFORE)
    assert "um segredo" in await on_the_device(page)
    seen = []
    await page.context.expose_function("seen", seen.append)
    await page.context.add_init_script("""new MutationObserver(() => {
        if (/secret|segredo/.test(document.body?.innerText + document.querySelector('textarea')?.value)) window.seen(document.body.innerText);
    }).observe(document, { childList: true, subtree: true })""")
    if not internet:
        await casa.stop()
    page = await opened_again(page)
    if not internet:
        await expect(page.get_by_role("button", name="Tentar de novo")).to_be_visible(timeout=15_000)
        assert await on_the_device(page) == "[]"
        await casa.start()
        await page.reload()
    await enter(page)
    await expect(field(page)).to_have_value("")
    await field(page).fill("oi de novo")
    await page.get_by_role("button", name="Enviar").click()
    await expect(bubbles(page)).to_have_text(["oi de novo"])
    assert seen == [] and [item["text"] for item in await casa.store.conversa()] == ["oi de novo"]


# --- one version after another ----------------------------------------------------------------------


@pytest.fixture(scope="session")
def version(tmp_path_factory):
    """Builds a version of the app, with its name in the page. `script` takes the place of the app's own."""

    def build(name: str, *, script: str = "", worker: str = "sw") -> Path:
        home = tmp_path_factory.mktemp("version")
        web = home / "web"
        shutil.copytree(WEB, web, ignore=shutil.ignore_patterns("node_modules"))
        (web / "node_modules").symlink_to(WEB / "node_modules")
        (home / "assets").symlink_to(WEB.parent / "assets")
        page = web / "index.html"
        page.write_text(page.read_text().replace("<body>", f'<body data-version="{name}">'))
        if script:
            (web / "src" / "main.tsx").write_text(f'import "./styles/all.css";\n{script}\n')
        with (web / "src" / "styles" / "base.css").open("a") as style:
            style.write(f"\n.version-{name} {{ color: red; }}\n")  # so that its files have other names
        subprocess.run(["node", "build.mjs", home / "static"], cwd=web, check=True, env={**os.environ, "WORKER": worker}, capture_output=True)
        return home / "static"

    return build


@pytest.fixture(scope="session")
def one(version):
    return version("one")


@pytest.fixture(scope="session")
def two(version):
    return version("two")


async def deploy(casa, static: Path) -> None:
    casa.static = static
    await casa.restart()


async def is_version(page: Page, name: str) -> None:
    await expect(page.locator("body")).to_have_attribute("data-version", name, timeout=15_000)


async def hide(page: Page, hidden: bool = True) -> None:
    state = "hidden" if hidden else "visible"
    await page.evaluate(f"""() => {{
        Object.defineProperty(document, 'visibilityState', {{ value: '{state}', configurable: true }});
        Object.defineProperty(document, 'hidden', {{ value: {str(hidden).lower()}, configurable: true }});
        document.dispatchEvent(new Event('visibilitychange'));
    }}""")


SETTLED = "navigator.serviceWorker.getRegistration().then(r => r.active?.state === 'activated' && !r.installing && !r.waiting)"


async def has_ready(page: Page, static: Path) -> None:
    """The service worker of this version is the one in charge."""
    version = re.search(r"\b([0-9a-f]{12})-%served%", (static / "sw.js").read_text())[1]
    await until(page, f"caches.keys().then(all => all.some(name => name.includes('{version}')))")
    await until(page, SETTLED)


async def running(casa, new_page, static: Path) -> Page:
    await deploy(casa, static)
    page = await new_page()
    await enter(page)
    await installed(page)
    return page


async def test_the_new_version_is_there_when_the_app_is_opened_again(casa, new_page, one, two):
    page = await running(casa, new_page, one)
    await deploy(casa, two)
    page = await opened_again(page)
    await is_version(page, "two")
    await expect(page.get_by_role("heading", name="Conversa")).to_be_visible()
    await installed(page)
    await casa.stop()
    page = await opened_again(page)  # and it is all there without internet
    await is_version(page, "two")
    await expect(page.get_by_role("status")).to_have_text("Sem conexão")
    await casa.start()


async def test_an_open_app_changes_version_when_it_leaves_the_screen_and_never_while_someone_writes(casa, new_page, one, two):
    page = await running(casa, new_page, one)
    await field(page).click()
    await field(page).press_sequentially("mercado 1")
    await deploy(casa, two)  # the feed is lost and made again, and with it the app looks for a version
    await has_ready(page, two)
    await is_version(page, "one")
    await hide(page)  # to look at a receipt, say
    await hide(page, False)
    await field(page).press_sequentially("20")
    await is_version(page, "one")
    await expect(field(page)).to_have_value("mercado 120")

    await page.get_by_role("button", name="Enviar").click()
    await expect(bubbles(page)).to_have_text(["mercado 120"])
    await expect(page.get_by_role("img", name="Esperando para enviar")).to_have_count(0, timeout=15_000)
    await is_version(page, "one")  # in use, on the screen
    await hide(page)
    await is_version(page, "two")
    await expect(bubbles(page)).to_have_text(["mercado 120"])


async def test_a_version_that_does_not_install_leaves_the_old_one_whole(casa, new_page, one, two, tmp_path):
    page = await running(casa, new_page, one)
    broken = tmp_path / "broken"
    shutil.copytree(two, broken)
    next(broken.glob("assets/app-*.css")).unlink()
    await deploy(casa, broken)
    page = await opened_again(page)
    await page.evaluate("navigator.serviceWorker.getRegistration().then(r => r.update()).catch(() => {})")
    await until(page, "caches.keys().then(all => all.length === 1)")  # nothing half done stays
    await casa.stop()
    page = await opened_again(page)
    await is_version(page, "one")
    await expect(page.get_by_role("status")).to_have_text("Sem conexão")
    await casa.start()

    await deploy(casa, two)
    page = await opened_again(page)
    await is_version(page, "two")


async def test_a_page_of_another_version_than_its_service_worker_is_not_kept(casa, new_page, one, two, tmp_path):
    """The server changed version between the two requests."""
    page = await running(casa, new_page, one)
    mixed = tmp_path / "mixed"
    shutil.copytree(one, mixed)
    shutil.copy(two / "sw.js", mixed)
    await deploy(casa, mixed)
    page = await opened_again(page)
    await page.evaluate("navigator.serviceWorker.getRegistration().then(r => r.update()).catch(() => {})")
    await until(page, "caches.keys().then(all => all.length === 1)")  # nothing half done stays
    await is_version(page, "one")


async def test_an_app_that_does_not_even_start_is_replaced_by_the_next_version(casa, new_page, one, two, version):
    page = await running(casa, new_page, one)
    dead = version("dead", script="document.body.dataset.dead = '';")  # nothing of the app runs
    await deploy(casa, dead)
    page = await opened_again(page)
    await is_version(page, "dead")
    await has_ready(page, dead)
    await deploy(casa, two)
    page = await opened_again(page)  # the browser itself looks for a version when the app opens
    await has_ready(page, two)
    page = await opened_again(page)
    await is_version(page, "two")
    await expect(page.get_by_role("heading", name="Conversa")).to_be_visible()


async def test_going_back_to_an_earlier_version(casa, new_page, one, two):
    page = await running(casa, new_page, two)
    # What a later version may have done to the storage: another store, and a higher number.
    await page.evaluate("""() => new Promise((done, failed) => {
        const asked = indexedDB.open('nheww', 9);
        asked.onupgradeneeded = () => asked.result.createObjectStore('copies').put(new Blob(['segredo']), 1);
        asked.onsuccess = () => { asked.result.close(); done(); };
        asked.onerror = failed;
    })""")
    await deploy(casa, one)
    page = await opened_again(page)
    await is_version(page, "one")
    await field(page).fill("ainda guarda")
    await stored(page)
    page = await opened_again(page)
    await expect(field(page)).to_have_value("ainda guarda")
    await deploy(casa, two)
    await field(page).fill("")
    await stored(page)
    page = await opened_again(page)
    await is_version(page, "two")
    await go(page, "Sua conta")
    await log_out(page)
    assert await on_the_device(page) == "[]"


async def test_a_page_with_other_headers_is_another_version(casa, new_page, one, monkeypatch):
    page = await running(casa, new_page, one)
    policy = guard.SECURITY["content-security-policy"] + "; worker-src 'self'"
    monkeypatch.setitem(guard.SECURITY, "content-security-policy", policy)
    assert app.SECURITY is guard.SECURITY
    await deploy(casa, one)
    page = await opened_again(page)
    kept = "async name => (await (await caches.open(name)).match('/'))?.headers.get('content-security-policy')"
    await until(page, f"caches.keys().then(all => Promise.all(all.map({kept}))).then(all => all.includes({json.dumps(policy)}))")
    await until(page, SETTLED)
    answer = await page.reload()
    assert answer.from_service_worker and answer.headers["content-security-policy"] == policy


async def test_the_way_out_of_a_broken_service_worker(casa, new_page, one, version):
    """docs/DESIGN.md: a version whose service worker does nothing but remove what the others kept."""
    page = await running(casa, new_page, one)
    without = version("without", worker="none")
    await deploy(casa, without)
    page = await opened_again(page)
    await is_version(page, "without")
    await until(page, "caches.keys().then(all => all.length === 0)")
    answer = await page.reload()
    assert not answer.from_service_worker
    await expect(page.get_by_role("heading", name="Conversa")).to_be_visible()


@pytest.mark.parametrize("dev", [DevMode(logins=["Ana"], password=PASSWORD, assistant=False)], ids=["dev-mode"])
async def test_in_dev_mode_a_reload_shows_what_was_just_built(casa, new_page, one, two):
    await deploy(casa, one)
    page = await new_page()
    await enter(page)
    await is_version(page, "one")
    await deploy(casa, two)
    await page.reload()
    assert await page.locator("body").get_attribute("data-version") == "two"
    assert await page.evaluate("navigator.serviceWorker.getRegistrations().then(all => all.length)") == 0


# --- installing -------------------------------------------------------------------------------------

SAFARI = {**PHONE, "user_agent": IPHONE}


async def test_what_the_system_needs_to_install_it_is_there_before_logging_in(casa, new_page):
    page = await new_page()
    found = await page.evaluate("""async () => {
        const address = document.querySelector('link[rel=manifest]').href;
        const answer = await fetch(address);
        const manifest = await answer.json();
        const size = async src => {
            const image = new Image();
            image.src = src;
            await image.decode();
            return image.naturalWidth;
        };
        return {
            type: answer.headers.get('content-type'), manifest,
            sizes: await Promise.all(manifest.icons.map(icon => size(icon.src))),
            iphone: await size(document.querySelector('link[rel=apple-touch-icon]').href),
        };
    }""")
    assert found["type"].startswith("application/manifest+json")
    manifest = found["manifest"]
    assert (manifest["name"], manifest["start_url"], manifest["display"]) == ("nheww", "/", "standalone")
    assert [f"{size}x{size}" for size in found["sizes"]] == [icon["sizes"] for icon in manifest["icons"]]
    assert {(icon["sizes"], icon.get("purpose", "any")) for icon in manifest["icons"]} == {
        ("192x192", "any"), ("512x512", "any"), ("192x192", "maskable"), ("512x512", "maskable")
    }
    assert found["iphone"] == 180
    session = await page.context.new_cdp_session(page)
    read = await session.send("Page.getAppManifest")  # what Chromium itself makes of it
    assert read["errors"] == [] and json.loads(read["data"])["name"] == "nheww"


@pytest.mark.parametrize("height", [568, 844])
async def test_how_to_install_and_the_first_words_of_an_empty_conversa_do_not_meet(casa, new_page, height):
    page = await new_page(**{**SAFARI, "viewport": {"width": 320 if height == 568 else 390, "height": height}})
    await enter(page)
    hint, words = page.get_by_role("region", name="Instale o nheww"), page.get_by_text("Conte o que entrou e o que saiu")

    async def in_sight(what) -> bool:
        """All of it is between the hint and the text field."""
        box, above, below = await what.bounding_box(), await hint.bounding_box(), await page.locator(".bottom").bounding_box()
        return box["y"] >= above["y"] + above["height"] and box["y"] + box["height"] <= below["y"]

    assert await in_sight(words)
    last = page.get_by_role("button", name="Quanto já gastamos este mês?")
    await last.scroll_into_view_if_needed()
    assert await in_sight(last)
    await hint.get_by_role("button", name="Como instalar").click()
    await expect(words).to_be_hidden()
    await hint.get_by_role("button", name="Agora não").scroll_into_view_if_needed()
    ends, field_at = await hint.bounding_box(), await page.locator(".bottom").bounding_box()
    assert ends["y"] + ends["height"] <= field_at["y"] and field_at["y"] + field_at["height"] <= height
    await hint.get_by_role("button", name="Agora não").click()
    await expect(words).to_be_visible()


async def test_on_an_iphone_safari_says_how_to_install_until_told_not_now(casa, new_page):
    page = await new_page(**SAFARI)
    await enter(page)
    hint = page.get_by_role("region", name="Instale o nheww")
    await hint.get_by_role("button", name="Como instalar").click()
    await expect(hint).to_contain_text("Adicionar à Tela de Início")
    await hint.get_by_role("button", name="Agora não").click()
    await expect(hint).to_have_count(0)
    await stored(page)
    await page.reload()
    await expect(field(page)).to_be_visible()
    await expect(hint).to_have_count(0)
    # Whoever changes their mind finds it in their account.
    await go(page, "Sua conta")
    await expect(page.get_by_role("heading", name="Instalar o app")).to_be_visible()
    await expect(page.get_by_text("Adicionar à Tela de Início")).to_be_visible()


async def test_the_steps_on_an_iphone_are_those_of_its_versions_and_of_the_instructions(new_page):
    page = await new_page(**SAFARI)
    await enter(page)
    await page.get_by_role("button", name="Como instalar").click()
    steps = page.get_by_role("region", name="Instale o nheww").get_by_role("listitem")
    # As Apple's guide to the iPhone calls them: ••• in iOS 26, Menu da Página in iOS 27.
    for step, names in enumerate([
        ["Compartilhar", "•••", "Menu da Página"],
        ["Adicionar à Tela de Início"],
        ["Abrir como App da Web", "Adicionar"],
    ]):
        await expect(steps.nth(step).locator("strong")).to_have_text(names)
        for name in names:
            assert f"**{name}**" in INSTRUCTIONS.read_text(encoding="utf-8")
    await expect(steps.nth(1)).to_contain_text("Role a lista")  # it is below what shows at first


CHROME_IPHONE = IPHONE.replace("Version/26.1", "CriOS/159.0.0.0")
INSTAGRAM = IPHONE.partition(" Version/")[0] + " Mobile/15E148 Instagram 400.0"


@pytest.mark.parametrize("where", ["installed", "Chrome on an iPhone", "inside another app", "a computer"])
async def test_it_does_not_explain_that_where_it_is_of_no_use(new_page, where):
    screen = {
        "installed": SAFARI,
        "Chrome on an iPhone": {**PHONE, "user_agent": CHROME_IPHONE},
        "inside another app": {**PHONE, "user_agent": INSTAGRAM},
        "a computer": COMPUTER,
    }[where]
    page = await new_page(**screen)
    if where == "installed":
        await page.add_init_script("Object.defineProperty(navigator, 'standalone', { value: true })")
        await page.reload()
    await enter(page)
    await expect(page.get_by_role("region", name="Instale o nheww")).to_have_count(0)
    await go(page, "Sua conta")
    await expect(page.get_by_role("heading", name="Sua conta")).to_be_visible()
    await expect(page.get_by_role("heading", name="Instalar o app")).to_have_count(0)


OFFER = """() => {
    const offer = new Event('beforeinstallprompt', { cancelable: true });
    offer.prompt = async () => { window.prompted = true; };
    offer.userChoice = Promise.resolve({ outcome: 'accepted' });
    dispatchEvent(offer);
    return offer.defaultPrevented;
}"""


async def test_on_android_the_app_offers_to_install_itself(new_page):
    page = await new_page()
    await enter(page)
    hint = page.get_by_role("region", name="Instale o nheww")
    await expect(hint).to_have_count(0)
    assert await page.evaluate(OFFER)  # the browser's own bar does not come on top
    await hint.get_by_role("button", name="Instalar", exact=True).click()
    await expect(hint).to_have_count(0)
    assert await page.evaluate("window.prompted")


@pytest.mark.parametrize("scheme", ["light", "dark"])
async def test_what_installing_and_leaving_show_is_accessible(casa, new_page, scheme):
    page = await new_page(**SAFARI, color_scheme=scheme)

    async def check(name: str) -> None:
        await page.evaluate(AXE.read_text(encoding="utf-8"))
        found = await page.evaluate("axe.run()")
        assert [(v["id"], [n["html"] for n in v["nodes"]]) for v in found["violations"]] == [], name
        small = "[...document.querySelectorAll('a:not(.text a), button, textarea')].filter(e => e.offsetHeight < 44).map(e => e.outerHTML)"
        assert await page.evaluate(small) == []
        if shots := os.environ.get("NHEWW_SHOTS"):
            await page.screenshot(path=f"{shots}/{scheme}-{name}.png")
        await page.set_viewport_size({"width": 320, "height": 568})
        assert await page.evaluate("document.documentElement.scrollWidth") == 320
        await page.set_viewport_size(PHONE["viewport"])

    await with_things_unsent(casa, page)
    await check("hint")
    await page.get_by_role("button", name="Como instalar").click()
    await check("hint-open")
    await page.context.set_offline(True)
    await expect(page.get_by_role("status")).to_have_text("Sem conexão")
    await check("offline")
    await page.context.set_offline(False)
    await go(page, "Sua conta")
    await page.get_by_role("button", name="Sair da conta").click()
    await expect(page.get_by_role("alertdialog")).to_be_visible()
    await check("leaving")
    await page.context.set_offline(True)
    await page.get_by_role("alertdialog").get_by_role("button", name="Sair da conta").click()
    await expect(page.get_by_role("alertdialog").get_by_role("alert")).to_be_visible()
    await check("not-left")
