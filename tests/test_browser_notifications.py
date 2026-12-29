"""Notifications in a real browser (#15): asking for them, turning them off, what the service worker
shows, and where a tap leads. Not real are the person's answer to the browser's question, the
browser's own push service, which would be on the internet, and the system's list of notifications:
the browser of these tests has no screen, and refuses them all."""

# ruff: noqa: F811 - pytest's fixtures are imported, and then asked for by name

from __future__ import annotations

import json
import os

import pytest
from playwright.async_api import Page, expect

from nheww.web.wire import DevMode
from tests.phones import ANDROID, IPHONE, PASSWORD, Browser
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
from tests.test_installed import hide, installed, opened_again, until

pytestmark = pytest.mark.browser

SAFARI = {**PHONE, "user_agent": IPHONE}

# What the person answers is in `answer`; the rest is what the browser would do, across reloads.
FAKES = """({ address, p256dh, auth, answer }) => {
    const kept = (name) => localStorage.getItem('fake-' + name);
    const keep = (name, value) => localStorage.setItem('fake-' + name, value);
    window.asked = [];
    Object.defineProperty(Notification, 'permission', { get: () => kept('permission') ?? 'default' });
    Notification.requestPermission = async () => {
        window.asked.push(navigator.userActivation.isActive);
        keep('permission', answer);
        return answer;
    };
    const subscription = () => ({
        options: { applicationServerKey: Uint8Array.from(JSON.parse(kept('key'))).buffer },
        toJSON: () => ({ endpoint: address, keys: { p256dh, auth } }),
        unsubscribe: async () => { localStorage.removeItem('fake-key'); return true; },
    });
    PushManager.prototype.getSubscription = async () => (kept('key') ? subscription() : null);
    PushManager.prototype.subscribe = async ({ userVisibleOnly, applicationServerKey }) => {
        if (!userVisibleOnly) throw new Error('It has to show them');
        keep('key', JSON.stringify([...applicationServerKey]));
        return subscription();
    };
}"""


async def able(casa, page: Page, answer: str = "granted") -> Browser:
    """This browser can have notifications, and its person answers this when asked."""
    browser = Browser(f"https://push.example.net/push/{len(casa.push.browsers)}")
    casa.push.browsers[browser.address] = browser
    fakes = {"address": browser.address, "p256dh": browser.p256dh, "auth": browser.auth, "answer": answer}
    await page.context.add_init_script(f"({FAKES})({json.dumps(fakes)})")
    await page.reload()
    return browser


def hint(page: Page):
    return page.get_by_role("region", name="Ative as notificações")


async def account(page: Page) -> None:
    await go(page, "Sua conta")
    await expect(page.get_by_role("heading", name="Notificações")).to_be_visible()


async def turned_on(casa, page: Page) -> Browser:
    browser = await able(casa, page)
    await enter(page)
    await hint(page).get_by_role("button", name="Ativar").click()
    await expect(hint(page)).to_have_count(0)
    await casa.notifications.idle()
    return browser


async def shows(casa) -> bool:
    """What the program believes: does Ana's only device show the conversa now?"""
    device = casa.db.value("SELECT device_id FROM push_subscriptions")
    return casa.notifications.showing.has_seen(device, casa.now)


async def until_it_shows(casa, page: Page, showing: bool) -> None:
    for _ in range(200):
        if await shows(casa) == showing:
            return
        await page.wait_for_timeout(20)
    raise AssertionError(f"The program does not know that showing is {showing}")


# --- turning them on and off ------------------------------------------------------------------------


async def test_they_are_asked_for_only_after_a_tap_and_the_phone_says_that_they_work(casa, new_page):
    page = await new_page()
    browser = await able(casa, page)
    await enter(page)
    await expect(hint(page)).to_be_visible()
    assert await page.evaluate("window.asked") == []
    await hint(page).get_by_role("button", name="Ativar").click()
    await expect(hint(page)).to_have_count(0)
    assert await page.evaluate("window.asked") == [True]
    await casa.notifications.idle()
    assert browser.told == [("nheww", "As notificações estão ativas neste aparelho.")]
    # At the next opening they are on, and nobody is asked or told again.
    await stored(page)
    async with page.expect_response(lambda answer: answer.url.endswith("/api/notifications") and answer.request.method == "PUT") as again:
        await page.reload()
    assert (await again.value).status == 204
    await expect(field(page)).to_be_visible()
    await expect(hint(page)).to_have_count(0)
    assert await page.evaluate("window.asked") == [] and len(browser.told) == 1


async def test_not_now_is_for_good_and_the_account_still_has_them(casa, new_page):
    page = await new_page(**COMPUTER)
    await able(casa, page)
    await enter(page)
    await hint(page).get_by_role("button", name="Agora não").click()
    await stored(page)
    await page.reload()
    await expect(field(page)).to_be_visible()
    await expect(hint(page)).to_have_count(0)
    await account(page)
    await page.get_by_role("button", name="Ativar neste aparelho").click()
    await page.get_by_role("button", name="Desativar neste aparelho").click()
    await expect(page.get_by_role("button", name="Ativar neste aparelho")).to_be_visible()
    assert casa.db.value("SELECT count(*) FROM push_subscriptions") == 0


async def test_whoever_refuses_is_told_how_to_change_their_mind(casa, new_page):
    page = await new_page()
    await able(casa, page, "denied")
    await enter(page)
    await hint(page).get_by_role("button", name="Ativar").click()
    await expect(hint(page)).to_have_count(0)
    await account(page)
    await expect(page.get_by_text("Estão bloqueadas neste aparelho.")).to_be_visible()


async def blocked(casa, page: Page, *, installed: bool) -> None:
    """The account, on a device that refuses them."""
    if installed:
        await page.context.add_init_script("Object.defineProperty(navigator, 'standalone', { get: () => true })")
    await page.evaluate("localStorage.setItem('fake-permission', 'denied')")
    await able(casa, page)
    await enter(page)
    await account(page)
    await expect(own(page).get_by_text("Estão bloqueadas neste aparelho.")).to_be_visible()


def own(page: Page):
    """"Notificações". On an iPhone, "Atalho do iPhone" says the same before the code is made."""
    return page.locator("section", has=page.get_by_role("heading", name="Notificações", exact=True))


def to_settings(page: Page):
    return page.get_by_role("link", name="Ativar nos ajustes")


async def allowed(page: Page) -> None:
    await page.evaluate("localStorage.setItem('fake-permission', 'granted')")


ON_ANDROID = {**PHONE, "user_agent": ANDROID}


@pytest.mark.parametrize("closed", [False, True])
async def test_the_installed_app_on_android_leads_to_the_settings_and_has_them_on_afterwards(casa, new_page, closed):
    page = await new_page(**ON_ANDROID)
    await blocked(casa, page, installed=True)
    # Android decides what a page may open: of its settings, this is the nearest (web/src/notifications.tsx).
    href = "intent:#Intent;action=android.settings.MANAGE_ALL_APPLICATIONS_SETTINGS;end"
    await expect(to_settings(page)).to_have_attribute("href", href)
    assert (await to_settings(page).bounding_box())["height"] >= 44
    await to_settings(page).click()
    await hide(page)
    await hide(page, False)
    await expect(to_settings(page)).to_be_visible()  # nothing was changed there
    await stored(page)
    await hide(page)
    await allowed(page)
    async with page.expect_response(lambda answer: answer.request.method == "PUT" and answer.url.endswith("/api/notifications")):
        await (page.reload() if closed else hide(page, False))
    await expect(page.get_by_role("button", name="Desativar neste aparelho")).to_be_visible()
    await expect(to_settings(page)).to_have_count(0)
    await casa.notifications.idle()
    assert casa.db.value("SELECT count(*) FROM push_subscriptions") == 1
    assert await page.evaluate("window.asked") == []


@pytest.mark.parametrize(
    ("device", "installed", "step"),
    [
        (SAFARI, True, "Ligue Permitir Notificações."),
        (ON_ANDROID, False, "Abra o ícone à esquerda do endereço"),
        (COMPUTER, False, "Abra o ícone à esquerda do endereço"),
        (COMPUTER, True, "abra as informações do app"),
    ],
)
async def test_where_no_page_may_open_the_settings_it_says_how_to_get_there(casa, new_page, device, installed, step):
    page = await new_page(**device)
    await blocked(casa, page, installed=installed)
    await expect(own(page).get_by_role("listitem").filter(has_text=step)).to_be_visible()
    await expect(to_settings(page)).to_have_count(0)
    await allowed(page)
    await hide(page, False)
    await expect(page.get_by_role("button", name="Desativar neste aparelho")).to_be_visible()


async def test_blocking_them_in_the_settings_is_noticed_without_opening_the_app_again(casa, new_page):
    page = await new_page()
    await turned_on(casa, page)
    await account(page)
    await page.evaluate("localStorage.setItem('fake-permission', 'denied')")
    await hide(page, False)
    await expect(page.get_by_text("Estão bloqueadas neste aparelho.")).to_be_visible()


async def test_without_a_connection_it_says_that_they_were_not_turned_on(casa, new_page):
    page = await new_page()
    await able(casa, page)
    await enter(page)
    await page.route("**/api/notifications", lambda route: route.abort())
    await hint(page).get_by_role("button", name="Ativar").click()
    await expect(hint(page).get_by_role("alert")).to_contain_text("Veja se você está com internet")
    await page.unroute("**/api/notifications")
    await hint(page).get_by_role("button", name="Ativar").click()
    await expect(hint(page)).to_have_count(0)


async def test_logging_out_ends_them_in_the_browser_too(casa, new_page):
    page = await new_page()
    await turned_on(casa, page)
    await account(page)
    await log_out(page)
    assert await page.evaluate("localStorage.getItem('fake-key')") is None
    assert casa.db.value("SELECT count(*) FROM push_subscriptions") == 0


@pytest.mark.parametrize("agent", ["Safari", "Chrome"])
async def test_an_iphone_without_the_app_says_that_they_need_the_home_screen(casa, new_page, agent):
    chrome = IPHONE.replace("Version/26.1", "CriOS/159.0.0.0")
    page = await new_page(**{**SAFARI, "user_agent": IPHONE if agent == "Safari" else chrome})
    await able(casa, page)
    await enter(page)
    await expect(hint(page)).to_have_count(0)
    if agent == "Safari":
        await expect(page.get_by_role("region", name="Instale o nheww")).to_contain_text("as notificações só chegam com ele instalado")
    await account(page)
    await expect(page.get_by_text("as notificações só chegam com o nheww na Tela de Início")).to_be_visible()
    await expect(page.get_by_text("Abra este endereço no Safari")).to_have_count(1 if agent == "Chrome" else 0)
    await expect(page.get_by_role("button", name="Ativar neste aparelho")).to_have_count(0)


# --- the conversa on the screen ---------------------------------------------------------------------


async def test_the_program_knows_when_the_conversa_is_on_the_screen(casa, bruno, new_page):
    page = await new_page()
    await turned_on(casa, page)
    await until_it_shows(casa, page, True)

    async def not_there() -> None:
        casa.pass_time(seconds=1)
        await until_it_shows(casa, page, False)

    await hide(page)
    await not_there()
    await hide(page, False)
    await until_it_shows(casa, page, True)
    await account(page)  # another page is not the conversa
    await not_there()
    await page.go_back()
    await until_it_shows(casa, page, True)
    await page.get_by_role("link", name="Dezembro").first.click()  # on a phone the Painel lies over it
    await not_there()
    await page.go_back()
    await until_it_shows(casa, page, True)


async def test_the_program_knows_when_the_app_is_closed(casa, new_page):
    page = await new_page()
    await turned_on(casa, page)
    await until_it_shows(casa, page, True)
    await page.goto("about:blank")  # for the page, the same as being closed
    casa.pass_time(seconds=1)
    await until_it_shows(casa, page, False)


@pytest.mark.parametrize("dev", [DevMode(logins=["Ana"], password=PASSWORD, assistant=False)], ids=["dev-mode"])
async def test_in_dev_mode_they_work_and_the_service_worker_keeps_nothing(casa, new_page):
    page = await new_page()
    browser = await turned_on(casa, page)
    assert len(browser.told) == 1
    await stored(page)
    await page.reload()
    await expect(field(page)).to_be_visible()
    await until_it_shows(casa, page, True)
    assert await page.evaluate("caches.keys()") == []


# --- the service worker -----------------------------------------------------------------------------


async def pushed(page: Page, data: str) -> list[dict]:
    """The service worker is given this, as the browser does. -> the notifications on the screen."""
    [worker] = page.context.service_workers
    await worker.evaluate(
        """async (data) => {
        self.shown ??= [];
        const one = (title, more) => {
            const made = { title, ...more, close: () => void (self.shown = self.shown.filter((other) => other !== made)) };
            return made;
        };
        self.registration.showNotification = async (title, more) => void self.shown.push(one(title, more));
        let waits;
        const event = new PushEvent('push', { data });
        event.waitUntil = (promise) => (waits = promise);
        self.dispatchEvent(event);
        await waits;
    }""",
        data,
    )
    return await on_screen(page)


async def on_screen(page: Page) -> list[dict]:
    [worker] = page.context.service_workers
    return await worker.evaluate("self.shown.map(({ close, ...rest }) => rest)")


async def tapped(page: Page, opens: bool = False) -> str | None:
    """A tap on the notification. `opens`: no page of the app is open. -> the address it opens."""
    [worker] = page.context.service_workers
    return await worker.evaluate(
        """async (opens) => {
        const [notification] = self.shown;
        let opened = null;
        // A browser allows these only after a real tap.
        self.clients.openWindow = async (address) => void (opened = address);
        if (opens) self.clients.matchAll = async () => [];
        const waits = [];
        const event = Object.assign(new ExtendableEvent('notificationclick'), { notification });
        event.waitUntil = (promise) => waits.push(promise);
        self.dispatchEvent(event);
        await Promise.all(waits);
        return opened;
    }""",
        opens,
    )


async def with_worker(new_page, **options) -> Page:
    page = await new_page(**options)
    await enter(page)
    await installed(page)
    return page


async def test_a_notification_is_shown_and_a_tap_opens_an_old_message_in_the_open_app(casa, bruno, new_page):
    await said(casa, 2, "bem antes", *many(1, 120))
    page = await with_worker(new_page)
    await account(page)
    notice = {"title": "Bruno", "body": "bem antes", "place": 1, "tag": None}
    [shown] = await pushed(page, json.dumps(notice))
    assert (shown["title"], shown["body"], shown["data"]) == ("Bruno", "bem antes", 1)
    assert (await page.request.get(shown["icon"])).ok
    await tapped(page)
    await expect(page.locator('[data-place="1"]')).to_be_in_viewport()
    assert await on_screen(page) == []
    assert not (await page.evaluate("location.hash")).startswith("#/mensagem")


async def test_a_tap_opens_the_app_at_the_message_when_it_is_closed(casa, bruno, new_page):
    await said(casa, 2, "bem antes", *many(1, 120))
    page = await with_worker(new_page)
    await pushed(page, json.dumps({"title": "Bruno", "body": "bem antes", "place": 1, "tag": None}))
    address = await tapped(page, opens=True)
    context = page.context
    await page.close()
    page = await context.new_page()
    await page.goto(address)
    await expect(page.locator('[data-place="1"]')).to_be_in_viewport()


async def test_a_message_that_is_not_here_waits_for_the_connection(casa, bruno, new_page):
    await said(casa, 2, "bem antes", *many(1, 120))
    page = await with_worker(new_page)
    await stored(page)
    await casa.stop()
    page = await opened_again(page)
    await page.goto("/#/mensagem/1")
    await expect(page.get_by_role("status")).to_have_text("Sem conexão")
    await casa.start()
    await expect(page.locator('[data-place="1"]')).to_be_in_viewport(timeout=15_000)


async def test_whoever_was_logged_out_gets_there_after_logging_in(casa, bruno, new_page):
    await said(casa, 2, "bem antes", *many(1, 120))
    page = await new_page()
    await page.goto("/#/mensagem/1")
    await enter(page)
    await expect(page.locator('[data-place="1"]')).to_be_in_viewport()


async def test_something_unreadable_still_shows_a_notification(new_page):
    page = await with_worker(new_page)
    [shown] = await pushed(page, "?")
    assert (shown["title"], shown["body"]) == ("nheww", "Tem novidade na conversa.")


async def test_coming_to_the_conversa_takes_them_off_the_screen(casa, new_page):
    page = await new_page()
    await turned_on(casa, page)
    await hide(page)
    await page.evaluate("""() => {
        window.taken = 0;
        ServiceWorkerRegistration.prototype.getNotifications = async () => [{ close: () => window.taken++ }];
    }""")
    await page.wait_for_timeout(50)
    assert await page.evaluate("window.taken") == 0
    await hide(page, False)
    await until(page, "window.taken === 1")


# --- how it looks -----------------------------------------------------------------------------------


@pytest.mark.parametrize("scheme", ["light", "dark"])
@pytest.mark.parametrize("screen", ["phone", "computer"])
async def test_they_are_accessible(casa, new_page, screen, scheme):
    size = {"phone": PHONE, "computer": COMPUTER}[screen]

    async def check(page: Page, name: str) -> None:
        await page.evaluate(AXE.read_text(encoding="utf-8"))
        found = await page.evaluate("axe.run()")
        assert [(v["id"], [n["html"] for n in v["nodes"]]) for v in found["violations"]] == [], name
        if shots := os.environ.get("NHEWW_SHOTS"):
            await page.screenshot(path=f"{shots}/{screen}-{scheme}-{name}.png")
        await page.set_viewport_size({"width": 320, "height": 568})
        assert await page.evaluate("document.documentElement.scrollWidth") == 320, name
        await page.set_viewport_size(size["viewport"])

    page = await new_page(**size, color_scheme=scheme)
    await able(casa, page)
    await enter(page)
    await expect(hint(page)).to_be_visible()
    await check(page, "hint")
    await page.route("**/api/notifications", lambda route: route.abort())
    await hint(page).get_by_role("button", name="Ativar").click()
    await expect(hint(page).get_by_role("alert")).to_be_visible()
    await check(page, "hint-error")
    await page.unroute("**/api/notifications")
    await account(page)
    await check(page, "account-off")
    await page.get_by_role("button", name="Ativar neste aparelho").click()
    await expect(page.get_by_role("button", name="Desativar neste aparelho")).to_be_visible()
    await check(page, "account-on")
    await page.evaluate("localStorage.setItem('fake-permission', 'denied')")
    await page.reload()
    await expect(page.get_by_text("Estão bloqueadas")).to_be_visible()
    await check(page, "account-blocked")
    if screen == "phone":
        android = await new_page(**ON_ANDROID, color_scheme=scheme)
        await blocked(casa, android, installed=True)
        await check(android, "android-blocked")
        iphone = await new_page(**SAFARI, color_scheme=scheme)
        await enter(iphone)
        await check(iphone, "iphone-hint")
        await account(iphone)
        await check(iphone, "iphone-account")
