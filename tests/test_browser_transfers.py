"""Money that only changed place, on the page of a conferência, in a real browser (#84). What becomes a transferência is in test_transfers.py."""

# ruff: noqa: F811 - pytest's fixtures are imported, and then asked for by name

from __future__ import annotations

from datetime import date

import pytest
from playwright.async_api import expect

from nheww.contas import Contas, Given
from tests.extratos import ofx
from tests.helpers import FakeLLM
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
from tests.test_browser_conferencias import NAME, asked, item, part
from tests.test_browser_look import right
from tests.test_browser_several import attach

pytestmark = pytest.mark.browser

HERS = {"bank": "0260", "org": "NU PAGAMENTOS S.A.", "agency": "1", "number": "1234567-8"}
HIS = {"bank": "888", "org": "Banco Sol", "agency": "22", "number": "4455-6"}


@pytest.fixture
async def two(december):
    """Ana's conta and Bruno's, and what each of them told of November."""
    december.llm = FakeLLM()
    await december.restart()
    contas = Contas(december.store)
    contas.add(Given("Nubank da Ana", "Nubank", "checking", (1,), "0001", "1234567-8", holders=("Ana Prado Lima",)), 2)
    contas.add(Given("Sol do Bruno", "Banco Sol", "checking", (2,), "22", "4455-6", holders=("Bruno Costa",)), 2)
    outros = december.store.find_category("Outros")["id"]
    for day, amount, kind, party, person in ((5, "500", "expense", "Bruno", 1), (12, "90", "expense", "Bruno", 1), (12, "90", "income", "Ana", 2)):
        await december.store.insert_transaction(
            kind=kind, amount=amount, currency="BRL", occurred_on=date(2026, 11, day), hour=None, description="Pix pro Bruno" if person == 1 else "Pix da Ana",
            counterparty=party, method="pix", user_id=person, created_by=person, category_ids=[outros] if kind == "expense" else [],
        )  # fmt: skip
    return december


OUT = [("05", "-500.00", "Pix enviado - BRUNO COSTA"), ("12", "-90.00", "Pix enviado - BRUNO COSTA"), ("16", "-200.00", "SAQUE 24H 0321"),
       ("17", "-80.00", "Pix enviado - ANA PRADO LIMA"), ("20", "-1200.00", "Pix enviado - BRUNO COSTA")]  # fmt: skip
NIGHTLY = [(f"{day:02}", f"{sign}{310 + day}.00", f"BB Rende Fácil - {what}") for day in range(2, 14) for sign, what in (("-", "APLICACAO"), ("", "RESGATE"))]
INTO = [("05", "500.00", "Pix recebido - ANA PRADO LIMA"), ("12", "90.00", "Pix recebido - ANA PRADO LIMA"), ("20", "1200.00", "Pix recebido - ANA PRADO LIMA")]


@pytest.mark.parametrize("scheme", ["light", "dark"])
@pytest.mark.parametrize("screen", [PHONE, COMPUTER], ids=["phone", "computer"])
async def test_transferencias_on_the_page_of_a_conferencia(two, new_page, screen, scheme):
    page = await new_page(**screen, color_scheme=scheme)

    async def looks(name: str) -> None:
        await right(page)
        if name != "item":
            await accessible(page, NAME, screen, scheme)
        if SHOTS:
            size = "phone" if screen is PHONE else "computer"
            await page.set_viewport_size({"width": screen["viewport"]["width"], "height": 1900})
            await page.wait_for_timeout(200)
            await page.screenshot(path=f"{SHOTS}/{name}-{size}-{scheme}.png", animations="disabled")
            await page.set_viewport_size(screen["viewport"])

    await enter(page)
    await attach(two, page, ("ana.ofx", ofx(*OUT, *NIGHTLY, **HERS)), ("bruno.ofx", ofx(*INTO, **HIS)))
    await button(item(page), "Pode conferir").click()
    await two.engine.idle()

    # What two people told is asked about, and only a tap answers it.
    await expect(item(page)).to_contain_text("Parece que esta transferência interna foi contada duas vezes")
    await expect(button(item(page), "Outra resposta")).to_have_count(0)
    await looks("item")
    await item(page).get_by_role("link", name="Ver a conferência").click()
    await expect(page.get_by_role("heading", name=NAME)).to_be_visible()
    await expect(asked(page)).to_have_count(1)
    await expect(button(asked(page), "Completar")).to_have_count(0)
    await expect(part(page, "Dependem dessas respostas")).to_contain_text("BRUNO COSTA")
    await looks("page-asks")

    changed = part(page, "Corrigidos").locator(".message")
    await expect(changed).to_have_count(1)
    await expect(changed).to_contain_text("Gasto")
    await expect(changed.locator("ins")).to_have_text("Transferência interna")
    await expect(changed).to_contain_text("No extrato de Nubank da Ana: Pix enviado - BRUNO COSTA")
    await expect(changed).to_contain_text("No extrato de Sol do Bruno: Pix recebido - ANA PRADO LIMA")
    await expect(part(page, "Incluídos").locator(".message")).to_have_count(3)  # one of both sides, one of one, and a saque
    hidden = page.locator("details.invested")
    await expect(hidden).to_contain_text("24 aplicações e resgates")
    await expect(part(page, "Aplicações e resgates")).to_be_hidden()

    await page.wait_for_timeout(700)  # as elsewhere: a tap right after a question came is of another one
    await button(asked(page), "É, exclua uma").click()
    await expect(asked(page)).to_have_count(0)
    await expect(changed).to_have_count(2)
    await looks("page")
    await hidden.locator("summary").click()
    await expect(part(page, "Aplicações e resgates").locator(".message")).to_have_count(24)
    await looks("page-invested")
    await hidden.locator("summary").click()

    line = part(page, "Incluídos").locator(".message").filter(has_text="1.200,00")
    await line.get_by_role("button", expanded=False).click()
    await expect(line.locator(".details")).to_contain_text("Nubank da Ana")
    await expect(line.locator(".details")).to_contain_text("Sol do Bruno")
    await looks("lancamento")
    await line.get_by_role("button", expanded=True).click()
    empty = part(page, "Incluídos").locator(".message").filter(has_text="80,00")
    await empty.get_by_role("button", expanded=False).click()
    await looks("lancamento-one-side")
