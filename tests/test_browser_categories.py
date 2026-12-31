"""The list of categorias in a real browser: kept in the Painel, and merged from the conversa too.
What the program does with it is in test_categories.py."""

# ruff: noqa: F811 - pytest's fixtures are imported, and then asked for by name

from __future__ import annotations

import pytest
from playwright.async_api import Locator, Page, expect

from tests.helpers import excluded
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
    go,
    new_page,
    playwright,
    stored,
    top,
)
from tests.test_painel import entry
from tests.test_painel_page import figure, heading

pytestmark = pytest.mark.browser


@pytest.fixture
async def used(casa, bruno):
    """Three lançamentos in Delivery, one of them excluded, and one in Mercado."""
    casa.pass_time(days=17)
    await entry(casa, "30", category="Delivery")
    await entry(casa, "40", category="Delivery")
    await excluded(casa.store, await entry(casa, "50", category="Delivery"))
    await entry(casa, "200")
    return casa


async def listed(page: Page, screen: dict = PHONE) -> None:
    await enter(page)
    await top(page).click()
    await figure(page, "Editar categorias").click()
    await expect(heading(page, "Categorias")).to_be_focused()


def row(page: Page, name: str) -> Locator:
    return page.get_by_role("list", name="Categorias").get_by_role("button", name=name)


def button(page: Page, name: str) -> Locator:
    return page.get_by_role("button", name=name, exact=True)


async def test_one_is_added_and_renamed_and_every_device_shows_it(used, new_page):
    page, other = await new_page(**PHONE), await new_page(**COMPUTER)
    await listed(page)
    await enter(other)
    await top(other).click()
    await figure(other, "Editar categorias").click()
    await button(page, "Nova categoria").click()
    form = page.get_by_role("dialog", name="Nova categoria")
    await form.get_by_label("Nome").fill("delivery")
    await button(page, "Salvar").click()
    await expect(form.get_by_role("alert")).to_have_text("Já existe a categoria Delivery.")
    await expect(form.get_by_label("Nome")).to_be_focused()
    await form.get_by_label("Nome").fill("Animais")
    await form.get_by_label("O que entra nessa categoria").fill("Ração e veterinário")
    await button(page, "Salvar").click()
    await expect(form).to_have_count(0)
    await expect(button(page, "Nova categoria")).to_be_focused()
    await expect(row(other, "Animais")).to_contain_text("Ração e veterinário")

    await row(other, "Delivery").click()
    form = other.get_by_role("dialog", name="Editar categoria")
    await expect(form.get_by_label("Nome")).to_have_value("Delivery")
    await form.get_by_label("Nome").fill("Entregas")
    await button(other, "Salvar").click()
    await expect(row(other, "Entregas")).to_contain_text("2 lançamentos")
    await expect(row(page, "Entregas")).to_be_visible()
    await page.go_back()
    await expect(figure(page, "Editar categorias")).to_be_focused()
    await expect(figure(page, "Entregas")).to_contain_text("70,00")


async def test_it_is_a_place_of_the_menu_and_the_address_of_before_still_leads_there(used, new_page):
    page = await new_page(**PHONE)
    await enter(page)
    await go(page, "Categorias")
    await expect(heading(page, "Categorias")).to_be_focused()
    assert page.url.endswith("#/categorias")
    await expect(row(page, "Delivery")).to_contain_text("2 lançamentos")
    await expect(page.locator(".painel .back")).to_have_count(0)  # it is under no month

    await page.goto(page.url.split("#")[0] + "#/painel/2026-12/categorias")
    await expect(row(page, "Delivery")).to_contain_text("2 lançamentos")
    await button(page, "Mais").click()
    menu = page.get_by_role("dialog", name="Menu")
    await expect(menu.locator("[aria-current=page]")).to_have_text("Categorias")
    await menu.get_by_role("button", name="Fechar o menu").click()
    await page.locator(".painel").get_by_role("link", name="Painel", exact=True).click()
    await expect(heading(page, "Dezembro")).to_be_visible()


async def test_one_in_use_is_removed_by_saying_where_its_lancamentos_go(used, new_page):
    page = await new_page(**PHONE)
    await listed(page)
    await row(page, "Delivery").click()
    await button(page, "Remover").click()
    dialog = page.get_by_role("dialog", name="Remover Delivery")
    await expect(button(page, "Remover")).to_be_disabled()
    await dialog.get_by_label("Para onde vão os lançamentos").select_option("Restaurantes")
    await expect(dialog).to_contain_text("3 lançamentos vão para Restaurantes (1 está pendente ou excluído).")
    await expect(dialog).to_contain_text("Não dá para desfazer.")
    # Another one comes in while the person reads: they are told the new number, and decide on it.
    await entry(used, "60", category="Delivery")
    await expect(dialog).to_contain_text("4 lançamentos vão para Restaurantes")
    await button(page, "Remover").click()
    await expect(dialog).to_have_count(0)
    await expect(heading(page, "Categorias")).to_be_focused()
    await expect(page.locator(".painel [role=status]")).to_have_text("Delivery saiu da lista. Os lançamentos foram para Restaurantes.")
    await expect(row(page, "Delivery")).to_have_count(0)
    await expect(row(page, "Restaurantes")).to_contain_text("3 lançamentos")


async def test_what_has_another_only_loses_it_and_that_is_said(used, new_page):
    dinner = await entry(used, "90", category="Delivery")
    await used.store.update_transaction(dinner, {"categories": ["Delivery", "Restaurantes"]})
    trip = await entry(used, "15", category="Viagem")
    await used.store.update_transaction(trip, {"categories": ["Viagem", "Restaurantes"]})
    page = await new_page(**PHONE)
    await listed(page)
    await row(page, "Delivery").click()
    await button(page, "Remover").click()
    dialog = page.get_by_role("dialog", name="Remover Delivery")
    await expect(dialog).to_contain_text("3 lançamentos ficariam sem categoria. Mais 1 lançamento só deixa de ter Delivery.")
    await dialog.get_by_label("Para onde vão os lançamentos").select_option("Mercado")
    await expect(dialog).to_contain_text("3 lançamentos vão para Mercado (1 está pendente ou excluído). Delivery sai da lista. Não dá para desfazer.")
    await button(page, "Remover").click()
    done = page.locator(".painel [role=status]")
    await expect(done).to_have_text("Delivery saiu da lista. O que ficaria sem categoria foi para Mercado.")
    # Nobody is asked where to when nothing needs one.
    await row(page, "Viagem").click()
    await button(page, "Remover").click()
    dialog = page.get_by_role("dialog", name="Remover Viagem")
    await expect(dialog).to_contain_text("1 lançamento deixa de ter essa categoria. O resto dele não muda. Viagem sai da lista. Não dá para desfazer.")
    await expect(dialog.get_by_role("combobox")).to_have_count(0)
    await button(page, "Remover").click()
    await expect(done).to_have_text("Viagem saiu da lista.")
    assert [one["categories"] for one in used.store.entries([trip, dinner])] == [["Restaurantes"], ["Restaurantes"]]


async def test_one_without_lancamentos_only_asks_once(used, new_page):
    page = await new_page(**PHONE)
    await listed(page)
    await row(page, "Assinaturas").click()
    await button(page, "Remover").click()
    await expect(page.get_by_role("dialog", name="Remover Assinaturas")).to_contain_text("Assinaturas não tem nenhum lançamento.")
    await button(page, "Remover").click()
    await expect(row(page, "Assinaturas")).to_have_count(0)
    assert "Assinaturas" not in [one["name"] for one in await used.store.list_categories()]


async def test_the_button_nheww_places_says_how_many_and_asks(used, new_page):
    ids = {one["name"]: one["id"] for one in await used.store.list_categories()}
    await used.store.offer_merge(ids["Delivery"], ids["Restaurantes"], user_id=1)
    page = await new_page(**PHONE)
    await enter(page)
    offer = page.locator(".message").filter(has_text="Juntar Delivery com Restaurantes?")
    await offer.get_by_role("button", name="Juntar", exact=True).click()
    asked = offer.get_by_role("alertdialog")
    await expect(asked).to_contain_text("3 lançamentos vão para Restaurantes (1 está pendente ou excluído).")
    await expect(asked).to_contain_text("Não dá para desfazer.")
    await expect(button(page, "Não juntar")).to_be_focused()
    await page.keyboard.press("Escape")
    await expect(offer.get_by_role("button", name="Juntar", exact=True)).to_be_focused()
    await page.keyboard.press("Enter")
    # What was said is no longer so: nothing is done, and the new number is what is asked about.
    await expect(asked).to_be_visible()
    await entry(used, "60", category="Delivery")
    await asked.get_by_role("button", name="Juntar", exact=True).click()
    await expect(offer.get_by_role("alert")).to_contain_text("Confira de novo")
    await expect(asked).to_contain_text("4 lançamentos vão")
    await asked.get_by_role("button", name="Juntar", exact=True).click()
    await expect(page.get_by_text("Ana juntou Delivery com Restaurantes. Ficou tudo em Restaurantes.")).to_be_visible()
    await expect(offer).to_have_count(0)


async def test_without_a_connection_what_was_typed_stays(used, new_page):
    page = await new_page(**PHONE)
    await listed(page)
    await row(page, "Delivery").click()
    await page.get_by_label("Nome").fill("Entregas")
    await page.context.set_offline(True)
    await button(page, "Salvar").click()
    await expect(page.get_by_role("alert")).to_contain_text("Sem conexão")
    await expect(page.get_by_label("Nome")).to_have_value("Entregas")
    await page.context.set_offline(False)
    await button(page, "Salvar").click()
    await expect(row(page, "Entregas")).to_be_visible()


@pytest.mark.parametrize("scheme", ["light", "dark"])
@pytest.mark.parametrize("screen", [PHONE, COMPUTER], ids=["phone", "computer"])
async def test_the_list_is_accessible(used, new_page, screen, scheme):
    used.store.add_category("Uma categoria de nome comprido que não cabe em uma linha só", "Uma descrição que também ocupa mais de uma linha")
    dinner = await entry(used, "90", category="Delivery")
    await used.store.update_transaction(dinner, {"categories": ["Delivery", "Restaurantes"]})
    ids = {one["name"]: one["id"] for one in await used.store.list_categories()}
    await used.store.offer_merge(ids["Mercado"], ids["Casa"], user_id=1)
    page = await new_page(**screen, color_scheme=scheme)
    await enter(page)
    await page.locator(".message").get_by_role("button", name="Juntar", exact=True).click()
    await expect(page.get_by_role("alertdialog")).to_be_visible()
    await accessible(page, "Conversa", screen, scheme)
    await top(page).click()
    await figure(page, "Editar categorias").click()
    await accessible(page, "Categorias", screen, scheme)
    await row(page, "Delivery").click()
    await accessible(page, "Editar categoria", screen, scheme)
    await button(page, "Juntar com outra").click()
    await page.get_by_label("Para onde vão os lançamentos").select_option("Uma categoria de nome comprido que não cabe em uma linha só")
    await accessible(page, "Juntar Delivery", screen, scheme)
    await button(page, "Voltar").click()
    await button(page, "Remover").click()
    await page.get_by_label("Para onde vão os lançamentos").select_option("Uma categoria de nome comprido que não cabe em uma linha só")
    if SHOTS:
        await page.screenshot(path=f"{SHOTS}/removing-{'phone' if screen is PHONE else 'computer'}-{scheme}.png")
    await accessible(page, "Remover Delivery", screen, scheme)
