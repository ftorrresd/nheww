"""The cotas in a real browser: in the Painel, at the top of the conversa and in their form. What they add
up to, and who is told, is in test_cotas.py."""

# ruff: noqa: F811 - pytest's fixtures are imported, and then asked for by name

from __future__ import annotations

import json
import re

import pytest
from playwright.async_api import Locator, Page, expect

from nheww.cotas import Cotas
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
    top,
)
from tests.test_browser_notifications import pushed, tapped, with_worker
from tests.test_painel import entry
from tests.test_painel_page import heading, month

pytestmark = pytest.mark.browser


@pytest.fixture
async def december(casa, bruno):
    """The 18th."""
    casa.pass_time(days=17)
    return casa


async def made(casa, limit: int, *names: str) -> int:
    kept = Cotas(casa.store)
    return kept.add(limit * 100, [(await casa.store.resolve_category(name))[0] for name in names], 2)


def row(page: Page, name: str) -> Locator:
    return page.get_by_role("list", name="Cotas").locator(".cota").filter(has_text=name)


def button(page: Page, name: str) -> Locator:
    return page.get_by_role("button", name=name, exact=True)


def box(page: Page, name: str) -> Locator:
    return page.get_by_role("dialog").get_by_role("checkbox", name=re.compile(f"^{name}"))


def ends(name: str) -> re.Pattern:
    """The whole of it, also where a space keeps two words together."""
    return re.compile(f"^{re.escape(name)}$".replace("\\ ", r"\s"))


async def opened(page: Page) -> None:
    await enter(page)
    await top(page).click()
    await expect(heading(page, "Dezembro")).to_be_focused()


async def test_one_is_made_and_the_top_of_the_conversa_sums_the_cotas_from_then_on(december, new_page):
    await entry(december, "146.50", category="Restaurantes")
    await entry(december, "400")
    page, other = await new_page(**PHONE), await new_page(**COMPUTER)
    await enter(other)
    await opened(page)
    await expect(top(other)).to_have_accessible_name(ends("Gastos em dezembro R$ 546,50"))
    await expect(page.get_by_text("Escolha quanto vocês querem gastar por mês")).to_be_visible()
    await button(page, "Nova cota").click()
    form = page.get_by_role("dialog", name="Nova cota")
    await button(page, "Salvar").click()
    await expect(form.get_by_role("alert")).to_have_text("Escreva o valor assim: 1.234,56.")
    await expect(form.get_by_label("Limite por mês em reais")).to_be_focused()
    await form.get_by_label("Limite por mês em reais").fill("900")
    await button(page, "Salvar").click()
    await expect(form.get_by_role("alert")).to_have_text("Escolha pelo menos uma categoria.")
    await box(page, "Restaurantes").check()
    await box(page, "Delivery").check()
    await button(page, "Salvar").click()
    await expect(form).to_have_count(0)
    await expect(button(page, "Nova cota")).to_be_focused()
    await expect(page.locator(".cotas [role=status]")).to_have_text("Cota criada.")
    await expect(row(page, "Restaurantes")).to_have_accessible_name("Restaurantes e Delivery restam R$ 753,50 R$ 146,50 de R$ 900")
    await expect(page.get_by_role("link", name="Fora das cotas")).to_have_accessible_name("Fora das cotas R$ 400,00 Mercado")
    await expect(top(other)).to_have_accessible_name(ends("Cotas de dezembro R$ 146,50 de R$ 900"))


async def test_a_cota_opens_its_lancamentos_and_back_returns_to_it(december, new_page):
    await made(december, 900, "Restaurantes", "Delivery")
    await entry(december, "100", category="Restaurantes")
    await entry(december, "46.50", category="Delivery")
    await entry(december, "7", category="Casa")
    page = await new_page(**PHONE)
    await opened(page)
    await expect(row(page, "Restaurantes")).to_have_attribute("aria-expanded", "false")
    await row(page, "Restaurantes").click()
    await page.get_by_role("link", name="Ver lançamentos").click()
    await expect(heading(page, "Restaurantes e Delivery")).to_be_focused()
    await expect(page.locator(".total")).to_have_text("R$ 146,50")
    await page.go_back()
    await expect(page.get_by_role("link", name="Ver lançamentos")).to_be_focused()
    await page.get_by_role("link", name="Fora das cotas").click()
    await expect(heading(page, "Fora das cotas")).to_be_focused()
    await expect(page.locator(".total")).to_have_text("R$ 7,00")


@pytest.mark.parametrize(
    ("spent", "kind", "says", "at_the_top"),
    [
        ("70", "expense", "restam R$ 30,00 R$ 70,00 de R$ 100", "Cotas de dezembro R$ 70,00 de R$ 100"),
        ("80", "expense", "restam R$ 20,00 R$ 80,00 de R$ 100, perto do limite", "Cotas de dezembro, perto do limite R$ 80,00 de R$ 100"),
        ("100", "expense", "A cota acabou R$ 100,00 de R$ 100", "Cotas de dezembro, no limite R$ 100,00 de R$ 100"),
        ("146.10", "expense", "R$ 46,10 acima da cota R$ 146,10 de R$ 100", "Cotas de dezembro, acima do limite R$ 146,10 de R$ 100"),
        ("50", "refund", "restam R$ 150,00 voltou R$ 50,00 de R$ 100", "Cotas de dezembro voltou R$ 50,00"),
    ],
)
async def test_how_it_goes_is_said_in_words(december, new_page, spent, kind, says, at_the_top):
    await made(december, 100, "Casa")
    await entry(december, spent, kind=kind, category="Casa")
    page = await new_page(**PHONE)
    await enter(page)
    await expect(top(page)).to_have_accessible_name(at_the_top)
    await top(page).click()
    await expect(row(page, "Casa")).to_have_accessible_name(f"Casa {says}")


async def test_a_past_month_shows_what_its_cotas_were_and_nothing_to_change(december, new_page):
    await made(december, 100, "Casa")
    await entry(december, "85", category="Casa")
    december.pass_time(days=31)
    [one] = Cotas(december.store).terms()
    Cotas(december.store).change(one.id, one.revision, 1, limit=30000)
    page = await new_page(**PHONE)
    await enter(page)
    await top(page).click()
    await expect(row(page, "Casa")).to_have_accessible_name("Casa restam R$ 300,00 R$ 0,00 de R$ 300")
    await month(page, "Dezembro de 2026").click()
    await expect(row(page, "Casa")).to_have_accessible_name("Casa sobraram R$ 15,00 R$ 85,00 de R$ 100")
    await row(page, "Casa").click()
    await expect(page.get_by_role("link", name="Ver lançamentos")).to_be_visible()
    await expect(page.get_by_role("button", name="Editar a cota")).to_have_count(0)
    await expect(button(page, "Nova cota")).to_have_count(0)
    await expect(page.locator("section.cotas .today")).to_have_count(0)
    await month(page, "Novembro de 2026").click()
    await expect(heading(page, "Novembro de 2026")).to_be_visible()
    await expect(page.locator(".cotas .head")).to_have_count(0)


async def test_a_categoria_of_another_cota_cannot_be_picked(december, new_page):
    await made(december, 900, "Restaurantes", "Delivery")
    await made(december, 100, "Casa")
    page = await new_page(**PHONE)
    await opened(page)
    await button(page, "Nova cota").click()
    await expect(box(page, "Delivery")).to_be_disabled()
    await expect(box(page, "Delivery")).to_have_accessible_name("Delivery Já está na cota de Restaurantes e Delivery")
    await expect(box(page, "Casa")).to_have_accessible_name("Casa Já tem uma cota")
    # Bruno puts one in a cota while Ana has it picked.
    await box(page, "Mercado").check()
    await page.get_by_label("Limite por mês em reais").fill("50")
    await made(december, 10, "Mercado")
    await expect(box(page, "Mercado")).to_have_accessible_name("Mercado Já tem uma cota")
    await button(page, "Salvar").click()
    await expect(page.get_by_role("dialog").get_by_role("alert")).to_have_text("Mercado já está na cota de Mercado.")
    await box(page, "Mercado").uncheck()
    await box(page, "Saúde").check()
    await button(page, "Salvar").click()
    await expect(row(page, "Saúde")).to_be_visible()


async def test_what_the_other_person_changes_meanwhile_is_asked_about(december, new_page):
    number = await made(december, 900, "Restaurantes")
    page = await new_page(**PHONE)
    await opened(page)
    await row(page, "Restaurantes").click()
    await button(page, "Editar a cota de Restaurantes").click()
    form = page.get_by_role("dialog", name="Editar cota")
    limit = form.get_by_label("Limite por mês em reais")
    await limit.fill("700")
    kept, casa_ = Cotas(december.store), (await december.store.resolve_category("Casa"))[0]
    food = kept.terms()[0].categories
    kept.change(number, 1, 2, limit=100000, categories=[*food, casa_])
    await expect(form.get_by_text("Bruno mudou esta cota enquanto você editava.")).to_be_visible()
    await expect(box(page, "Casa")).to_be_checked()  # not touched here: it follows
    await expect(limit).to_have_value("700")
    await button(page, "Salvar").click()
    await expect(form.get_by_text("Escolha primeiro entre o seu")).to_be_visible()
    await expect(form.get_by_role("button", name="Usar R$ 1.000,00: Limite por mês")).to_be_focused()
    await form.get_by_role("button", name="Manter o meu: Limite por mês").click()
    await button(page, "Salvar").click()
    await expect(form).to_have_count(0)
    await expect(row(page, "Restaurantes")).to_have_accessible_name("Restaurantes e Casa restam R$ 700,00 R$ 0,00 de R$ 700")
    # Removed while it is open here.
    await button(page, "Editar a cota de Restaurantes e Casa").click()
    await expect(limit).to_have_value("700,00")
    kept.remove(number, 3, 2)
    await expect(form.get_by_role("alert")).to_have_text("Esta cota não existe mais.")
    await page.locator(".edit .main").click()
    await expect(heading(page, "Dezembro")).to_be_focused()


async def test_nobody_is_told_that_they_changed_it_themselves(december, new_page):
    number = await made(december, 900, "Restaurantes")
    page = await new_page(**PHONE)
    await opened(page)
    await row(page, "Restaurantes").click()
    await button(page, "Editar a cota de Restaurantes").click()
    alerts = await answered_late(page, f"**/api/cotas/{number}", "/api/cotas")
    await page.get_by_label("Limite por mês em reais").fill("700")
    await button(page, "Salvar").click()
    await expect(page.get_by_role("dialog")).to_have_count(0)
    assert alerts == [] and Cotas(december.store).terms()[0].limit == 70000


async def test_the_form_hears_of_a_change_from_the_answer_too(december, new_page):
    number = await made(december, 900, "Restaurantes")
    page = await new_page(**PHONE)
    await opened(page)
    await row(page, "Restaurantes").click()
    await button(page, "Editar a cota de Restaurantes").click()
    limit = page.get_by_label("Limite por mês em reais")
    await expect(limit).to_have_value("900,00")
    await page.route("**/api/cotas", lambda route: route.abort())  # it cannot look again by itself
    Cotas(december.store).change(number, 1, 2, limit=100000)
    await limit.fill("700")
    await button(page, "Salvar").click()
    await page.get_by_role("button", name="Usar R$ 1.000,00: Limite por mês").click()
    await expect(limit).to_have_value("1.000,00")


async def test_removing_asks_first_and_touches_no_lancamento(december, new_page):
    await made(december, 900, "Restaurantes")
    await entry(december, "50", category="Restaurantes")
    page = await new_page(**PHONE)
    await opened(page)
    await row(page, "Restaurantes").click()
    await button(page, "Editar a cota de Restaurantes").click()
    await page.get_by_label("Limite por mês em reais").fill("700")
    await button(page, "Remover").click()
    asked = page.get_by_role("dialog", name="Remover a cota de Restaurantes?")
    await expect(asked).to_contain_text("Nenhum lançamento muda.")
    await button(page, "Voltar").click()
    await expect(page.get_by_label("Limite por mês em reais")).to_have_value("700")
    await button(page, "Remover").click()
    await button(page, "Remover").click()
    await expect(page.get_by_role("dialog")).to_have_count(0)
    await expect(heading(page, "Dezembro")).to_be_focused()
    await expect(page.locator(".cotas [role=status]")).to_have_text("Você removeu a cota de Restaurantes.")
    await expect(page.locator(".summary .spending")).to_have_text("Saiu até hoje, 18 de dezembro R$ 50,00")
    await page.go_back()
    await expect(top(page)).to_have_accessible_name(ends("Gastos em dezembro R$ 50,00"))


async def test_without_a_connection_what_was_typed_stays(december, new_page):
    page = await new_page(**PHONE)
    await opened(page)
    await button(page, "Nova cota").click()
    await page.get_by_label("Limite por mês em reais").fill("700")
    await box(page, "Casa").check()
    await page.context.set_offline(True)
    await button(page, "Salvar").click()
    await expect(page.get_by_role("dialog").get_by_role("alert")).to_contain_text("Sem conexão")
    await page.context.set_offline(False)
    await button(page, "Salvar").click()
    await expect(row(page, "Casa")).to_be_visible()


async def test_whoever_merges_categorias_is_told_what_happens_to_the_cotas(december, new_page):
    await made(december, 900, "Restaurantes")
    await made(december, 100, "Delivery")
    await made(december, 50, "Assinaturas")
    page = await new_page(**PHONE)
    await enter(page)
    await page.goto(page.url.split("#")[0] + "#/painel/2026-12/categorias")
    listed = page.get_by_role("list", name="Categorias")
    into = page.get_by_label("Para onde vão os lançamentos")
    await listed.get_by_role("button", name="Delivery").click()
    await button(page, "Juntar com outra").click()
    await into.select_option("Restaurantes")
    await expect(page.get_by_role("dialog")).to_contain_text("Os gastos passam a contar na cota de Restaurantes. A cota de Delivery acaba. Não dá para desfazer.")
    await into.select_option("Casa")
    await expect(page.get_by_role("dialog")).to_contain_text("Na cota de Delivery, Casa entra no lugar.")
    await button(page, "Voltar").click()
    await button(page, "Cancelar").click()
    await listed.get_by_role("button", name="Assinaturas").click()
    await button(page, "Remover").click()
    await expect(page.get_by_role("dialog")).to_contain_text("A cota de Assinaturas também acaba.")


async def test_the_notification_opens_the_painel(december, new_page):
    page = await with_worker(new_page)
    notice = {"title": "nheww", "body": "A cota de Casa acabou: R$ 100,00 de R$ 100,00.", "place": None, "tag": "cota-1", "quiet": False, "address": "#/painel"}
    await pushed(page, json.dumps(notice))
    await tapped(page)
    await expect(heading(page, "Dezembro")).to_be_visible()


async def test_one_that_joins_others_is_made_with_the_sum_of_their_limits_suggested(december, new_page):
    food = await made(december, 800, "Restaurantes")
    page = await new_page(**PHONE)
    await opened(page)
    await expect(row(page, "Restaurantes")).to_be_visible()
    await expect(button(page, "Juntar cotas")).to_have_count(0)  # there is nothing to join yet
    trip = await made(december, 500, "Transporte")
    dinner = await entry(december, "146.50", category="Restaurantes")
    its = [(await december.store.resolve_category(name))[0] for name in ("Restaurantes", "Transporte")]
    await december.store.update_transaction(dinner, {"category_ids": its})
    await expect(page.get_by_text("Um gasto que está em duas cotas conta inteiro em cada uma, mas só uma vez no total do mês.")).to_be_visible()
    await button(page, "Juntar cotas").click()
    form = page.get_by_role("dialog", name="Juntar cotas")
    limit = form.get_by_label("Limite por mês em reais")
    await button(page, "Salvar").click()
    await expect(form.get_by_role("alert")).to_have_text("Dê um nome para a cota.")
    await expect(form.get_by_label("Nome")).to_be_focused()
    await form.get_by_label("Nome").fill("Lazer")
    await button(page, "Salvar").click()
    await expect(form.get_by_role("alert")).to_have_text("Escolha pelo menos duas cotas.")
    await box(page, "Restaurantes").check()
    await expect(limit).to_have_value("800,00")
    await box(page, "Transporte").check()
    await expect(limit).to_have_value("1.300,00")
    # What somebody types stays, also when it is nothing.
    await limit.fill("")
    await expect(limit).to_have_value("")
    await limit.fill("1000")
    await box(page, "Transporte").uncheck()
    await box(page, "Transporte").check()
    await expect(limit).to_have_value("1000")
    await expect(form.get_by_text("As cotas escolhidas somam R$ 1.300,00.")).to_be_visible()
    await button(page, "Salvar").click()
    await expect(form).to_have_count(0)
    await expect(page.locator(".cotas [role=status]")).to_have_text("Cota criada.")
    await expect(row(page, "Lazer")).to_have_accessible_name("Lazer restam R$ 853,50 R$ 146,50 de R$ 1.000 Junta Restaurantes + Transporte")
    assert [part.id for part in Cotas(december.store).terms()[-1].parts] == [food, trip]
    # It opens its lançamentos, and is changed and removed as the others.
    await row(page, "Lazer").click()
    await page.get_by_role("link", name="Ver lançamentos").click()
    await expect(heading(page, "Lazer")).to_be_focused()
    await expect(page.locator(".total")).to_have_text("R$ 146,50")
    await page.go_back()
    await button(page, "Editar a cota Lazer").click()
    await expect(form).to_have_count(0)
    form = page.get_by_role("dialog", name="Editar cota")
    await expect(form.get_by_label("Limite por mês em reais")).to_have_value("1.000,00")
    await form.get_by_label("Nome").fill("Passeios")
    await button(page, "Salvar").click()
    await button(page, "Editar a cota Passeios").click()
    await button(page, "Remover").click()
    asked = page.get_by_role("dialog", name="Remover a cota Passeios?")
    await expect(asked).to_contain_text("As cotas que ela junta continuam valendo.")
    await button(page, "Remover").click()
    await expect(page.locator(".cotas [role=status]")).to_have_text("Você removeu a cota Passeios.")
    await expect(row(page, "Passeios")).to_have_count(0)
    await expect(row(page, "Restaurantes")).to_be_visible()


async def test_whoever_ends_a_cota_is_told_what_happens_to_the_one_that_joins_it(december, new_page):
    food, trip = await made(december, 800, "Restaurantes"), await made(december, 500, "Transporte")
    Cotas(december.store).join("Lazer", 130000, [food, trip], 2)
    page = await new_page(**PHONE)
    await enter(page)
    base = page.url.split("#")[0]
    listed = page.get_by_role("list", name="Categorias")
    into = page.get_by_label("Para onde vão os lançamentos")

    async def merging(name: str) -> None:
        await page.goto(base + "#/categorias")
        await listed.get_by_role("button", name=name).click()
        await button(page, "Juntar com outra").click()

    await made(december, 50, "Casa")
    await entry(december, "10", category="Restaurantes")
    await entry(december, "10", category="Transporte")
    await merging("Restaurantes")
    await into.select_option("Casa")
    await expect(page.get_by_role("dialog")).to_contain_text("A cota de Restaurantes acaba. Ela sai da cota Lazer, que continua com as outras. Não dá")
    await button(page, "Voltar").click()
    await button(page, "Cancelar").click()

    await page.goto(base + "#/cotas")
    await row(page, "Restaurantes").first.click()
    await button(page, "Editar a cota de Restaurantes").click()
    await button(page, "Remover").click()
    await expect(page.get_by_role("dialog")).to_contain_text("Nenhum lançamento muda. Ela sai da cota Lazer, que continua com as outras.")
    await button(page, "Remover").click()
    await expect(row(page, "Lazer")).to_have_accessible_name(re.compile("Junta Transporte$"))
    await merging("Transporte")
    await into.select_option("Casa")
    await expect(page.get_by_role("dialog")).to_contain_text("A cota Lazer, que só tinha ela, também acaba. Não dá")
    await button(page, "Voltar").click()
    await button(page, "Cancelar").click()
    await page.goto(base + "#/cotas")
    await row(page, "Transporte").first.click()
    await button(page, "Editar a cota de Transporte").click()
    await button(page, "Remover").click()
    await expect(page.get_by_role("dialog")).to_contain_text("A cota Lazer, que só tinha ela, também acaba.")


async def test_what_the_other_person_changes_in_one_that_joins_others_is_asked_about(december, new_page):
    parts = [await made(december, limit, name) for limit, name in ((800, "Restaurantes"), (500, "Transporte"), (300, "Casa"))]
    kept = Cotas(december.store)
    number = kept.join("Lazer", 130000, parts[:2], 2)
    page = await new_page(**PHONE)
    await opened(page)
    await row(page, "Lazer").click()
    await button(page, "Editar a cota Lazer").click()
    form = page.get_by_role("dialog", name="Editar cota")
    await form.get_by_label("Limite por mês em reais").fill("700")
    kept.change(number, 1, 2, limit=100000, parts=parts)
    await expect(form.get_by_text("Bruno mudou esta cota enquanto você editava.")).to_be_visible()
    await expect(box(page, "Casa")).to_be_checked()  # not touched here: it follows
    await button(page, "Salvar").click()
    await form.get_by_role("button", name="Manter o meu: Limite por mês").click()
    await button(page, "Salvar").click()
    await expect(form).to_have_count(0)
    await expect(row(page, "Lazer")).to_have_accessible_name("Lazer restam R$ 700,00 R$ 0,00 de R$ 700 Junta Restaurantes + Transporte + Casa")


@pytest.mark.parametrize("scheme", ["light", "dark"])
@pytest.mark.parametrize("screen", [PHONE, COMPUTER], ids=["phone", "computer"])
async def test_cotas_are_accessible(december, new_page, screen, scheme):
    page = await new_page(**screen, color_scheme=scheme)
    await enter(page)
    base = page.url.split("#")[0]

    async def check(name: str, of: str = "#/painel") -> None:
        if of:
            await page.goto(base + of)
        await page.evaluate("document.fonts.ready")
        await page.evaluate(AXE.read_text(encoding="utf-8"))
        found = await page.evaluate("axe.run()")
        assert [(v["id"], [n["html"] for n in v["nodes"]]) for v in found["violations"]] == [], name
        small = """[...document.querySelectorAll('.painel :is(a, button), dialog :is(a, button, input)')]
            .map(e => e.type === 'checkbox' ? e.closest('label') : e)
            .filter(e => e.offsetHeight && e.offsetHeight < 44).map(e => e.outerHTML)"""
        assert await page.evaluate(small) == []
        if SHOTS:
            await page.screenshot(path=f"{SHOTS}/{name}-{'phone' if screen is PHONE else 'computer'}-{scheme}.png", animations="disabled")
        await page.set_viewport_size({"width": 320, "height": 568})
        assert await page.evaluate("document.documentElement.scrollWidth") == 320
        if SHOTS and screen is PHONE:
            await page.screenshot(path=f"{SHOTS}/{name}-narrow-{scheme}.png", animations="disabled")
        await page.set_viewport_size(screen["viewport"])

    await entry(december, "4200", kind="income", category=None)
    await entry(december, "500", "2026-11-12", category="Casa")
    await expect(top(page)).to_have_accessible_name(ends("Gastos em dezembro R$ 0,00"))
    await check("none")
    await check("top-none", "#")
    await made(december, 900, "Restaurantes", "Delivery")
    await entry(december, "346.10", category="Restaurantes")
    await expect(top(page)).to_have_accessible_name(ends("Cotas de dezembro R$ 346,10 de R$ 900"))
    await check("one-under")
    await check("top-under", "#")
    await entry(december, "400", category="Delivery")
    await expect(top(page)).to_have_accessible_name(ends("Cotas de dezembro, perto do limite R$ 746,10 de R$ 900"))
    await check("one-near")
    await check("top-near", "#")
    await entry(december, "200", category="Delivery")
    await expect(top(page)).to_have_accessible_name(ends("Cotas de dezembro, acima do limite R$ 946,10 de R$ 900"))
    await check("one-over")
    await check("top-over", "#")
    await entry(december, "1000", kind="refund", category="Delivery")
    await expect(top(page)).to_have_accessible_name(ends("Cotas de dezembro voltou R$ 53,90"))
    await check("one-below-zero")
    await check("top-below-zero", "#")
    await entry(december, "1000", category="Delivery")
    for limit, spent, *names in ((1800, "1412.30", "Mercado"), (600, "490", "Diversão com a criança"), (1200, "1200", "Casa"), (700, "388", "Transporte", "Educação", "Assinaturas")):
        await made(december, limit, *names)
        await entry(december, spent, category=names[0])
    await entry(december, "521", category="Saúde")
    await entry(december, "88.90", category="Contas")
    await page.goto(base + "#/painel")
    await expect(page.get_by_role("link", name="Fora das cotas")).to_have_accessible_name("Fora das cotas R$ 609,90 Saúde e Contas")
    await row(page, "Restaurantes").click()
    await check("many")
    await page.locator("section.cotas").evaluate("e => e.scrollIntoView()")
    await check("many-list", "")
    await check("top-many", "#")
    kept = Cotas(december.store)
    food, *others = [one.id for one in kept.terms()]
    kept.join("Passeios com as crianças", 260000, [food, *others[1:]], 2)
    both = await entry(december, "33", category="Transporte")
    await december.store.update_transaction(both, {"categories": ["Transporte", "Restaurantes"]})
    await page.goto(base + "#/cotas")
    await expect(row(page, "Passeios")).to_be_visible()
    await expect(page.get_by_text("Um gasto que está em duas cotas")).to_be_visible()
    await check("joint", "")
    await row(page, "Passeios").click()
    await row(page, "Passeios").evaluate("e => e.scrollIntoView()")
    await check("joint-open", "")
    await button(page, "Editar a cota Passeios com as crianças").click()
    await check("joint-edit", "")
    await button(page, "Cancelar").click()
    await button(page, "Juntar cotas").click()
    await box(page, "Mercado").check()
    await box(page, "Casa").check()
    await check("joint-new", "")
    await button(page, "Salvar").click()
    await check("joint-nameless", "")
    await button(page, "Cancelar").click()
    await row(page, "Restaurantes").first.click()
    await button(page, "Editar a cota de Restaurantes e Delivery").click()
    await button(page, "Remover").click()
    await check("joint-left", "")
    await page.get_by_role("button", name="Fechar").click()
    await page.goto(base + "#/painel")
    await button(page, "Editar a cota de Restaurantes e Delivery").click()
    await expect(page.get_by_label("Limite por mês em reais")).to_have_value("900,00")
    await page.get_by_label("Limite por mês em reais").fill("1000")
    await check("form", "")
    one = Cotas(december.store).terms()[0]
    Cotas(december.store).change(one.id, one.revision, 2, limit=95000)
    await expect(page.get_by_text("Mudou para R$ 950,00")).to_be_visible()
    await check("form-disputed", "")
    await button(page, "Remover").click()
    await check("remove", "")
