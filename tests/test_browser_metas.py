"""Metas in a real browser: in the Painel, their form, the money put into one and taken out of it, and its line
in the conversa. What it all comes to is in test_metas.py."""

# ruff: noqa: F811 - pytest's fixtures are imported, and then asked for by name

from __future__ import annotations

import re
from datetime import date

import pytest
from playwright.async_api import Locator, Page, expect

from nheww.metas import Metas
from tests.test_browser import (  # noqa: F401
    AXE,
    COMPUTER,
    PHONE,
    SHOTS,
    Finger,
    answered_late,
    bruno,
    casa,
    chromium,
    dev,
    enter,
    go,
    new_page,
    playwright,
    replying,
)
from tests.test_browser_cartoes import button, december, opened  # noqa: F401
from tests.test_browser_fixos import RENT, fixo
from tests.test_browser_look import right
from tests.test_painel import entry
from tests.test_painel_page import heading

pytestmark = pytest.mark.browser

ANA, BRUNO = 1, 2


def meta(casa, name: str = "Viagem", cents: int = 500_000, until: date | None = None) -> int:
    return Metas(casa.store).create(name, cents, until, BRUNO).id


def put(casa, number: int, cents: int, day: int = 12, by: int = BRUNO) -> int:
    one, _ = Metas(casa.store).put(number, cents, date(2026, 12, day), None, person=by, by=by)
    return one.id


def part(page: Page) -> Locator:
    return page.locator(".painel .metas")


def one_meta(page: Page, name: str = "Viagem") -> Locator:
    return part(page).get_by_role("group", name=name, exact=True)


def moved(page: Page) -> Locator:
    """The lines of metas in the conversa."""
    return page.locator(".conversa .saving")


async def test_one_is_created_and_says_how_much_is_missing(december, new_page):
    page = await new_page(**PHONE)
    await opened(page)
    await expect(part(page)).to_contain_text("Crie uma meta")
    await button(page, "Nova meta").click()
    dialog = page.get_by_role("dialog", name="Nova meta")
    await button(dialog, "Salvar").click()
    await expect(dialog.get_by_role("alert")).to_have_text("Escreva o valor assim: 1.234,56.")
    await expect(dialog.get_by_label("Valor da meta em reais")).to_be_focused()
    await dialog.get_by_label("Valor da meta em reais").fill("5000")
    await button(dialog, "Salvar").click()
    await expect(dialog.get_by_role("alert")).to_have_text("Dê um nome para a meta.")
    await dialog.get_by_label("Nome").fill("Viagem")
    await dialog.get_by_label("Para quando (opcional)").fill("2026-12-01")
    await button(dialog, "Salvar").click()
    await expect(dialog.get_by_role("alert")).to_have_text("Esse dia já passou. Escolha outro ou deixe sem data.")
    await dialog.get_by_label("Para quando (opcional)").fill("2027-04-30")
    await button(dialog, "Salvar").click()
    await expect(part(page).get_by_role("status")).to_have_text("Meta criada.")
    await expect(one_meta(page)).to_contain_text("R$ 0,00 de R$ 5.000,00")
    await expect(one_meta(page)).to_contain_text("Faltam R$ 5.000,00 até 30 de abril de 2027. Guarde R$ 1.000,00 por mês para chegar lá.")
    await expect(button(one_meta(page), "Tirar da meta Viagem")).to_have_count(0)  # there is nothing in it
    # A month that is over has no metas of now.
    await button(page, "Mês anterior").click()
    await expect(heading(page, "Novembro")).to_be_visible()
    await expect(part(page)).to_have_count(0)


async def test_money_goes_in_and_comes_out_and_is_not_spent(december, new_page):
    await entry(december, "2000", "2026-12-02", shop="Empresa Horizonte", kind="income", category="Salário")
    meta(december)
    page = await new_page(**PHONE)
    await opened(page)
    await button(one_meta(page), "Guardar na meta Viagem").click()
    dialog = page.get_by_role("dialog", name="Guardar na meta Viagem")
    await expect(dialog.get_by_label("Data")).to_have_value("2026-12-12")
    await dialog.get_by_label("Valor em reais").fill("300")
    await button(dialog, "Guardar").click()
    await expect(part(page).get_by_role("status")).to_have_text("R$ 300,00 guardados na meta Viagem.")
    await expect(one_meta(page)).to_contain_text("R$ 300,00 de R$ 5.000,00")
    summary = page.locator(".summary")
    await expect(summary.locator(".saved")).to_contain_text("Guardado em metas R$ 300,00")
    await expect(summary.locator(".left")).to_contain_text("R$ 1.700,00")
    await expect(summary.locator(".spending")).to_contain_text("R$ 0,00")

    await button(one_meta(page), "Tirar da meta Viagem").click()
    dialog = page.get_by_role("dialog", name="Tirar da meta Viagem")
    await expect(dialog).to_contain_text("Esta meta tem R$ 300,00.")
    await dialog.get_by_label("Valor em reais").fill("300,01")
    await button(dialog, "Tirar").click()
    await expect(dialog.get_by_role("alert")).to_have_text("Esta meta só tem R$ 300,00.")
    await dialog.get_by_label("Valor em reais").fill("120")
    await button(dialog, "Tirar").click()
    await expect(part(page).get_by_role("status")).to_have_text("R$ 120,00 tirados da meta Viagem.")
    await expect(summary.locator(".left")).to_contain_text("R$ 1.820,00")

    # What is left opens into both, and what was saved into it alone.
    await summary.locator(".left a").click()
    await expect(page.locator(".painel")).to_contain_text("Guardado na meta")
    await expect(page.get_by_role("list", name="Metas").locator(".saving")).to_have_count(2)
    amounts = page.get_by_role("list", name="Metas").locator(".amount")
    assert [" ".join(one.split()) for one in await amounts.all_inner_texts()] == ["voltou, +R$ 120,00", "R$ 300,00"]  # what comes out raises it
    await expect(page.get_by_role("list", name="Lançamentos").locator(".entry")).to_have_count(1)
    await page.locator(".back").click()
    await summary.locator(".saved a").click()
    await expect(page.locator(".painel .total")).to_have_text("R$ 180,00")
    await expect(page.locator(".painel")).to_contain_text("Dezembro. Não conta como gasto")
    assert "+" not in "".join(await page.locator(".painel .saving .amount").all_inner_texts())
    await page.locator(".back").click()
    fixo(december, RENT)  # so that something is still expected this month
    await page.locator(".until-the-end [data-of=still-left]").click()
    await expect(page.locator(".painel")).to_contain_text("Guardado na meta")
    await expect(page.get_by_role("list", name="Metas")).to_contain_text("+R$ 120,00")


async def test_one_that_looks_told_already_is_asked_about(december, new_page):
    trip = meta(december)
    put(december, trip, 30_000)
    page = await new_page(**PHONE)
    await opened(page)
    await button(one_meta(page), "Guardar na meta Viagem").click()
    dialog = page.get_by_role("dialog")
    await dialog.get_by_label("Valor em reais").fill("300")
    await button(dialog, "Guardar").click()
    await expect(dialog.get_by_role("alert")).to_contain_text("Parece que isso já está registrado:")
    await expect(dialog.get_by_role("alert")).to_contain_text("R$ 300,00 na meta Viagem")
    await button(dialog, "É outro, registrar também").click()
    await expect(one_meta(page)).to_contain_text("R$ 600,00 de R$ 5.000,00")


async def test_a_form_sent_again_after_a_lost_answer_counts_once(december, new_page):
    meta(december)
    page = await new_page(**PHONE)
    await opened(page)

    async def lost(route) -> None:
        await route.fetch()
        await route.abort()

    await page.route("**/api/metas/*/savings", lost)
    await button(one_meta(page), "Guardar na meta Viagem").click()
    dialog = page.get_by_role("dialog")
    await dialog.get_by_label("Valor em reais").fill("300")
    await button(dialog, "Guardar").click()
    await expect(dialog.get_by_role("alert")).to_contain_text("Sem conexão com o nheww.")
    await page.unroute("**/api/metas/*/savings")
    # Another amount: what is there already is shown, to be corrected.
    await dialog.get_by_label("Valor em reais").fill("350")
    await button(dialog, "Guardar").click()
    dialog = page.get_by_role("dialog", name="Editar o que foi guardado")
    await expect(dialog).to_contain_text("Isso já estava registrado com o que você escreveu antes.")
    await expect(dialog.get_by_label("Valor em reais")).to_have_value("350")
    await button(dialog, "Salvar").click()
    await expect(one_meta(page)).to_contain_text("R$ 350,00 de R$ 5.000,00")


async def test_its_line_in_the_conversa_opens_is_corrected_and_excluded(december, new_page):
    trip, _ = meta(december), meta(december, "Carro novo", 900_000)
    put(december, trip, 30_000)
    page = await new_page(**PHONE)
    await enter(page)
    line = moved(page)
    await expect(line).to_contain_text("Bruno guardou")
    await expect(line).to_contain_text("Viagem")
    await expect(line).to_contain_text("Guardado na meta")
    await line.get_by_role("button", expanded=False).click()
    await expect(line.locator("dl")).to_contain_text("Quem guardouBruno")
    await button(line, "Editar").click()
    dialog = page.get_by_role("dialog", name="Editar o que foi guardado")
    await dialog.get_by_label("Valor em reais").fill("200")
    await button(dialog, "Carro novo").click()
    await button(dialog, "Salvar").click()
    await expect(line).to_contain_text("Carro novo")
    await expect(line).to_contain_text("atualizado")
    await expect(line.get_by_role("list", name="Histórico")).to_contain_text("Valor: de R$ 300,00 para R$ 200,00")
    await button(line, "Excluir").click()
    await expect(line.get_by_role("alertdialog")).to_contain_text("O dinheiro sai da meta e volta a ficar livre no mês em que foi guardado. Dá para restaurar em até 30 dias.")
    await button(line, "Excluir").click()
    await expect(button(line, "Restaurar")).to_be_focused()
    await expect(line).to_contain_text("Excluído")
    await button(line, "Restaurar").click()
    await expect(button(line, "Excluir")).to_be_focused()
    [_, car] = Metas(december.store).all()
    assert car.saved == 20_000


async def test_what_the_other_person_does_meanwhile_is_asked_about(december, new_page):
    trip = meta(december)
    number = put(december, trip, 30_000)
    page = await new_page(**PHONE)
    await opened(page)
    await button(one_meta(page), "Editar a meta Viagem").click()
    dialog = page.get_by_role("dialog", name="Editar meta")
    await dialog.get_by_label("Valor da meta em reais").fill("6000")
    Metas(december.store).change(trip, 1, BRUNO, name="Férias", amount=700_000)
    await expect(dialog.get_by_role("alert")).to_contain_text("Bruno mudou esta meta enquanto você editava.")
    await expect(dialog.get_by_label("Nome")).to_have_value("Férias")
    await button(dialog, "Salvar").click()
    await button(dialog, "Manter o meu: Valor da meta em reais").click()
    await button(dialog, "Salvar").click()
    await expect(part(page).get_by_role("status")).to_have_text("Meta salva.")
    await expect(one_meta(page, "Férias")).to_contain_text("R$ 300,00 de R$ 6.000,00")
    # And of what was put into it.
    await one_meta(page, "Férias").get_by_role("link", name="Histórico da meta Férias").click()
    line = page.locator(".painel .saving")
    await line.get_by_role("button", expanded=False).click()
    await button(line, "Editar").click()
    dialog = page.get_by_role("dialog")
    await dialog.get_by_label("Valor em reais").fill("250")
    Metas(december.store).correct(number, 1, BRUNO, cents=40_000)
    await expect(dialog.get_by_role("alert")).to_contain_text("Bruno mudou isso enquanto você editava.")
    await button(dialog, "Usar R$ 400,00: Valor em reais").click()
    await button(dialog, "Salvar").click()
    await expect(page.locator(".painel .total")).to_have_text("R$ 400,00")


async def test_nobody_is_told_that_they_changed_it_themselves(december, new_page):
    trip = meta(december)
    number = put(december, trip, 30_000)
    page = await new_page(**PHONE)
    await opened(page)
    await button(one_meta(page), "Editar a meta Viagem").click()
    dialog = page.get_by_role("dialog", name="Editar meta")
    alerts = await answered_late(page, f"**/api/metas/{trip}", "/api/metas")
    await dialog.get_by_label("Valor da meta em reais").fill("6000")
    await button(dialog, "Salvar").click()
    await expect(dialog).to_have_count(0)
    await one_meta(page).get_by_role("link", name="Histórico da meta Viagem").click()
    line = page.locator(".painel .saving")
    await line.get_by_role("button", expanded=False).click()
    await button(line, "Editar").click()
    dialog = page.get_by_role("dialog")
    more = await answered_late(page, f"**/api/savings/{number}", f"/api/savings/{number}")
    await dialog.get_by_label("Valor em reais").fill("250")
    await button(dialog, "Salvar").click()
    await expect(dialog).to_have_count(0)
    [one] = Metas(december.store).all()
    assert alerts == more == [] and (one.amount, one.saved) == (600_000, 25_000)


async def test_the_page_of_one_has_what_went_in_and_out(december, new_page):
    trip = meta(december)
    put(december, trip, 30_000, day=3)
    put(december, trip, -5_000, day=10, by=ANA)
    page = await new_page(**PHONE)
    await opened(page)
    await one_meta(page).get_by_role("link", name="Histórico da meta Viagem").click()
    await expect(heading(page, "Viagem")).to_be_focused()
    lines = page.locator(".painel .saving")
    await expect(lines).to_have_count(2)
    await expect(lines.first).to_contain_text("Tirado")
    await expect(lines.first).to_contain_text("Ana")
    await expect(page.locator(".painel .total")).to_have_text("R$ 250,00")
    # What is excluded there leaves the total, and can be brought back in its place.
    await lines.first.get_by_role("button", expanded=False).click()
    await button(lines.first, "Excluir").click()
    await expect(lines.first.get_by_role("alertdialog")).to_contain_text("O dinheiro volta para a meta")
    await button(lines.first, "Excluir").click()
    await expect(page.locator(".painel .total")).to_have_text("R$ 300,00")
    await expect(lines).to_have_count(2)
    await button(lines.first, "Restaurar").click()
    await expect(page.locator(".painel .total")).to_have_text("R$ 250,00")
    await button(page, "Guardar na meta Viagem").click()
    await page.get_by_label("Valor em reais").fill("50")
    await button(page.get_by_role("dialog"), "Guardar").click()
    await expect(lines).to_have_count(3)
    await page.locator(".back").click()
    await expect(one_meta(page).get_by_role("link", name="Histórico da meta Viagem")).to_be_focused()


async def test_with_the_keyboard_alone(december, new_page):
    page = await new_page(**PHONE)
    await enter(page)
    keys = page.keyboard
    await button(page, "Mais").focus()
    await keys.press("Enter")
    await keys.press("Tab")
    await keys.press("Tab")
    await keys.press("Enter")
    await expect(heading(page, "Dezembro")).to_be_focused()
    await button(page, "Nova meta").focus()
    await keys.press("Enter")
    dialog = page.get_by_role("dialog")
    await expect(dialog.get_by_role("heading", name="Nova meta")).to_be_focused()  # what it is comes before its fields
    await expect(dialog.get_by_label("Nome")).to_be_visible()  # until then there is only "Cancelar"
    await keys.press("Tab")  # "Fechar"
    await expect(button(dialog, "Fechar")).to_be_focused()
    await keys.press("Tab")
    await keys.type("5000")
    await keys.press("Enter")
    await expect(dialog.get_by_label("Nome")).to_be_focused()  # the one with the mistake
    await keys.type("Viagem")
    await keys.press("Enter")
    await expect(button(page, "Nova meta")).to_be_focused()
    for opens, amount, said in (("Guardar na", "300", "R$ 300,00 guardados na meta Viagem."), ("Tirar da", "120", "R$ 120,00 tirados da meta Viagem.")):
        way = button(one_meta(page), f"{opens} meta Viagem")
        await way.focus()
        await keys.press("Enter")
        await expect(dialog.get_by_role("heading", name=f"{opens} meta Viagem")).to_be_focused()
        await expect(dialog.get_by_label("Valor em reais")).to_be_visible()
        await keys.press("Tab")
        await keys.press("Tab")
        await keys.type(amount)
        await keys.press("Enter")
        await expect(part(page).get_by_role("status")).to_have_text(said)
        await expect(way).to_be_focused()
    way = button(one_meta(page), "Editar a meta Viagem")
    await way.focus()
    await keys.press("Enter")
    await expect(dialog.get_by_role("heading", name="Editar meta")).to_be_focused()
    await keys.press("Escape")
    await expect(way).to_be_focused()
    # Its page, back and forward.
    way = one_meta(page).get_by_role("link", name="Histórico da meta Viagem")
    await way.focus()
    await keys.press("Enter")
    await expect(heading(page, "Viagem")).to_be_focused()
    await page.go_back()
    await expect(way).to_be_focused()
    await page.go_forward()
    await expect(heading(page, "Viagem")).to_be_focused()


async def test_removing_says_what_happens_to_the_money(december, new_page):
    trip = meta(december)
    put(december, trip, 30_000)
    page = await new_page(**PHONE)
    await opened(page)
    await button(one_meta(page), "Editar a meta Viagem").click()
    await button(page, "Remover").click()
    dialog = page.get_by_role("dialog", name="Remover a meta Viagem?")
    await expect(dialog).to_contain_text("Os R$ 300,00 guardados nela voltam a ficar livres em dezembro. Não dá para desfazer.")
    put(december, trip, 10_000, day=11)
    await button(dialog, "Remover").click()
    await expect(dialog.get_by_role("alert")).to_have_text("Esta meta mudou enquanto você olhava. Confira como ficou.")
    await expect(dialog).to_contain_text("Os R$ 400,00 guardados nela")
    await button(dialog, "Remover").click()
    await expect(page.get_by_role("dialog")).to_have_count(0)
    await expect(heading(page, "Dezembro")).to_be_focused()
    await expect(part(page).get_by_role("status")).to_have_text("Você removeu a meta Viagem. R$ 400,00 voltaram a ficar livres.")
    await expect(part(page).get_by_role("group")).to_have_count(0)
    # Its line in the conversa says so, and offers nothing.
    await go(page, "Conversa")
    last = moved(page).last
    await expect(last).to_contain_text("Meta removida")
    await last.get_by_role("button", expanded=False).click()
    await expect(last).to_contain_text("Esta meta foi removida. Não dá mais para mudar o que está aqui.")
    await expect(button(last, "Excluir")).to_have_count(0)


async def test_the_menu_and_a_reply_know_it(december, new_page):
    put(december, meta(december), 30_000)
    page = await new_page(**PHONE)
    await enter(page)
    finger = Finger(page)
    await finger.down(moved(page).locator(".amount"))
    menu = page.get_by_role("dialog", name="Opções do que foi guardado na meta")
    await expect(menu).to_contain_text("Viagem R$ 300,00, guardado na meta")
    await finger.up()
    await page.wait_for_timeout(350)  # letting go presses nothing for this long
    await expect(button(menu, "Copiar")).to_have_count(0)
    await button(menu, "Editar").click()
    await expect(page.get_by_label("Valor em reais")).to_have_value("300,00")
    await page.keyboard.press("Escape")
    await button(page, "Responder ao que foi guardado na meta Viagem, R$ 300,00").focus()
    await page.keyboard.press("Enter")
    await expect(replying(page)).to_contain_text("Viagem R$ 300,00, guardado na meta")


async def test_reached_and_late_are_said(december, new_page):
    trip = meta(december, cents=30_000)
    put(december, trip, 30_000)
    late = meta(december, "Reserva", 80_000, date(2026, 12, 20))
    put(december, late, 10_000)
    december.pass_time(days=9)
    page = await new_page(**PHONE)
    await opened(page)
    await expect(one_meta(page)).to_contain_text("Meta alcançada")
    await expect(one_meta(page, "Reserva")).to_contain_text("O dia 20 de dezembro já passou, e faltam R$ 700,00.")


@pytest.mark.parametrize("scheme", ["light", "dark"])
@pytest.mark.parametrize("screen", [PHONE, COMPUTER], ids=["phone", "computer"])
async def test_metas_are_accessible(december, new_page, screen, scheme):
    page = await new_page(**screen, color_scheme=scheme)
    size = screen["viewport"]

    async def check(name: str, see: Locator | None = None) -> None:
        await page.evaluate("document.fonts.ready")
        await page.evaluate(AXE.read_text(encoding="utf-8"))
        found = await page.evaluate("axe.run()")
        assert [(v["id"], [n["html"] for n in v["nodes"]]) for v in found["violations"]] == [], name
        for width in [size["width"], 320] if screen is PHONE else [size["width"]]:
            await page.set_viewport_size({"width": width, "height": size["height"]})
            await right(page)
            if SHOTS:
                if see:
                    await see.evaluate("e => e.scrollIntoView({block: 'center'})")
                await page.screenshot(path=f"{SHOTS}/{name}-{width}-{scheme}.png", animations="disabled")
        await page.set_viewport_size(size)

    await opened(page)
    base = page.url.split("#")[0]
    await expect(part(page)).to_be_visible()
    await check("painel-none", part(page))
    await entry(december, "3000", "2026-12-02", shop="Empresa Horizonte", kind="income", category="Salário")
    trip = meta(december, "Viagem de férias da família toda para a praia", 1_234_567, date(2027, 7, 31))
    done = meta(december, "Geladeira", 250_000)
    late = meta(december, "Reserva", 80_000, date(2026, 12, 12))
    put(december, trip, 100_000, day=4)
    number = put(december, trip, 45_050)
    put(december, trip, -20_000, by=ANA)
    put(december, done, 250_000, day=5)
    put(december, late, 10_000)
    december.pass_time(days=1)
    await page.reload()
    await expect(one_meta(page, "Reserva")).to_contain_text("já passou")
    await check("painel-summary", page.locator(".summary"))
    await check("painel-some", part(page))
    await button(page, "Nova meta").click()
    await expect(page.get_by_label("Nome")).to_be_visible()
    await check("form-new")
    await page.keyboard.press("Escape")
    await button(page, "Editar a meta Reserva").click()
    await expect(page.get_by_label("Nome")).to_have_value("Reserva")
    await check("form-edit")
    await button(page, "Remover").click()
    await check("form-removing")
    await page.keyboard.press("Escape")
    await button(page, "Tirar da meta Reserva").click()
    await expect(page.get_by_label("Valor em reais")).to_be_visible()
    await check("form-out")
    await page.keyboard.press("Escape")
    await button(page, "Guardar na meta Reserva").click()
    await page.get_by_label("Valor em reais").fill("100")
    await button(page.get_by_role("dialog"), "Guardar").click()
    await expect(page.get_by_role("dialog").get_by_role("alert")).to_be_visible()
    await check("form-alike")
    await page.keyboard.press("Escape")
    await page.goto(f"{base}#/painel/2026-12/left")
    await expect(page.locator(".painel .saving")).to_have_count(5)
    await check("list-left")
    await page.goto(f"{base}#/painel/meta/{trip}")
    await expect(page.locator(".painel .saving")).to_have_count(3)
    await check("page")
    await page.locator(".painel .saving").nth(1).get_by_role("button", expanded=False).click()
    await expect(page.locator(".painel dl")).to_contain_text("Quem guardou")
    await check("details")
    await button(page.locator(".painel"), "Editar").click()
    await expect(page.get_by_label("Valor em reais")).to_have_value("450,50")
    await check("form-correct")
    await page.keyboard.press("Escape")
    await page.goto(f"{base}#")
    line = moved(page).filter(has_text=re.compile("450,50"))
    await line.get_by_role("button", expanded=False).click()
    await expect(line.locator("dl")).to_contain_text("Quem guardou")
    await check("conversa", line)
    await button(line, "Excluir").click()
    await check("conversa-excluding", line)
    await button(line, "Excluir").click()
    await expect(button(line, "Restaurar")).to_be_visible()
    await check("conversa-excluded", line)
    assert number
