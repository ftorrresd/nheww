"""The amounts and the days that banks print, taken out of the text of a line."""

from __future__ import annotations

from datetime import date

import pytest

from nheww.printed import Year, amount_in_cell, amounts, begins_with_day, days, side_by_side, words


@pytest.mark.parametrize(("line", "found"), [
    ("05/03/2026 PIX ENVIADO -45,90", [(4590, "out")]),
    ("05/03 LOJA 1.234,56-", [(123456, "out")]),
    ("10/03 PAGTO. POR DEB EM C/C 1.208,26 -", [(120826, "out")]),
    ("05/03/2026 051410 ENVIO PIX 45,90 D 954,10 C", [(4590, "out"), (95410, "in")]),
    ("05/03 SABOR MINEIRO 45,90D", [(4590, "out")]),
    ('Pix enviado: "Cp :12345678-Bruno Lima" -R$ 30,00 R$ 2.385,86', [(3000, "out"), (238586, None)]),
    ("Compra R$ -45,00", [(4500, "out")]),
    ("PAGAMENTO ON LINE - + R$ 318,19", [(31819, "in")]),
    ("SABOR MINEIRO - R$ 45,90", [(4590, None)]),  # the dash parts two things
    ("LOJA AZUL - 45,90", [(4590, None)]),
    ("- 1.208,26", [(120826, "out")]),
    ("−R$ 45,90", [(4590, "out")]),
    ("Total de entradas + 200,00", [(20000, "in")]),
    ("RSHOP-LOJA-45,90", [(4590, None)]),
    ("Valor: -1,234.56; Saldo: 10.00", [(123456, "out"), (1000, None)]),
    ("USD 45.90 R$ 230,10", [(23010, None)]),
    ("Taxa de 1,50% ao mês, 12.345.678/0001-90, 10.20.30", []),
])  # fmt: skip
def test_the_amounts_of_a_line(line, found):
    assert [(one.cents, one.way) for one in amounts(line)] == found


@pytest.mark.parametrize(("cell", "cents", "way"), [
    ("-45,9", 4590, "out"), ("8", 800, None), ("1.234", 123400, None), ("R$ -1.234,56", 123456, "out"), ("(45,00)", 4500, "out"),
    ("- 1.208,26", 120826, "out"), ("0.00", 0, None), ("200,00 C", 20000, "in"), ("−R$ 45,90", 4590, "out"), ("+3", 300, "in"),
])  # fmt: skip
def test_the_amount_that_a_cell_is(cell, cents, way):
    one = amount_in_cell(cell)
    assert one is not None and (one.cents, one.way) == (cents, way)


@pytest.mark.parametrize("cell", ["", "05/03/2026", "Pix 45,90", "1.23.4", "45,901,2", "12%", "(45", "-"])
def test_a_cell_that_is_none(cell):
    assert amount_in_cell(cell) is None


@pytest.mark.parametrize(("line", "found"), [
    ("05/03/2026 LOJA", [(5, 3, 2026)]), ("05/03/26;PIX", [(5, 3, 2026)]), ("05-03-2026;Pix", [(5, 3, 2026)]), ("2026-03-05,19:42", [(5, 3, 2026)]),
    ("05.06.2026SABOR MINEIRO", [(5, 6, 2026)]), ("05/03 PIX TRANSF BRUNO L04/03", [(5, 3, None), (4, 3, None)]), ("05 MAR 2026 Total", [(5, 3, 2026)]),
    ("5 de Março de 2026 Saldo do dia", [(5, 3, 2026)]), ("1º de março", [(1, 3, None)]), ("05 de mar. 2026 X", [(5, 3, 2026)]), ("05 mar SABOR 45,90", [(5, 3, None)]),
    ("31/02 X", []), ("LOJA AZUL 45,90", []), ("12.345.678/0001-90", []), ("Conta 12345-6", []), ("10 MARIA", []),
])  # fmt: skip
def test_the_days_of_a_line(line, found):
    assert [(one.day, one.month, one.year) for one in days(line)] == found


def test_a_line_that_begins_with_its_day():
    assert begins_with_day("Quinta-feira, 5 de março de 2026") and begins_with_day("Data: 05/03/2026; Valor: 1")
    assert not begins_with_day("SALDO EM 05/03") and not begins_with_day("DES: BRUNO LIMA 05/03")


def test_the_year_that_is_not_written():
    [december], [january] = days("28/12"), days("03/01")
    turn = Year(date(2025, 12, 15), date(2026, 1, 14), date(2026, 3, 1))
    assert (turn.of(december), turn.of(january)) == (date(2025, 12, 28), date(2026, 1, 3))
    unknown = Year(None, None, date(2026, 1, 10))
    assert (unknown.of(december), unknown.of(january)) == (date(2025, 12, 28), date(2026, 1, 3))
    [leap] = days("29/02")
    assert unknown.of(leap) is None  # no such day in either year
    [written] = days("03/01/24")
    assert turn.of(written) == date(2024, 1, 3)


def test_what_is_left_are_the_words_of_the_bank():
    assert words(["05/03/2026 051410 ENVIO PIX 45,90 D 954,10 C"], table=False) == "051410 ENVIO PIX"
    assert words(["05/03 PIX ENVIADO 45,90-", "DES: BRUNO LIMA 05/03"], table=False) == "PIX ENVIADO DES: BRUNO LIMA 05/03"
    assert words(["Data: 05/03/2026; Histórico: PIX ENVIADO; Docto.: 1614247; Débito (R$): 45,90; Saldo (R$): 954,10"], table=True) == "PIX ENVIADO"
    assert words(["05/03/2026 | SABOR MINEIRO | -45,90"], table=True) == "SABOR MINEIRO"


def test_a_row_begins_with_the_day_of_its_first_column():
    assert begins_with_day("Data Lançamento: 05/11/2026; Valor: 45,00") and begins_with_day("Histórico: PIX 05/11; Valor: 45,00") is None


@pytest.mark.parametrize(("line", "lines"), [
    ("03/11 SABOR MINEIRO 45,90 12/09 LOJA AZUL 03/10 120,00", ["03/11 SABOR MINEIRO 45,90", "12/09 LOJA AZUL 03/10 120,00"]),
    ("10/11 PADARIA REAL 8,00 11/11 ESTORNO LOJA LUA - 19,90", ["10/11 PADARIA REAL 8,00", "11/11 ESTORNO LOJA LUA - 19,90"]),
    ("03/11 FEIRA 45,90- 12/11 LOJA AZUL 120,00-", ["03/11 FEIRA 45,90-", "12/11 LOJA AZUL 120,00-"]),
    *((one, [one]) for one in (
        "05/11 PIX RONALDA 45,90 954,10", "05/11 PIX RONALDA05/11 45,90", "05/11 LOJA AZUL 03/10 120,00", "05/11 06/11 SABOR MINEIRO 45,90", "05/11/2026 SALDO 954,10 C 05/11/2026",
        "SABOR MINEIRO 45,90 12/09 LOJA AZUL 120,00", "05/11 SABOR MINEIRO 45,90 12/09 120,00", "Vencimento 05/12/2026", "05/11 CLOUDNOTES US$ 10,00 52,00",
    )),
])  # fmt: skip
def test_two_columns_side_by_side_are_two_lines(line, lines):
    assert side_by_side(line) == lines
