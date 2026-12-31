"""A conta and a cartão that were asked for in the conversa, in a real browser: the line opens the form at what is empty, and
the button that removes opens it at the question. What the program does is in test_asked_contas.py."""

# ruff: noqa: F811 - pytest's fixtures are imported, and then asked for by name

from __future__ import annotations

import pytest
from playwright.async_api import expect

from nheww.cartoes import Cartoes, Digits
from nheww.contas import Contas, Given
from nheww.conversa import StoredConversa
from nheww.models import Kept, Opens, OutRemoval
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
from tests.test_browser_asked_for import line
from tests.test_browser_cartoes import button

pytestmark = pytest.mark.browser

CONTA = "Conta cadastrada: Banco Lua, conta corrente de Ana. É a principal de Ana. Para completar com a agência e o número, toque em Editar."
CARTAO = "Cartão cadastrado: Lua Azul, fecha no dia 3 e vence no dia 10, pago pela conta Banco Lua. Para completar com os finais, toque em Editar."


@pytest.fixture
async def made(casa, bruno) -> dict[Kept, int]:
    conta = Contas(casa.store).add(Given("Banco Lua", "Banco Lua", "checking", (1,)), 1).id
    cartao = Cartoes(casa.store).add("Lua Azul", 3, 10, 1, conta=conta).id
    found: dict[Kept, int] = {"conta": conta, "cartao": cartao}
    for what, said in (("conta", CONTA), ("cartao", CARTAO)):
        await StoredConversa(casa.store).show_change(f"✅ {said}", Opens(what, found[what]), person=2)
    return found


async def asked_to_remove(casa, made) -> None:
    for what, said in (("conta", "Remover a conta Banco Lua?"), ("cartao", "Remover o cartão Lua Azul?")):
        await StoredConversa(casa.store).offer_removal(OutRemoval(Opens(what, made[what]), said), person=2)


async def test_the_line_of_a_conta_opens_its_form_at_what_is_empty(casa, made, new_page):
    page = await new_page(**PHONE)
    await enter(page)
    start = button(line(page, "Conta cadastrada"), "Editar a conta")
    await start.click()
    dialog = page.get_by_role("dialog", name="Editar conta")
    agency, number = dialog.get_by_label("Agência"), dialog.get_by_label("Número")
    await expect(agency).to_be_focused()
    await expect(agency).to_be_in_viewport()
    await agency.fill("0417")
    await button(dialog, "Salvar").click()
    await expect(page.get_by_role("dialog")).to_have_count(0)
    await expect(start).to_be_focused()
    await start.click()
    await expect(number).to_be_focused()
    await number.fill("83261-5")
    await button(dialog, "Salvar").click()
    await expect(page.get_by_role("dialog")).to_have_count(0)
    [conta] = Contas(casa.store).all()
    assert (conta.given.agency, conta.given.number) == ("0417", "83261-5")
    # With nothing left to fill in it opens as anywhere else.
    await start.click()
    await expect(dialog.get_by_role("heading", name="Editar conta")).to_be_focused()


async def test_the_line_of_a_cartao_opens_its_form_at_the_digits(casa, made, new_page):
    page = await new_page(**PHONE)
    await enter(page)
    start = button(line(page, "Cartão cadastrado"), "Editar o cartão")
    await start.click()
    dialog = page.get_by_role("dialog", name="Editar cartão")
    await expect(button(dialog, "Adicionar final")).to_be_focused()
    await button(dialog, "Adicionar final").click()
    await dialog.get_by_label("Final", exact=True).fill("1234")
    await dialog.get_by_label("Quem usa").select_option("Ana")
    await button(dialog, "Salvar").click()
    await expect(page.get_by_role("dialog")).to_have_count(0)
    assert Cartoes(casa.store).all()[0].digits == (Digits("1234", "additional", 1, "Ana"),)


async def test_both_are_removed_from_the_button_the_cartao_first(casa, made, new_page):
    await asked_to_remove(casa, made)
    page = await new_page(**PHONE)
    await enter(page)
    await button(page, "Remover a conta").click()
    dialog = page.get_by_role("dialog")
    await expect(dialog).to_contain_text("Esta conta paga o cartão Lua Azul.")
    await expect(button(dialog, "Remover")).to_have_count(0)
    await button(dialog, "Fechar").click()
    for name, said in (("o cartão", "Ana removeu o cartão Lua Azul."), ("a conta", "Ana removeu a conta Banco Lua.")):
        await button(page, f"Remover {name}").click()
        await button(dialog, "Remover").click()
        await expect(page.get_by_role("dialog")).to_have_count(0)
        await expect(page.get_by_text(said)).to_be_visible()
        await expect(button(page, f"Remover {name}")).to_have_count(0)
    await button(line(page, "Conta cadastrada"), "Editar a conta").click()
    await expect(dialog).to_contain_text("Esta conta não está mais na lista.")


@pytest.mark.parametrize("scheme", ["light", "dark"])
@pytest.mark.parametrize("screen", [PHONE, COMPUTER], ids=["phone", "computer"])
async def test_the_lines_and_the_forms_on_every_screen(casa, made, new_page, screen, scheme):
    await asked_to_remove(casa, made)
    page = await new_page(**screen, color_scheme=scheme)
    await enter(page)
    at = f"{'phone' if screen is PHONE else 'computer'}-{scheme}"

    async def shot(name: str) -> None:
        if SHOTS:
            await page.screenshot(path=f"{SHOTS}/contas-{name}-{at}.png")

    await expect(button(page, "Remover o cartão")).to_be_visible()
    await shot("lines")
    await accessible(page, "conversa", screen, scheme)
    for opener, name in (("Editar a conta", "conta"), ("Editar o cartão", "cartao"), ("Remover o cartão", "removing")):
        await button(page, opener).click()
        dialog = page.get_by_role("dialog")
        await expect(button(dialog, "Remover" if name == "removing" else "Salvar")).to_be_visible()
        await page.wait_for_timeout(300)
        await shot(name)
        await button(dialog, "Voltar" if name == "removing" else "Cancelar").click()
        if name != "removing":
            await expect(dialog).to_have_count(0)
