"""The cartões in a real browser: their faturas in the Painel, the page of one, their form, and which cartão
in the form of a lançamento. On which fatura something falls is in test_cartoes.py."""

# ruff: noqa: F811 - pytest's fixtures are imported, and then asked for by name

from __future__ import annotations

import json

import pytest
from playwright.async_api import Locator, Page, expect

from nheww.cartoes import Cartoes
from tests.helpers import a_conta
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
    pick,
    playwright,
    top,
)
from tests.test_browser_look import right
from tests.test_browser_notifications import pushed, tapped, with_worker
from tests.test_painel import entry
from tests.test_painel_page import heading

pytestmark = pytest.mark.browser


@pytest.fixture
async def december(casa, bruno):
    """The 12th."""
    casa.pass_time(days=11)
    return casa


def cartao(casa, name: str = "Lua Azul", closes: int = 10, due: int = 17) -> int:
    return Cartoes(casa.store).add(name, closes, due, 2, conta=a_conta(casa.store)).id


async def bought(casa, amount: str, date: str, card: int | None = None, shop: str = "Sabor Mineiro", **more) -> int:
    number = await entry(casa, amount, date, shop=shop, method=more.pop("method", "credit_card"), **more)
    if card is not None:
        await casa.store.update_transaction(number, {"cartao_id": card}, by=1)
    return number


def button(page: Page | Locator, name: str) -> Locator:
    return page.get_by_role("button", name=name, exact=True)


def faturas(page: Page, name: str = "Lua Azul") -> Locator:
    return page.get_by_role("list", name=f"Faturas do cartão {name}").get_by_role("link")


def part(page: Page) -> Locator:
    return page.locator(".painel .cartoes")


async def opened(page: Page) -> None:
    await enter(page)
    await top(page).click()
    await expect(heading(page, "Dezembro")).to_be_visible()


async def test_one_is_registered_with_a_name_and_two_days_and_takes_what_was_there(december, new_page):
    await bought(december, "80", "2026-12-11")
    page = await new_page(**PHONE)
    await opened(page)
    await expect(part(page)).to_contain_text("Cadastre seus cartões em Contas e cartões.")
    a_conta(december.store)
    await part(page).get_by_role("link", name="Contas e cartões").click()
    await expect(heading(page, "Contas e cartões")).to_be_visible()
    await button(page, "Novo cartão da conta Conta da casa").click()
    dialog = page.get_by_role("dialog", name="Novo cartão")
    await button(dialog, "Salvar").click()
    await expect(dialog.get_by_role("alert")).to_have_text("Dê um nome para o cartão.")
    await expect(dialog.get_by_label("Nome")).to_be_focused()
    await dialog.get_by_label("Nome").fill("Lua Azul")
    await button(dialog, "Salvar").click()
    await expect(dialog.get_by_label("Dia em que a fatura fecha")).to_be_focused()
    await dialog.get_by_label("Dia em que a fatura fecha").select_option("31")
    await expect(dialog).to_contain_text("Nos meses mais curtos, fica no último dia.")
    await dialog.get_by_label("Dia em que a fatura fecha").select_option("10")
    await dialog.get_by_label("Dia em que a fatura vence").select_option("17")
    await expect(dialog.get_by_role("checkbox")).to_be_checked()
    await button(dialog, "Salvar").click()
    await expect(page.locator(".contas > [role=status]")).to_have_text("Cartão cadastrado.")
    await page.locator(".rail, .tabs").get_by_role("link", name="Painel").click()
    await expect(faturas(page)).to_have_count(2)
    now, following = faturas(page).nth(0), faturas(page).nth(1)
    await expect(now).to_contain_text("Fatura aberta R$ 80,00 Fecha em 10/01 e vence em 17/01. 1 lançamento.")
    await expect(following).to_contain_text("Próxima fatura R$ 0,00")
    # A month that is over has no fatura of now.
    await button(page, "Mês anterior").click()
    await expect(heading(page, "Novembro")).to_be_visible()
    await expect(part(page)).to_have_count(0)


async def test_a_fatura_opens_with_what_is_on_it_and_back_returns_to_it(december, new_page):
    card = cartao(december)
    await bought(december, "100", "2026-12-05", card, shop="Mercado Bom Cesto")
    await bought(december, "40", "2026-12-10", card)
    page = await new_page(**PHONE)
    await opened(page)
    await expect(faturas(page).nth(0)).to_contain_text("Fatura fechada R$ 100,00 Fechou em 10/12 e vence em 17/12. 1 lançamento.")
    await faturas(page).nth(1).click()
    await expect(page.get_by_role("heading", level=1)).to_have_text("Lua Azul: fatura que vence em 17 de janeiro de 2027")
    await expect(page.get_by_role("heading", level=1)).to_be_focused()
    shown = page.locator(".painel")
    await expect(shown.locator(".total")).to_have_text("R$ 40,00")
    await expect(shown).to_contain_text("Compras de 10 de dezembro a 9 de janeiro de 2027.")
    await expect(shown.locator(".entry")).to_have_count(1)
    await button(page, "Fatura anterior").click()
    await expect(shown.locator(".total")).to_have_text("R$ 100,00")
    await expect(shown.locator(".entry")).to_contain_text("Mercado Bom Cesto")
    await button(page, "Fatura seguinte").click()
    await expect(shown.locator(".total")).to_have_text("R$ 40,00")
    # What somebody excludes there leaves the total, and can be brought back in its place.
    await shown.locator(".entry").get_by_role("button", expanded=False).click()
    await button(shown, "Excluir").click()
    await button(shown, "Excluir").click()
    await expect(shown.locator(".total")).to_have_text("R$ 0,00")
    await button(shown, "Restaurar").click()
    await expect(shown.locator(".total")).to_have_text("R$ 40,00")
    await page.locator(".back").click()
    await expect(faturas(page).nth(1)).to_be_focused()


async def test_paying_says_what_is_left(december, new_page):
    card = cartao(december)
    await bought(december, "100", "2026-12-05", card)
    page = await new_page(**COMPUTER)
    await opened(page)
    closed = faturas(page).first
    await bought(december, "30", "2026-12-12", card, kind="transfer", category=None, method="pix", shop="Banco Lua")
    await expect(closed).to_contain_text("Já foram pagos R$ 30,00. Faltam R$ 70,00.")
    await bought(december, "70", "2026-12-12", card, kind="transfer", category=None, method="pix", shop="Banco Lua Azul")
    await expect(closed).to_contain_text("Fatura paga")
    await expect(page.locator(".summary .spending")).to_contain_text("R$ 100,00")


async def test_what_the_other_person_changes_meanwhile_is_asked_about(december, new_page):
    card = cartao(december)
    page = await new_page(**PHONE)
    await opened(page)
    await button(page, "Editar o cartão Lua Azul").click()
    dialog = page.get_by_role("dialog", name="Editar cartão")
    await dialog.get_by_label("Dia em que a fatura fecha").select_option("12")
    Cartoes(december.store).change(card, 1, 2, name="Lua Nova", closes=8)
    await expect(dialog.get_by_role("alert")).to_contain_text("Bruno mudou este cartão enquanto você editava.")
    await expect(dialog.get_by_label("Nome")).to_have_value("Lua Nova")
    await button(dialog, "Salvar").click()
    await button(dialog, "Manter o meu: Dia em que a fatura fecha").click()
    await button(dialog, "Salvar").click()
    await expect(part(page).get_by_role("status")).to_have_text("Cartão salvo.")
    assert (Cartoes(december.store).one(card).name, Cartoes(december.store).one(card).now.closes) == ("Lua Nova", 12)


async def test_a_day_that_cannot_be_is_said_at_its_field(december, new_page):
    cartao(december)
    page = await new_page(**PHONE)
    await opened(page)
    await button(page, "Editar o cartão Lua Azul").click()
    dialog = page.get_by_role("dialog", name="Editar cartão")
    due, closes = dialog.get_by_label("Dia em que a fatura vence"), dialog.get_by_label("Dia em que a fatura fecha")
    await closes.select_option(await due.input_value())
    await button(dialog, "Salvar").click()
    await expect(dialog.get_by_role("alert")).to_have_text("O vencimento não pode ser no mesmo dia em que a fatura fecha.")
    await expect(due).to_be_focused()
    # Either of the two puts it right.
    await closes.select_option("9")
    await expect(dialog.get_by_role("alert")).to_have_count(0)
    await button(dialog, "Salvar").click()
    await expect(part(page).get_by_role("status")).to_have_text("Cartão salvo.")


async def test_nobody_is_told_that_they_changed_it_themselves(december, new_page):
    card = cartao(december)
    page = await new_page(**PHONE)
    await opened(page)
    await button(page, "Editar o cartão Lua Azul").click()
    alerts = await answered_late(page, f"**/api/cartoes/{card}", "/api/cartoes")
    await page.get_by_label("Nome").fill("Lua Nova")
    await button(page, "Salvar").click()
    await expect(page.get_by_role("dialog")).to_have_count(0)
    assert alerts == [] and Cartoes(december.store).one(card).name == "Lua Nova"


async def test_removing_asks_first_and_touches_no_lancamento(december, new_page):
    card = cartao(december)
    number = await bought(december, "50", "2026-12-11", card)
    page = await new_page(**PHONE)
    await opened(page)
    await button(page, "Editar o cartão Lua Azul").click()
    await button(page, "Remover").click()
    await expect(page.get_by_role("dialog", name="Remover o cartão Lua Azul?")).to_contain_text("Os lançamentos continuam registrados, com o nome do cartão.")
    await button(page, "Voltar").click()
    await expect(page.get_by_label("Nome")).to_have_value("Lua Azul")
    await button(page, "Remover").click()
    await button(page, "Remover").click()
    await expect(page.get_by_role("dialog")).to_have_count(0)
    await expect(heading(page, "Dezembro")).to_be_focused()
    await expect(part(page).get_by_role("status")).to_have_text("Você removeu o cartão Lua Azul.")
    await expect(part(page).get_by_role("listitem")).to_have_count(0)
    assert (await december.store.get_transaction(number))["card"] == "Lua Azul"


async def test_the_form_asks_which_when_there_are_several(december, new_page):
    cartao(december)
    page = await new_page(**PHONE)
    await opened(page)

    async def adding(amount: str, method: str = "Crédito") -> Locator:
        await button(page, "Adicionar lançamento").click()
        dialog = page.get_by_role("dialog")
        await dialog.get_by_label("Valor em reais").fill(amount)
        await dialog.get_by_label("Quem recebeu").fill("Loja Moda Clara")
        if await button(dialog, "Casa").count():  # once it is among the most used
            await button(dialog, "Casa").click()
        else:
            await button(dialog, "Outra").click()
            await dialog.get_by_label("Outra categoria").select_option("Casa")
        await dialog.get_by_label("Descrição").fill("Compra")
        await button(dialog, method).click()
        return dialog

    # The only one there is needs no question, and can be denied.
    dialog = await adding("10")
    which = dialog.get_by_role("group", name="Cartão", exact=True)
    await expect(button(which, "Lua Azul")).to_have_attribute("aria-pressed", "true")
    await button(dialog, "Pix").click()
    await expect(which).to_have_count(0)
    await button(dialog, "Crédito").click()
    await button(dialog, "Salvar").click()
    await expect(faturas(page).first).to_contain_text("R$ 10,00")

    cartao(december, "Folha Verde", 5, 12)
    await expect(faturas(page, "Folha Verde")).to_have_count(2)
    dialog = await adding("25")
    await button(dialog, "Salvar").click()
    await expect(dialog.get_by_role("alert")).to_have_text("Escolha o cartão.")
    await button(which, "Folha Verde").click()
    await button(dialog, "Salvar").click()
    await expect(faturas(page, "Folha Verde").first).to_contain_text("R$ 25,00")
    dialog = await adding("36")
    await button(which, "Outro cartão").click()
    await button(dialog, "Salvar").click()
    await expect(part(page)).to_contain_text("1 compra no crédito está sem cartão e não aparece em nenhuma fatura.")


async def test_the_details_lead_to_the_fatura_and_the_form_moves_it(december, new_page):
    blue, _ = cartao(december), cartao(december, "Folha Verde", 5, 12)
    await bought(december, "50", "2026-12-11", blue)
    page = await new_page(**PHONE)
    await opened(page)
    await faturas(page).last.click()
    await expect(page.locator(".painel")).to_contain_text("Nenhum lançamento nesta fatura.")
    await button(page, "Fatura anterior").click()
    line = page.locator(".painel .entry")
    await line.get_by_role("button", expanded=False).click()
    await expect(line.locator("dl")).to_contain_text("CartãoLua Azul")
    await expect(line.get_by_role("link", name="Ver a fatura que vence em 17 de janeiro de 2027")).to_be_visible()
    await button(line, "Editar").click()
    await button(page.get_by_role("dialog"), "Folha Verde").click()
    await button(page, "Salvar").click()
    await expect(page.locator(".painel .total")).to_have_text("R$ 0,00")


async def test_a_transfer_may_say_whose_fatura_it_paid(december, new_page):
    card = cartao(december)
    await bought(december, "100", "2026-12-05", card)
    number = await bought(december, "100", "2026-12-12", kind="transfer", category=None, method="pix", shop="Banco Lua")
    page = await new_page(**PHONE)
    await opened(page)
    await page.goto(page.url.split("#")[0] + "#/painel/tudo/lancamentos?tipo=transfer")
    line = page.locator(".painel .entry")
    await line.get_by_role("button", expanded=False).click()
    await button(line, "Editar").click()
    which = page.get_by_role("group", name="Paga a fatura de qual cartão? (opcional)")
    await expect(button(which, "Lua Azul")).to_have_attribute("aria-pressed", "false")
    await button(which, "Lua Azul").click()
    await button(page, "Salvar").click()
    await expect(line.locator("dl")).to_contain_text("Pagou a faturaLua Azul")
    assert (await december.store.get_transaction(number))["card"] == "Lua Azul"
    assert Cartoes(december.store).fatura(Cartoes(december.store).one(card), "2026-12").left == 0


async def test_the_notification_opens_the_fatura(december, new_page):
    card = cartao(december)
    await bought(december, "100", "2026-12-05", card)
    page = await with_worker(new_page)
    notice = {"title": "nheww", "body": "Lua Azul: a fatura vence amanhã.", "place": None, "tag": "faturas-2026-12-17", "quiet": False, "address": f"#/painel/fatura/{card}-2026-12"}
    await pushed(page, json.dumps(notice))
    await tapped(page)
    await expect(page.get_by_role("heading", level=1)).to_have_text("Lua Azul: fatura que vence em 17 de dezembro")
    await expect(page.locator(".painel .entry")).to_have_count(1)
    await page.locator(".back").click()
    await expect(heading(page, "Dezembro")).to_be_visible()


@pytest.mark.parametrize("scheme", ["light", "dark"])
@pytest.mark.parametrize("screen", [PHONE, COMPUTER], ids=["phone", "computer"])
async def test_cartoes_are_accessible(december, new_page, screen, scheme):
    page = await new_page(**screen, color_scheme=scheme)
    size = screen["viewport"]
    base = ""

    async def check(name: str) -> None:
        await page.evaluate("document.fonts.ready")
        await page.evaluate(AXE.read_text(encoding="utf-8"))
        found = await page.evaluate("axe.run()")
        assert [(v["id"], [n["html"] for n in v["nodes"]]) for v in found["violations"]] == [], name
        for width in [size["width"], 320] if screen is PHONE else [size["width"]]:
            await page.set_viewport_size({"width": width, "height": size["height"]})
            await right(page)
            if SHOTS:
                section = part(page)
                if name.startswith("painel"):
                    await section.evaluate("e => e.scrollIntoView()")
                await page.screenshot(path=f"{SHOTS}/{name}-{width}-{scheme}.png", animations="disabled")
        await page.set_viewport_size(size)

    await opened(page)
    base = page.url.split("#")[0]
    await expect(part(page)).to_be_visible()
    await check("painel-none")
    blue = cartao(december, "Lua Azul da casa toda e do trabalho")
    green = cartao(december, "Folha Verde", 5, 13)
    await bought(december, "123456.78", "2026-12-05", blue, shop="Construtora Horizonte Azul e Filhos")
    await bought(december, "146.50", "2026-12-11", blue, shop="Mercado Bom Cesto")
    await bought(december, "3456.78", "2026-12-12", blue, kind="transfer", category=None, method="pix", shop="Banco Lua")
    await bought(december, "89.90", "2026-12-02", green)
    await bought(december, "89.90", "2026-12-06", green, kind="transfer", category=None, method="pix", shop="Banco Folha")
    await bought(december, "60", "2026-12-12", green, kind="refund", category="Casa", shop="Loja Moda Clara")
    await bought(december, "77", "2026-12-12")
    await expect(part(page)).to_contain_text("1 compra no crédito está sem cartão")
    await expect(faturas(page, "Folha Verde").first).to_contain_text("Fatura paga")
    await expect(faturas(page, "Folha Verde").nth(1)).to_contain_text("crédito de R$ 60,00")
    await check("painel-some")
    await button(page, "Editar o cartão Folha Verde").click()
    await expect(page.get_by_label("Nome")).to_have_value("Folha Verde")
    await check("form-edit")
    await button(page, "Remover").click()
    await check("form-removing")
    await page.keyboard.press("Escape")
    await page.goto(f"{base}#/painel/fatura/{blue}-2026-12")
    await expect(page.locator(".painel .total")).to_have_text("R$ 123.456,78")
    await check("fatura")
    await page.locator(".painel .entry").get_by_role("button", expanded=False).click()
    await expect(page.locator(".painel dl")).to_contain_text("Descrição")
    await check("details")
    await button(page.locator(".painel"), "Editar").click()
    await expect(page.get_by_role("dialog").get_by_role("group", name="Cartão", exact=True)).to_be_visible()
    if SHOTS:
        await page.get_by_role("dialog").get_by_role("group", name="Cartão", exact=True).scroll_into_view_if_needed()
    await check("entry-form")


async def test_the_kind_is_corrected_in_the_form(december, new_page):
    _, other = cartao(december), cartao(december, "Folha Verde", 5, 12)
    number = await bought(december, "100", "2026-12-12", kind="income", category=None, method="pix", shop="Banco Lua")
    page = await new_page(**PHONE)
    await opened(page)

    async def form(of: str):
        await page.goto(page.url.split("#")[0] + f"#/painel/tudo/lancamentos?tipo={of}")
        line = page.locator(".painel .entry")
        if not await line.locator("dl").count():
            await line.get_by_role("button", expanded=False).click()
        await button(line, "Editar").click()
        return page.get_by_role("dialog")

    async def has(**said) -> None:
        await expect(page.get_by_role("dialog")).to_have_count(0)
        entry = await december.store.get_transaction(number)
        assert {name: entry[name] for name in said} == said

    dialog = await form("income")
    kinds = dialog.get_by_role("group", name="Tipo")
    await expect(button(kinds, "Receita")).to_have_attribute("aria-pressed", "true")
    await button(kinds, "Gasto").click()
    await expect(dialog.get_by_label("Quem recebeu")).to_have_value("Banco Lua")
    await button(dialog, "Crédito").click()
    await button(dialog, "Salvar").click()
    await expect(dialog.get_by_role("alert")).to_have_text("Escolha o cartão.")
    await button(dialog, "Lua Azul").click()
    await button(dialog, "Salvar").click()
    await expect(dialog.get_by_role("alert")).to_have_text("Escolha uma categoria.")
    await pick(dialog, "Categoria", "Nova categoria…")
    await dialog.get_by_label("Nome da nova categoria").fill("Roupas")
    await button(dialog, "Salvar").click()
    await has(kind="expense", card="Lua Azul", categories=["Roupas"])
    if SHOTS:
        await form("expense")
        await page.screenshot(path=f"{SHOTS}/b4-kind.png")
        await button(page.get_by_role("dialog"), "Cancelar").click()
    # The cartão it was bought with is not one whose fatura it pays.
    dialog = await form("expense")
    await button(dialog, "Transferência interna").click()
    await expect(button(dialog.get_by_role("group", name="Paga a fatura de qual cartão? (opcional)"), "Lua Azul")).to_have_attribute("aria-pressed", "false")
    await button(dialog, "Salvar").click()
    await has(kind="transfer", card=None)
    await december.store.update_transaction(number, {"cartao_id": other}, by=1)
    # And the other way, also when it is the same one.
    dialog = await form("transfer")
    await button(dialog, "Estorno").click()
    await button(dialog, "Folha Verde").click()
    await button(dialog, "Salvar").click()
    await has(kind="refund", card="Folha Verde")


async def test_the_kind_of_what_is_in_parcelas_is_not_offered(december, new_page):
    await december.store.update_transaction(await bought(december, "300", "2026-12-12"), {"installments": 3}, by=1)
    page = await new_page(**PHONE)
    await opened(page)
    await page.goto(page.url.split("#")[0] + "#/painel/2026-12/lancamentos?tipo=expense")
    line = page.locator(".painel .entry")
    await line.get_by_role("button", expanded=False).click()
    await button(line, "Editar").click()
    dialog = page.get_by_role("dialog")
    await expect(dialog.get_by_label("Descrição")).to_be_visible()
    await expect(dialog.get_by_role("group", name="Tipo")).to_have_count(0)
