"""Holding a message (#37) in a real browser: the menu, reactions, copying and deleting. Ana's page,
with Bruno's phone over HTTP. The rules are in test_reactions.py and test_deletion.py."""

# ruff: noqa: F811 - pytest's fixtures are imported, and then asked for by name

from __future__ import annotations

import asyncio
import re

import pytest
from playwright.async_api import Page, expect

from nheww.models import Inbound
from tests.helpers import say, use
from tests.phones import write
from tests.pictures import receipt
from tests.sounds import wav
from tests.test_browser import (  # noqa: F401
    COMPUTER,
    PHONE,
    SHOTS,
    Finger,
    accessible,
    bruno,
    bubble,
    bubbles,
    casa,
    chromium,
    dev,
    enter,
    field,
    llm,
    many,
    new_page,
    playwright,
    quote,
    recorded,
    replying,
    said,
    scroll,
)
from tests.test_files import send
from tests.test_reactions import react

pytestmark = pytest.mark.browser

LUNCH = {"kind": "expense", "amount": 45, "description": "Almoço", "counterparty": "Sabor Mineiro", "category": "Restaurantes", "method": "pix"}


def menu(page: Page):
    return page.get_by_role("dialog", name=re.compile("^Opções d[ao] (mensagem|lançamento)$"))


def action(page: Page, name: str):
    return menu(page).get_by_role("button", name=name, exact=True)


async def hold(page: Page, on) -> None:
    await expect(page.locator("dialog")).to_have_count(0)
    finger = Finger(page)
    await finger.down(on)
    await expect(menu(page)).to_be_visible()
    await finger.up()
    await page.wait_for_timeout(350)  # letting go presses nothing for this long


def pill(page: Page):
    return page.locator(".pill")


# --- opening it -----------------------------------------------------------------------------------


async def test_holding_a_message_opens_the_menu_and_letting_go_presses_nothing(casa, bruno, new_page):
    await said(casa, 2, *many(1, 3), "busco sim, 17h")
    page = await new_page()
    await enter(page)
    finger, message = Finger(page), bubble(page, "busco sim, 17h")
    await finger.down(message)
    await expect(menu(page)).to_be_visible()
    await finger.up()
    await page.wait_for_timeout(100)
    # Still there, with the message, and the finger did nothing.
    await expect(menu(page).locator(".bubble")).to_have_text("busco sim, 17h")
    assert await menu(page).get_by_role("button").evaluate_all("all => all.map(e => e.getAttribute('aria-label') ?? e.textContent)") == [
        "Reagir com 👍", "Reagir com ❤️", "Reagir com 😂", "Reagir com 😮", "Reagir com 😢", "Reagir com 🙏", "Responder", "Copiar", "Fechar as opções",
    ]  # fmt: skip
    await page.wait_for_timeout(300)
    await page.touchscreen.tap(20, 20)
    await expect(page.locator("dialog")).to_have_count(0)
    # On the page nothing is selected by a finger; in the menu words are.
    selects = "e => getComputedStyle(e).userSelect"
    assert await message.evaluate(selects) == "none"
    await hold(page, message)
    assert await menu(page).locator(".bubble").evaluate(selects) == "text"
    await action(page, "Responder").tap()
    await expect(replying(page)).to_contain_text("Bruno busco sim, 17h")
    await expect(field(page)).to_be_focused()


async def test_a_letting_go_on_the_emojis_does_not_react(casa, bruno, new_page):
    """The row lies right where the finger is, when the message is at the top of the screen."""
    await said(casa, 2, "oi")
    page = await new_page()
    await enter(page)
    finger = Finger(page)
    await finger.down(bubble(page, "oi"))
    await expect(menu(page)).to_be_visible()
    face = await action(page, "Reagir com 👍").bounding_box()
    # As a browser does that sends the press to whatever is under the finger by then.
    await page.evaluate("([x, y]) => document.elementFromPoint(x, y).click()", [face["x"] + 20, face["y"] + 20])
    await finger.up()
    await page.evaluate("([x, y]) => document.elementFromPoint(x, y).click()", [face["x"] + 20, face["y"] + 20])
    await expect(menu(page)).to_be_visible()
    await page.wait_for_timeout(350)
    await action(page, "Reagir com 👍").tap()
    await expect(pill(page)).to_have_text("👍")


async def test_holding_does_not_get_in_the_way_of_scrolling_or_sliding(casa, bruno, new_page):
    await said(casa, 2, *many(1, 40))
    page = await new_page()
    await enter(page)
    await scroll(page, "800")
    finger, message = Finger(page), bubble(page, "mensagem 20")
    await finger.down(message)
    await finger.move(3, 60)
    await page.wait_for_timeout(600)
    await finger.up()
    await expect(menu(page)).to_have_count(0)
    message = bubble(page, "mensagem 21")
    await finger.down(message)
    await finger.move(40)
    await page.wait_for_timeout(600)
    await finger.move(40)
    await finger.up()
    await expect(menu(page)).to_have_count(0)
    await expect(replying(page)).to_contain_text("mensagem 21")


async def test_an_audio_without_words_yet(casa, llm, bruno, new_page):
    llm.perception_error = RuntimeError("down")
    await send(bruno, wav(7))
    await casa.engine.idle()
    page = await new_page()
    await enter(page)
    await hold(page, page.locator(".message .bubble"))
    await expect(menu(page).locator(".bubble")).to_contain_text("Áudio, 0:07")
    await expect(action(page, "Responder")).to_be_visible()
    await expect(action(page, "Copiar")).to_have_count(0)


async def test_editar_on_a_purchase_is_the_whole_purchase(casa, new_page):
    await recorded(casa, amount=3000, counterparty="Loja Azul", category="Casa", method="credit_card", installments=10)
    page = await new_page()
    await enter(page)
    await hold(page, page.locator(".entry .line"))
    await expect(menu(page).locator(".bubble")).to_contain_text("Loja Azul R$ 3.000,00")
    await action(page, "Editar").tap()
    await expect(page.get_by_label("Valor da compra em reais")).to_have_value("3.000,00")


async def test_with_the_mouse_and_with_the_keyboard(casa, bruno, new_page):
    await said(casa, 2, "um", "dois https://example.com/a", "três")
    page = await new_page(**COMPUTER)
    await enter(page)
    # Its own button, which shows with the mouse on the message.
    button = page.get_by_role("button", name="Opções da mensagem de Bruno: um")
    await expect(button).to_have_css("opacity", "0")
    await bubble(page, "um").hover()
    await expect(button).to_have_css("opacity", "1")
    await button.click()
    await expect(menu(page)).to_be_visible()
    await page.keyboard.press("Escape")
    await expect(menu(page)).to_have_count(0)
    await expect(button).to_be_focused()
    # The right button, except on a link and on words that are selected.
    await bubble(page, "três").click(button="right")
    await action(page, "Responder").click()
    await expect(replying(page)).to_contain_text("Bruno três")
    await page.keyboard.press("Escape")
    await page.get_by_role("link", name="https://example.com/a").click(button="right")
    await expect(menu(page)).to_have_count(0)
    # From the field: the last message's buttons, and the arrows between and along them.
    await field(page).focus()
    await page.keyboard.press("Shift+Tab")
    await expect(page.get_by_role("button", name="Responder a Bruno: três")).to_be_focused()
    await page.keyboard.press("ArrowLeft")
    await page.keyboard.press("ArrowLeft")
    await expect(page.get_by_role("button", name="Opções da mensagem de Bruno: três")).to_be_focused()
    await page.keyboard.press("ArrowUp")
    await page.keyboard.press("ArrowUp")
    await page.keyboard.press("Enter")
    await expect(menu(page).locator(".bubble")).to_have_text("um")
    await expect(action(page, "Responder")).to_be_focused()
    await page.keyboard.press("Enter")
    await expect(replying(page)).to_contain_text("Bruno um")


# --- what it does ---------------------------------------------------------------------------------


async def test_reacting_changing_and_taking_back(casa, bruno, new_page):
    await said(casa, 1, "busca as crianças?")
    page = await new_page()
    await enter(page)
    message = bubble(page, "busca as crianças?")
    await react(bruno, 1, "👍")
    await expect(pill(page)).to_have_text("👍")  # live
    await hold(page, message)
    await action(page, "Reagir com 👍").tap()
    await expect(pill(page)).to_have_text("👍2")
    await hold(page, message)
    await expect(action(page, "Remover a reação 👍")).to_have_attribute("aria-pressed", "true")
    await action(page, "Reagir com 😂").tap()
    await expect(pill(page)).to_have_text("👍😂2")
    # Who reacted.
    await page.get_by_role("button", name="Bruno reagiu com 👍 e você com 😂").tap()
    who = page.get_by_role("dialog", name="Reações")
    await expect(who.get_by_role("listitem")).to_have_text(["👍 Bruno", re.compile("😂 Você")])
    await who.get_by_role("button", name="Remover").tap()
    await expect(pill(page)).to_have_text("👍")
    await react(bruno, 1, None)
    await expect(pill(page)).to_have_count(0)


async def test_any_emoji_by_typing_it(casa, bruno, new_page):
    await said(casa, 2, "oi")
    page = await new_page()
    await enter(page)
    await hold(page, bubble(page, "oi"))
    other = menu(page).get_by_label("Outro emoji")
    await other.fill("a")
    await expect(menu(page).get_by_role("alert")).to_have_text("Digite só um emoji.")
    await expect(other).to_have_value("")
    await other.fill("👩🏽‍👩🏽‍👧🏽‍👦🏽")
    await expect(pill(page)).to_have_text("👩🏽‍👩🏽‍👧🏽‍👦🏽")
    await hold(page, bubble(page, "oi"))
    await action(page, "Remover a reação 👩🏽‍👩🏽‍👧🏽‍👦🏽").tap()
    await expect(pill(page)).to_have_count(0)


async def test_a_reaction_that_does_not_arrive_goes_away_again(casa, bruno, new_page):
    await said(casa, 2, "oi")
    page = await new_page()
    await enter(page)
    await page.route("**/api/conversa/react", lambda route: route.abort())
    await hold(page, bubble(page, "oi"))
    await action(page, "Reagir com 👍").tap()
    await expect(page.get_by_role("alert")).to_contain_text("Não deu para falar com o nheww.")
    await expect(pill(page)).to_have_count(0)


async def test_copying(casa, bruno, new_page):
    await said(casa, 2, "linha um\nlinha dois")
    page = await new_page(**COMPUTER, permissions=["clipboard-read", "clipboard-write"])
    await enter(page)
    await page.locator(".bubble").click(button="right")
    await action(page, "Copiar").click()
    await expect(menu(page)).to_have_count(0)
    assert await page.evaluate("navigator.clipboard.readText()") == "linha um\nlinha dois"


async def test_deleting_ones_own_message_after_a_confirmation(casa, bruno, new_page):
    await said(casa, 1, "a festa é sábado")
    await casa.store.receive(Inbound(2, text="que festa?", reply_to=1))
    page = await new_page()
    await enter(page)
    # Somebody else's has no such action.
    await hold(page, bubble(page, "que festa?"))
    await expect(action(page, "Apagar para todos")).to_have_count(0)
    await page.keyboard.press("Escape")
    await hold(page, bubble(page, "a festa é sábado"))
    await action(page, "Apagar para todos").tap()
    asked = page.get_by_role("alertdialog", name="Apagar esta mensagem para todos?")
    await expect(asked).to_have_accessible_description("Não dá para desfazer.")
    await expect(asked.get_by_role("button", name="Cancelar")).to_be_focused()
    await asked.get_by_role("button", name="Cancelar").tap()
    await expect(bubble(page, "a festa é sábado")).to_have_count(1)
    await hold(page, bubble(page, "a festa é sábado"))
    await action(page, "Apagar para todos").tap()
    await asked.get_by_role("button", name="Apagar").tap()
    gone = bubble(page, "Mensagem apagada")
    await expect(gone).to_have_count(1)
    await expect(quote(page, "que festa?")).to_contain_text("Você Mensagem apagada")
    # There is nothing to do with it any more, and it is not on the device either.
    finger = Finger(page)
    await finger.down(gone)
    await page.wait_for_timeout(600)
    await finger.up()
    await expect(menu(page)).to_have_count(0)
    kept = """new Promise(done => { const open = indexedDB.open('nheww'); open.onsuccess = () => {
        const all = open.result.transaction('kept').objectStore('kept').getAll();
        all.onsuccess = () => done(JSON.stringify(all.result)) } })"""
    async with asyncio.timeout(5):
        while "sábado" in await page.evaluate(kept):
            await page.wait_for_timeout(50)


async def test_the_confirmation_says_that_the_lancamento_stays(casa, llm, bruno, new_page):
    page = await new_page()
    await enter(page)
    llm.queue(use(("record_transaction", LUNCH)), say("-"))
    await field(page).fill("paguei 45 no almoço")
    await page.get_by_role("button", name="Enviar").tap()
    await expect(page.locator(".entry")).to_have_count(1)
    await hold(page, bubble(page, "paguei 45 no almoço"))
    await action(page, "Apagar para todos").tap()
    asked = page.get_by_role("alertdialog")
    await expect(asked).to_have_accessible_description("Não dá para desfazer. O lançamento feito a partir dela continua registrado.")
    await asked.get_by_role("button", name="Apagar").tap()
    await expect(bubble(page, "Mensagem apagada")).to_have_count(1)
    # The line of the lançamento has its own actions, and is never excluded from here.
    await hold(page, page.locator(".line"))
    assert await menu(page).locator(".acts button").all_text_contents() == ["Responder", "Editar"]
    await action(page, "Reagir com 😮").tap()
    await expect(page.locator(".entry .pill")).to_have_text("😮")
    await hold(page, page.locator(".line"))
    await action(page, "Editar").tap()
    await expect(page.get_by_role("dialog", name="Editar lançamento")).to_be_visible()


async def test_a_phone_that_was_offline_drops_its_copy_when_it_comes_back(casa, bruno, new_page):
    casa.llm = None
    place = (await write(bruno, "a festa é sábado", "a")).json()["id"]
    page = await new_page()
    await enter(page)
    await expect(bubble(page, "a festa é sábado")).to_have_count(1)
    await page.context.set_offline(True)
    await expect(page.get_by_text("Sem conexão")).to_be_visible()
    await bruno.post("/api/conversa/delete", json={"place": place})
    await expect(bubble(page, "a festa é sábado")).to_have_count(1)
    await page.context.set_offline(False)
    await expect(bubble(page, "Mensagem apagada")).to_have_count(1)


async def test_the_sending_of_one_that_waits_is_cancelled_also_when_it_had_arrived(casa, bruno, new_page):
    page = await new_page()
    await enter(page)

    async def lose_the_answer(route):
        if route.request.method != "POST":
            return await route.continue_()
        await route.fetch()
        await route.abort()

    # The feed is cut too, or it would tell of it at once.
    await page.route("**/api/conversa/live*", lambda route: route.abort())
    await page.route("**/api/conversa", lose_the_answer)
    await page.context.set_offline(True)
    await page.context.set_offline(False)
    await expect(page.get_by_text(re.compile("Conectando…|Sem conexão"))).to_be_visible()
    await field(page).fill("mandei sem querer")
    await page.get_by_role("button", name="Enviar").tap()
    async with asyncio.timeout(5):
        while not await casa.store.conversa():
            await page.wait_for_timeout(50)
    await hold(page, bubble(page, "mandei sem querer"))
    assert await menu(page).locator(".acts button").all_text_contents() == ["Copiar", "Cancelar envio"]
    await action(page, "Cancelar envio").tap()
    await expect(field(page)).to_have_value("mandei sem querer")
    await expect(bubbles(page)).to_have_count(0)
    await page.unroute("**/api/conversa/live*")
    await page.unroute("**/api/conversa")
    await expect(bubble(page, "Mensagem apagada")).to_have_count(1, timeout=20_000)
    assert [item["text"] for item in await casa.store.conversa()] == [None]


# --- how it looks ---------------------------------------------------------------------------------


@pytest.mark.parametrize("scheme", ["light", "dark"])
@pytest.mark.parametrize("screen", [PHONE, COMPUTER], ids=["phone", "computer"])
async def test_the_menu_and_the_reactions_are_accessible(casa, llm, bruno, new_page, screen, scheme):
    page = await new_page(**screen, color_scheme=scheme)
    await enter(page)

    async def shot(name: str) -> None:
        if SHOTS:
            await page.wait_for_timeout(400)
            await page.screenshot(path=f"{SHOTS}/{name}-{screen['viewport']['width']}-{scheme}.png")

    async def fits() -> None:
        await page.evaluate("document.activeElement.blur()")
        await accessible(page, "Conversa", screen, scheme)

    llm.route('{"kind": "talk"}')
    first = (await write(bruno, "Alguém busca as crianças hoje? A escola fecha às 17h30 e eu só saio às 18h.", "a")).json()["id"]
    await casa.engine.idle()
    llm.queue(use(("record_transaction", LUNCH)), say("-"))
    await field(page).fill("paguei 45 no almoço")
    await page.get_by_role("button", name="Enviar").click()
    await expect(page.locator(".entry")).to_have_count(1)
    llm.queue(use(("stay_quiet", {})))
    photo = (await send(bruno, receipt(), text="olha a nota")).json()["id"]
    await casa.engine.idle()
    llm.route('{"kind": "talk"}')
    wrong = (await write(bruno, "mensagem errada", "z")).json()["id"]
    await casa.engine.idle()
    await bruno.post("/api/conversa/delete", json={"place": wrong})
    await react(bruno, 2, "👍")
    await react(bruno, 3, "😮")
    for place in (first, photo):
        await react(bruno, place, "❤️")
    mine = page.locator('[data-place="2"] .bubble')
    await expect(pill(page)).to_have_count(4)
    assert "errada" not in await page.content()
    await fits()

    async def open_on(what) -> None:
        await what.scroll_into_view_if_needed()
        if screen is PHONE:
            await hold(page, what)
        else:
            await what.click(button="right")

    if screen is PHONE:
        await open_on(mine)
    else:
        await mine.hover()
        await page.locator('[data-place="2"] .react').click()
        await shot("reagir")
        await fits()
    await page.get_by_role("button", name="Reagir com 😂").click()
    await expect(page.locator('[data-place="2"] .pill')).to_have_text("👍😂2")
    await shot("conversa")
    await open_on(page.locator(f'[data-place="{first}"] .bubble'))
    await expect(menu(page)).to_be_visible()
    await shot("menu-de-outra-pessoa")
    await page.keyboard.press("Escape")
    await open_on(page.locator(".entry .line"))
    await shot("menu-lancamento")
    await page.keyboard.press("Escape")
    await open_on(mine)
    await shot("menu-minha")
    await fits()
    await action(page, "Apagar para todos").click()
    await expect(page.get_by_role("alertdialog")).to_be_visible()
    await shot("apagar")
    await fits()
    await page.get_by_role("button", name="Cancelar").click()
    await page.locator('[data-place="2"] .reactions').click()
    await expect(page.get_by_role("dialog", name="Reações")).to_be_visible()
    await shot("quem-reagiu")
    await fits()
