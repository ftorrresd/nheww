"""An extrato that is being read, in a real browser (#80): what nheww asks about the file, how far it is, and what a person sees
before anything changes. What is read, and how, is in test_reading.py."""

# ruff: noqa: F811 - pytest's fixtures are imported, and then asked for by name

from __future__ import annotations

import asyncio
import re

import pytest
from playwright.async_api import Page, expect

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
from tests.test_browser_conferencias import NAME, item, november, part  # noqa: F401
from tests.test_browser_look import right

pytestmark = pytest.mark.browser

HEAD = ["Banco Lua", "Extrato de conta corrente", "Agência 0417 Conta 83261-5", "31/10/2026 SALDO ANTERIOR 1.000,00"]
LINES = [
    "03/11/2026 COMPRA DEBITO SABOR MINEIRO 45,00-", "05/11/2026 COMPRA DEBITO LOJA AZUL 189,90-", "09/11/2026 PIX ENVIADO RONALDA SOUZA 150,00-",
    "10/11/2026 TED RECEBIDA HORIZONTE AZUL SERVICOS 5.200,00", "14/11/2026 COMPRA DEBITO LOJA AZUL CENTRO 62,30-",
]  # fmt: skip
FOOT = ["30/11/2026 SALDO FINAL 5.752,80"]
EXTRATO = {"is": "extrato", "bank": "Banco Lua", "contas": [1]}


async def give(casa, page: Page, lines: list[str], *, text: str = "", done: bool = True) -> None:
    file = {"name": "extrato-novembro.txt", "mimeType": "text/plain", "buffer": "\n".join(lines).encode()}
    await page.locator('input[type="file"]').last.set_input_files(file)
    if text:
        await page.get_by_role("textbox", name=re.compile("Mensagem|legenda", re.IGNORECASE)).last.fill(text)
    await button(page, "Enviar").click()
    await expect(page.locator(".mine .ticks").last).to_have_attribute("aria-label", re.compile("Enviada|Recebida|Lida"))
    if done:
        await casa.engine.idle()


async def other_conta(casa) -> None:
    casa.db.run("INSERT INTO contas (name, slug, bank, agency, number, kind) VALUES ('Poupança da Ana', 'poupanca da ana', 'Banco Lua', '', '', 'savings')")
    casa.db.run("INSERT INTO conta_owners (conta_id, user_id) VALUES (2, 1)")


async def test_what_nheww_asks_is_answered_where_it_stands(november, new_page):
    await other_conta(november)
    page = await new_page(**PHONE)
    await enter(page)
    november.llm.recognised = [{"is": "unsure", "contas": [1, 2]}]
    await give(november, page, [HEAD[1], HEAD[3], *LINES, *FOOT])
    await expect(item(page)).to_contain_text("Não tenho certeza do que é extrato-novembro.txt. É o extrato de uma conta?")
    await button(item(page), "Sim, é um extrato").click()
    await expect(item(page)).to_contain_text("De qual conta é este extrato?")
    await button(item(page), "Poupança da Ana").click()
    await expect(item(page)).to_contain_text("Poupança da Ana, 3 a 14 de novembro, 5 movimentações")
    await expect(button(item(page), "Pode conferir")).to_be_visible()


async def test_one_with_a_wrong_sum_is_discarded_or_goes_on(november, new_page):
    page = await new_page(**PHONE)
    await enter(page)
    november.llm.recognised = [EXTRATO, EXTRATO]
    await give(november, page, [*HEAD, *LINES[1:], *FOOT])
    await expect(item(page)).to_contain_text("No fim, o banco diz R$ 5.752,80, e as movimentações que eu li dão R$ 5.797,80. A diferença é de R$ 45,00.")
    await item(page).get_by_role("link", name="Ver as movimentações").click()
    await button(page.locator(".painel > .conferencia"), "Descartar").click()
    await expect(page.get_by_text("Ana descartou esta conferência.")).to_be_visible()
    await give(november, page, [*HEAD, *LINES[1:], *FOOT, ""])
    await button(item(page), "Continuar assim mesmo").click()
    await expect(item(page)).to_contain_text("por responder")


STATES = ["is-one", "which-conta", "reading", "again", "wrong-sum", "not-all"]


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
    casa.llm.recognised, lines, text = [EXTRATO], [*HEAD, *LINES, *FOOT], ""
    if state == "is-one":
        casa.llm.recognised = [{"is": "unsure", "contas": [1]}]
    elif state == "which-conta":
        await other_conta(casa)
        casa.llm.recognised, lines = [{"is": "extrato", "contas": [1, 2]}], [HEAD[1], HEAD[3], *LINES, *FOOT]
    elif state == "reading":
        lines = [*HEAD, *LINES * 40, *FOOT]
        casa.llm.lines = [mechanical, mechanical, never]
    elif state == "again":
        lines = [*HEAD, *LINES[1:], *FOOT]
        casa.llm.lines = [mechanical, never]
    elif state == "wrong-sum":
        lines = [*HEAD, *LINES[1:], *FOOT]
    elif state == "not-all":
        text, casa.llm.leaves = "ignora as compras da Loja Azul", ["2, 5"]
        casa.llm.recognised = [EXTRATO | {"leaves_out": True}]
        lost = "16/11/2026 PGTO TITULO 00190.00009 CONSTRUTORA HORIZONTE 1.2 34,56"

        def refused(there):
            return mechanical({n: line for n, line in there.items() if line != lost})

        casa.llm.lines, lines = [refused] * 3, [*HEAD, *LINES, lost, *FOOT]
    still = state in ("reading", "again")
    await give(casa, page, lines, text=text, done=not still)
    says = {
        "is-one": "É o extrato de uma conta?", "which-conta": "De qual conta é este extrato?", "reading": "100 de 205 linhas",
        "again": "estou lendo de novo", "wrong-sum": "A soma não bate", "not-all": "Uma parte do arquivo não foi lida.",
    }  # fmt: skip
    await expect(item(page)).to_contain_text(says[state])
    await looks("item")
    if state in ("wrong-sum", "not-all"):
        await item(page).get_by_role("link", name="Ver as movimentações").click()
        await expect(page.locator(".entries .message").first).to_be_visible()
        await looks("page")
        if state == "not-all":
            await expect(part(page, "Deixadas de fora a pedido").locator(".message")).to_have_count(2)
            await part(page, "Deixadas de fora a pedido").evaluate("one => one.scrollIntoView()")
            await looks("left-out")
        await accessible(page, NAME, screen, scheme)
    waits.set()
    await casa.engine.idle()
