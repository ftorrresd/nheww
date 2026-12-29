"""The Painel in a real browser, like test_browser.py: over the conversa, which stays as it was. What its figures are is in test_painel.py."""

# ruff: noqa: F811 - pytest's fixtures are imported, and then asked for by name

from __future__ import annotations

import re

import pytest
from playwright.async_api import Locator, Page, expect

from tests.helpers import excluded
from tests.test_browser import (  # noqa: F401
    COMPUTER,
    PHONE,
    accessible,
    bruno,
    bubbles,
    casa,
    chromium,
    dev,
    enter,
    field,
    go,
    many,
    new_page,
    on_screen,
    pick,
    playwright,
    said,
    scroll,
    stored,
    top,
)
from tests.test_installed import installed, on_the_device, opened_again
from tests.test_painel import a_month, entry

pytestmark = pytest.mark.browser


@pytest.fixture
async def december(casa, bruno):
    """The 18th: 5.200,00 in and 760,50 out this month, and other months around it."""
    casa.pass_time(days=17)
    await a_month(casa)
    await entry(casa, "320", "2026-11-10")
    await entry(casa, "100", "2026-03-31")
    await entry(casa, "900", "2027-01-05", category="Casa")
    return casa


def heading(page: Page, name: str) -> Locator:
    return page.get_by_role("heading", name=name, exact=True, level=1)


def month(page: Page, name: str) -> Locator:
    return page.get_by_role("group", name="Gastos por mês").get_by_role("button", name=name)


def figure(page: Page, name: str) -> Locator:
    return page.locator(".painel").get_by_role("link", name=name)


def amounts(page: Page) -> Locator:
    return page.get_by_role("list", name="Lançamentos").locator(".amount")


async def opened(page: Page) -> None:
    await enter(page)
    await top(page).click()
    await expect(heading(page, "Dezembro")).to_be_focused()


async def test_on_a_phone_it_opens_over_the_conversa_which_keeps_its_place(december, new_page):
    await said(december, 2, *many(1, 40))
    page = await new_page(**PHONE)
    await enter(page)
    await expect(top(page)).to_have_accessible_name("Gastos em dezembro R$ 760,50")
    await scroll(page, "300")
    await field(page).fill("mercado 1")
    message = page.locator(".message").filter(has_text=re.compile("mensagem 12"))
    before = await on_screen(message)
    assert before is not None

    await top(page).click()
    await expect(heading(page, "Dezembro")).to_be_focused()
    await expect(page).to_have_title("Painel · nheww")
    await expect(field(page)).to_have_count(0)  # out of reach, also of a screen reader
    await said(december, 2, "chegou agora")  # while nobody looks at the conversa
    await figure(page, "Restaurantes").click()
    await expect(heading(page, "Restaurantes")).to_be_focused()

    await page.go_back()
    await expect(figure(page, "Restaurantes")).to_be_focused()
    await go(page, "Conversa")
    await expect(page.get_by_role("heading", name="Conversa")).to_be_focused()
    await expect(page).to_have_title("Conversa · nheww")
    await expect(field(page)).to_have_value("mercado 1")
    assert await on_screen(message) == pytest.approx(before, abs=1)
    # The way back was "back": the history did not grow.
    await page.go_forward()
    await expect(heading(page, "Dezembro")).to_be_visible()


async def test_what_arrives_behind_the_painel_is_not_read(december, new_page):
    page = await new_page(**PHONE)
    await opened(page)
    await said(december, 2, *many(1, 40))
    await expect(page.locator(".message .text")).to_have_count(40)
    await page.go_back()
    await expect(page.locator(".unread")).to_be_visible()
    assert await on_screen(page.locator(".unread")) is not None


async def test_on_a_computer_one_place_is_shown_at_a_time_beside_the_rail(december, new_page):
    page = await new_page(**COMPUTER)
    await enter(page)
    rail = page.get_by_role("navigation", name="Lugares do app")
    now = rail.locator("[aria-current=page]")
    await expect(now).to_have_text("Conversa")
    await expect(rail.get_by_role("link", name="Painel")).to_have_accessible_name("Painel Gastos em dezembro R$ 760,50")
    await expect(page.locator(".this-month")).to_have_count(0)  # the rail says it
    await field(page).fill("mercado 1")
    await top(page).click()
    await expect(heading(page, "Dezembro")).to_be_focused()
    await expect(page).to_have_title("Painel · nheww")
    await expect(now).to_contain_text("Painel")
    await expect(field(page)).to_have_count(0)
    await figure(page, "Restaurantes").click()
    await expect(heading(page, "Restaurantes")).to_be_focused()
    await expect(now).to_contain_text("Painel")
    # Through the others and back, and as the window gets narrow.
    await go(page, "Lançamentos")
    await expect(heading(page, "Lançamentos")).to_be_focused()
    await expect(now).to_have_text("Lançamentos")
    await go(page, "Sua conta")
    await expect(heading(page, "Sua conta")).to_be_focused()
    await expect(now).to_have_text("Sua conta")
    await page.go_back()
    await page.go_back()
    await expect(heading(page, "Restaurantes")).to_be_visible()
    await page.set_viewport_size(PHONE["viewport"])
    await expect(heading(page, "Restaurantes")).to_be_visible()
    await expect(page.get_by_role("main")).to_have_count(1)
    await go(page, "Conversa")
    await expect(field(page)).to_have_value("mercado 1")


async def test_the_menu_of_a_phone_has_the_places_and_the_modes(december, new_page):
    page = await new_page(**PHONE)
    await enter(page)
    way = page.get_by_role("button", name="Menu", exact=True)
    menu = page.get_by_role("dialog", name="Menu")
    await way.click()
    await expect(menu.get_by_role("link")).to_have_count(4)
    await expect(menu.locator("[aria-current=page]")).to_have_text("Conversa")
    await expect(menu.get_by_role("link", name="Painel")).to_have_accessible_name("Painel Gastos em dezembro R$ 760,50")
    await menu.get_by_role("button", name="Meia-luz").click()
    await expect(page.locator("html")).to_have_attribute("data-theme", "dim")
    # Three ways out of it, which leave the focus where it was; the last is beside it.
    await menu.get_by_role("button", name="Fechar o menu").click()
    await expect(way).to_be_focused()
    await way.click()
    await page.keyboard.press("Escape")
    await expect(menu).to_have_count(0)
    await expect(way).to_be_focused()
    await way.click()
    await page.mouse.click(380, 400)
    await expect(menu).to_have_count(0)
    # The place one is at only closes it, and another one is gone to.
    await go(page, "Conversa")
    await expect(menu).to_have_count(0)
    await expect(field(page)).to_be_visible()
    await go(page, "Lançamentos")
    await expect(menu).to_have_count(0)
    await expect(heading(page, "Lançamentos")).to_be_focused()
    await page.go_back()
    await expect(field(page)).to_be_visible()


async def test_a_month_a_week_a_year_and_two_dates(december, new_page):
    page = await new_page(**PHONE)
    await opened(page)
    await month(page, "Março de 2026").click()
    await expect(heading(page, "Março")).to_be_visible()
    await expect(figure(page, "Saiu")).to_have_accessible_name("Saiu R$ 100,00")
    await expect(month(page, "Março de 2026")).to_have_attribute("aria-pressed", "true")
    await expect(page.get_by_text("até hoje")).to_have_count(0)

    await page.get_by_role("button", name="Semana", exact=True).click()
    await expect(heading(page, "1º a 7 de março")).to_be_visible()
    await page.get_by_role("button", name="Semana anterior").click()
    await expect(heading(page, "22 a 28 de fevereiro")).to_be_visible()
    await page.get_by_role("button", name="Próxima semana").click()
    await expect(heading(page, "1º a 7 de março")).to_be_visible()
    await page.get_by_role("button", name="Ano", exact=True).click()
    await expect(heading(page, "2026")).to_be_visible()
    await expect(figure(page, "Saiu")).to_have_accessible_name("Saiu até hoje, 18 de dezembro R$ 1.180,50")

    await page.get_by_role("button", name="Datas").click()
    await page.get_by_label("De", exact=True).fill("2026-11-10")
    await page.get_by_label("Até", exact=True).fill("2026-11-01")
    await page.get_by_role("button", name="Ver", exact=True).click()
    await expect(page.get_by_role("alert")).to_have_text("A segunda data vem antes da primeira.")
    await page.get_by_label("Até", exact=True).fill("2026-12-01")
    await page.get_by_role("button", name="Ver", exact=True).click()
    await expect(heading(page, "10 de novembro a 1º de dezembro")).to_be_visible()
    await expect(figure(page, "Saiu")).to_have_accessible_name("Saiu R$ 1.080,50")

    # However many were seen, "back" leaves the Painel; the address keeps the period.
    await page.reload()
    await expect(heading(page, "10 de novembro a 1º de dezembro")).to_be_visible()
    await page.go_back()
    await expect(field(page)).to_be_visible()


@pytest.mark.parametrize(
    ("name", "shown", "total"),
    [
        ("Saiu", ["398,70", "210,40", "86,50", "64,90"], "760,50"),
        ("Sobra até agora", ["+5.200,00", "398,70", "210,40", "86,50", "64,90"], "4.439,50"),
        ("Restaurantes", ["86,50", "64,90"], "151,40"),
        ("Bruno", ["210,40", "64,90"], "275,30"),
        ("Não informado", ["64,90"], "64,90"),
    ],
)
async def test_a_figure_opens_the_lancamentos_that_add_up_to_it(december, new_page, name, shown, total):
    page = await new_page(**PHONE)
    await opened(page)
    says = "Saiu até hoje, 18 de dezembro" if name == "Saiu" else name
    await expect(figure(page, name)).to_have_accessible_name(f"{says} R$ {total}")
    await figure(page, name).click()
    await expect(page.locator(".total")).to_have_text(f"R$ {total}")
    await expect(amounts(page)).to_have_count(len(shown))
    found = [re.search(r"\+?[\d.]+,\d\d", text)[0] for text in await amounts(page).all_text_contents()]
    assert sorted(found) == sorted(shown)


async def test_a_long_list_shows_the_latest_first_and_then_the_others(casa, bruno, new_page):
    for _ in range(130):
        await entry(casa, "1")
    page = await new_page(**PHONE)
    await opened(page)
    await figure(page, "Mercado").click()
    await expect(amounts(page)).to_have_count(100)
    await expect(page.get_by_text("Os 100 mais recentes de 130. O total é de todos.")).to_be_visible()
    await page.get_by_role("button", name="Mostrar mais").click()
    await expect(amounts(page)).to_have_count(130)
    await expect(page.get_by_role("button", name="Mostrar mais")).to_have_count(0)


async def test_every_device_follows_the_ledger_by_itself(december, new_page):
    phone, computer = await new_page(**PHONE), await new_page(**COMPUTER)
    await opened(phone)
    await figure(phone, "Restaurantes").click()
    await opened(computer)
    await expect(figure(computer, "Saiu")).to_have_accessible_name("Saiu até hoje, 18 de dezembro R$ 760,50")
    number = await entry(december, "40", "2026-12-18", shop="Sabor Mineiro", category="Restaurantes")
    for total, change in (("191,40", {"amount": 50}), ("201,40", None), ("151,40", None)):
        await expect(phone.locator(".total")).to_have_text(f"R$ {total}")
        await expect(figure(computer, "Restaurantes")).to_have_accessible_name(f"Restaurantes R$ {total}")
        if change:
            await december.store.update_transaction(number, change)
        else:
            await excluded(december.store, number)
    await expect(top(computer)).to_contain_text("760,50")


def entry_line(page: Page, name: str) -> Locator:
    return page.get_by_role("list", name="Lançamentos").locator(".entry").filter(has_text=name)


async def open_entry(page: Page, name: str) -> Locator:
    item = entry_line(page, name)
    await item.get_by_role("button", expanded=False).click()
    await expect(item.get_by_text(re.compile("^Registrado (por|em)"))).to_be_visible()
    return item


async def exclude(item: Locator) -> None:
    await item.get_by_role("button", name="Excluir").click()
    await item.get_by_role("alertdialog").get_by_role("button", name="Excluir").click()


async def corrected(page: Page, item: Locator, field: str, value: str) -> None:
    await item.get_by_role("button", name="Editar").click()
    form = page.get_by_role("dialog", name="Editar lançamento")
    await (pick(form, field, value) if field == "Categoria" else form.get_by_label(field).fill(value))
    await form.get_by_role("button", name="Salvar").click()
    await expect(form).to_have_count(0)


@pytest.mark.parametrize("screen", [PHONE, COMPUTER], ids=["phone", "computer"])
async def test_one_excluded_in_a_list_stays_there_to_be_undone(december, new_page, screen):
    page = await new_page(**screen)
    await enter(page)
    await top(page).click()
    await figure(page, "Saiu").click()
    await expect(amounts(page)).to_have_count(4)
    before = await page.locator(".entries b").all_text_contents()
    item = await open_entry(page, "Energia do Vale")
    await exclude(item)
    await expect(item.get_by_text("Excluído. Dá para desfazer até 17 de janeiro de 2027.")).to_be_visible()
    await expect(item.get_by_role("button", name="Desfazer a exclusão")).to_be_focused()
    await expect(page.locator(".total")).to_have_text("R$ 550,10")
    await expect(page.get_by_text("3 lançamentos")).to_be_visible()
    assert await page.locator(".entries b").all_text_contents() == before  # in its place
    # It stays through what others do meanwhile, and closed.
    await item.get_by_role("button", expanded=True).click()
    await entry(december, "10", "2026-12-18")
    await expect(page.locator(".total")).to_have_text("R$ 560,10")
    await expect(item.get_by_role("img", name="Excluído")).to_be_visible()
    await item.get_by_role("button", expanded=False).click()
    await item.get_by_role("button", name="Desfazer a exclusão").click()
    await expect(page.locator(".total")).to_have_text("R$ 770,50")
    await expect(item).to_have_count(1)
    await expect(item.get_by_role("button", name="Excluir")).to_be_focused()

    # Who leaves the list finds it without the one that is excluded.
    await exclude(item)
    await expect(page.locator(".total")).to_have_text("R$ 560,10")
    await page.locator(".painel").get_by_role("link", name="Painel", exact=True).click()
    await expect(figure(page, "Saiu")).to_have_accessible_name("Saiu até hoje, 18 de dezembro R$ 560,10")
    await figure(page, "Saiu").click()
    await expect(amounts(page)).to_have_count(4)
    await expect(entry_line(page, "Energia do Vale")).to_have_count(0)


async def test_the_last_of_a_figure_can_be_excluded_and_brought_back(december, new_page):
    page = await new_page(**PHONE)
    await opened(page)
    await figure(page, "Energia").click()
    item = await open_entry(page, "Energia do Vale")
    await exclude(item)
    await expect(page.locator(".total")).to_have_text("R$ 0,00")
    await expect(page.get_by_text("nenhum gasto")).to_be_visible()
    await item.get_by_role("button", name="Desfazer a exclusão").click()
    await expect(page.locator(".total")).to_have_text("R$ 210,40")


async def test_one_corrected_in_a_list_changes_the_figure_or_leaves_it(december, new_page):
    page = await new_page(**PHONE)
    await opened(page)
    await figure(page, "Restaurantes").click()
    item = await open_entry(page, "86,50")
    await corrected(page, item, "Valor em reais", "90")
    await expect(page.locator(".total")).to_have_text("R$ 154,90")
    item = entry_line(page, "90,00")
    await expect(item.locator(".meta")).to_contain_text("atualizado")
    await expect(item.get_by_role("button", name="Editar")).to_be_focused()  # still open
    # Of another categoria it is not in this list any more, and the focus is not lost with it.
    await corrected(page, item, "Categoria", "Mercado")
    await expect(page.locator(".total")).to_have_text("R$ 64,90")
    await expect(amounts(page)).to_have_count(1)
    await expect(heading(page, "Restaurantes")).to_be_focused()
    await page.go_back()
    await expect(figure(page, "Mercado")).to_have_accessible_name("Mercado R$ 488,70")


async def test_what_is_being_corrected_is_not_lost_when_the_tablet_is_turned(december, new_page):
    page = await new_page(**COMPUTER)
    await opened(page)
    await figure(page, "Energia").click()
    await (await open_entry(page, "Energia do Vale")).get_by_role("button", name="Editar").click()
    form = page.get_by_role("dialog", name="Editar lançamento")
    await form.get_by_label("Valor em reais").fill("300")
    await page.set_viewport_size(PHONE["viewport"])
    await expect(page.locator(".rail")).to_have_count(0)  # that of a phone now
    await expect(form.get_by_label("Valor em reais")).to_have_value("300")
    await form.get_by_role("button", name="Salvar").click()
    await expect(page.locator(".total")).to_have_text("R$ 300,00")
    await expect(entry_line(page, "Energia do Vale").get_by_role("button", name="Editar")).to_be_focused()


async def test_the_month_is_the_casas_whatever_the_time_zone_of_the_device(casa, bruno, new_page):
    # 23:30 of December 31st in the casa; in Tokyo it is already January.
    casa.pass_time(days=30, hours=11, minutes=30)
    await entry(casa, "70", "2027-01-01T02:10:00+00:00")
    page = await new_page(**PHONE, timezone_id="Asia/Tokyo")
    await opened(page)
    assert await page.evaluate("new Date(2026, 0, 1).getTimezoneOffset()") == -540
    await expect(figure(page, "Saiu")).to_have_accessible_name("Saiu até hoje, 31 de dezembro R$ 70,00")
    await figure(page, "Saiu").click()
    await expect(page.locator(".entries .day")).to_have_text("31 de dezembro")


async def test_the_months_with_the_keyboard_and_as_text(december, new_page):
    page = await new_page(**COMPUTER)
    await opened(page)
    now = month(page, "Dezembro de 2026")
    await expect(now).to_have_accessible_name("Dezembro de 2026: R$ 760,50 gastos até agora")
    await expect(month(page, "Janeiro de 2027")).to_have_accessible_name("Janeiro de 2027: R$ 900,00 já comprometidos")
    # One stop of the Tab key for all of them, at the month that is shown.
    await page.get_by_role("button", name="Datas").focus()
    months = page.get_by_role("group", name="Gastos por mês")
    while not await months.evaluate("e => e.contains(document.activeElement)"):
        await page.keyboard.press("Tab")
    await expect(now).to_be_focused()
    await page.keyboard.press("ArrowLeft")
    await expect(month(page, "Novembro de 2026")).to_be_focused()
    await expect(page.locator(".caption")).to_have_text("Novembro de 2026: 320,00")
    await page.keyboard.press("Enter")
    await expect(heading(page, "Novembro")).to_be_visible()
    await expect(month(page, "Novembro de 2026")).to_be_focused()
    await page.keyboard.press("Tab")
    await expect(figure(page, "Editar categorias")).to_be_focused()
    # A month to come is outlined, not only of another colour.
    await expect(month(page, "Janeiro de 2027").locator(".grown")).to_have_css("box-shadow", re.compile("inset"))
    await expect(month(page, "Novembro de 2026").locator(".grown")).to_have_css("box-shadow", "none")


async def test_an_empty_month_says_so_and_what_to_do(casa, bruno, new_page):
    page = await new_page(**PHONE)
    await opened(page)
    await expect(page.get_by_text("Nenhum lançamento neste mês.")).to_be_visible()
    await expect(page.locator(".painel").get_by_text("mercado 120 no débito")).to_be_visible()
    # No title stands over nothing.
    await expect(page.get_by_role("heading", name="Gastos por")).to_have_count(0)
    await expect(page.get_by_role("heading", name="Categorias")).to_be_visible()
    await expect(page.get_by_text("como aluguel, luz e salário")).to_be_visible()
    await page.get_by_role("button", name="Mês anterior").click()
    await expect(page.get_by_text("Faltou registrar algum?")).to_be_visible()
    await entry(casa, "12", "2026-11-12")
    await expect(figure(page, "Saiu")).to_have_accessible_name("Saiu R$ 12,00")


async def test_without_internet_the_last_painel_is_there_until_logging_out(december, new_page):
    page = await new_page(**PHONE)
    await opened(page)
    await month(page, "Novembro de 2026").click()
    await expect(heading(page, "Novembro")).to_be_visible()
    await installed(page)
    await stored(page)
    assert '"320,00"' in await on_the_device(page)
    await december.stop()
    page = await opened_again(page)
    await expect(top(page)).to_contain_text("760,50")
    await top(page).click()
    # This month was asked for, and is not here: it says so, and shows the one that is.
    await expect(heading(page, "Novembro")).to_be_visible()
    await expect(figure(page, "Saiu")).to_have_accessible_name("Saiu R$ 320,00")
    await expect(page.get_by_text("Sem conexão. Valores de")).to_be_visible()
    await expect(page.get_by_role("alert")).to_be_visible()
    await december.start()
    await expect(heading(page, "Dezembro")).to_be_visible(timeout=15_000)
    await expect(page.get_by_text("Sem conexão. Valores de")).to_have_count(0)

    await page.go_back()
    await go(page, "Sua conta")
    await page.get_by_role("button", name="Sair neste aparelho").click()
    await expect(page.get_by_role("button", name="Entrar")).to_be_visible()
    assert await on_the_device(page) == "[]"


@pytest.mark.parametrize("scheme", ["light", "dim", "dark"])
@pytest.mark.parametrize("screen", [PHONE, COMPUTER], ids=["phone", "computer"])
async def test_the_painel_is_accessible(december, new_page, screen, scheme):
    await entry(december, "12.30", category="Uma categoria de nome comprido que não cabe em uma linha só", shop="Um lugar de nome comprido que também não cabe")
    page = await new_page(**screen, color_scheme=scheme)
    await enter(page)
    await top(page).click()

    async def check(name: str) -> None:
        await accessible(page, name, screen, scheme)
        await page.set_viewport_size({"width": 320, "height": 568})
        assert await page.evaluate("(document.querySelector('.painel') ?? document.body).scrollWidth") == 320
        await page.set_viewport_size(screen["viewport"])

    await expect(figure(page, "Saiu")).to_be_visible()
    await check("Dezembro")
    await figure(page, "Uma categoria de nome").click()
    await open_entry(page, "Um lugar de nome comprido")
    await check("Uma categoria de nome")
    await exclude(entry_line(page, "Um lugar de nome comprido"))
    await expect(page.locator(".total")).to_have_text("R$ 0,00")
    await check("Uma categoria de nome")
    await page.go_back()
    await month(page, "Janeiro de 2027").click()
    await check("Janeiro de 2027")
    await page.get_by_role("button", name="Semana", exact=True).click()
    await expect(page.get_by_text("Nada previsto nesta semana.")).to_be_visible()
    await page.get_by_role("button", name="Datas").click()
    await page.get_by_label("Até", exact=True).fill("")
    await page.get_by_role("button", name="Ver", exact=True).click()
    await expect(page.get_by_role("alert")).to_have_text("Escolha as duas datas.")
    await check("27 de dezembro de 2026 a 2 de janeiro de 2027")


@pytest.mark.parametrize("screen", [PHONE, COMPUTER], ids=["phone", "computer"])
async def test_back_and_forward_change_the_address_and_the_page_together(december, new_page, screen):
    page = await new_page(**screen)
    await opened(page)
    await figure(page, "Energia").click()
    await expect(heading(page, "Energia")).to_be_focused()
    await page.locator(".painel").get_by_role("link", name="Painel", exact=True).click()
    await figure(page, "Editar categorias").click()
    await expect(heading(page, "Categorias")).to_be_focused()
    await go(page, "Lançamentos")
    await expect(heading(page, "Lançamentos")).to_be_focused()
    await go(page, "Sua conta")
    way = [("", "Conversa"), ("#/painel", "Dezembro"), ("/categorias", "Categorias"), ("/lancamentos", "Lançamentos"), ("#conta", "Sua conta")]

    async def at(place: int) -> None:
        end, name = way[place]
        await expect(heading(page, name)).to_be_visible()
        await expect(page.locator("h1")).to_have_count(1)
        assert (await page.evaluate("location.hash")).endswith(end)

    await at(4)
    for place in (3, 2, 1, 0):
        await page.go_back()
        await at(place)
    for place in (1, 2, 3, 4):
        await page.go_forward()
        await at(place)
