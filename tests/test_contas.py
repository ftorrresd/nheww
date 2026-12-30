"""Contas (#74): what a person registers of one, which cartões it pays, and what nheww's model is shown of
them. Over HTTP, as two phones would, with a scripted model."""

from __future__ import annotations

import json

import pytest

from tests.helpers import say, use
from tests.over_http import ana, bruno, casa  # noqa: F401 - fixtures
from tests.phones import write
from tests.test_painel import painel

# ruff: noqa: F811 - pytest's fixtures are imported, and then asked for by name

ANAS = {"name": "Conta da Ana", "bank": "Banco Lua", "agency": "0417", "number": "0083261-5", "kind": "checking", "owners": [1], "holders": ["ANA SOUZA"]}


async def contas(phone) -> dict:
    answer = await phone.get("/api/contas")
    assert answer.status_code == 200, answer.text
    return answer.json()


async def create(phone, **more):
    return await phone.post("/api/contas", json=ANAS | more)


async def made(phone, **more) -> dict:
    """The conta, as its form has it."""
    answer = await create(phone, **more)
    assert answer.status_code == 200, answer.text
    return answer.json()["contas"][-1]


async def change(phone, conta: dict, **fields):
    return await phone.patch(f"/api/contas/{conta['id']}", json={"revision": conta["revision"], **fields})


async def remove(phone, conta: dict):
    return await phone.post(f"/api/contas/{conta['id']}/remove", json={"revision": conta["revision"]})


async def card(phone, conta: dict, name: str = "Lua Azul", **more):
    return await phone.post("/api/cartoes", json={"name": name, "conta": conta["id"], "closes": 10, "due": 17, **more})


def refusal(answer) -> tuple[int, str, str]:
    return answer.status_code, answer.json()["field"], answer.json()["error"]


# --- one, from its registering to its removal ---------------------------------------------------------


async def test_a_conta_is_registered_and_both_see_it(casa, ana, bruno):
    before = casa.db.ledger
    conta = await made(ana)
    assert {name: conta[name] for name in ANAS} == ANAS
    assert casa.db.ledger > before  # which is how the other device knows
    assert (await contas(bruno))["contas"] == [conta]
    [seen] = (await painel(bruno))["contas"]
    assert (seen["name"], seen["bank"], seen["kind"], seen["owners"], seen["ends"]) == ("Conta da Ana", "Banco Lua", "checking", ["Ana"], "2615")
    assert (await painel(bruno, "2026-11"))["contas"] is None  # they are of now


async def test_what_a_device_keeps_of_the_painel_has_no_whole_number(casa, ana):
    await made(ana)
    kept = json.dumps(await painel(ana))
    assert "0417" not in kept and "83261" not in kept


async def test_one_can_be_of_both_and_the_rest_filled_in_later(casa, ana, bruno):
    conta = await made(bruno, name="Conta da casa", owners=[2, 1], agency="", number="", holders=[])
    assert (await painel(ana))["contas"][0] | {"cartoes": []} == {
        "id": conta["id"], "name": "Conta da casa", "bank": "Banco Lua", "kind": "checking", "owners": ["Ana", "Bruno"], "principal_of": ["Ana", "Bruno"], "holders": [], "ends": None, "cartoes": [], "checked_until": None,
    }  # fmt: skip
    answer = await change(ana, conta, number="77120-4", agency="9", holders=["ANA SOUZA", "BRUNO LIMA"])
    [now] = answer.json()["contas"]
    assert (now["number"], now["agency"], now["holders"], now["name"], now["changed_by"]) == ("77120-4", "9", ["ANA SOUZA", "BRUNO LIMA"], "Conta da casa", "Ana")


async def test_the_conta_of_a_child_has_an_owner_and_a_holder_without_a_login(casa, ana):
    conta = await made(ana, name="Conta do Caio", kind="savings", holders=["CAIO SOUZA LIMA"])
    assert (conta["owners"], conta["holders"]) == ([1], ["CAIO SOUZA LIMA"])


@pytest.mark.parametrize(("given", "field", "error"), [
    ({"name": " "}, "name", "Dê um nome para a conta."),
    ({"name": "conta da ANA"}, "name", "Já existe uma conta com esse nome."),
    ({"bank": " "}, "bank", "Escreva o nome do banco."),
    ({"owners": []}, "owners", "Escolha de quem é a conta."),
    ({"number": "não sei"}, "number", "Escreva só os números, com o traço se tiver: 12345-6."),
    ({"agency": "centro"}, "agency", "Escreva só os números, com o traço se tiver: 1234-5."),
])  # fmt: skip
async def test_what_a_conta_needs(casa, ana, given, field, error):
    conta = await made(ana)
    assert refusal(await create(ana, **{"name": "Outra", "number": "1", **given})) == (422, field, error)
    other = await made(ana, name="Outra", number="1")
    assert refusal(await change(ana, other, **given)) == (422, field, error)
    assert [one["name"] for one in (await contas(ana))["contas"]] == [conta["name"], "Outra"]


async def test_a_type_or_a_person_there_is_not_is_refused(casa, ana):
    assert (await create(ana, kind="salary")).status_code == 422
    assert (await create(ana, owners=[1, 99])).status_code == 422
    assert (await contas(ana))["contas"] == []


@pytest.mark.parametrize("written", [
    {},
    {"number": "83261-5"},
    {"number": "832615"},
    {"number": "00083261"},  # without the check digit
    {"agency": "417"},
    {"bank": "banco  LUA"},
    {"bank": "Lua S.A."},
])  # fmt: skip
async def test_the_same_conta_is_not_registered_twice_however_it_is_written(casa, ana, written):
    await made(ana)
    said = (422, "number", "Estes dados já são da conta Conta da Ana: o mesmo banco, a mesma agência e o mesmo número.")
    assert refusal(await create(ana, name="Outra", **written)) == said
    other = await made(ana, name="Outra", number="9")
    assert refusal(await change(ana, other, **{"number": ANAS["number"], **written})) == said


async def test_another_bank_agencia_or_number_is_another_conta(casa, ana):
    await made(ana)
    for n, other in enumerate(({"bank": "Banco Sol"}, {"agency": "0418"}, {"number": "83262-5"}, {"number": ""}, {"number": ""})):
        assert (await create(ana, name=f"Outra {n}", **other)).status_code == 200


async def test_a_known_bank_is_the_same_by_any_of_its_names(casa, ana):
    await made(ana, bank="Nubank")
    assert refusal(await create(ana, name="Outra", bank="Nu Pagamentos S.A."))[1] == "number"
    assert "Nubank" in (await contas(ana))["banks"]


async def test_of_two_changes_to_a_conta_the_second_is_shown_the_first(casa, ana, bruno):
    conta = await made(ana)
    assert (await change(ana, conta, name="Conta nova")).status_code == 200
    answer = await change(bruno, conta, bank="Banco Sol")
    [now] = answer.json()["contas"]["contas"]
    assert (answer.status_code, now["name"], now["bank"]) == (409, "Conta nova", "Banco Lua")
    assert answer.json()["error"] == "Esta conta mudou enquanto você olhava. Confira como ficou."
    assert (await remove(bruno, conta)).status_code == 409


async def test_a_removed_conta_goes_off_the_lists_and_can_be_registered_again(casa, ana, bruno):
    conta = await made(ana)
    assert (await remove(ana, conta)).json()["contas"] == []
    assert (await painel(bruno))["contas"] == []
    assert (await remove(bruno, conta)).status_code == 404
    assert refusal(await card(ana, conta)) == (422, "conta", "Esta conta não está mais na lista. Escolha outra.")
    assert (await made(ana))["id"] != conta["id"]


# --- the cartões it pays ------------------------------------------------------------------------------


async def test_each_conta_has_the_cartoes_it_pays_and_a_cartao_can_move_to_another(casa, ana):
    mine, ours = await made(ana), await made(ana, name="Conta da casa", number="5", owners=[1, 2])
    digits = [{"digits": "1234", "use": "holder", "person": 1}, {"digits": "5678", "use": "additional", "person": None}]
    [cartao] = (await card(ana, mine, digits=digits)).json()["cartoes"]
    assert (cartao["conta"], cartao["digits"]) == (mine["id"], [digits[0] | {"name": "Ana"}, digits[1] | {"name": None}])
    assert [one["cartoes"] for one in (await painel(ana))["contas"]] == [[cartao["id"]], []]
    answer = await ana.patch(f"/api/cartoes/{cartao['id']}", json={"revision": cartao["revision"], "conta": ours["id"]})
    [moved] = answer.json()["cartoes"]
    assert (moved["conta"], moved["digits"], moved["closes"]) == (ours["id"], cartao["digits"], 10)
    assert [one["cartoes"] for one in (await painel(ana))["contas"]] == [[], [cartao["id"]]]


async def test_a_cartao_needs_a_conta(casa, ana):
    answer = await ana.post("/api/cartoes", json={"name": "Lua Azul", "closes": 10, "due": 17})
    assert answer.status_code == 422


async def test_the_same_digits_are_not_on_two_cartoes(casa, ana):
    conta = await made(ana)
    [one] = (await card(ana, conta, digits=[{"digits": "1234", "use": "holder", "person": 1}])).json()["cartoes"]
    again = [{"digits": "9999", "use": "holder", "person": 1}, {"digits": "1234", "use": "virtual", "person": 2}]
    taken = (422, "digits", "O final 1234 já está no cartão Lua Azul.")
    assert refusal(await card(ana, conta, "Folha Verde", digits=again)) == taken
    [_, other] = (await card(ana, conta, "Folha Verde", digits=again[:1])).json()["cartoes"]
    path = f"/api/cartoes/{other['id']}"
    assert refusal(await ana.patch(path, json={"revision": 1, "digits": again})) == taken
    assert refusal(await ana.patch(path, json={"revision": 1, "digits": [again[0], again[0]]})) == (422, "digits", "O final 9999 está repetido.")
    for wrong in ("123", "12a4", "١٢٣٤"):
        said = refusal(await ana.patch(path, json={"revision": 1, "digits": [again[0] | {"digits": wrong}]}))
        assert said == (422, "digits", "Escreva os 4 últimos números do cartão.")
    assert (await ana.patch(path, json={"revision": 1, "digits": [again[0] | {"person": 99}]})).status_code == 422
    # Its own stay its own, and the ones of a cartão that was removed are free.
    assert (await ana.patch(path, json={"revision": 1, "digits": again[:1], "name": "Folha"})).status_code == 200
    await ana.post(f"/api/cartoes/{one['id']}/remove", json={"revision": 1})
    assert (await ana.patch(path, json={"revision": 2, "digits": again})).status_code == 200


async def test_a_conta_that_pays_a_cartao_is_not_removed_until_it_pays_none(casa, ana):
    conta, other = await made(ana), await made(ana, name="Outra", number="5")
    [blue] = (await card(ana, conta)).json()["cartoes"]
    [_, green] = (await card(ana, conta, "Folha Verde")).json()["cartoes"]
    answer = await remove(ana, conta)
    assert (answer.status_code, answer.json()["error"]) == (409, "Esta conta paga os cartões Lua Azul e Folha Verde. Para remover a conta, primeiro passe os cartões para outra conta ou remova os cartões.")
    await ana.patch(f"/api/cartoes/{blue['id']}", json={"revision": 1, "conta": other["id"]})
    answer = await remove(ana, conta)
    assert (answer.status_code, answer.json()["error"]) == (409, "Esta conta paga o cartão Folha Verde. Para remover a conta, primeiro passe o cartão para outra conta ou remova o cartão.")
    await ana.post(f"/api/cartoes/{green['id']}/remove", json={"revision": 1})
    assert [one["name"] for one in (await remove(ana, conta)).json()["contas"]] == ["Outra"]


# --- nheww --------------------------------------------------------------------------------------------


async def test_nheww_knows_names_banks_and_owners_and_never_a_whole_number(casa, ana, bruno):
    conta = await made(ana)
    await made(ana, name="Conta da casa", bank="Banco Sol", agency="3391-7", number="9021", owners=[1, 2], holders=["ANA SOUZA", "BRUNO LIMA"])
    digits = [{"digits": "1234", "use": "holder", "person": 1}, {"digits": "5678", "use": "virtual", "person": 1}, {"digits": "4321", "use": "additional", "person": None}]
    assert (await card(ana, conta, digits=digits)).status_code == 200
    casa.llm.queue(use(("get_faturas", {})), use(("query_ledger", {"sql": "SELECT * FROM ledger"})), say("São duas, Bruno."))
    await write(bruno, "@nheww quais contas a gente tem?", "1")
    await casa.engine.idle()
    shown = casa.llm.last_context
    assert '- "Conta da Ana" · bank "Banco Lua" · of Ana · ends in 2615 · principal account of Ana' in shown
    # All there is of its number are four digits: they are not shown either.
    assert '- "Conta da casa" · bank "Banco Sol" · of Ana and Bruno · principal account of Bruno\n' in shown
    assert '- "Lua Azul" · paid by "Conta da Ana" · closes on day 10 · due on day 17 · ends in 1234 (Ana), 5678 (Ana, virtual), 4321 (additional)' in shown
    sent = str(casa.llm.requests)
    for secret in ("0417", "83261", "3391", "9021", "ANA SOUZA"):
        assert secret not in sent, secret


async def test_no_number_is_written_where_what_was_done_is_noted(casa, ana):
    conta = await made(ana)
    await change(ana, conta, number="55501-2")
    noted = str([tuple(row) for row in casa.db.rows("SELECT args, result FROM audit_log")])
    assert "Conta da Ana" in noted and "83261" not in noted and "55501" not in noted
