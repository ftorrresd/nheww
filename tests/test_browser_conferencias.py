"""A conferência in a real browser (#76): its item in the conversa, that counts by itself, and its page. What nheww
links, and what it leaves, is in test_conferencias.py."""

# ruff: noqa: F811 - pytest's fixtures are imported, and then asked for by name

from __future__ import annotations

import re
from datetime import date

import pytest
from playwright.async_api import Locator, Page, expect

from nheww import conferencias
from nheww.conferencias import Conferencias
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
from tests.test_browser_contas import conta
from tests.test_browser_look import right

pytestmark = pytest.mark.browser

NAME = "Conferência de extratos"
LUA = {"bank": "999", "org": "Banco Lua S.A.", "agency": "0417", "number": "83261-5"}
MONTH = [  # as the bank writes them; the first ones were told
    ("03", "-45.00", "Compra no débito - SABOR MINEIRO", "Sabor Mineiro", "Restaurantes", 1),
    ("05", "-312.48", "COMPRA CARTAO DEBITO 05/11 SUPERMERCADO ESTRELA DO NORTE LTDA", "Estrela do Norte", "Mercado", 5),
    ("09", "-32.90", "Compra no débito - FARMACIA BOA HORA", "Farmácia Boa Hora", "Saúde", 7),
    ("10", "5200.00", "Transferência recebida - HORIZONTE AZUL SERVICOS", "Horizonte Azul", None, 10),
    ("12", "-150.00", "Pix enviado - RONALDA - 123.456.789-09 - BANCO SOL (0999) Agência: 1 Conta: 55102-3"),
    ("12", "-8.00", "Café Aurora"),
    ("20", "-1234.56", "PAGAMENTO DE BOLETO CONSTRUTORA HORIZONTE"),
    ("30", "3.12", "Rendimento"),
]
NOVEMBER = [row[:3] for row in MONTH]


@pytest.fixture
async def november(december):
    december.llm = FakeLLM()
    await december.restart()
    conta(december)
    for _, amount, _, party, category, day in MONTH[:4]:
        await tell(december, date(2026, 11, day), amount, party, category)
    return december


async def tell(casa, day: date, amount: str, party: str, category: str | None) -> None:
    await casa.store.insert_transaction(
        kind="expense" if category else "income", amount=amount.strip("-"), currency="BRL", occurred_on=day, hour=None,
        description=party, counterparty=party, method="debit_card" if category else "pix", user_id=1, created_by=1,
        category_id=casa.store.find_category(category)["id"] if category else None,
    )  # fmt: skip


async def give(casa, page: Page, *movimentos: tuple, **more) -> None:
    """Choose the file, and send it."""
    file = {"name": "extrato.ofx", "mimeType": "application/x-ofx", "buffer": ofx(*movimentos, **LUA | more).encode()}
    await page.locator('input[type="file"]').last.set_input_files(file)
    await button(page, "Enviar").click()
    await expect(page.locator(".mine .ticks").last).to_have_attribute("aria-label", re.compile("Enviada|Recebida|Lida"))
    await casa.engine.idle()


def item(page: Page) -> Locator:
    return page.locator(".message .conferencia").last


def part(page: Page, name: str) -> Locator:
    return page.get_by_role("list", name=name, exact=True)


async def test_from_the_file_to_what_is_right_and_what_is_left(november, new_page):
    page = await new_page(**PHONE)
    await enter(page)
    await give(november, page, *NOVEMBER)
    await expect(item(page)).to_contain_text("Conta da Ana, 1º a 30 de novembro, 8 movimentações")
    await button(item(page), "Pode conferir").click()
    await expect(item(page)).to_contain_text("4 já estavam certos, falta resolver 4.")
    await expect(button(item(page), "Pode conferir")).to_have_count(0)

    await item(page).get_by_role("link", name="Ver a conferência").click()
    await expect(page.get_by_role("heading", name=NAME)).to_be_visible()
    await expect(part(page, "Falta resolver").locator(".message")).to_have_count(4)
    await expect(part(page, "Falta resolver")).to_contain_text("RONALDA - •••.456.789-••")
    line = part(page, "Já estavam certos").locator(".message").filter(has_text="Farmácia Boa Hora")
    await expect(line).to_contain_text("No extrato: Compra no débito - FARMACIA BOA HORA. O lançamento é de 7 de novembro")
    await line.get_by_role("button", expanded=False).click()
    await expect(line.get_by_role("list", name="Histórico")).to_contain_text("Conferido com o extrato")

    # What is told now is found without anybody asking for it.
    await tell(november, date(2026, 11, 12), "8", "Café Aurora", "Restaurantes")
    await expect(part(page, "Falta resolver").locator(".message")).to_have_count(3)
    await expect(part(page, "Já estavam certos").locator(".message")).to_have_count(5)

    await button(page, "Encerrar").click()
    await expect(page.get_by_role("alertdialog")).to_contain_text("não dá para reabrir")
    await button(page, "Encerrar").click()
    await expect(page.get_by_role("status").filter(has_text="Encerrada")).to_have_text("Encerrada por Ana. 5 já estavam certos, 3 ficaram sem resolver.")
    await expect(button(page, "Encerrar")).to_have_count(0)
    await page.get_by_role("link", name="Conversa").first.click()
    await expect(item(page)).to_contain_text("Encerrada por Ana.")


STATES = {
    "waiting": {}, "comparing": {}, "all-right": {"rows": NOVEMBER[:4]}, "much-left": {},
    "wrong-sum": {"rows": [("01", "800.00", "SALDO ANTERIOR"), *NOVEMBER], "closing": 4207.78},
    "right-sum": {"rows": [("01", "800.00", "SALDO ANTERIOR"), *NOVEMBER], "closing": 4220.18},
    "not-registered": {"number": "4455-1"},
}  # fmt: skip


@pytest.mark.parametrize("scheme", ["light", "dark"])
@pytest.mark.parametrize("screen", [PHONE, COMPUTER], ids=["phone", "computer"])
@pytest.mark.parametrize("state", STATES)
async def test_every_state_reads_well_on_every_screen(november, new_page, monkeypatch, state, screen, scheme):
    page = await new_page(**screen, color_scheme=scheme)

    async def looks(name: str) -> None:
        await right(page)
        if SHOTS:
            size = "phone" if screen is PHONE else "computer"
            await page.screenshot(path=f"{SHOTS}/{state}-{name}-{size}-{scheme}.png", animations="disabled")

    await enter(page)
    given = dict(STATES[state])
    await give(november, page, *given.pop("rows", NOVEMBER), **given)
    if state == "not-registered":
        await expect(page.locator(".message", has_text="ainda não está cadastrada")).to_be_visible()
        return await looks("item")
    await expect(item(page)).to_be_visible()
    if state == "comparing":  # and it stays so after the first two

        async def the_first(self) -> None:
            if not conferencias.one(self._db, 1).right:
                self._compare_some()

        monkeypatch.setattr(Conferencias, "compare", the_first)
        monkeypatch.setattr(conferencias, "AT_ONCE", 2)
    if state not in ("waiting", "wrong-sum", "right-sum"):
        await button(item(page), "Pode conferir").click()
        await expect(item(page)).to_contain_text({"comparing": "Conferindo…", "all-right": "Tudo certo", "much-left": "falta resolver 4"}[state])
    await looks("item")
    await item(page).get_by_role("link", name=re.compile("^Ver")).click()
    await expect(page.locator(".entries .message").first).to_be_visible()
    await looks("page")
    await accessible(page, NAME, screen, scheme)
