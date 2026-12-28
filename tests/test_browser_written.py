"""When a message was written, as the app tells it: written without a connection, on a phone whose clock is
wrong, and sent later (#44). In a real browser, like test_browser.py; test_written.py has the rules."""

# ruff: noqa: F811 - pytest's fixtures are imported, and then asked for by name

from __future__ import annotations

from datetime import datetime, timedelta

import pytest
from playwright.async_api import Page, expect

from tests.helpers import FakeLLM, say, use
from tests.test_browser import (  # noqa: F401
    PHONE,
    bruno,
    bubble,
    bubbles,
    casa,
    chromium,
    dev,
    enter,
    field,
    new_page,
    playwright,
    stored,
)
from tests.test_browser_audio import microphone, send, speak, with_microphone

pytestmark = pytest.mark.browser

LUNCH = {"kind": "expense", "amount": 45, "description": "Almoço", "category": "Restaurantes", "counterparty": "Sabor Mineiro", "method": "pix"}
RECORDED = use(("record_transaction", LUNCH))


@pytest.fixture
async def llm(casa) -> FakeLLM:
    casa.llm = FakeLLM()
    await casa.restart()
    return casa.llm


async def happened(casa) -> datetime:
    """When the only lançamento there is happened, in UTC."""
    [entry] = await casa.store.find_transactions()
    return datetime.fromisoformat(f"{entry['date']}T{entry['time']}:00-03:00")


async def later(casa, page: Page, hours: int) -> None:
    """The phone's clock and the casa's go on by so much."""
    casa.pass_time(hours=hours)
    await page.clock.fast_forward(timedelta(hours=hours) // timedelta(milliseconds=1))


def about(moment: datetime) -> tuple[datetime, datetime]:
    """The browser's clock goes on while the test runs, and the casa's stands still."""
    minute = moment.replace(second=0, microsecond=0)
    return minute - timedelta(minutes=1), minute


@pytest.mark.parametrize("wrong", [timedelta(0), timedelta(days=-365), timedelta(days=365)], ids=["right", "a year behind", "a year ahead"])
async def test_a_message_written_without_a_connection_counts_from_then(casa, llm, new_page, wrong):
    page = await new_page(**PHONE)
    await page.clock.install(time=casa.now + wrong)
    await enter(page)
    await later(casa, page, 1)
    await page.context.set_offline(True)
    written = casa.now
    await field(page).fill("paguei 45 no almoço")
    await page.get_by_role("button", name="Enviar").click()
    await expect(bubbles(page)).to_have_count(1)
    await stored(page)
    await later(casa, page, 12)
    llm.queue(RECORDED, say("-"))
    await page.context.set_offline(False)
    await expect(page.locator(".entry")).to_have_count(1, timeout=10_000)
    assert await happened(casa) in about(written)
    # It arrived after midnight, and has the hour of its arrival: so its line says of which day it is (#45).
    # "Ontem" is told from the phone's own today, so with a clock a year off it is a date.
    day = "1 de dezembro de 2026" if wrong else "ontem"
    await expect(page.locator(".entry .meta")).to_have_text(f"{day}, Restaurantes, Pix")


async def test_an_option_tapped_without_a_connection_counts_from_then(casa, llm, bruno, new_page):
    page = await new_page(**PHONE)
    await page.clock.install(time=casa.now)
    await enter(page)
    await later(casa, page, 1)
    llm.queue(use(("ask_question", {"question": "Registro o almoço?", "options": ["Sim", "Não"]})))
    await field(page).fill("nheww, almoço 45")
    await page.get_by_role("button", name="Enviar").click()
    asked = bubble(page, "Registro o almoço?")
    await expect(asked).to_be_visible()
    await casa.engine.idle()
    await page.context.set_offline(True)
    casa.pass_time(minutes=5)
    await page.clock.fast_forward("05:00")
    tapped = casa.now
    await asked.get_by_role("button", name="Sim").click()
    await expect(asked).to_contain_text("Você respondeu: Sim")
    await stored(page)
    casa.pass_time(minutes=4)
    await page.clock.fast_forward("04:00")
    llm.queue(RECORDED, say("-"))
    await page.context.set_offline(False)
    await expect(page.locator(".entry")).to_have_count(1, timeout=10_000)
    assert await happened(casa) in about(tapped)


async def test_an_audio_that_waited_to_be_sent_counts_from_when_it_was_recorded(casa, llm, new_page):
    page = await with_microphone(new_page, **PHONE)
    await page.clock.install(time=casa.now)
    await later(casa, page, 1)
    recorded = casa.now
    await microphone(page).tap()
    await speak(page, 4)
    await page.evaluate("mic.track.dispatchEvent(new Event('mute'))")
    await expect(page.get_by_role("alert")).to_contain_text("A gravação parou")
    await stored(page)
    await later(casa, page, 10)
    llm.queue(RECORDED, say("-"))
    await send(page).tap()
    await expect(page.locator(".entry")).to_have_count(1, timeout=10_000)
    assert await happened(casa) in about(recorded)
