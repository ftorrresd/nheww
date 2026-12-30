"""How long files are kept, in the app: until which day one can be opened, what is said where it was, and the
rules in "Sua conta". In a real browser, like test_browser.py."""

# ruff: noqa: F811 - pytest's fixtures are imported, and then asked for by name

from __future__ import annotations

import os
import re
from pathlib import Path

import pytest
from playwright.async_api import Page, expect

from tests.helpers import FakeLLM, say, use
from tests.pdfs import pdf
from tests.pictures import receipt
from tests.test_browser import (  # noqa: F401
    COMPUTER,
    PHONE,
    accessible,
    bruno,
    casa,
    chromium,
    dev,
    enter,
    go,
    new_page,
    playwright,
)
from tests.test_browser_files import LUNCH
from tests.test_browser_search import look_for
from tests.test_files import send as send_from

pytestmark = pytest.mark.browser
SHOTS = os.environ.get("NHEWW_SHOTS")  # a folder, to look at the pages


async def shot(page: Page, name: str) -> None:
    if SHOTS:
        await page.screenshot(path=Path(SHOTS) / f"{name}.png")


async def months_pass(casa) -> None:
    """Every file was sent 6 months and a day ago. (With the clock moved, the browser would be logged out.)"""
    casa.db.run("UPDATE attachments SET sent_at = '2026-05-31 15:00:00.000000'")
    await casa.tick()


@pytest.fixture
async def sent(casa, bruno):
    """Bruno's: a photo that became a lançamento, and a PDF."""
    casa.llm = FakeLLM()
    await casa.restart()
    bruno = await casa.logged_in("Bruno")
    casa.llm.reading = "PAID TO: Sabor Mineiro\nOTHER DETAILS: mesa quatorze"
    casa.llm.queue(use(("record_transaction", LUNCH)), say("-"), say("ok"))
    await send_from(bruno, receipt(height=700), text="almoço de hoje")
    await casa.engine.idle()
    await send_from(bruno, pdf([["CONDOMINIO AURORA", "TOTAL 9,00"]]), key="2", name="Boleto do condomínio.pdf")
    await casa.engine.idle()



async def test_a_phone_that_was_offline_learns_that_the_files_were_erased(casa, sent, new_page):
    page = await new_page()
    await enter(page)
    await expect(page.get_by_role("link", name=re.compile("Boleto"))).to_contain_text("Guardado até 01/06/2027")
    await page.get_by_role("button", name="Foto de Bruno, abrir").click()
    large = page.get_by_role("dialog")
    await expect(large).to_contain_text("Guardada até 1º de junho de 2027. Para ficar com ela por mais tempo, salve uma cópia.")
    await page.keyboard.press("Escape")
    await page.context.set_offline(True)
    await expect(page.get_by_text("Sem conexão")).to_be_visible()
    await months_pass(casa)
    await page.context.set_offline(False)
    photo, paper = page.get_by_text("Esta foto ficou guardada por 6 meses e foi apagada"), page.get_by_text("Este documento ficou guardado por 6 meses e foi apagado")
    await expect(photo).to_have_count(1)
    await expect(paper).to_have_count(1)
    await expect(page.get_by_text("almoço de hoje")).to_be_visible()
    await expect(page.get_by_role("link", name=re.compile("Boleto"))).to_have_count(0)
    await page.get_by_role("button", name="Registrado Sabor Mineiro").click()
    await expect(photo).to_have_count(2)  # in its lançamento too


@pytest.mark.parametrize("scheme", ["light", "dark"])
@pytest.mark.parametrize("screen", [PHONE, COMPUTER], ids=["phone", "computer"])
async def test_what_is_kept_is_said_and_accessible(casa, sent, new_page, screen, scheme):
    page = await new_page(**screen, color_scheme=scheme)
    await enter(page)
    of = f"{'phone' if screen is PHONE else 'computer'}-{scheme}"
    await expect(page.get_by_text("Guardado até")).to_be_visible()
    await shot(page, f"there-{of}")
    await page.get_by_role("button", name="Foto de Bruno, abrir").click()
    await expect(page.get_by_text("salve uma cópia")).to_be_visible()
    await shot(page, f"large-{of}")
    await page.keyboard.press("Escape")

    await months_pass(casa)
    await expect(page.get_by_text("foi apagado")).to_be_visible()
    await page.get_by_role("button", name="Registrado Sabor Mineiro").click()
    await expect(page.get_by_text("foi apagada")).to_have_count(2)
    await accessible(page, "Conversa", screen, scheme)
    await page.get_by_text("foi apagada").last.scroll_into_view_if_needed()
    await shot(page, f"gone-{of}")

    results = page.get_by_role("list", name="Resultados").get_by_role("button")
    await look_for(page, "aurora", "1 resultado")
    await expect(results).to_have_count(1)
    await expect(results).to_contain_text("Apagado depois de 6 meses")
    await look_for(page, "restaurantes quatorze", "1 resultado")
    await expect(results).to_contain_text("Comprovante apagado depois de 6 meses")
    await accessible(page, "Buscar na conversa", screen, scheme)
    await shot(page, f"found-{of}")
    await page.keyboard.press("Escape")
    await page.keyboard.press("Escape")

    await go(page, "Sua conta")
    rules = page.get_by_role("list", name="O que fica guardado")
    await expect(rules.get_by_role("listitem")).to_have_count(6)
    await expect(rules).to_contain_text("Continuam guardados mesmo depois de removidos")
    await expect(rules).to_contain_text("Ficam por 6 meses a partir do dia do envio")
    await accessible(page, "Sua conta", screen, scheme)
    await page.get_by_role("heading", name="O que fica guardado").evaluate("e => e.scrollIntoView()")
    await shot(page, f"account-{of}")
