"""What people told and the extrato does not have (#86): which lançamentos are listed, once all else is settled, and what the three answers to each do.
Over HTTP, as two phones would, with a scripted model and a clock that the test moves."""

from __future__ import annotations

import asyncio
from datetime import timedelta

import pytest

from nheww import exclusion
from tests.extratos import ofx
from tests.helpers import excluded, is_new
from tests.over_http import ana, bruno, casa  # noqa: F401 - fixtures
from tests.test_adding import added
from tests.test_asking import message, ronalda, tap
from tests.test_cartoes import bought, made
from tests.test_conferencias import LUNCH, conta, item, page, tell
from tests.test_correcting import came, entry, figures, numbers, says
from tests.test_faturas import HOLDER, checked, lua_azul, the_fatura
from tests.test_fixos import go_to
from tests.test_several import LUA, lua, post
from tests.test_undoing import change, ledger, told_of, undo

# ruff: noqa: F811 - pytest's fixtures are imported, and then asked for by name


def absent(seen: dict) -> list[int]:
    """The lançamentos that wait for an answer."""
    return [one["entry"]["number"] for one in seen["absent"] if one["said"] is None]


async def answers(phone, seen: dict, what: str, *entries: int, status: int = 200, **more) -> dict:
    number = seen["conferencia"]["id"]
    if what == "exclude" and "revision" not in more:
        more["revision"] = (await entry(phone, entries[0]))["entry"]["revision"]
    answer = await phone.post(f"/api/conferencias/{number}/absent", json={"answer": what, "entries": entries} | more)
    assert answer.status_code == status, answer.text
    return answer.json()


def nubank(*lines: tuple, first: str = "20261101", **more) -> str:
    """With a purchase that the bank took back itself, which is nothing: an extrato has some movimento."""
    day = f"{first[:6]}15"
    return ofx(*lines, (day, "-7.77", "Compra no débito - LOJA SOL"), (day, "7.77", "Estorno compra - LOJA SOL"), first=first, **more)


def the_lua(*lines: tuple, **more) -> str:
    return nubank(*lines, **LUA, **more)


def there(seen: dict) -> list[int]:
    """The lançamentos that the bank has."""
    return [number for number in numbers(seen) if number]


def outcome(seen: dict) -> dict[int, tuple]:
    return {one["entry"]["number"]: (one["said"], one["by"]) for one in seen["absent"]}


# --- which ones -----------------------------------------------------------------------------------------------


async def test_what_the_extrato_does_not_have_is_listed(casa, ana):
    """And the conferência asks about it before it is over. What is on the extrato is not listed."""
    number = await conta(ana)
    lunch = await tell(casa, conta=number)
    dinner = await tell(casa, "2026-11-10", "120", "Cantina Lua", conta=number)
    seen = await checked(casa, ana, nubank(LUNCH))
    assert absent(seen) == [dinner] and lunch != dinner
    [one] = seen["absent"]
    assert (one["contas"], one["fatura"], one["said"], one["by"], one["to"]) == (["Nubank da Ana"], False, None, None, [])
    now = seen["conferencia"]
    assert (now["step"], now["absent"], now["right"], now["asks"]) == ("asking", 1, 1, None)


async def test_a_closed_fatura_says_what_is_not_on_it(casa, ana):
    await lua_azul(ana)
    dinner = await bought(ana, "2026-11-10", "120")
    seen = await checked(casa, ana, the_fatura(("12", "300.00", "Pagamento recebido")))
    assert absent(seen) == [dinner["entry"]["number"]]
    assert (seen["absent"][0]["contas"], seen["absent"][0]["fatura"]) == (["Lua Azul"], True)


@pytest.mark.parametrize("what", [
    {"method": "cash"}, {"method": "voucher"}, {"method": "other"}, {"method": "unknown", "filled": True}, {"method": "credit_card"},
    {"kind": "refund"}, {"day": "2026-11-28"}, {"day": "2026-10-31"}, {"day": "2026-12-01"},
])  # fmt: skip
async def test_what_is_never_listed(casa, ana, what):
    """What leaves no mark at the bank, or comes back in weeks, and what the bank may enter later or was not asked about."""
    number = await conta(ana)
    if what.get("method") in ("cash", "voucher", "credit_card"):
        what = what | {"filled": True}
    await tell(casa, **{"day": "2026-11-10", "amount": "120", "party": "Cantina Lua", "conta": number} | what)
    seen = await checked(casa, ana, nubank())
    assert absent(seen) == [] and seen["conferencia"]["step"] == "finished"


async def test_how_it_was_paid_matters_less_when_the_conta_was_said(casa, ana):
    """Somebody who says from which conta says that it was not in cash."""
    dinner = await tell(casa, "2026-11-10", "120", conta=await conta(ana), method="unknown")
    assert absent(await checked(casa, ana, nubank())) == [dinner]


async def test_a_gasto_of_somebody_else_is_not_looked_for_there(casa, ana, bruno):
    """Bruno has no conta here: what he paid is on an extrato that nobody sent."""
    await conta(ana)
    dinner = await added(bruno, date="2026-11-10", amount="120", method="pix", person=2)
    assert dinner["entry"]["person"] == "Bruno"
    seen = await checked(casa, ana, nubank())
    assert absent(seen) == []


async def test_with_two_contas_it_takes_both_extratos(casa, ana):
    """Nobody said from which one, and the other may have it."""
    await conta(ana)
    await lua(ana)
    dinner = await tell(casa, "2026-11-10", "120", "Cantina Lua", filled=True)
    first = await checked(casa, ana, nubank())
    assert absent(first) == [] and first["conferencia"]["step"] == "finished"
    second = await checked(casa, ana, the_lua(), key="2")
    assert absent(second) == [dinner] and second["absent"][0]["contas"] == ["Nubank da Ana", "Lua da Ana"]


async def test_the_last_three_days_are_for_the_next_extrato(casa, ana):
    number = await conta(ana)
    late = await tell(casa, "2026-11-28", "120", "Cantina Lua", conta=number)
    fine = await tell(casa, "2026-11-27", "60", "Café Aurora", conta=number)
    seen = await checked(casa, ana, nubank())
    assert absent(seen) == [fine]
    await answers(ana, seen, "keep", fine)
    await go_to(casa, "2026-12-20")
    seen = await checked(casa, ana, nubank(first="20261201", last="20261215"), key="2")
    assert absent(seen) == [late]


async def test_a_weekend_and_a_holiday_give_the_bank_longer(casa, ana):
    """Saturday 14 February is before Carnaval: the bank enters it on Wednesday, the fourth day after it."""
    number = await conta(ana)
    await go_to(casa, "2026-12-05")
    friday = await tell(casa, "2026-02-13", "30", "Café Aurora", conta=number)
    await tell(casa, "2026-02-14", "50", "Cantina Lua", conta=number)
    seen = await checked(casa, ana, nubank(first="20260201", last="20260217"))
    assert absent(seen) == []  # Friday too: its next working day is that Wednesday
    seen = await checked(casa, ana, nubank(first="20260201", last="20260218"), key="2")
    assert friday in absent(seen) and len(absent(seen)) == 2


async def test_an_open_fatura_says_nothing_and_the_closed_one_does(casa, ana):
    await lua_azul(ana)
    dinner = await bought(ana, "2026-12-01", "120")
    await go_to(casa, "2026-12-10")
    paid = ("20261205", "300.00", "Pagamento recebido")
    seen = await checked(casa, ana, the_fatura(paid, first="20261128", last="20261209"))
    assert seen["conferencia"]["extratos"][0]["fatura"]["open"]
    assert absent(seen) == []
    await go_to(casa, "2026-12-29")
    last = await bought(ana, "2026-12-26", "33")  # the next fatura may have it
    seen = await checked(casa, ana, the_fatura(paid, first="20261128", last="20261227"), key="2")
    assert absent(seen) == [dinner["entry"]["number"]] and last["entry"]["number"] not in absent(seen)


async def test_a_fatura_made_before_it_closed_says_nothing_of_the_days_after(casa, ana):
    """Sent late, and nothing in the file says that it was open."""
    await lua_azul(ana)
    dinner = await bought(ana, "2026-11-05", "120")
    await bought(ana, "2026-11-12", "33")
    seen = await checked(casa, ana, the_fatura(("08", "300.00", "Pagamento recebido"), last="20261113"))
    assert absent(seen) == [dinner["entry"]["number"]]


async def test_a_transferencia_with_one_side_there_is_not_missing(casa, ana):
    """Its other side is on an extrato that nobody sent. With neither side it is listed."""
    mine, other = await conta(ana), await lua(ana)
    moved = await tell(casa, "2026-11-10", "500", "Ana", kind="transfer", method="pix", category=None, conta=mine, to_conta=other)
    ghost = await tell(casa, "2026-11-17", "80", "Ana", kind="transfer", method="pix", category=None, conta=mine, to_conta=other)
    seen = await checked(casa, ana, nubank(("10", "-500.00", "Pix enviado - ANA SOUZA")))
    assert there(seen) == [moved] and absent(seen) == [ghost]


async def test_neither_is_what_was_in_parcelas_yields_or_an_open_question(casa, ana):
    number = await conta(ana)
    await lua_azul(ana)
    await added(ana, date="2026-11-02", amount="300", method="credit_card", installments=3)
    casa.llm.settles = [ronalda]
    await tell(casa, "2026-11-10", "80", "Faxina", conta=number, method="pix", category=None)
    seen = await checked(casa, ana, nubank(("20", "-80.00", "Pix enviado - RONALDA SOUZA")))
    assert absent(seen) == [] and seen["conferencia"]["asks"]  # first the question
    done = await tap(ana, seen["conferencia"]["asks"], "leave")
    assert done["conferencia"]["absent"] == 1  # the one of the 10th: the 20th is too far to be it


async def test_what_somebody_left_out_may_be_it(casa, ana):
    """A Pix of the same amount that Ana did not want to record: nobody knows whether it is what she had told."""
    number = await conta(ana)
    casa.llm.settles = [ronalda]
    await tell(casa, "2026-11-12", "80", "Faxina", conta=number, method="boleto", category=None)
    seen = await checked(casa, ana, nubank(("10", "-80.00", "Pix enviado - RONALDA SOUZA")))
    done = await tap(ana, seen["conferencia"]["asks"], "leave")
    assert (done["conferencia"]["absent"], done["conferencia"]["step"]) == (0, "finished")


async def test_an_extrato_that_was_not_read_whole_says_nothing_of_what_is_missing(casa, ana):
    number = await conta(ana)
    await tell(casa, "2026-11-10", "120", "Cantina Lua", conta=number)
    seen = await checked(casa, ana, nubank(LUNCH, ("XX", "-1.00", "?")))
    assert seen["conferencia"]["extratos"][0]["unread"] == 1 and absent(seen) == []


async def test_one_corrected_or_excluded_elsewhere_leaves_the_list_by_itself(casa, ana, bruno):
    number = await conta(ana)
    dinner = await tell(casa, "2026-11-10", "120", "Cantina Lua", conta=number)
    shoes = await tell(casa, "2026-11-12", "60", "Loja Lua", conta=number)
    given = await checked(casa, ana, nubank())
    assert absent(given) == [dinner, shoes]
    await change(casa, bruno, dinner, method="cash")
    await casa.engine.idle()
    assert absent(await page(ana, given)) == [shoes]
    await excluded(casa.store, shoes)
    await casa.engine.idle()
    seen = await page(ana, given)
    assert absent(seen) == [] and seen["conferencia"]["step"] == "finished"


# --- the three answers --------------------------------------------------------------------------------------------


async def test_all_are_kept_with_one_tap_and_no_later_extrato_asks_again(casa, ana, bruno):
    number = await conta(ana)
    those = [await tell(casa, f"2026-11-{day}", "120", f"Cantina {day}", conta=number) for day in ("08", "09", "10")]
    seen = await checked(casa, ana, nubank())
    assert absent(seen) == those
    before = await figures(ana)
    done = await answers(bruno, seen, "keep", *those)
    assert (done["said"], done["conferencia"]["step"], done["conferencia"]["absent"]) == ("3 lançamentos mantidos.", "finished", 0)
    assert outcome(await page(ana, seen)) == dict.fromkeys(those, ("kept", "Bruno"))
    assert await figures(ana) | {"ledger": 0} == before | {"ledger": 0}
    seen = await checked(casa, ana, nubank(first="20261105"), key="2")
    assert absent(seen) == [] and seen["conferencia"]["step"] == "finished"


async def test_one_is_excluded_as_everywhere(casa, ana, bruno):
    """In no figure, with who did it in its history, and it can be brought back."""
    number = await conta(ana)
    dinner = await tell(casa, "2026-11-10", "120", "Cantina Lua", conta=number)
    seen = await checked(casa, ana, nubank())
    done = await answers(ana, seen, "exclude", dinner)
    assert done["said"] == "Excluído: Cantina Lua, R$ 120,00. Dá para restaurar em até 30 dias."
    assert done["conferencia"]["step"] == "finished"
    now = await entry(bruno, dinner)
    assert now["entry"]["excluded"] and now["restorable_until"] == "2026-12-31"
    assert (now["history"][-1]["done"], now["history"][-1]["person"]) == ("excluído", "Ana")
    assert (await figures(ana))["spending"] == "0,00"
    assert outcome(await page(ana, seen)) == {dinner: ("excluded", "Ana")}
    await answers(bruno, seen, "exclude", dinner, status=409)
    assert (await bruno.post(f"/api/entries/{dinner}/restore")).status_code == 200
    assert outcome(await page(ana, seen)) == {}
    assert absent(await checked(casa, ana, nubank(), key="2")) == []  # they were asked already


async def test_nobody_excludes_what_they_did_not_see(casa, ana, bruno):
    number = await conta(ana)
    dinner = await tell(casa, "2026-11-10", "120", "Cantina Lua", conta=number)
    seen = await checked(casa, ana, nubank())
    was = seen["absent"][0]["entry"]["revision"]
    await change(casa, bruno, dinner, description="Jantar de aniversário")
    refused = await answers(ana, seen, "exclude", dinner, status=409, revision=was)
    assert refused["error"] == "Alguém mudou este lançamento agora há pouco. Veja como ficou antes de excluir."
    assert absent(await page(ana, seen)) == [dinner]


async def test_of_two_people_the_first_answer_counts(casa, ana, bruno):
    number = await conta(ana)
    dinner = await tell(casa, "2026-11-10", "120", "Cantina Lua", conta=number)
    shoes = await tell(casa, "2026-11-12", "60", "Loja Lua", conta=number)
    seen = await checked(casa, ana, nubank())
    await answers(ana, seen, "keep", dinner)
    await answers(ana, seen, "keep", dinner)  # sent twice
    refused = await answers(bruno, seen, "exclude", dinner, status=409)
    assert refused["error"] == "Ana já respondeu sobre este lançamento."
    # "Manter todos" of what Bruno still sees counts for the one that is left.
    assert (await answers(bruno, seen, "keep", dinner, shoes))["said"] == "Mantido: Loja Lua, R$ 60,00."
    assert outcome(await page(ana, seen)) == {dinner: ("kept", "Ana"), shoes: ("kept", "Bruno")}
    await answers(bruno, seen, "exclude", dinner, shoes, status=409, revision=1)  # never several
    await answers(bruno, seen, "keep", 999, status=409)


async def test_ending_without_an_answer_keeps_them(casa, ana, bruno):
    """They stay registered, no other extrato asks again, and they can still be answered on the page."""
    number = await conta(ana)
    dinner = await tell(casa, "2026-11-10", "120", "Cantina Lua", conta=number)
    given = seen = await checked(casa, ana, nubank())
    before = await figures(ana)
    await post(ana, f"{seen['conferencia']['id']}/end", 200)
    assert await figures(ana) | {"ledger": 0} == before | {"ledger": 0}
    assert absent(await checked(casa, ana, nubank(first="20261102"), key="2")) == []
    seen = await page(ana, given)
    assert absent(seen) == [dinner]
    assert (await answers(bruno, seen, "exclude", dinner))["conferencia"]["absent"] == 0


async def test_words_exclude_nothing(casa, ana):
    """ "pode excluir" in the conversa is no answer to the list: it is a message like any other."""
    number = await conta(ana)
    dinner = await tell(casa, "2026-11-10", "120", "Cantina Lua", conta=number)
    seen = await checked(casa, ana, nubank())
    await message(casa, ana, "pode excluir essa", "words", reply_to=(await item(ana))["id"])
    assert not (await entry(ana, dinner))["entry"]["excluded"] and absent(await page(ana, seen)) == [dinner]


# --- it was of another conta or cartão ------------------------------------------------------------------------------


async def test_moved_to_another_extrato_of_the_conferencia_it_is_compared_there(casa, ana, bruno):
    """There the bank has it, and nobody had told it: the one that was added goes, and the one that Ana told stays with her words."""
    mine, other = await conta(ana), await lua(ana)
    dinner = await tell(casa, "2026-11-10", "120", "Cantina Lua", conta=mine)
    casa.llm.settles = [says(JOSE_LANCHES=lambda m: is_new(m, "José Lanches", "Restaurantes"))]
    seen = await checked(casa, ana, nubank(), the_lua(("11", "-120.00", "Compra no débito - JOSE LANCHES")))
    [other_one] = there(seen)
    assert "added" in came(seen) and absent(seen) == [dinner]
    assert seen["absent"][0]["to"] == [{"id": other, "name": "Lua da Ana"}]
    done = await answers(bruno, seen, "move", dinner, to=other)
    assert done["said"] == "Cantina Lua, R$ 120,00, agora está em Lua da Ana, e já apareceu no extrato."
    seen = await page(ana, seen)
    assert there(seen) == [dinner] and seen["conferencia"]["step"] == "finished" and seen["absent"] == []
    now = await entry(ana, dinner)
    assert (now["conta"], now["entry"]["counterparty"], now["description"]) == ("Lua da Ana", "Cantina Lua", "Almoço")
    assert (await entry(ana, other_one))["entry"]["excluded"]
    assert (await figures(ana))["spending"] == "120,00"


async def test_moved_where_it_is_not_either_it_is_asked_again(casa, ana):
    mine, other = await conta(ana), await lua(ana)
    dinner = await tell(casa, "2026-11-10", "120", "Cantina Lua", conta=mine)
    seen = await checked(casa, ana, nubank(), the_lua())
    done = await answers(ana, seen, "move", dinner, to=other)
    assert done["said"] == "Cantina Lua, R$ 120,00, agora está em Lua da Ana, mas também não está no extrato."
    seen = await page(ana, seen)
    assert absent(seen) == [dinner] and seen["absent"][0]["contas"] == ["Lua da Ana"]


async def test_moved_to_a_cartao_and_back_to_a_conta_of_which_nobody_sent_anything(casa, ana):
    mine = await conta(ana)
    cartao = await made(ana, closes=28, due=5, digits=[HOLDER])
    dinner = await tell(casa, "2026-11-24", "120", "Cantina Lua", conta=mine)
    shoes = await bought(ana, "2026-11-11", "60")
    casa.llm.settles = [says(JOSE_LANCHES=lambda m: is_new(m, "José Lanches", "Restaurantes"))]
    seen = await checked(casa, ana, nubank(), the_fatura(("24", "-120.00", "JOSE LANCHES")))
    assert absent(seen) == [shoes["entry"]["number"], dinner]
    done = await answers(ana, seen, "move", dinner, to=-cartao["id"])
    assert done["said"].endswith("agora está em Lua Azul, e já apareceu na fatura.")
    now = await entry(ana, dinner)
    assert (now["method_code"], now["conta_id"]) == ("credit_card", None)
    other = await conta(ana, name="Outra", bank="Banco Sol", number="555-1")
    done = await answers(ana, seen, "move", shoes["entry"]["number"], to=other)
    assert done["said"].endswith("agora está em Outra.")
    now = await entry(ana, shoes["entry"]["number"])
    assert (now["method_code"], now["conta_id"], now["conta_filled"]) == ("unknown", other, False)
    assert done["conferencia"]["step"] == "finished"


async def test_a_conta_that_is_not_offered_is_refused(casa, ana):
    mine, _ = await conta(ana), await lua(ana)
    dinner = await tell(casa, "2026-11-10", "120", "Cantina Lua", conta=mine)
    seen = await checked(casa, ana, nubank())
    for to in (mine, 99, -1, None):
        await answers(ana, seen, "move", dinner, status=409, to=to)
    assert absent(await page(ana, seen)) == [dinner] and (await entry(ana, dinner))["conta_id"] == mine


# --- undoing --------------------------------------------------------------------------------------------------------


async def test_undoing_brings_back_what_was_excluded_and_the_contas_that_were_changed(casa, ana, bruno):
    mine, other = await conta(ana), await lua(ana)
    dinner = await tell(casa, "2026-11-10", "120", "Cantina Lua", conta=mine)
    shoes = await tell(casa, "2026-11-12", "60", "Loja Lua", conta=mine)
    kept = await tell(casa, "2026-11-13", "30", "Café Aurora", conta=mine)
    before = await ledger(casa, ana)
    casa.llm.settles = [says(JOSE_LANCHES=lambda m: is_new(m, "José Lanches", "Restaurantes"))]
    seen = await checked(casa, ana, nubank(), the_lua(("11", "-120.00", "Compra no débito - JOSE LANCHES")))
    assert absent(seen) == [dinner, shoes, kept]
    await answers(ana, seen, "move", dinner, to=other)
    await answers(ana, seen, "exclude", shoes)
    await answers(bruno, seen, "keep", kept)
    assert told_of(await page(ana, seen)) == {"back": 2, "out": 0, "changed": 0, "elsewhere": 0}
    await undo(ana, seen)
    assert await ledger(casa, ana) == before
    seen = await page(ana, seen)
    assert seen["absent"] == [] and seen["conferencia"]["absent"] == 0
    assert absent(await checked(casa, ana, nubank(), key="2")) == [dinner, shoes, kept]  # it is asked anew


async def test_what_it_excluded_can_be_brought_back_for_as_long_as_it_can_be_undone(casa, ana):
    """Excluded two days before it ended, and so two days longer than the 30 of any other."""
    number = await conta(ana)
    shoes = await tell(casa, "2026-11-12", "60", "Loja Lua", conta=number)
    dinner = await tell(casa, "2026-11-10", "120", "Cantina Lua", conta=number)
    coffee = await tell(casa, "2026-10-02", "8", "Café Aurora", conta=number)
    before = await ledger(casa, ana)
    seen = await checked(casa, ana, nubank())
    await answers(ana, seen, "exclude", shoes)
    await excluded(casa.store, coffee)
    casa.now += timedelta(days=2)
    assert exclusion.erase_final(casa.store, casa.now)
    await answers(ana, seen, "keep", dinner)
    assert (await page(ana, seen))["undoing"]["until"] == "2027-01-02"
    assert [(await entry(ana, one))["restorable_until"] for one in (shoes, coffee)] == ["2027-01-02", "2026-12-31"]
    casa.now += timedelta(days=30)
    ana = await casa.logged_in("Ana")
    exclusion.erase_final(casa.store, casa.now)
    assert casa.db.rows("SELECT id FROM transactions WHERE id = ?1", coffee) == []
    await undo(ana, seen)
    now = await ledger(casa, ana)
    assert [one for one in before["transactions"] if one["id"] != coffee] == now["transactions"]


async def test_it_says_until_when_one_can_be_brought_back(casa, ana):
    number = await conta(ana)
    shoes = await tell(casa, "2026-11-12", "60", "Loja Lua", conta=number)
    dinner = await tell(casa, "2026-11-10", "120", "Cantina Lua", conta=number)
    seen = await checked(casa, ana, nubank())
    said = [(await answers(ana, seen, "exclude", one))["said"] for one in (shoes, dinner)]
    assert said == [
        "Excluído: Loja Lua, R$ 60,00. Dá para restaurar até 30 dias depois do fim da conferência.",
        "Excluído: Cantina Lua, R$ 120,00. Dá para restaurar em até 30 dias.",  # the last one ends it
    ]


async def test_nothing_that_it_excluded_goes_while_it_is_open_and_all_of_it_does_30_days_after(casa, ana):
    number = await conta(ana)
    shoes = await tell(casa, "2026-11-12", "60", "Loja Lua", conta=number)
    await tell(casa, "2026-11-10", "120", "Cantina Lua", conta=number)
    seen = await checked(casa, ana, nubank())
    await answers(ana, seen, "exclude", shoes)
    casa.now += timedelta(days=40)
    ana = await casa.logged_in("Ana")
    exclusion.erase_final(casa.store, casa.now)
    assert (await entry(ana, shoes))["restorable_until"] == "2027-02-09"  # if it ended today
    await post(ana, f"{seen['conferencia']['id']}/end", 200)
    casa.now += timedelta(days=30)
    due = exclusion.erase_final(casa.store, casa.now)
    assert due and due.date().isoformat() == "2027-02-10" and casa.db.rows("SELECT id FROM transactions WHERE id = ?1", shoes)
    exclusion.erase_final(casa.store, casa.now + timedelta(days=1))
    assert casa.db.rows("SELECT id FROM transactions WHERE id = ?1", shoes) == []


async def test_what_was_brought_back_or_excluded_by_hand_stays_so_after_undoing(casa, ana):
    number = await conta(ana)
    dinner = await tell(casa, "2026-11-10", "120", "Cantina Lua", conta=number)
    shoes = await tell(casa, "2026-11-12", "60", "Loja Lua", conta=number)
    seen = await checked(casa, ana, nubank())
    for one in (dinner, shoes):
        await answers(ana, seen, "exclude", one)
        assert (await ana.post(f"/api/entries/{one}/restore")).status_code == 200
    await excluded(casa.store, shoes)
    await undo(ana, seen)
    assert not (await entry(ana, dinner))["entry"]["excluded"]
    now = await entry(ana, shoes)
    assert now["entry"]["excluded"] and now["restorable_until"] == "2026-12-31"
    assert (await ana.post(f"/api/entries/{shoes}/restore")).status_code == 200


async def test_two_people_answer_at_once(casa, ana, bruno):
    number = await conta(ana)
    dinner = await tell(casa, "2026-11-10", "120", "Cantina Lua", conta=number)
    seen = await checked(casa, ana, nubank())
    path, revision = f"/api/conferencias/{seen['conferencia']['id']}/absent", seen["absent"][0]["entry"]["revision"]
    both = await asyncio.gather(
        ana.post(path, json={"answer": "exclude", "entries": [dinner], "revision": revision}), bruno.post(path, json={"answer": "keep", "entries": [dinner]})
    )
    assert sorted(one.status_code for one in both) == [200, 409]


async def test_a_better_told_twin_and_a_doubt(casa, ana, bruno):
    """Both told the same dinner: the bank has one, and the other is listed."""
    number = await conta(ana)
    one = await tell(casa, "2026-11-10", "120", "Cantina Lua", conta=number)
    two = await tell(casa, "2026-11-10", "120", "Cantina Lua", conta=number)
    seen = await checked(casa, ana, nubank(("10", "-120.00", "Compra no débito - CANTINA LUA")))
    assert "right" in came(seen) and {*there(seen), *absent(seen)} == {one, two}


# --- who is told ------------------------------------------------------------------------------------------------------


async def test_phones_are_told_that_some_are_not_there(casa, ana):
    """And again on the next morning, and that it is over: what nobody answered is no question left open."""
    number = await conta(ana)
    _, browser = await casa.notified_phone("Bruno")
    those = [await tell(casa, f"2026-11-{day}", "120", f"Cantina {day}", conta=number) for day in ("09", "10")]
    seen = await checked(casa, ana, nubank())
    await casa.notify()
    assert browser.told[-1] == ("nheww", "Conferi o extrato. 2 lançamentos de vocês não estão nele.")
    await answers(ana, seen, "keep", those[0])
    await go_to(casa, "2026-12-02", 10)
    await casa.tick()
    assert browser.told[-1] == ("nheww", "Falta dizer o que fazer com 1 lançamento que não está no extrato.")
    await post(ana, f"{seen['conferencia']['id']}/end", 200)
    await casa.notify()
    assert browser.told[-1] == ("nheww", "A conferência do extrato terminou, com 2 movimentações conferidas.")


@pytest.mark.parametrize("first", [0, 1])
async def test_two_conferencias_that_moved_the_same_one_are_undone_in_any_order(casa, ana, first):
    """What the second did is as it was until it is undone too, and then all is as before both."""
    mine, other = await conta(ana), await lua(ana)
    cartao = await lua_azul(ana)
    dinner = await tell(casa, "2026-11-10", "120", "Cantina Lua", conta=mine)
    before = await ledger(casa, ana)
    seen = [await checked(casa, ana, nubank())]
    await answers(ana, seen[0], "move", dinner, to=-cartao["id"])
    seen += [await checked(casa, ana, the_fatura(("12", "300.00", "Pagamento recebido")), key="2")]
    assert absent(seen[1]) == [dinner]
    await answers(ana, seen[1], "move", dinner, to=other)
    await undo(ana, seen[first])
    now = await entry(ana, dinner)
    assert (now["conta_id"], now["method_code"]) == ((other, "unknown") if first == 0 else (None, "credit_card"))
    await undo(ana, seen[1 - first])
    assert await ledger(casa, ana) == before
