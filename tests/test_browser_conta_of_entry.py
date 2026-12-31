"""The conta of a lançamento in a real browser (#75): in the form, where what is shown before anybody chooses is
what is saved, in the details and in the history. What the program fills in is in test_conta_of_entry.py."""

# ruff: noqa: F811 - pytest's fixtures are imported, and then asked for by name

from __future__ import annotations

import pytest
from playwright.async_api import Locator, Page, expect

from nheww.cartoes import Cartoes
from nheww.contas import Contas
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
    new_page,
    playwright,
)
from tests.test_browser_cartoes import button, december  # noqa: F401
from tests.test_browser_contas import conta
from tests.test_browser_look import right

pytestmark = pytest.mark.browser


@pytest.fixture
async def two(december):
    """Each has one conta corrente, and Bruno's pays a cartão."""
    conta(december)
    his = conta(december, "Conta do Bruno", "Banco Sol", "5510-2", (2,))
    conta(december, "Poupança do Caio", number="77120", kind="savings")
    Cartoes(december.store).add("Lua Azul", 10, 17, 1, conta=his)
    return december


async def adding(page: Page) -> Locator:
    await enter(page)
    await page.goto(page.url.split("#")[0] + "#/painel")
    await button(page, "Adicionar lançamento").click()
    dialog = page.get_by_role("dialog", name="Adicionar lançamento")
    await expect(dialog.get_by_label("Valor em reais")).to_be_visible()
    return dialog


def choice(dialog: Locator, label: str) -> Locator:
    return dialog.get_by_label(label, exact=True)


async def shows(dialog: Locator, label: str, name: str) -> None:
    await expect(choice(dialog, label).locator("option:checked")).to_have_text(name)


async def save(dialog: Locator, amount: str, category: bool = True) -> None:
    await dialog.get_by_label("Valor em reais").fill(amount)
    await dialog.get_by_label("Descrição").fill("Almoço")
    if category:
        await button(dialog, "Mercado").click()
    await button(dialog, "Salvar").click()
    await expect(dialog).to_have_count(0)


async def saved(casa) -> tuple[str | None, str | None]:
    [last] = await casa.store.latest_transactions(1)
    return last["account"], last["to_account"]


async def test_the_conta_of_a_gasto_follows_how_and_by_whom_it_was_paid(two, new_page):
    dialog = await adding(await new_page(**PHONE))
    await shows(dialog, "Conta", "Não informada")
    await button(dialog, "Pix").click()
    await shows(dialog, "Conta", "Conta da Ana")
    await button(dialog, "Dinheiro").click()
    await expect(choice(dialog, "Conta")).to_have_count(0)
    await button(dialog, "Crédito").click()
    await expect(choice(dialog, "Conta")).to_have_count(0)
    await button(dialog, "Débito").click()
    await button(dialog.get_by_role("group", name="Quem pagou"), "Bruno").click()
    await shows(dialog, "Conta", "Conta do Bruno")
    await dialog.get_by_label("Quem recebeu").fill("Sabor Mineiro")
    await save(dialog, "45")
    assert await saved(two) == ("Conta do Bruno", None)


async def test_one_that_was_chosen_stays_and_so_does_none(two, new_page):
    page = await new_page(**COMPUTER)
    dialog = await adding(page)
    await button(dialog, "Pix").click()
    await choice(dialog, "Conta").select_option("Poupança do Caio")
    await button(dialog.get_by_role("group", name="Quem pagou"), "Bruno").click()
    await shows(dialog, "Conta", "Poupança do Caio")
    await dialog.get_by_label("Quem recebeu").fill("Sabor Mineiro")
    await save(dialog, "45")
    assert await saved(two) == ("Poupança do Caio", None)
    await button(page, "Adicionar lançamento").click()
    dialog = page.get_by_role("dialog", name="Adicionar lançamento")
    await button(dialog, "Pix").click()
    await choice(dialog, "Conta").select_option("Não informada")
    await dialog.get_by_label("Quem recebeu").fill("Sabor Mineiro")
    await save(dialog, "46")
    assert await saved(two) == (None, None)


async def test_a_transferencia_has_de_and_para(two, new_page):
    page = await new_page(**PHONE)
    dialog = await adding(page)
    await button(dialog, "Transferência interna").click()
    await shows(dialog, "De", "Conta da Ana")
    await shows(dialog, "Para", "Não informada")
    await dialog.get_by_label("Quem recebeu").fill("bruno")
    await shows(dialog, "Para", "Conta do Bruno")
    await choice(dialog, "Para").select_option("Conta da Ana")
    await shows(dialog, "De", "Não informada")
    await choice(dialog, "De").select_option("Conta da Ana")
    await button(dialog, "Salvar").click()
    await expect(dialog.get_by_role("alert")).to_have_text("Escolha duas contas diferentes.")
    await expect(choice(dialog, "Para")).to_be_focused()
    await choice(dialog, "Para").select_option("Conta do Bruno")
    await save(dialog, "500", category=False)
    assert await saved(two) == ("Conta da Ana", "Conta do Bruno")


async def test_the_payment_of_a_fatura_leaves_the_conta_of_the_cartao(two, new_page):
    dialog = await adding(await new_page(**PHONE))
    await button(dialog, "Transferência interna").click()
    await dialog.get_by_label("Quem recebeu").fill("Lua Azul")
    await button(dialog, "Lua Azul").click()
    await shows(dialog, "De", "Conta do Bruno")
    await expect(choice(dialog, "Para")).to_have_count(0)
    await save(dialog, "300", category=False)
    assert await saved(two) == ("Conta do Bruno", None)


async def test_a_correction_shows_the_conta_before_and_after(two, new_page):
    page = await new_page(**PHONE)
    dialog = await adding(page)
    await button(dialog, "Pix").click()
    await dialog.get_by_label("Quem recebeu").fill("Bruno")
    await save(dialog, "45")
    await page.goto(page.url.split("#")[0] + "#/painel/tudo/lancamentos?texto=conta+da+ana")
    line = page.locator(".painel")
    await line.get_by_role("button", name="Bruno").click()
    await expect(line.locator("dt", has_text="Conta").locator("+ dd")).to_have_text("Conta da Ana")

    # Another person: the one that nheww had filled in goes along, and nobody has to choose it.
    await button(line, "Editar").click()
    dialog = page.get_by_role("dialog", name="Editar lançamento")
    await button(dialog.get_by_role("group", name="Quem pagou"), "Bruno").click()
    await shows(dialog, "Conta", "Conta do Bruno")
    await button(dialog, "Salvar").click()
    await expect(dialog).to_have_count(0)
    assert await saved(two) == ("Conta do Bruno", None)
    await page.goto(page.url.split("#")[0] + "#/painel/tudo/lancamentos")
    await expect(line.get_by_role("list", name="Histórico")).to_contain_text("Conta: de Conta da Ana para Conta do Bruno")

    # It was no gasto: it keeps the conta it left, which now somebody says.
    await button(line, "Editar").click()
    await choice(dialog, "Conta").select_option("Conta da Ana")
    await button(dialog, "Transferência interna").click()
    await shows(dialog, "De", "Conta da Ana")
    await shows(dialog, "Para", "Conta do Bruno")
    await button(dialog, "Salvar").click()
    await expect(dialog).to_have_count(0)
    assert await saved(two) == ("Conta da Ana", "Conta do Bruno")
    await expect(line.locator("dt", has_text="Para").locator("+ dd")).to_have_text("Conta do Bruno")


async def test_the_other_person_changes_the_conta_meanwhile(two, new_page):
    page = await new_page(**PHONE)
    dialog = await adding(page)
    await button(dialog, "Pix").click()
    await dialog.get_by_label("Quem recebeu").fill("Sabor Mineiro")
    await save(dialog, "45")
    await page.goto(page.url.split("#")[0] + "#/painel/tudo/lancamentos")
    line = page.locator(".painel")
    await line.get_by_role("button", name="Sabor Mineiro").click()
    await button(line, "Editar").click()
    dialog = page.get_by_role("dialog", name="Editar lançamento")
    await choice(dialog, "Conta").select_option("Poupança do Caio")
    await two.store.update_transaction(1, {"conta_id": 2}, by=2)
    await expect(dialog).to_contain_text("Mudou para Conta do Bruno")
    await button(dialog, "Usar Conta do Bruno: Conta").click()
    await shows(dialog, "Conta", "Conta do Bruno")


async def test_a_casa_without_contas_sees_the_form_of_before(december, new_page):
    dialog = await adding(await new_page(**PHONE))
    await button(dialog, "Pix").click()
    await expect(choice(dialog, "Conta")).to_have_count(0)
    await button(dialog, "Transferência interna").click()
    await expect(choice(dialog, "De")).to_have_count(0)
    await expect(choice(dialog, "Para")).to_have_count(0)


@pytest.mark.parametrize("scheme", ["light", "dark"])
@pytest.mark.parametrize("screen", [PHONE, COMPUTER], ids=["phone", "computer"])
async def test_the_contas_of_a_lancamento_are_accessible(december, new_page, screen, scheme):
    page = await new_page(**screen, color_scheme=scheme)
    size = screen["viewport"]

    async def check(name: str, at: Locator | None = None) -> None:
        if at:
            await at.scroll_into_view_if_needed()
        await page.evaluate("document.fonts.ready")
        await page.evaluate(AXE.read_text(encoding="utf-8"))
        found = await page.evaluate("axe.run()")
        assert [(v["id"], [n["html"] for n in v["nodes"]]) for v in found["violations"]] == [], name
        for width in [size["width"], 320] if screen is PHONE else [size["width"]]:
            await page.set_viewport_size({"width": width, "height": size["height"]})
            await right(page)
            if SHOTS:
                await page.screenshot(path=f"{SHOTS}/{name}-{width}-{scheme}.png", animations="disabled")
        await page.set_viewport_size(size)

    dialog = await adding(page)
    await button(dialog, "Pix").click()
    await check("none-gasto", dialog.get_by_label("Descrição"))
    await button(dialog, "Transferência interna").click()
    await check("none-transferencia", dialog.get_by_label("Descrição"))
    await page.keyboard.press("Escape")

    conta(december)
    his = conta(december, "Conta da casa e das despesas do dia a dia", "Banco Sol", "5510-2", (2,))
    Cartoes(december.store).add("Lua Azul", 10, 17, 1, conta=his)
    await button(page, "Adicionar lançamento").click()
    dialog = page.get_by_role("dialog", name="Adicionar lançamento")
    await button(dialog, "Pix").click()
    await check("gasto", dialog.get_by_label("Descrição"))
    await button(dialog, "Transferência interna").click()
    await dialog.get_by_label("Quem recebeu").fill("Bruno")
    await check("transferencia-top")
    await check("transferencia", dialog.get_by_label("Descrição"))
    await choice(dialog, "De").select_option("Conta da casa e das despesas do dia a dia")
    await choice(dialog, "Para").select_option("Conta da casa e das despesas do dia a dia")
    await button(dialog, "Salvar").click()
    await check("same")
    await choice(dialog, "De").select_option("Conta da Ana")
    await save(dialog, "500", category=False)
    await page.goto(page.url.split("#")[0] + "#/painel/tudo/lancamentos")
    line = page.locator(".painel")
    await line.get_by_role("button", name="Bruno").click()
    await button(line, "Editar").click()
    dialog = page.get_by_role("dialog", name="Editar lançamento")
    await choice(dialog, "Para").select_option("Não informada")
    await button(dialog, "Salvar").click()
    await expect(dialog).to_have_count(0)
    await expect(line.get_by_role("list", name="Histórico")).to_contain_text("Para onde foi: era Conta da casa")
    await check("details", line.get_by_role("list", name="Histórico"))


async def test_with_two_contas_correntes_the_form_shows_the_principal_one(two, new_page):
    ours = conta(two, "Conta da casa", number="9", owners=(1, 2))
    Contas(two.store).change(ours, 1, 1, {}, {1: 1})
    dialog = await adding(await new_page(**PHONE))
    await button(dialog, "Pix").click()
    await shows(dialog, "Conta", "Conta da casa")
    await dialog.get_by_label("Quem recebeu").fill("Sabor Mineiro")
    await save(dialog, "45")
    assert await saved(two) == ("Conta da casa", None)
