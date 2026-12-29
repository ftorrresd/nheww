"""Searching the conversa in a real browser (#54): the list, going to a message and back, and what is said
when there is nothing to show. What is found, and how, is in test_search.py."""

# ruff: noqa: F811 - pytest's fixtures are imported, and then asked for by name

from __future__ import annotations

import asyncio
import re

import pytest
from playwright.async_api import Locator, Page, expect

from nheww.models import Inbound
from tests.helpers import excluded, say, use
from tests.test_browser import (  # noqa: F401
    COMPUTER,
    PHONE,
    accessible,
    bruno,
    bubble,
    casa,
    chromium,
    dev,
    enter,
    field,
    llm,
    many,
    new_page,
    on_screen,
    playwright,
    recorded,
    said,
    stored,
)
from tests.test_browser_look import RECORD, right
from tests.test_painel_page import december, heading  # noqa: F401 - a fixture too
from tests.test_search import sent_file

pytestmark = pytest.mark.browser

SCREENS = pytest.mark.parametrize("screen", [PHONE, COMPUTER], ids=["phone", "computer"])
ASKING = "**/api/conversa/search"
# What is marked in the messages. It is painted over them, and changes nothing in the page.
MARKED = "() => [...(CSS.highlights.get('found') ?? [])].map(String)"


def button(page: Page) -> Locator:
    return page.get_by_role("link", name="Buscar na conversa")


def box(page: Page) -> Locator:
    return page.get_by_role("searchbox", name="Buscar na conversa")


def results(page: Page) -> Locator:
    return page.get_by_role("list", name="Resultados").get_by_role("button")


def status(page: Page) -> Locator:
    return page.locator(".finding").get_by_role("status")


def pane(page: Page) -> Locator:
    return page.get_by_role("region", name="Busca na conversa")


async def marks(page: Page, *words: str) -> None:
    for _ in range(100):
        if (there := await page.evaluate(MARKED)) == list(words):
            return
        await page.evaluate("() => new Promise(requestAnimationFrame)")
    assert there == list(words)


async def look_for(page: Page, words: str, says: str) -> None:
    if not await box(page).count():
        await button(page).click()
    await expect(box(page)).to_be_visible()
    await box(page).fill(words)
    await expect(status(page)).to_have_text(says)


@pytest.fixture
async def talk(casa, bruno):
    """An old message with the word, far from the newest."""
    await said(casa, 2, "a Padaria do Zé abriu", *many(1, 150))
    return casa


# --- the list -------------------------------------------------------------------------------------


@SCREENS
async def test_a_result_leads_to_its_message_however_old_and_back(talk, new_page, screen):
    page = await new_page(**screen)
    await enter(page)
    await expect(bubble(page, "a Padaria do Zé abriu")).to_have_count(0)  # too old to be loaded
    await button(page).click()
    await expect(box(page)).to_be_focused()
    await page.keyboard.type("padária")
    await expect(status(page)).to_have_text("1 resultado")
    await expect(results(page)).to_have_text(re.compile("^Bruno hoje, 12:00 +a Padaria do Zé abriu"))
    await expect(results(page).locator("mark")).to_have_text("Padaria")

    await results(page).click()
    old = bubble(page, "a Padaria do Zé abriu")
    await expect(old).to_be_in_viewport()
    await marks(page, "Padaria")
    if screen is PHONE:
        await expect(box(page)).to_have_count(0)
        await page.get_by_role("link", name="Voltar para a busca").click()
        await expect(results(page)).to_be_focused()
    await expect(box(page)).to_have_value("padária")
    await expect(status(page)).to_have_text("1 resultado")


async def test_back_returns_to_the_same_place_of_the_list_and_then_to_the_conversa(talk, new_page):
    page = await new_page(**PHONE)
    await enter(page)
    await look_for(page, "mensagem", "150 resultados")
    await expect(results(page).first).to_contain_text("mensagem 150")
    for n in (121, 91):  # it scrolls as a person does, and the rounds come
        await results(page).filter(has_text=re.compile(rf"mensagem {n}\b")).scroll_into_view_if_needed()
    one = results(page).filter(has_text=re.compile(r"mensagem 80\b"))
    await one.scroll_into_view_if_needed()
    top = await page.locator(".finding").evaluate("e => e.scrollTop")
    await one.click()
    await expect(bubble(page, "mensagem 80")).to_be_in_viewport()
    await page.go_back()
    await expect(one).to_be_focused()
    assert await page.locator(".finding").evaluate("e => e.scrollTop") == pytest.approx(top, abs=2)
    await expect(box(page)).to_have_value("mensagem")

    await page.get_by_role("link", name="Conversa", exact=True).click()
    await expect(field(page)).to_be_visible()
    await expect(page.locator(".finding")).to_have_count(0)
    await marks(page)
    await button(page).click()
    await expect(box(page)).to_have_value("")  # nothing of it is kept


async def test_closing_it_from_a_message_stays_there_and_leaves_no_search_behind(talk, new_page):
    page = await new_page(**PHONE)
    await enter(page)
    await look_for(page, "padaria", "1 resultado")
    await results(page).click()
    await page.get_by_role("button", name="Fechar a busca").click()
    await expect(page.locator(".month-line")).to_be_visible()
    await expect(bubble(page, "a Padaria do Zé abriu")).to_be_in_viewport()
    await marks(page)
    assert (await page.evaluate("location.hash")) == ""


async def test_the_rounds_come_one_at_a_time_as_one_scrolls(talk, new_page):
    page = await new_page(**PHONE)
    await enter(page)
    asked = []
    page.on("request", lambda one: one.url.endswith("/search") and asked.append(one.post_data_json))
    await look_for(page, "mensagem", "150 resultados")
    await expect(results(page)).to_have_count(30)
    assert len(asked) == 1
    for n in (60, 90):
        await page.locator(".finding").evaluate("e => { e.scrollTop = e.scrollHeight; }")
        await expect(results(page)).to_have_count(n)
    assert [one["before"] is None for one in asked] == [True, False, False]
    # A round that fails says so, leaves the others, and can be asked for again.
    await page.route(ASKING, lambda route: route.fulfill(status=500, body=""))
    await page.locator(".finding").evaluate("e => { e.scrollTop = e.scrollHeight; }")
    await expect(page.get_by_role("alert")).to_be_visible()
    await expect(results(page)).to_have_count(90)
    await page.unroute(ASKING)
    await page.get_by_role("button", name="Tentar de novo").click()
    await expect(results(page)).to_have_count(120)
    await expect(page.get_by_role("alert")).to_have_count(0)


async def test_a_late_answer_never_replaces_a_newer_one(casa, new_page):
    await said(casa, 1, "padaria", "farmácia")
    page = await new_page(**PHONE)
    await enter(page)
    late, held = asyncio.Event(), asyncio.Event()

    async def hold(route) -> None:
        if route.request.post_data_json["words"] == "pad":
            held.set()
            await late.wait()
        await route.continue_()

    await page.route(ASKING, hold)
    await button(page).click()
    await box(page).fill("pad")
    await held.wait()
    await box(page).fill("far")
    await expect(results(page)).to_contain_text("farmácia")
    async with page.expect_response(ASKING):
        late.set()
    await page.evaluate("() => new Promise(done => requestAnimationFrame(() => requestAnimationFrame(done)))")
    await expect(results(page)).to_have_count(1)
    await expect(results(page)).to_contain_text("farmácia")


LUNCH = "paguei 45 no almoço no Sabor Mineiro, pix"


async def lunch(casa, llm, person: int = 1) -> None:
    """Someone tells of a lunch, and nheww records it from that message."""
    llm.queue(use(("record_transaction", RECORD)), say("-"))
    await said(casa, person, LUNCH)
    await casa.engine.drain()


async def test_a_message_and_the_lancamento_it_became_are_one_result(casa, llm, new_page):
    await lunch(casa, llm)
    page = await new_page(**PHONE)
    await enter(page)
    await expect(bubble(page, LUNCH)).to_be_visible()  # the conversa shows both
    await expect(page.locator(".entry")).to_have_count(1)
    for words in ("almoço", "45", "sabor", "paguei restaurantes"):  # the last: a word of each
        await look_for(page, words, "1 resultado")
        await expect(results(page)).to_contain_text(re.compile(r"^Sabor Mineiro R\$\s45,00"))
    await results(page).click()
    await expect(page.locator(".entry")).to_be_in_viewport()
    await page.go_back()
    # What only the message says finds the message, and that is one result too.
    await look_for(page, "paguei", "1 resultado")
    await expect(results(page)).to_have_text(re.compile(f"^Você hoje, 12:00 +{LUNCH}"))


async def test_a_lancamento_shows_its_contraparte_and_amount_and_whether_it_counts(casa, bruno, llm, new_page):
    await lunch(casa, llm, person=2)
    gone = await recorded(casa, counterparty="Café Aurora", amount=8)
    await excluded(casa.store, gone)
    page = await new_page(**PHONE)
    await enter(page)
    await look_for(page, "almoço", "2 resultados")
    await expect(results(page)).to_have_text(
        [re.compile(r"^Café Aurora R\$\s8,00 .*Você, hoje, 12:00, excluído$"), re.compile(r"^Sabor Mineiro R\$\s45,00 .*Bruno, hoje, 12:00$")]
    )
    # The word is not in the line, only in what it opens.
    await results(page).last.click()
    await marks(page, "Almoço")
    await page.go_back()
    await look_for(page, "45", "1 resultado")
    await results(page).click()
    await expect(page.locator(".entry").filter(has_text="Sabor Mineiro")).to_be_in_viewport()
    assert "45" in await page.evaluate(MARKED)


async def test_a_file_is_found_by_what_is_in_it(casa, new_page):
    await sent_file(casa, "conta.pdf", "Vencimento 10/12", lines=["Vencimento 10/12"])
    await sent_file(casa, None, "vencimento: amanhã", kind="image")
    page = await new_page(**PHONE)
    await enter(page)
    await look_for(page, "vencimento", "2 resultados")
    await expect(results(page).first).to_contain_text("Foto")
    await expect(results(page).last).to_contain_text("conta.pdf")


# --- signs, nothing, no connection ----------------------------------------------------------------


async def test_what_is_typed_is_only_text_and_nothing_found_says_the_words(casa, new_page):
    await said(casa, 1, 'pão com 50% de "desconto" <b>hoje</b>', "$1 (um) [dois] a.b\\c")
    page = await new_page(**PHONE)
    await enter(page)
    for words, there in (("50%", "50%"), ('"desc', '"desc'), ("<b>", "<b>"), ("(um", "(um"), ("[dois]", "[dois]"), ("$1", "$1"), ("PAO", "pão")):
        await look_for(page, words, "1 resultado")
        await expect(results(page).locator("mark")).to_have_text(there)
        await results(page).click()
        await marks(page, there)
        await page.go_back()
    await look_for(page, "<img src=x onerror=alert(1)>", "Nada encontrado para “<img src=x onerror=alert(1)>”.Tente outra palavra, ou só o começo dela.")
    await expect(page.locator(".finding img")).to_have_count(0)
    await box(page).fill("   ")
    await expect(status(page)).to_contain_text("Encontre o que vocês escreveram")


SIGNS = "-/.,;:!?'\"()[]{}+*=_@#$%&|\\^~`"


async def test_every_sign_of_a_keyboard_can_be_in_the_words(casa, new_page):
    """Going to the result marks the words with a rule made of them, where a sign could mean something."""
    await said(casa, 1, *[f"antes q{sign}w depois" for sign in SIGNS], "segunda-feira")
    page = await new_page(**PHONE)  # at the end it looks for errors on the page
    await enter(page)
    for words in (*(f"q{sign}w" for sign in SIGNS), "segunda-feira"):
        await look_for(page, words, "1 resultado")
        await expect(results(page).locator("mark")).to_have_text(words)
        await results(page).click()
        await marks(page, words)
        await page.go_back()


async def test_without_a_connection_it_says_so_and_looks_once_there_is_one(casa, new_page):
    await said(casa, 1, "padaria")
    page = await new_page(**PHONE)
    await enter(page)
    await page.context.set_offline(True)
    await button(page).click()
    await box(page).fill("pad")
    await expect(status(page)).to_have_text("Sem conexão. Para buscar, você precisa de internet.")
    await page.context.set_offline(False)
    await expect(status(page)).to_have_text("1 resultado", timeout=15_000)


@SCREENS
async def test_the_words_are_in_no_address_and_no_storage(casa, new_page, screen):
    await said(casa, 1, "padaria")
    page = await new_page(**screen)
    await enter(page)
    addresses = []
    page.on("request", lambda one: addresses.append(one.url))
    await look_for(page, "PadAri", "1 resultado")
    await results(page).click()
    await marks(page, "padari")
    await stored(page)
    kept = await page.evaluate("""async () => {
        const all = [location.href, document.title, JSON.stringify(history.state), JSON.stringify({ ...localStorage }), JSON.stringify({ ...sessionStorage })];
        const base = await new Promise(done => { const asked = indexedDB.open('nheww'); asked.onsuccess = () => done(asked.result); });
        for (const name of base.objectStoreNames)
            all.push(JSON.stringify(await new Promise(done => { const got = base.transaction(name).objectStore(name).getAll(); got.onsuccess = () => done(got.result); })));
        base.close();
        return all.join();
    }""")
    assert "PadAri" not in kept and not any("PadAri" in one for one in addresses)
    # Another start finds the message, and nothing of the search.
    await page.reload()
    await expect(bubble(page, "padaria")).to_be_in_viewport()
    await expect(page.locator(".finding")).to_have_count(0)


# --- beside the conversa --------------------------------------------------------------------------


@pytest.mark.parametrize("shut", [False, True], ids=["open", "closed"])
async def test_it_takes_the_place_of_the_painel_which_comes_back_as_it_was(december, new_page, shut):
    await said(december, 1, "padaria")
    page = await new_page(**COMPUTER)
    await enter(page)
    painel = page.get_by_role("region", name="Painel")
    if shut:
        await painel.get_by_role("button", name="Fechar o Painel").click()
    else:
        await page.get_by_role("button", name="Mês anterior").click()
        await expect(heading(page, "Novembro")).to_be_visible()
    await look_for(page, "padaria", "1 resultado")
    await expect(painel).to_have_count(0)
    await expect(field(page)).to_be_visible()
    await results(page).click()
    await expect(results(page)).to_have_attribute("aria-current", "true")
    await pane(page).get_by_role("button", name="Fechar a busca").click()
    await expect(pane(page)).to_have_count(0)
    await expect(button(page)).to_be_focused()
    if shut:
        await expect(page.locator(".painel")).to_have_count(0)
    else:
        await expect(heading(page, "Novembro")).to_be_visible()
    await page.reload()  # the device keeps what it kept before
    await expect(field(page)).to_be_visible()
    await expect(painel).to_have_count(0 if shut else 1)


async def test_the_line_of_the_month_brings_the_painel_back(december, new_page):
    page = await new_page(**COMPUTER)
    await enter(page)
    await button(page).click()
    await expect(pane(page)).to_be_visible()
    await page.locator(".month-line").click()
    await expect(pane(page)).to_have_count(0)
    await expect(page.get_by_role("region", name="Painel")).to_be_visible()
    await expect(page.locator(".month-line")).to_be_focused()


# --- the keyboard, and every look -----------------------------------------------------------------


@SCREENS
async def test_with_the_keyboard_alone(talk, new_page, screen):
    page = await new_page(**screen)
    await enter(page)
    await button(page).focus()
    await page.keyboard.press("Enter")
    await expect(box(page)).to_be_focused()
    await page.keyboard.type("padaria")
    await expect(status(page)).to_have_text("1 resultado")
    await page.keyboard.press("Tab")
    await expect(results(page)).to_be_focused()
    await page.keyboard.press("Enter")
    await expect(page.locator(".message:focus")).to_contain_text("a Padaria do Zé abriu")
    await page.keyboard.press("Escape")
    await expect(results(page)).to_be_focused()
    await page.keyboard.press("Escape")
    await expect(page.locator(".finding")).to_have_count(0)
    await expect(field(page)).to_be_visible()


@pytest.mark.parametrize("scheme", ["light", "dark"])
@SCREENS
async def test_it_is_accessible_in_light_and_dark(talk, new_page, screen, scheme):
    await recorded(talk)
    page = await new_page(**screen, color_scheme=scheme)
    await enter(page)

    async def check(name: str = "Buscar na conversa") -> None:
        await accessible(page, name, screen, scheme)
        await right(page)

    await button(page).click()
    await check()
    await look_for(page, "sabor", "1 resultado")
    await check()
    await look_for(page, "nenhuma", "Nada encontrado para “nenhuma”.Tente outra palavra, ou só o começo dela.")
    await check()
    await look_for(page, "padaria", "1 resultado")
    await check()
    await results(page).click()
    await marks(page, "Padaria")
    await check("Casa")


@pytest.mark.parametrize("width", [320, 390, 820, 1280])
@pytest.mark.parametrize("letters", [16, 32])
async def test_nothing_is_cut_or_covered_at_any_width(casa, new_page, width, letters):
    await recorded(casa, amount="123456.78", counterparty="Construtora Horizonte Azul e Filhos")
    await casa.store.receive(Inbound(1, text="almoço " + "comprido" * 20))
    page = await new_page(viewport={"width": width, "height": 844})
    browser = await page.context.new_cdp_session(page)
    await browser.send("Page.setFontSizes", {"fontSizes": {"standard": letters, "fixed": 13}})
    await page.reload()
    await enter(page)
    await right(page)
    await look_for(page, "almoço", "2 resultados")
    await right(page)
    said = await status(page).bounding_box()
    top = await page.locator(".finding .top").bounding_box()
    assert said["y"] >= top["y"] + top["height"]  # the bar that stays covers nothing before one scrolls
    await results(page).last.click()
    await right(page)
