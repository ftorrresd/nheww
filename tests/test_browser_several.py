"""Several extratos in one conferência, in a real browser (#81): where each of them is, the form that comes filled in, and up to which day a
conta was checked. What becomes of them is in test_several.py."""

# ruff: noqa: F811 - pytest's fixtures are imported, and then asked for by name

from __future__ import annotations

import asyncio

import pytest
from playwright.async_api import Page, expect

from tests.extratos import ofx
from tests.helpers import mechanical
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
from tests.test_browser_cartoes import button, december  # noqa: F401
from tests.test_browser_conferencias import LUA, NAME, NOVEMBER, item, november  # noqa: F401
from tests.test_browser_look import right
from tests.test_browser_reading import EXTRATO, FOOT, HEAD, LINES

pytestmark = pytest.mark.browser

SOL = {"bank": "888", "org": "Banco Sol", "agency": "22", "number": "4455-6"}
SHOPS = [("04", "-88.40", "Compra no débito - MERCADO GIRASSOL"), ("19", "-35.00", "Pix enviado - RONALDA SOUZA")]


async def attach(casa, page: Page, *files: tuple[str, str], done: bool = True) -> None:
    kinds = {"ofx": "application/x-ofx", "txt": "text/plain"}
    chosen = [{"name": name, "mimeType": kinds[name[-3:]], "buffer": data.encode()} for name, data in files]
    await page.locator('input[type="file"]').last.set_input_files(chosen)
    await button(page, "Enviar").click()
    await expect(page.locator(".mine .ticks").last).to_be_visible()
    if done:
        await casa.engine.idle()


async def test_the_form_of_a_new_conta_is_confirmed_by_a_person(november, new_page):
    page = await new_page(**PHONE)
    await enter(page)
    await attach(november, page, ("lua.ofx", ofx(*NOVEMBER, **LUA)), ("sol.ofx", ofx(*SHOPS, **SOL)))
    await expect(item(page)).to_contain_text("Este extrato (Banco Sol, final 4556) é de uma conta que ainda não está cadastrada.")
    await button(item(page), "Cadastrar a conta").click()
    form = page.get_by_role("dialog", name="Nova conta")
    await expect(form.get_by_label("Banco")).to_have_value("Banco Sol")
    await expect(form.get_by_label("Número")).to_have_value("4455-6")
    await button(form, "Agora não").click()
    await expect(form).to_have_count(0)
    await expect(button(item(page), "Cadastrar a conta")).to_be_visible()  # it waits
    await expect(button(item(page), "Pode conferir")).to_be_visible()  # and the other one does not

    await button(item(page), "Cadastrar a conta").click()
    await form.get_by_label("Nome").fill("Sol da Ana")
    await button(form, "Salvar").click()
    await expect(form.get_by_role("alert")).to_contain_text("Escolha de quem é a conta.")  # all that was missing
    await form.get_by_label("Ana", exact=True).check()
    await button(form, "Salvar").click()
    await expect(item(page)).to_contain_text("Sol da Ana, 1º a 30 de novembro, 2 movimentações")
    await expect(button(item(page), "Cadastrar a conta")).to_have_count(0)


async def test_one_of_them_is_taken_out_on_the_page(november, new_page):
    page = await new_page(**PHONE)
    await enter(page)
    await attach(november, page, ("lua.ofx", ofx(*NOVEMBER, **LUA)), ("sol.ofx", ofx(*SHOPS, **SOL)))
    await item(page).get_by_role("link", name="Ver as movimentações").click()
    there = page.locator(".painel > .conferencia")
    await there.get_by_role("button", name="Descartar sol.ofx").click()
    await expect(there).not_to_contain_text("Banco Sol")
    await button(there, "Pode conferir").click()
    await expect(there).to_contain_text("por responder")


STATES = ["stages", "joined", "form", "checked"]


@pytest.mark.parametrize("scheme", ["light", "dark"])
@pytest.mark.parametrize("screen", [PHONE, COMPUTER], ids=["phone", "computer"])
@pytest.mark.parametrize("state", STATES)
async def test_every_state_reads_well_on_every_screen(november, new_page, state, screen, scheme):
    casa, page = november, await new_page(**screen, color_scheme=scheme)

    async def looks(name: str) -> None:
        await right(page)
        if SHOTS:
            size = "phone" if screen is PHONE else "computer"
            await page.screenshot(path=f"{SHOTS}/{state}-{name}-{size}-{scheme}.png", animations="disabled")

    waits = asyncio.Event()

    async def never(there):
        await waits.wait()
        return mechanical(there)

    await enter(page)
    wrong = ofx(("01", "800.00", "SALDO ANTERIOR"), *SHOPS, closing=700, **LUA)
    casa.llm.recognised = [EXTRATO]
    if state == "stages":  # one that is read, one that waits for its conta, one with a wrong sum, and one that nheww is at
        casa.llm.lines = [mechanical, never]
        await attach(casa, page, ("lua.ofx", ofx(*NOVEMBER, **LUA)), ("sol.ofx", ofx(*SHOPS, **SOL)), ("de-novo.ofx", wrong), ("novembro.txt", "\n".join([*HEAD, *LINES * 30, *FOOT])), done=False)
        await expect(item(page)).to_contain_text("Lendo novembro.txt… 50 de")
        await expect(item(page)).to_contain_text("Continuar assim mesmo")
    else:
        await attach(casa, page, ("lua.ofx", ofx(*NOVEMBER, **LUA)))
        await expect(item(page)).to_contain_text("eu começo sozinho")
        if state == "checked":
            await looks("begin")
        if state != "form":
            await button(item(page), "Pode conferir").click()
            await expect(item(page)).to_contain_text("Pergunta 1 de")
    if state in ("joined", "form"):
        await attach(casa, page, ("sol.ofx", ofx(*SHOPS, **SOL)))
        await expect(button(item(page), "Cadastrar a conta")).to_be_visible()
    if state == "checked":
        await page.goto(page.url.partition("#")[0] + "#/contas")
        await expect(page.get_by_text("Conferida até 30/11")).to_be_visible()
        await looks("contas")
    elif state == "form":
        await looks("item")
        await button(item(page), "Cadastrar a conta").click()
        await expect(page.get_by_role("dialog", name="Nova conta")).to_contain_text("Já preenchi com o que está em sol.ofx.")
        await looks("dialog")
    else:
        await item(page).evaluate("one => one.scrollIntoView()")
        await looks("item")
        await item(page).get_by_role("link", name="Ver").click()
        await expect(page.locator(".painel > .conferencia")).to_contain_text("Banco Sol")
        await looks("page")
        await accessible(page, NAME, screen, scheme)
    waits.set()
    await casa.engine.idle()
