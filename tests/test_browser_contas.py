"""The contas in a real browser: "Contas e cartões", with each conta and the cartões it pays, and the forms of
both. What the program accepts is in test_contas.py; the faturas are in test_browser_cartoes.py."""

# ruff: noqa: F811 - pytest's fixtures are imported, and then asked for by name

from __future__ import annotations

import pytest
from playwright.async_api import Locator, Page, expect

from nheww.cartoes import Cartoes, Digits
from nheww.contas import Contas, Given
from tests.test_browser import (  # noqa: F401
    AXE,
    COMPUTER,
    PHONE,
    SHOTS,
    answered_late,
    bruno,
    casa,
    chromium,
    dev,
    enter,
    new_page,
    playwright,
)
from tests.test_browser_cartoes import bought, button, december  # noqa: F401
from tests.test_browser_look import right
from tests.test_painel_page import heading

pytestmark = pytest.mark.browser

LONG = "Cooperativa de Crédito dos Servidores e Moradores da Serra Azul"


def conta(casa, name: str = "Conta da Ana", bank: str = "Banco Lua", number: str = "83261-5", owners=(1,), **more) -> int:
    return Contas(casa.store).add(Given(name, bank, more.pop("kind", "checking"), owners, "0417", number, **more), 2).id


def group(page: Page, name: str) -> Locator:
    return page.get_by_role("group", name=name, exact=True)


def done(page: Page) -> Locator:
    return page.locator(".contas > [role=status]")


async def opened(page: Page) -> None:
    await enter(page)
    await page.goto(page.url.split("#")[0] + "#/contas")
    await expect(heading(page, "Contas e cartões")).to_be_visible()


async def test_a_conta_is_registered_and_then_a_cartao_that_it_pays(december, new_page):
    page = await new_page(**PHONE)
    await opened(page)
    await expect(page.locator(".contas")).to_contain_text("Comece por uma conta do banco, em Nova conta.")
    await button(page, "Nova conta").click()
    dialog = page.get_by_role("dialog", name="Nova conta")
    await button(dialog, "Salvar").click()
    await expect(dialog.get_by_role("alert")).to_have_text("Dê um nome para a conta.")
    await dialog.get_by_label("Nome").fill("Conta do Caio")
    await button(dialog, "Salvar").click()
    await expect(dialog.get_by_role("alert")).to_have_text("Escreva o nome do banco.")
    await expect(dialog.get_by_label("Banco")).to_be_focused()
    await dialog.get_by_label("Banco").fill("Banco Lua")
    await button(dialog, "Poupança").click()
    await expect(dialog.get_by_role("checkbox", name="Ana")).to_be_checked()  # whoever is registering it
    await dialog.get_by_role("checkbox", name="Ana").uncheck()
    await button(dialog, "Salvar").click()
    await expect(dialog.get_by_role("alert")).to_have_text("Escolha de quem é a conta.")
    await expect(dialog.get_by_role("checkbox", name="Ana")).to_be_focused()
    await dialog.get_by_role("checkbox", name="Ana").check()
    await dialog.get_by_role("checkbox", name="Bruno").check()
    await dialog.get_by_label("Número").fill("não sei")
    await button(dialog, "Salvar").click()
    await expect(dialog.get_by_role("alert")).to_have_text("Escreva só os números, com o traço se tiver: 12345-6.")
    await dialog.get_by_label("Número").fill("83261-5")
    await dialog.get_by_label("Titulares").fill("CAIO SOUZA LIMA\n")
    await button(dialog, "Salvar").click()
    await expect(done(page)).to_have_text("Conta cadastrada.")
    one = group(page, "Conta do Caio")
    await expect(one).to_contain_text("Banco Lua, final 2615")
    await expect(one).to_contain_text("Poupança de Ana e Bruno, em nome de CAIO SOUZA LIMA")

    await button(page, "Novo cartão da conta Conta do Caio").click()
    dialog = page.get_by_role("dialog", name="Novo cartão")
    await dialog.get_by_label("Nome").fill("Lua Azul")
    await expect(dialog.get_by_label("Conta que paga a fatura")).to_have_value("1")
    await dialog.get_by_label("Dia em que a fatura fecha").select_option("10")
    await dialog.get_by_label("Dia em que a fatura vence").select_option("17")
    digits = dialog.get_by_role("group", name="Finais do cartão (opcional)")
    await digits.get_by_label("Final", exact=True).fill("12 3")
    await button(dialog, "Salvar").click()
    await expect(dialog.get_by_role("alert")).to_have_text("Escreva os 4 últimos números do cartão.")
    await expect(digits.get_by_label("Final", exact=True)).to_be_focused()
    await digits.get_by_label("Final", exact=True).fill("1234")
    await button(dialog, "Salvar").click()
    await expect(dialog.get_by_role("alert")).to_have_text("Escolha quem usa o final 1234.")
    await expect(digits.get_by_label("Quem usa")).to_be_focused()
    await digits.get_by_label("Quem usa").select_option("Ana")
    await button(digits, "Adicionar final").click()
    await expect(digits.get_by_label("Final", exact=True).nth(1)).to_be_focused()
    await digits.get_by_label("Final", exact=True).nth(1).fill("5678")
    await digits.get_by_label("Quem usa").nth(1).select_option("Outra pessoa")
    await button(dialog, "Salvar").click()
    await expect(done(page)).to_have_text("Cartão cadastrado.")
    await expect(group(page, "Lua Azul")).to_contain_text("Finais 1234 (Ana) e 5678 (adicional)")
    await expect(one.get_by_role("list", name="Faturas do cartão Lua Azul")).to_be_visible()


async def test_a_cartao_moves_to_another_conta_and_then_the_first_can_go(december, new_page):
    first, second = conta(december), conta(december, "Conta da casa", number="9", owners=(1, 2))
    Cartoes(december.store).add("Lua Azul", 10, 17, 1, conta=first, digits=[Digits("1234", "holder", 1)])
    page = await new_page(**COMPUTER)
    await opened(page)
    await button(page, "Editar a conta Conta da Ana").click()
    await button(page, "Remover").click()
    dialog = page.get_by_role("dialog", name="Remover a conta Conta da Ana?")
    await expect(dialog).to_contain_text("Esta conta paga o cartão Lua Azul. Para remover a conta, primeiro passe o cartão para outra conta ou remova o cartão.")
    await expect(button(dialog, "Remover")).to_have_count(0)
    await page.keyboard.press("Escape")
    await button(page, "Editar o cartão Lua Azul").click()
    await page.get_by_role("dialog").get_by_label("Conta que paga a fatura").select_option("Conta da casa")
    await button(page, "Salvar").click()
    await expect(group(page, "Conta da casa").get_by_role("group", name="Lua Azul")).to_be_visible()
    assert Cartoes(december.store).all()[0].conta == second
    await button(page, "Editar a conta Conta da Ana").click()
    await button(page, "Remover").click()
    await button(page, "Remover").click()
    await expect(done(page)).to_have_text("Você removeu a conta Conta da Ana.")
    await expect(group(page, "Conta da Ana")).to_have_count(0)


async def test_what_the_other_person_changes_meanwhile_is_asked_about(december, new_page):
    number = conta(december)
    page = await new_page(**PHONE)
    await opened(page)
    await button(page, "Editar a conta Conta da Ana").click()
    dialog = page.get_by_role("dialog", name="Editar conta")
    await expect(dialog.get_by_label("Agência")).to_have_value("0417")
    await dialog.get_by_label("Banco").fill("Banco Sol")
    await dialog.get_by_role("checkbox", name="Bruno").check()
    Contas(december.store).change(number, 1, 2, {"name": "Conta da casa", "bank": "Banco Terra"})
    await expect(dialog.get_by_role("alert")).to_contain_text("Bruno mudou esta conta enquanto você editava.")
    await expect(dialog.get_by_label("Nome")).to_have_value("Conta da casa")
    await expect(dialog).to_contain_text("Mudou para Banco Terra")
    await button(dialog, "Manter o meu: Banco").click()
    await button(dialog, "Salvar").click()
    await expect(done(page)).to_have_text("Conta salva.")
    now = Contas(december.store).one(number).given
    assert (now.name, now.bank, now.owners, now.number) == ("Conta da casa", "Banco Sol", (1, 2), "83261-5")


async def test_the_digits_of_another_cartao_are_said_at_their_line(december, new_page):
    first = conta(december)
    Cartoes(december.store).add("Lua Azul", 10, 17, 1, conta=first, digits=[Digits("1234", "holder", 1)])
    Cartoes(december.store).add("Folha Verde", 5, 12, 1, conta=first, digits=[Digits("5678", "holder", 1)])
    page = await new_page(**PHONE)
    await opened(page)
    await button(page, "Editar o cartão Folha Verde").click()
    dialog = page.get_by_role("dialog")
    await button(dialog, "Adicionar final").click()
    await dialog.get_by_label("Final", exact=True).nth(1).fill("1234")
    await dialog.get_by_label("Quem usa").nth(1).select_option("Bruno")
    await button(dialog, "Salvar").click()
    await expect(dialog.get_by_role("alert")).to_have_text("O final 1234 já está no cartão Lua Azul.")
    await expect(dialog.get_by_label("Final", exact=True).nth(1)).to_be_focused()
    await button(dialog, "Tirar o final 1234").click()
    await expect(button(dialog, "Adicionar final")).to_be_focused()
    await button(dialog, "Tirar o final 5678").click()
    await button(dialog, "Salvar").click()
    await expect(done(page)).to_have_text("Cartão salvo.")
    assert [one.digits for one in Cartoes(december.store).all()][1] == ()


async def test_nobody_is_told_that_they_changed_it_themselves(december, new_page):
    number = conta(december)
    page = await new_page(**PHONE)
    await opened(page)
    await button(page, "Editar a conta Conta da Ana").click()
    alerts = await answered_late(page, f"**/api/contas/{number}", "/api/contas")
    await page.get_by_label("Nome").fill("Conta nova")
    await button(page, "Salvar").click()
    await expect(page.get_by_role("dialog")).to_have_count(0)
    assert alerts == []


@pytest.mark.parametrize("scheme", ["light", "dark"])
@pytest.mark.parametrize("screen", [PHONE, COMPUTER], ids=["phone", "computer"])
async def test_contas_are_accessible(december, new_page, screen, scheme):
    page = await new_page(**screen, color_scheme=scheme)
    size = screen["viewport"]

    async def check(name: str) -> None:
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

    await opened(page)
    await check("none")
    anas = conta(december)
    ours = conta(december, "Conta da casa e das despesas do dia a dia", LONG, "0012-9", (1, 2), holders=("ANA SOUZA", "BRUNO LIMA"))
    conta(december, "Mesada do Caio", number="77120", kind="savings", holders=("CAIO SOUZA LIMA",))
    kept = Cartoes(december.store)
    blue = kept.add("Lua Azul", 10, 17, 1, conta=anas, digits=[Digits("1234", "holder", 1), Digits("5678", "virtual", 1), Digits("4321", "additional")]).id
    kept.add("Folha Verde", 5, 12, 1, conta=ours, digits=[Digits("9876", "holder", 2)])
    kept.add("Mercado Bom Cesto", 20, 27, 1, conta=ours)
    await bought(december, "1246.50", "2026-12-11", blue, shop="Mercado Bom Cesto")
    await bought(december, "77", "2026-12-12")
    await expect(page.locator(".contas")).to_contain_text("1 compra no crédito está sem cartão")
    await expect(group(page, "Mesada do Caio")).to_be_visible()
    await check("some")
    if SHOTS:
        await page.locator(".contas > .loose").scroll_into_view_if_needed()
        await page.screenshot(path=f"{SHOTS}/some-below-{size['width']}-{scheme}.png", animations="disabled")
    await button(page, "Nova conta").click()
    await expect(page.get_by_label("Nome")).to_be_visible()
    await button(page, "Salvar").click()
    await check("conta-new")
    await page.keyboard.press("Escape")
    await button(page, "Editar a conta Conta da casa e das despesas do dia a dia").click()
    await expect(page.get_by_label("Banco")).to_have_value(LONG)
    await check("conta-edit")
    await page.get_by_label("Titulares").scroll_into_view_if_needed()
    await check("conta-edit-below")
    await button(page, "Remover").click()
    await check("conta-stays")
    await page.keyboard.press("Escape")
    await button(page, "Novo cartão da conta Mesada do Caio").click()
    await expect(page.get_by_label("Quem usa")).to_have_value("1")  # the only one whose conta it is
    await check("cartao-new")
    await page.keyboard.press("Escape")
    await button(page, "Editar o cartão Lua Azul").click()
    await expect(page.get_by_label("Nome")).to_have_value("Lua Azul")
    await check("cartao-edit")
    await button(page, "Adicionar final").click()
    await button(page, "Salvar").scroll_into_view_if_needed()
    await check("cartao-digits")
