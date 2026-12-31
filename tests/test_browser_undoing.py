"""Undoing a conferência in a real browser (#79): what it says before, its page after it, and what the form says of the bank.
What it does to the ledger is in test_undoing.py."""

# ruff: noqa: F811 - pytest's fixtures are imported, and then asked for by name

from __future__ import annotations

import re
from datetime import timedelta

import pytest
from playwright.async_api import Page, expect

from tests.helpers import is_doubt, is_entry, is_new
from tests.test_browser import (  # noqa: F401
    COMPUTER,
    PHONE,
    SHOTS,
    accessible,
    bruno,
    casa,
    chromium,
    dev,
    enter,
    new_page,
    playwright,
)
from tests.test_browser_cartoes import button, december  # noqa: F401
from tests.test_browser_conferencias import NAME, asked, give, item, november, part  # noqa: F401
from tests.test_browser_look import right

pytestmark = pytest.mark.browser

LUNCH, MARKET = 1, 2  # as `november` told them: 45,00 on the 1st, and 312,48 on the 5th
ROWS = [
    ("03", "-45.90", "Compra no débito - SABOR MINEIRO"),
    ("05", "-315.00", "Compra no débito - ESTRELA DO NORTE"),
    ("14", "-64.00", "Compra no débito - LIVRARIA SOL"),
    ("16", "-28.50", "Compra no débito - PAPELARIA AURORA"),
    ("20", "-150.00", "Pix enviado - RONALDA SOUZA"),
]


async def compared(casa, page: Page) -> None:
    """Two are corrected, two added, and one waits. Then somebody corrects one of each."""
    casa.llm.settles = [lambda there: [
        is_entry(there["SABOR MINEIRO"], LUNCH), is_entry(there["ESTRELA DO NORTE"], MARKET),
        is_new(there["LIVRARIA SOL"], "Livraria Sol", "Casa"), is_new(there["PAPELARIA AURORA"], "Papelaria Aurora", "Casa"),
        is_doubt(there["RONALDA SOUZA"], "what_for", counterparty="Ronalda"),
    ]]  # fmt: skip
    await give(casa, page, *ROWS)
    await button(item(page), "Pode conferir").click()
    await expect(item(page)).to_contain_text("2 corrigidos, 2 incluídos, 1 por responder")
    added = casa.db.value("SELECT max(id) FROM transactions")
    await casa.store.update_transaction(MARKET, {"notes": "festa da Bia"}, by=1)
    await casa.store.update_transaction(added, {"amount": "30.00"}, by=1)


async def shot(page: Page, name: str, screen: dict, scheme: str) -> None:
    await right(page)
    if SHOTS:
        size = "phone" if screen is PHONE else "computer"
        await page.wait_for_timeout(200)
        await page.screenshot(path=f"{SHOTS}/undo-{name}-{size}-{scheme}.png", animations="disabled")


@pytest.mark.parametrize("scheme", ["light", "dark"])
@pytest.mark.parametrize("screen", [PHONE, COMPUTER], ids=["phone", "computer"])
async def test_it_is_asked_once_more_and_then_done(november, new_page, screen, scheme):
    page = await new_page(**screen, color_scheme=scheme)
    await enter(page)
    await compared(november, page)
    await item(page).get_by_role("link", name=re.compile("^Ver")).click()
    start = button(page, "Desfazer conferência")
    await expect(start).to_be_visible()
    await shot(page, "before", screen, scheme)
    await start.click()
    asks = page.get_by_role("alertdialog", name="Desfazer a conferência?")
    await expect(asks.get_by_role("listitem")).to_have_text([
        "1 lançamento volta a ser como era.", "1 lançamento que veio do extrato sai.",
        "2 lançamentos ficam como estão, porque alguém mudou depois.", "A movimentação por responder sai também.",
    ])  # fmt: skip
    await expect(button(asks, "Cancelar")).to_be_focused()
    await shot(page, "asks", screen, scheme)
    await accessible(page, NAME, screen, scheme)
    await page.keyboard.press("Escape")
    await expect(asks).to_have_count(0)
    await expect(start).to_be_focused()

    await start.click()
    await button(asks, "Desfazer").click()
    await expect(page.get_by_text("Desfeita por Ana em 12 de dezembro de 2026.")).to_be_visible()
    await expect(page.get_by_role("heading", name=NAME)).to_be_focused()
    await expect(start).to_have_count(0)
    await expect(asked(page)).to_have_count(0)
    stayed = part(page, "Lançamentos que ficaram")
    await expect(stayed.locator(".message")).to_have_count(2)
    await expect(stayed).to_contain_text("Alguém mudou depois da conferência.")
    await shot(page, "after", screen, scheme)
    await accessible(page, NAME, screen, scheme)
    line = stayed.locator(".message").first
    await line.get_by_role("button", expanded=False).click()
    history = line.get_by_role("list", name="Histórico")
    await expect(history).to_contain_text("Conferência desfeita")
    await expect(history).to_contain_text("Este lançamento ficou como estava.")
    await shot(page, "stayed", screen, scheme)

    await page.get_by_role("link", name="Conversa").first.click()
    await expect(item(page)).to_contain_text("Desfeita por Ana.")
    await expect(item(page).get_by_role("button")).to_have_count(0)
    await shot(page, "item", screen, scheme)


@pytest.mark.parametrize("scheme", ["light", "dark"])
@pytest.mark.parametrize("screen", [PHONE, COMPUTER], ids=["phone", "computer"])
async def test_the_form_says_what_came_from_the_extrato(november, new_page, screen, scheme):
    page = await new_page(**screen, color_scheme=scheme)
    await enter(page)
    await compared(november, page)
    await item(page).get_by_role("link", name=re.compile("^Ver")).click()
    line = part(page, "Corrigidos").locator(".message").filter(has_text="45,90")
    await line.get_by_role("button", expanded=False).click()
    await button(line, "Editar").click()
    amount = page.get_by_label("Valor em reais")
    await expect(amount).to_have_accessible_description("Este valor veio do extrato.")
    await shot(page, "form", screen, scheme)
    await accessible(page, NAME, screen, scheme)
    await amount.fill("47,00")
    await button(page, "Salvar").click()
    await expect(line.or_(part(page, "Corrigidos").locator(".message").filter(has_text="47,00")).first).to_be_visible()
    line = part(page, "Corrigidos").locator(".message").filter(has_text="47,00").first
    await expect(line).to_be_visible()
    if await line.get_by_role("button", expanded=False).count():
        await line.get_by_role("button", expanded=False).first.click()
    await button(line, "Editar").click()
    await expect(page.get_by_label("Valor em reais")).to_have_accessible_description("No extrato, o valor é R$ 45,90.")
    await shot(page, "form-changed", screen, scheme)


async def test_what_somebody_else_undid_is_seen_at_once(november, new_page):
    page = await new_page(**PHONE)
    await enter(page)
    await compared(november, page)
    await item(page).get_by_role("link", name=re.compile("^Ver")).click()
    await button(page, "Desfazer conferência").click()
    bruno = await november.logged_in("Bruno")
    assert (await bruno.post("/api/conferencias/1/undo")).status_code == 200
    await expect(page.get_by_text("Desfeita por Bruno em")).to_be_visible()
    await expect(page.get_by_role("alertdialog")).to_have_count(0)


async def test_the_button_says_until_when_and_then_is_gone(november, new_page):
    page = await new_page(**PHONE)
    await enter(page)
    await give(november, page, *ROWS[:1])
    november.llm.settles = [lambda there: [is_entry(there["SABOR MINEIRO"], LUNCH)]]
    await button(item(page), "Pode conferir").click()
    await item(page).get_by_role("link", name=re.compile("^Ver")).click()
    await button(page, "Manter todos").click()  # what was told and is not there: the last thing it asks
    await expect(page.get_by_text("Dá para desfazer até 11 de janeiro de 2027.")).to_be_visible()
    await shot(page, "until", PHONE, "light")
    november.db.run("UPDATE conferencias SET ended_at = ?1", november.now - timedelta(days=40))
    await page.reload()
    await expect(part(page, "Corrigidos").locator(".message")).to_have_count(1)
    await expect(button(page, "Desfazer conferência")).to_have_count(0)
