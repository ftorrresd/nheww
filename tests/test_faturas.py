"""The bank's fatura (#82): what of it was told, what is added, whose it is, its total and its days, the payment that a conta and the cartão both
have, and undoing it. Over HTTP, as two phones would, with a scripted model and a clock that the test moves. The words of banks: test_cardwords.py. What a
fatura is without the bank's: test_cartoes.py."""

from __future__ import annotations

import pytest

from nheww import printed
from tests.extratos import ofx
from tests.helpers import is_new
from tests.over_http import ana, bruno, casa  # noqa: F401 - fixtures
from tests.test_adding import added
from tests.test_cartoes import bought, fatura, made, on, pay
from tests.test_conferencias import begin, item, items, page
from tests.test_correcting import came, count, entry, figures, says
from tests.test_files import send
from tests.test_fixos import go_to
from tests.test_several import send_all
from tests.test_undoing import ledger, undo

# ruff: noqa: F811 - pytest's fixtures are imported, and then asked for by name

LUNCH = ("12", "-45.00", "SABOR MINEIRO BELO HORIZ")
SHOES = ("20", "-199.90", "LOJA LUA")
PAID = ("05", "300.00", "Pagamento recebido")
HOLDER = {"digits": "1234", "use": "holder", "person": 1}


async def lua_azul(phone, **more) -> dict:
    """It closes on the 28th and is due on the 5th."""
    return await made(phone, closes=28, due=5, digits=[HOLDER], **more)


def the_fatura(*lines: tuple, total: float | None = None, number: str = "5555444433331234", **more) -> str:
    """The one that closed on 28 November, unless it says another `last`. `total`: what is to be paid."""
    more = {"first": "20261028", "last": "20261127", "org": "Banco Lua"} | more
    return ofx(*lines, card=True, number=number, closing=None if total is None else -total, **more)


def the_extrato(*lines: tuple, **more) -> str:
    """Of the conta that pays it."""
    return ofx(*lines, bank="999", org="Banco Lua", agency="", number="777-1", closing=None, **more)


async def the_conta(phone) -> int:
    answer = await phone.post("/api/contas", json={"name": "Conta da Ana", "bank": "Banco Lua", "agency": "", "number": "777-1", "kind": "checking", "owners": [1]})
    assert answer.status_code == 200, answer.text
    return answer.json()["contas"][-1]["id"]


async def checked(casa, phone, *files: str, key: str = "1") -> dict:
    """Send them in one message and let nheww compare them. -> the page."""
    await send_all(casa, phone, *files, key=key)
    return await begin(casa, phone, await item(phone))


async def transfers(casa) -> list[tuple]:
    rows = casa.db.rows("SELECT t.occurred_on, t.amount_cents, t.conta_id, t.cartao_id FROM transactions t WHERE kind = 'transfer' AND status = 'confirmed' ORDER BY 1, t.id")
    return [(str(row["occurred_on"]), *tuple(row)[1:]) for row in rows]


# --- what is on it ------------------------------------------------------------------------------------------------


async def test_what_was_told_is_on_it_and_the_rest_is_added(casa, ana, bruno):
    cartao = await lua_azul(ana)
    lunch = await bought(ana, "2026-11-12", "45", counterparty="Sabor Mineiro")
    casa.llm.settles = [says(LOJA_LUA=lambda m: is_new(m, "Loja Lua", "Casa"))]
    seen = await checked(casa, ana, the_fatura(LUNCH, SHOES, total=244.90))
    assert (came(seen), seen["conferencia"]["step"]) == (["right", "added"], "finished")
    [extrato] = seen["conferencia"]["extratos"]
    assert (extrato["conta"], extrato["off"]) == ("Lua Azul", "0,00")
    assert extrato["fatura"] == {"cartao": cartao["id"], "month": "2026-11", "open": False, "due": "2026-12-05", "total": "244,90", "unknown": []}
    shoes = await entry(bruno, seen["movimentos"][1]["entry"]["number"])
    assert (shoes["method_code"], shoes["cartao"], shoes["conta"], shoes["person_id"]) == ("credit_card", "Lua Azul", None, 1)
    assert (await entry(ana, lunch["entry"]["number"]))["history"][-1]["done"] == "conferido"
    now = (await fatura(bruno, cartao, "2026-11"))["fatura"]
    assert (now["total"], now["left"], now["sent"]["checked"], now["sent"]["open"]) == ("244,90", "244,90", True, False)


async def test_it_says_how_much_waits_for_an_answer_and_one_that_was_not_sent_is_worked_out(casa, ana):
    cartao = await lua_azul(ana)
    await bought(ana, "2026-11-12", "45", counterparty="Sabor Mineiro")
    await bought(ana, "2026-12-02", "80", counterparty="Loja Lua")
    seen = await checked(casa, ana, the_fatura(LUNCH, SHOES, total=244.90))
    assert came(seen) == ["right", "waits"]
    now = (await fatura(ana, cartao, "2026-11"))["fatura"]
    assert (now["total"], now["sent"]["waits"], now["sent"]["waits_amount"], now["sent"]["checked"]) == ("244,90", 1, "199,90", False)
    after = (await fatura(ana, cartao, "2026-12"))["fatura"]
    assert (after["total"], after["sent"]) == ("80,00", None)


async def test_what_the_bank_put_on_the_next_one_is_on_the_next_one(casa, ana):
    cartao = await lua_azul(ana)
    await bought(ana, "2026-11-12", "45", counterparty="Sabor Mineiro")
    late = (await bought(ana, "2026-11-27", "80", counterparty="Loja Lua"))["entry"]["number"]
    assert await on(ana, cartao, "2026-11") == ["2026-11-27", "2026-11-12"]
    await checked(casa, ana, the_fatura(LUNCH, total=45))
    assert (await on(ana, cartao, "2026-11"), await on(ana, cartao, "2026-12")) == (["2026-11-12"], ["2026-11-27"])
    assert (await entry(ana, late))["fatura"]["month"] == "2026-12"
    await go_to(casa, "2026-12-29")
    seen = await checked(casa, ana, the_fatura(("29", "-80.00", "LOJA LUA"), total=80, first="20261128", last="20261227"), key="2")
    assert (came(seen), await on(ana, cartao, "2026-12")) == (["corrected"], ["2026-11-29"])


async def test_what_is_on_neither_of_two_that_were_sent_says_so(casa, ana):
    cartao = await lua_azul(ana)
    lost = (await bought(ana, "2026-11-14", "80", counterparty="Loja Lua"))["entry"]["number"]
    await go_to(casa, "2026-12-29")
    await checked(casa, ana, the_fatura(LUNCH, total=45), the_fatura(("20261215", "-10.00", "CAFE AURORA"), total=10, first="20261128", last="20261227"))
    seen = await fatura(ana, cartao, "2026-11")
    assert (seen["not_there"], seen["fatura"]["total"]) == ([lost], "45,00")


async def test_a_purchase_of_the_day_after_the_closing_is_another_one(casa, ana):
    """The same shop, R$ 3,00 off, and the fatura that closed the day before."""
    cartao = await lua_azul(ana)
    told = (await bought(ana, "2026-11-28", "48", counterparty="Sabor Mineiro"))["entry"]["number"]
    casa.llm.settles = [says(**{"SABOR_MINEIRO_BELO_HORIZ": lambda m: is_new(m, "Sabor Mineiro", "Restaurantes")})]
    seen = await checked(casa, ana, the_fatura(("26", "-45.00", "SABOR MINEIRO BELO HORIZ"), total=45))
    assert (came(seen), count(casa)) == (["added"], 2)
    assert (await entry(ana, told))["entry"]["amount"] == "48,00" and await on(ana, cartao, "2026-12") == ["2026-11-28"]


async def test_but_one_told_wrong_of_a_day_that_it_covers_is_put_right(casa, ana):
    await lua_azul(ana)
    told = (await bought(ana, "2026-11-13", "48", counterparty="Sabor Mineiro"))["entry"]["number"]
    casa.llm.settles = [says(**{"SABOR_MINEIRO_BELO_HORIZ": lambda m: {"movimento": m, "result": "entry", "entry": told}})]
    seen = await checked(casa, ana, the_fatura(LUNCH, total=45))
    assert (came(seen), count(casa)) == (["corrected"], 1)
    assert seen["movimentos"][0]["was"] == {"amount": "48,00", "date": "2026-11-13", "kind": None}


async def test_the_day_is_the_banks_and_the_hour_stays_with_the_day(casa, ana):
    await lua_azul(ana)
    same = (await bought(ana, "2026-11-12", "45", time="13:10"))["entry"]["number"]
    other = (await bought(ana, "2026-11-19", "199,90", time="20:15"))["entry"]["number"]
    await checked(casa, ana, the_fatura(LUNCH, SHOES, total=244.90))
    here, there = await entry(ana, same), await entry(ana, other)
    assert (here["entry"]["date"], here["time"]) == ("2026-11-12", "13:10")
    assert (there["entry"]["date"], there["time"]) == ("2026-11-20", None)


async def test_what_was_paid_in_another_way_is_not_it(casa, ana):
    await lua_azul(ana)
    pix = (await added(ana, date="2026-11-12", amount="45", method="pix"))["entry"]["number"]
    seen = await checked(casa, ana, the_fatura(LUNCH, total=45))
    assert came(seen) == ["waits"] and (await entry(ana, pix))["method_code"] == "pix"


# --- the payment --------------------------------------------------------------------------------------------------

DEBIT = ("05", "-300.00", "PAGAMENTO DE FATURA")


@pytest.mark.parametrize("day", ["04", "05", "07"])
@pytest.mark.parametrize("order", ["together", "conta first", "cartao first", "told"])
async def test_a_payment_is_one_transferencia_whichever_file_has_it_first(casa, ana, order, day):
    conta = await the_conta(ana)
    cartao = await lua_azul(ana, conta=conta)
    if order == "told":
        await pay(ana, "300", "2026-11-05", cartao)
    files = [the_extrato((day, *DEBIT[1:])), the_fatura(PAID, LUNCH, total=45)]
    if order == "cartao first":
        files.reverse()
    casa.llm.settles = [says(**{"SABOR_MINEIRO_BELO_HORIZ": lambda m: is_new(m, "Sabor Mineiro", "Restaurantes")})] * 2
    if order == "together":
        seen = await checked(casa, ana, *files)
    else:
        for n, one in enumerate(files):
            seen = await checked(casa, ana, one, key=str(n))
    assert seen["conferencia"]["step"] == "finished"
    [(on_day, cents, left, paid)] = await transfers(casa)
    assert (cents, left, paid) == (30000, conta, cartao["id"])
    if order != "told":
        assert on_day == f"2026-11-{day}"
    before = (await fatura(ana, cartao, "2026-10"))["fatura"]
    assert before["paid"] == "300,00"
    assert (await figures(ana, "2026-11"))["spending"] == "45,00"


async def test_without_its_fatura_a_payment_asks_for_it_until_it_comes(casa, ana):
    conta = await the_conta(ana)
    cartao = await lua_azul(ana, conta=conta)
    await go_to(casa, "2026-12-07")
    seen = await checked(casa, ana, the_extrato(("20261205", "-45.00", "PAGAMENTO DE FATURA"), first="20261201", last="20261206"))
    assert seen["conferencia"]["step"] == "finished" and came(seen) == ["added"]
    assert seen["conferencia"]["missing"] == [{"cartao": cartao["id"], "name": "Lua Azul", "month": "2026-11", "due": "2026-12-05"}]
    casa.llm.settles = [says(**{"SABOR_MINEIRO_BELO_HORIZ": lambda m: is_new(m, "Sabor Mineiro", "Restaurantes")})]
    first = await item(ana)
    await checked(casa, ana, the_fatura(LUNCH, total=45), key="2")
    there = [one for one in await items(ana) if one["id"] == first["id"]]
    assert [one["conferencia"]["missing"] for one in (await page(ana, first), *there)] == [[], []]
    now = (await fatura(ana, cartao, "2026-11"))["fatura"]
    assert (now["paid"], now["left"], len(await transfers(casa))) == ("45,00", "0,00", 1)


async def test_paid_in_two_parts_it_says_what_is_missing_and_the_next_one_has_what_that_costs(casa, ana):
    conta = await the_conta(ana)
    cartao = await lua_azul(ana, conta=conta)
    await go_to(casa, "2026-12-29")
    casa.llm.settles = [lambda there: [is_new(m, "Loja Lua", "Casa") for m in there.values()]]
    await checked(casa, ana, the_fatura(LUNCH, SHOES, total=244.90), the_extrato(("20261203", "-100.00", "PAGAMENTO DE FATURA"), ("20261205", "-50.00", "PAGAMENTO DE FATURA"), first="20261201", last="20261220"))
    now = (await fatura(ana, cartao, "2026-11"))["fatura"]
    assert (now["paid"], now["left"]) == ("150,00", "94,90")
    costs = [("20261227", "-3.20", "JUROS DE FINANCIAMENTO"), ("20261227", "-4.90", "MULTA POR ATRASO"), ("20261227", "-10.00", "ANUIDADE 01/12")]
    paid = [("20261203", "100.00", "PAGAMENTO RECEBIDO"), ("20261205", "50.00", "PAGAMENTO RECEBIDO")]
    seen = await checked(casa, ana, the_fatura(*paid, *costs, total=113.00, first="20261128", last="20261227"), key="2")
    assert (len(await transfers(casa)), came(seen)) == (2, ["right", "right", "added", "added", "added"])
    assert [(one["entry"]["counterparty"], one["entry"]["category"], one["entry"]["kind"]) for one in seen["movimentos"][2:]] == [("Banco Lua", "Contas", "expense")] * 3
    assert (await fatura(ana, cartao, "2026-12"))["fatura"]["total"] == "113,00"


async def test_of_two_cartoes_the_amount_says_which_was_paid_and_otherwise_people_do(casa, ana):
    conta = await the_conta(ana)
    azul = await lua_azul(ana, conta=conta)
    verde = await made(ana, "Lua Verde", 28, 5, conta=conta, digits=[{"digits": "9876", "use": "holder", "person": 1}])
    await bought(ana, "2026-11-12", "45", cartao=verde["id"])
    await bought(ana, "2026-11-12", "60", cartao=azul["id"])
    await go_to(casa, "2026-12-07")
    lines = [("20261205", "-45.00", "PAGAMENTO DE FATURA"), ("20261205", "-20.00", "PAGAMENTO DE FATURA")]
    seen = await checked(casa, ana, the_extrato(*lines, first="20261201", last="20261206"))
    assert came(seen) == ["added", "waits"]
    assert [one[3] for one in await transfers(casa)] == [verde["id"]]
    assert [one["label"] for one in seen["conferencia"]["asks"]["answers"]] == ["Lua Azul", "Lua Verde", "Outro cartão", "Não foi fatura"]


async def test_a_bill_of_something_else_is_no_payment_of_the_cartao(casa, ana):
    conta = await the_conta(ana)
    await lua_azul(ana, conta=conta)
    seen = await checked(casa, ana, the_extrato(("05", "-99.90", "PAGAMENTO DE FATURA - AGUA CLARA")))
    assert came(seen) == ["waits"] and await transfers(casa) == []


async def test_the_day_before_it_is_due_the_notification_has_the_banks_total(casa, ana):
    await lua_azul(ana)
    seen = await checked(casa, ana, the_fatura(LUNCH, SHOES, total=244.90))
    assert came(seen) == ["waits", "waits"]
    _, browser = await casa.notified_phone("Bruno")
    await casa.notify()
    browser.got.clear()
    await go_to(casa, "2026-12-04", 10)
    assert ("nheww", "Lua Azul: a fatura vence amanhã. O total é R$ 244,90.") in browser.told


# --- cards and people --------------------------------------------------------------------------------------------


async def test_each_card_is_of_who_uses_it_and_one_that_nobody_registered_is_offered(casa, ana):
    cards = [HOLDER, {"digits": "5678", "use": "additional", "person": 2}]
    await made(ana, closes=28, due=5, digits=cards)
    casa.llm.recognised = [{"is": "fatura", "bank": "Banco Lua"}]
    casa.llm.columns = [{"statement": True, "day": 1, "amount": 4, "texts": [2], "first_line": 3, "last_line": 5, "stated": []}]
    casa.llm.settles = [lambda there: [is_new(m, "Loja Lua", "Casa") for m in there.values()]]
    rows = "Fatura;Cartão final 1234;;\nData;Onde;Cartão;Valor\n12/11/2026;SABOR MINEIRO;•••• 1234;45,00\n13/11/2026;LOJA LUA;•••• 5678;80,00\n14/11/2026;PADARIA REAL;•••• 4321;12,00\n"
    answer = await send(ana, rows.encode(), key="c", name="Fatura_2026-12-05.csv")
    assert answer.status_code == 201
    await casa.engine.idle()
    seen = await begin(casa, ana, await item(ana))
    people = {one["digits"]: one["entry"]["person"] for one in seen["movimentos"]}
    assert people == {"1234": "Ana", "5678": "Bruno", "4321": "Ana"}
    assert seen["conferencia"]["extratos"][0]["fatura"]["unknown"] == ["4321"]
    assert seen["conferencia"]["extratos"][0]["fatura"]["month"] == "2026-11"


# --- estornos ------------------------------------------------------------------------------------------------------


async def test_an_estorno_is_linked_with_the_only_purchase_it_can_be_of(casa, ana):
    cartao = await lua_azul(ana)
    shoes = (await bought(ana, "2026-11-20", "199,90", counterparty="Loja Lua"))["entry"]["number"]
    seen = await checked(casa, ana, the_fatura(SHOES, ("25", "199.90", "ESTORNO LOJA LUA"), ("26", "-1.00", "LOJA LUA"), total=1))
    assert came(seen) == ["right", "added", "added"]
    back = next(one["entry"] for one in seen["movimentos"] if one["way"] == "in")
    detail = await entry(ana, back["number"])
    assert (back["kind"], back["counterparty"], back["category"]) == ("refund", "Loja Lua", (await entry(ana, shoes))["entry"]["category"])
    assert detail["refund_of"]["number"] == shoes
    assert [one["number"] for one in (await entry(ana, shoes))["refunds"]] == [back["number"]]
    assert back["number"] in [one["number"] for one in (await fatura(ana, cartao, "2026-11"))["entries"]]


async def test_a_part_that_comes_back_on_the_next_fatura_is_of_it_too(casa, ana):
    await lua_azul(ana)
    shoes = (await bought(ana, "2026-11-20", "199,90", counterparty="Loja Lua"))["entry"]["number"]
    await go_to(casa, "2026-12-29")
    await checked(casa, ana, the_fatura(SHOES, total=199.90))
    seen = await checked(casa, ana, the_fatura(("20261203", "50.00", "LOJA LUA - ESTORNO"), ("20261210", "-10.00", "CAFE AURORA"), total=-40, first="20261128", last="20261227"), key="2")
    [back] = [one["entry"] for one in seen["movimentos"] if one["way"] == "in"]
    assert (await entry(ana, back["number"]))["refund_of"]["number"] == shoes


async def test_of_two_that_it_can_be_it_is_of_neither(casa, ana):
    await lua_azul(ana)
    await bought(ana, "2026-11-20", "199,90", counterparty="Loja Lua")
    await bought(ana, "2026-11-10", "199,90", counterparty="Loja Lua")
    seen = await checked(casa, ana, the_fatura(("10", *SHOES[1:]), SHOES, ("25", "199.90", "ESTORNO LOJA LUA"), total=199.90))
    [back] = [one["entry"] for one in seen["movimentos"] if one["way"] == "in"]
    assert (back["kind"], back["counterparty"]) == ("refund", "Loja Lua") and (await entry(ana, back["number"]))["refund_of"] is None


# --- open, and then closed ------------------------------------------------------------------------------------


@pytest.mark.parametrize("apart", [False, True], ids=["one conferência", "two"])
async def test_the_open_one_and_then_the_closed_one_have_nothing_twice(casa, ana, apart):
    cartao = await lua_azul(ana)
    casa.llm.settles = [lambda there: [is_new(m, name.title(), "Casa") for name, m in there.items()]] * 4
    gone = ("15", "-30.00", "POSTO SOL")
    first = the_fatura(LUNCH, SHOES, gone, last="20261121", total=274.90)
    closed = the_fatura(LUNCH, ("21", *SHOES[1:]), ("26", "-12.00", "PADARIA REAL"), total=256.90)
    await lua(casa, ana, first, closed, apart)
    now = (await fatura(ana, cartao, "2026-11"))["fatura"]
    assert (now["total"], now["sent"]["open"]) == ("256,90", False)


@pytest.mark.parametrize("late", ["first", "last"])
async def test_an_open_one_that_is_sent_after_the_closing_does_not_take_the_place_of_the_closed_one(casa, ana, late):
    """Nothing in the file says that it was open."""
    cartao = await lua_azul(ana)
    await go_to(casa, "2026-12-01")
    casa.llm.settles = [lambda there: [is_new(m, name.title(), "Casa") for name, m in there.items()]] * 4
    files = [the_fatura(LUNCH, last="20261113", total=45), the_fatura(LUNCH, SHOES, total=244.90)]
    for n, one in enumerate(files if late == "first" else files[::-1]):
        await checked(casa, ana, one, key=str(n))
    now = (await fatura(ana, cartao, "2026-11"))["fatura"]
    assert (now["total"], now["entries"], count(casa)) == ("244,90", 2, 2)


async def lua(casa, phone, first: str, closed: str, apart: bool) -> None:
    if apart:
        await checked(casa, phone, first)
        await checked(casa, phone, closed, key="2")
    else:
        await checked(casa, phone, first, closed)


# --- parcelas ------------------------------------------------------------------------------------------------------


async def test_a_parcela_that_nobody_told_is_in_the_sum_and_waits_for_nothing(casa, ana):
    cartao = await lua_azul(ana)
    await bought(ana, "2026-11-12", "45")
    seen = await checked(casa, ana, the_fatura(LUNCH, ("20260910", "-100.00", "LOJA LUA 03/10"), total=145))
    one = seen["conferencia"]
    assert (came(seen), one["step"], one["later"], one["later_amount"]) == (["later", "right"], "finished", 1, "100,00")
    assert seen["movimentos"][0]["parcela"] == "3/10"
    now = (await fatura(ana, cartao, "2026-11"))["fatura"]
    assert (now["total"], now["sent"]["parcelas_amount"], count(casa)) == ("145,00", "100,00", 1)


# --- undoing it ----------------------------------------------------------------------------------------------------


async def test_undone_the_fatura_is_worked_out_again(casa, ana):
    conta = await the_conta(ana)
    cartao = await lua_azul(ana, conta=conta)
    await bought(ana, "2026-11-13", "45", counterparty="Sabor Mineiro", time="13:10")
    await bought(ana, "2026-11-27", "80", counterparty="Loja Lua")
    await pay(ana, "300", "2026-11-04", cartao)
    before, was = await ledger(casa, ana), [await fatura(ana, cartao, month) for month in ("2026-10", "2026-11", "2026-12")]
    casa.llm.settles = [says(LOJA_LUA=lambda m: is_new(m, "Loja Lua", "Casa"))]
    files = [the_fatura(PAID, LUNCH, SHOES, ("26", "-1.00", "IOF COMPRA INTERNACIONAL"), total=245.90), the_extrato(DEBIT)]
    seen = await checked(casa, ana, *files)
    assert await ledger(casa, ana) != before
    await undo(ana, seen)
    now = [await fatura(ana, cartao, month) for month in ("2026-10", "2026-11", "2026-12")]
    new = [{**one, "ledger": 0, "entries": [{**each, "revision": 0} for each in one["entries"]]} for one in now]
    assert new == [{**one, "ledger": 0, "entries": [{**each, "revision": 0} for each in one["entries"]]} for one in was]


# --- as a bank prints it ---------------------------------------------------------------------------------------------

# One cartão with two cards, grouped by what they are, so the days go up and down.
PRINTED = """Fatura do Cartão Lua
Vencimento 05/12/2026
Total da Fatura R$ 208,90
Resumo da fatura
Ana S Souza  (Cartão 1234)
SALDO FATURA ANTERIOR R$ 1.208,26
Pagamentos/Créditos
03/11 PGTO DEBITO CONTA 1234 000001234 200 BR R$ -1.100,00
04/11 PGTO DEBITO CONTA 1234 000001234 200 BR R$ -108,26
20/11 PADARIA LUA MANAUS BR R$ -22,50
21/11 DESC AUTOMATICO ANUD. TIT-PARC 03/12 R$ -60,00
Compras
12/11 PADARIA LUA MANAUS BR R$ 22,50
11/11 PADARIA LUA MANAUS BR R$ 22,50
14/11 HOTEL SOL LISBOA PT R$ 15,60
*** 3,00 DOLAR AMERICANO
Cotação do Dólar de 03/10: R$ 5,2000
Outros
21/11 ANUIDADE DIFERENCIADA TIT-PARC 03/12 R$ 60,00
15/11 IOF - COMPRA NO EXTERIOR R$ 0,40
10/11 ENCARGOS FINANC ROTATIVO R$ 0,40
Subtotal R$ 38,90
Bruno M Lima (Cartão 5678)
13/11 LOJA AZUL R$ 170,00
Subtotal R$ 170,00
Total da Fatura R$ 208,90
"""


def reads_a_fatura(there: dict[int, str]) -> dict:
    """The lines of PRINTED, by a model that takes everything for a purchase: what the program knows is not left to it."""
    movements, stated, nothing = [], [], []
    for number, text in there.items():
        amounts, day = printed.amounts(text), printed.begins_with_day(text)
        if "DOLAR AMERICANO" in text or "Cotação" in text:
            movements[-1]["lines"] = f"{movements[-1]['lines'].split('-')[0]}-{number}"
        elif day and amounts:
            movements.append({"lines": str(number), "day": text[:5], "amount": text[amounts[0].start : amounts[0].end].replace("R$", "").strip(), "way": "out"})
        else:
            nothing.append(number)
            for what, words in (("total", "Total da Fatura"), ("previous", "SALDO FATURA ANTERIOR"), ("due", "Vencimento")):
                if text.startswith(words):
                    stated.append({"what": what, "line": number, "value": text[len(words) :].replace("R$", "").strip()})
    return {"movements": movements, "nothing": ", ".join(map(str, nothing)), "stated": stated}


async def printed_fatura(casa, phone) -> dict:
    conta = await the_conta(phone)
    await made(phone, "Cartão Lua", 28, 5, conta=conta, digits=[HOLDER, {"digits": "5678", "use": "additional", "person": 2}])
    casa.llm.recognised = [{"is": "fatura", "bank": "Banco Lua"}]
    casa.llm.lines = [reads_a_fatura]
    casa.llm.settles = [lambda there: [is_new(m, "Padaria Lua" if "PADARIA" in name else name.title(), "Casa", **({"kind": "refund"} if m == 3 else {})) for name, m in there.items()]] * 3
    answer = await send(phone, PRINTED.encode(), key="p", name="fatura.txt")
    assert answer.status_code == 201, answer.text
    await casa.engine.idle()
    return await begin(casa, phone, await item(phone))


async def test_a_printed_fatura_comes_to_its_total(casa, ana):
    seen = await printed_fatura(casa, ana)
    [extrato] = seen["conferencia"]["extratos"]
    assert (extrato["off"], extrato["fatura"]["total"], extrato["fatura"]["due"], extrato["count"]) == ("0,00", "208,90", "2026-12-05", 11)
    assert seen["conferencia"]["step"] == "finished" and came(seen) == ["added"] * 11
    found = {(one["date"][-2:], one["entry"]["kind"], one["entry"]["counterparty"], one["amount"], one["entry"]["person"]) for one in seen["movimentos"]}
    assert ("13", "expense", "Loja Azul", "170,00", "Bruno") in found
    assert ("20", "refund", "Padaria Lua", "22,50", "Ana") in found  # nothing but the minus says so
    assert {("21", "expense", "Banco Lua", "60,00", "Ana"), ("21", "refund", "Banco Lua", "60,00", "Ana")} <= found
    assert [one["later"] for one in [seen["conferencia"]]] == [0]  # a discount on the yearly fee is no parcela
    assert next(one["text"] for one in seen["movimentos"] if one["amount"] == "15,60") == "HOTEL SOL LISBOA PT"
    assert (await figures(ana, "2026-11"))["spending"] == "208,90"


async def test_of_two_equal_purchases_nobody_knows_which_came_back_but_the_yearly_fee_is_known(casa, ana):
    seen = await printed_fatura(casa, ana)
    back = [one["entry"]["number"] for one in seen["movimentos"] if one["entry"]["kind"] == "refund"]
    of = [(await entry(ana, number))["refund_of"] for number in back]
    assert [one and one["counterparty"] for one in of] == [None, "Banco Lua"]


async def test_a_fatura_that_the_conta_paid_in_two_is_two_transferencias(casa, ana):
    """The conta had not enough on the day, and the bank took the rest on the next one."""
    conta = await the_conta(ana)
    cartao = await lua_azul(ana, conta=conta)
    lines = [("02", "-1100.00", "Pagto cartão crédito - VISA INFINITE"), ("03", "-108.26", "Pagto cartão crédito - VISA INFINITE")]
    seen = await checked(casa, ana, the_extrato(*lines))
    assert came(seen) == ["added", "added"]
    paid = [("03", "1100.00", "PGTO DEBITO CONTA 1234 000001234 200 BR"), ("04", "108.26", "PGTO DEBITO CONTA 1234 000001234 200 BR")]
    seen = await checked(casa, ana, the_fatura(*paid, ("10", "-0.40", "ENCARGOS FINANC ROTATIVO"), ("11", "-0.10", "IOF DIAR ROT PF REF.09/26"), total=0.50), key="2")
    assert came(seen) == ["right", "right", "added", "added"]
    assert [one[:2] for one in await transfers(casa)] == [("2026-11-02", 110000), ("2026-11-03", 10826)]
    assert (await fatura(ana, cartao, "2026-10"))["fatura"]["paid"] == "1.208,26"
    assert (await figures(ana, "2026-11"))["spending"] == "0,50"


# --- what changes around it ------------------------------------------------------------------------------------------


@pytest.mark.parametrize(("day", "amount", "left"), [("20261120", "100.00", "144,90"), ("20261204", "300.00", "0,00")], ids=["ahead", "more than all of it"])
async def test_a_payment_that_is_not_the_total(casa, ana, day, amount, left):
    """Ahead of its closing it pays the one before, as the bank does; and of more than all of it nothing is left to pay."""
    conta = await the_conta(ana)
    cartao = await lua_azul(ana, conta=conta)
    await go_to(casa, "2026-12-07")
    casa.llm.settles = [lambda there: [is_new(m, "Loja Lua", "Casa") for m in there.values()]] * 2
    await checked(casa, ana, the_extrato((day, f"-{amount}", "PAGAMENTO DE FATURA"), first="20261101", last="20261206"), the_fatura(LUNCH, SHOES, total=244.90))
    assert len(await transfers(casa)) == 1
    if day == "20261120":
        assert (await fatura(ana, cartao, "2026-10"))["fatura"]["paid"] == "100,00"
    else:
        now = (await fatura(ana, cartao, "2026-11"))["fatura"]
        assert (now["paid"], now["left"]) == ("300,00", left)


async def test_new_days_of_the_cartao_leave_a_fatura_that_was_sent_as_it_is(casa, ana):
    cartao = await lua_azul(ana)
    await checked(casa, ana, the_fatura(LUNCH, SHOES, total=244.90))
    before = (await fatura(ana, cartao, "2026-11"))["fatura"]
    answer = await ana.patch(f"/api/cartoes/{cartao['id']}", json={"revision": cartao["revision"], "closes": 15, "due": 22})
    assert answer.status_code == 200, answer.text
    after = (await fatura(ana, cartao, "2026-11"))["fatura"]
    assert (after["total"], after["due"], after["entries"]) == (before["total"], "2026-12-05", before["entries"])


async def test_a_day_that_a_person_corrects_does_not_take_it_off_the_banks_fatura(casa, ana):
    cartao = await lua_azul(ana)
    lunch = (await bought(ana, "2026-11-12", "45", counterparty="Sabor Mineiro"))["entry"]["number"]
    await checked(casa, ana, the_fatura(LUNCH, total=45))
    seen = await entry(ana, lunch)
    answer = await ana.patch(f"/api/entries/{lunch}", json={"revision": seen["entry"]["revision"], "date": "2026-11-29"})
    assert answer.status_code == 200, answer.text
    assert (await on(ana, cartao, "2026-11"), await on(ana, cartao, "2026-12")) == (["2026-11-29"], [])
