"""Extratos in every format (#80): from the file that Ana sends to the movimentos of a conferência. Over HTTP, as two phones
would, with a scripted model. What a line has: test_printed.py. What becomes of a movimento then: test_conferencias.py."""

from __future__ import annotations

import asyncio

import pytest

from nheww.llm import OutOfCredits
from tests.extratos import ofx
from tests.helpers import mechanical, rows_with, say, told, use
from tests.office import xlsx
from tests.over_http import ana, bruno, casa, with_people  # noqa: F401 - fixtures
from tests.pdfs import pdf, scanned
from tests.phones import write
from tests.pictures import drawn, receipt
from tests.test_conferencias import begin, conta, item, items, page
from tests.test_deletion import delete
from tests.test_files import send
from tests.words import docx, p, r

# ruff: noqa: F811 - pytest's fixtures are imported, and then asked for by name

EXTRATO = {"is": "extrato", "bank": "", "contas": [1]}
ONE_COLUMN = """Extrato Conta Corrente
Conta ;1234567-8
Período ;01/11/2026 a 30/11/2026

Data Lançamento;Histórico;Descrição;Valor;Saldo
05/11/2026;Compra no débito;SABOR MINEIRO;-45,00;955,00
06/11/2026;Pix recebido;HORIZONTE AZUL;1.200,00;2.155,00
"""
UNNUMBERED = ONE_COLUMN.replace("Conta ;1234567-8", "Conta ;")
COLUMNS = {"statement": True, "day": 1, "amount": 4, "texts": [2, 3], "balance": 5, "first_line": 5, "last_line": 6}
TWO_COLUMNS = """;Extrato de: Ag: 1 | Conta: 1234567-8 | Entre 01/11/2026 e 30/11/2026;;;;
Data;Histórico;Docto.;Crédito (R$);Débito (R$);Saldo (R$);
04/11/2026;SALDO ANTERIOR;;;;1.000,00;
05/11/2026;PIX ENVIADO;1614247;;45,00;955,00;
;DES: RONALDA SOUZA 04/11;;;;;
06/11/2026;PIX RECEBIDO;1637088;1.200,00;;2.155,00;
;Total;;1.200,00;45,00;2.155,00;
"""
IN_AND_OUT = {"statement": True, "day": 1, "money_in": 4, "money_out": 5, "texts": [2], "balance": 6, "first_line": 3, "last_line": 7}
LINES = [
    "Banco Lua", "Conta 1234567-8", "04/11 SALDO ANTERIOR 1.000,00", "05/11 COMPRA SABOR MINEIRO 45,00-", "06/11 PIX HORIZONTE AZUL 1.200,00",
    "06/11 SALDO FINAL 2.155,00",
]  # fmt: skip
READ = [("2026-11-05", "45,00", "out"), ("2026-11-06", "1.200,00", "in")]


async def sent(casa, phone, data: bytes | str, *, key: str = "1", text: str = "", name: str = "extrato.csv") -> dict | None:
    """Send a file. -> the item of the conferência, once nheww has nothing more to do."""
    answer = await send(phone, data.encode() if isinstance(data, str) else data, key=key, text=text, name=name)
    assert answer.status_code == 201, answer.text
    await casa.engine.idle()
    return await item(phone)


async def there(phone, given: dict) -> list[tuple[str, str, str]]:
    return [(one["date"], one["amount"], one["way"]) for one in (await page(phone, given))["movimentos"]]


async def registered(ana, casa, *recognised: dict) -> None:
    await conta(ana)
    casa.llm.recognised = list(recognised) or [EXTRATO]


# Both balances are 0,00, because the bank invests what is left every day.
ZEROS = """Data;Lançamento;Detalhes;Valor;Tipo
30/10/2026;Saldo Anterior;;0,00;
05/11/2026;Pix - Recebido;HORIZONTE AZUL;1.200,00;Entrada
05/11/2026;BB Rende Fácil;Rende Facil;-1.200,00;Saída
05/11/2026;Saldo do dia;;0,00;
06/11/2026;BB Rende Fácil;Rende Facil;45,00;Entrada
06/11/2026;Compra com Cartão;SABOR MINEIRO;-45,00;Saída
30/11/2026;S A L D O;;0,00;
"""
WITH_A_WAY = {"statement": True, "day": 1, "amount": 4, "way": 5, "texts": [2, 3], "first_line": 2, "last_line": 8}


async def test_a_balance_of_zero_is_one_and_the_sum_is_checked_with_it(casa, ana):
    await registered(ana, casa)
    casa.llm.columns = [WITH_A_WAY]
    [extrato] = (await sent(casa, ana, ZEROS))["conferencia"]["extratos"]
    assert (extrato["count"], extrato["off"]) == (4, "0,00")


async def test_and_a_row_that_is_missing_is_seen_by_it(casa, ana):
    await registered(ana, casa)
    casa.llm.columns = [WITH_A_WAY | {"last_line": 7}] * 3
    short = ZEROS.replace("06/11/2026;BB Rende Fácil;Rende Facil;45,00;Entrada\n", "")
    [extrato] = (await sent(casa, ana, short))["conferencia"]["extratos"]
    assert extrato["off"] not in ("0,00", None)


async def test_what_a_day_came_to_is_no_balance(casa, ana):
    """Some banks have a "Saldo do dia" that is only what came in that day less what went out."""
    await registered(ana, casa)
    casa.llm.columns = [COLUMNS | {"last_line": 8}]
    net = """Extrato Conta Corrente
Conta ;1234567-8
Período ;01/11/2026 a 30/11/2026

Data Lançamento;Histórico;Descrição;Valor;Saldo do dia
05/11/2026;Compra no débito;SABOR MINEIRO;-45,00;-45,00
06/11/2026;Pix recebido;HORIZONTE AZUL;1.200,00;1.100,00
06/11/2026;Pix enviado;RONALDA SOUZA;-100,00;1.100,00
09/11/2026;Compra no débito;SABOR MINEIRO;-30,00;-30,00
"""
    [extrato] = (await sent(casa, ana, net))["conferencia"]["extratos"]
    assert (extrato["count"], extrato["off"]) == (4, None)


# --- every format --------------------------------------------------------------------------------------


@pytest.mark.parametrize(("data", "said"), [(ONE_COLUMN, COLUMNS), (TWO_COLUMNS, IN_AND_OUT)], ids=["one-column", "debit-and-credit"])
async def test_a_csv_is_read_the_right_way_around(casa, ana, data, said):
    await registered(ana, casa)
    casa.llm.columns = [said]
    given = await sent(casa, ana, data)
    assert await there(ana, given) == READ
    [extrato] = given["conferencia"]["extratos"]
    assert (extrato["conta"], extrato["off"], extrato["count"], given["conferencia"]["readings"]) == ("Nubank da Ana", "0,00", 2, [])
    assert len(casa.llm.read) == 1 and casa.llm.requests == []  # the program read the rows, and nothing was recorded the old way


FILES = {
    "csv": lambda: ONE_COLUMN.encode(),
    "sheet": lambda: xlsx({"Extrato": [["Data", "Histórico", "Valor", "Saldo"], ["05/11/2026", "SABOR MINEIRO", -45, 955], ["06/11/2026", "HORIZONTE AZUL", 1200, 2155]]}),
    "pdf": lambda: pdf([LINES]),
    "scanned": lambda: scanned(drawn()),
    "word": lambda: docx(*[p(r(line)) for line in LINES]),
    "text": lambda: "\n".join(LINES).encode(),
    "photo": lambda: receipt("JPEG"),
}


@pytest.mark.parametrize("kind", FILES)
async def test_an_extrato_in_every_format_opens_a_conferencia(casa, ana, kind):
    await registered(ana, casa)
    if kind == "csv":
        casa.llm.columns = [COLUMNS]
    if kind == "sheet":
        casa.llm.columns = [{"statement": True, "day": 1, "amount": 3, "texts": [2], "balance": 4, "first_line": 2, "last_line": 3}]
    if kind == "scanned":
        casa.llm.pages = ["\n".join(LINES)]
    if kind == "photo":
        casa.llm.pages = ["TYPE: bank account statement\nOTHER DETAILS: Conta 1234567-8", "\n".join(LINES)]
    given = await sent(casa, ana, FILES[kind](), name="")
    assert await there(ana, given) == READ
    assert given["conferencia"]["extratos"][0]["off"] == "0,00"
    assert casa.llm.requests == []


async def test_a_photo_of_a_receipt_is_no_extrato_and_is_looked_at_once(casa, ana):
    await conta(ana)
    casa.llm.queue(say("Vi a foto, Ana."))
    assert await sent(casa, ana, receipt("JPEG"), name="") is None
    assert len(casa.llm.looked) == 1 and casa.llm.shown == []


@pytest.mark.parametrize("data", ["Data;Onde;Valor\n05/11/2026;Feira;45,00\n06/11/2026;Farmácia;12,00\n", pdf([["Boleto", "Escola Girassol", "Vencimento 10/11/2026", "Valor 780,00", "Fatura 12"]])], ids=["list", "boleto"])
async def test_what_is_none_goes_the_way_it_always_went(casa, ana, data):
    await conta(ana)
    casa.llm.recognised = [{"is": "other"}]
    casa.llm.queue(*[say("Li, Ana.")] * 4)
    assert await sent(casa, ana, data, name="") is None
    assert "Li, Ana." in await told(casa) and len(casa.llm.shown) == 1 and casa.llm.requests


# --- what nheww asks ------------------------------------------------------------------------------------


@pytest.mark.parametrize("unsure", [{"is": "unsure", "contas": [1]}, "não sei", RuntimeError("fora do ar")])
async def test_when_nheww_cannot_tell_it_asks_before_it_reads(casa, ana, bruno, unsure):
    await registered(ana, casa, unsure)
    given = await sent(casa, ana, ONE_COLUMN)
    [file] = given["conferencia"]["readings"]
    assert (file["asks"], file["file"], file["lines"]) == ("is_one", "extrato.csv", 0) and casa.llm.read == []
    casa.llm.columns = [COLUMNS]
    assert (await bruno.post(f"/api/conferencias/files/{file['id']}/is-extrato", json={"answer": True})).status_code == 204
    await casa.engine.idle()
    assert await there(ana, given) == READ


async def test_and_with_no_it_is_read_as_any_other_file(casa, ana, bruno):
    await registered(ana, casa, {"is": "unsure"})
    [file] = (await sent(casa, ana, ONE_COLUMN))["conferencia"]["readings"]
    casa.llm.queue(*[say("Li a planilha, Ana.")] * 4)
    assert (await bruno.post(f"/api/conferencias/files/{file['id']}/is-extrato", json={"answer": False})).status_code == 204
    await casa.engine.idle()
    assert await item(ana) is None and "Certo, não é um extrato." in await told(casa) and "Li a planilha, Ana." in await told(casa)
    assert len(casa.llm.shown) == 1  # nobody is asked again
    assert (await bruno.post(f"/api/conferencias/files/{file['id']}/is-extrato", json={"answer": False})).status_code == 404


async def test_which_conta_it_is_of_is_asked_while_it_is_read(casa, ana):
    await conta(ana)
    other = await conta(ana, name="Lua da Ana", bank="Banco Lua", number="777-1")
    casa.llm.recognised, casa.llm.columns = [{"is": "extrato", "contas": [1, 2]}], [COLUMNS]
    given = await sent(casa, ana, UNNUMBERED)
    [file] = given["conferencia"]["readings"]
    assert (file["asks"], file["read"], [one["name"] for one in file["contas"]]) == ("conta", True, ["Nubank da Ana", "Lua da Ana"])
    assert (await ana.post(f"/api/conferencias/files/{file['id']}/conta", json={"answer": 99})).status_code == 409
    await ana.post(f"/api/conferencias/files/{file['id']}/conta", json={"answer": other})
    assert (await item(ana))["conferencia"]["extratos"][0]["conta"] == "Lua da Ana" and await there(ana, given) == READ


async def test_the_words_the_number_and_the_only_conta_say_which_it_is(casa, ana):
    await conta(ana)
    await conta(ana, name="Lua da Ana", bank="Banco Lua", number="777-1")
    casa.llm.recognised, casa.llm.columns = [{"is": "extrato", "contas": [2]}, {"is": "extrato", "contas": [2]}], [COLUMNS, COLUMNS]
    given = await sent(casa, ana, ONE_COLUMN)
    assert given["conferencia"]["extratos"][0]["conta"] == "Nubank da Ana"  # its number is in the file, whatever the model says
    await ana.post(f"/api/conferencias/{given['conferencia']['id']}/discard")
    given = await sent(casa, ana, UNNUMBERED, key="2", text="extrato da minha conta do Banco Lua")
    assert given["conferencia"]["extratos"][0]["conta"] == "Lua da Ana"
    assert "extrato da minha conta do Banco Lua" in casa.llm.shown[-1] and "1234567" not in casa.llm.shown[0]


async def test_one_of_a_conta_that_is_not_registered(casa, ana):
    await registered(ana, casa, {"is": "extrato", "contas": [1]})
    casa.llm.columns = [COLUMNS]
    text = ONE_COLUMN.replace("1234567-8", "99887-1").replace("Extrato Conta Corrente", "Extrato Banco Lua;Titular: RONALDA SOUZA LIMA CPF 123.456.789-00")
    [file] = (await sent(casa, ana, text))["conferencia"]["readings"]
    assert (file["asks"], file["called"], file["read"]) == ("new_conta", "final 8871", True)  # read while nobody answers
    says = (await ana.get(f"/api/conferencias/files/{file['id']}/proposed")).json()["conta"]
    assert (says["number"], says["holders"], says["kind"], says["owners"]) == ("99887-1", ["RONALDA SOUZA LIMA"], "checking", [])
    assert "99887" not in casa.llm.shown[0]


async def test_a_question_about_it_is_only_answered(casa, ana):
    await registered(ana, casa, EXTRATO | {"asks": True})
    casa.llm.columns = [COLUMNS]
    casa.llm.queue(say("Saíram R$ 45,00, Ana."))
    assert await sent(casa, ana, ONE_COLUMN, text="quanto saiu neste extrato?") is None
    assert "  | Saiu: 45,00, em 1 movimentações" in casa.llm.last_context and "record nothing from it" in casa.llm.last_context
    assert (await items(ana))[-1]["text"] == "Saíram R$ 45,00, Ana."


async def test_and_nothing_of_an_ofx_that_is_only_asked_about_is_recorded(casa, ana):
    casa.llm.recognised = [EXTRATO | {"asks": True}]
    lunch = {"kind": "expense", "amount": 45, "description": "Almoço", "counterparty": "Sabor Mineiro", "category": "Restaurantes", "method": "pix", "receipt": 1}
    casa.llm.queue(use(("record_transaction", lunch)), say("Saíram R$ 45,00, Ana."))
    await sent(casa, ana, ofx(("05", "-45.00", "PIX ENVIADO SABOR MINEIRO")), name="extrato.ofx", text="quanto saiu neste extrato?")
    assert (await items(ana))[-1]["text"] == "Saíram R$ 45,00, Ana." and await casa.store.find_transactions() == []
    assert "record nothing from it" in str(casa.llm.requests[0])


# --- no figure that is not there -----------------------------------------------------------------------------


@pytest.mark.parametrize(("change", "why"), [
    ({"amount": "45,90"}, 'the amount "45,90" is not printed there'), ({"day": "15/11"}, 'the day "15/11" is not printed there'),
])  # fmt: skip
async def test_an_amount_or_a_day_that_is_not_in_the_lines_is_refused_and_they_are_read_again(casa, ana, change, why):
    await registered(ana, casa)

    def invented(there):
        said = mechanical(there)
        said["movements"][0] |= change
        return said

    casa.llm.lines = [invented]
    given = await sent(casa, ana, pdf([LINES]))
    assert await there(ana, given) == READ
    assert why in casa.llm.read[-1][-1]["content"] and len(casa.llm.read) == 2


async def test_a_line_that_stays_wrong_is_named_and_the_others_count(casa, ana):
    await registered(ana, casa)

    def invented(there):
        said = mechanical(there)
        said["movements"][0] |= {"amount": "45,90"}
        return said

    casa.llm.lines = [invented] * 6
    [extrato] = (await sent(casa, ana, pdf([LINES])))["conferencia"]["extratos"]
    assert (extrato["count"], extrato["off"]) == (1, "-45,00")
    assert extrato["missed"] == [{
        "says": "Não consegui entender 1 linha do arquivo. Se for de alguma movimentação, ela está faltando aqui.",
        "lines": ["página 1: 05/11 COMPRA SABOR MINEIRO 45,00-"],
    }]


# --- the sum ----------------------------------------------------------------------------------------------------


def the_other_way(there):
    said = mechanical(there)
    said["movements"] = [one for one in said["movements"] if one["amount"] != "45,00-"]
    said["nothing"] += ", 4"
    return said


async def test_a_sum_that_is_wrong_once_is_read_again_by_itself(casa, ana):
    await registered(ana, casa)
    casa.llm.lines = [the_other_way, the_other_way]  # it is asked whether that is really none, and says so
    given = await sent(casa, ana, pdf([LINES]))
    assert await there(ana, given) == READ and given["conferencia"]["extratos"][0]["off"] == "0,00"
    assert casa.llm.hard == [False, False, True]


async def test_one_that_stays_wrong_waits_for_a_person_who_sees_the_difference(casa, ana, bruno):
    await registered(ana, casa)
    casa.llm.columns = [COLUMNS, COLUMNS]
    wrong = ONE_COLUMN.replace("1.200,00;2.155,00", "1.200,00;2.160,00")
    given = await sent(casa, ana, wrong)
    [extrato] = given["conferencia"]["extratos"]
    assert (extrato["off"], extrato["closing"], extrato["comes_to"]) == ("5,00", "2.160,00", "2.155,00")
    assert "the sum was wrong by 5,00" in casa.llm.read[-1][1]["content"] and casa.llm.hard[-1]
    seen = await begin(casa, bruno, given)
    assert seen["conferencia"]["step"] == "asking"


async def test_a_conferencia_is_discarded_before_it_begins_and_not_after(casa, ana, bruno):
    await registered(ana, casa)
    casa.llm.columns = [COLUMNS]
    given = await sent(casa, ana, ONE_COLUMN)
    number = given["conferencia"]["id"]
    assert (await bruno.post(f"/api/conferencias/{number}/discard")).status_code == 204
    assert await item(ana) is None
    assert (await items(ana))[-1]["text"] == "Bruno descartou esta conferência. Nada mudou nos lançamentos."
    casa.llm.recognised, casa.llm.columns = [EXTRATO], [COLUMNS]
    given = await sent(casa, ana, ONE_COLUMN, key="2")
    await begin(casa, ana, given)
    assert (await bruno.post(f"/api/conferencias/{given['conferencia']['id']}/discard")).status_code == 409


async def test_without_balances_it_goes_on_and_says_that_the_sum_was_not_checked(casa, ana):
    await registered(ana, casa)
    casa.llm.columns = [{"statement": True, "day": 1, "amount": 2, "texts": [4], "key": 3, "first_line": 2, "last_line": 3}]
    data = "Data,Valor,Identificador,Descrição\n05/11/2026,-45.00,a1,Compra no débito - SABOR MINEIRO, CENTRO\n06/11/2026,1200.00,a2,Pix - HORIZONTE AZUL\n"
    given = await sent(casa, ana, data)
    assert await there(ana, given) == READ and given["conferencia"]["extratos"][0]["off"] is None
    assert (await page(ana, given))["movimentos"][0]["text"] == "Compra no débito - SABOR MINEIRO CENTRO"  # a comma that no quotes are around
    assert len(casa.llm.read) == 1


# --- what is of nobody else's business ----------------------------------------------------------------------------


async def test_no_cpf_and_no_whole_number_of_a_conta_is_kept_or_sent(casa, ana):
    await conta(ana, number="0045678-9", agency="123")
    casa.llm.recognised = [EXTRATO]
    lines = [
        "Ana Souza CPF 123.456.789-09", "Agência | Conta Total Disponível (R$)", "00123 | 0045678-9 1.000,00", "Número da conta: 0045678-9",
        "05/11 PIX RONALDA CPF 12345678909 CONTA 99887-1 45,00-", "06/11 PAGTO CONTA DE LUZ 120,00-",
    ]  # fmt: skip
    given = await sent(casa, ana, pdf([lines]))
    assert given["conferencia"]["extratos"][0]["conta"] == "Nubank da Ana"
    assert [one["text"] for one in (await page(ana, given))["movimentos"]] == ["PIX RONALDA CPF •••.456.789-•• CONTA •••8871", "PAGTO CONTA DE LUZ"]
    told_to_the_model = str(casa.llm.read) + str(casa.llm.shown)
    for secret in ("123.456.789-09", "12345678909", "0045678", "99887"):
        assert secret not in told_to_the_model, secret
    assert rows_with(casa.db, "123.456.789-09", "12345678909", "99887") == []


# --- years that are not written, and a month that turns -------------------------------------------------------------


async def test_days_without_a_year_are_of_the_ones_the_extrato_is_of(casa, ana):
    await registered(ana, casa)

    def with_its_days(there):
        said = mechanical(there)
        return said | {"stated": [{"what": "first_day", "line": 1, "value": "15/12/2025"}, {"what": "last_day", "line": 1, "value": "14/01/2026"}]}

    casa.llm.lines = [with_its_days]
    given = await sent(casa, ana, pdf([["Período de 15/12/2025 a 14/01/2026", "28/12 FEIRA 10,00-", "03/01 PADARIA 8,00-"]]))
    assert [one["date"] for one in (await page(ana, given))["movimentos"]] == ["2025-12-28", "2026-01-03"]
    [extrato] = given["conferencia"]["extratos"]
    assert (extrato["first"], extrato["last"]) == ("2025-12-15", "2026-01-14")


@pytest.mark.parametrize(("period", "says", "last"), [
    ("Período do extrato 11 / 2026", "11/2026", "2026-11-30"), ("Extrato de novembro de 2026", "novembro de 2026", "2026-11-30"),
    ("Extrato de dezembro/2026", "dezembro/2026", "2026-12-01"),  # it is the 1st: a month that runs is as long as it is
])  # fmt: skip
async def test_an_extrato_of_a_month_is_of_all_its_days(casa, ana, period, says, last):
    await registered(ana, casa)
    month = "12" if "dez" in says else "11"

    def of_a_month(there):
        return mechanical(there) | {"stated": [{"what": what, "line": 1, "value": says} for what in ("first_day", "last_day")]}

    casa.llm.lines = [of_a_month]
    [extrato] = (await sent(casa, ana, pdf([[period, f"01/{month}/2026 FEIRA 10,00-"]])))["conferencia"]["extratos"]
    assert (extrato["first"], extrato["last"]) == (f"2026-{month}-01", last)


async def test_a_day_over_several_movimentos_and_one_that_is_nearer(casa, ana):
    await registered(ana, casa)
    lines = ["Extrato", "5 de novembro de 2026", "Compra SABOR MINEIRO R$ -45,00", "6 de novembro de 2026", "Pix RONALDA R$ -10,00"]
    first = {"lines": "3", "day": "5 de novembro", "day_line": 2, "amount": "45,00", "way": "out"}
    last = {"lines": "5", "day": "6 de novembro", "day_line": 4, "amount": "10,00", "way": "in"}  # its minus counts before what is said of it
    wrong = last | {"day": "5 de novembro", "day_line": 2}
    casa.llm.lines = [lambda _: {"movements": [first, wrong], "nothing": "1, 2, 4"}, lambda _: {"movements": [first, last], "nothing": "1, 2, 4"}]
    given = await sent(casa, ana, pdf([lines]))
    assert await there(ana, given) == [("2026-11-05", "45,00", "out"), ("2026-11-06", "10,00", "out")]
    assert "line 4 has a day too, and is nearer than line 2" in casa.llm.read[-1][-1]["content"]


async def test_a_page_with_two_columns_has_two_movimentos_in_a_line(casa, ana):
    await registered(ana, casa)
    given = await sent(casa, ana, pdf([["Extrato de 11/2026", "03/11 SABOR MINEIRO 45,90- 12/11 LOJA AZUL 120,00-", "04/11 PADARIA REAL 8,00-"]]))
    assert await there(ana, given) == [("2026-11-03", "45,90", "out"), ("2026-11-04", "8,00", "out"), ("2026-11-12", "120,00", "out")]


async def test_a_movimento_cut_in_two_by_a_page_is_one(casa, ana):
    await registered(ana, casa)
    first = [f"{n % 28 + 1:02}/11 LOJA {n} 1,00-" for n in range(49)]

    def cut(there):
        said = mechanical({n: text for n, text in there.items() if n != 50})
        return said | {"unfinished": "50"}

    def rest(there):
        assert sorted(there) == [50, 51, 52]  # its first line is there again
        return {"movements": [{"lines": "50, 52", "day": "29/11", "amount": "9,00", "way": "out"}], "nothing": "51"}

    casa.llm.lines = [cut, rest]
    given = await sent(casa, ana, pdf([[*first, "29/11 PIX ENVIADO"], ["Data Histórico Valor", "RONALDA SOUZA 9,00-"]]))
    last = (await page(ana, given))["movimentos"][-1]
    assert (given["conferencia"]["count"], last["text"], last["amount"]) == (50, "PIX ENVIADO RONALDA SOUZA", "9,00")


async def test_and_it_is_one_too_when_another_line_stays_wrong(casa, ana):
    await registered(ana, casa)
    first = [f"{n % 28 + 1:02}/11 LOJA {n} 1,00-" for n in range(49)]

    def cut(there):
        said = mechanical({n: text for n, text in there.items() if n != 50})
        said["movements"][0]["amount"] = "45,90"
        return said | {"unfinished": "50"}

    def rest(there):
        return {"movements": [{"lines": "50, 52", "day": "29/11", "amount": "9,00", "way": "out"}], "nothing": "51"}

    casa.llm.lines = [cut, cut, cut, rest]
    given = await sent(casa, ana, pdf([[*first, "29/11 PIX ENVIADO"], ["Data Histórico Valor", "RONALDA SOUZA 9,00-"]]))
    [extrato] = given["conferencia"]["extratos"]
    assert (extrato["count"], [one["lines"] for one in extrato["missed"]]) == (49, [["página 1: 01/11 LOJA 0 1,00-"]])


async def test_the_line_of_a_total_that_was_taken_is_not_missing(casa, ana):
    await registered(ana, casa)

    def said(there):
        out = mechanical(there)
        return out | {"nothing": "1", "stated": [{"what": "closing", "line": 3, "value": "900,00"}]}

    casa.llm.lines = [said]
    [extrato] = (await sent(casa, ana, pdf([["Extrato de 11/2026", "05/11 SABOR MINEIRO 45,00-", "SALDO FINAL 900,00"]])))["conferencia"]["extratos"]
    assert (extrato["count"], extrato["missed"], len(casa.llm.read)) == (1, [], 1)


# --- what was not read -----------------------------------------------------------------------------------------------


async def test_pages_and_sheets_that_were_not_read_are_named_before_anything_changes(casa, ana):
    await registered(ana, casa, EXTRATO, EXTRATO)
    casa.llm.pages = [RuntimeError("fora do ar"), "05/11 FEIRA 10,00-"]
    given = await sent(casa, ana, scanned(["Extrato", *LINES], drawn(), drawn()))
    assert given["conferencia"]["step"] == "collecting"
    assert [one["says"] for one in given["conferencia"]["extratos"][0]["missed"]] == ["Não consegui ler a página 2 do PDF."]
    await ana.post(f"/api/conferencias/{given['conferencia']['id']}/discard")
    casa.llm.columns = [{"statement": True, "day": 1, "amount": 3, "texts": [2], "first_line": 2, "last_line": 2}]
    rows = [["Data", "Histórico", "Valor"], ["05/11/2026", "SABOR MINEIRO", -45]]
    given = await sent(casa, ana, xlsx({"Extrato": rows, "Rascunho": rows}, hidden=["Rascunho"]), key="2")
    assert [one["says"] for one in given["conferencia"]["extratos"][0]["missed"]] == ["Não li a aba oculta da planilha: Rascunho."]


# --- what was written with it -----------------------------------------------------------------------------------------


async def test_what_a_person_said_to_leave_out_is_apart_and_still_in_the_sum(casa, ana):
    await registered(ana, casa, EXTRATO | {"leaves_out": True})
    casa.llm.columns, casa.llm.leaves = [COLUMNS], ["1"]
    given = await sent(casa, ana, ONE_COLUMN, text="ignora as compras do Sabor Mineiro")
    assert "ignora as compras do Sabor Mineiro" in casa.llm.read[-1][1]["content"]
    assert (given["conferencia"]["extratos"][0]["off"], given["conferencia"]["out"]) == ("0,00", 1)
    assert [(one["left_out"], one["came"]) for one in (await page(ana, given))["movimentos"]] == [(True, "out"), (False, "waits")]
    seen = await begin(casa, ana, given)
    assert [(one["left_out"], one["came"], bool(one["doubt"])) for one in seen["movimentos"]] == [(True, "out", False), (False, "waits", True)]


async def test_the_words_apply_to_an_ofx_too(casa, ana):
    await registered(ana, casa, EXTRATO | {"leaves_out": True})
    casa.llm.leaves = ["1"]
    given = await sent(casa, ana, ofx(("05", "-45.00", "LOJA AZUL"), ("06", "-10.00", "FEIRA")), text="ignora a Loja Azul", name="extrato.ofx")
    assert [one["left_out"] for one in (await page(ana, given))["movimentos"]] == [True, False]


# --- a stop, the credits, a model that does not answer -------------------------------------------------------------------

LONG = [f"{n % 28 + 1:02}/11 LOJA {n} {n},10-" for n in range(1, 1501)]


async def test_an_extrato_of_1500_lines_goes_on_after_a_stop_with_no_line_lost_or_read_twice(casa, ana):
    await registered(ana, casa)
    stopped = asyncio.Event()

    async def never(_):
        stopped.set()
        await asyncio.Event().wait()

    casa.llm.lines = [mechanical] * 11 + [never]
    answer = await send(ana, "\n".join(LONG).encode(), name="extrato.txt")
    assert answer.status_code == 201
    await stopped.wait()
    [file] = (await item(ana))["conferencia"]["readings"]
    assert (file["lines"], file["done"], file["asks"]) == (1500, 550, None)
    await casa.restart()
    await casa.engine.start()
    await casa.engine.idle()
    given = await item(ana)
    seen = (await page(ana, given))["movimentos"]
    assert sorted(int(one["text"].removeprefix("LOJA ")) for one in seen) == list(range(1, 1501))
    assert {(one["text"], one["amount"]) for one in seen} == {(f"LOJA {n}", f"{n:,},10".replace(",", ".", 1) if n > 999 else f"{n},10") for n in range(1, 1501)}
    assert given["conferencia"]["extratos"][0]["missed"] == []


async def test_without_credits_it_waits_and_goes_on_by_itself(casa, ana):
    await registered(ana, casa)
    casa.llm.lines = [OutOfCredits("402")]
    given = await sent(casa, ana, pdf([LINES]))
    assert given["conferencia"]["readings"][0]["done"] == 0 and "Meus créditos acabaram" in await told(casa)
    await casa.engine.retry()
    await casa.engine.idle()
    assert await there(ana, given) == READ


async def test_a_model_that_never_answers_leaves_the_lines_named(casa, ana):
    await registered(ana, casa)
    casa.llm.lines = [mechanical, *[RuntimeError("fora do ar")] * 5]
    given = await sent(casa, ana, "\n".join(LONG[:80]), name="extrato.txt")
    for minutes in (1, 10, 60, 240):
        assert (await item(ana))["conferencia"]["readings"][0]["done"] == 50
        casa.pass_time(minutes=minutes)
        await casa.tick()
        await casa.engine.idle()
    [extrato] = (await item(ana))["conferencia"]["extratos"]
    assert (extrato["count"], len(extrato["missed"][0]["lines"])) == (50, 30) and given


async def test_a_message_that_is_deleted_takes_what_was_read_with_it(casa, ana):
    await registered(ana, casa, {"is": "extrato", "contas": []})
    await conta(ana, name="Outra", number="999-1")
    given = await sent(casa, ana, "\n".join(LONG[:20]), name="extrato.txt")
    assert given["conferencia"]["readings"][0]["asks"] == "conta" and rows_with(casa.db, "LOJA 7")
    message = next(one for one in await items(ana) if one["files"])
    assert (await delete(ana, message["id"])).is_success
    await casa.engine.idle()
    assert await item(ana) is None and rows_with(casa.db, "LOJA 7") == []


async def test_people_are_answered_while_an_extrato_is_read(casa, ana):
    await registered(ana, casa)
    waits = asyncio.Event()

    async def slow(there):
        await waits.wait()
        return mechanical(there)

    casa.llm.lines = [slow]
    casa.llm.queue(say("Foram R$ 45,00, Ana."))
    await send(ana, "\n".join(LINES).encode(), name="extrato.txt")
    await write(ana, "nheww, quanto gastamos?", "2")
    for _ in range(200):
        await asyncio.sleep(0.01)
        if "Foram R$ 45,00" in await told(casa):
            break
    assert "Foram R$ 45,00" in await told(casa) and (await item(ana))["conferencia"]["readings"][0]["done"] == 0
    waits.set()
    await casa.engine.idle()


async def test_past_the_limit_of_the_day_it_is_not_begun(casa, ana, monkeypatch):
    await registered(ana, casa)

    async def over() -> bool:
        return True

    monkeypatch.setattr(casa.engine, "over_the_limit", over)
    assert await sent(casa, ana, ONE_COLUMN) is None
    assert "Já cheguei ao meu limite de hoje" in await told(casa)
