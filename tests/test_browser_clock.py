"""The app on the casa's clock (#45), on devices whose own is another: in a real browser, like
test_browser.py. The casa of the tests is in America/Sao_Paulo, three hours behind UTC."""

# ruff: noqa: F811 - pytest's fixtures are imported, and then asked for by name

from __future__ import annotations

import re
from datetime import date, datetime, timedelta

import pytest
from playwright.async_api import Page, expect

from tests.helpers import excluded, say, use
from tests.test_browser import (  # noqa: F401
    AXE,
    COMPUTER,
    PHONE,
    SHOTS,
    bruno,
    casa,
    chromium,
    dev,
    enter,
    go,
    line,
    llm,
    new_page,
    open_line,
    playwright,
    recorded,
    said,
    scroll,
    stored,
    told,
    top,
)
from tests.test_browser_cotas import made, row, top
from tests.test_browser_fixos import RENT, fixo
from tests.test_browser_list import begun, fill, save
from tests.test_installed import installed, opened_again
from tests.test_painel_page import opened

pytestmark = pytest.mark.browser

# A device ahead of the casa and one behind it, each at a moment when its own day is another one.
AHEAD = "Asia/Tokyo", "2026-12-01T20:15:00Z"  # 17:15 of the 1st in the casa, 05:15 of the 2nd there
BEHIND = "America/Los_Angeles", "2026-12-01T06:15:00Z"  # 03:15 of the 1st in the casa, 22:15 of 30/11 there
FAR = pytest.mark.parametrize(("zone", "moment"), [AHEAD, BEHIND], ids=["ahead", "behind"])


async def far_away(casa, new_page, zone: str, moment: str, screen: dict = PHONE, **options) -> Page:
    """The app at a moment, not logged in yet, on a device that is on another day than the casa."""
    casa.now = datetime.fromisoformat(moment)
    page = await new_page(**screen, timezone_id=zone, **options)
    await page.clock.install(time=casa.now)
    assert await page.evaluate("new Date().getDate()") != casa.now.astimezone(casa.db.tz).day
    return page


def meta(page: Page, name: str = "Sabor Mineiro"):
    return line(page, name).locator(".meta")


# --- hours and days ---------------------------------------------------------------------------------


@FAR
async def test_messages_have_the_hours_and_days_of_the_casa_which_turn_at_its_midnight(casa, new_page, zone, moment):
    for at, text in (("2026-11-29T15:00:00Z", "antes"), ("2026-12-01T02:59:00Z", "ontem à noite"), ("2026-12-01T03:00:00Z", "hoje")):
        casa.now = datetime.fromisoformat(at)
        await said(casa, 1, text)
    page = await far_away(casa, new_page, zone, moment)
    await enter(page)
    days = page.locator(".day")
    await expect(days).to_have_text(["29 de novembro", "Ontem", "Hoje"])
    await expect(page.locator(".message time")).to_have_text(["12:00", "23:59", "00:00"])
    # The app stays open: past the midnight of the device nothing changes, and past the casa's it does.
    now = await page.evaluate("Date.now()")
    midnight = datetime.fromisoformat("2026-12-02T03:00:00Z").timestamp() * 1000
    casa.now = datetime.fromisoformat("2026-12-02T02:59:00Z")
    await page.clock.fast_forward(int(midnight - now - 60_000))
    await expect(days).to_have_text(["29 de novembro", "Ontem", "Hoje"])
    casa.pass_time(minutes=2)
    await page.clock.fast_forward(120_000)
    await expect(days).to_have_text(["29 de novembro", "30 de novembro", "Ontem"])


@FAR
async def test_everything_else_with_a_day_or_an_hour_is_the_casas_too(casa, llm, bruno, new_page, zone, moment):
    casa.now = datetime.fromisoformat(moment)
    hour = casa.now.astimezone(casa.db.tz).strftime("%H:%M")
    number = await recorded(casa)
    await told(casa, llm)

    page = await far_away(casa, new_page, zone, moment)
    await enter(page)
    item = await open_line(page)
    await expect(item.locator("dl")).to_contain_text("Data1º de dezembro de 2026")
    await expect(item.locator("dl")).to_contain_text(f"Registrado por Ana01/12/2026, {hour}")
    await casa.store.update_transaction(number, {"amount": 54})
    await expect(item.get_by_role("list", name="Histórico").locator("time")).to_have_text(f"01/12/2026, {hour}")
    await line(page, "Ronalda").get_by_role("button", expanded=False).click()
    await expect(line(page, "Ronalda").locator("dl")).to_contain_text("Data1º de dezembro de 2026")

    # What was excluded can come back until a day of the casa.
    await item.get_by_role("button", name="Excluir").click()
    await item.get_by_role("alertdialog").get_by_role("button", name="Excluir").click()
    await expect(item).to_contain_text("Dá para restaurar até 31 de dezembro de 2026.")
    assert (await bruno.get(f"/api/entries/{number}")).json()["restorable_until"] == "2026-12-31"

    await go(page, "Sua conta")
    await casa.logged_in("Ana")
    await page.reload()
    await expect(page.get_by_role("list", name="Aparelhos conectados")).to_contain_text(f"Último uso em 01/12/2026, {hour}")


# --- how the clock gets to the device ------------------------------------------------------------------


async def test_without_internet_what_was_kept_is_on_the_casas_clock(casa, new_page):
    zone, moment = AHEAD
    casa.now = datetime.fromisoformat(moment)
    await said(casa, 1, "oi")
    page = await far_away(casa, new_page, zone, moment)
    await enter(page)
    await expect(page.locator(".message time")).to_have_text("17:15")
    await page.get_by_role("link", name="Gastos em").click()
    await expect(page.get_by_role("heading", name="Dezembro")).to_be_visible()
    await installed(page)
    await stored(page)
    await casa.stop()
    page = await opened_again(page)
    await expect(page.locator(".message time")).to_have_text("17:15")
    await page.goto(f"{casa.site}/#/painel")
    await expect(page.get_by_text(re.compile("Valores de 01/12/2026, 17:1[5-9]"))).to_be_visible()
    await casa.start()


async def test_a_device_that_kept_things_before_it_knew_the_clock_learns_it_when_it_connects(casa, new_page):
    """Until then its own clock is all it has, as in the version before."""
    zone, moment = AHEAD
    casa.now = datetime.fromisoformat(moment)
    await said(casa, 1, "oi")
    page = await far_away(casa, new_page, zone, moment)
    await enter(page)
    await installed(page)
    await stored(page)
    # As the version before left it.
    await page.evaluate("""() => new Promise(done => {
        const asked = indexedDB.open('nheww');
        asked.onsuccess = () => {
            const all = asked.result.transaction('kept', 'readwrite'), kept = all.objectStore('kept');
            kept.delete('timezone');
            const last = kept.get('last');
            last.onsuccess = () => {
                for (const item of last.result.items) delete item.message_at;
                kept.put(last.result, 'last');
            };
            all.oncomplete = () => { asked.result.close(); done(); };
        };
    })""")
    await casa.stop()
    page = await opened_again(page)
    await expect(page.locator(".message time")).to_have_text("05:15")
    await casa.start()
    await expect(page.locator(".message time")).to_have_text("17:15", timeout=15_000)


@pytest.mark.parametrize("place", ["conversa", "conta"])
async def test_another_clock_reaches_the_apps_that_are_open(casa, bruno, new_page, place):
    zone, moment = AHEAD
    casa.now = datetime.fromisoformat(moment)
    await said(casa, 1, "oi")
    await casa.logged_in("Ana")
    page = await far_away(casa, new_page, zone, moment)
    await enter(page)
    shown = page.locator(".message time")
    if place == "conta":
        await go(page, "Sua conta")
        shown = page.get_by_text("Último uso em")
    await expect(shown).to_contain_text("17:15")
    casa.timezone = "America/Manaus"
    await casa.restart()
    await expect(shown).to_contain_text("16:15", timeout=15_000)
    # And it is what the device opens with from then on, also without internet.
    await installed(page)
    await stored(page)
    await casa.stop()
    page = await opened_again(page)
    await page.goto(f"{casa.site}/#")
    await expect(page.locator(".message time")).to_have_text("16:15")
    await casa.start()


# --- a device whose clock is wrong -----------------------------------------------------------------------

WRONG = pytest.mark.parametrize("wrong", [timedelta(days=-365), timedelta(hours=-20), timedelta(days=1), timedelta(days=365)], ids=["a year behind", "hours behind", "a day ahead", "a year ahead"])


async def wrong_clock(casa, new_page, wrong: timedelta) -> Page:
    """The conversa on it at 17:15 of the 1st, with a message and a lançamento of each of two days."""
    casa.now = datetime.fromisoformat("2026-12-01T20:15:00Z")
    for days in (1, 0):
        casa.now -= timedelta(days=days)
        await said(casa, 1, "oi")
        casa.now += timedelta(days=days)
    await recorded(casa)
    await recorded(casa, **days_ago(casa, 1))
    page = await new_page(**PHONE)
    await page.clock.install(time=casa.now + wrong)
    await enter(page)
    await shows(page, ["Ontem", "Hoje"], ["", "ontem · "])
    return page


async def shows(page: Page, days: list[str], lines: list[str]) -> None:
    await expect(page.locator(".conversa .day")).to_have_text(days)
    await expect(page.locator(".conversa .entry .meta")).to_have_text([f"{day}Restaurantes · Pix · Ana" for day in lines])


async def later(casa, page: Page, hours: int) -> None:
    casa.pass_time(hours=hours)
    await page.clock.fast_forward(hours * 3_600_000)


@WRONG
async def test_a_device_with_a_wrong_clock_has_the_days_of_the_casa(casa, new_page, wrong):
    page = await wrong_clock(casa, new_page, wrong)
    await later(casa, page, 6)
    await shows(page, ["Ontem", "Hoje"], ["", "ontem · "])
    await later(casa, page, 1)  # 00:15 of the 2nd
    await shows(page, ["30 de novembro", "Ontem"], ["", "segunda · "])


@WRONG
async def test_without_internet_its_days_go_on_from_what_the_program_told(casa, new_page, wrong):
    page = await wrong_clock(casa, new_page, wrong)
    await page.context.set_offline(True)
    await expect(page.get_by_text("Sem conexão")).to_be_visible()
    await shows(page, ["Ontem", "Hoje"], ["", "ontem · "])
    await later(casa, page, 6)
    await shows(page, ["Ontem", "Hoje"], ["", "ontem · "])
    await later(casa, page, 1)
    await shows(page, ["30 de novembro", "Ontem"], ["", "segunda · "])
    # What is written meanwhile is under the day and hour that it is, before and after it goes.
    await page.get_by_role("textbox", name="Mensagem").fill("boa noite")
    await page.get_by_role("button", name="Enviar").click()
    for offline in (True, False):
        await page.context.set_offline(offline)
        await expect(page.get_by_role("img", name="Esperando para enviar")).to_have_count(int(offline))
        await expect(page.locator(".conversa .day")).to_have_text(["30 de novembro", "Ontem", "Hoje"])
        await expect(page.locator(".message time").last).to_have_text("00:15")


@WRONG
async def test_the_figures_of_the_painel_say_when_they_are_from_by_the_clock_of_the_casa(casa, new_page, wrong):
    page = await wrong_clock(casa, new_page, wrong)
    await expect(top(page)).to_contain_text("Gastos em dezembro")
    await page.context.set_offline(True)
    await expect(page.get_by_text("Sem conexão")).to_be_visible()
    await top(page).click()
    await expect(page.get_by_text(re.compile("Valores de 01/12/2026, 17:1[4-9]"))).to_be_visible()


@WRONG
async def test_opened_without_internet_its_days_go_on_from_what_was_kept(casa, new_page, wrong):
    page = await wrong_clock(casa, new_page, wrong)
    await installed(page)
    await stored(page)
    await casa.stop()
    page = await opened_again(page)
    await expect(page.get_by_text("Sem conexão")).to_be_visible()
    await shows(page, ["Ontem", "Hoje"], ["", "ontem · "])
    await later(casa, page, 7)
    page = await opened_again(page)
    await shows(page, ["30 de novembro", "Ontem"], ["", "segunda · "])
    await casa.start()


# --- the line of a lançamento of another day -------------------------------------------------------------


def days_ago(casa, days: float) -> dict:
    return {"occurred_at": casa.now - timedelta(days=days), "counterparty": f"Loja {days}"}


async def test_a_line_says_its_day_when_it_is_not_the_one_of_its_message(casa, new_page):
    casa.now = datetime.fromisoformat("2026-12-01T15:00:00Z")  # a Tuesday
    for days in (0, 1, 2, 6, 7, 400, -1, -45):
        await recorded(casa, **days_ago(casa, days))
    page = await new_page(**PHONE)
    await page.clock.install(time=casa.now)
    await enter(page)
    said_of = {
        0: "", 1: "ontem · ", 2: "domingo · ", 6: "quarta · ", 7: "24 de novembro · ", 400: "27 de outubro de 2025 · ",
        -1: "amanhã · ", -45: "15 de janeiro de 2027 · ",
    }
    metas = page.locator(".entry .meta")
    await expect(metas).to_have_text([f"{day}Restaurantes · Pix · Ana" for day in said_of.values()])
    await expect(line(page, "Loja 1").first.get_by_role("button").first).to_have_accessible_name("Registrado Loja 1 ontem · Restaurantes · Pix · Ana R$ 45,00")

    # Read on another day the words are others, and still true.
    casa.pass_time(days=1)
    await page.clock.fast_forward("24:00:00")
    said_of |= {1: "segunda · ", 6: "25 de novembro · ", -1: "hoje · "}
    await expect(metas).to_have_text([f"{day}Restaurantes · Pix · Ana" for day in said_of.values()])
    casa.pass_time(days=1)
    await page.clock.fast_forward("24:00:00")
    said_of |= {-1: "ontem · "}
    await expect(metas).to_have_text([f"{day}Restaurantes · Pix · Ana" for day in said_of.values()])


@FAR
async def test_the_day_of_a_line_is_compared_on_the_casas_clock(casa, new_page, zone, moment):
    casa.now = datetime.fromisoformat(moment)
    await recorded(casa)
    await recorded(casa, **days_ago(casa, 1))
    page = await far_away(casa, new_page, zone, moment)
    await enter(page)
    await expect(page.locator(".entry .meta")).to_have_text(["Restaurantes · Pix · Ana", "ontem · Restaurantes · Pix · Ana"])


async def test_correcting_the_day_changes_what_the_line_says(casa, new_page):
    casa.now = datetime.fromisoformat("2026-12-01T15:00:00Z")
    number = await recorded(casa)
    page = await new_page(**PHONE)
    await page.clock.install(time=casa.now)
    await enter(page)
    await expect(meta(page)).to_have_text("Restaurantes · Pix · Ana")
    await casa.store.update_transaction(number, {}, day=date(2026, 11, 30), by=1)
    await expect(meta(page)).to_have_text("ontem · Restaurantes · Pix · Ana · atualizado")
    # Among the figures it is under its day already.
    await page.get_by_role("link", name="Gastos em").click()
    await page.get_by_role("button", name="Novembro de 2026").click()
    await page.get_by_role("link", name="Saiu R$ 45,00").click()
    await expect(page.locator(".painel .day")).to_have_text("30 de novembro")
    await expect(page.locator(".painel .entry .meta")).to_have_text("Restaurantes · Pix · atualizado")


async def test_what_is_announced_says_the_day_as_the_line_does(casa, bruno, new_page):
    casa.now = datetime.fromisoformat("2026-12-01T15:00:00Z")
    page = await new_page(**PHONE)
    await page.clock.install(time=casa.now)
    await enter(page)
    await recorded(casa, person=2, **days_ago(casa, 1))
    await expect(page.get_by_role("log")).to_have_text("Lançamento registrado: Loja 1, ontem, R$ 45,00, Restaurantes")


async def test_a_pending_line_says_its_day_until_and_after_it_is_recorded(casa, llm, bruno, new_page):
    casa.now = datetime.fromisoformat("2026-12-01T15:00:00Z")
    page = await new_page(**PHONE)
    await page.clock.install(time=casa.now)
    await enter(page)
    known = {"kind": "expense", "amount": 150, "counterparty": "Ronalda", "method": "pix", "date": "2026-11-28"}
    await told(casa, llm, "sábado fiz um pix de 150 pra Ronalda", ("ask_question", {"question": "Foi referente a quê?", "options": ["Diarista"], "entry": known}))
    await expect(meta(page, "Ronalda")).to_have_text("sábado · ainda não registrado")
    await expect(page.get_by_role("log")).to_contain_text("Ronalda, sábado, R$ 150,00, ainda não registrado.")
    llm.queue(use(("record_transaction", known | {"description": "Faxina", "category": "Diarista"})), say("-"))
    await line(page, "Ronalda").get_by_role("button", name="Diarista").click()
    await expect(meta(page, "Ronalda")).to_have_text("sábado · Diarista · Pix · Bruno")


@pytest.mark.parametrize("scheme", ["light", "dark"])
@pytest.mark.parametrize("screen", [PHONE, COMPUTER], ids=["phone", "computer"])
async def test_lines_with_their_day_are_accessible_and_fit(casa, llm, bruno, new_page, screen, scheme):
    casa.now = datetime.fromisoformat("2026-12-01T15:00:00Z")
    known = {"kind": "expense", "amount": 150, "counterparty": "Ronalda", "method": "pix", "date": "2026-11-28"}
    await told(casa, llm, "sábado fiz um pix de 150 pra Ronalda", ("ask_question", {"question": "Foi referente a quê?", "options": ["Diarista"], "entry": known}))
    await said(casa, 1, "ontem 45 no Sabor Mineiro, e a geladeira que comprei em outubro")
    await recorded(casa, occurred_at=casa.now - timedelta(days=1))
    await recorded(casa, occurred_at=datetime.fromisoformat("2025-10-10T15:00:00Z"), counterparty="Loja Azul de Eletrodomésticos", category="Casa", method="credit_card", amount=3000, installments=10)
    await recorded(casa, kind="refund", occurred_at=casa.now - timedelta(days=3), counterparty="Loja Nova", category="Roupas", amount=200, done="atualizado")
    gone = await recorded(casa, occurred_at=casa.now - timedelta(days=9), counterparty="Posto Sul", category="Transporte")
    await excluded(casa.store, gone)
    await recorded(casa, counterparty="Mercado Bom Cesto", category="Mercado")
    page = await new_page(**screen, color_scheme=scheme)
    await page.clock.install(time=casa.now)
    await enter(page)
    await expect(meta(page, "Loja Azul")).to_have_text("10 de outubro de 2025 · Casa · Crédito em 10x de R$ 300,00 · Ana")
    await expect(meta(page, "Loja Nova")).to_have_text("sábado · Estorno · Roupas · Pix · Ana · atualizado")
    await expect(meta(page, "Posto Sul")).to_have_text("22 de novembro · Transporte · Pix · Ana")
    await page.evaluate(AXE.read_text(encoding="utf-8"))
    found = await page.evaluate("axe.run()")
    assert [(v["id"], [n["html"] for n in v["nodes"]]) for v in found["violations"]] == []
    name = f"{'phone' if screen is PHONE else 'computer'}-{scheme}"
    if SHOTS:
        await page.screenshot(path=f"{SHOTS}/lines-{name}.png")
    await page.set_viewport_size({"width": 320, "height": 568})
    assert await page.evaluate("Math.max(document.documentElement.scrollWidth, document.querySelector('.messages').scrollWidth)") == 320
    if SHOTS and screen is PHONE:
        await scroll(page, "150")
        await page.wait_for_timeout(100)
        await page.screenshot(path=f"{SHOTS}/lines-narrow-{scheme}.png")


async def test_without_internet_a_previsto_is_late_by_the_day_of_the_casa(casa, new_page):
    """It is due on the 5th in the casa. In Tokyo that day ends twelve hours earlier."""
    fixo(casa, RENT)
    casa.pass_time(days=4)
    await casa.tick()
    page = await far_away(casa, new_page, "Asia/Tokyo", "2026-12-05T20:15:00Z")
    await enter(page)
    rent = page.locator(".conversa .message").filter(has_text="Aluguel")
    await expect(rent).to_contain_text("Previsto para hoje")
    await page.context.set_offline(True)
    await casa.stop()
    await expect(page.get_by_text("Sem conexão")).to_be_visible()
    await expect(rent).to_contain_text("Previsto para hoje")
    await page.clock.fast_forward("08:00:00")  # past midnight in the casa
    await expect(rent).to_contain_text("Atrasado: era para o dia 5")
    await casa.start()


@FAR
async def test_the_form_begins_with_the_day_of_the_casa_and_the_list_has_its_days(casa, bruno, new_page, zone, moment):
    page = await far_away(casa, new_page, zone, moment)
    await opened(page)
    for day, amount in (("2026-12-01", "45"), ("2026-11-30", "80")):
        form = await begun(page)
        await expect(form.get_by_label("Data")).to_have_value("2026-12-01")
        await fill(form, amount)
        await form.get_by_label("Data").fill(day)
        await save(form).click()
        await expect(form).to_have_count(0)
    await page.locator("header").get_by_role("link", name="Buscar lançamentos").click()
    await expect(page.locator(".painel .day")).to_have_text(["1º de dezembro", "30 de novembro"])
    await page.get_by_role("button", name="Filtros").click()
    await expect(page.get_by_label("Período").locator("option").nth(1)).to_have_text("Dezembro de 2026")
    await page.goto(f"{casa.site}/#")
    await expect(page.locator(".conversa .entry .meta")).to_have_text(["Restaurantes · Ana", "ontem · Restaurantes · Ana"])
    # Said when it is likely to be the same one again.
    await page.goto(f"{casa.site}/#/painel")
    form = await begun(page)
    await fill(form)
    await save(form).click()
    await expect(form.locator(".alike li").first).to_contain_text("1º de dezembro de 2026")


@FAR
async def test_the_cotas_are_of_the_month_of_the_casa(casa, bruno, new_page, zone, moment):
    page = await far_away(casa, new_page, zone, moment)
    await made(casa, 900, "Restaurantes")
    await enter(page)
    await expect(top(page)).to_have_accessible_name("Cotas de dezembro R$ 0,00 de R$ 900")
    first = re.compile(r"left: 3\.2%")  # the first of 31 days
    await expect(top(page).locator(".today")).to_have_attribute("style", first)
    await top(page).click()
    await expect(row(page, "Restaurantes").locator(".today")).to_have_attribute("style", first)
    await page.get_by_role("button", name="Nova cota").click()
    await expect(page.get_by_role("dialog", name="Nova cota")).to_contain_text("Vale de dezembro em diante.")
