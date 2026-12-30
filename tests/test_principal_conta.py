"""The principal conta of each person (#88): which one it is, how it is chosen, what takes its place, and what nheww
does with it when nobody says which. Over HTTP, as two phones would, with a scripted model."""

from __future__ import annotations

import pytest

from nheww import banks
from tests.over_http import ana, bruno, casa  # noqa: F401 - fixtures
from tests.test_adding import added
from tests.test_conta_of_entry import SENT, correct, of, record
from tests.test_contas import change, contas, create, made, remove
from tests.test_entries import opened
from tests.test_painel import painel

# ruff: noqa: F811 - pytest's fixtures are imported, and then asked for by name


async def principals(phone) -> dict[str, str]:
    """Whose principal one each conta is, as the page has it."""
    return {who: one["name"] for one in (await painel(phone))["contas"] for who in one["principal_of"]}


async def choose(phone, conta: dict, person: int, instead_of: dict | None, **more):
    chosen = [{"person": person, "instead_of": instead_of and instead_of["id"]}]
    return await change(phone, conta, principal_of=chosen, **more)


async def one(phone, conta: dict) -> dict:
    return next(now for now in (await contas(phone))["contas"] if now["id"] == conta["id"])


async def three(phone) -> tuple[dict, dict, dict]:
    """Ana has two contas correntes, and the second is Bruno's too, who has one of his own before it."""
    hers = await made(phone)
    his = await made(phone, name="Conta do Bruno", bank="Banco Sol", number="5510-2", owners=[2])
    ours = await made(phone, name="Conta da casa", number="9021-7", owners=[1, 2])
    return hers, his, ours


# --- which one it is ------------------------------------------------------------------------------------


async def test_the_first_conta_corrente_of_a_person_is_the_principal_one_and_a_second_is_not(casa, ana, bruno):
    await made(ana, name="Poupança", number="1", kind="savings")
    assert await principals(ana) == {}
    await made(ana, name="Conta da casa", number="2", owners=[1, 2])
    assert await principals(ana) == {"Ana": "Conta da casa", "Bruno": "Conta da casa"}
    await made(ana, number="3")
    assert await principals(bruno) == {"Ana": "Conta da casa", "Bruno": "Conta da casa"}


async def test_one_that_becomes_theirs_or_a_conta_corrente_later_is_the_first_too(casa, ana):
    conta = await made(ana, kind="savings")
    await change(ana, conta, kind="checking")
    assert await principals(ana) == {"Ana": "Conta da Ana"}
    said = (await change(ana, await one(ana, conta), owners=[1, 2])).json()
    assert said["moved"] is None  # nobody lost one
    assert await principals(ana) == {"Ana": "Conta da Ana", "Bruno": "Conta da Ana"}


async def test_a_person_chooses_another_for_one_owner_for_both_or_for_neither(casa, ana, bruno):
    hers, his, ours = await three(ana)
    assert await principals(ana) == {"Ana": "Conta da Ana", "Bruno": "Conta do Bruno"}
    answer = await choose(bruno, ours, 2, his)
    assert (answer.status_code, answer.json()["moved"]) == (200, None)
    assert await principals(ana) == {"Ana": "Conta da Ana", "Bruno": "Conta da casa"}
    await choose(ana, await one(ana, ours), 1, hers)
    assert (await one(ana, ours))["principal_of"] == [1, 2]
    await made(ana, name="Outra", number="4", principal_of=[{"person": 1, "instead_of": ours["id"]}])
    assert await principals(ana) == {"Ana": "Outra", "Bruno": "Conta da casa"}


async def test_a_poupanca_is_one_when_somebody_chooses_it_and_stays(casa, ana):
    hers = await made(ana)
    savings = await made(ana, name="Poupança", number="7", kind="savings")
    assert (await choose(ana, savings, 1, hers)).status_code == 200
    await made(ana, name="Outra", number="8")
    assert await principals(ana) == {"Ana": "Poupança"}


async def test_only_of_whoever_has_it(casa, ana):
    hers = await made(ana)
    answer = await choose(ana, hers, 2, None)
    assert (answer.status_code, answer.json()["error"]) == (422, "Não entendi de quem é a conta.")
    assert await principals(ana) == {"Ana": "Conta da Ana"}
    assert (await create(ana, name="Outra", number="8", principal_of=[{"person": 2, "instead_of": None}])).status_code == 422
    assert len((await contas(ana))["contas"]) == 1


# --- what takes its place -------------------------------------------------------------------------------


async def test_after_it_is_removed_the_oldest_of_the_others_is_and_the_app_says_so(casa, ana):
    hers, his, ours = await three(ana)
    await made(ana, name="Outra", number="8")
    assert (await remove(ana, hers)).json()["moved"] == "A conta principal de Ana agora é “Conta da casa”."
    assert (await remove(ana, his)).json()["moved"] == "A conta principal de Bruno agora é “Conta da casa”."
    assert (await remove(ana, ours)).json()["moved"] == "A conta principal de Ana agora é “Outra”."  # Bruno has none left
    assert await principals(ana) == {"Ana": "Outra"}
    assert (await contas(ana))["moved"] is None


async def test_two_who_get_the_same_one_are_told_of_together(casa, ana):
    ours = await made(ana, name="Conta da casa", owners=[1, 2])
    await made(ana, name="Outra", number="8", owners=[1, 2])
    assert (await remove(ana, ours)).json()["moved"] == "A conta principal de Ana e Bruno agora é “Outra”."


async def test_so_when_its_owner_is_taken_off_it_or_it_is_no_conta_corrente_any_more(casa, ana):
    hers, his, ours = await three(ana)
    assert (await change(ana, his, owners=[1])).json()["moved"] == "A conta principal de Bruno agora é “Conta da casa”."
    assert (await change(ana, hers, kind="savings")).json()["moved"] == "A conta principal de Ana agora é “Conta do Bruno”."
    # Unless that is what was chosen.
    his = await one(ana, his)
    assert (await choose(ana, his, 1, his, kind="savings")).json()["moved"] is None
    assert await principals(ana) == {"Ana": "Conta do Bruno", "Bruno": "Conta da casa"}


async def test_a_poupanca_does_not_take_its_place(casa, ana):
    hers = await made(ana)
    await made(ana, name="Poupança", number="7", kind="savings")
    assert (await remove(ana, hers)).json()["moved"] == "Ana ficou sem conta principal."
    assert await principals(ana) == {}
    assert of(await added(ana)) == (None, None)


async def test_removing_one_that_is_nobodys_principal_says_nothing_of_it(casa, ana):
    _, _, ours = await three(ana)
    assert (await remove(ana, ours)).json()["moved"] is None


# --- two people at once ---------------------------------------------------------------------------------


async def test_of_two_who_choose_at_once_the_second_is_told_and_sees_it_as_it_is(casa, ana, bruno):
    hers, _, ours = await three(ana)
    other = await made(ana, name="Outra", number="8")
    assert (await choose(ana, ours, 1, hers)).status_code == 200
    told = "A conta principal de Ana mudou enquanto você olhava. Confira como ficou."
    answer = await choose(bruno, other, 1, hers)  # another conta than the one that Ana changed
    assert (answer.status_code, answer.json()["error"]) == (409, told)
    assert [now["name"] for now in answer.json()["contas"]["contas"] if 1 in now["principal_of"]] == ["Conta da casa"]
    answer = await create(bruno, name="Mais uma", number="10", principal_of=[{"person": 1, "instead_of": hers["id"]}])
    assert (answer.status_code, answer.json()["error"]) == (409, told)
    assert await principals(ana) == {"Ana": "Conta da casa", "Bruno": "Conta do Bruno"}
    assert (await choose(bruno, other, 1, ours)).status_code == 200


# --- what it is for -------------------------------------------------------------------------------------


async def test_a_lancamento_has_the_principal_conta_of_who_paid_or_received(casa, ana):
    hers, his, ours = await three(ana)
    assert of(await added(ana)) == ("Conta da Ana", None)
    assert of(await added(ana, amount="46", person=2)) == ("Conta do Bruno", None)
    await choose(ana, ours, 1, hers)
    assert of(await added(ana, amount="47", kind="income", category="", counterparty="Empresa X")) == ("Conta da casa", None)
    offered = {one["name"]: one["principal_of"] for one in (await ana.get("/api/choices")).json()["contas"]}
    assert offered == {"Conta da Ana": [], "Conta do Bruno": [2], "Conta da casa": [1]}


async def test_a_transferencia_goes_from_the_principal_one_to_the_principal_one(casa, ana, bruno):
    await three(ana)
    assert of(await added(ana, **SENT, amount="500")) == ("Conta da Ana", "Conta do Bruno")


async def test_changing_it_changes_no_lancamento_that_is_there(casa, ana):
    hers, _, ours = await three(ana)
    detail = await added(ana)
    await choose(ana, ours, 1, hers)
    [now] = await casa.store.find_transactions()
    assert now["account"] == "Conta da Ana"
    assert of(await correct(ana, detail, description="Almoço de domingo")) == ("Conta da Ana", None)
    await remove(ana, hers)
    assert of(await opened(ana, detail["entry"]["number"])) == ("Conta da Ana", None)


# --- nheww ----------------------------------------------------------------------------------------------


async def test_nheww_uses_it_in_the_conversa_and_is_told_which_it_is(casa, ana, bruno):
    await three(ana)
    assert (await record(casa, ana))["transaction"]["account"] == "Conta da Ana"
    shown = casa.llm.last_context
    assert '- "Conta da Ana" · bank "Banco Lua" · of Ana · ends in 2615 · principal account of Ana' in shown
    assert '- "Conta da casa" · bank "Banco Lua" · of Ana and Bruno · ends in 0217\n' in shown


@pytest.mark.parametrize(("said", "account"), [("conta principal", "Conta da casa"), ("a principal do Bruno", "Conta do Bruno")])
async def test_the_principal_one_can_be_said(casa, ana, said, account):
    hers, _, ours = await three(ana)
    await choose(ana, ours, 1, hers)
    assert (await record(casa, ana, account=said))["transaction"]["account"] == account


# --- the banks ------------------------------------------------------------------------------------------


async def test_rico_is_a_bank_and_another_one_than_xp(casa, ana):
    assert {"Rico", "XP"} <= set((await contas(ana))["banks"])
    await made(ana, bank="Rico")
    for name in ("Rico Investimentos", "rico corretora"):
        assert (await create(ana, name="Outra", bank=name)).status_code == 422
    assert (await create(ana, name="Outra", bank="XP")).status_code == 200


@pytest.mark.parametrize(("code", "names"), [("348", {"XP", "Rico"}), ("102", {"XP", "Rico"}), ("0104", {"Caixa"}), ("1", {"Banco do Brasil"}), ("999", set()), ("", set())])
def test_the_code_of_a_bank_leads_to_all_that_have_it(code, names):
    assert set(banks.of_code(code)) == names
