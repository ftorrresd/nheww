"""Contas and cartões registered and changed by asking in the conversa (#99): what is done at once, what nheww asks for and what
it never does, and the button that removes one. Over HTTP, with the scripted model."""

# ruff: noqa: F811 - pytest's fixtures are imported, and then asked for by name

from __future__ import annotations

import pytest

from nheww.agent import NO_BUTTON, NO_NUMBERS
from tests.helpers import say, use
from tests.over_http import ana, bruno, casa  # noqa: F401 - fixtures
from tests.test_adding import added
from tests.test_asked_for import asks, last, refused
from tests.test_cartoes import cartoes
from tests.test_conferencias import begin, item
from tests.test_contas import card, change, contas, made, remove
from tests.test_faturas import LUNCH, lua_azul, the_fatura
from tests.test_fixos import items, told
from tests.test_reading import COLUMNS, UNNUMBERED, sent
from tests.test_several import send_all

LUA = {"what": "account", "bank": "Banco Lua", "kind": "checking"}
CARD = {"what": "card", "name": "Banco Lua", "closes": 3, "due": 10}
FILL = "Para completar com a agência e o número, toque em Editar."


async def names(phone) -> list[str]:
    return [one["name"] for one in (await contas(phone))["contas"]]


async def cards(phone) -> list[dict]:
    return (await cartoes(phone))["cartoes"]


# --- a new conta -----------------------------------------------------------------------------------------


async def test_a_conta_is_registered_at_once_and_its_line_opens_it(casa, ana, bruno):
    result = await asks(casa, ana, "cadastra minha conta corrente do Banco Lua", "save_account", **LUA)
    assert result["your_reply"].startswith('"-"')
    [conta] = (await contas(bruno))["contas"]
    assert (conta["name"], conta["bank"], conta["kind"], conta["owners"], conta["changed_by"]) == ("Banco Lua", "Banco Lua", "checking", [1], "Ana")
    assert await last(bruno) == (
        f"✅ Conta cadastrada: Banco Lua, conta corrente de Ana. É a principal de Ana. {FILL}",
        {"of": "conta", "id": conta["id"], "removing": False},
    )


async def test_a_second_one_is_nobodys_principal_and_nothing_says_it_is(casa, ana):
    await made(ana)
    await asks(casa, ana, "cadastra a poupança do nu, minha e do Bruno, chama Reserva", "save_account", what="account", bank="Nu", kind="savings", name="Reserva", owners=["Ana", "Bruno"])
    assert (await last(ana))[0] == f"✅ Conta cadastrada: Reserva, Nubank, poupança de Ana e Bruno. {FILL}"
    assert [one["principal_of"] for one in (await contas(ana))["contas"]] == [[1], []]


async def test_the_type_is_asked_for_and_the_answer_is_enough(casa, ana):
    question = {"question": "É corrente, poupança ou investimento, Ana?", "options": ["Corrente", "Poupança", "Investimento"]}
    await told(casa, ana, "cadastra minha conta do Banco Lua", use(("save_account", LUA)), use(("ask_question", question)))
    assert "they did not say the type" in refused(casa) and await names(ana) == []
    asked = (await items(ana))[-1]["id"]
    casa.llm.queue(use(("save_account", LUA | {"kind": "savings"})), say("-"))
    await ana.post("/api/conversa", json={"key": "the-answer", "text": "poupança", "reply_to": asked})
    await casa.engine.idle()
    assert [one["kind"] for one in (await contas(ana))["contas"]] == ["savings"]


@pytest.mark.parametrize(("more", "unsaid"), [
    ({"bank": "Banco Sol"}, "the bank"),
    ({"bank": None}, "the bank"),
    ({"owners": ["Ana", "Bruno"]}, "that it is of Bruno"),
])  # fmt: skip
async def test_nothing_is_made_up(casa, ana, more, unsaid):
    await asks(casa, ana, "cadastra minha conta corrente do Banco Lua", "save_account", **LUA | more)
    assert unsaid in refused(casa) and await names(ana) == []


async def test_the_one_that_is_there_is_not_registered_twice(casa, ana):
    await made(ana)
    await asks(casa, ana, "cadastra minha conta corrente do Banco Lua", "save_account", **LUA | {"name": "Banco Lua"})
    assert "one called 'Conta da Ana' already" in refused(casa)
    await asks(casa, ana, "cadastra minha conta corrente do Banco Lua, chama conta da ana", "save_account", **LUA | {"name": "conta da ana"})
    assert "already" in refused(casa) and await names(ana) == ["Conta da Ana"]
    # Another of the same bank is another conta.
    await asks(casa, ana, "cadastra minha poupança do Banco Lua", "save_account", **LUA | {"kind": "savings"})
    await asks(casa, ana, "cadastra a poupança do Bruno no Banco Lua", "save_account", **LUA | {"kind": "savings", "owners": ["Bruno"]})
    assert await names(ana) == ["Conta da Ana", "Banco Lua", "Poupança Banco Lua"]


# --- its numbers -----------------------------------------------------------------------------------------

WRITTEN = "cadastra minha conta corrente do Banco Lua, agência 0417, conta 83261-5"


async def test_an_agencia_and_a_number_that_somebody_writes_are_not_registered(casa, ana):
    await asks(casa, ana, WRITTEN, "save_account", **LUA)
    [conta] = (await contas(ana))["contas"]
    assert (conta["agency"], conta["number"]) == ("", "")
    text, opens = await last(ana)
    assert text.endswith(FILL) and opens["id"] == conta["id"]


@pytest.mark.parametrize("more", [{"number": "83261-5"}, {"agency": "0417"}, {"name": "conta 83261-5"}, {"bank": "Banco Lua, agência 0417"}])
async def test_not_even_when_the_model_passes_them_and_no_log_has_them(casa, ana, more):
    await asks(casa, ana, WRITTEN, "save_account", **LUA | more)
    said = refused(casa)
    noted = str([tuple(row) for row in casa.db.rows("SELECT args, result FROM audit_log")])
    assert await names(ana) == []
    for text in (said, noted):
        assert "83261" not in text and "0417" not in text


@pytest.mark.parametrize("text", [
    "Conta da Ana no Banco Lua: agência 0417, conta 83261-5", "A agência da Ana é a 0417", "conta corrente 832615 da Ana", "ag. 0417 c/c 83.261-5",
    "Conta do Bruno, número 83261 5", "O cartão da Ana é o 5105 1051 0510 1234",
])  # fmt: skip
async def test_they_are_no_memoria_either_and_no_log_has_them(casa, ana, text):
    await asks(casa, ana, WRITTEN, "remember", text=text)
    assert "form" in refused(casa) and (await ana.get("/api/notes")).json()["notes"] == []
    assert not [one for one in await items(ana) if "Memória" in (one["text"] or "")]
    kept = refused(casa) + str([tuple(row) for row in casa.db.rows("SELECT args, result FROM audit_log")])
    for number in ("0417", "83261", "83.261", "0510"):
        assert number not in kept


@pytest.mark.parametrize("text", [
    "A conta de luz é uns 250 reais", "O aluguel é R$ 2.400,00 na conta do Banco Lua", "O final 1234 é da Ana", "A viagem é em 10/12/2026", "Desde 2026 a conta de água vem 1200 por ano",
    "A agência de viagens cobra 1500 de taxa", "O telefone da Ronalda é 11 98765-4321", "A conta de luz passou de 12000 reais em 2026",
])  # fmt: skip
async def test_other_numbers_are_remembered_as_ever(casa, ana, text):
    result = await asks(casa, ana, f"nheww, lembra: {text}", "remember", text=text)
    assert result["ok"] and [one["text"] for one in (await ana.get("/api/notes")).json()["notes"]] == [text]


async def test_no_log_has_them_whatever_the_model_called(casa, ana):
    lunch = {"kind": "expense", "amount": 1200, "description": "Pix para a conta 83261-5", "counterparty": "Ronalda", "category": "Casa", "method": "pix", "notes": "agência 0417"}
    await asks(casa, ana, "1200 pra Ronalda na agência 0417, conta 83261-5", "record_transaction", **lunch)
    [(args, result)] = [tuple(row) for row in casa.db.rows("SELECT args, result FROM audit_log")]
    assert args["amount"] == 1200 and args["description"] == "Pix para a conta •••" and "0417" not in str(args)
    assert "83261" not in result and "0417" not in result


ENTRY = {"kind": "expense", "amount": 90, "counterparty": "Sabor Mineiro", "category": "Restaurantes"}


@pytest.mark.parametrize("question", ["Qual é a agência e o número da conta, Ana?", "Me diz os 4 últimos dígitos do cartão, Ana?", "Quais os finais do cartão?"])
async def test_no_question_about_a_lancamento_asks_for_the_numbers(casa, ana, question):
    await told(casa, ana, "90 no Sabor Mineiro", use(("ask_question", {"question": question, "entry": ENTRY})), say("-"))
    assert "never asked for" in refused(casa)


@pytest.mark.parametrize("question", ["O que foi o pagamento na agência Sol, Ana?", "Foi na agência de viagens ou no Sabor Mineiro?", "Foi no cartão da Ana, o de final 1234?"])
async def test_a_question_that_only_speaks_of_them_goes_through(casa, ana, question):
    await told(casa, ana, "90 no Sabor Mineiro", use(("ask_question", {"question": question, "entry": ENTRY})))
    assert question in [one["text"] for one in await items(ana)]


@pytest.mark.parametrize("asking", [
    "✅ Cadastrei, Ana. Agora me passe a agência e o número da conta.", "✅ Cadastrei, Ana. Qual é a agência?", "✅ Cadastrei. Quais são os últimos dígitos do cartão?",
    "✅ Cadastrei, Ana. Preciso da agência e do número da conta.", "✅ Cadastrei. Pode mandar o número da conta, Ana?",
])  # fmt: skip
async def test_a_reply_asks_for_them_in_no_words(casa, ana, asking):
    fine = "✅ Cadastrei, Ana. A agência e o número da conta você escreve em Editar."
    await told(casa, ana, "@nheww cadastra minha conta corrente do Banco Lua", use(("save_account", LUA)), say(asking), say(fine))
    texts = [one["text"] for one in await items(ana)]
    assert asking not in texts and fine in texts


@pytest.mark.parametrize("fine", [
    "✅ Cadastrei, Ana. Para completar com a agência e o número da conta, toque em Editar.", "✅ Cadastrei, Ana. Só faltam a agência e o número da conta, em Editar. Qual cartão ela paga?",
])  # fmt: skip
async def test_a_reply_may_say_where_the_numbers_go(casa, ana, fine):
    await told(casa, ana, "@nheww cadastra minha conta corrente do Banco Lua", use(("save_account", LUA)), say(fine))
    assert fine in [one["text"] for one in await items(ana)]


async def test_what_a_person_wrote_in_the_form_the_model_never_sees(casa, ana):
    conta = await made(ana)
    await asks(casa, ana, "a conta da Ana agora chama Salário", "save_account", what="account", change="Conta da Ana", name="Salário")
    [now] = (await contas(ana))["contas"]
    assert (now["name"], now["agency"], now["number"], now["holders"]) == ("Salário", conta["agency"], conta["number"], conta["holders"])
    sent = str(casa.llm.requests)
    assert "ends in 2615" in sent and "0417" not in sent and "83261" not in sent


@pytest.mark.parametrize("question", [
    "Qual é a agência e o número da conta, Ana?", "Qual o número da sua conta?", "Quais são os 4 últimos dígitos do cartão?",
    "Qual é o final do cartão?", "Quais os últimos números do seu cartão?",
])  # fmt: skip
async def test_nheww_never_asks_for_them(casa, ana, question):
    before = len(await items(ana))
    await asks(casa, ana, "cadastra minha conta do Banco Lua", "ask_question", question=question)
    assert "never asked for in the chat" in refused(casa)
    assert not [one for one in (await items(ana))[before:] if one["text"] == question]


async def test_other_questions_go_on_as_they_were(casa, ana):
    await told(casa, ana, "cadastra minha conta do Banco Lua", use(("ask_question", {"question": "Qual é o tipo da conta, Ana?"})))
    assert (await items(ana))[-1]["text"] == "Qual é o tipo da conta, Ana?"


async def test_for_the_number_of_one_that_is_there_nheww_gives_the_form(casa, ana, bruno):
    conta = await made(ana, agency="", number="")
    await asks(casa, ana, "o número da conta da Ana é 83261-5", "save_account", what="account", change="Conta da Ana", open_form=True)
    assert await last(bruno) == (
        "Agência, número e conta principal você muda no formulário da Conta da Ana. Toque em Editar.",
        {"of": "conta", "id": conta["id"], "removing": False},
    )
    assert (await contas(ana))["contas"] == [conta]
    assert not [one for one in await items(ana) if "❌" in one["text"]]


# --- a new cartão ----------------------------------------------------------------------------------------


async def test_a_cartao_is_registered_under_the_conta_of_its_bank(casa, ana, bruno):
    await made(ana, name="Conta do Sol", bank="Banco Sol", number="1")
    conta = await made(ana)
    await asks(casa, ana, "cadastra o cartão do Banco Lua, fecha dia 3 e vence dia 10", "save_account", **CARD)
    [cartao] = await cards(bruno)
    assert (cartao["name"], cartao["conta"], cartao["closes"], cartao["due"], cartao["digits"]) == ("Banco Lua", conta["id"], 3, 10, [])
    assert await last(bruno) == (
        "✅ Cartão cadastrado: Banco Lua, fecha no dia 3 e vence no dia 10, pago pela Conta da Ana. Para completar com os finais, toque em Editar.",
        {"of": "cartao", "id": cartao["id"], "removing": False},
    )


async def test_the_bank_may_have_been_said_just_before(casa, ana):
    await made(ana, name="Conta do Sol", bank="Banco Sol", number="1")
    await asks(casa, ana, "cadastra minha conta corrente do Banco Lua", "save_account", **LUA)
    await asks(casa, ana, "e o cartão dela, fecha dia 3 e vence dia 10", "save_account", what="card", closes=3, due=10, paid_by="Banco Lua")
    [cartao] = await cards(ana)
    assert (cartao["name"], cartao["conta"]) == ("Banco Lua", 2)


@pytest.mark.parametrize("more", [{"paid_by": "conta do Banco Sol"}, {"bank": "Banco Sol"}, {}])
async def test_the_only_conta_does_not_pay_a_cartao_of_another_bank_unless_they_say_so(casa, ana, more):
    await made(ana)
    sol = CARD | {"name": "Banco Sol"}
    question = {"question": "Qual conta paga o cartão do Banco Sol, Ana?", "options": ["Conta da Ana", "Outra conta"]}
    await told(casa, ana, "cadastra o cartão do Banco Sol, pago pela conta do Banco Sol, fecha dia 3 e vence dia 10", use(("save_account", sol | more)), use(("ask_question", question)))
    assert "is not their only account" in refused(casa) and await cards(ana) == []
    asked = (await items(ana))[-1]["id"]
    casa.llm.queue(use(("save_account", sol | {"paid_by": "Conta da Ana"})), say("-"))
    await ana.post("/api/conversa", json={"key": "the-answer", "text": "Conta da Ana", "reply_to": asked})
    await casa.engine.idle()
    assert [(one["name"], one["conta"]) for one in await cards(ana)] == [("Banco Sol", 1)]


@pytest.mark.parametrize("more", [{"name": "Azul"}, {"paid_by": "minha conta"}, {"paid_by": "a corrente da Ana"}, {"bank": "Lua"}, {"name": "Lua"}])
async def test_the_only_conta_pays_it_when_nothing_says_that_it_is_another(casa, ana, more):
    await made(ana)
    await asks(casa, ana, "cadastra meu cartão, da minha conta, fecha dia 3 e vence dia 10", "save_account", **CARD | more)
    assert [one["conta"] for one in await cards(ana)] == [1]


async def test_the_last_four_that_somebody_says_are_registered(casa, ana):
    await made(ana)
    await asks(casa, ana, "cadastra o cartão do Banco Lua, final 1234, fecha dia 3 e vence dia 10", "save_account", **CARD | {"digits": "1234"})
    [cartao] = await cards(ana)
    assert [(one["digits"], one["use"], one["person"]) for one in cartao["digits"]] == [("1234", "holder", 1)]
    assert (await last(ana))[0].endswith("pago pela Conta da Ana. Final 1234.")


@pytest.mark.parametrize("said", ["o cartão", "o cartão 5105 1051 0510 1234", "o cartão 5105105105101234", "o cartão 5105-1051-0510-1234"])
async def test_and_never_out_of_a_whole_number(casa, ana, said):
    await made(ana)
    await asks(casa, ana, f"cadastra {said} do Banco Lua, fecha dia 3 e vence dia 10", "save_account", **CARD | {"digits": "1234"})
    assert "Leave `digits` out" in refused(casa) and await cards(ana) == []


async def test_what_a_cartao_lacks_is_asked_for_all_at_once(casa, ana):
    await made(ana)
    await made(ana, name="Conta do Sol", bank="Banco Sol", number="1")
    await asks(casa, ana, "cadastra meu cartão Azul", "save_account", **CARD | {"name": "Azul", "paid_by": "Conta do Sol"})
    error = refused(casa)
    assert "which account pays it" in error and "the day its bill closes nor the day it is due" in error and await cards(ana) == []


async def test_without_a_conta_there_is_none_to_pay_it(casa, ana):
    await asks(casa, ana, "cadastra o cartão do Banco Lua, fecha dia 3 e vence dia 10", "save_account", **CARD)
    assert "a card needs the account that pays it" in refused(casa) and await cards(ana) == []


async def test_it_is_not_due_on_the_day_it_closes_nor_called_as_another(casa, ana):
    conta = await made(ana)
    await asks(casa, ana, "cadastra o cartão do Banco Lua, fecha dia 3 e vence dia 3", "save_account", **CARD | {"due": 3})
    assert "not due on the day it closes" in refused(casa)
    await card(ana, conta, "Banco Lua")
    await asks(casa, ana, "cadastra o cartão do Banco Lua, fecha dia 3 e vence dia 10", "save_account", **CARD)
    assert "one called 'Banco Lua' already" in refused(casa) and len(await cards(ana)) == 1


async def test_the_first_one_takes_what_was_bought_without_a_cartao_and_says_so(casa, ana):
    await made(ana)
    await added(ana, method="credit_card")
    await asks(casa, ana, "cadastra o cartão do Banco Lua, fecha dia 3 e vence dia 10", "save_account", **CARD)
    assert "A compra no crédito que estava sem cartão agora está nele." in (await last(ana))[0]
    assert (await cartoes(ana))["loose"] == 0


async def test_a_fatura_that_waits_for_its_cartao_goes_on(casa, ana):
    await lua_azul(ana)
    await send_all(casa, ana, the_fatura(LUNCH, total=45, number="5555444433334321"))
    [file] = (await item(ana))["conferencia"]["readings"]
    assert file["asks"] == "new_cartao"
    said = {"what": "card", "name": "Lua Nova", "closes": 28, "due": 5, "digits": "4321"}
    await asks(casa, ana, "cadastra o cartão Lua Nova, final 4321, fecha dia 28 e vence dia 5", "save_account", **said)
    [conferencia] = [one for one in await items(ana) if one.get("conferencia")]
    seen = await begin(casa, ana, conferencia)
    assert [one["conta"] for one in seen["conferencia"]["extratos"]] == ["Lua Nova"]


async def test_an_extrato_that_waits_may_be_of_the_new_conta(casa, ana):
    casa.llm.recognised, casa.llm.columns = [{"is": "extrato", "bank": "Banco Lua", "contas": []}], [COLUMNS]
    [file] = (await sent(casa, ana, UNNUMBERED))["conferencia"]["readings"]
    assert (file["asks"], file["contas"]) == ("new_conta", [])
    await asks(casa, ana, "cadastra minha conta corrente do Banco Lua", "save_account", **LUA)
    [conferencia] = [one for one in await items(ana) if one.get("conferencia")]
    [file] = conferencia["conferencia"]["readings"]
    assert [one["name"] for one in file["contas"]] == ["Banco Lua"]


# --- a change --------------------------------------------------------------------------------------------


async def test_a_conta_changes_and_the_line_says_what_it_was_and_whose_principal_moved(casa, ana):
    conta = await made(ana)
    await made(ana, name="Conta do Sol", bank="Banco Sol", number="1")
    await asks(casa, ana, "a conta da Ana é poupança, e é do Bruno também", "save_account", what="account", change="Conta da Ana", kind="savings", owners=["Ana", "Bruno"])
    assert await last(ana) == (
        "✅ Conta alterada: Conta da Ana. Tipo: antes Conta corrente, agora Poupança. De quem é: antes Ana, agora Ana e Bruno."
        " A conta principal de Ana agora é “Conta do Sol”.",
        {"of": "conta", "id": conta["id"], "removing": False},
    )
    await asks(casa, ana, "a conta da Ana é poupança", "save_account", what="account", change="Conta da Ana", kind="savings")
    assert "it is so already" in refused(casa)
    assert (await contas(ana))["contas"][0]["revision"] == conta["revision"] + 1


async def test_nobody_is_taken_off_a_conta_without_a_word(casa, ana):
    await made(ana, name="Conta da casa", owners=[1, 2])
    await asks(casa, ana, "a conta da casa agora se chama Contas", "save_account", what="account", change="Conta da casa", name="Contas", owners=["Ana"])
    assert "take Bruno off it" in refused(casa) and await names(ana) == ["Conta da casa"]
    await asks(casa, ana, "a conta da casa agora é só minha", "save_account", what="account", change="Conta da casa", owners=["Ana"])
    assert (await contas(ana))["contas"][0]["owners"] == [1]


async def test_a_cartao_changes_and_keeps_the_digits_it_has(casa, ana):
    conta = await made(ana)
    sol = await made(ana, name="Conta do Sol", bank="Banco Sol", number="1")
    await card(ana, conta, digits=[{"digits": "1234", "use": "holder", "person": 1}])
    await asks(casa, ana, "o Lua Azul agora vence dia 20 e quem paga é a do Banco Sol, tem também o final 5678", "save_account", what="card", change="Lua Azul", due=20, paid_by="Banco Sol", digits="5678")
    assert (await last(ana))[0] == (
        "✅ Cartão alterado: Lua Azul. Vence no dia: antes 17, agora 20. Conta que paga: antes Conta da Ana, agora Conta do Sol."
        " Finais: antes 1234, agora 1234 e 5678. As faturas que já fecharam ficam como estão."
    )
    [now] = await cards(ana)
    assert (now["closes"], now["due"], now["conta"], [one["digits"] for one in now["digits"]]) == (10, 20, sol["id"], ["1234", "5678"])
    await asks(casa, ana, "muda o vencimento do Lua Azul, final 1234", "save_account", what="card", change="Lua Azul", due=25)
    assert "that due day" in refused(casa)


async def test_which_of_two_is_asked(casa, ana):
    await made(ana)
    await made(ana, name="Reserva", kind="savings", number="1")
    await asks(casa, ana, "a do Banco Lua agora chama Lua", "save_account", what="account", change="Banco Lua", name="Lua")
    assert "it may be any of 'Conta da Ana', 'Reserva'" in refused(casa).replace('"', "'")


async def test_a_reply_does_not_ask_for_the_numbers_either(casa, ana):
    await told(
        casa, ana, "@nheww cadastra minha conta corrente do Banco Lua", use(("save_account", LUA)),
        say("✅ Cadastrei, Ana. Agora me passe a agência e o número da conta."), say("✅ Cadastrei, Ana. A agência e o número da conta você escreve no formulário dela."),
    )  # fmt: skip
    assert NO_NUMBERS in [message["content"] for message in casa.llm.requests[-1]]
    assert not [one for one in await items(ana) if "me passe" in (one["text"] or "")]


async def test_a_form_is_nothing_to_confirm(casa, ana):
    await made(ana)
    form = use(("save_account", {"what": "account", "change": "Conta da Ana", "open_form": True}))
    await told(casa, ana, "@nheww muda o número da minha conta", form, say("É só confirmar no botão abaixo, Ana."), say("-"))
    assert NO_BUTTON in [message["content"] for message in casa.llm.requests[-1]]
    assert not [one for one in await items(ana) if "confirmar" in (one["text"] or "")]


# --- removing --------------------------------------------------------------------------------------------


async def test_a_conta_and_a_cartao_are_removed_with_the_button_alone(casa, ana, bruno):
    conta = await made(ana)
    await card(ana, conta)
    await asks(casa, ana, "tira a conta da Ana", "offer_removal", what="account", name="Conta da Ana")
    assert "this account pays" in refused(casa) and "Lua Azul" in refused(casa) and (await items(ana))[-1]["opens"] is None

    [cartao] = await cards(ana)
    await asks(casa, ana, "tira o cartão Lua Azul", "offer_removal", what="card", name="Lua Azul")
    assert await last(bruno) == ("Remover o cartão Lua Azul?", {"of": "cartao", "id": cartao["id"], "removing": True})
    assert len(await cards(ana)) == 1
    await bruno.post(f"/api/cartoes/{cartao['id']}/remove", json={"revision": cartao["revision"]})
    assert await last(ana) == ("Bruno removeu o cartão Lua Azul.", None)

    await asks(casa, ana, "tira a conta da Ana", "offer_removal", what="account", name="Conta da Ana")
    assert await last(bruno) == ("Remover a Conta da Ana?", {"of": "conta", "id": conta["id"], "removing": True})
    assert await names(ana) == ["Conta da Ana"]
    assert (await remove(ana, conta)).status_code == 200
    assert await last(ana) == ("Ana removeu a Conta da Ana.", None)


async def test_there_is_no_button_for_one_that_is_not_there(casa, ana):
    for what in ("account", "card"):
        await asks(casa, ana, "tira isso", "offer_removal", what=what, name="Banco Lua")
        assert "registered yet" in refused(casa) and (await items(ana))[-1]["opens"] is None


async def test_somebody_who_has_the_form_open_is_told_of_the_change(casa, ana, bruno):
    conta = await made(ana)
    await asks(casa, ana, "a conta da Ana agora chama Salário", "save_account", what="account", change="Conta da Ana", name="Salário")
    assert (await change(bruno, conta, bank="Banco Sol")).status_code == 409


async def test_nothing_is_registered_in_the_turn_that_asks(casa, ana):
    calls = ("ask_question", {"question": "É corrente ou poupança?"}), ("save_account", LUA)
    await told(casa, ana, "cadastra a conta corrente do Banco Lua", use(*calls))
    assert await names(ana) == []
