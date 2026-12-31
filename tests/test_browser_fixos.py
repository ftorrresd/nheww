"""Fixos in a real browser: the line of a previsto in the conversa and in the Painel, its words next to the
ones of a pending lançamento and of a parcela to come, and the page where they are kept. What the program
does is in test_fixos.py."""

# ruff: noqa: F811 - pytest's fixtures are imported, and then asked for by name

from __future__ import annotations

import pytest
from playwright.async_api import Locator, Page, expect

from nheww.conversa import StoredConversa
from nheww.fixos import Given, create
from nheww.models import Device
from nheww.previstos import Terms, offer_said
from tests.helpers import ANA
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
    file_under,
    new_page,
    picked,
    playwright,
    top,
)
from tests.test_painel_page import figure, heading

pytestmark = pytest.mark.browser

RENT = Given("Aluguel", "Imobiliária Sol", ("Casa",), 5, 240000, False)
POWER = Given("Luz", "Energia do Vale", ("Contas",), 5, 21000, True)
SALARY = Given("Salário", "Horizonte Azul", (), 5, 520000, False)


def fixo(casa, given: Given, kind: str = "expense", month: str = "2026-12") -> int:
    return create(casa.store, Device(1, ANA, "Celular", casa.now, casa.now), kind, month, given)


@pytest.fixture
async def due(casa, bruno):
    """It is 5 December, and three are due."""
    fixo(casa, RENT)
    fixo(casa, POWER)
    fixo(casa, SALARY, "income")
    casa.pass_time(days=4)
    await casa.tick()
    return casa


def item(page: Page, name: str) -> Locator:
    return page.locator(".conversa .message").filter(has=page.locator("b", has_text=name))


def button(where, name: str) -> Locator:
    return where.get_by_role("button", name=name, exact=True)


async def test_one_tap_confirms_and_the_line_is_the_lancamento_on_every_device(due, new_page):
    page, other = await new_page(**PHONE), await new_page(**COMPUTER)
    await enter(page)
    await enter(other)
    await expect(item(other, "Aluguel")).to_contain_text("Previsto para hoje")
    await button(item(page, "Aluguel"), "Já paguei").click()
    for one in (page, other):
        await expect(item(one, "Imobiliária Sol")).to_contain_text("2.400,00")
        await expect(item(one, "Aluguel")).to_have_count(0)
    # Of one that varies the real amount is asked for.
    luz = item(page, "Luz")
    await expect(luz).to_contain_text("cerca de")
    await button(luz, "Já paguei").click()
    await expect(luz.get_by_label("Quanto foi?")).to_be_focused()
    await button(luz, "Registrar").click()
    await expect(luz.get_by_role("alert")).to_have_text("Escreva o valor assim: 1.234,56.")
    await luz.get_by_label("Quanto foi?").fill("198,75")
    await page.keyboard.press("Enter")
    await expect(item(page, "Energia do Vale")).to_contain_text("198,75")
    # The other one, in the Painel, sees both there and in the figures.
    await top(other).click()
    await expect(figure(other, "Saiu")).to_contain_text("2.598,75")


async def test_none_this_month_can_be_undone(due, new_page):
    page = await new_page(**PHONE)
    await enter(page)
    salary = item(page, "Salário")
    await button(salary, "Não teve este mês").click()
    await expect(salary).to_contain_text("Não teve em dezembro")
    await button(salary, "Desfazer").click()
    await button(salary, "Já caiu").click()
    await expect(item(page, "Horizonte Azul")).to_contain_text("5.200,00")


async def test_without_a_connection_nothing_is_confirmed_and_it_says_so(due, new_page):
    page = await new_page(**PHONE)
    await enter(page)
    await page.context.set_offline(True)
    await button(item(page, "Aluguel"), "Já paguei").click()
    await expect(item(page, "Aluguel").get_by_role("alert")).to_contain_text("Sem conexão")
    await page.context.set_offline(False)
    await button(item(page, "Aluguel"), "Já paguei").click()
    await expect(item(page, "Imobiliária Sol")).to_be_visible()


async def test_the_painel_makes_changes_and_ends_one(casa, bruno, new_page):
    page = await new_page(**PHONE)
    await enter(page)
    await top(page).click()
    await figure(page, "Editar fixos").click()
    await expect(heading(page, "Fixos")).to_be_focused()
    await button(page, "Novo fixo").click()
    form = page.get_by_role("dialog", name="Novo fixo")
    await form.get_by_label("Nome").fill("Aluguel")
    await form.get_by_label("Valor", exact=True).fill("2.400")
    await file_under(form, "Casa")
    await form.get_by_label("Dia do mês").select_option("5")
    await button(form, "Salvar").click()
    await expect(form.get_by_role("alert")).to_have_text("Escreva quem recebe ou quem paga.")
    await expect(form.get_by_label("Quem recebe")).to_be_focused()
    await form.get_by_label("Quem recebe").fill("Imobiliária Sol")
    await button(form, "Salvar").click()
    await expect(form).to_have_count(0)
    row = page.get_by_role("list", name="Fixos").get_by_role("button", name="Aluguel")
    await expect(row).to_contain_text("Todo dia 5")

    await row.click()
    form = page.get_by_role("dialog", name="Editar fixo")
    await form.get_by_label("Valor", exact=True).fill("2.600")
    await form.get_by_label("Vale a partir de").select_option("2027-03")
    await button(form, "Salvar").click()
    await expect(row).to_contain_text("Muda em março de 2027")
    await expect(row).to_contain_text("2.400,00")

    await row.click()
    await button(page, "Encerrar").click()
    asked = page.get_by_role("dialog", name="Encerrar Aluguel")
    await asked.get_by_label("Não tem mais a partir de").select_option("2026-12")
    await button(asked, "Encerrar").click()
    await expect(page.locator(".painel [role=status]")).to_have_text("Aluguel sai dos fixos a partir de dezembro de 2026.")
    await expect(row).to_have_count(0)


async def offers(casa) -> None:
    terms = Terms("2027-01", "Internet", "Rede Clara", ("Contas",), (), 12, 11990, False)
    said = {name: getattr(terms, name) for name in ("name", "counterparty", "categories", "day", "cents", "varies")}
    await casa.store.offer_fixo("create", "2027-01", offer_said("create", "expense", terms, "2027-01"), terms=said | {"kind": "expense"}, user_id=1)
    await casa.store.offer_fixo("end", "2027-01", "Encerrar o fixo Aluguel? Não conto mais com ele a partir de janeiro de 2027.", fixo=1, user_id=1)


async def test_the_buttons_nheww_places(due, new_page):
    await offers(due)
    page = await new_page(**PHONE)
    await enter(page)
    await button(page, "Criar").click()
    await expect(page.get_by_text("Ana criou o fixo Internet: R$ 119,90 todo dia 12")).to_be_visible()
    await button(page, "Encerrar").click()
    await expect(button(page, "Não encerrar")).to_be_focused()
    await page.keyboard.press("Escape")
    await expect(button(page, "Encerrar")).to_be_focused()
    await page.keyboard.press("Enter")
    await button(page.get_by_role("alertdialog"), "Encerrar").click()
    await expect(page.get_by_text("Ana encerrou o fixo Aluguel.")).to_be_visible()
    await expect(page.get_by_role("alertdialog")).to_have_count(0)


@pytest.mark.parametrize("scheme", ["light", "dark"])
@pytest.mark.parametrize("screen", [PHONE, COMPUTER], ids=["phone", "computer"])
async def test_the_three_that_are_only_expected_are_told_apart_and_all_is_accessible(due, new_page, screen, scheme):
    """A previsto, a pending lançamento and a parcela to come."""
    casa = due
    store = casa.store

    async def seen(name: str, title: str) -> None:
        await expect(page.get_by_role("heading", name=title)).to_be_visible()
        if SHOTS:
            await page.screenshot(path=f"{SHOTS}/{name}-{'phone' if screen is PHONE else 'computer'}-{scheme}.png")
        await accessible(page, title, screen, scheme)

    category = (await store.resolve_category("Casa"))[0]
    thread = await store.create_thread(1)
    draft = {"kind": "expense", "amount": "90.00", "counterparty": "Loja Verde", "date": "2026-12-05", "currency": "BRL"}
    await StoredConversa(store).ask("O que você comprou na Loja Verde, Ana?", ["Roupas", "Casa"], draft=draft, person=1, thread_id=thread, told_at=casa.now)
    await store.insert_transaction(
        kind="expense", amount=80, currency="BRL", occurred_at=casa.now.replace(year=2027, month=1), description="Taxa",
        counterparty="Cartório Central", method="boleto", user_id=1, category_ids=[category], created_by=1,
    )  # fmt: skip
    await offers(casa)
    casa.pass_time(days=3)
    await casa.tick()
    page = await new_page(**screen, color_scheme=scheme)
    await enter(page)
    await expect(item(page, "Aluguel")).to_contain_text("Atrasado: era para o dia 5")
    await expect(item(page, "Salário")).to_contain_text("Ainda não caiu: era para o dia 5")
    await expect(item(page, "Loja Verde")).to_contain_text("Ainda não registrado")
    await button(item(page, "Luz"), "Já paguei").click()
    await button(item(page, "Salário"), "Não teve este mês").click()
    await expect(item(page, "Salário")).to_contain_text("Não teve em dezembro")
    await seen("conversa", "Conversa")
    await top(page).click()
    expected = page.get_by_role("list", name="Fixos")
    await expect(expected.get_by_role("button", name="Salário")).to_contain_text("Não teve em dezembro")
    await expected.get_by_role("button", name="Aluguel").click()
    await button(expected, "Já paguei").scroll_into_view_if_needed()
    await seen("painel", "Dezembro")
    await figure(page, "Editar fixos").click()
    await expect(button(page, "Novo fixo")).to_be_visible()
    await seen("lista", "Fixos")
    await page.get_by_role("list", name="Fixos").get_by_role("button", name="Luz").click()
    await expect(picked(page.get_by_role("dialog"), "Categorias")).to_have_text("Contas")
    await seen("editar", "Editar fixo")
    await button(page.get_by_role("dialog"), "Encerrar").click()
    await seen("encerrar", "Encerrar Luz")
