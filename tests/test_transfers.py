"""Money that only changed place, on extratos (#84): the two sides of a transferência, one side alone, cash, investments, and what people had
told of them. Over HTTP, with a scripted model. The names and the pairs by themselves: test_sides.py."""

from __future__ import annotations

import pytest

from tests.extratos import ofx
from tests.helpers import excluded, is_doubt, is_new
from tests.over_http import ana, bruno, casa  # noqa: F401 - fixtures
from tests.test_asking import code, labels, tap
from tests.test_conferencias import begin, conta, give, item, page, tell
from tests.test_correcting import came, count, entry, figures, numbers, says, seen_as
from tests.test_fixos import RENT, expected, go_to, make
from tests.test_metas import create, moved, the
from tests.test_several import LUA, SOL, post, send_all
from tests.test_undoing import change, ledger, undo

# ruff: noqa: F811 - pytest's fixtures are imported, and then asked for by name

TO_BRUNO = ("03", "-500.00", "Pix enviado - BRUNO LIMA", "o")
FROM_ANA = ("03", "500.00", "Pix recebido - ANA PRADO LIMA", "i")
NOTHING = ("28", "-1.00", "Compra no débito - PADARIA REAL", "z")


@pytest.fixture
async def ana(casa):
    """Ana has a conta at Nubank, and Bruno one at Banco Lua."""
    phone = await casa.logged_in("Ana")
    await conta(phone, holders=["Ana Prado Lima"])
    await conta(phone, name="Lua do Bruno", bank="Banco Lua", agency="", number="777-1", owners=[2], holders=["Bruno Lima"])
    return phone


async def savings(phone, **more) -> int:
    return await conta(phone, **{"name": "Poupança do Bruno", "bank": "Banco Sol", "agency": "22", "number": "4455-6", "kind": "savings", "owners": [2], "holders": ["Bruno Lima"]} | more)


async def both(casa, phone, out=(TO_BRUNO,), into=(FROM_ANA,), key: str = "") -> dict:
    """Both extratos in one conferência."""
    await give(casa, phone, *out, key=f"{key}a")
    return await begin(casa, phone, await give(casa, phone, *into, key=f"{key}b", **LUA))


async def one_by_one(casa, phone, first=(TO_BRUNO,), then=(FROM_ANA,), turned: bool = False) -> tuple[dict, dict]:
    there = [(first, {}), (then, LUA)]
    if turned:
        there.reverse()
    return tuple([await begin(casa, phone, await give(casa, phone, *rows, key=str(n), **of)) for n, (rows, of) in enumerate(there)])


async def the_only(casa, phone) -> dict:
    assert count(casa) == 1
    return await entry(phone, casa.db.value("SELECT id FROM transactions WHERE status = 'confirmed'"))


def told_as(one: dict) -> tuple:
    return one["entry"]["kind"], one["entry"]["amount"], one["entry"]["date"], one["conta"], one["to_conta"]


SENT = ("transfer", "500,00", "2026-11-03", "Nubank da Ana", "Lua do Bruno")
ZERO = {"spending": "0,00", "income": "0,00"}


async def totals(phone, month: str = "2026-11") -> dict:
    seen = await figures(phone, month)
    return {name: seen[name] for name in ZERO}


# --- two sides ----------------------------------------------------------------------------------------------------------


async def test_both_sides_in_one_conferencia_are_one_transferencia(casa, ana):
    before = await ledger(casa, ana)
    seen = await both(casa, ana)
    one = await the_only(casa, ana)
    assert told_as(one) == SENT and (one["entry"]["counterparty"], one["description"], one["entry"]["person"]) == ("Bruno", "Transferência entre contas", "Ana")
    assert came(seen) == ["added", "added"] and len(set(numbers(seen))) == 1 and seen["conferencia"]["added"] == 1
    assert (seen["conferencia"]["step"], seen["questions"], casa.llm.settled) == ("finished", [], []) and await totals(ana) == ZERO
    await undo(ana, seen)
    assert count(casa) == 0 and (await ledger(casa, ana))["painel"] == before["painel"]


@pytest.mark.parametrize("turned", [False, True])
async def test_the_other_side_in_a_later_conferencia_completes_it(casa, ana, turned):
    first, second = await one_by_one(casa, ana, then=(("04", *FROM_ANA[1:]),), turned=turned)
    assert told_as(await the_only(casa, ana)) == SENT and numbers(first) == numbers(second)
    assert first["conferencia"]["step"] == second["conferencia"]["step"] == "finished" and await totals(ana) == ZERO
    await undo(ana, second)
    assert count(casa) == 1 and came(await page(ana, seen_as(first))) == ["added"]
    await undo(ana, first)
    assert count(casa) == 0


@pytest.mark.parametrize("turned", [False, True])
async def test_undoing_the_first_leaves_the_side_of_the_second(casa, ana, turned):
    """As if the first extrato had never been sent: with two contas of Bruno nobody would know which it was."""
    await savings(ana)
    await conta(ana, name="Inter da Ana", bank="Inter", agency="", number="9-9", holders=["Ana Prado Lima"])
    first, second = await one_by_one(casa, ana, turned=turned)
    assert told_as(await the_only(casa, ana)) == SENT
    await undo(ana, first)
    one = await the_only(casa, ana)
    assert (one["conta"], one["to_conta"]) == (("Nubank da Ana", None) if turned else (None, "Lua do Bruno"))
    await undo(ana, second)
    assert count(casa) == 0


async def test_a_ted_on_friday_that_arrives_on_monday_is_one(casa, ana):
    await both(casa, ana, [("06", "-500.00", "TED ENVIADA - BRUNO LIMA", "o")], [("09", "500.00", "TED RECEBIDA - ANA PRADO LIMA", "i")])
    assert told_as(await the_only(casa, ana)) == ("transfer", "500,00", "2026-11-06", "Nubank da Ana", "Lua do Bruno")


async def test_two_days_later_it_is_another_one(casa, ana):
    seen = await both(casa, ana, [TO_BRUNO], [("06", *FROM_ANA[1:])])
    assert count(casa) == 2 and seen["questions"] == [] and await totals(ana) == ZERO


async def test_two_of_the_same_amount_on_one_day_are_two(casa, ana):
    seen = await both(casa, ana, [TO_BRUNO, TO_BRUNO], [FROM_ANA, FROM_ANA])
    assert count(casa) == 2 and seen["conferencia"]["added"] == 2 and seen["questions"] == []
    for number in set(numbers(seen)):
        assert told_as(await entry(ana, number)) == SENT and numbers(seen).count(number) == 2


async def test_three_contas_with_the_same_amount(casa, ana):
    """Ana to Bruno, and Bruno to his poupança, on one day."""
    await savings(ana)
    await give(casa, ana, TO_BRUNO, key="a")
    await give(casa, ana, FROM_ANA, ("03", "-500.00", "Pix enviado - BRUNO LIMA", "p"), key="b", **LUA)
    seen = await begin(casa, ana, await give(casa, ana, ("03", "500.00", "Pix recebido - BRUNO LIMA", "s"), key="c", **SOL, kind="SAVINGS"))
    went = [told_as(await entry(ana, number))[3:] for number in sorted(set(numbers(seen)))]
    assert sorted(went) == [("Lua do Bruno", "Poupança do Bruno"), ("Nubank da Ana", "Lua do Bruno")]
    assert seen["questions"] == [] and count(casa) == 2


async def test_when_it_may_have_reached_two_contas_one_question_settles_all(casa, ana):
    await savings(ana)
    await give(casa, ana, ("03", "-500.00", "PIX ENVIADO", "o"), key="a")
    await give(casa, ana, ("03", "500.00", "PIX RECEBIDO", "i"), key="b", **LUA)
    casa.llm.settles = [lambda there: [is_new(m, "Loja Lua", "Casa", kind="income") for m in there.values()]] * 2
    seen = await begin(casa, ana, await give(casa, ana, ("03", "500.00", "PIX RECEBIDO", "s"), key="c", **SOL, kind="SAVINGS"))
    [question] = seen["questions"]
    assert question["said"] == "Pix de R$ 500,00, em 03/11. Foi para qual conta de vocês?" and count(casa) == 0
    done = await tap(ana, question, code(question, "Lua do Bruno"))
    seen = await page(ana, seen_as(seen))
    assert told_as(await the_only(casa, ana)) == SENT and came(seen).count("waits") == 1
    assert done["conferencia"]["asks"]["said"].endswith("Veio de qual conta de vocês?")  # the one that is left


OUT_OF_ONE = ("04", "-500.00", "PIX ENVIADO", "o")  # and the bank does not say to whom
INTER = {"bank": "0077", "org": "BANCO INTER", "agency": "", "number": "9-9"}


async def inter(phone) -> None:
    await conta(phone, name="Inter da Ana", bank="Inter", agency="", number="9-9", holders=["Ana Prado Lima"])


@pytest.mark.parametrize("how", ["together", "turned"])
async def test_what_may_have_come_from_a_conta_without_an_extrato_is_asked_about(casa, ana, how):
    """What Bruno got a day later is of Ana, who has another conta, and nobody sent the extrato of that one."""
    await inter(ana)
    into = ("05", *FROM_ANA[1:])
    if how == "together":
        seen = await both(casa, ana, [OUT_OF_ONE], [into])
    else:
        _, seen = await one_by_one(casa, ana, [OUT_OF_ONE], [into], turned=True)
    [question] = seen["questions"]
    await tap(ana, question, code(question, "Lua do Bruno"))
    one = await the_only(casa, ana)
    assert told_as(one) == ("transfer", "500,00", "2026-11-04", "Nubank da Ana", "Lua do Bruno") and await totals(ana) == ZERO


async def test_and_the_extrato_of_that_one_decides(casa, ana):
    await inter(ana)
    into = ("05", *FROM_ANA[1:])
    await give(casa, ana, OUT_OF_ONE, key="a")
    await give(casa, ana, into, key="b", **LUA)
    seen = await begin(casa, ana, await give(casa, ana, ("20", "-1.00", "SAQUE 24H", "s"), key="c", **INTER))
    assert seen["questions"] == [] and count(casa) == 2


async def test_on_one_day_or_with_no_other_conta_nobody_is_asked(casa, ana):
    seen = await both(casa, ana, [OUT_OF_ONE], [("05", *FROM_ANA[1:])])
    assert seen["questions"] == [] and count(casa) == 1
    await inter(ana)
    seen = await both(casa, ana, [("11", *OUT_OF_ONE[1:3], "p")], [("11", *FROM_ANA[1:3], "q")], key="2")
    assert seen["questions"] == [] and count(casa) == 2


async def test_what_is_somebody_elses_is_no_side(casa, ana):
    """The same 80 left Ana's conta for Ronalda, and reached Bruno's from Bia."""
    casa.llm.settles = [says(RONALDA_SOUZA=lambda m: is_new(m, "Ronalda", "Casa"), BIA_LUZ=lambda m: is_new(m, "Bia Luz", None, kind="income"))]
    await tell(casa, "2026-10-02", "80", "Ronalda", category="Casa", method="pix")
    await both(casa, ana, [("03", "-80.00", "Pix enviado - RONALDA SOUZA", "o")], [("03", "80.00", "Pix recebido - BIA LUZ", "i")])
    assert await totals(ana) == {"spending": "80,00", "income": "80,00"}


async def test_the_same_extrato_again_adds_nothing(casa, ana):
    await both(casa, ana)
    seen = await both(casa, ana, key="again")
    assert came(seen) == ["right", "right"] and count(casa) == 1


# --- what people had told ------------------------------------------------------------------------------------------------


async def a_gasto(casa, **more) -> int:
    return await tell(casa, "2026-11-03", "500", "Bruno", **{"method": "pix", "category": "Outros", "filled": True} | more)


@pytest.mark.parametrize("how", ["together", "one by one", "turned", "only one side"])
async def test_a_gasto_becomes_a_transferencia_and_undoing_gives_it_back(casa, ana, how):
    told = await a_gasto(casa)
    casa.store.correct(told, {"notes": "para o presente"})
    before = await ledger(casa, ana)
    assert before["painel"][1]["spending"] == "500,00"
    if how == "together":
        done = [await both(casa, ana)]
    elif how == "only one side":
        done = [await begin(casa, ana, await give(casa, ana, TO_BRUNO))]
    else:
        done = await one_by_one(casa, ana, turned=how == "turned")
    seen = await page(ana, seen_as(done[0]))
    one = await the_only(casa, ana)
    assert one["entry"]["number"] == told and told_as(one) == SENT and one["entry"]["category"] is None
    assert (one["description"], one["notes"], one["entry"]["counterparty"]) == ("Almoço", "para o presente", "Bruno")
    assert set(came(seen)) == {"corrected"} and seen["conferencia"]["corrected"] == 1 and seen["movimentos"][0]["was"] == {"amount": None, "date": None, "kind": "expense"}
    assert await totals(ana) == ZERO and seen["questions"] == [] and casa.llm.settled == []
    assert before["painel"][1]["people"] and (await figures(ana))["people"] == []
    for each in reversed(done):
        await undo(ana, each)
    assert await ledger(casa, ana) == before


async def test_a_receita_becomes_one_too(casa, ana, bruno):
    told = await tell(casa, "2026-11-03", "500", "Ana", kind="income", category=None, method="pix")
    await change(casa, bruno, told, person=2)
    before = await ledger(casa, ana)
    seen = await both(casa, ana)
    one = await the_only(casa, ana)
    assert told_as(one) == SENT and (one["entry"]["counterparty"], one["entry"]["person"], one["description"]) == ("Bruno", "Ana", "Almoço")
    assert seen["conferencia"]["corrected"] == 1 and await totals(ana) == ZERO
    await undo(ana, seen)
    assert await ledger(casa, ana) == before


async def twice_told(casa, phone) -> tuple[int, int]:
    first = await a_gasto(casa)
    second = await tell(casa, "2026-11-03", "500", "Ana", kind="income", category=None, method="pix")
    await change(casa, phone, second, person=2)
    return first, second


@pytest.mark.parametrize("how", ["together", "one by one"])
async def test_when_both_told_it_a_person_says_that_one_goes(casa, ana, bruno, how):
    first, second = await twice_told(casa, ana)
    before = await ledger(casa, ana)
    done = [await both(casa, ana)] if how == "together" else await one_by_one(casa, ana)
    if how == "one by one":  # Ana's extrato alone has what both told already
        seen = await page(ana, seen_as(done[0]))
    else:
        seen = done[0]
    [question] = seen["questions"]
    assert question["said"].endswith("Parece que esta transferência interna foi contada duas vezes: Bruno, R$ 500,00, 03/11 e Ana, R$ 500,00, 03/11. É a mesma?")
    assert labels(question) == ["É, exclua uma", "Não, são duas"] and question["by_tap"] and count(casa) == 2
    assert (await ana.post(f"/api/conferencias/doubts/{question['id']}/write", json={"text": "é"})).status_code == 422
    await tap(bruno, question, "same")
    assert told_as(await the_only(casa, ana)) == SENT and (await the_only(casa, ana))["entry"]["number"] == first
    assert await totals(ana) == ZERO and (await page(ana, seen_as(seen)))["questions"] == []
    gone = await entry(ana, second)
    assert [one["done"] for one in gone["history"]][-1] == "excluído" and gone["history"][-1]["person"] == "Bruno"
    for each in reversed(done):
        await undo(ana, each)
    assert await ledger(casa, ana) == before


async def test_when_they_are_two_both_stay(casa, ana):
    await twice_told(casa, ana)
    seen = await both(casa, ana)
    done = await tap(ana, seen["questions"][0], "other")
    assert count(casa) == 2 and done["conferencia"]["step"] == "finished"


async def test_a_transferencia_told_without_contas_or_with_the_wrong_one(casa, ana):
    saved = await savings(ana)
    without = await tell(casa, "2026-11-03", "500", "Bruno", kind="transfer", category=None, method="pix")
    wrong = await tell(casa, "2026-11-05", "300", "Bruno", kind="transfer", category=None, method="pix", conta=1, to_conta=saved)
    before = await ledger(casa, ana)
    seen = await both(casa, ana, [TO_BRUNO, ("05", "-300.00", TO_BRUNO[2], "p")], [FROM_ANA, ("05", "300.00", FROM_ANA[2], "q")])
    assert told_as(await entry(ana, without)) == SENT and count(casa) == 2
    assert told_as(await entry(ana, wrong))[3:] == ("Nubank da Ana", "Lua do Bruno") and seen["questions"] == []
    await undo(ana, seen)
    assert await ledger(casa, ana) == before


async def test_what_was_told_with_that_amount_for_something_else(casa, ana):
    """The bank says Bruno, and somebody told a dentist: people say whether it is the same."""
    told = await tell(casa, "2026-11-03", "500", "Dentista Luz", method="pix", category="Saúde")
    seen = await begin(casa, ana, await give(casa, ana, TO_BRUNO))
    [question] = seen["questions"]
    assert "É o mesmo que Dentista Luz, R$ 500,00, 03/11" in question["said"]
    await tap(ana, question, "other")
    assert count(casa) == 2 and (await entry(ana, told))["entry"]["kind"] == "expense" and (await page(ana, seen_as(seen)))["questions"] == []
    assert await totals(ana) == {"spending": "500,00", "income": "0,00"}


async def test_what_was_paid_with_a_cartao_or_in_cash_is_not_it(casa, ana):
    for method in ("credit_card", "cash", "debit_card"):
        await tell(casa, "2026-11-03", "500", "Loja Azul", method=method, category="Casa")
    seen = await both(casa, ana)
    assert count(casa) == 4 and seen["questions"] == [] and (await totals(ana))["spending"] == "1.500,00"


async def test_told_while_it_waits_or_excluded_since(casa, ana):
    seen = await both(casa, ana)
    await excluded(casa.store, numbers(seen)[0])
    again = await both(casa, ana, key="again")
    assert came(again) == ["out", "out"] and count(casa) == 0


# --- one side ----------------------------------------------------------------------------------------------------------------


async def test_with_one_side_the_name_decides(casa, ana):
    seen = await begin(casa, ana, await give(casa, ana, TO_BRUNO))
    assert told_as(await the_only(casa, ana)) == SENT and seen["questions"] == [] and casa.llm.settled == []


async def test_of_somebody_with_two_contas_the_other_side_is_empty_until_its_extrato_arrives(casa, ana):
    await savings(ana)
    first = await begin(casa, ana, await give(casa, ana, TO_BRUNO))
    one = await the_only(casa, ana)
    assert (one["conta"], one["to_conta"], one["entry"]["counterparty"]) == ("Nubank da Ana", None, "Bruno") and first["questions"] == []
    seen = await begin(casa, ana, await give(casa, ana, FROM_ANA, key="2", **SOL, kind="SAVINGS"))
    assert told_as(await the_only(casa, ana))[3:] == ("Nubank da Ana", "Poupança do Bruno") and came(seen) == ["right"]
    await undo(ana, seen)
    assert (await the_only(casa, ana))["to_conta"] is None


async def test_the_bank_may_say_at_which_bank_it_is(casa, ana):
    await savings(ana)
    await begin(casa, ana, await give(casa, ana, ("03", "-500.00", "Pix enviado - Bruno Lima - •••.123.456-•• - BANCO SOL (0888) Agência: 22 Conta: 4455-6", "o")))
    assert (await the_only(casa, ana))["to_conta"] == "Poupança do Bruno"


async def test_a_conta_whose_extrato_does_not_have_it_is_not_the_one(casa, ana):
    casa.llm.settles = [lambda there: [is_new(m, "Padaria Real", "Lanches") for m in there.values()]]
    await both(casa, ana, [TO_BRUNO], [NOTHING])
    assert (await entry(ana, casa.db.value("SELECT id FROM transactions WHERE kind = 'transfer'")))["to_conta"] is None


async def test_the_guess_of_one_conta_gives_way_to_the_extrato_of_another(casa, ana):
    await begin(casa, ana, await give(casa, ana, TO_BRUNO))
    assert (await the_only(casa, ana))["to_conta"] == "Lua do Bruno"
    await savings(ana)
    await begin(casa, ana, await give(casa, ana, FROM_ANA, key="2", **SOL, kind="SAVINGS"))
    assert (await the_only(casa, ana))["to_conta"] == "Poupança do Bruno"


async def test_to_oneself_at_a_bank_that_nobody_registered(casa, ana):
    seen = await begin(casa, ana, await give(casa, ana, ("03", "-500.00", "Pix enviado - ANA PRADO LIMA", "o"), ("04", "-70.00", "MOBILEPAG TIT 1234", "p")))
    for number in numbers(seen):
        one = await entry(ana, number)
        assert (one["entry"]["kind"], one["conta"], one["to_conta"]) == ("transfer", "Nubank da Ana", None)
    assert seen["questions"] == [] and await totals(ana) == ZERO


async def test_a_joint_conta_belongs_to_two(casa, ana):
    await conta(ana, name="Conta da casa", bank="Banco Sol", agency="22", number="4455-6", owners=[1, 2], holders=["Ana Prado Lima", "Bruno Lima"])
    await begin(casa, ana, await give(casa, ana, TO_BRUNO))
    assert (await the_only(casa, ana))["to_conta"] is None  # his, or the one of both
    await begin(casa, ana, await give(casa, ana, FROM_ANA, key="2", **SOL))
    one = await the_only(casa, ana)
    assert (one["to_conta"], one["entry"]["person"]) == ("Conta da casa", "Ana")


async def test_a_relative_without_a_conta_is_asked_about(casa, ana):
    casa.llm.settles = [lambda there: [{"movimento": m, "result": "doubt", "why": "what_for", "counterparty": "Carla Prado Lima"} for m in there.values()]]
    seen = await begin(casa, ana, await give(casa, ana, ("03", "-500.00", "Pix enviado - CARLA PRADO LIMA", "o")))
    [question] = seen["questions"]
    assert question["said"].endswith("para Carla Prado Lima, em 03/11. Foi de quê?") and count(casa) == 0


@pytest.mark.parametrize("text", ["PIX TRANSF BRUNO L03/11", "Pix enviado - BRUNO LIMA SOUZA"])
async def test_a_name_that_may_be_somebody_elses_is_asked_about_once(casa, ana, text):
    seen = await begin(casa, ana, await give(casa, ana, ("03", "-500.00", text, "o")))
    [question] = seen["questions"]
    assert question["said"] == "Pix de R$ 500,00, em 03/11. Foi para qual conta de vocês?"
    await tap(ana, question, code(question, "Lua do Bruno"))
    assert told_as(await the_only(casa, ana)) == SENT
    seen = await begin(casa, ana, await give(casa, ana, ("20", "-80.00", text, "p"), key="2"))
    assert came(seen) == ["added"] and await totals(ana) == ZERO


async def test_and_one_that_was_somebody_elses_is_so_the_next_time(casa, ana):
    text = "PIX TRANSF BRUNO L03/11"
    [question] = (seen := await begin(casa, ana, await give(casa, ana, ("03", "-500.00", text, "o"))))["questions"]
    question = (await tap(ana, question, "other"))["conferencia"]["asks"]
    await tap(ana, question, code(question, "Casa"))
    assert (await page(ana, seen_as(seen)))["conferencia"]["step"] == "finished"
    seen = await begin(casa, ana, await give(casa, ana, ("20", "-80.00", text, "p"), key="2"))
    assert came(seen) == ["added"] and (await totals(ana))["spending"] == "580,00"


async def test_somebody_the_casa_pays_with_the_beginning_of_that_name(casa, ana):
    """Ana Prado is the hairdresser, and Ana's bank writes her own name whole."""
    await tell(casa, "2026-10-03", "90", "Ana Prado", category="Casa", method="pix")
    seen = await begin(casa, ana, await give(casa, ana, ("03", "-90.00", "Pix enviado - ANA PRADO", "o")))
    assert len(seen["questions"]) == 1 and count(casa) == 1


async def test_a_doubt_on_one_side_is_settled_by_the_extrato_of_the_other(casa, ana):
    first = await begin(casa, ana, await give(casa, ana, ("03", "-500.00", "PIX TRANSF BRUNO L03/11", "o")))
    assert len(first["questions"]) == 1
    second = await give(casa, ana, FROM_ANA, key="2", **LUA)
    second = await page(ana, second)
    assert second["conferencia"]["step"] == "finished" and second["questions"] == [] and told_as(await the_only(casa, ana)) == SENT


async def test_a_gasto_with_somebody_of_the_casa_and_a_bank_that_names_nobody(casa, ana):
    told = await a_gasto(casa)
    seen = await begin(casa, ana, await give(casa, ana, ("03", "-500.00", "PIX ENVIADO", "o")))
    [question] = seen["questions"]
    await tap(ana, question, code(question, "Lua do Bruno"))
    one = await the_only(casa, ana)
    assert one["entry"]["number"] == told and told_as(one) == SENT and await totals(ana) == ZERO


async def test_an_allowance_is_a_transferencia_and_what_a_child_spends_is_spending(casa, ana):
    await conta(ana, name="Conta do Carlos", bank="Banco Sol", agency="22", number="4455-6", owners=[1], holders=["Carlos Prado"])
    casa.llm.settles = [says(PAPELARIA_SOL=lambda m: is_new(m, "Papelaria Sol", "Educação"))]
    await give(casa, ana, ("03", "-100.00", "Pix enviado - CARLOS PRADO", "o"), key="a")
    seen = await begin(casa, ana, await give(casa, ana, ("03", "100.00", "Pix recebido - ANA PRADO LIMA", "i"), ("05", "-20.00", "Compra no débito - PAPELARIA SOL", "p"), key="b", **SOL))
    one = await entry(ana, numbers(seen)[0])
    assert told_as(one) == ("transfer", "100,00", "2026-11-03", "Nubank da Ana", "Conta do Carlos") and one["entry"]["counterparty"] == "Conta do Carlos"
    assert await totals(ana) == {"spending": "20,00", "income": "0,00"}


async def test_what_the_casa_expects_every_month_stays_a_gasto(casa, ana):
    await go_to(casa, "2026-11-02")
    ana = await casa.logged_in("Ana")
    await make(ana, RENT | {"name": "Mesada", "counterparty": "Bruno Lima", "amount": "500,00", "day": 3}, month="2026-11")
    await go_to(casa, "2026-12-01")
    seen = await both(casa, ana)
    assert [one[:2] for one in await expected(ana, "2026-11")] == [("Mesada", "confirmed")] and count(casa) == 1
    assert seen["questions"] == [] and await totals(ana) == {"spending": "500,00", "income": "0,00"} and len(set(numbers(seen))) == 1


# --- cash -----------------------------------------------------------------------------------------------------------------------


@pytest.mark.parametrize(("text", "amount", "what"), [
    ("SAQUE 24H 0321", "-200.00", "Saque"), ("SAQUE DINHEIRO BANCO 24H", "-200.00", "Saque"), ("Pix Saque enviado - MERCADO LUA", "-200.00", "Saque"),
    ("DEPOSITO EM DINHEIRO", "200.00", "Depósito em dinheiro"),
])  # fmt: skip
async def test_a_withdrawal_is_a_transferencia_to_cash(casa, ana, text, amount, what):
    in_cash = await tell(casa, "2026-11-05", "200", "Feira", method="cash", category="Mercado")
    seen = await begin(casa, ana, await give(casa, ana, ("05", amount, text, "x")))
    one = await entry(ana, numbers(seen)[0])
    assert (one["entry"]["kind"], one["entry"]["counterparty"], one["description"], one["method_code"]) == ("transfer", "Dinheiro", what, "cash")
    assert (one["conta"], one["to_conta"]) == (("Nubank da Ana", None) if amount[0] == "-" else (None, "Nubank da Ana"))
    assert numbers(seen) != [in_cash] and count(casa) == 2 and seen["questions"] == [] and await totals(ana) == {"spending": "200,00", "income": "0,00"}


@pytest.mark.parametrize("told", [{"kind": "transfer", "party": "Dinheiro", "category": None, "method": "cash"}, {"party": "Saque", "method": "other", "category": "Outros"}])
async def test_one_that_was_told(casa, ana, told):
    number = await tell(casa, "2026-11-05", "200", **told)
    before = await ledger(casa, ana)
    seen = await begin(casa, ana, await give(casa, ana, ("05", "-200.00", "SAQUE 24H", "x")))
    assert numbers(seen) == [number] and count(casa) == 1 and await totals(ana) == ZERO
    await undo(ana, seen)
    assert await ledger(casa, ana) == before


# --- investments --------------------------------------------------------------------------------------------------------------------


async def test_money_for_an_investment_goes_to_the_conta_at_that_bank(casa, ana):
    await conta(ana, name="Caixinha", number="99999-1", kind="investment", holders=["Ana Prado Lima"])
    seen = await begin(casa, ana, await give(casa, ana, ("05", "-300.00", "Aplicação RDB", "a"), ("09", "50.00", "Resgate RDB", "b")))
    went = [(one["description"], one["conta"], one["to_conta"]) for one in [await entry(ana, number) for number in numbers(seen)]]
    assert went == [("Aplicação", "Nubank da Ana", "Caixinha"), ("Resgate", "Caixinha", "Nubank da Ana")] and await totals(ana) == ZERO
    there = await begin(casa, ana, await give(casa, ana, ("05", "300.00", "Aplicação", "c"), ("09", "-50.00", "Resgate", "d"), number="99999-1", key="2"))
    assert numbers(there) == numbers(seen) and count(casa) == 2


async def test_an_automatic_investment_is_in_no_total_and_asks_nothing(casa, ana):
    rows = [(f"{day:02}", f"{sign}100.00", text, f"{day}{sign}") for day in range(1, 25) for sign, text in (("-", "APLIC AUT MAIS"), ("", "RESG AUT MAIS"))]
    seen = await begin(casa, ana, await give(casa, ana, *rows))
    assert count(casa) == 48 and seen["questions"] == [] and all(one["invested"] for one in seen["movimentos"]) and await totals(ana) == ZERO


async def test_both_sides_of_money_for_a_meta(casa, ana):
    await conta(ana, name="Poupança da Ana", bank="Banco Sol", agency="22", number="4455-6", kind="savings", holders=["Ana Prado Lima"])
    await moved(ana, await create(ana), "300,00", date="2026-11-05")
    before = await the(ana)
    await give(casa, ana, ("05", "-300.00", "Pix enviado - ANA PRADO LIMA", "a"), key="a")
    seen = await begin(casa, ana, await give(casa, ana, ("05", "300.00", "PIX RECEBIDO", "b"), key="b", **SOL, kind="SAVINGS"))
    assert [one["saving"]["name"] for one in seen["movimentos"]] == ["Viagem", "Viagem"] and count(casa) == 0 and await the(ana) == before


# --- as real banks write it -------------------------------------------------------------------------------------------------


@pytest.fixture
async def long(casa):
    """Ana, with a long name, and her conta at Nubank."""
    phone = await casa.logged_in("Ana")
    await conta(phone, holders=["Ana Torres da Silva Souza"])
    return phone


def WORK(there: dict) -> list[dict]:
    return [is_new(m, "Horizonte Azul", None, kind="income", description="Salário") for m in there.values()]


async def test_a_salary_in_the_holders_own_name_is_a_receita(casa, long):
    """The bank does not say who paid, so no model is asked."""
    await conta(long, name="Poupança da Ana", bank="Banco Sol", agency="22", number="4455-6", kind="savings", holders=["Ana Torres da Silva Souza"])
    seen = await begin(casa, long, await give(casa, long, ("05", "4200.00", "Proventos TED - 237 3739 00012345678909 ANA SOUZA", "a")))
    one = (await the_only(casa, long))["entry"]
    assert (one["kind"], one["counterparty"]) == ("income", "Salário") and casa.llm.settled == []
    assert seen["questions"] == [] and (await totals(long))["income"] == "4.200,00"


async def test_a_salary_in_ones_own_name_that_was_told_is_not_added_again(casa, long):
    told = await tell(casa, "2026-11-04", "4150", "Horizonte Azul", kind="income", category=None, method="ted")
    await begin(casa, long, await give(casa, long, ("05", "4200.00", "Proventos TED - 237 3739 00012345678909 ANA SOUZA", "a")))
    assert (await the_only(casa, long))["entry"]["number"] == told and count(casa) == 1


@pytest.mark.parametrize("contas", [1, 2])
async def test_a_salary_that_was_told(casa, long, contas):
    """With a poupança of hers it may have come from there."""
    if contas == 2:
        await conta(long, name="Poupança da Ana", bank="Banco Sol", agency="22", number="4455-6", kind="savings", holders=["Ana Torres da Silva Souza"])
    told = await tell(casa, "2026-11-05", "4200", "Horizonte Azul", kind="income", category=None, method="ted")
    seen = await begin(casa, long, await give(casa, long, ("05", "4200.00", "TED RECEBIDA ANA T S SOUZA", "a")))
    if contas == 2:
        [question] = seen["questions"]
        await tap(long, question, f"same:{told}")
    assert (await the_only(casa, long))["entry"]["kind"] == "income" and (await totals(long))["income"] == "4.200,00"


async def test_money_in_ones_own_name_from_no_conta_that_is_here_is_asked_about(casa, long):
    """An employer may write that name too. What went out in it went to herself."""
    seen = await begin(casa, long, await give(casa, long, ("05", "4200.00", "TED RECEBIDA ANA T S SOUZA", "a"), ("06", "-50.00", "Pix enviado - ANA T SILVA SO", "b")))
    [question] = seen["questions"]
    assert question["said"].endswith("Veio de qual conta de vocês?") and count(casa) == 1
    await tap(long, question, code(question, "Outra conta nossa"))
    later = await begin(casa, long, await give(casa, long, ("25", "4200.00", "TED RECEBIDA ANA T S SOUZA", "c"), key="2"))
    assert came(later) == ["added"] and later["questions"] == [] and await totals(long) == ZERO


async def test_the_salary_that_goes_on_to_another_conta(casa, long):
    """The bank of the salary has it as money for herself, on its own extrato."""
    await conta(long, name="Sol da Ana", bank="Banco Sol", agency="22", number="4455-6", holders=["Ana Torres da Silva Souza"])
    casa.llm.settles = [WORK]
    await give(casa, long, ("05", "4200.00", "Proventos TED - 237 3739 00012345678909 ANA SOUZA", "a"), ("06", "-4200.00", "TED ENVIADA ANA T SILVA SOUZA", "b"), key="a", **SOL)
    seen = await begin(casa, long, await give(casa, long, ("06", "4200.00", "TED SALARIO ANA T SILVA SOUZA", "c"), key="b"))
    went = await entry(long, next(one["entry"]["number"] for one in seen["movimentos"] if one["entry"]["kind"] == "transfer"))
    assert (went["conta"], went["to_conta"]) == ("Sol da Ana", "Nubank da Ana") and seen["questions"] == [] and count(casa) == 2
    assert await totals(long) == {"spending": "0,00", "income": "4.200,00"}


async def test_the_code_of_the_bank_says_which_conta_it_is(casa, long):
    for name, bank, number in (("XP da Ana", "XP", "1-1"), ("Sol da Ana", "Banco Sol", "4455-6")):
        await conta(long, name=name, bank=bank, agency="", number=number, holders=["Ana Torres da Silva Souza"])
    await begin(casa, long, await give(casa, long, ("05", "-900.00", "TED - 102 0001 00012345678909 ANA T SILVA SO", "a")))
    assert (await the_only(casa, long))["to_conta"] == "XP da Ana"


async def test_the_company_of_somebody_is_asked_about_until_its_conta_is_here(casa, long):
    text = "Pix - Recebido - 11222333000181 ANA TORRES SOUZA"
    await conta(long, name="Sol da Ana", bank="Banco Sol", agency="22", number="4455-6", holders=["Ana Torres da Silva Souza"])
    seen = await begin(casa, long, await give(casa, long, ("05", "900.00", text, "a")))
    [question] = seen["questions"]
    assert question["said"].endswith("Veio de qual conta de vocês?") and count(casa) == 0
    await conta(long, name="Conta da loja", bank="Banco Lua", agency="", number="777-1", holders=["Ana Torres Consultoria"])
    there = await begin(casa, long, await give(casa, long, ("05", "-900.00", "Pix enviado - ANA TORRES DA SILVA SOUZA", "b"), key="2", **LUA))
    assert there["questions"] == [] and (await the_only(casa, long))["conta"] == "Conta da loja" and (await page(long, seen_as(seen)))["questions"] == []


async def test_a_pix_on_saturday_that_one_of_the_banks_enters_on_monday(casa, ana):
    seen = await both(casa, ana, [("09", *TO_BRUNO[1:])], [("07", *FROM_ANA[1:])])
    assert told_as(await the_only(casa, ana))[2:] == ("2026-11-09", "Nubank da Ana", "Lua do Bruno") and seen["questions"] == []


@pytest.mark.parametrize("rows", [
    (("05", "-310.00", "Pix - Agendamento", "a"), ("05", "310.00", "Pix - Rejeitado - QR CODE REJEITADO", "b")),
    (("05", "300.00", "Pix - Recebido - BIA LUZ", "a"), ("06", "-300.00", "Pix-Recebimento devolvido - BIA LUZ", "b")),
    (("05", "-45.00", "Compra com Cartão - SABOR MINEIRO", "a"), ("05", "45.00", "Estorno de Débito", "b")),
])  # fmt: skip
async def test_what_the_bank_took_back_never_happened(casa, ana, rows):
    before = await ledger(casa, ana)
    seen = await begin(casa, ana, await give(casa, ana, *rows))
    assert came(seen) == ["out", "out"] and seen["questions"] == [] and count(casa) == 0 and casa.llm.settled == []
    assert came(await begin(casa, ana, await give(casa, ana, *rows, key="2"))) == ["out", "out"]
    await undo(ana, seen)
    assert await ledger(casa, ana) == before


async def test_and_when_it_may_be_of_two_people_say(casa, ana):
    casa.llm.settles = [says(SABOR_MINEIRO=lambda m: is_new(m, "Sabor Mineiro", "Restaurantes"), LOJA_LUA=lambda m: is_new(m, "Loja Lua", "Casa"))]
    rows = (("05", "-45.00", "Compra com Cartão - SABOR MINEIRO", "a"), ("05", "-45.00", "Compra com Cartão - LOJA LUA", "b"), ("05", "45.00", "Estorno de Débito", "c"))
    seen = await begin(casa, ana, await give(casa, ana, *rows))
    assert came(seen) == ["added", "added", "waits"] and len(seen["questions"]) == 1


async def test_a_purchase_of_another_day_that_a_shop_gives_back_is_money_back(casa, ana):
    casa.llm.settles = [lambda there: [is_new(m, "Sabor Mineiro", "Restaurantes", kind="refund") for m in there.values()]]
    seen = await begin(casa, ana, await give(casa, ana, ("16", "38.90", "ESTORNO COMPRA CARTAO DEB MC SABOR MINEIRO REST", "a"), ("17", "12.00", "Estorno de Débito", "b")))
    assert came(seen) == ["added", "waits"] and (await entry(ana, numbers(seen)[0]))["entry"]["kind"] == "refund"


async def test_what_an_automatic_investment_yields(casa, ana):
    seen = await begin(casa, ana, await give(casa, ana, ("05", "0.01", "Remuneracao aplicacao automatica", "a"), ("06", "0.02", "Remuneracao aplicacao automatica", "b"), ("06", "-80.00", "BB Rende Fácil - Rende Facil", "c")))
    kinds = [(await entry(ana, number))["entry"]["kind"] for number in numbers(seen)]
    assert kinds == ["income", "income", "transfer"] and count(casa) == 2 and (await totals(ana))["income"] == "0,03"


async def test_a_tarifa_is_not_the_other_side_of_what_the_same_extrato_has_as_invested(casa, ana):
    """The bank takes out of the investment what the tarifa needs, on the same day: two movimentos of one amount, both of the bank."""
    casa.llm.settles = [lambda there: [is_new(m, "Nubank", "Contas") for m in there.values()]]
    seen = await begin(casa, ana, await give(casa, ana, ("25", "34.90", "BB Rende Fácil - Rende Facil", "a"), ("25", "-34.90", "Tarifa Pacote de Serviços", "b")))
    assert came(seen) == ["added", "added"] and seen["questions"] == []
    assert await totals(ana) == {"spending": "34,90", "income": "0,00"}


async def test_two_told_it_and_the_bank_writes_half_a_name(casa, ana):
    """People say first which conta it was, and then that it was told twice."""
    first, _ = await twice_told(casa, ana)
    before = await ledger(casa, ana)
    seen = await begin(casa, ana, await give(casa, ana, ("03", "-500.00", "PIX TRANSF BRUNO L03/11", "o")))
    done = await tap(ana, seen["questions"][0], code(seen["questions"][0], "Lua do Bruno"))
    question = done["conferencia"]["asks"]
    assert labels(question) == ["É, exclua uma", "Não, são duas"]
    await tap(ana, question, "same")
    one = await the_only(casa, ana)
    assert one["entry"]["number"] == first and told_as(one) == SENT and (await page(ana, seen_as(seen)))["conferencia"]["step"] == "finished"
    await undo(ana, seen)
    assert await ledger(casa, ana) == before


async def test_undoing_the_one_in_which_they_said_so_leaves_one(casa, ana):
    """The extrato of Ana came after Bruno's was asked about, and has the same transferência."""
    first, second = await twice_told(casa, ana)
    before = await ledger(casa, ana)
    his = await begin(casa, ana, await give(casa, ana, FROM_ANA, key="1", **LUA))
    await tap(ana, his["questions"][0], "same")
    hers = await begin(casa, ana, await give(casa, ana, TO_BRUNO, key="2"))
    await undo(ana, his)
    assert count(casa) == 1 and (await the_only(casa, ana))["entry"]["number"] == first and came(await page(ana, seen_as(hers))) != ["waits"]
    await undo(ana, hers)
    assert await ledger(casa, ana) == before


async def test_an_answer_finds_the_side_that_another_extrato_has(casa, ana):
    """Two may be it, a day apart. The conta that a person says has one."""
    await conta(ana, name="Inter da Ana", bank="Banco Sol", agency="22", number="4455-6", holders=["Ana Prado Lima"])
    first = await begin(casa, ana, await give(casa, ana, TO_BRUNO))
    second = await begin(casa, ana, await give(casa, ana, TO_BRUNO, key="2", **SOL))
    assert count(casa) == 2
    seen = await begin(casa, ana, await give(casa, ana, FROM_ANA, key="3", **LUA))
    [question] = seen["questions"]
    await tap(ana, question, code(question, "Inter da Ana"))
    assert count(casa) == 2 and numbers(await page(ana, seen_as(seen))) == numbers(second) != numbers(first)
    assert (await entry(ana, numbers(second)[0]))["to_conta"] == "Lua do Bruno"


@pytest.mark.parametrize("turned", [False, True])
async def test_a_purchase_is_no_side_of_what_people_said_with_both_contas(casa, ana, turned):
    """The other side was not sent: a purchase of that amount, on that day and that conta, is not taken for it."""
    told = await tell(casa, "2026-11-03", "500", "Bruno", kind="transfer", category=None, method="pix", conta=1, to_conta=2)
    casa.llm.settles = [lambda there: [is_new(m, "Padaria Real", "Mercado") for m in there.values()]]
    bought = ("03", "-500.00", "Compra no débito - PADARIA REAL", "o")
    first, second = await one_by_one(casa, ana, first=(bought,), turned=turned)
    assert numbers(first) != numbers(second) and told in numbers(first) + numbers(second) and count(casa) == 2
    assert first["questions"] == second["questions"] == [] and (await totals(ana))["spending"] == "500,00"


async def test_the_same_words_again_find_what_was_told_this_time(casa, ana):
    """What people answered once is known the next time, also when somebody told that one."""
    text = "PIX TRANSF BRUNO L"
    seen = await begin(casa, ana, await give(casa, ana, ("03", "-500.00", text, "o")))
    await tap(ana, seen["questions"][0], code(seen["questions"][0], "Lua do Bruno"))
    told = await tell(casa, "2026-11-20", "80", "Bruno", kind="transfer", category=None, method="pix")
    seen = await begin(casa, ana, await give(casa, ana, ("20", "-80.00", text, "p"), key="2"))
    assert numbers(seen) == [told] and count(casa) == 2


@pytest.mark.parametrize("order", [(0, 1), (1, 0)])
async def test_a_receita_with_its_sides_in_two_conferencias_undone_in_any_order(casa, ana, bruno, order):
    """Whoever it was from comes back too, though nothing had that name meanwhile."""
    told = await tell(casa, "2026-11-03", "500", "Ana", kind="income", category=None, method="pix")
    await change(casa, bruno, told, person=2)
    before = await ledger(casa, ana)
    done = await one_by_one(casa, ana, turned=True)
    await undo(ana, done[order[0]])
    assert (await the_only(casa, ana))["entry"]["kind"] == "transfer"
    await undo(ana, done[order[1]])
    assert await ledger(casa, ana) == before


async def test_another_one_of_that_amount_weeks_before_is_no_reason_to_have_told_it_twice(casa, ana):
    await twice_told(casa, ana)
    seen = await both(casa, ana, [TO_BRUNO, ("20", *TO_BRUNO[1:3], "p")], [FROM_ANA, ("20", *FROM_ANA[1:3], "q")])
    assert labels(seen["questions"][0]) == ["É, exclua uma", "Não, são duas"] and count(casa) == 3


async def test_a_question_that_a_later_conferencia_took_over_does_not_stop_the_others(casa, long):
    """Of two sides that may be one, the later conferência has only one: it asks about that one from then on, and the other is still answered here."""
    lua = await conta(long, name="Lua do Bruno", bank="Banco Lua", agency="", number="777-1", owners=[2], holders=["Bruno Costa"])
    await conta(long, name="Sol da Ana", bank="Banco Sol", agency="22", number="4455-6", holders=["Ana Prado Lima"])
    await tell(casa, "2026-11-03", "200", "Bruno", method="pix", category="Outros")
    await tell(casa, "2026-11-03", "200", "Ana", kind="income", method="pix", category=None)
    out = ("21", "-200.00", "PIX ENVIADO")
    again = ofx(("03", "-200.00", "Pix enviado - BRUNO COSTA"), last="20261128", closing=None, **SOL)
    casa.llm.settles = [lambda there: [is_doubt(m, "ours") for m in there.values()]] * 2
    await send_all(casa, long, ofx(out, last="20261128", closing=None), again, key="a")
    first = await begin(casa, long, await item(long))
    assert len(first["questions"]) == 2
    await post(long, f"{first['conferencia']['id']}/end", 200)
    await send_all(casa, long, again, key="b")
    second = await begin(casa, long, await item(long))
    assert len(second["questions"]) == 1
    [asked] = (await page(long, first))["questions"]
    assert asked["said"].startswith("Pix de R$ 200,00") and "21/11" in asked["said"]
    await tap(long, asked, f"conta:{lua}")
    assert (await page(long, first))["questions"] == [] and came(await page(long, first)).count("waits") == 1
    assert len((await page(long, second))["questions"]) == 1
