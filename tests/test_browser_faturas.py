"""The bank's fatura in a real browser (#82): in the conferência, on the page of the fatura, and the cartão that one proposes. What nheww does with it is
in test_faturas.py."""

# ruff: noqa: F811 - pytest's fixtures are imported, and then asked for by name

from __future__ import annotations

import os
import re
from datetime import datetime

import pytest
from playwright.async_api import Page, expect

from nheww.cartoes import Cartoes, Digits
from nheww.contas import Contas, Given
from tests.extratos import ofx
from tests.helpers import FakeLLM, is_doubt, is_new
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
    recorded,
)
from tests.test_browser_cartoes import bought, button, december  # noqa: F401
from tests.test_browser_conferencias import NAME, asked, item
from tests.test_browser_look import right

TALL = os.environ.get("NHEWW_SHOTS_TALL")  # the height of a window that has all of a page in its picture

pytestmark = pytest.mark.browser

SCREENS = [pytest.param(screen, scheme, id=f"{name}-{scheme}") for name, screen in (("phone", PHONE), ("computer", COMPUTER)) for scheme in ("light", "dark")]
FATURA = [
    ("20261105", "1208.26", "Pagamento recebido"),
    ("20261112", "-45.00", "SABOR MINEIRO BELO HORIZ"),
    ("20260910", "-100.00", "LOJA LUA 03/10"),
    ("20261114", "-83.20", "HOTEL SOL LISBOA PT"),
    ("20261114", "-2.91", "IOF COMPRA INTERNACIONAL"),
    ("20261118", "-61.00", "LIVRARIA SOL"),
    ("20261120", "-199.90", "LOJA LUA"),
    ("20261122", "199.90", "ESTORNO LOJA LUA"),
]
TOTAL = -sum(float(amount) for _, amount, _ in FATURA[1:])


@pytest.fixture
async def lua(december):
    """Lua Azul, that closes on the 28th, with two cards; and what was told of November."""
    casa = december
    casa.llm = FakeLLM()
    await casa.restart()
    casa.llm.settles = [lambda there: [is_doubt(m, "unclear") if "LIVRARIA" in name else is_new(m, name.title(), "Casa") for name, m in there.items()]] * 9
    conta = Contas(casa.store).add(Given("Conta da Ana", "Banco Lua", "checking", (1,), number="777-1"), 1).id
    one = Cartoes(casa.store).add("Lua Azul", 28, 5, 2, conta=conta, digits=[Digits("1234", "holder", 1)]).id
    await bought(casa, "45", "2026-11-12", one)
    await bought(casa, "80", "2026-11-27", one, shop="Café Aurora")
    await bought(casa, "32.50", "2026-12-03", one, shop="Padaria Pão Quente")
    return casa


async def give(casa, page: Page, *texts: str) -> None:
    files = [{"name": f"arquivo{n}.ofx", "mimeType": "application/x-ofx", "buffer": text.encode()} for n, text in enumerate(texts)]
    await page.locator('input[type="file"]').last.set_input_files(files)
    await button(page, "Enviar").click()
    await expect(page.locator(".mine .ticks").last).to_have_attribute("aria-label", re.compile("Enviada|Recebida|Lida"))
    await casa.engine.idle()


def fatura(number: str = "5555444433331234", **more) -> str:
    return ofx(*FATURA, card=True, org="Banco Lua", number=number, first="20261028", last="20261127", closing=-TOTAL, **more)


def extrato(amount: str = "-150.00") -> str:
    return ofx(("20261204", amount, "PAGAMENTO DE FATURA"), org="Banco Lua", bank="999", agency="", number="777-1", first="20261201", last="20261206", closing=None)


async def compared(casa, page: Page, *texts: str) -> None:
    await give(casa, page, *texts)
    await button(item(page), "Pode conferir").click()
    await casa.engine.idle()


def shooter(page: Page, screen: dict, scheme: str):
    async def looks(name: str) -> None:
        await right(page)
        if SHOTS:
            size = "phone" if screen is PHONE else "computer"
            if TALL:
                await page.set_viewport_size({"width": screen["viewport"]["width"], "height": int(TALL)})
            await page.screenshot(path=f"{SHOTS}/{name}-{size}-{scheme}.png", animations="disabled", full_page=True)

    return looks


@pytest.mark.parametrize(("screen", "scheme"), SCREENS)
async def test_a_fatura_from_its_file_to_its_page(lua, new_page, screen, scheme):
    page = await new_page(**screen, color_scheme=scheme)
    looks = shooter(page, screen, scheme)
    await enter(page)
    await give(lua, page, fatura())
    await expect(item(page)).to_contain_text("Lua Azul, fatura que venceu em 5 de dezembro, 8 movimentações")
    await looks("item-waiting")
    await button(item(page), "Pode conferir").click()
    await expect(item(page)).to_contain_text("1 por responder")
    await looks("item-asking")
    await item(page).get_by_role("link", name=re.compile("^Ver ")).click()
    await expect(asked(page)).to_have_count(1)
    await expect(page.get_by_role("list", name="Incluídos", exact=True)).to_contain_text("As 7 parcelas seguintes também entraram, uma por mês.")
    await looks("conferencia")
    await accessible(page, NAME, screen, scheme)
    await button(page, "Desfazer conferência").click()
    await expect(page.get_by_role("alertdialog")).to_contain_text("lançamentos que vieram da fatura saem.")
    await looks("undoing")
    await page.goto("#/painel/fatura/1-2026-11")
    await expect(page.locator(".painel")).to_contain_text("Total da fatura do banco, que ainda está em conferência.")
    await expect(page.locator(".painel")).to_contain_text("1 movimentação espera uma resposta, R$ 61,00.")
    await looks("fatura-sent")
    await accessible(page, "Lua Azul : fatura que venceu em 5 de dezembro", screen, scheme)
    await page.goto("#/painel/fatura/1-2026-12")
    await expect(page.locator(".painel")).to_contain_text("Calculada pelo que está registrado.")
    await expect(page.locator(".painel")).to_contain_text("Café Aurora")
    await looks("fatura-not-sent")


@pytest.mark.parametrize(("screen", "scheme"), SCREENS)
async def test_a_payment_without_its_fatura_asks_for_it(lua, new_page, screen, scheme):
    page = await new_page(**screen, color_scheme=scheme)
    looks = shooter(page, screen, scheme)
    await enter(page)
    await give(lua, page, extrato())
    await button(item(page), "Pode conferir").click()
    missing = "Falta a fatura do cartão Lua Azul que venceu em 5 de dezembro."
    await expect(item(page)).to_contain_text(missing)
    await looks("item-missing")
    await item(page).get_by_role("link", name=re.compile("^Ver ")).click()
    await expect(page.locator(".painel")).to_contain_text(missing)
    await looks("conferencia-missing")


@pytest.mark.parametrize(("screen", "scheme"), SCREENS)
async def test_the_cartao_that_a_fatura_proposes(lua, new_page, screen, scheme):
    page = await new_page(**screen, color_scheme=scheme)
    looks = shooter(page, screen, scheme)
    await enter(page)
    await give(lua, page, fatura(number="5555444433339876"))
    await expect(item(page)).to_contain_text("9876")
    await looks("item-new-cartao")
    await button(item(page), "Cadastrar o cartão").click()
    dialog = page.get_by_role("dialog")
    await expect(dialog.get_by_label("Nome")).not_to_have_value("")
    await looks("new-cartao")


async def test_a_purchase_of_a_fatura_is_completed_with_its_cartao_and_day(lua, new_page):
    page = await new_page(**PHONE)
    await enter(page)
    await compared(lua, page, fatura())
    await item(page).get_by_role("link", name=re.compile("^Ver ")).click()
    await button(asked(page).first, "Completar").click()
    dialog = page.get_by_role("dialog")
    await expect(dialog).to_contain_text("Na fatura: LIVRARIA SOL")
    await expect(dialog.get_by_label("Data")).to_have_count(0)
    await expect(dialog.get_by_role("group", name="Pagamento")).to_have_count(0)
    await dialog.get_by_text("Mercado", exact=True).click()
    await dialog.get_by_label("Quem recebeu").fill("Livraria Sol")
    await dialog.get_by_label("Descrição").fill("Livros")
    if SHOTS:
        await page.screenshot(path=f"{SHOTS}/completing-phone-light.png", animations="disabled")
    await button(dialog, "Salvar").click()
    await expect(asked(page)).to_have_count(0)
    row = lua.store.db.row("SELECT * FROM transactions WHERE description = 'Livros'")
    assert (str(row["occurred_on"]), row["method"], row["cartao_id"], row["amount_cents"]) == ("2026-11-18", "credit_card", 1, 6100)


@pytest.mark.parametrize(("screen", "scheme"), SCREENS)
async def test_a_purchase_that_a_fatura_brings_from_its_third_parcela_on(lua, new_page, screen, scheme):
    page = await new_page(**screen, color_scheme=scheme)
    looks = shooter(page, screen, scheme)
    await enter(page)
    await compared(lua, page, fatura())
    await item(page).get_by_role("link", name=re.compile("^Ver ")).click()
    line = page.get_by_role("list", name="Incluídos", exact=True).get_by_role("listitem").filter(has_text="parcela 3 de 10")
    await line.get_by_role("button", expanded=False).click()
    await expect(line).to_contain_text("As parcelas 1 e 2 não estão registradas. Para elas entrarem, mande as faturas delas.")
    await line.get_by_text("Ver as 8 parcelas").click()
    await looks("parcelas-conferencia")
    await accessible(page, NAME, screen, scheme)
    await page.goto("#/painel/2027-01")
    await expect(page.locator(".painel")).to_contain_text("100,00")
    await looks("parcelas-coming")
    await page.goto("#/painel/2027-01/spending")
    await expect(page.locator(".painel")).to_contain_text("parcela 5 de 10")
    await looks("parcelas-coming-list")


@pytest.mark.parametrize(("screen", "scheme"), SCREENS)
async def test_a_parcela_that_did_not_come(lua, new_page, screen, scheme):
    await recorded(lua, occurred_at=datetime.fromisoformat("2026-09-10T15:00:00Z"), amount=3000, installments=10, counterparty="Magalu", category="Casa", method="credit_card", cartao_id=1)
    page = await new_page(**screen, color_scheme=scheme)
    looks = shooter(page, screen, scheme)
    await enter(page)
    without = [line for line in FATURA if "LIVRARIA" not in line[2]]
    total = -sum(float(amount) for _, amount, _ in without[1:])
    await compared(lua, page, ofx(*without, card=True, org="Banco Lua", number="5555444433331234", first="20261028", last="20261127", closing=-total))
    await expect(item(page)).to_contain_text("A parcela 3 de 10 de Magalu, R$ 300,00, não veio na fatura de novembro. O que aconteceu?")
    await looks("not-come-item")
    await item(page).get_by_role("link", name=re.compile("^Ver ")).click()
    await expect(asked(page)).to_have_count(1)
    await expect(page.locator(".painel")).to_contain_text("Até alguém responder, esta parcela continua contando no mês em que era esperada.")
    await expect(button(asked(page), "Não registrar")).to_have_count(0)
    await looks("not-come")
    await accessible(page, NAME, screen, scheme)
    await page.wait_for_timeout(700)  # a tap on what has just come is not taken
    await button(asked(page), "Já foi paga antes").click()
    await expect(asked(page)).to_contain_text("O que foi pago antes?")
    await page.wait_for_timeout(700)
    await button(asked(page), "Todas, da 3 à 10").click()
    await expect(asked(page)).to_contain_text("Em qual fatura foram pagas as parcelas da 3 à 10?")
    await looks("not-come-which")
    await page.wait_for_timeout(700)
    await button(asked(page), "Na de outubro").click()
    await expect(asked(page)).to_have_count(0)
    assert lua.store.db.value("SELECT count(*) FROM transactions WHERE parcela >= 3 AND occurred_on BETWEEN '2026-10-01' AND '2026-10-31'") == 8
