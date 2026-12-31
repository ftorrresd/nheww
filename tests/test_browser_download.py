""" "Baixar" in the full list, in a real browser (#100). What is in the files is in test_download.py."""

# ruff: noqa: F811 - pytest's fixtures are imported, and then asked for by name

from __future__ import annotations

import csv
import io
from pathlib import Path

import pytest
from playwright.async_api import Locator, Page, expect

from tests.helpers import say, use
from tests.phones import IPHONE, write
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
    llm,
    new_page,
    playwright,
)
from tests.test_browser_list import search, to_the_list
from tests.test_painel import entry
from tests.test_painel_page import amounts, december, heading  # noqa: F401 - a fixture too

pytestmark = pytest.mark.browser

# What tells the app that it was installed on an iPhone, and the sheet of the system, which takes a file or does as it is told.
ON_AN_IPHONE = """
Object.defineProperty(navigator, "standalone", { value: true });
window.refuse = [];
window.took = [];
navigator.share = async ({ files }) => {
  const why = window.refuse.shift();
  if (why) throw new DOMException("", why);
  for (const file of files) window.took.push([file.name, file.type, (await file.text()).slice(0, 40)]);
};
"""


def sheet(page: Page) -> Locator:
    return page.get_by_role("dialog", name="Baixar lançamentos")


def button(page: Page, name: str) -> Locator:
    return sheet(page).get_by_role("button", name=name, exact=True)


async def open_it(page: Page) -> None:
    await page.get_by_role("button", name="Baixar", exact=True).click()
    await expect(sheet(page)).to_be_visible()


@pytest.mark.parametrize("screen", [PHONE, COMPUTER], ids=["phone", "computer"])
async def test_what_the_list_shows_is_downloaded_and_no_address_has_the_words(december, new_page, screen):
    page = await new_page(**screen)
    asked = []
    page.on("request", lambda request: asked.append(request.url))
    await enter(page)
    await page.goto(page.url.split("#")[0] + "#/painel/2026-12/lancamentos")
    await expect(amounts(page)).to_have_count(6)
    await search(page).fill("sabor mineiro")
    await expect(amounts(page)).to_have_count(2)
    await open_it(page)
    await expect(sheet(page).locator("p").first).to_have_text("2 lançamentos · Dezembro, com os filtros da lista.")
    await expect(sheet(page).get_by_role("radio", name="Planilha (XLSX)")).to_be_checked()
    async with page.expect_download() as download:
        await button(page, "Baixar").click()
    saved = await download.value
    assert saved.suggested_filename == "lancamentos-2026-12.xlsx" and Path(await saved.path()).read_bytes()[:2] == b"PK"
    await expect(sheet(page).get_by_role("status")).to_have_text("Pronto. O arquivo está nos downloads deste aparelho.")
    if SHOTS:
        await page.screenshot(path=f"{SHOTS}/downloaded-{page.viewport_size['width']}.png")
    # Another format, with the same list.
    await sheet(page).get_by_role("radio", name="CSV").check()
    async with page.expect_download() as download:
        await button(page, "Baixar").click()
    saved = await download.value
    rows = list(csv.DictReader(io.StringIO(Path(await saved.path()).read_text("utf-8-sig")), delimiter=";"))
    assert saved.suggested_filename == "lancamentos-2026-12.csv"
    assert sorted(row["Efeito no saldo"] for row in rows) == ["-64,90", "-86,50"]
    await button(page, "Fechar").first.click()
    await expect(sheet(page)).to_have_count(0)
    assert not [url for url in asked if "sabor" in url.partition("#")[0].lower()]


async def test_the_installed_app_of_an_iphone_gives_it_to_the_sheet_of_the_system(december, new_page):
    page = await new_page(**{**PHONE, "user_agent": IPHONE})
    await page.add_init_script(ON_AN_IPHONE)
    await page.reload()
    await to_the_list(page)
    await open_it(page)
    await sheet(page).get_by_role("radio", name="JSON").check()
    # It took so long that the touch no longer counts: another one is asked for, and nothing is made again.
    await page.evaluate("window.refuse = ['NotAllowedError', 'AbortError']")
    await button(page, "Baixar").click()
    await expect(sheet(page).get_by_role("status")).to_have_text("O arquivo está pronto.")
    await button(page, "Abrir ou salvar").click()  # and closed without choosing
    await expect(button(page, "Abrir ou salvar")).to_be_enabled()
    await button(page, "Abrir ou salvar").click()
    await expect(sheet(page).get_by_role("status")).to_have_text("Pronto.")
    [(name, type, text)] = await page.evaluate("window.took")
    assert (name, type) == ("lancamentos.json", "application/json") and text.startswith('[\n{"numero": ')


async def test_an_address_opens_it_with_its_filters_after_the_login_and_once(december, new_page):
    page = await new_page(**PHONE)
    await page.goto(page.url.split("#")[0] + "#/painel/2026-12/lancamentos?texto=sabor&baixar=csv")
    await page.reload()
    await expect(page.get_by_label("Login")).to_be_visible()
    await expect(sheet(page)).to_have_count(0)
    await page.get_by_label("Login").fill("Ana")
    await page.get_by_label("Senha").fill("girassol amarelo")
    await page.get_by_role("button", name="Entrar").click()
    await expect(sheet(page).locator("p").first).to_have_text("2 lançamentos · Dezembro, com os filtros da lista.")
    await expect(sheet(page).get_by_role("radio", name="CSV")).to_be_checked()
    async with page.expect_download() as download:
        await button(page, "Baixar").click()
    assert "Sabor Mineiro" in Path(await (await download.value).path()).read_text("utf-8-sig")
    await button(page, "Fechar").first.click()
    assert page.url.endswith("#/painel/2026-12/lancamentos?texto=sabor")
    await page.reload()
    await expect(amounts(page)).to_have_count(2)
    await expect(sheet(page)).to_have_count(0)


async def test_an_address_with_two_categorias_gives_what_is_in_both(december, new_page):
    trip, meals = (await december.store.resolve_category("Viagem"))[0], december.store.find_category("Restaurantes")["id"]
    await december.store.update_transaction(await entry(december, "100", shop="Café Aurora"), {"category_ids": [meals, trip]})
    page = await new_page(**PHONE)
    await enter(page)
    await page.goto(page.url.split("#")[0] + f"#/painel/tudo/lancamentos?categoria={meals}&categoria={trip}&baixar=csv")
    await expect(sheet(page).locator("p").first).to_have_text("1 lançamento · Todo o período, com os filtros da lista.")
    async with page.expect_download() as download:
        await button(page, "Baixar").click()
    [row] = csv.DictReader(io.StringIO(Path(await (await download.value).path()).read_text("utf-8-sig")), delimiter=";")
    assert (row["Contraparte"], row["Categorias"]) == ("Café Aurora", "Restaurantes, Viagem")


async def test_without_a_connection_it_says_so_and_can_be_tried_again(december, new_page):
    page = await new_page(**PHONE)
    await to_the_list(page)
    await open_it(page)
    await page.context.set_offline(True)
    await button(page, "Baixar").click()
    await expect(sheet(page).get_by_role("alert")).to_have_text("Não deu para falar com o nheww. Veja se você está com internet.")
    await page.context.set_offline(False)
    async with page.expect_download() as download:
        await button(page, "Baixar").click()
    assert (await download.value).suggested_filename == "lancamentos.xlsx"


async def test_with_nothing_found_there_is_nothing_to_download(december, new_page):
    page = await new_page(**PHONE)
    await to_the_list(page)
    await search(page).fill("nada disso")
    await expect(page.get_by_text("Nenhum lançamento encontrado.")).to_be_visible()
    await expect(page.get_by_role("button", name="Baixar", exact=True)).to_have_count(0)


async def test_a_link_in_the_conversa_opens_it_with_all_that_was_asked_for(llm, december, bruno, new_page):
    trip, meals = (await december.store.resolve_category("Viagem & Cia"))[0], december.store.find_category("Restaurantes")["id"]
    await december.store.update_transaction(await entry(december, "100", shop="Café & Pão"), {"category_ids": [meals, trip]})
    given = {"period": "2026-12", "format": "csv", "categories": ["Restaurantes", "Viagem & Cia"], "person": "Ana", "method": "pix", "kind": "expense", "text": "café & pão"}
    llm.queue(use(("offer_download", given), ("offer_download", {"period": "all"}), ("offer_download", {"period": "coming", "format": "json"})), say("-"))
    await write(bruno, "@nheww me manda o café da viagem em CSV, e à parte tudo o que já registramos", "manda-0001")
    await december.engine.idle()
    page = await new_page(**PHONE)
    await enter(page)
    links = page.get_by_role("link", name="Baixar lançamentos")
    await expect(links).to_have_count(3)
    await links.first.click()
    await expect(sheet(page).locator("p").first).to_have_text("1 lançamento · Dezembro, com os filtros da lista.")
    await expect(sheet(page).get_by_role("radio", name="CSV")).to_be_checked()
    async with page.expect_download() as download:
        await button(page, "Baixar").click()
    [row] = csv.DictReader(io.StringIO(Path(await (await download.value).path()).read_text("utf-8-sig")), delimiter=";")
    assert row["Contraparte"] == "Café & Pão"
    # The others, without a filter. "Back" leads to the conversa, and the link works again.
    for n, what in ((1, "10 lançamentos · Todo o período. Inclui os dos próximos meses."), (2, "1 lançamento · Próximos meses."), (1, "10 lançamentos · Todo")):
        await button(page, "Cancelar" if n == 2 or what.endswith("Todo") else "Fechar").first.click()
        await page.go_back()
        await links.nth(n).click()
        await expect(sheet(page).locator("p").first).to_contain_text(what)


@pytest.mark.parametrize("scheme", ["light", "dark"])
@pytest.mark.parametrize("screen", [PHONE, COMPUTER], ids=["phone", "computer"])
async def test_the_link_in_the_conversa_is_accessible(llm, december, bruno, new_page, screen, scheme):
    given = {"period": "2026-12", "categories": ["Restaurantes"], "person": "Bruno", "text": "sabor mineiro"}
    llm.queue(use(("offer_download", {})), say("-"), use(("offer_download", given)), say("-"))
    for n, text in enumerate(("@nheww me manda os lançamentos em Excel", "@nheww e só os do Bruno no Sabor Mineiro")):
        await write(bruno, text, f"manda-000{n}")
        await december.engine.idle()
    page = await new_page(**screen, color_scheme=scheme)
    await enter(page)
    await expect(page.get_by_role("link", name="Baixar lançamentos")).to_have_count(2)
    name = f"{'phone' if screen is PHONE else 'computer'}-{scheme}"
    if SHOTS:
        await page.screenshot(path=f"{SHOTS}/link-{name}.png")
    await accessible(page, "Conversa", screen, scheme)


@pytest.mark.parametrize("scheme", ["light", "dark"])
@pytest.mark.parametrize("screen", [PHONE, COMPUTER], ids=["phone", "computer"])
async def test_it_is_accessible(december, new_page, screen, scheme):
    page = await new_page(**screen, color_scheme=scheme)
    await enter(page)
    await page.goto(page.url.split("#")[0] + "#/painel/tudo/lancamentos")
    await expect(amounts(page)).to_have_count(9)
    name = f"{'phone' if screen is PHONE else 'computer'}-{scheme}"
    if SHOTS:
        await page.screenshot(path=f"{SHOTS}/list-{name}.png")
    await open_it(page)
    if SHOTS:
        await page.screenshot(path=f"{SHOTS}/download-{name}.png")
    await accessible(page, "Baixar lançamentos", screen, scheme)
