"""The full list of lançamentos and the form that adds one, in a real browser (#22). What is found, added up
and refused is in test_full_list.py and test_adding.py."""

# ruff: noqa: F811 - pytest's fixtures are imported, and then asked for by name

from __future__ import annotations

import pytest
from playwright.async_api import Locator, Page, expect

from tests.helpers import FakeLLM, use
from tests.phones import write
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
    field,
    file_under,
    line,
    new_page,
    pick,
    picked,
    playwright,
)
from tests.test_browser_fixos import POWER, RENT, fixo
from tests.test_full_list import many
from tests.test_painel import entry
from tests.test_painel_page import amounts, december, exclude, figure, heading, open_entry, opened  # noqa: F401 - a fixture too

pytestmark = pytest.mark.browser


def search(page: Page) -> Locator:
    return page.get_by_role("searchbox", name="Buscar lançamentos")


def sums(page: Page) -> Locator:
    return page.locator(".sums > div")


async def to_the_list(page: Page) -> None:
    await opened(page)
    await page.locator("header").get_by_role("link", name="Buscar lançamentos").click()
    await expect(heading(page, "Lançamentos")).to_be_focused()


async def test_words_and_filters_are_in_the_address_and_no_request_shows_them(december, new_page):
    page = await new_page(**PHONE)
    asked = []
    page.on("request", lambda request: asked.append(request.url))
    await to_the_list(page)
    await expect(amounts(page)).to_have_count(9)
    await expect(sums(page)).to_have_text(["SaiuR$ 1.180,50", "EntrouR$ 5.200,00", "Transferências internasR$ 1.000,00", "A vencerR$ 900,00"])
    await search(page).press_sequentially("SABOR míneiro")
    await expect(amounts(page)).to_have_count(2)
    await expect(search(page)).to_be_focused()
    await page.get_by_role("button", name="Filtros").click()
    await page.get_by_label("Pessoa").select_option("Bruno")
    await expect(sums(page)).to_have_text(["SaiuR$ 64,90"])
    await page.get_by_label("Período").select_option("Novembro de 2026")
    await expect(page.get_by_text("Nenhum lançamento encontrado.")).to_be_visible()
    await page.get_by_label("Período").select_option("Dezembro de 2026")
    await expect(amounts(page)).to_have_count(1)
    assert "texto=SABOR" in page.url

    await page.reload()
    await expect(amounts(page)).to_have_count(1)
    await expect(search(page)).to_have_value("SABOR míneiro")
    await expect(page.get_by_label("Pessoa")).to_have_value("2")
    await page.get_by_role("button", name="Limpar filtros").click()
    await expect(amounts(page)).to_have_count(2)
    # However many were tried, "back" leaves the list.
    await page.go_back()
    await expect(heading(page, "Dezembro")).to_be_visible()
    await page.go_forward()
    await expect(search(page)).to_have_value("SABOR míneiro")
    assert not [url for url in asked if "sabor" in url.partition("#")[0].lower()]


async def test_two_dates_and_a_categoria_that_is_gone(december, new_page):
    page = await new_page(**PHONE)
    await to_the_list(page)
    await page.get_by_role("button", name="Filtros").click()
    await page.get_by_label("Período").select_option("Escolher datas")
    await page.get_by_label("De", exact=True).fill("2026-03-01")
    await page.get_by_label("Até", exact=True).fill("2026-11-30")
    await page.get_by_role("button", name="Ver", exact=True).click()
    await expect(amounts(page)).to_have_count(2)
    await page.reload()
    await expect(page.get_by_label("Até", exact=True)).to_have_value("2026-11-30")
    await page.goto(page.url.split("#")[0] + "#/painel/tudo/lancamentos?categoria=999")
    await expect(page.get_by_role("alert")).to_contain_text("Esta categoria não existe mais. Escolha outra.")
    await page.get_by_label("Categoria").select_option("Energia")
    await expect(amounts(page)).to_have_count(1)


async def test_two_categorias_show_what_has_both_and_the_address_keeps_them(december, new_page):
    for amount, names in (("80", ["Restaurantes", "Mercado"]), ("9", ["Restaurantes", "Energia"])):
        await december.store.update_transaction(await entry(december, amount), {"categories": names})
    page = await new_page(**PHONE)
    await to_the_list(page)
    await page.get_by_role("button", name="Filtros").click()
    first, second = page.get_by_label("Categoria"), page.get_by_label("E também")
    await expect(second).to_have_count(0)
    await first.select_option("Restaurantes")
    await expect(second).to_have_value("")
    await expect(second.locator("option", has_text="Restaurantes")).to_have_count(0)
    alone = page.url
    await second.select_option("Mercado")
    await expect(sums(page)).to_have_text(["SaiuR$ 80,00"])
    await expect(page.get_by_role("button", name="Filtros (2)")).to_be_visible()
    ids = {one["name"]: one["id"] for one in await december.store.list_categories()}
    assert page.url.endswith(f"?categoria={ids['Restaurantes']}&categoria={ids['Mercado']}")
    await page.reload()
    await expect(sums(page)).to_have_text(["SaiuR$ 80,00"])
    await expect(second).to_have_value(str(ids["Mercado"]))
    await page.locator(".entries").get_by_role("button").first.click()  # what is open does not lose the list
    await page.go_back()
    await page.go_forward()
    await expect(sums(page)).to_have_text(["SaiuR$ 80,00"])
    # Without the first the second goes on alone, and what has none has no second.
    await first.select_option("")
    await expect(first).to_have_value(str(ids["Mercado"]))
    await first.select_option("none")
    await expect(second).to_have_count(0)
    assert page.url.endswith("?categoria=none")
    # The link of before, with one.
    await page.goto(alone)
    await expect(first).to_have_value(str(ids["Restaurantes"]))
    await page.goto(alone + "&categoria=999")
    await expect(page.get_by_role("alert")).to_contain_text("Uma destas categorias não existe mais. Escolha outra.")
    await page.get_by_role("button", name="Limpar filtros").click()
    await expect(page.get_by_role("alert")).to_have_count(0)


async def test_a_purchase_found_shows_its_months_and_what_is_to_come_after_them(casa, bruno, new_page):
    today, casa.now = casa.now, casa.now.replace(month=10, day=10)
    await casa.store.insert_transaction(kind="expense", amount=1000, installments=10, currency="BRL", occurred_at=casa.now, description="Geladeira", category_ids=[casa.store.find_category("Casa")["id"]], counterparty="Loja Azul", method="credit_card", user_id=1, created_by=1)
    casa.now = today
    page = await new_page(**PHONE)
    await opened(page)
    await page.locator("header").get_by_role("link", name="Buscar lançamentos").click()
    await search(page).fill("geladeira")
    await expect(sums(page)).to_have_text(["SaiuR$ 300,00", "A vencerR$ 700,00"])
    days = await page.locator(".entries .day").all_text_contents()
    assert days[:5] == ["10 de dezembro", "10 de novembro", "10 de outubro", "Próximos meses", "10 de janeiro de 2027"]


async def test_one_is_edited_and_excluded_from_the_list(december, new_page):
    page = await new_page(**PHONE)
    await to_the_list(page)
    await search(page).fill("energia")
    await expect(amounts(page)).to_have_count(1)
    item = await open_entry(page, "Energia do Vale")
    await exclude(item)
    await expect(sums(page)).to_have_count(0)
    await expect(item.get_by_role("button", name="Restaurar")).to_be_focused()
    await item.get_by_role("button", name="Restaurar").click()
    await expect(sums(page)).to_have_text(["SaiuR$ 210,40"])
    await item.get_by_role("button", name="Editar").click()
    form = page.get_by_role("dialog", name="Editar lançamento")
    await form.get_by_label("Valor em reais").fill("300")
    await form.get_by_role("button", name="Salvar").click()
    await expect(sums(page)).to_have_text(["SaiuR$ 300,00"])


async def test_one_that_waits_for_a_detail_is_told_of_with_the_way_to_it(casa, new_page):
    casa.engine.llm = casa.llm = FakeLLM()
    await casa.restart()
    casa.llm.queue(use(("ask_question", {"question": "Quem recebeu?", "entry": {"kind": "expense", "amount": 45, "category": "Mercado", "description": "Compras"}})))
    await write(await casa.logged_in(), "gastei 45 em compras", "a")
    await casa.engine.idle()
    page = await new_page(**PHONE)
    await to_the_list(page)
    await expect(page.get_by_text("1 lançamento ainda espera um detalhe. Ele não está nesta lista nem no total.")).to_be_visible()
    await page.get_by_role("link", name="Ver na conversa").click()
    await expect(page.get_by_text("Quem recebeu?")).to_be_visible()


# --- adding ---------------------------------------------------------------------------------------


def form_of(page: Page) -> Locator:
    return page.get_by_role("dialog", name="Adicionar lançamento")


async def fill(form: Locator, amount: str = "45") -> None:
    await form.get_by_label("Valor em reais").fill(amount)
    await form.get_by_label("Quem recebeu").fill("Sabor Mineiro")
    await file_under(form, "Restaurantes")
    await form.get_by_label("Descrição").fill("Almoço")


async def begun(page: Page) -> Locator:
    await page.get_by_role("button", name="Adicionar lançamento").click()
    form = form_of(page)
    await expect(form.get_by_label("Valor em reais")).to_be_visible()
    return form


def save(form: Locator) -> Locator:
    return form.get_by_role("button", name="Salvar")


async def test_the_form_says_what_is_missing_and_the_line_says_who_added_it(casa, bruno, new_page):
    page = await new_page(**PHONE)
    await opened(page)
    form = await begun(page)
    await expect(form.get_by_label("Data")).to_have_value("2026-12-01")
    await expect(picked(form, "Quem pagou")).to_have_text("Ana")
    await save(form).click()
    amount = form.get_by_label("Valor em reais")
    await expect(form.get_by_role("alert")).to_have_text("Escreva o valor assim: 1.234,56.")
    await expect(amount).to_be_focused()
    await fill(form, "1.234,56")
    await picked(form, "Categorias").click()  # pressed again, none is chosen
    await save(form).click()
    await expect(form.get_by_role("alert")).to_have_text("Escolha uma categoria.")
    await file_under(form, "Restaurantes")
    await save(form).click()
    await expect(form).to_have_count(0)
    await expect(page.get_by_text("Registrado: Sabor Mineiro, R$ 1.234,56.")).to_be_visible()
    await expect(page.get_by_role("button", name="Adicionar lançamento")).to_be_focused()
    await expect(figure(page, "Saiu")).to_have_accessible_name("Saiu até hoje, 1º de dezembro R$ 1.234,56")
    await page.go_back()
    await expect(line(page, "Sabor Mineiro").locator(".by")).to_have_text("Você adicionou")
    await expect(page.locator(".unread")).to_have_count(0)  # it is no news to who added it
    [item] = (await bruno.get("/api/conversa")).json()["items"]
    assert item["by"]["name"] == "Ana"


async def test_the_hour_can_be_left_empty_given_and_taken_away(casa, new_page):
    page = await new_page(**PHONE)
    await opened(page)
    form = await begun(page)
    hour = form.get_by_label("Hora (opcional)")
    await expect(hour).to_have_value("12:00")
    # The hour of now is of today. One that was typed stays, whatever the day.
    await form.get_by_label("Data").fill("2026-11-30")
    await expect(hour).to_have_value("")
    await form.get_by_label("Data").fill("2026-12-01")
    await expect(hour).to_have_value("12:00")
    await hour.fill("19:30")
    await form.get_by_label("Data").fill("2026-11-30")
    await expect(hour).to_have_value("19:30")
    await hour.fill("")
    await form.get_by_label("Data").fill("2026-12-01")
    await expect(hour).to_have_value("")
    if SHOTS:
        await page.screenshot(path=f"{SHOTS}/add-no-hour.png")
    await fill(form)
    await save(form).click()
    await expect(form).to_have_count(0)

    await page.go_back()
    item = line(page, "Sabor Mineiro")
    await item.get_by_role("button", name="Registrado Sabor Mineiro").click()
    await expect(item.locator("dl dt").first).to_have_text("Data")
    await expect(item.locator("dl")).to_contain_text("Registrado por Ana")
    await expect(item.locator("dl dt", has_text="Hora")).to_have_count(0)
    history = item.get_by_role("list", name="Histórico").get_by_role("listitem")
    for typed, told in (("20:15", "Hora: 20:15"), ("", "Hora: era 20:15, agora está em branco")):
        await item.get_by_role("button", name="Editar").click()
        form = page.get_by_role("dialog", name="Editar lançamento")
        await form.get_by_label("Hora (opcional)").fill(typed)
        if SHOTS:
            await page.screenshot(path=f"{SHOTS}/edit-hour-{typed or 'none'}.png")
        await save(form).click()
        await expect(form).to_have_count(0)
        await expect(history.last).to_contain_text(told)
        await expect(item.locator("dl dt", has_text="Hora")).to_have_count(1 if typed else 0)
        if SHOTS:
            await page.screenshot(path=f"{SHOTS}/details-hour-{typed or 'none'}.png", full_page=True)
    assert (await casa.store.get_transaction(1))["date"] == "2026-12-01"


async def test_money_that_came_in_and_a_purchase_with_four_of_ten_to_pay(casa, new_page):
    page = await new_page(**PHONE)
    await opened(page)
    form = await begun(page)
    await fill(form, "300")
    await pick(form, "Pagamento", "Crédito")
    await form.get_by_label("Parcelas").select_option("10x")
    await pick(form, "Esse é o valor", "de cada parcela")
    await form.get_by_label("Quanto falta pagar").select_option("Faltam 4 de 10")
    await form.get_by_label("Data da próxima parcela").fill("2026-12-10")
    await save(form).click()
    await expect(page.get_by_text("Registrado: Sabor Mineiro, R$ 1.200,00.")).to_be_visible()
    await expect(figure(page, "Saiu")).to_have_accessible_name("Saiu até hoje, 1º de dezembro R$ 300,00")

    form = await begun(page)
    await form.get_by_role("button", name="Receita").click()
    await form.get_by_label("Valor em reais").fill("5.200")
    await form.get_by_label("Quem pagou").fill("Horizonte Azul")
    await form.get_by_label("Descrição").fill("Salário")
    await save(form).click()
    await expect(figure(page, "Entrou")).to_have_accessible_name("Entrou R$ 5.200,00")


async def test_an_estorno_is_told_in_words(casa, new_page):
    page = await new_page(**PHONE)
    await opened(page)
    form = await begun(page)
    await form.get_by_role("button", name="Estorno").click()
    await form.get_by_label("Valor em reais").fill("120")
    await form.get_by_label("Quem devolveu").fill("Loja Azul")
    await file_under(form, "Casa")
    await form.get_by_label("Descrição").fill("Casaco")
    await save(form).click()
    await expect(page.get_by_text("Registrado: Loja Azul, R$ 120,00 de estorno.")).to_be_visible()
    await page.locator("header").get_by_role("link", name="Buscar lançamentos").click()
    await expect(sums(page)).to_have_text(["VoltouR$ 120,00"])
    await expect(page.get_by_text("1 lançamento · Todo o período. Os estornos (+) passaram do que foi gasto")).to_be_visible()


async def test_a_probable_duplicate_is_shown_and_the_person_decides(casa, bruno, new_page):
    await entry(casa, "45", shop="Sabor Mineiro", category="Restaurantes", person=2)
    page = await new_page(**PHONE)
    await opened(page)
    form = await begun(page)
    await fill(form)
    await save(form).click()
    warning = form.get_by_role("alert")
    await expect(warning).to_contain_text("Parece que este lançamento já está registrado:")
    await expect(warning).to_contain_text("Sabor Mineiro, R$ 45,00")
    await expect(warning).to_be_in_viewport()
    await warning.get_by_role("button", name="É o mesmo, não registrar").click()
    await expect(form).to_have_count(0)
    form = await begun(page)
    await fill(form)
    await save(form).click()
    await form.get_by_role("button", name="É outro, registrar também").click()
    await expect(figure(page, "Saiu")).to_have_accessible_name("Saiu até hoje, 1º de dezembro R$ 90,00")


async def test_without_a_connection_it_says_so_and_keeps_what_was_typed(casa, new_page):
    page = await new_page(**PHONE)
    await opened(page)
    form = await begun(page)
    await fill(form)
    await page.context.set_offline(True)
    await save(form).click()
    await expect(form.get_by_role("alert")).to_contain_text("Sem conexão, não dá para salvar.")
    await expect(form.get_by_label("Quem recebeu")).to_have_value("Sabor Mineiro")
    await page.context.set_offline(False)
    assert casa.db.value("SELECT count(*) FROM transactions") == 0  # nothing goes by itself
    await save(form).click()
    await expect(form).to_have_count(0)
    assert casa.db.value("SELECT count(*) FROM transactions") == 1


async def lost_answers(page: Page) -> None:
    """The program gets the form, and its answer never comes."""

    async def lose(route) -> None:
        await route.fetch()
        await route.abort()

    await page.route("**/api/entries", lose)


async def test_a_form_whose_answer_was_lost_is_recorded_once(casa, new_page):
    page = await new_page(**PHONE)
    await opened(page)
    form = await begun(page)
    await fill(form)
    await lost_answers(page)
    await save(form).click()
    await expect(form.get_by_role("alert")).to_contain_text("Sem conexão")
    await page.unroute("**/api/entries")
    await save(form).click()
    await expect(form).to_have_count(0)
    assert casa.db.value("SELECT count(*) FROM transactions") == 1


async def test_and_what_was_changed_after_it_becomes_a_correction(casa, new_page):
    page = await new_page(**PHONE)
    await opened(page)
    form = await begun(page)
    await fill(form)
    await lost_answers(page)
    await save(form).click()
    await expect(form.get_by_role("alert")).to_contain_text("Sem conexão")
    await page.unroute("**/api/entries")
    await form.get_by_label("Valor em reais").fill("54")
    await save(form).click()
    form = page.get_by_role("dialog", name="Editar lançamento")
    await expect(form.get_by_role("status").first).to_contain_text("já estava registrado")
    await expect(form.get_by_label("Valor em reais")).to_have_value("54")
    await save(form).click()
    await expect(form).to_have_count(0)
    await expect(figure(page, "Saiu")).to_have_accessible_name("Saiu até hoje, 1º de dezembro R$ 54,00")
    assert casa.db.value("SELECT count(*) FROM transactions") == 1


async def rent(casa) -> None:
    """It is 5 December, and the rent is due."""
    fixo(casa, RENT)
    casa.pass_time(days=4)
    await casa.tick()


async def pay(form: Locator, amount: str) -> None:
    await fill(form, amount)
    await form.get_by_label("Quem recebeu").fill("Imobiliária Sol")
    await file_under(form, "Casa")


async def test_the_form_settles_what_was_expected(casa, new_page):
    await rent(casa)
    page = await new_page(**PHONE)
    await opened(page)
    form = await begun(page)
    await pay(form, "2.400")
    await save(form).click()
    await expect(page.get_by_text("Registrado: Imobiliária Sol, R$ 2.400,00. Era o previsto do dia 05/12: Aluguel.")).to_be_visible()
    await page.go_back()
    lines = page.locator(".conversa .message")
    await expect(lines).to_have_count(1)
    await expect(lines).to_contain_text("Você adicionou")


async def test_the_form_asks_when_it_may_be_what_was_expected(casa, new_page):
    await rent(casa)
    page = await new_page(**PHONE)
    await opened(page)
    form = await begun(page)
    await pay(form, "150")
    await save(form).click()
    asks = form.get_by_role("alert")
    await expect(asks).to_contain_text("Parece um fixo que estava previsto:")
    await expect(asks).to_contain_text("Aluguel, R$ 2.400,00")
    await asks.get_by_role("button", name="É outro").click()
    await expect(form).to_have_count(0)
    await expect(page.get_by_role("list", name="Fixos")).to_contain_text("Previsto para hoje")
    form = await begun(page)
    await pay(form, "2.450")
    await save(form).click()
    await form.get_by_role("button", name="É esse").click()
    await expect(form).to_have_count(0)
    await expect(page.get_by_role("list", name="Fixos")).to_contain_text("confirmado por Ana")


async def shot(page: Page, name: str, screen: dict, scheme: str) -> None:
    if SHOTS:
        await page.screenshot(path=f"{SHOTS}/{name}-{'phone' if screen is PHONE else 'computer'}-{scheme}.png")


@pytest.mark.parametrize("scheme", ["light", "dark"])
@pytest.mark.parametrize("screen", [PHONE, COMPUTER], ids=["phone", "computer"])
async def test_the_list_and_the_form_are_accessible(december, new_page, screen, scheme):
    page = await new_page(**screen, color_scheme=scheme)

    async def check(name: str, title: str = "Lançamentos") -> None:
        await shot(page, name, screen, scheme)
        await accessible(page, title, screen, scheme)

    await entry(december, "86.50", "2026-12-17", shop="Sabor Mineiro", category="Restaurantes")
    fixo(december, RENT)
    fixo(december, POWER, month="2027-01")
    await december.tick()
    await enter(page)
    await page.goto(page.url.split("#")[0] + "#/painel")
    await expect(page.locator("header").get_by_role("link", name="Buscar lançamentos")).to_be_visible()
    await check("painel", "Dezembro")
    await page.locator("header").get_by_role("link", name="Buscar lançamentos").click()
    await expect(amounts(page)).to_have_count(10)
    await check("many")
    await page.get_by_role("button", name="Filtros").click()
    for label, name in (("Categoria", "Restaurantes"), ("E também", "Mercado")):
        await page.get_by_label(label).select_option(name)
    await check("two-categorias")
    await page.get_by_role("button", name="Limpar filtros").click()
    await search(page).fill("energia")
    await expect(amounts(page)).to_have_count(1)
    await check("one")
    await search(page).fill("nada disso")
    await expect(page.get_by_text("Nenhum lançamento encontrado.")).to_be_visible()
    await check("none")
    form = await begun(page)
    await check("form-empty", "Adicionar lançamento")
    await fill(form, "86,50")
    await pick(form, "Pagamento", "Crédito")
    await form.get_by_label("Parcelas").select_option("10x")
    await check("form-parcelas", "Adicionar lançamento")
    await form.get_by_label("Parcelas").select_option("À vista")
    await save(form).click()
    await expect(form.get_by_role("alert")).to_contain_text("Parece que este lançamento já está registrado")
    await check("form-duplicate", "Adicionar lançamento")
    await pay(form, "150")
    await form.get_by_label("Data").fill("2027-01-05")
    await save(form).click()
    await expect(form.get_by_role("alert")).to_contain_text("Parece um destes, que estavam previstos:")
    await check("form-previsto", "Adicionar lançamento")
    await form.get_by_role("button", name="Não é nenhum desses").click()
    await expect(form).to_have_count(0)
    await page.evaluate("location.hash = ''")
    await expect(page.get_by_text("Você adicionou")).to_be_visible()
    await shot(page, "conversa", screen, scheme)


async def test_thousands_are_found_and_shown_a_part_at_a_time(casa, new_page):
    await many(casa, 5000)
    page = await new_page(**PHONE)
    await to_the_list(page)
    await expect(page.get_by_text("5.001 lançamentos")).to_be_visible()
    await expect(page.get_by_text("Mostrando 100 de 5.001. O total é de todos.")).to_be_visible()
    await shot(page, "thousands", PHONE, "light")
    await search(page).fill("acai")
    await expect(amounts(page)).to_have_count(1)
