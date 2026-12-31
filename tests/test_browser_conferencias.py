"""A conferência in a real browser (#76): its item in the conversa, that counts by itself and asks (#78), and its page. What nheww
links, what it leaves and what an answer does is in test_conferencias.py, test_correcting.py and test_asking.py."""

# ruff: noqa: F811 - pytest's fixtures are imported, and then asked for by name

from __future__ import annotations

import re
from datetime import date

import pytest
from playwright.async_api import Locator, Page, expect

from nheww import conferencias, reconciling
from nheww.reconciling import Reconciling
from tests.extratos import ofx
from tests.helpers import FakeLLM, answers, is_doubt, is_entry, is_new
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
        category_ids=[casa.store.find_category(category)["id"]] if category else [],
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


def asked(page: Page, name: str = "Por responder") -> Locator:
    """The questions on its page."""
    return page.get_by_role("list", name=name, exact=True).locator("> li")


def part(page: Page, name: str) -> Locator:
    return page.get_by_role("list", name=name, exact=True)


async def test_from_the_file_to_what_is_right_and_what_is_left(november, new_page):
    page = await new_page(**PHONE)
    await enter(page)
    await give(november, page, *NOVEMBER)
    await expect(item(page)).to_contain_text("Conta da Ana, 1º a 30 de novembro, 8 movimentações")
    await button(item(page), "Pode conferir").click()
    await expect(item(page)).to_contain_text("4 já estavam certos, 1 incluído, 3 por responder, R$ 1.392,56.")
    await expect(button(item(page), "Pode conferir")).to_have_count(0)

    await item(page).get_by_role("link", name=re.compile("^Ver ")).click()
    await expect(page.get_by_role("heading", name=NAME)).to_be_visible()
    await expect(asked(page)).to_have_count(3)
    await expect(part(page, "Por responder")).to_contain_text("RONALDA - •••.456.789-••")
    line = part(page, "Já estavam certos").locator(".message").filter(has_text="Farmácia Boa Hora")
    await expect(line).to_contain_text("No extrato: Compra no débito - FARMACIA BOA HORA. O lançamento é de 7 de novembro")
    await line.get_by_role("button", expanded=False).click()
    await expect(line.get_by_role("list", name="Histórico")).to_contain_text("Conferido com o extrato")

    # What is told now is found without anybody asking for it.
    await tell(november, date(2026, 11, 12), "8", "Café Aurora", "Restaurantes")
    await expect(asked(page)).to_have_count(2)
    await expect(part(page, "Já estavam certos").locator(".message")).to_have_count(5)

    await button(page, "Encerrar").click()
    await expect(page.get_by_role("alertdialog")).to_contain_text("não dá para reabrir")
    await button(page, "Encerrar").click()
    await expect(page.get_by_role("status").filter(has_text="Encerrada")).to_have_text("Encerrada por Ana. 5 já estavam certos, 1 incluído, 2 ficaram por responder, R$ 1.384,56.")
    await expect(button(page, "Encerrar")).to_have_count(0)
    await page.get_by_role("link", name="Conversa").first.click()
    await expect(item(page)).to_contain_text("Encerrada por Ana.")


PLACES = ["Mercearia do Vale", "Padaria Pão Quente", "Livraria Sol", "Papelaria Aurora", "Auto Posto Horizonte da Serra", "Loja Lua"]


async def many(casa) -> list[tuple]:
    """A month with much of everything. The model is told what each one is."""
    told, rows = {}, []
    for n in range(15):
        party = f"{PLACES[n % 6]} {'ABC'[n // 6]}"
        cents = 4500 + 7310 * n
        off = n % 3 == 0
        await tell(casa, date(2026, 11, 3 + n), f"{cents / 100:.2f}", party, "Mercado")
        told[f"COMPRA {n} {party.upper()}"] = casa.store.db.value("SELECT max(id) FROM transactions")
        rows.append((f"{3 + n + (5 if off else 0):02}", f"-{(cents + 90 + n) / 100:.2f}", f"Compra no débito - COMPRA {n} {party.upper()}"))
    rows += [(f"{4 + n:02}", f"-{20 + 13.37 * n:.2f}", f"Compra no débito - NOVA {n} {PLACES[n % 6].upper()}") for n in range(12)]
    rows += [(f"{6 + n:02}", f"-{150 + 61 * n:.2f}", f"Pix enviado - QUEM {n} RONALDA SOUZA") for n in range(7)]
    rows += [("28", f"-{amount}", text) for amount, text in (("1890.00", "Pagamento de fatura"), ("200.00", "SAQUE 24H"), ("500.00", "Aplicação RDB"))]
    rows += [("29", "2.10", "RENDIMENTOS"), ("29", "35.00", "Pix recebido - BRUNO"), ("30", "-77.00", "Pix enviado - GONE")]

    def answer(there):
        said = []
        for name, m in there.items():
            kind, n = name.split()[0], int(name.split()[1]) if name.split()[1:] and name.split()[1].isdigit() else 0
            if kind == "COMPRA":
                said.append(is_entry(m, told[name]))
            elif kind == "NOVA":
                said.append(is_new(m, PLACES[n % 6] + " do Centro", "Casa"))
            else:
                said.append(is_doubt(m, "what_for" if n % 2 else "unclear", counterparty="Ronalda Souza" if kind == "QUEM" else None))
        return said

    casa.llm.settles = [answer] * 9
    return [*NOVEMBER[:4], *rows]


STATES = {
    "waiting": {}, "comparing": {}, "all-right": {"rows": NOVEMBER[:4]}, "much-left": {},
    "wrong-sum": {"rows": [("01", "800.00", "SALDO ANTERIOR"), *NOVEMBER], "closing": 4207.78},
    "right-sum": {"rows": [("01", "800.00", "SALDO ANTERIOR"), *NOVEMBER], "closing": 4220.18},
    "many": {}, "one-question": {"rows": [("12", "-150.00", "Pix enviado - RONALDA SOUZA")]}, "thirty-questions": {},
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
    if state == "many":
        given["rows"] = await many(november)
    if state == "thirty-questions":
        given["rows"] = thirty(november)
    await give(november, page, *given.pop("rows", NOVEMBER), **given)
    if state == "not-registered":
        await expect(page.locator(".message", has_text="ainda não está cadastrada")).to_be_visible()
        return await looks("item")
    await expect(item(page)).to_be_visible()
    if state == "comparing":  # and it stays so after the first two

        async def the_first(self) -> None:
            if not conferencias.one(self._db, 1).right:
                self._compare_some(waits_for_model=True)

        monkeypatch.setattr(Reconciling, "compare", lambda self, *_, **__: the_first(self))
        monkeypatch.setattr(reconciling, "AT_ONCE", 2)
    if state not in ("waiting", "wrong-sum", "right-sum"):
        await button(item(page), "Pode conferir").click()
        await expect(item(page)).to_contain_text({"comparing": "Conferindo…", "all-right": "Tudo certo", "much-left": "3 por responder", "many": "15 corrigidos, 15 incluídos, 10 por responder", "one-question": "1 por responder, R$ 150,00", "thirty-questions": "Pergunta 1 de 30"}[state])
    await looks("item")
    await item(page).get_by_role("link", name=re.compile("^Ver")).click()
    await expect(page.locator(".entries > li").first).to_be_visible()
    await looks("page")
    if state == "many":
        for name in ("Corrigidos", "Incluídos", "Já estavam certos"):
            await page.get_by_role("heading", name=name).scroll_into_view_if_needed()
            await page.get_by_role("heading", name=name).evaluate("one => one.scrollIntoView()")
            await page.wait_for_timeout(200 if SHOTS else 0)  # what comes into view is drawn then
            await looks(name.split()[0].lower())
    if state in ("one-question", "thirty-questions"):
        line = asked(page).first
        await button(line, "Outra resposta").click()
        if state == "thirty-questions":
            await line.get_by_text("Responder só uma delas").click()
            await button(line, "Outra categoria").click()
        await looks("open")
    await accessible(page, NAME, screen, scheme)


def thirty(casa) -> list[tuple]:
    """Three Pix to one person, and 29 to others."""
    names = [f"{first} {last}" for first in ("BIA", "CAIO", "DORA", "EDU", "FLAVIA", "GIL") for last in ("LUZ", "ROCHA", "PRADO", "NEVES", "SERRA")]
    casa.llm.settles = [lambda there: [is_doubt(m, "what_for", counterparty=name.title()) for name, m in there.items()]] * 9
    rows = [(day, amount, "Pix enviado - BIA LUZ") for day, amount in (("02", "-80.00"), ("09", "-80.00"), ("16", "-95.50"))]
    return [*rows, *((f"{3 + n % 27:02}", f"-{35 + 17.9 * n:.2f}", f"Pix enviado - {name}") for n, name in enumerate(names[1:]))]


WEEKLY = [(day, "-80.00", "Pix enviado - RONALDA SOUZA") for day in ("05", "12", "19")]


async def begin_asking(casa, page: Page) -> None:
    casa.llm.settles = [lambda there: [is_doubt(m, "what_for", counterparty=name.title()) for name, m in there.items()]] * 9
    await give(casa, page, *WEEKLY, ("20", "-35.00", "Pix enviado - BIA LUZ"))
    await button(item(page), "Pode conferir").click()
    await expect(item(page)).to_contain_text("Pergunta 1 de 2")


async def test_one_question_after_the_other_in_the_conversa(november, new_page):
    page = await new_page(**PHONE)
    await enter(page)
    await begin_asking(november, page)
    one = item(page)
    await expect(one).to_contain_text("3 Pix de R$ 80,00 para Ronalda Souza, em 05/11, 12/11 e 19/11. Foram de quê?")
    await expect(button(one, "Casa")).to_be_visible()
    await page.wait_for_timeout(700)
    # A double tap answers this one, and not the one that takes its place.
    await button(one, "Casa").dblclick()
    await expect(one).to_contain_text("Pix de R$ 35,00 para Bia Luz, em 20/11. Foi de quê?")
    await expect(one).to_contain_text("Pergunta 2 de 2")
    await expect(one.get_by_role("status")).to_have_text("3 movimentações registradas.")
    await expect(one.locator(".asked")).to_be_focused()
    await page.wait_for_timeout(700)
    await expect(one).to_contain_text("Pergunta 2 de 2")
    await button(one, "Outra categoria").click()
    await button(one, "Educação").click()
    await expect(one).to_contain_text("4 incluídos.")
    await expect(one.locator(".question")).to_have_count(0)
    # What was told in november and is not there comes after the questions, and then it is over.
    await expect(one).to_contain_text("4 lançamentos de vocês não estão no extrato.")
    await one.get_by_role("link", name="Ver quais são").click()
    await button(page, "Manter todos").click()
    await expect(page.get_by_role("status").filter(has_text="Tudo conferido")).to_have_text("Tudo conferido: 4 incluídos.")
    await button(page, "Desfazer conferência").click()
    await button(page.get_by_role("alertdialog"), "Desfazer").click()
    await expect(page.locator(".painel .conferencia")).to_contain_text("Desfeita por Ana")
    await page.goto(page.url.split("#")[0] + "#")
    await expect(one).to_contain_text("Desfeita por Ana")
    await expect(one).not_to_contain_text("Registrado")


async def test_answers_in_words_in_the_conversa_and_on_the_page(november, new_page):
    page = await new_page(**COMPUTER)
    await enter(page)
    await begin_asking(november, page)
    await button(item(page), "Outra resposta").click()
    await expect(page.get_by_role("group", name="Respondendo a")).to_contain_text(NAME)
    november.llm.answers = [answers(result="new", kind="expense", category="Casa", description="Faxina"), lambda there: {"words": "unclear"},
                            answers(result="new", kind="expense", category="Outros", description="Presente")]  # fmt: skip
    await page.keyboard.type("foi a faxina, ela vem toda semana")
    await page.keyboard.press("Enter")
    await expect(page.locator(".nheww .text", has_text="Anotei as 3 movimentações. Falta 1 pergunta.")).to_be_visible()
    await item(page).get_by_role("link", name="Ver todas as perguntas").click()
    line = asked(page).first
    await button(line, "Outra resposta").click()
    await expect(line.get_by_label("Sua resposta")).to_be_focused()
    await page.keyboard.type("sei lá")
    await page.keyboard.press("Enter")
    await expect(line.get_by_role("alert")).to_contain_text("Não deu para entender o que foi.")
    await line.get_by_label("Sua resposta").fill("o presente da Bia")
    await button(line, "Enviar").click()
    await expect(page.get_by_text("Registrado: Bia Luz, R$ 35,00.")).to_be_visible()
    await expect(part(page, "Incluídos").locator(".message")).to_have_count(4)
    await expect(asked(page)).to_have_count(0)


async def test_one_of_several_is_answered_alone_and_the_form_is_for_the_rest(november, new_page):
    page = await new_page(**PHONE)
    await enter(page)
    await begin_asking(november, page)
    await item(page).get_by_role("link", name="Ver todas as perguntas").click()
    line = asked(page).first
    await line.get_by_text("Responder só uma delas").click()
    await line.get_by_text("R$ 80,00, 12 de novembro").click()
    await page.wait_for_timeout(700)
    await button(line, "Educação" if await button(line, "Educação").count() else "Casa").click()
    await expect(line).to_contain_text("2 Pix de R$ 80,00 para Ronalda Souza, em 05/11 e 19/11.")
    await expect(part(page, "Incluídos").locator(".message")).to_have_count(1)
    await button(line, "Completar").click()
    form = page.get_by_role("dialog", name="Completar lançamento")
    await expect(form.get_by_label("Vale também para a outra movimentação desta pergunta")).to_be_checked()
    await form.get_by_text("Mercado", exact=True).click()
    await form.get_by_label("Descrição").fill("Feira")
    await right(page)
    if SHOTS:
        await page.screenshot(path=f"{SHOTS}/completing-two-phone-light.png", animations="disabled")
    await button(form, "Salvar").click()
    await expect(part(page, "Incluídos").locator(".message")).to_have_count(3)
    await expect(asked(page)).to_have_count(1)


async def test_an_answer_that_somebody_gave_first_is_told_where_it_was_tapped(november, new_page, bruno):
    page = await new_page(**PHONE)
    await enter(page)
    await begin_asking(november, page)
    await page.route("**/api/conferencias/doubts/*/tap", lambda route: route.fulfill(status=409, json={"error": "Bruno já respondeu esta pergunta."}))
    await page.wait_for_timeout(700)
    await button(item(page), "Casa").click()
    await expect(item(page).get_by_role("alert")).to_have_text("Bruno já respondeu esta pergunta.")
    await right(page)


async def test_a_doubt_is_completed_or_left_out_on_its_page(november, new_page):
    page = await new_page(**PHONE)
    await enter(page)
    await give(november, page, ("12", "-150.00", "Pix enviado - RONALDA"), ("13", "-61.00", "LIVRARIA SOL"))
    november.llm.settles = [lambda there: [is_doubt(there["RONALDA"], "what_for", counterparty="Ronalda"), is_doubt(there["LIVRARIA SOL"])]]
    await button(item(page), "Pode conferir").click()
    await item(page).get_by_role("link", name=re.compile("^Ver ")).click()
    line = asked(page).filter(has_text="RONALDA")
    await expect(line).to_contain_text("Pix de R$ 150,00 para Ronalda, em 12/11. Foi de quê?")
    await line.get_by_role("button", name="Completar").click()
    form = page.get_by_role("dialog", name="Completar lançamento")
    await expect(form).to_contain_text("R$ 150,00 saiu em 12 de novembro")
    await expect(form.get_by_label("Valor em reais")).to_have_count(0)
    await expect(form.get_by_label("Quem recebeu")).to_have_value("Ronalda")
    await expect(form.get_by_text("Receita", exact=True)).to_have_count(0)
    await expect(form.get_by_text("Crédito", exact=True)).to_have_count(0)
    await right(page)
    if SHOTS:
        await page.screenshot(path=f"{SHOTS}/completing-phone-light.png", animations="disabled")
    await form.get_by_text("Mercado", exact=True).click()
    await form.get_by_label("Descrição").fill("Faxina")
    await button(form, "Salvar").click()
    await expect(form).to_have_count(0)
    await expect(part(page, "Incluídos").locator(".message")).to_contain_text("Ronalda")
    await page.wait_for_timeout(700)
    await button(asked(page).first, "Não registrar").click()
    await expect(part(page, "Ficaram de fora").locator(".message")).to_contain_text("LIVRARIA SOL")
    await button(page, "Manter todos").click()
    await expect(page.get_by_role("status").filter(has_text="Tudo conferido")).to_have_text("Tudo conferido: 1 incluído, 1 ficou de fora.")


async def test_of_a_corrected_one_what_it_was_and_what_it_is(november, new_page):
    page = await new_page(**PHONE)
    await enter(page)
    number = 1  # the lunch of 45,00, on the 1st
    await give(november, page, ("09", "-45.90", "Compra no débito - SABOR MINEIRO"), ("03", "-60.00", "Compra - ESTRELA DO NORTE"))
    await november.store.update_transaction(number, {}, day=date(2026, 11, 10))
    november.llm.settles = [lambda there: [is_entry(there["SABOR MINEIRO"], number), is_doubt(there["ESTRELA DO NORTE"])]]
    await button(item(page), "Pode conferir").click()
    await item(page).get_by_role("link", name=re.compile("^Ver ")).click()
    line = part(page, "Corrigidos").locator(".message")
    await expect(line.locator("del")).to_have_text(["R$ 45,00", "10 de novembro"])
    await expect(line.locator("ins")).to_have_text(["R$ 45,90", "9 de novembro"])
