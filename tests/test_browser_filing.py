"""Choosing several categorias in a real browser (#93): with a finger, with the keyboard, and what a screen reader is told;
their line, the Painel's word about them, and a phone that kept what the app of before did. What is done with them is in
test_filing.py."""

# ruff: noqa: F811 - pytest's fixtures are imported, and then asked for by name

from __future__ import annotations

import pytest
from playwright.async_api import expect

from nheww.categories import remove
from nheww.models import Device
from tests.helpers import ANA
from tests.test_browser import (  # noqa: F401
    COMPUTER,
    PHONE,
    SHOTS,
    accessible,
    bruno,
    casa,
    change,
    chromium,
    dev,
    edit,
    enter,
    file_under,
    go,
    line,
    new_page,
    open_line,
    picked,
    playwright,
    recorded,
)
from tests.test_browser_fixos import RENT, button, fixo
from tests.test_browser_list import begun, fill, save
from tests.test_installed import opened_again, until
from tests.test_painel import entry
from tests.test_painel_page import figure, heading, opened

pytestmark = pytest.mark.browser

TRIP = ["Restaurantes", "Lazer"]
NOTE = "Um lançamento pode estar em mais de uma categoria, então a soma delas pode passar do total."


def filing(form):
    return form.get_by_role("group", name="Categorias", exact=True)


async def test_with_a_finger_several_are_chosen_and_the_line_has_them_all(casa, new_page):
    casa.store.add_category("Lazer")
    page = await new_page(**PHONE)
    await opened(page)
    await expect(page.get_by_text(NOTE)).to_have_count(0)
    form = await begun(page)
    await fill(form, "100")
    await filing(form).get_by_role("button", name="Lazer").click()
    await button(form, "Menos categorias").click()
    await expect(picked(form, "Categorias")).to_have_count(2)  # both are in sight with the others put away
    await save(form).click()
    await expect(form).to_have_count(0)
    await expect(page.get_by_text(NOTE)).to_be_visible()
    await page.go_back()
    await expect(line(page, "Sabor Mineiro").locator(".meta")).to_contain_text("Restaurantes, Lazer")
    [made] = await casa.store.find_transactions(text="Sabor Mineiro")
    assert made["categories"] == TRIP


@pytest.mark.parametrize("scheme", ["light", "dark"])
@pytest.mark.parametrize("screen", [PHONE, COMPUTER], ids=["phone", "computer"])
async def test_one_that_was_removed_meanwhile_is_said_and_another_is_chosen(casa, new_page, screen, scheme):
    number = await recorded(casa)
    lazer = casa.store.add_category("Lazer")
    page = await new_page(**screen, color_scheme=scheme)
    await enter(page)
    form = await edit(page)
    await button(form, "Outras categorias").click()
    await filing(form).get_by_role("button", name="Lazer").click()
    remove(casa.store, lazer, Device(1, ANA, "Chrome no Android", casa.now, casa.now))
    await save(form).click()
    await expect(form.get_by_text("A categoria Lazer não existe mais. Escolha outra.")).to_be_visible()
    if SHOTS:
        await page.screenshot(path=f"{SHOTS}/categoria-removida-{'phone' if screen is PHONE else 'computer'}-{scheme}.png")
    await filing(form).get_by_role("button", name="Lazer").click()
    await button(form, "Nova categoria…").click()
    await form.get_by_label("Nome da nova categoria").fill("Viagem")
    await save(form).click()
    await expect(form).to_have_count(0)
    assert (await casa.store.get_transaction(number))["categories"] == ["Restaurantes", "Viagem"]
    assert casa.store.find_category("Lazer") is None


async def test_with_the_keyboard_and_a_new_one_beside_the_others(casa, new_page):
    number = await recorded(casa)
    page = await new_page(**COMPUTER)
    await enter(page)
    form = await edit(page)
    group = filing(form)
    await expect(group).to_have_accessible_description("Pode escolher mais de uma. O valor inteiro conta em cada uma.")
    await group.get_by_role("button", name="Restaurantes").focus()
    others = group.get_by_role("button", name="categorias")
    while not await others.evaluate("one => one === document.activeElement"):
        await page.keyboard.press("Tab")
    await expect(others).to_have_attribute("aria-expanded", "false")
    await page.keyboard.press("Enter")
    await expect(others).to_have_attribute("aria-expanded", "true")
    await page.keyboard.press("Tab")  # what opened comes right after it
    first = await page.evaluate("document.activeElement.textContent")
    await page.keyboard.press("Space")
    await expect(group.get_by_role("button", name=first, exact=True)).to_have_attribute("aria-pressed", "true")
    await expect(group.get_by_role("button", name=first, exact=True)).to_be_focused()
    await button(group, "Nova categoria…").press("Enter")
    name = group.get_by_label("Nome da nova categoria")
    await expect(name).to_be_focused()
    await page.keyboard.type("Viagem")
    await group.get_by_role("button", name="Restaurantes").press("Space")  # taken away while the new one is written
    await expect(name).to_have_value("Viagem")
    await name.press("Enter")
    await expect(form).to_have_count(0)
    assert (await casa.store.get_transaction(number))["categories"] == [first, "Viagem"]


async def test_what_two_people_chose_at_once_is_decided_by_who_saves_last(casa, bruno, new_page):
    number = await recorded(casa)
    page = await new_page(**PHONE)
    await enter(page)
    form = await edit(page)
    await file_under(form, "Restaurantes", new="Viagem")
    await change(casa, number, categories=TRIP)
    await expect(form.get_by_text("Mudou para Restaurantes, Lazer")).to_be_visible()
    await save(form).click()
    await expect(form.get_by_role("alert").filter(has_text="Escolha primeiro")).to_be_visible()
    assert (await casa.store.get_transaction(number))["categories"] == TRIP
    await form.get_by_role("button", name="Usar Restaurantes, Lazer: Categorias").click()
    await expect(form.get_by_label("Nome da nova categoria")).to_have_count(0)
    await expect(picked(form, "Categorias")).to_have_text(["Restaurantes", "Lazer"])
    await filing(form).get_by_role("button", name="Casa").click()
    await save(form).click()
    await expect(form).to_have_count(0)
    assert (await casa.store.get_transaction(number))["categories"] == [*TRIP, "Casa"]
    history = page.get_by_role("list", name="Histórico").get_by_role("listitem")
    await expect(history.last).to_contain_text("Categoria adicionada: Casa")


async def test_a_fixo_has_several(casa, new_page):
    fixo(casa, RENT)
    page = await new_page(**PHONE)
    await opened(page)
    await figure(page, "Editar fixos").click()
    await expect(heading(page, "Fixos")).to_be_focused()
    row = page.get_by_role("list", name="Fixos").get_by_role("button", name="Aluguel")
    await row.click()
    form = page.get_by_role("dialog", name="Editar fixo")
    await expect(picked(form, "Categorias")).to_have_text("Casa")
    await picked(form, "Categorias").click()
    await button(form, "Salvar").click()
    await expect(form.get_by_role("alert")).to_have_text("Escolha uma categoria.")
    await expect(filing(form).get_by_role("button", name="Casa")).to_be_focused()
    await button(form, "Outras categorias").click()
    await expect(button(form, "Nova categoria…")).to_have_count(0)  # only what is on the list
    await filing(form).get_by_role("button", name="Casa").click()
    await filing(form).get_by_role("button", name="Outros").click()
    await button(form, "Salvar").click()
    await expect(form).to_have_count(0)
    await row.click()
    await expect(picked(form, "Categorias")).to_have_text(["Casa", "Outros"])


# What the app of before left on the phone: a text where there is a list now.
OF_BEFORE = """() => new Promise((done, failed) => {
    const asked = indexedDB.open('nheww');
    asked.onsuccess = () => {
        const store = asked.result.transaction('kept', 'readwrite').objectStore('kept'), had = store.get('last');
        had.onsuccess = () => {
            const last = had.result;
            for (const { entry } of last.items) if (entry) delete entry.categories;
            store.put(last, 'last').onsuccess = () => { asked.result.close(); done(last.items.length); };
        };
    };
    asked.onerror = failed;
})"""


async def test_what_the_app_of_before_kept_is_shown_without_internet(casa, new_page):
    await recorded(casa)
    page = await new_page(**PHONE)
    await enter(page)
    await until(page, "navigator.serviceWorker.controller?.state === 'activated'")
    await expect(line(page, "Sabor Mineiro")).to_be_visible()
    await page.goto("/api/me")  # the site without the app
    assert await page.evaluate(OF_BEFORE) > 0
    await casa.stop()
    page = await opened_again(page)
    await expect(line(page, "Sabor Mineiro").locator(".meta")).to_contain_text("Restaurantes")
    await expect(line(page, "Sabor Mineiro").locator(".kind")).to_have_attribute("data-tint", "clay")
    await casa.start()


LONG = ["Restaurantes", "Manutenção e reformas do apartamento", "Viagem de férias da família para a praia", "Otorrinolaringologista"]


@pytest.mark.parametrize("scheme", ["light", "dark"])
@pytest.mark.parametrize("screen", [PHONE, COMPUTER], ids=["phone", "computer"])
async def test_all_of_it_is_accessible_and_many_names_break_no_line(casa, bruno, new_page, screen, scheme):
    async def seen(name: str, title: str) -> None:
        if SHOTS:
            await page.screenshot(path=f"{SHOTS}/filing-{name}-{'phone' if screen is PHONE else 'computer'}-{scheme}.png")
        await accessible(page, title, screen, scheme)
        await page.set_viewport_size({"width": 320, "height": 700})
        # Nothing in the line goes out of it, and the amount is whole.
        wide = "[...document.querySelectorAll('.entry .line, .entry .line *, .edit form *')].filter(e => e.offsetWidth && e.getBoundingClientRect().right > innerWidth).map(e => e.outerHTML)"
        assert await page.evaluate(wide) == []
        if SHOTS and screen is PHONE:
            await page.screenshot(path=f"{SHOTS}/filing-{name}-narrow-{scheme}.png")
        await page.set_viewport_size(screen["viewport"])

    number = await recorded(casa, amount=100)
    await casa.store.update_transaction(number, {"categories": LONG}, by=2)
    await entry(casa, "30", shop="Padaria Trigo")
    page = await new_page(**screen, color_scheme=scheme)
    await enter(page)
    await expect(line(page, "Sabor Mineiro").locator(".meta")).to_contain_text(", ".join(LONG))
    await seen("line", "Conversa")
    form = await edit(page)
    await filing(form).scroll_into_view_if_needed()
    await seen("form", "Editar lançamento")
    await button(form, "Outras categorias").click()
    await button(form, "Nova categoria…").click()
    await seen("open", "Editar lançamento")
    await button(form, "Cancelar").click()
    await seen("details", "Conversa")
    await go(page, "Painel")
    await page.get_by_text(NOTE).scroll_into_view_if_needed()
    await seen("painel", "Dezembro")
