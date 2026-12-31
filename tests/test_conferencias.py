"""A conferência (#76): from the OFX that Ana sends to what is right already and what is still to be settled. Over HTTP, as
two phones would, with a scripted model. Which lançamento a movimento is: test_comparing.py. The files: test_ofx.py."""

from __future__ import annotations

import asyncio
from datetime import date

import pytest

from nheww import conferencias
from nheww.db import Database
from nheww.reconciling import Reconciling
from tests.extratos import ofx
from tests.helpers import FakeLLM, excluded, rows_with, say, told, use
from tests.over_http import ana, bruno, casa, with_people  # noqa: F401 - fixtures
from tests.phones import Casa, write
from tests.pictures import receipt
from tests.test_files import send, upload

# ruff: noqa: F811 - pytest's fixtures are imported, and then asked for by name

NUBANK = {"name": "Nubank da Ana", "bank": "Nubank", "agency": "0001", "number": "1234567-8", "kind": "checking", "owners": [1], "holders": []}
LUNCH = ("05", "-45.00", "Compra no débito - SABOR MINEIRO", "a1")
CHEMIST = ("06", "-32.90", "Compra no débito - FARMACIA BOA HORA", "a2")
PAY = ("06", "5200.00", "Transferência recebida - HORIZONTE AZUL", "a3")


async def conta(phone, **more) -> int:
    answer = await phone.post("/api/contas", json=NUBANK | more)
    assert answer.status_code == 200, answer.text
    return answer.json()["contas"][-1]["id"]


async def tell(casa, day: str = "2026-11-05", amount: str = "45", party: str = "Sabor Mineiro", **more) -> int:
    """A lançamento, as somebody told it."""
    known = {"kind": "expense", "method": "debit_card", "category": "Restaurantes", "conta": None, "to_conta": None} | more
    category = [casa.store.find_category(known["category"])["id"]] if known["category"] else []
    contas = {} if known.get("filled") else {"conta_id": known["conta"], "to_conta_id": known["to_conta"]}  # left out: nheww fills in
    recorded = await casa.store.insert_transaction(
        kind=known["kind"], amount=amount, currency="BRL", occurred_on=date.fromisoformat(day), hour=None, description="Almoço", counterparty=party,
        method=known["method"], user_id=1, created_by=1, category_ids=category, **contas,
    )  # fmt: skip
    return recorded["id"]


async def give(casa, phone, *movimentos: tuple, key: str = "1", text: str = "", **more) -> dict | None:
    """Send an extrato. -> the item of the conferência it opened."""
    answer = await send(phone, ofx(*movimentos, **more).encode(), key=key, text=text, name="extrato.ofx")
    assert answer.status_code == 201, answer.text
    await casa.engine.idle()
    return await item(phone)


async def items(phone) -> list[dict]:
    return (await phone.get("/api/conversa")).json()["items"]


async def item(phone) -> dict | None:
    """The last conferência of the conversa."""
    return next((one for one in reversed(await items(phone)) if one["conferencia"]), None)


async def begin(casa, phone, given: dict) -> dict:
    answer = await phone.post(f"/api/conferencias/{given['conferencia']['id']}/begin")
    assert answer.status_code == 200, answer.text
    await casa.engine.idle()
    return await page(phone, given)


async def page(phone, given: dict) -> dict:
    answer = await phone.get(f"/api/conferencias/{given['conferencia']['id']}")
    assert answer.status_code == 200, answer.text
    return answer.json()


def linked(seen: dict) -> dict[str, int | None]:
    return {one["text"].rpartition(" - ")[2]: one["entry"] and one["entry"]["number"] for one in seen["movimentos"]}


# --- from the file to the page -----------------------------------------------------------------------


async def test_an_ofx_opens_a_conferencia_and_what_was_told_is_right(casa, ana, bruno):
    number = await conta(ana)
    lunch = await tell(casa)
    given = await give(casa, ana, LUNCH, CHEMIST, PAY)
    assert casa.llm.requests == [] and casa.llm.routed == []  # no model
    one = given["conferencia"]
    assert (one["step"], one["count"], one["right"]) == ("collecting", 3, 0)
    assert one["extratos"] == [{"id": 1, "conta": "Nubank da Ana", "first": "2026-11-01", "last": "2026-11-30", "count": 3, "new": 3, "held": False, "off": None, "closing": None, "comes_to": None, "unread": 0, "missed": [], "fatura": None}]
    assert linked(await page(bruno, given)) == {"SABOR MINEIRO": None, "FARMACIA BOA HORA": None, "HORIZONTE AZUL": None}  # nothing before the word

    before = (await ana.get(f"/api/entries/{lunch}")).json()
    seen = await begin(casa, bruno, given)
    assert linked(seen) == {"SABOR MINEIRO": lunch, "FARMACIA BOA HORA": None, "HORIZONTE AZUL": None}
    now = (await item(ana))["conferencia"]
    assert (now["step"], now["right"], now["count"]) == ("asking", 1, 3) and now == seen["conferencia"]

    after = (await ana.get(f"/api/entries/{lunch}")).json()
    assert (after["conta"], after["conta_id"], after["conta_filled"]) == ("Nubank da Ana", number, False)
    told_so = ("description", "notes", "method_code", "person_id", "time")
    assert {name: after[name] for name in told_so} == {name: before[name] for name in told_so}
    assert after["entry"] | {"revision": 0} == before["entry"] | {"revision": 0}
    last = after["history"][-1]
    assert (last["done"], last["person"], last["conferencia"], last["changes"]) == ("conferido", None, now["id"], [{"what": "Conta", "before": None, "after": "Nubank da Ana"}])


async def test_when_nothing_is_left_it_ends_by_itself(casa, ana):
    await conta(ana)
    await tell(casa)
    seen = await begin(casa, ana, await give(casa, ana, LUNCH))
    assert (seen["conferencia"]["step"], seen["conferencia"]["ended_by"], seen["conferencia"]["right"]) == ("finished", None, 1)


async def test_no_figure_changes(casa, ana):
    await conta(ana)
    await tell(casa)

    async def figures() -> dict:  # which day a conta was checked up to is no figure
        return (await ana.get("/api/painel?month=2026-11")).json() | {"ledger": 0, "contas": None}

    before = await figures()
    await begin(casa, ana, await give(casa, ana, LUNCH, CHEMIST, PAY))
    assert await figures() == before


@pytest.mark.parametrize("what", [
    {"method": "credit_card"}, {"method": "cash"}, {"method": "voucher"}, {"kind": "income", "category": None}, {"amount": "45.01"}, {"day": "2026-11-01"}, {"day": "2026-11-06"},
])  # fmt: skip
async def test_what_is_never_the_movimento(casa, ana, what):
    await conta(ana)
    await tell(casa, **what)
    assert linked(await begin(casa, ana, await give(casa, ana, LUNCH))) == {"SABOR MINEIRO": None}


async def test_neither_is_what_is_excluded_of_another_conta_pending_or_expected(casa, ana):
    await conta(ana)
    other = await conta(ana, name="Lua da Ana", bank="Banco Lua", number="777-1")
    await excluded(casa.store, await tell(casa))
    await tell(casa, conta=other)
    given = await give(casa, ana, LUNCH, CHEMIST)
    casa.llm.queue(use(("ask_question", {"question": "Quem recebeu?", "options": [], "entry": {"kind": "expense", "amount": 32.9, "description": "Remédio", "date": "2026-11-06"}})))
    fixo = {"kind": "expense", "name": "Remédio", "counterparty": "Farmácia", "category": "Saúde", "day": 6, "amount": "32,90", "varies": False, "first": "2026-11"}
    await ana.post("/api/fixos", json=fixo)
    assert set(linked(await begin(casa, ana, given)).values()) == {None}


async def test_a_transferencia_is_on_the_extrato_of_the_conta_it_left_and_of_the_one_it_reached(casa, ana):
    here, savings = await conta(ana), await conta(ana, name="Poupança", number="99999-1", kind="savings")
    moved = await tell(casa, kind="transfer", category=None, method="pix", conta=here, to_conta=savings)
    assert linked(await begin(casa, ana, await give(casa, ana, ("05", "-45.00", "Aplicação RDB")))) == {"Aplicação RDB": moved}
    there = await give(casa, ana, ("05", "45.00", "Aplicação"), number="99999-1", key="2")
    assert linked(await begin(casa, ana, there)) == {"Aplicação": moved}


async def test_a_conta_that_nheww_filled_in_is_only_a_guess(casa, ana):
    """Ana's only conta corrente is filled in; the money left her poupança. The bank knows better."""
    checking, savings = await conta(ana), await conta(ana, name="Poupança", number="99999-1", kind="savings")
    theirs = await conta(ana, name="Lua do Bruno", bank="Banco Lua", number="777-1", kind="savings", owners=[2])
    lunch = await tell(casa, filled=True)
    entry = (await ana.get(f"/api/entries/{lunch}")).json()
    assert (entry["conta_id"], entry["conta_filled"]) == (checking, True)
    given = await give(casa, ana, LUNCH, number="777-1", bank="999", org="Banco Lua", agency="")
    assert linked(await begin(casa, ana, given)) == {"SABOR MINEIRO": None}  # Ana has nothing to do with it
    await ana.post(f"/api/conferencias/{given['conferencia']['id']}/end")

    given = await give(casa, ana, LUNCH, number="99999-1", key="2")
    assert linked(await begin(casa, ana, given)) == {"SABOR MINEIRO": lunch}
    entry = (await ana.get(f"/api/entries/{lunch}")).json()
    assert (entry["conta_id"], entry["conta_filled"]) == (savings, False) and theirs
    assert entry["history"][-1]["changes"] == [{"what": "Conta", "before": "Nubank da Ana", "after": "Poupança"}]


async def test_one_that_was_said_is_not_preferred_to_one_that_was_filled_in(casa, ana):
    number = await conta(ana)
    await tell(casa, conta=number)
    await tell(casa, filled=True, category="Mercado")
    assert linked(await begin(casa, ana, await give(casa, ana, LUNCH))) == {"SABOR MINEIRO": None}


async def test_the_side_a_transferencia_reached_follows_whoever_received_it(casa, ana):
    await conta(ana)
    checking = await conta(ana, name="Lua do Bruno", bank="Banco Lua", number="777-1", owners=[2])
    savings = await conta(ana, name="Poupança do Bruno", number="99999-1", kind="savings", owners=[2])
    moved = await tell(casa, kind="transfer", category=None, method="pix", party="Bruno", filled=True)
    assert (await ana.get(f"/api/entries/{moved}")).json()["to_conta_id"] == checking
    given = await give(casa, ana, ("05", "45.00", "Pix recebido"), number="99999-1")
    assert linked(await begin(casa, ana, given)) == {"Pix recebido": moved}
    entry = (await ana.get(f"/api/entries/{moved}")).json()
    assert (entry["to_conta_id"], entry["conta"], entry["conta_filled"]) == (savings, "Nubank da Ana", True)


async def test_two_equal_movimentos_and_one_told_and_the_other_way_round(casa, ana):
    """Of two lançamentos that nothing but their number sets apart, it does not matter which."""
    await conta(ana)
    lunch = await tell(casa)
    first, second = await tell(casa, amount="8", party="Café Aurora"), await tell(casa, amount="8", party="Café Aurora")
    seen = await begin(casa, ana, await give(casa, ana, LUNCH, LUNCH, ("05", "-8.00", "Café Aurora")))
    assert [one["entry"] and one["entry"]["number"] for one in seen["movimentos"]] == [lunch, second + 1, first]
    assert seen["movimentos"][1]["came"] == "added"  # there were two lunches, and only one was told
    assert (await ana.get(f"/api/entries/{second}")).json()["conta"] is None


# --- the conta ---------------------------------------------------------------------------------------


async def test_a_conta_without_its_number_is_the_one_when_it_is_the_only_one_of_that_bank(casa, ana):
    await conta(ana, agency="", number="")
    await conta(ana, name="Lua da Ana", bank="Banco Lua", number="777-1")
    assert (await give(casa, ana, LUNCH))["conferencia"]["extratos"][0]["conta"] == "Nubank da Ana"


async def test_an_extrato_that_fits_two_contas_asks_which(casa, ana, bruno):
    await conta(ana, name="Uma", agency="1")
    other = await conta(ana, name="Outra", agency="2")
    given = await give(casa, ana, LUNCH, agency="")
    [file] = given["conferencia"]["readings"]
    assert (file["asks"], [one["name"] for one in file["contas"]], file["read"]) == ("conta", ["Uma", "Outra"], True)
    assert (await ana.post(f"/api/conferencias/{given['conferencia']['id']}/begin")).status_code == 409
    assert (await bruno.post(f"/api/conferencias/files/{file['id']}/conta", json={"answer": other})).status_code == 204
    [extrato] = (await item(ana))["conferencia"]["extratos"]
    assert (extrato["conta"], extrato["count"]) == ("Outra", 1)
    assert (await ana.post(f"/api/conferencias/files/{file['id']}/conta", json={"answer": other})).status_code == 404  # Bruno was first


async def test_and_it_may_be_of_none_of_them(casa, ana):
    """Then it is a new one, and not lost."""
    await conta(ana, name="Uma", agency="1")
    await conta(ana, name="Outra", agency="2")
    [file] = (await give(casa, ana, LUNCH, agency=""))["conferencia"]["readings"]
    await ana.post(f"/api/conferencias/files/{file['id']}/conta", json={"answer": None})
    [file] = (await item(ana))["conferencia"]["readings"]
    assert (file["asks"], file["called"]) == ("new_conta", "Nubank, final 5678")


async def test_banks_that_share_a_code_are_told_apart_by_the_number(casa, ana):
    await conta(ana, name="Rico da Ana", bank="Rico", number="5511-2")
    await conta(ana, name="XP da Ana", bank="XP", number="5522-3")
    given = await give(casa, ana, LUNCH, bank="348", org="XP Investimentos", agency="", number="5511-2")
    assert given["conferencia"]["extratos"][0]["conta"] == "Rico da Ana"
    await ana.post(f"/api/conferencias/{given['conferencia']['id']}/end")
    await conta(ana, name="XP do Bruno", bank="XP", number="5511-2", owners=[2])
    [file] = (await give(casa, ana, LUNCH, bank="348", agency="", number="5511-2", key="2"))["conferencia"]["readings"]
    assert [one["name"] for one in file["contas"]] == ["Rico da Ana", "XP do Bruno"]


async def test_a_fatura_without_the_end_of_its_card_asks_which_cartao_it_is_of(casa, ana):
    await conta(ana)
    [file] = (await give(casa, ana, LUNCH, card=True, number="ab-77"))["conferencia"]["readings"]
    assert (file["fatura"], file["asks"], file["called"]) == (True, "new_cartao", "Nubank")


async def test_an_ofx_that_was_cut_is_refused_before_it_is_sent(casa, ana):
    answer = await upload(ana, ofx(LUNCH)[:-60].encode())
    assert (answer.status_code, answer.json()) == (422, {"error": "Este arquivo OFX está cortado. Baixe o extrato de novo e envie outra vez."})


# --- what is written with it -------------------------------------------------------------------------


async def test_a_question_sent_with_the_file_is_only_answered(casa, ana):
    await conta(ana)
    casa.llm.recognised = [{"is": "extrato", "asks": True}]
    casa.llm.queue(say("Saíram R$ 77,90, Ana."))
    assert await give(casa, ana, LUNCH, CHEMIST, text="Quanto saiu neste extrato?") is None
    assert (await items(ana))[-1]["text"] == "Saíram R$ 77,90, Ana."
    assert "  | Saiu: 77,90, em 2 movimentações" in casa.llm.last_context and "1234567" not in casa.llm.last_context
    assert "record nothing from this one" in casa.llm.last_context


async def test_no_number_of_a_conta_or_a_person_is_kept_of_an_ofx_or_shown_to_the_model(casa, ana):
    """Whatever the model is asked: what a movimento is, what to leave out, or something about the file."""
    await conta(ana)
    await conta(ana, name="Lua do Bruno", bank="Banco Lua", agency="4321", number="7654321-0", owners=[2])
    rows = (("05", "-80.00", "TED 4321 7654321-0 FAVORECIDO"), ("06", "-81.00", "Pix 123456789-09 RONALDA SOUZA"), ("07", "-82.00", "TED 8888 5550123-4 ESTRELA AZUL"))
    casa.llm.recognised = [{"is": "extrato", "asks": True}, {"is": "extrato", "leaves_out": True}]
    casa.llm.queue(say("Três."))
    assert await give(casa, ana, *rows, text="Quantos são?", key="q") is None
    casa.llm.leaves = ["2"]
    given = await give(casa, ana, *rows, text="Deixe de fora o que for da Ronalda", key="2")
    kept = [one["text"] for one in (await page(ana, given))["movimentos"]]
    assert kept == ["TED ••• •••3210 FAVORECIDO", "Pix •••.456.789-•• RONALDA SOUZA", "TED 8888 •••1234 ESTRELA AZUL"]
    await begin(casa, ana, given)
    shown = str(casa.llm.requests) + str(casa.llm.settled) + str(casa.llm.shown) + str(casa.llm.read)
    assert "FAVORECIDO" in str(casa.llm.settled) and "FAVORECIDO" in casa.llm.last_context
    for secret in ("7654321", "123456789", "5550123", "4321 "):
        assert secret not in shown, secret
    assert rows_with(casa.db, "123456789-09", "5550123", "TED 4321") == []


@pytest.mark.parametrize("answer", [{"is": "extrato"}, "não sei", RuntimeError("fora do ar")])
async def test_any_other_words_open_it(casa, ana, answer):
    await conta(ana)
    casa.llm.recognised = [answer]
    assert (await give(casa, ana, LUNCH, text="Segue o extrato de novembro"))["conferencia"]["step"] == "collecting"
    assert casa.llm.requests == []


async def test_what_came_with_it_is_handled_too(casa, ana):
    await conta(ana)
    casa.llm.queue(say("Vi a foto, Ana."))
    answer = await send(ana, ofx(LUNCH).encode(), receipt("JPEG"))
    assert answer.status_code == 201
    await casa.engine.idle()
    assert (await item(ana))["conferencia"]["count"] == 1 and "Vi a foto, Ana." in await told(casa)


# --- the sum -----------------------------------------------------------------------------------------


@pytest.mark.parametrize(("closing", "off"), [(755, "0,00"), (742.7, "-12,30"), (None, None)])
async def test_the_sum_is_checked_with_the_balance_before(casa, ana, closing, off):
    await conta(ana)
    given = await give(casa, ana, ("01", "800.00", "SALDO ANTERIOR"), LUNCH, closing=closing)
    assert given["conferencia"]["extratos"][0]["off"] == off
    assert (await begin(casa, ana, given))["conferencia"]["extratos"][0]["off"] == off


async def test_without_one_it_is_what_the_extrato_before_it_closed_with(casa, ana):
    await conta(ana)
    october = await give(casa, ana, ("20261010", "-10.00", "Café Aurora"), first="20261001", last="20261031", closing=800)
    assert october["conferencia"]["extratos"][0]["off"] is None
    await ana.post(f"/api/conferencias/{october['conferencia']['id']}/end")
    assert (await give(casa, ana, LUNCH, closing=755, key="2"))["conferencia"]["extratos"][0]["off"] == "0,00"
    await ana.post(f"/api/conferencias/{(await item(ana))['conferencia']['id']}/end")
    gap = await give(casa, ana, ("20261210", "-1.00", "Café"), first="20261205", last="20261210", closing=754, key="3")
    assert gap["conferencia"]["extratos"][0]["off"] is None  # the first four days are missing


# --- while it goes on --------------------------------------------------------------------------------

LONG = [(f"{n % 28 + 1:02}", f"-{n}.10", f"Compra - LOJA {n}") for n in range(1, 301)]


async def test_the_item_counts_as_it_goes_on_every_phone(casa, ana, bruno):
    await conta(ana)
    for day, amount, _ in LONG[:90]:
        await tell(casa, day=f"2026-11-{day}", amount=amount[1:])
    given = await give(casa, ana, *LONG)
    counts = []
    changed = casa.store.items_changed

    def seen(places):
        changed(places)
        if one := conferencias.shown_at(casa.db, given["id"]):
            counts.append((one.step, one.right))

    casa.store.items_changed = seen
    after = given["changed"]
    await begin(casa, ana, given)
    assert list(dict.fromkeys(right for step, right in counts if step == "comparing")) == [0, 20, 40, 60, 80, 90]
    assert counts[-1] == ("asking", 90)
    news = (await bruno.get("/api/conversa")).json()
    assert news["at"] > after and (await item(bruno))["conferencia"]["right"] == 90


async def test_a_message_during_a_long_one_is_answered_and_what_it_records_is_found(casa, ana, monkeypatch):
    await conta(ana)
    for day, amount, _ in LONG[:200]:
        await tell(casa, day=f"2026-11-{day}", amount=amount[1:])
    given = await give(casa, ana, *LONG)
    casa.llm.queue(use(("record_transaction", {"kind": "expense", "amount": 250.1, "description": "Sapato", "counterparty": "Loja 250", "category": "Outros", "method": "debit_card", "date": f"2026-11-{LONG[249][0]}"})), say(""))  # fmt: skip
    steps, some = [], Reconciling._compare_some

    async def compared_and_interrupted():
        """Ana writes after the first few, and nheww finishes with her message while the rest is compared."""
        await ana.post(f"/api/conferencias/{given['conferencia']['id']}/begin")
        await write(ana, "paguei 250,10 na loja 250", "2")

    def counted(self, **more):
        steps.append(casa.store.db.value("SELECT count(*) FROM transactions"))
        return some(self, **more)

    monkeypatch.setattr(Reconciling, "_compare_some", counted)
    await compared_and_interrupted()
    await casa.engine.idle()
    seen = await page(ana, given)
    assert linked(seen)["LOJA 250"] == 201 and seen["conferencia"]["right"] == 201


async def test_what_is_told_afterwards_settles_what_is_left(casa, ana):
    await conta(ana)
    given = await give(casa, ana, LUNCH, CHEMIST)
    assert (await begin(casa, ana, given))["conferencia"]["step"] == "asking"
    chemist = await tell(casa, "2026-11-06", "32.90", "Farmácia Boa Hora")
    await casa.engine.idle()
    assert linked(await page(ana, given)) == {"SABOR MINEIRO": None, "FARMACIA BOA HORA": chemist}
    lunch = await tell(casa, amount="54")  # a mistake, that is then corrected
    await casa.engine.idle()
    assert (await item(ana))["conferencia"]["right"] == 1
    revision = (await casa.store.marks([lunch]))[lunch]["revision"]
    await ana.patch(f"/api/entries/{lunch}", json={"revision": revision, "amount": "45,00"})
    await casa.engine.idle()
    assert (await item(ana))["conferencia"]["step"] == "finished"


async def test_excluding_one_leaves_its_movimento_to_settle_and_bringing_it_back_settles_it(casa, ana):
    await conta(ana)
    lunch = await tell(casa)
    given = await give(casa, ana, LUNCH, CHEMIST)
    await begin(casa, ana, given)
    await excluded(casa.store, lunch)
    await casa.engine.idle()
    assert (await page(ana, given))["movimentos"][0]["came"] == "out"  # a person took it out, and nothing is made of it again
    assert linked(await page(ana, given))["SABOR MINEIRO"] is None and (await item(ana))["conferencia"]["right"] == 0
    await ana.post(f"/api/entries/{lunch}/restore", json={"whole": False})
    await casa.engine.idle()
    assert linked(await page(ana, given))["SABOR MINEIRO"] == lunch and (await item(ana))["conferencia"]["right"] == 1


# --- its end, and what is deleted ---------------------------------------------------------------------


async def test_a_person_ends_it_with_whatever_is_left(casa, ana, bruno):
    await conta(ana)
    given = await give(casa, ana, LUNCH)
    await begin(casa, ana, given)
    address = f"/api/conferencias/{given['conferencia']['id']}"
    assert (await bruno.post(f"{address}/end")).json()["ended_by"] == "Bruno"
    assert (await ana.post(f"{address}/end")).json()["ended_by"] == "Bruno"  # the first counts
    assert (await ana.post(f"{address}/begin")).json()["step"] == "finished"
    lunch = await tell(casa)
    await casa.engine.idle()
    assert linked(await page(ana, given)) == {"SABOR MINEIRO": None} and (await ana.get(f"/api/entries/{lunch}")).json()["conta"] is None


async def test_deleting_the_message_takes_away_one_that_did_not_begin(casa, ana):
    await conta(ana)
    given = await give(casa, ana, LUNCH)
    sent = next(one for one in await items(ana) if one["files"])
    assert (await ana.post("/api/conversa/delete", json={"place": sent["id"]})).status_code == 200
    assert await item(ana) is None
    assert (await items(ana))[-1]["text"] == "A mensagem com o arquivo foi apagada, e a conferência também."
    assert rows_with(casa.db, "SABOR MINEIRO") == []
    assert (await ana.get(f"/api/conferencias/{given['conferencia']['id']}")).status_code == 404
    assert (await give(casa, ana, LUNCH, key="2"))["conferencia"]["step"] == "collecting"


async def test_and_leaves_one_that_was_compared(casa, ana):
    await conta(ana)
    lunch = await tell(casa)
    given = await give(casa, ana, LUNCH, CHEMIST)
    await begin(casa, ana, given)
    sent = next(one for one in await items(ana) if one["files"])
    await ana.post("/api/conversa/delete", json={"place": sent["id"]})
    assert linked(await page(ana, given)) == {"SABOR MINEIRO": lunch, "FARMACIA BOA HORA": None}


async def test_the_movimentos_stay_when_the_file_goes(casa, ana):
    await conta(ana)
    given = await give(casa, ana, LUNCH)
    casa.pass_time(days=200)
    await casa.tick()
    ana = await casa.logged_in("Ana")
    [file] = next(one for one in await items(ana) if one["files"])["files"]
    assert file["expired"] and len((await page(ana, given))["movimentos"]) == 1


async def test_a_conta_that_is_renamed_is_called_so_there(casa, ana):
    number = await conta(ana)
    given = await give(casa, ana, LUNCH)
    await ana.patch(f"/api/contas/{number}", json={"revision": 1, "name": "Roxinho"})
    now = await item(ana)
    assert now["conferencia"]["extratos"][0]["conta"] == "Roxinho" and "Roxinho" in now["text"] and now["changed"] > given["changed"]


# --- who is told ------------------------------------------------------------------------------------


async def test_no_phone_rings_for_each_lancamento(casa, ana):
    _, browser = await casa.notified_phone("Bruno")
    await conta(ana)
    for amount in (10, 20, 30):
        await tell(casa, amount=str(amount))
    await casa.notify()
    browser.got.clear()
    given = await give(casa, ana, *(("05", f"-{amount}.00", f"LOJA {amount}") for amount in (10, 20, 30)))
    await casa.notify()
    assert browser.told == [("Ana", "Enviou um arquivo OFX")]
    await begin(casa, ana, given)
    await casa.notify()
    assert browser.told[1:] == [("nheww", "A conferência do extrato terminou, com 3 movimentações conferidas.")]


# --- a stop -----------------------------------------------------------------------------------------


class Killed(BaseException):
    """The program ends here."""


async def test_stopped_anywhere_it_goes_on_and_doubles_nothing(monkeypatch, tmp_path):
    async def life(dies_at: int | None) -> tuple[bool, list]:
        """An extrato from its message to the end of comparing. The program dies at the nth statement of the engine's."""

        casa = Casa(tmp_path / f"life-{dies_at}.db")
        casa.llm = FakeLLM()
        await with_people(casa)
        ana = await casa.logged_in("Ana")
        await conta(ana)
        for amount in range(1, 26):
            await tell(casa, amount=str(amount))
        movimentos = [("05", f"-{amount}.00", f"LOJA {amount}") for amount in range(1, 28)]
        left, real = [dies_at], (Database.rows, Database.run)

        def frail(original):
            def statement(self, sql, *args):
                if left[0] is not None:
                    left[0] -= 1
                    if left[0] < 0:
                        raise Killed
                return original(self, sql, *args)

            return statement

        async def until_it_stops(what) -> None:
            with monkeypatch.context() as patch:
                patch.setattr(Database, "rows", frail(real[0]))
                patch.setattr(Database, "run", frail(real[1]))
                try:
                    await what()
                    while tasks := list(casa.engine._attending):
                        await asyncio.gather(*tasks)
                except Killed:
                    pass

        # The message is in the queue; the engine takes it up.
        receive = casa.engine._attend
        casa.engine._attend = lambda *_: asyncio.sleep(0)
        await send(ana, ofx(*movimentos).encode())
        casa.engine._attend = receive
        await until_it_stops(casa.engine.drain)
        await casa.restart()
        await casa.engine.start()
        await casa.engine.idle()
        given = await item(ana)
        assert given is not None and given["conferencia"]["count"] == 27, f"stopped at statement {dies_at}"
        casa.engine._stopping = True  # so that the test says when it begins
        await ana.post(f"/api/conferencias/{given['conferencia']['id']}/begin")
        casa.engine._stopping = False

        async def compare() -> None:
            casa.engine.compare()

        await until_it_stops(compare)
        died = left[0] is not None and left[0] < 0
        await casa.restart()
        await casa.engine.start()
        await casa.engine.idle()
        seen = await page(ana, given)
        shown = [one for one in await items(ana) if one["conferencia"]]
        history = [row["n"] for row in casa.db.rows("SELECT count(*) AS n FROM entry_changes WHERE done = 'conferido' GROUP BY transaction_id")]
        await casa.stop()
        return died, [linked(seen), seen["conferencia"]["step"], seen["conferencia"]["right"], len(shown), history]

    _, whole = await life(None)
    assert whole[1:] == ["asking", 25, 1, [1] * 25]
    at, died = 0, True
    while died:
        died, came = await life(at)
        assert came == whole, f"stopped at statement {at}"
        at += 1 if at < 40 else 7
    assert at > 60

