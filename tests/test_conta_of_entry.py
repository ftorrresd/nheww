"""The conta a lançamento left or reached (#75): what nheww fills in and what it leaves empty, what stays through
correcting and completing, transferências with their two contas, and what is found and answered by it. Over HTTP,
as two phones would, with a scripted model."""

from __future__ import annotations

import pytest

from tests.helpers import excluded, say, use
from tests.over_http import ana, bruno, casa  # noqa: F401 - fixtures
from tests.phones import write
from tests.test_adding import added, sent
from tests.test_contas import change as change_conta
from tests.test_contas import made as conta
from tests.test_contas import remove
from tests.test_entries import corrected, opened
from tests.test_fixos import POWER, confirm, go_to, make
from tests.test_full_list import found, shops
from tests.test_painel import painel

# ruff: noqa: F811 - pytest's fixtures are imported, and then asked for by name


async def both(phone) -> tuple[int, int]:
    """Ana's conta and Bruno's."""
    anas = await conta(phone)
    his = await conta(phone, name="Conta do Bruno", bank="Banco Sol", number="5510-2", owners=[2])
    return anas["id"], his["id"]


def of(detail: dict) -> tuple[str | None, str | None]:
    return detail["conta"], detail["to_conta"]


async def correct(phone, detail: dict, **fields) -> dict:
    answer = await corrected(phone, detail["entry"], **fields)
    assert answer.status_code == 200, answer.text
    return answer.json()


SENT = {"kind": "transfer", "category": "", "counterparty": "Bruno", "description": "Transferência"}


# --- what is filled in ----------------------------------------------------------------------------------


async def test_the_conta_corrente_of_a_person_is_filled_in(casa, ana):
    await both(ana)
    await conta(ana, name="Poupança da Ana", number="77", kind="savings")
    assert of(await added(ana)) == ("Conta da Ana", None)
    assert of(await added(ana, amount="46", person=2)) == ("Conta do Bruno", None)
    assert of(await added(ana, amount="47", kind="income", category="", counterparty="Empresa X")) == ("Conta da Ana", None)


async def test_without_one_it_stays_empty(casa, ana):
    assert of(await added(ana)) == (None, None)
    await conta(ana, kind="savings")
    assert of(await added(ana, amount="46")) == (None, None)


@pytest.mark.parametrize("method", ["credit_card", "cash", "voucher"])
async def test_what_is_paid_by_card_or_in_cash_is_of_no_conta(casa, ana, method):
    anas, _ = await both(ana)
    assert of(await added(ana, method=method)) == (None, None)
    assert of(await added(ana, amount="46", method=method, conta=anas)) == (None, None)


async def test_a_gasto_of_which_nobody_said_how_it_was_paid_gets_none_until_somebody_does(casa, ana):
    await both(ana)
    detail = await added(ana, method="unknown")
    assert of(detail) == (None, None)
    assert of(await correct(ana, detail, method="pix")) == ("Conta da Ana", None)


async def test_the_one_that_was_chosen_counts_and_so_does_none(casa, ana):
    _, his = await both(ana)
    assert of(await added(ana, conta=his)) == ("Conta do Bruno", None)
    assert of(await added(ana, amount="46", conta=None)) == (None, None)


async def test_one_that_was_removed_is_no_choice_but_stays_where_it_is(casa, ana):
    one = await conta(ana)
    detail = await added(ana)
    await remove(ana, one)
    answer = await sent(ana, amount="46", conta=one["id"])
    assert (answer.status_code, answer.json()["field"], answer.json()["error"]) == (422, "conta", "Esta conta não está mais na lista. Escolha outra.")
    assert of(await correct(ana, detail, description="Almoço de domingo", conta=one["id"])) == ("Conta da Ana", None)


# --- transferências -------------------------------------------------------------------------------------


async def test_between_two_people_it_is_one_lancamento_with_both_contas_and_in_no_total(casa, ana, bruno):
    await both(ana)
    before = await painel(ana)
    assert of(await added(ana, **SENT, amount="500")) == ("Conta da Ana", "Conta do Bruno")
    now = await painel(bruno)
    assert (now["spending"], now["income"], now["left"]) == (before["spending"], before["income"], before["left"])
    assert len(await casa.store.find_transactions()) == 1


async def test_either_of_the_two_may_be_empty(casa, ana):
    anas, _ = await both(ana)
    savings = (await conta(ana, name="Poupança", number="77", kind="savings"))["id"]
    assert of(await added(ana, **SENT | {"counterparty": "Corretora"})) == ("Conta da Ana", None)
    assert of(await added(ana, **SENT, amount="46", conta=None, to_conta=None)) == (None, None)
    assert of(await added(ana, **SENT | {"counterparty": "Poupança"}, amount="47", to_conta=savings)) == ("Conta da Ana", "Poupança")
    assert of(await added(ana, **SENT, amount="48", method="cash")) == (None, None)
    # Back from it: the one that would have been filled in is where it went.
    assert of(await added(ana, **SENT | {"counterparty": "Ana"}, amount="49", conta=savings, to_conta=anas)) == ("Poupança", "Conta da Ana")


async def test_the_same_conta_is_not_on_both_sides(casa, ana):
    ours = (await conta(ana, name="Conta da casa", owners=[1, 2]))["id"]
    answer = await sent(ana, **SENT, conta=ours, to_conta=ours)
    assert (answer.status_code, answer.json()["field"], answer.json()["error"]) == (422, "to_conta", "Escolha duas contas diferentes.")
    assert of(await added(ana, **SENT)) == ("Conta da casa", None)
    assert of(await added(ana, **SENT, amount="46", to_conta=ours)) == (None, "Conta da casa")


async def test_the_payment_of_a_fatura_leaves_the_conta_that_pays_the_cartao(casa, ana):
    _, his = await both(ana)
    card = (await ana.post("/api/cartoes", json={"name": "Lua Azul", "conta": his, "closes": 10, "due": 17})).json()["cartoes"][0]
    paid = SENT | {"counterparty": "Lua Azul", "cartao": card["id"]}
    detail = await added(ana, **paid)
    assert of(detail) == ("Conta do Bruno", None)
    assert of(await added(ana, **paid, amount="46", conta=None)) == (None, None)
    # Which cartão it was is said later.
    later = await added(ana, **SENT | {"counterparty": "Lua Azul"}, amount="47")
    assert of(later) == ("Conta da Ana", None)
    assert of(await correct(ana, later, cartao=card["id"])) == ("Conta do Bruno", None)


# --- what a correction changes, and what it does not ----------------------------------------------------


async def test_the_history_has_the_conta_before_and_after(casa, ana, bruno):
    _, his = await both(ana)
    detail = await correct(bruno, await added(ana), conta=his)
    [change] = detail["history"][-1]["changes"]
    assert change == {"what": "Conta", "before": "Conta da Ana", "after": "Conta do Bruno"}
    detail = await correct(bruno, detail, conta=None)
    assert detail["history"][-1]["changes"] == [{"what": "Conta", "before": "Conta do Bruno", "after": None}]
    moved = await correct(ana, await added(ana, **SENT, amount="500"), conta=None, to_conta=None)
    assert moved["history"][-1]["changes"] == [
        {"what": "De onde saiu", "before": "Conta da Ana", "after": None},
        {"what": "Para onde foi", "before": "Conta do Bruno", "after": None},
    ]


async def test_one_that_was_filled_in_follows_the_person_and_one_that_was_said_stays(casa, ana):
    anas, _ = await both(ana)
    assert of(await correct(ana, await added(ana), person=2)) == ("Conta do Bruno", None)
    said = await added(ana, amount="46", conta=anas)
    assert of(await correct(ana, said, person=2)) == ("Conta da Ana", None)
    assert of(await correct(ana, await added(ana, **SENT, amount="500"), counterparty="Corretora")) == ("Conta da Ana", None)


async def test_any_other_correction_leaves_it_as_it_is(casa, ana):
    detail = await added(ana)
    await conta(ana)  # only now there is one
    assert of(await correct(ana, detail, amount="54", description="Almoço de domingo")) == (None, None)
    assert "conta" not in str(detail["history"])


async def test_a_gasto_that_was_a_transferencia_keeps_the_conta_it_left(casa, ana):
    anas, _ = await both(ana)
    gasto = await added(ana, counterparty="Bruno", conta=anas)
    moved = await correct(ana, gasto, kind="transfer")
    assert of(moved) == ("Conta da Ana", "Conta do Bruno")
    assert of(await correct(ana, moved, kind="income")) == ("Conta do Bruno", None)


async def test_moved_to_the_credit_card_it_is_of_no_conta_any_more(casa, ana):
    anas, _ = await both(ana)
    detail = await correct(ana, await added(ana, conta=anas), method="credit_card")
    assert of(detail) == (None, None)


async def test_parcelas_have_the_conta_of_their_purchase(casa, ana):
    _, his = await both(ana)
    detail = await added(ana, amount="300", method="boleto", installments=3, conta=his)
    [first, *others] = [one["number"] for one in detail["purchase"]]
    assert [of(await opened(ana, number)) for number in (first, *others)] == [("Conta do Bruno", None)] * 3
    whole = await opened(ana, first, whole=True)
    detail = await correct(ana, whole, whole=True, installments=4)
    assert {of(await opened(ana, one["number"])) for one in detail["purchase"]} == {("Conta do Bruno", None)}


async def test_an_estorno_reaches_a_conta_and_one_that_comes_back_has_it(casa, ana):
    _, his = await both(ana)
    detail = await added(ana, kind="refund", conta=his)
    await excluded(casa.store, detail["entry"]["number"])
    await ana.post(f"/api/entries/{detail['entry']['number']}/restore")
    assert of(await opened(ana, detail["entry"]["number"])) == ("Conta do Bruno", None)


async def test_a_fixo_is_confirmed_on_the_conta_that_was_said_the_last_time(casa, ana, bruno):
    _, his = await both(ana)
    fixo = await make(ana, POWER | {"day": 5})
    await confirm(ana, fixo, amount="210")
    paid = await opened(ana)
    await correct(ana, paid, method="pix", conta=his)
    await go_to(casa, "2027-01-05")
    await confirm(ana, fixo, "2027-01", amount="190")
    assert (await casa.store.latest_transactions())[0]["account"] == "Conta do Bruno"
    # One that nheww filled in is that of whoever paid.
    await correct(ana, await opened(ana, 2), person=2, conta=None)
    await correct(ana, await opened(ana, 2), method="boleto", person=1)
    await go_to(casa, "2027-02-05")
    await confirm(bruno, fixo, "2027-02", amount="190")
    assert (await casa.store.latest_transactions())[0]["account"] == "Conta do Bruno"


# --- finding ----------------------------------------------------------------------------------------------


async def search(phone, text: str) -> list[str]:
    answer = await phone.post("/api/conversa/search", json={"words": text})
    assert answer.status_code == 200, answer.text
    return ["".join(span["text"] for span in one["title"]) for one in answer.json()["results"]]


async def test_the_list_and_the_search_find_by_the_name_of_a_conta(casa, ana):
    anas = await conta(ana, name="Reserva Azul")
    await conta(ana, name="Conta do Bruno", number="5", owners=[2])
    await added(ana, counterparty="Drogasil")
    await added(ana, amount="46", person=2, counterparty="Padaria Pão Quente")
    await added(ana, **SENT, amount="47")
    assert shops(await found(ana, words="reserva")) == ["Bruno", "Drogasil"]
    assert shops(await found(ana, words="conta do bruno")) == ["Bruno", "Padaria Pão Quente"]
    assert await search(ana, "reserva azul") == ["Bruno", "Drogasil"]
    # By the name it has now.
    await change_conta(ana, anas, name="Carteira Verde")
    assert shops(await found(ana, words="reserva")) == [] == await search(ana, "reserva")
    assert await search(ana, "carteira") == ["Bruno", "Drogasil"]


# --- nheww ------------------------------------------------------------------------------------------------

LUNCH = {"kind": "expense", "amount": 45, "description": "Almoço", "counterparty": "Sabor Mineiro", "category": "Restaurantes", "method": "pix"}
MOVED = {"kind": "transfer", "amount": 500, "description": "Transferência", "counterparty": "Bruno", "method": "pix"}


async def tell(casa, phone, text: str, *turns) -> dict:
    """-> what the model was told of its first call."""
    casa.llm.queue(*turns, say("-"))
    await write(phone, text, str(len(casa.llm.requests)))
    await casa.engine.idle()
    return casa.llm.tool_results()[0]


async def record(casa, phone, **fields) -> dict:
    return await tell(casa, phone, "paguei", use(("record_transaction", LUNCH | fields)))


async def test_nheww_fills_in_what_nobody_said_and_asks_nothing(casa, ana, bruno):
    await both(ana)
    told = await record(casa, ana)
    assert told["transaction"]["account"] == "Conta da Ana" and "which_account" not in told
    told = await tell(casa, ana, "transferi 500 pro Bruno", use(("record_transaction", MOVED)))
    assert (told["transaction"]["account"], told["transaction"]["to_account"]) == ("Conta da Ana", "Conta do Bruno")
    await conta(ana, name="Conta da casa", number="9", owners=[1, 2])
    told = await record(casa, bruno, amount=46)
    assert told["transaction"]["account"] == "Conta do Bruno" and "which_account" not in told


async def test_nobody_sends_a_transferencia_to_themselves_unless_it_goes_to_another_conta(casa, ana, bruno):
    await both(ana)
    told = await tell(casa, bruno, "a Ana me mandou 120", use(("record_transaction", MOVED | {"amount": 120, "person": "Ana", "counterparty": "Ana"})))
    assert "Bruno in `counterparty`" in told["error"] and not casa.db.rows("SELECT 1 FROM transactions")
    told = await tell(casa, bruno, "é, pra mim", use(("record_transaction", MOVED | {"amount": 120, "person": "Ana", "counterparty": "Bruno"})))
    assert (told["transaction"]["account"], told["transaction"]["to_account"]) == ("Conta da Ana", "Conta do Bruno")
    await conta(ana, name="Reserva", number="7", kind="savings")
    told = await tell(casa, bruno, "a Ana guardou 80 na poupança", use(("record_transaction", MOVED | {"amount": 80, "person": "Ana", "counterparty": "Ana", "to_account": "Reserva"})))
    assert (told["transaction"]["account"], told["transaction"]["to_account"]) == ("Conta da Ana", "Reserva")


@pytest.mark.parametrize(
    ("said", "account"),
    [
        ("Banco Lua", "Conta da Ana"),
        ("conta do Banco Lua", "Conta da Ana"),
        ("conta da Ana", "Conta da Ana"),
        ("Banco Sol", "Dia a dia"),
        ("conta do Bruno", "Dia a dia"),
        ("dia a dia", "Dia a dia"),
        ("poupança", "Reserva"),
        ("Nu Pagamentos", "Reserva"),
        ("other", None),
    ],
)
async def test_a_conta_is_understood_by_its_name_its_bank_or_its_owner(casa, ana, said, account):
    await conta(ana)
    await conta(ana, name="Dia a dia", bank="Banco Sol", number="5510-2", owners=[2])
    await conta(ana, name="Reserva", bank="Nubank", number="7", owners=[1, 2], kind="savings")
    told = await record(casa, ana, account=said)
    assert told["transaction"]["account"] == account and "which_account" not in told


async def test_of_two_that_fit_it_is_the_one_of_who_paid(casa, ana, bruno):
    await conta(ana)
    await conta(ana, name="Dia a dia", number="5510-2", owners=[2])
    assert (await record(casa, bruno, account="Banco Lua"))["transaction"]["account"] == "Dia a dia"
    told = await tell(casa, ana, "do Banco Lua pro Banco Lua do Bruno", use(("record_transaction", MOVED | {"account": "Banco Lua", "to_account": "Banco Lua"})))
    assert (told["transaction"]["account"], told["transaction"]["to_account"]) == ("Conta da Ana", "Dia a dia")


async def test_when_two_fit_nheww_records_it_and_is_told_to_ask(casa, ana, bruno):
    await conta(ana)
    await conta(ana, name="Conta da casa", number="9", owners=[1, 2])
    question = {"question": "O Pix do almoço saiu de qual conta, Ana?", "options": ["Conta da Ana", "Conta da casa"], "transaction_id": 1}
    told = await tell(casa, ana, "45 no pix do Banco Lua", use(("record_transaction", LUNCH | {"account": "Banco Lua"})), use(("ask_question", question)))
    assert told["transaction"]["account"] is None
    assert '"Conta da Ana", "Conta da casa"' in told["which_account"] and "transaction_id 1" in told["which_account"]
    asked = next(one for one in (await bruno.get("/api/conversa")).json()["items"] if one["question"])
    casa.llm.queue(use(("update_transaction", {"transaction_id": 1, "account": "Conta da casa"})), say("✅ Pronto."))
    answer = await bruno.post("/api/conversa/answer", json={"question": asked["question"]["id"], "option": 1})
    assert answer.status_code < 300, answer.text
    await casa.engine.idle()
    assert of(await opened(ana)) == ("Conta da casa", None)
    # The same in a correction, which changes nothing.
    told = await tell(casa, ana, "foi do Banco Lua", use(("update_transaction", {"transaction_id": 1, "account": "Banco Lua"})))
    assert not told["ok"] and '"Conta da Ana", "Conta da casa"' in told["error"]


async def test_a_name_that_is_no_registered_conta_saves_nothing(casa, ana):
    await conta(ana)
    told = await record(casa, ana, account="Banco Terra")
    assert not told["ok"] and "Conta da Ana" in told["error"] and "other" in told["error"]
    assert await casa.store.find_transactions() == []


async def test_a_pending_entry_keeps_the_conta_until_it_is_recorded(casa, ana):
    await both(ana)
    known = {"kind": "expense", "amount": 45, "method": "pix", "account": "Banco Sol"}
    casa.llm.queue(use(("ask_question", {"question": "Onde foi, Ana?", "entry": known})))
    await write(ana, "45 no pix", "pergunta")
    await casa.engine.idle()
    assert await search(ana, "banco sol") != []
    await tell(casa, ana, "no Sabor Mineiro, almoço", use(("record_transaction", LUNCH | {"pending": 1})))
    assert 'account: "Banco Sol"' in casa.llm.last_context
    assert of(await opened(ana)) == ("Conta do Bruno", None)


async def test_nheww_corrects_the_contas_of_a_transferencia(casa, ana):
    await both(ana)
    await conta(ana, name="Poupança do Caio", number="7", kind="savings")
    await tell(casa, ana, "transferi 500 pro Bruno", use(("record_transaction", MOVED)))
    told = await tell(casa, ana, "foi pra poupança", use(("update_transaction", {"transaction_id": 1, "to_account": "poupança"})))
    assert (told["transaction"]["account"], told["transaction"]["to_account"]) == ("Conta da Ana", "Poupança do Caio")
    assert 'account: "Conta da Ana"' in casa.llm.last_context and 'to account: "Conta do Bruno"' in casa.llm.last_context


async def test_what_left_a_conta_is_answered_with_how_many_have_none(casa, ana):
    anas, _ = await both(ana)
    await added(ana)
    await added(ana, **SENT, amount="500")
    await added(ana, amount="46", conta=None)
    await added(ana, amount="47", method="cash")
    await added(ana, amount="48", person=2)
    await added(ana, amount="49", kind="income", category="", counterparty="Empresa X")
    sql = (
        "SELECT sum(amount) FILTER (WHERE left_account = 'Conta da Ana'), sum(no_account) FROM ledger"
        " WHERE kind IN ('expense', 'transfer') AND strftime('%Y-%m', occurred_on) = strftime('%Y-%m', today())"
    )
    told = await tell(casa, ana, "@nheww quanto saiu do Banco Lua este mês?", use(("query_ledger", {"sql": sql})))
    assert told["rows"] == [[545.0, 1]]
    came = await casa.db.query_readonly("SELECT reached_account, sum(amount) FROM ledger WHERE reached_account IS NOT NULL GROUP BY 1")
    assert came["rows"] == [["Conta da Ana", 49.0], ["Conta do Bruno", 500.0]]
    assert (await tell(casa, ana, "@nheww o que foi pro Bruno?", use(("find_transactions", {"text": "conta do bruno"}))))["count"] == 2


async def test_a_casa_without_contas_is_told_nothing_of_them(casa, ana):
    told = await record(casa, ana, account="Banco Lua")
    assert told["ok"] and told["transaction"]["account"] is None and "which_account" not in told
    assert "# Accounts" not in casa.llm.last_context and "account" not in casa.llm.last_context
