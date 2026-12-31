"""What is long, large and enlarged, all at once, on every screen: names as long as they can be, amounts of
seven figures, also below zero, and letters twice as large; and what can be read in both modes."""

# ruff: noqa: F811 - pytest's fixtures are imported, and then asked for by name

from __future__ import annotations

from datetime import date

import pytest
from playwright.async_api import Page, expect

from nheww.cartoes import Cartoes, Digits
from nheww.contas import Contas
from nheww.contas import Given as Holding
from nheww.conversa import StoredConversa
from nheww.fixos import Given
from nheww.metas import Metas
from tests.test_browser import (  # noqa: F401
    AXE,
    bruno,
    casa,
    chromium,
    dev,
    enter,
    new_page,
    playwright,
    recorded,
    said,
    top,
)
from tests.test_browser_cartoes import bought, button, cartao
from tests.test_browser_cotas import made
from tests.test_browser_fixos import fixo
from tests.test_browser_look import BROKEN, MARKS, WRONG
from tests.test_painel import entry
from tests.test_painel_page import heading

pytestmark = pytest.mark.browser

PERSON = "Maximiliano Constantinopolitano de Albuquerque"
SHOP = "Supermercadosunidosdaamazoniaocidental Comércio de Alimentos e Bebidas Ltda"
CATEGORY = "Manutenção e reformas do apartamento"
WORD = "Otorrinolaringologista"
META = "Viagem de férias da família para a praia"
CARD = "Lua Azul da casa toda e do trabalho"
LARGE = "1234567.89"

# Words that lie on other words. Only among what scrolls together: the header may cover what is under it.
COVERED = """() => {
    const box = e => { for (; e; e = e.parentElement) {
        const { overflowY, position } = getComputedStyle(e);
        if (/auto|scroll|hidden/.test(overflowY) || position === 'sticky') return e; // the others go under what sticks
    } return null; };
    const all = [], words = document.createTreeWalker(document.body, NodeFilter.SHOW_TEXT);
    while (words.nextNode()) {
        const node = words.currentNode, of = node.parentElement;
        if (!node.data.trim() || !of.checkVisibility({ opacityProperty: true }) || of.closest('.hidden, [inert], .months, option, textarea') || getComputedStyle(of).clipPath !== 'none') continue;
        const row = of.closest('.entries .message');
        if (row && !of.checkVisibility({ contentVisibilityAuto: true })) continue; // not drawn yet
        const range = document.createRange();
        range.selectNodeContents(node);
        for (const r of range.getClientRects()) if (r.width > 2 && r.height > 2) all.push({ r, of, box: box(of), text: node.data.trim().slice(0, 40) });
    }
    const found = [];
    all.forEach((a, i) => all.slice(i + 1).forEach(b => {
        if (a.of === b.of || a.box !== b.box) return;
        const wide = Math.min(a.r.right, b.r.right) - Math.max(a.r.left, b.r.left), high = Math.min(a.r.bottom, b.r.bottom) - Math.max(a.r.top, b.r.top);
        const line = Math.min(a.r.height, b.r.height);
        if (wide > 2 && high > line * 0.4) found.push(`"${a.text}" lies on "${b.text}"`);
    }));
    return found;
}"""

# Words of the app that are on two lines. A name of the casa may be longer than any line.
SPLIT = r"""() => {
    const found = [];
    for (const e of document.querySelectorAll('h1, h2, h3, button, a, label, .label, dt')) {
        if (!e.checkVisibility() || e.closest('.message, .hidden, [inert], .months')) continue;
        const words = document.createTreeWalker(e, NodeFilter.SHOW_TEXT);
        while (words.nextNode()) for (const one of words.currentNode.data.matchAll(/[\p{L}]+/gu)) {
            if (one[0].length > 18) continue;
            const range = document.createRange();
            range.setStart(words.currentNode, one.index);
            range.setEnd(words.currentNode, one.index + one[0].length);
            if (new Set([...range.getClientRects()].map(r => Math.round(r.top))).size > 1) found.push(`${one[0]} is split`);
        }
    }
    return found;
}"""


@pytest.fixture
async def long(casa, bruno):
    """The 18th of December in a casa where everything has a long name and a large amount."""
    casa.db.run("UPDATE users SET name = ?1 WHERE id = 2", PERSON)
    for name in (CATEGORY, WORD):
        casa.store.add_category(name)
    casa.pass_time(days=3)
    fixo(casa, Given("Condomínio e taxa extra do apartamento", SHOP, (CATEGORY,), 5, 123456789, True))
    casa.pass_time(days=1)
    await casa.tick()
    casa.pass_time(days=13)
    await said(casa, 1, "paguei a reforma toda, 1.234.567,89 no pix")
    several = await recorded(casa, amount=LARGE, counterparty=SHOP, category=CATEGORY, method="direct_debit")
    await casa.store.update_transaction(several, {"categories": [CATEGORY, WORD, "Restaurantes"]}, by=1)
    await said(casa, 2, f"https://example.net/{'a' * 90}")
    await recorded(casa, 2, amount="7654321.09", counterparty=WORD, category=WORD, kind="refund", method="credit_card")
    await StoredConversa(casa.store).ask("De que era isso?", [CATEGORY, WORD, "Outra resposta que também é bem comprida"], person=1,
        draft={"kind": "expense", "amount": LARGE, "counterparty": SHOP, "date": "2026-12-18", "currency": "BRL"},
        thread_id=await casa.store.create_thread(1), told_at=casa.now)  # fmt: skip
    await entry(casa, "9876543.21", "2026-12-02", shop=SHOP, category=CATEGORY, person=2)
    await entry(casa, "1000.50", "2026-12-02", kind="income", shop=SHOP, category=None, person=2)
    await entry(casa, LARGE, "2026-11-02", shop=SHOP, category=CATEGORY, person=2)
    await made(casa, 9_999_999, CATEGORY, "Casa", "Mercado")
    await made(casa, 1_000, WORD)
    Contas(casa.store).add(Holding(CARD, SHOP[:80], "investment", (1, 2), "1234-5", "123456789012-3", (SHOP[:100], WORD[:100])), 2)
    card = cartao(casa, CARD)
    of_all = [Digits("1234", "holder", 1), Digits("5678", "virtual", 2), Digits("4321", "additional")]
    Cartoes(casa.store).change(card, 1, 2, digits=of_all)
    await bought(casa, LARGE, "2026-12-05", card, shop=SHOP, category=CATEGORY)
    await bought(casa, "2345678.90", "2026-12-12", card, shop=SHOP, category=CATEGORY, person=2)
    await bought(casa, "9345678.90", "2026-12-15", card, shop=WORD, category=WORD, kind="refund")
    metas = Metas(casa.store)
    trip = metas.create(META, 999_999_999, date(2027, 7, 31), 2).id
    metas.put(trip, 123_456_789, date(2026, 12, 10), None, person=2, by=2)
    metas.put(trip, -23_456_789, date(2026, 12, 11), None, person=2, by=2)
    return casa


async def every_place(page: Page, looks) -> None:
    await enter(page)
    base = page.url.split("#")[0]
    conversa = page.locator(".conversa")
    await expect(conversa.locator(".entry").filter(has_text=WORD).first).to_be_visible()
    await looks("conversa")
    for one in await conversa.locator(".entry, .saving").get_by_role("button", expanded=False).all():
        await one.click()
        await looks("open")
        await page.keyboard.press("Enter")
    if await page.evaluate("innerWidth") < 941:
        await button(page, "Mais").click()
        await expect(page.get_by_role("dialog", name="Menu")).to_be_visible()
        await looks("menu")
        await page.keyboard.press("Escape")

    async def at(place: str, name: str, see) -> None:
        await page.goto(f"{base}#/painel/{place}")
        await expect(see).to_be_visible()
        await looks(name)

    async def form(opens: str, name: str) -> None:
        await button(page.locator(".painel, .rail, .header"), opens).first.click()
        await expect(page.get_by_role("dialog")).to_be_visible()
        await looks(name)
        await page.keyboard.press("Escape")

    painel = page.locator(".painel")
    await at("2026-12", "painel", painel.get_by_text(META))
    for opens, name in (("Nova cota", "cota"), (f"Editar o cartão {CARD}", "cartao"), (f"Editar a meta {META}", "meta"), (f"Guardar na meta {META}", "guardar")):
        await form(opens, name)
    await form("Adicionar lançamento", "adding")
    await at("2027-01", "coming", heading(page, "Janeiro de 2027"))
    await at("2026", "year", heading(page, "2026"))
    for of in ("spending", "income", "left"):
        await at(f"2026-12/{of}", f"list-{of}", painel.get_by_text(SHOP).first)
    await page.goto(f"{base}#/contas")
    await expect(painel.get_by_text("Finais 1234")).to_be_visible()
    await looks("contas")
    await form("Nova conta", "conta-new")
    await form(f"Editar a conta {CARD}", "conta")
    await form(f"Editar o cartão {CARD}", "cartao-digits")
    await at("tudo/lancamentos", "all", painel.get_by_text(SHOP).first)
    await at("2026-12/categorias", "categorias", painel.get_by_text(CATEGORY).first)
    await at("2026-12/fixos", "fixos", painel.get_by_text("Condomínio").first)
    await at("fatura/1-2027-01", "fatura", painel.get_by_text(SHOP).first)
    await at("meta/1", "history", painel.locator(".saving").first)
    await page.goto(f"{base}#/busca")
    await page.get_by_role("searchbox").fill("reforma")
    await expect(page.locator("mark, .results").first).to_be_visible()
    await looks("search")
    await page.goto(f"{base}#conta")
    await expect(page.get_by_role("list", name="Aparelhos conectados").get_by_role("listitem")).not_to_have_count(0)
    await looks("account")


@pytest.mark.parametrize("letters", [16, 32], ids=["", "twice"])
@pytest.mark.parametrize("width", [320, 390, 768, 941, 1024, 1280])
async def test_nothing_is_cut_or_covered_however_long_large_and_enlarged(long, new_page, width, letters):
    page = await new_page(viewport={"width": width, "height": 844})
    browser = await page.context.new_cdp_session(page)
    await browser.send("Page.setFontSizes", {"fontSizes": {"standard": letters, "fixed": letters}})
    await page.reload()
    wrong: list[str] = []

    async def looks(name: str) -> None:
        await page.evaluate("Promise.all(document.getAnimations().map(one => one.finished.catch(() => {})))")
        for rule in (BROKEN, WRONG, COVERED, SPLIT):
            wrong.extend(f"{name}: {one}" for one in await page.evaluate(rule))

    await every_place(page, looks)
    assert wrong == []


@pytest.mark.parametrize("scheme", ["light", "dark"])
async def test_all_of_it_can_be_read_in_every_mode(long, new_page, scheme):
    page = await new_page(viewport={"width": 390, "height": 844}, color_scheme=scheme)
    wrong: list[str] = []

    async def looks(name: str) -> None:
        await page.evaluate("Promise.all(document.getAnimations().map(one => one.finished.catch(() => {})))")
        await page.evaluate(AXE.read_text(encoding="utf-8"))
        found = await page.evaluate("axe.run()")
        wrong.extend(f"{name}: {v['id']} {[n['html'][:200] for n in v['nodes']][:4]}" for v in found["violations"])
        wrong.extend(f"{name}: {one}" for one in await page.evaluate(MARKS))

    await every_place(page, looks)
    assert wrong == []
