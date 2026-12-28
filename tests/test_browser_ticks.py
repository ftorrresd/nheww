"""The ticks and "digitando…" in a real browser: Ana's page, with Bruno's phone over HTTP or in a page of its own."""

# ruff: noqa: F811 - pytest's fixtures are imported, and then asked for by name

from __future__ import annotations

import re

import pytest
from playwright.async_api import Locator, Page, expect

from tests.phones import PASSWORD, write
from tests.test_browser import (  # noqa: F401
    AXE,
    COMPUTER,
    PHONE,
    SHOTS,
    bruno,
    bubbles,
    casa,
    chromium,
    dev,
    edit,
    enter,
    field,
    many,
    new_page,
    playwright,
    recorded,
    said,
    scroll,
    stored,
)

pytestmark = pytest.mark.browser


async def as_bruno(page: Page) -> None:
    await page.get_by_label("Login").fill("Bruno")
    await page.get_by_label("Senha").fill(PASSWORD)
    await page.get_by_role("button", name="Entrar").click()
    await expect(field(page)).to_be_visible()
    await expect(page.get_by_text(re.compile("Conectando…|Sem conexão"))).to_have_count(0)


async def reach(phone, delivered: int, read: int) -> None:
    answer = await phone.post("/api/conversa/reached", json={"delivered": delivered, "read": read})
    assert answer.status_code == 204


async def far(casa, person: int = 1) -> tuple[int, int]:
    """How far the program knows the person to have the conversa."""
    return next(((r["delivered"], r["read"]) for r in await casa.store.reached() if r["person"] == person), (0, 0))


async def until_far(casa, page: Page, delivered: int, read: int, person: int = 1) -> None:
    for _ in range(250):
        if await far(casa, person) == (delivered, read):
            return
        await page.wait_for_timeout(20)
    raise AssertionError(f"{await far(casa, person)}, not {(delivered, read)}")


async def show(page: Page, state: str) -> None:
    """The page as the browser tells it that it is, or is not, on the screen."""
    await page.evaluate("""state => {
        Object.defineProperty(document, 'hidden', { value: state === 'hidden', configurable: true });
        Object.defineProperty(document, 'visibilityState', { value: state, configurable: true });
        document.dispatchEvent(new Event('visibilitychange'));
    }""", state)


def tick(page: Page, text: str) -> Locator:
    return page.locator(".message", has=page.get_by_text(text, exact=True)).locator(".time").get_by_role("img")


def status(page: Page) -> Locator:
    return page.locator("header").get_by_role("status")


# --- ticks ----------------------------------------------------------------------------------------


async def test_a_message_shows_what_became_of_it(casa, bruno, new_page):
    page = await new_page()
    await enter(page)
    await page.route("**/api/conversa", lambda route: route.abort() if route.request.method == "POST" else route.continue_())
    await field(page).fill("busco às 17h")
    await page.get_by_role("button", name="Enviar").click()
    await expect(tick(page, "busco às 17h")).to_have_accessible_name("Esperando para enviar")
    await page.unroute("**/api/conversa")
    await expect(tick(page, "busco às 17h")).to_have_accessible_name("Enviada")
    await reach(bruno, 1, 0)
    await expect(tick(page, "busco às 17h")).to_have_accessible_name("Entregue")
    await reach(bruno, 1, 1)
    await expect(tick(page, "busco às 17h")).to_have_accessible_name("Lida")
    # The next one starts again, and what Bruno writes has none.
    await field(page).fill("ou às 18h")
    await page.get_by_role("button", name="Enviar").click()
    await expect(tick(page, "ou às 18h")).to_have_accessible_name("Enviada")
    await expect(tick(page, "busco às 17h")).to_have_accessible_name("Lida")
    await write(bruno, "certo", "b")
    await expect(tick(page, "certo")).to_have_count(0)
    # It is there, and nothing says it out loud.
    assert await page.locator("[aria-live] .ticks, [role=status] .ticks, [role=log] .ticks").count() == 0

    # Without a connection the last that was known stays.
    await stored(page)
    await page.route("**/api/conversa**", lambda route: route.abort())
    await page.reload()
    await expect(status(page)).to_have_text("Sem conexão")
    await expect(tick(page, "busco às 17h")).to_have_accessible_name("Lida")


async def test_alone_in_the_casa_a_message_stays_sent_whatever_nheww_does(casa, new_page):
    page = await new_page()
    await enter(page)
    await field(page).fill("@nheww oi")
    await page.get_by_role("button", name="Enviar").click()
    await expect(bubbles(page)).to_have_count(2)
    # Also when somebody who never opened the app has a login by now.
    await casa.identity.set_login("Bruno", PASSWORD)
    await until_far(casa, page, 2, 2)
    await expect(tick(page, "@nheww oi")).to_have_accessible_name("Enviada")


async def test_a_message_is_read_when_it_was_on_the_screen_and_not_before(casa, new_page):
    await casa.identity.set_login("Bruno", PASSWORD)
    his = await new_page()
    await as_bruno(his)
    await said(casa, 1, "um")
    await until_far(casa, his, 1, 1, person=2)
    # Somewhere else in the app, under the Painel, with the app in the background, further up in the conversa.
    await his.get_by_role("link", name="Bruno, sua conta").click()
    await expect(his.get_by_role("heading", name="Sua conta")).to_be_visible()
    await said(casa, 1, "dois")
    await until_far(casa, his, 2, 1, person=2)
    await his.go_back()
    await until_far(casa, his, 2, 2, person=2)
    await his.evaluate("location.hash = '#/painel'")
    await expect(his.locator(".painel")).to_be_visible()
    await said(casa, 1, "três")
    await until_far(casa, his, 3, 2, person=2)
    await his.go_back()
    await until_far(casa, his, 3, 3, person=2)
    await show(his, "hidden")
    await said(casa, 1, *many(4, 40))
    await until_far(casa, his, 40, 3, person=2)
    await show(his, "visible")
    await expect(his.locator(".unread")).to_be_in_viewport()
    for _ in range(250):
        if (await far(casa, 2))[1] > 3:
            break
        await his.wait_for_timeout(20)
    assert 3 < (await far(casa, 2))[1] < 40  # what fits on the screen
    await his.locator("button.newest").click()
    await until_far(casa, his, 40, 40, person=2)


async def test_a_message_under_the_form_is_not_read(casa, bruno, new_page):
    await recorded(casa)
    page = await new_page()
    await enter(page)
    await until_far(casa, page, 1, 1)
    await edit(page)
    await write(bruno, "oi", "b")
    await until_far(casa, page, 2, 1)
    await page.keyboard.press("Escape")
    await until_far(casa, page, 2, 2)


async def test_what_was_read_without_a_connection_is_told_when_it_is_back(casa, bruno, new_page):
    await said(casa, 2, *many(1, 40))
    page = await new_page()
    await enter(page)
    await until_far(casa, page, 40, 40)
    await show(page, "hidden")
    await said(casa, 2, *many(41, 80))
    await until_far(casa, page, 80, 40)
    await page.context.set_offline(True)
    await expect(status(page)).to_have_text("Sem conexão")
    await show(page, "visible")
    await page.locator("button.newest").click()
    await expect(bubbles(page).last).to_be_in_viewport()
    assert await far(casa) == (80, 40)
    await page.context.set_offline(False)
    await until_far(casa, page, 80, 80)


async def test_what_is_read_on_one_device_is_read_on_the_others(casa, bruno, new_page):
    await said(casa, 2, *many(1, 40))
    phone, computer = await new_page(), await new_page(**COMPUTER)
    await enter(phone)
    await enter(computer)
    await until_far(casa, phone, 40, 40)
    await scroll(phone, "0")
    await scroll(computer, "0")
    await said(casa, 2, *many(41, 80))
    await expect(phone.locator("button.newest")).to_have_text("40")
    await computer.locator("button.newest").click()
    await until_far(casa, computer, 80, 80)
    await expect(phone.locator("button.newest")).to_have_text("")
    # A device that was never here begins where the person is.
    await said(casa, 2, *many(81, 130))
    third = await new_page()
    await enter(third)
    await expect(third.locator(".unread")).to_be_in_viewport()
    assert await third.locator(".unread").evaluate("e => e.nextElementSibling.querySelector('.text').textContent") == "mensagem 81"


async def test_reading_a_lot_and_writing_a_lot_ask_little(casa, bruno, new_page):
    page = await new_page()
    await enter(page)
    await until_far(casa, page, 0, 0)
    await page.clock.install()
    asked = []
    page.on("request", lambda request: request.method == "POST" and asked.append((request.url.rpartition("/")[2], request.post_data)))
    # Bruno writes thirty messages in ten seconds; Ana sees them and writes all the while.
    for n in range(1, 31):
        await write(bruno, f"mensagem {n}", str(n))
        await expect(bubbles(page)).to_have_count(n)
        await field(page).press("a")
        await page.clock.run_for(333)
    await page.clock.run_for(3000)
    await until_far(casa, page, 30, 30)
    told = [what for what, _ in asked]
    assert 3 <= told.count("reached") <= 8 and 1 <= told.count("doing") <= 4, told
    assert {body for what, body in asked if what == "doing"} == {'{"what":"writing"}'}
    # And nothing more once all is told.
    asked.clear()
    await page.clock.run_for(20_000)
    assert asked == []


# --- "digitando…" ---------------------------------------------------------------------------------


async def test_who_is_writing_is_seen_at_the_top_until_they_stop(casa, new_page):
    await casa.identity.set_login("Bruno", PASSWORD)
    page, his = await new_page(), await new_page(**COMPUTER)
    await enter(page)
    await as_bruno(his)
    await expect(status(page)).to_have_text("Ana e Bruno")
    await field(his).press("o")
    await expect(status(page)).to_have_text("Bruno está digitando…")
    await expect(status(his)).to_have_text("Ana e Bruno")  # one's own is no news
    casa.store.news.working(1, True)
    await expect(status(page)).to_have_text("Bruno e nheww estão digitando…")
    casa.store.news.working(1, False)
    # He stops, or his phone is gone: nothing more is heard.
    casa.pass_time(seconds=6)
    casa.store.news.tell()
    await expect(status(page)).to_have_text("Ana e Bruno")
    # Again, and this time it is sent.
    await field(page).press("x")
    await expect(status(his)).to_have_text("Ana está digitando…")
    await field(page).fill("oi")
    await page.get_by_role("button", name="Enviar").click()
    await expect(bubbles(his)).to_have_text(["oi"])
    await expect(status(his)).to_have_text("Ana e Bruno")
    # The next one is seen at once, however soon it comes.
    await field(page).press("y")
    await expect(status(his)).to_have_text("Ana está digitando…")


# --- how it looks ---------------------------------------------------------------------------------


@pytest.mark.parametrize("scheme", ["light", "dark"])
@pytest.mark.parametrize("screen", [PHONE, COMPUTER], ids=["phone", "computer"])
async def test_ticks_are_accessible(casa, bruno, new_page, screen, scheme):
    await said(casa, 1, "você busca na escola hoje?")
    await said(casa, 2, "busco sim, 17h 👍🏽")
    await said(casa, 1, "ótimo", "paguei 45 no almoço no Sabor Mineiro 🍲", "e a luz venceu ontem")
    page = await new_page(**screen, color_scheme=scheme)
    await enter(page)
    await reach(bruno, 4, 3)
    await expect(tick(page, "ótimo")).to_have_accessible_name("Lida")
    await page.route("**/api/conversa", lambda route: route.abort() if route.request.method == "POST" else route.continue_())
    await field(page).fill("vou pagar agora")
    await page.get_by_role("button", name="Enviar").click()
    names = [await tick(page, text).get_attribute("aria-label") for text in ("ótimo", "paguei 45 no almoço no Sabor Mineiro 🍲", "e a luz venceu ontem", "vou pagar agora")]
    assert names == ["Lida", "Entregue", "Enviada", "Esperando para enviar"]
    await bruno.post("/api/conversa/doing", json={"what": "writing"})
    casa.store.news.working(1, True)
    await expect(status(page)).to_have_text("Bruno e nheww estão digitando…")
    await page.evaluate(AXE.read_text(encoding="utf-8"))
    found = await page.evaluate("axe.run()")
    assert [(v["id"], [n["html"] for n in v["nodes"]]) for v in found["violations"]] == []
    if SHOTS:
        await page.screenshot(path=f"{SHOTS}/{screen['viewport']['width']}-{scheme}.png")
    await page.set_viewport_size({"width": 320, "height": 568})
    assert await page.evaluate("Math.max(document.documentElement.scrollWidth, document.querySelector('.messages').scrollWidth)") == 320
    if SHOTS:
        await page.screenshot(path=f"{SHOTS}/320-{scheme}.png")
