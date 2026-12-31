"""The files that a fatura comes in (#82): the tables and the pages of the banks, each with its own signs, and whose cartão it is. All of them are
invented. What comes after that is the same for all: test_faturas.py."""

from __future__ import annotations

import pytest

from tests.helpers import mechanical
from tests.office import xlsx
from tests.over_http import ana, bruno, casa  # noqa: F401 - fixtures
from tests.pdfs import pdf
from tests.test_cartoes import bought, cartoes, made
from tests.test_conferencias import begin, item, page
from tests.test_correcting import came
from tests.test_faturas import LUNCH, checked, lua_azul, the_fatura
from tests.test_files import send
from tests.test_several import send_all

# ruff: noqa: F811 - pytest's fixtures are imported, and then asked for by name

FATURA = {"is": "fatura", "bank": "Banco Lua"}


def table(**said) -> dict:
    return {"statement": True, "stated": [], **said}


async def read(casa, phone, data: bytes, name: str, *columns: dict) -> dict:
    casa.llm.recognised, casa.llm.columns = [FATURA], list(columns)
    answer = await send(phone, data, key="f", name=name)
    assert answer.status_code == 201, answer.text
    await casa.engine.idle()
    return await item(phone)


# A purchase has no mark and what was paid has a minus; the other way round; and a column for each.
LAYOUTS = {
    "plain": (
        b"date,title,amount\n2026-11-12,Sabor Mineiro,45.00\n2026-11-05,Pagamento recebido,-300.00\n2026-11-20,Loja Lua,199.90\n2026-11-21,Estorno de Loja Lua,-19.90\n",
        "fatura-2026-12-05.csv",
        table(day=1, texts=[2], amount=3, first_line=2, last_line=5),
    ),
    "minus": (
        "Data;Lançamento;Valor\n12/11/2026;SABOR MINEIRO;-45,00\n05/11/2026;PAGAMENTO EFETUADO;300,00\n20/11/2026;LOJA LUA;-199,90\n21/11/2026;ESTORNO LOJA LUA;19,90\n".encode(),
        "fatura-2026-12-05.csv",
        table(day=1, texts=[2], amount=3, first_line=2, last_line=5),
    ),
    "sheet": (
        xlsx({"Fatura": [["Data", "Estabelecimento", "Crédito", "Débito"], ["12/11/2026", "SABOR MINEIRO", None, 45], ["05/11/2026", "PAGAMENTO", 300, None], ["20/11/2026", "LOJA LUA", None, 199.9], ["21/11/2026", "ESTORNO LOJA LUA", 19.9, None]]}),
        "fatura-2026-12-05.xlsx",
        table(day=1, texts=[2], money_in=3, money_out=4, first_line=2, last_line=5),
    ),
}


@pytest.mark.parametrize("layout", LAYOUTS)
async def test_each_table_has_its_own_signs(casa, ana, layout):
    data, name, columns = LAYOUTS[layout]
    await lua_azul(ana)
    seen = await read(casa, ana, data, name, columns)
    seen = await page(ana, seen)
    [extrato] = seen["conferencia"]["extratos"]
    assert (extrato["fatura"]["month"], extrato["fatura"]["due"], extrato["count"]) == ("2026-11", "2026-12-05", 4)
    seen = await begin(casa, ana, seen)
    assert {(one["date"][-2:], one["way"], one["amount"]) for one in seen["movimentos"]} == {("12", "out", "45,00"), ("05", "in", "300,00"), ("20", "out", "199,90"), ("21", "in", "19,90")}


# --- whose it is --------------------------------------------------------------------------------------------------


async def test_without_digits_and_with_two_cartoes_it_asks_which(casa, ana):
    azul = await lua_azul(ana)
    await made(ana, "Lua Verde", 28, 5, digits=[{"digits": "9876", "use": "holder", "person": 1}])
    data, name, columns = LAYOUTS["plain"]
    [file] = (await read(casa, ana, data, name, columns))["conferencia"]["readings"]
    assert (file["fatura"], file["asks"], [one["name"] for one in file["contas"]]) == (True, "cartao", ["Lua Azul", "Lua Verde"])
    answer = await ana.post(f"/api/conferencias/files/{file['id']}/conta", json={"answer": azul["id"]})
    assert answer.status_code == 204, answer.text
    [extrato] = (await item(ana))["conferencia"]["extratos"]
    assert extrato["conta"] == "Lua Azul"


async def test_one_of_digits_that_nobody_registered_waits_for_its_cartao_and_is_compared(casa, ana):
    pays = (await lua_azul(ana))["conta"]
    await send_all(casa, ana, the_fatura(LUNCH, total=45, number="5555444433334321"))
    [file] = (await item(ana))["conferencia"]["readings"]
    assert file["asks"] == "new_cartao"
    says = (await ana.get(f"/api/conferencias/files/{file['id']}/proposed")).json()["cartao"]
    new = {"name": "Lua Nova", "conta": pays, "digits": [{"digits": says["digits"], "use": "holder", "person": 1}], "closes": 28, "due": 5, "extrato": file["id"]}
    assert (await ana.post("/api/cartoes", json=new)).status_code == 200
    seen = await begin(casa, ana, await item(ana))
    assert ([one["conta"] for one in seen["conferencia"]["extratos"]], came(seen)) == (["Lua Nova"], ["waits"])


async def test_the_model_sees_no_more_of_a_card_than_its_last_digits(casa, ana):
    await lua_azul(ana)
    rows = "Cartão;5555 4444 3301 1234;\nData;Onde;Valor\n12/11/2026;SABOR MINEIRO;45,00\n"
    await read(casa, ana, rows.encode(), "fatura-2026-12-05.csv", table(day=1, texts=[2], amount=3, first_line=3, last_line=3))
    shown = str(casa.llm.__dict__)
    assert "1234" in shown and "4444" not in shown


async def test_a_sum_that_is_wrong_is_not_compared_until_somebody_says_so(casa, ana):
    await lua_azul(ana)
    rows = b"Data;Onde;Valor\n12/11/2026;SABOR MINEIRO;45,00\nTotal da fatura;;80,00\n"
    columns = table(day=1, texts=[2], amount=3, first_line=2, last_line=2, stated=[{"what": "total", "line": 3, "value": "80,00"}, {"what": "previous", "line": 3, "value": "0,00"}])
    seen = await read(casa, ana, rows, "fatura-2026-12-05.csv", columns, columns, columns)
    [extrato] = seen["conferencia"]["extratos"]
    assert (extrato["held"], extrato["off"], extrato["comes_to"], extrato["closing"]) == (True, "-35,00", "45,00", "80,00")


async def test_the_parcela_in_a_line_is_not_taken_for_its_day(casa, ana):
    await lua_azul(ana)

    def confused(there):
        said = mechanical(there)
        said["movements"][0]["day"] = "03/12"
        return said

    casa.llm.recognised, casa.llm.lines = [FATURA], [confused]
    data = pdf([["Cartão final 1234", "Fechamento 28/11/2026", "10/11 ANUIDADE TIT-PARC 03/12 60,00", "12/11 SABOR MINEIRO 45,00"]])
    assert (await send(ana, data, key="f", name="fatura-2026-12-05.pdf")).status_code == 201
    await casa.engine.idle()
    assert [one["date"] for one in (await page(ana, await item(ana)))["movimentos"]] == ["2026-11-10", "2026-11-12"]


# --- until when it was checked ---------------------------------------------------------------------------------------


async def test_a_cartao_says_until_when_it_was_checked(casa, ana):
    cartao = await lua_azul(ana)
    assert cartao.get("checked_until") is None
    await bought(ana, "2026-11-12", "45", counterparty="Sabor Mineiro")
    await checked(casa, ana, the_fatura(LUNCH, total=45))
    [now] = [one for one in (await cartoes(ana))["cartoes"] if one["id"] == cartao["id"]]
    assert now["checked_until"] == "2026-11-27"
