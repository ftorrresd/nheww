"""What the extrato does not have (#86) in a real browser: the item of the conferência, the list on its page and its three answers. What each does is in test_absent.py."""

# ruff: noqa: F811 - pytest's fixtures are imported, and then asked for by name

from __future__ import annotations

import re

import pytest
from playwright.async_api import Page, expect

from nheww.cartoes import Cartoes, Digits
from nheww.contas import Contas, Given
from tests.helpers import FakeLLM
from tests.test_absent import nubank
from tests.test_browser import (  # noqa: F401
    PHONE,
    accessible,
    bruno,
    casa,
    chromium,
    dev,
    enter,
    new_page,
    playwright,
)
from tests.test_browser_cartoes import bought, button, december  # noqa: F401
from tests.test_browser_conferencias import NAME, item
from tests.test_browser_faturas import SCREENS, compared, shooter
from tests.test_conferencias import tell
from tests.test_faturas import the_fatura

pytestmark = pytest.mark.browser

SHOPS = ("Padaria Pão Quente", "Cantina Lua", "Farmácia Boa Hora", "Mercado São Jorge", "Café Aurora", "Loja Lua", "Posto Sol", "Livraria Sol", "Sabor Mineiro", "Açougue Central", "Papelaria Real", "Pet Shop Amigo")


@pytest.fixture
async def nu(december):
    """The conta of Ana, another one and a cartão."""
    casa = december
    casa.llm = FakeLLM()
    await casa.restart()
    contas = Contas(casa.store)
    contas.add(Given("Nubank da Ana", "Nubank", "checking", (1,), agency="0001", number="1234567-8"), 1)
    lua = contas.add(Given("Conta do Banco Lua", "Banco Lua", "checking", (1,), number="777-1"), 1).id
    Cartoes(casa.store).add("Lua Azul", 28, 5, 2, conta=lua, digits=[Digits("1234", "holder", 1)])
    return casa


async def listed(casa, page: Page, count: int) -> None:
    """The conferência asks about so many, and nothing else."""
    for n, shop in enumerate(SHOPS[:count]):
        await tell(casa, f"2026-11-{4 + 2 * n:02d}", f"{37 + 11 * n}.90", shop, conta=1)
    await enter(page)
    await compared(casa, page, nubank())


def those(page: Page, name: str = "Não estão no extrato"):
    return page.get_by_role("list", name=name, exact=True).locator("li.entry")


@pytest.mark.parametrize(("screen", "scheme"), SCREENS)
async def test_twelve_are_answered_one_by_one_and_then_together(nu, new_page, screen, scheme):
    page = await new_page(**screen, color_scheme=scheme)
    looks = shooter(page, screen, scheme)
    await listed(nu, page, 12)
    await expect(item(page)).to_contain_text("12 lançamentos de vocês não estão no extrato. Veja se é para manter ou excluir.")
    await looks("item")
    await item(page).get_by_role("link", name="Ver quais são").click()
    await expect(those(page)).to_have_count(12)
    await looks("twelve")
    await accessible(page, NAME, screen, scheme)

    first = those(page).first
    await button(first, "Excluir").click()
    dialog = page.get_by_role("alertdialog", name="Excluir este lançamento?")
    await expect(dialog).to_contain_text("Ele sai de todas as contas. Dá para restaurar até 30 dias depois do fim da conferência.")
    await expect(button(dialog, "Cancelar")).to_be_focused()
    await looks("excluding")
    await button(dialog, "Cancelar").click()
    await expect(button(first, "Excluir")).to_be_focused()
    await button(first, "Excluir").click()
    await button(dialog, "Excluir").click()
    await expect(those(page)).to_have_count(11)
    await expect(those(page).first).to_be_focused()
    await expect(those(page, "Excluídos")).to_contain_text("Padaria Pão Quente")

    second = those(page).first
    await button(second, "Era de outra conta ou cartão").click()
    await expect(button(second, "Conta do Banco Lua")).to_be_focused()
    await looks("moving")
    await button(second, "Lua Azul").click()
    await expect(those(page)).to_have_count(10)
    await button(those(page).first, "Manter").click()
    await expect(those(page)).to_have_count(9)
    await expect(those(page, "Mantidos")).to_contain_text("Ana manteve.")
    await button(page, "Manter todos").click()
    await expect(those(page)).to_have_count(0)
    await expect(those(page, "Mantidos")).to_have_count(10)
    await looks("answered")

    told = page.locator("p.told[role=status]")
    await expect(told).not_to_be_empty()
    await button(page, "Desfazer conferência").click()
    await expect(page.get_by_role("alertdialog")).to_contain_text("2 lançamentos voltam a ser como eram.")
    await button(page.get_by_role("alertdialog"), "Desfazer").click()
    await expect(page.locator(".painel .conferencia")).to_contain_text("Desfeita por Ana")
    await expect(told).to_be_empty()
    await expect(those(page, "Mantidos")).to_have_count(0)
    await looks("undone")


@pytest.mark.parametrize(("screen", "scheme"), SCREENS)
async def test_one_alone_and_the_conferencia_ended(nu, new_page, screen, scheme):
    page = await new_page(**screen, color_scheme=scheme)
    looks = shooter(page, screen, scheme)
    await listed(nu, page, 1)
    await item(page).get_by_role("link", name="Ver qual é").click()
    await expect(those(page, "Não está no extrato")).to_have_count(1)
    await expect(button(page, "Manter todos")).to_have_count(0)
    await looks("one")
    await button(page, "Encerrar").click()
    await expect(page.get_by_role("alertdialog")).to_contain_text("O lançamento que não está no extrato continua registrado")
    await looks("ending")
    await button(page.get_by_role("alertdialog"), "Encerrar").click()
    await expect(page.locator(".painel .conferencia")).to_contain_text("Ninguém respondeu, e ele continua registrado.")
    await expect(those(page, "Não está no extrato")).to_have_count(1)
    await looks("ended")
    await page.goto("#/")
    await expect(item(page)).to_contain_text("1 lançamento não estava no extrato e continua registrado.")


async def test_of_an_extrato_and_a_fatura_each_says_where_it_is_not(nu, new_page):
    page = await new_page(**PHONE)
    await bought(nu, "77", "2026-11-03", 1, shop="Loja da Bia")
    await tell(nu, "2026-11-10", "120", "Cantina Lua", conta=1)
    await enter(page)
    await compared(nu, page, nubank(), the_fatura(("12", "300.00", "Pagamento recebido")))
    await item(page).get_by_role("link", name=re.compile("^Ver ")).click()
    await expect(those(page, "Não estão nos arquivos")).to_have_count(2)
    await expect(those(page, "Não estão nos arquivos").first).to_contain_text("Não está na fatura do cartão Lua Azul")
    await expect(those(page, "Não estão nos arquivos").last).to_contain_text("Não está no extrato de Nubank da Ana")
