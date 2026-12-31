"""What was asked for in the conversa, in a real browser: the line that says it opens the form of it, and the button that
removes opens that form at the question. What the program does is in test_asked_for.py."""

# ruff: noqa: F811 - pytest's fixtures are imported, and then asked for by name

from __future__ import annotations

import re

import pytest
from playwright.async_api import Page, expect

from nheww.conversa import StoredConversa
from nheww.cotas import Cotas
from nheww.metas import Metas
from nheww.models import Kept, Opens, OutRemoval
from nheww.relatorios import Relatorios, When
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
from tests.test_browser_cartoes import button
from tests.test_browser_fixos import RENT, fixo

pytestmark = pytest.mark.browser

SAID: dict[Kept, tuple[str, str]] = {
    "category": ("Categoria Viagem criada", "Remover a categoria Viagem?"),
    "cota": ("Cota alterada: Restaurantes. Limite: antes R$ 700,00, agora R$ 800,00.", "Remover a cota de Restaurantes?"),
    "meta": ("Meta criada: Geladeira, R$ 2.500,00.", "Remover a meta Geladeira?"),
    "relatorio": ("Relatório criado: Mercado, todo domingo às 8:00. O primeiro chega no dia 6 de dezembro.", "Remover o relatório Mercado?"),
    "fixo": ("Fixo criado: Aluguel, R$ 2.400,00 todo dia 5 para Imobiliária Sol, em Casa, a partir de dezembro de 2026.", ""),
}


@pytest.fixture
async def made(casa, bruno) -> dict[Kept, int]:
    """One of each, as nheww makes them, and the line of each in the conversa."""
    store = casa.store
    found: dict[Kept, int] = {
        "category": store.add_category("Viagem"),
        "cota": Cotas(store).add(80000, [store.find_category("Restaurantes")["id"]], 2),
        "meta": Metas(store).create("Geladeira", 250000, None, 2).id,
        "relatorio": Relatorios(store).create("Mercado", "Quanto gastamos com mercado", When.of("week"), 2).id,
        "fixo": fixo(casa, RENT),
    }
    for what, number in found.items():
        await StoredConversa(store).show_change(f"✅ {SAID[what][0]}", Opens(what, number), person=2)
    return found


async def asked_to_remove(casa, made, *which: Kept) -> None:
    for what in which:
        await StoredConversa(casa.store).offer_removal(OutRemoval(Opens(what, made[what]), SAID[what][1]), person=2)


def line(page: Page, text: str):
    return page.locator(".conversa .message").filter(has_text=text)


async def test_a_line_opens_the_form_of_what_it_is_about(made, new_page):
    page = await new_page(**PHONE)
    await enter(page)
    for what, name, label, value in (
        ("category", "Editar categoria", "Nome", "Viagem"),
        ("cota", "Editar cota", "Limite por mês em reais", "800,00"),
        ("meta", "Editar meta", "Nome", "Geladeira"),
        ("fixo", "Editar fixo", "Nome", "Aluguel"),
        ("relatorio", "Editar relatório", "O que contar", "Quanto gastamos com mercado"),
    ):
        start = line(page, SAID[what][0]).get_by_role("button", name=re.compile("^Editar "))
        await start.click()
        dialog = page.get_by_role("dialog", name=name)
        await expect(dialog.get_by_label(label, exact=True)).to_have_value(value)
        await button(dialog, "Cancelar").click()
        await expect(page.get_by_role("dialog")).to_have_count(0)
        await expect(start).to_be_focused()


async def test_what_is_changed_there_is_saved(casa, made, new_page):
    page = await new_page(**PHONE)
    await enter(page)
    await button(line(page, "Cota alterada"), "Editar a cota").click()
    dialog = page.get_by_role("dialog", name="Editar cota")
    await dialog.get_by_label("Limite por mês em reais").fill("950")
    await button(dialog, "Salvar").click()
    await expect(page.get_by_role("dialog")).to_have_count(0)
    assert Cotas(casa.store).terms()[0].limit == 95000


async def test_the_form_of_what_is_gone_says_so(casa, made, new_page):
    page = await new_page(**PHONE)
    await enter(page)
    Cotas(casa.store).remove(made["cota"], 1, 2)
    casa.store.db.run("DELETE FROM categories WHERE id = ?1", made["category"])
    casa.store.db.run("UPDATE metas SET removed_at = now()")
    Relatorios(casa.store).remove(made["relatorio"], 1, 2)
    casa.store.db.run("UPDATE fixos SET last = '2026-11'")
    for name, said in (
        ("a categoria", "Esta categoria não está mais na lista."),
        ("a cota", "Esta cota não existe mais."),
        ("a meta", "Esta meta não está mais na lista."),
        ("o fixo", "Alguém já encerrou este fixo."),
        ("o relatório", "Este relatório não está mais na lista."),
    ):
        await button(page, f"Editar {name}").click()
        dialog = page.get_by_role("dialog")
        await expect(dialog).to_contain_text(said)
        await button(dialog, "Fechar").last.click()
        await expect(dialog).to_have_count(0)


async def test_the_button_that_removes_says_what_goes_and_is_there_once(casa, made, new_page):
    await asked_to_remove(casa, made, "cota", "category", "meta", "relatorio")
    page = await new_page(**PHONE)
    await enter(page)
    for name, title, text in (
        ("a cota", "Remover a cota de Restaurantes?", "Bruno"),
        ("a categoria", "Remover Viagem", "Viagem não tem nenhum lançamento."),
        ("a meta", "Remover a meta Geladeira?", "Geladeira"),
        ("o relatório", "Remover o relatório Mercado?", "Ele não chega mais."),
    ):
        await button(page, f"Remover {name}").click()
        dialog = page.get_by_role("dialog", name=title)
        await expect(dialog).to_be_visible()
        if name != "a cota":
            await expect(dialog).to_contain_text(text)
        await button(dialog, "Remover").click()
        await expect(page.get_by_role("dialog")).to_have_count(0)
        await expect(button(page, f"Remover {name}")).to_have_count(0)
    for said in ("Ana removeu a cota de Restaurantes.", "Ana removeu a categoria Viagem.", "Ana removeu a meta Geladeira.", "Ana removeu o relatório Mercado."):
        await expect(page.get_by_text(said)).to_be_visible()


@pytest.mark.parametrize("scheme", ["light", "dark"])
@pytest.mark.parametrize("screen", [PHONE, COMPUTER], ids=["phone", "computer"])
async def test_the_lines_are_accessible_on_every_screen(casa, made, new_page, screen, scheme):
    await asked_to_remove(casa, made, "cota", "relatorio")
    page = await new_page(**screen, color_scheme=scheme)
    await enter(page)
    await expect(button(page, "Remover a cota")).to_be_visible()
    at = f"{'phone' if screen is PHONE else 'computer'}-{scheme}"
    if SHOTS:
        await page.screenshot(path=f"{SHOTS}/asked-{at}.png")
    await accessible(page, "conversa", screen, scheme)
    await button(page, "Remover a cota").click()
    await expect(page.get_by_role("dialog", name="Remover a cota de Restaurantes?")).to_be_visible()
    if SHOTS:
        await page.screenshot(path=f"{SHOTS}/asked-removing-{at}.png")
    await button(page.get_by_role("dialog"), "Voltar").click()
    await button(page.get_by_role("dialog"), "Cancelar").click()
    await button(page, "Remover o relatório").click()
    await expect(page.get_by_role("dialog", name="Remover o relatório Mercado?")).to_be_visible()
    if SHOTS:
        await page.screenshot(path=f"{SHOTS}/asked-relatorio-{at}.png")
