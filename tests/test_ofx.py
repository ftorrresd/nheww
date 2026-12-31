"""An OFX read into the one form of an extrato (#76), with the liberties that banks take. The files are invented, each as
one bank writes them."""

from __future__ import annotations

import re
from datetime import date

import pytest

from nheww.contas import Conta, Given, is_in
from nheww.extrato import Extrato, Movimento, balance, masked
from nheww.ofx import extratos, is_cut, is_ofx
from nheww.recognising import hidden
from tests.extratos import ofx

LUNCH = ("05", "-45.00", "Compra no débito - SABOR MINEIRO", "a1")


def one(text: str) -> Extrato:
    [found] = extratos(text)
    return found


def as_xml(old: str) -> str:
    """The same as OFX 2 writes it: every tag closed, all of it in one line."""
    body = re.sub(r"<([A-Z]+)>([^<\r\n]+)", r"<\1>\2</\1>", old[old.index("<OFX>") :])
    return '<?xml version="1.0" encoding="UTF-8"?><?OFX OFXHEADER="200" VERSION="211" SECURITY="NONE"?>' + body.replace("\n", "")


@pytest.mark.parametrize("form", [str, as_xml, lambda text: text.replace("</STMTTRN>", ""), lambda text: text + "\n\0lixo"], ids=["old", "xml", "never closed", "more after it"])
def test_whatever_the_form_it_says_the_same(form):
    found = one(form(ofx(LUNCH, ("06", "5200.00", "Transferência recebida &amp; paga"), closing=6155)))
    assert (found.of, found.code, found.bank_name, found.agency, found.number, found.ends) == ("conta", "260", "Nubank", "1", "1234567-8", "5678")
    assert (found.first, found.last, found.opening, found.closing) == (date(2026, 11, 1), date(2026, 11, 30), None, 615_500)
    assert found.movimentos == (
        Movimento(date(2026, 11, 5), -4500, "Compra no débito - SABOR MINEIRO", (1,), key="a1"),
        Movimento(date(2026, 11, 6), 520_000, "Transferência recebida & paga", (2,)),
    )
    assert Extrato.of_kept(found.kept()) == found


@pytest.mark.parametrize(("written", "cents"), [("-1234.56", -123_456), ("-1.234,56", -123_456), ("-1234,56", -123_456), ("-8", -800), ("+8.5", 850), ("- 45.00", -4500)])
def test_an_amount_as_any_bank_writes_it(written, cents):
    assert one(ofx(("05", written, "Café Aurora"))).movimentos[0].cents == cents


def test_the_sign_tells_and_not_the_type():
    text = ofx(LUNCH).replace("<TRNTYPE>DEBIT", "<TRNTYPE>CREDIT")
    assert one(text).movimentos[0].cents == -4500


def test_a_day_is_the_one_that_is_written_whatever_the_time_zone():
    text = ofx(LUNCH).replace("20261105000000[-3:BRT]", "20261105000000[0:GMT]")
    assert one(text).movimentos[0].day == date(2026, 11, 5)


def test_balances_are_no_movimentos_and_the_one_before_opens_it():
    rows = [("01", "800.00", "SALDO ANTERIOR"), LUNCH, ("05", "755.00", "SALDO TOTAL DISPONÍVEL DIA"), ("06", "0.00", "S A L D O"), ("07", "-10.00", "SALDO PAGAMENTO COLABORADORES")]
    found = one(ofx(*rows, closing=745))
    assert [m.text for m in found.movimentos] == ["Compra no débito - SABOR MINEIRO", "SALDO PAGAMENTO COLABORADORES"]
    assert (found.opening, found.closing) == (80_000, 74_500)


@pytest.mark.parametrize("text", ["Saldo do dia", "SALDO DIA", "SALDO BLOQUEADO", "Saldo Total", "SALDO EM 30/11/2026", "SALDO EM CONTA CORRENTE"])
def test_a_row_with_a_balance(text):
    assert balance(text) == "other"


@pytest.mark.parametrize("text", ["SALDO PAGAMENTO COLABORADORES", "PAGAMENTO SALDO DEVEDOR", "PIX SALDO", "Saldão das Tintas"])
def test_a_movimento_that_only_has_the_word(text):
    assert balance(text) is None


def test_a_balance_of_a_later_day_is_not_what_it_closed_with():
    assert one(ofx(LUNCH, closing=900, as_of="20261203")).closing is None
    early = one(ofx(LUNCH, closing=900, as_of="20261120"))  # downloaded on the 20th, of the whole month
    assert (early.closing, early.last) == (90_000, date(2026, 11, 20))


def test_what_cannot_be_read_is_counted():
    found = one(ofx(LUNCH, ("99", "-1.00", "Sem dia"), ("06", "muito", "Sem valor")))
    assert len(found.movimentos) == 1 and found.unread == 2


def test_only_the_balance_of_the_conta_closes_it():
    more = "<AVAILBAL><BALAMT>9999.00<DTASOF>20261130</AVAILBAL><BALLIST><BAL><NAME>Rendimento<VALUE>1.20</BAL></BALLIST>"
    text = ofx(LUNCH, closing=None).replace("</STMTRS>", more + "</STMTRS>")
    assert one(text).closing is None


def test_a_file_that_was_cut_is_known_and_one_without_transactions_is_no_extrato():
    whole = ofx(LUNCH)
    assert is_cut(whole[:-60]) and is_ofx(whole[:-60]) and not is_cut(whole)
    assert not is_ofx(ofx()) and not is_ofx("Paguei 45 no almoço") and not is_ofx(whole.replace("<BANKTRANLIST>", "<INVTRAN></INVTRAN><BANKTRANLIST>"))


def test_a_cartao_says_that_it_is_one():
    found = one(ofx(("05", "-45.00", "Sabor Mineiro"), card=True, number="0a1b2c3d-1111-2222-3333-444455556666"))
    assert found.of == "cartao"


@pytest.mark.parametrize(("text", "stored"), [
    ("Pix enviado - RONALDA - 987.123.456-09", "Pix enviado - RONALDA - •••.123.456-••"),
    ("PIX RECEBIDO 00012345678909 ANA", "PIX RECEBIDO •••.456.789-•• ANA"),
    ("PIX 12345678909", "PIX •••.456.789-••"),
    ("Pix - RONALDA - •••.123.456-•• - BANCO LUA (0999) Agência: 1 Conta: 1234567-8", "Pix - RONALDA - •••.123.456-•• - BANCO LUA (0999) Agência: 1 Conta: •••5678"),
    ("SABOR MINEIRO 12.345.678/0001-95", "SABOR MINEIRO 12.345.678/0001-95"),  # a CNPJ is of a company
    ("RECARGA 11987654321", "RECARGA 11987654321"),
    ("SABOR MINEIRO 05/03", "SABOR MINEIRO 05/03"),
    # A CPF in every way that banks write it.
    ("PIX 123456789-09 RONALDA", "PIX •••.456.789-•• RONALDA"),
    ("PIX 123456789/09", "PIX •••.456.789-••"),
    ("CPF: 123 456 789 09", "CPF: •••.456.789-••"),
    ("PIX 123 456 789-09 RONALDA", "PIX •••.456.789-•• RONALDA"),
    ("CPF 012345678909", "CPF •••.456.789-••"),
    ("PIX 0012345678909", "PIX •••.456.789-••"),
    ("PIX 000123456789-09", "PIX •••.456.789-••"),
    ("PIX DES 12345678909 05/11", "PIX DES •••.456.789-•• 05/11"),
    ("CPF 98712345600 RONALDA", "CPF •••.123.456-•• RONALDA"),  # the word says it, whatever its last digits are
    ("CPF 1234567890", "CPF •••.345.678-••"),  # a spreadsheet took the zero in front of it
    # The number of a conta, after each word for one.
    ("TED AG 0001 CTA 1234567-8 BRUNO", "TED AG 0001 CTA •••5678 BRUNO"),
    ("Cta. 98765-4", "Cta. •••7654"),
    ("Transf conta poupança 98765-4", "Transf conta poupança •••7654"),
    ("CONTA POUPANCA: 98765-4", "CONTA POUPANCA: •••7654"),
    ("Poupança 98765-4", "Poupança •••7654"),
    ("TED 260 0001 1234567-8 BRUNO", "TED 260 0001 •••5678 BRUNO"),
])  # fmt: skip
def test_what_is_kept_of_the_words_of_a_bank(text, stored):
    assert masked(text) == stored
    assert one(ofx(("05", "-45.00", text))).movimentos[0].text == stored


@pytest.mark.parametrize("text", [
    "BANCO DO BRASIL 00000000000191", "BANCO DO BRASIL 00.000.000/0001-91", "CPF/CNPJ 12345678000195", "CPF/CNPJ: 01.234.567/0001-95", "SABOR MINEIRO 12 345 678 0001 95",
    "Compra 3/10 LOJA LUA", "PARC 03/10 LOJA LUA 45,90", "DOC 123456 05/11", "Pix R$ 1.234.567,89 RONALDA", "TED 123.456.789,09", "CONTA DE LUZ 11/2026", "Conta 05/03", "Conta 05.11",
    "DEB CTA 05.11.2026", "DEB CTA 1.234,56", "Conta corrente 45,90", "POUPANCA 05/11 45,90", "Rendimento poupança 1.234,56", "RECARGA 11 98765-4321", "LOJA 24 HORAS", "NF 123456789 10/12",
    "TED 05/11 1500", "Edifício Conta Nova 2 PIX 80",
])  # fmt: skip
def test_what_is_no_number_of_a_person_stays(text):
    assert masked(text) == text


NUBANK = Conta(1, 1, None, Given("Nubank da Ana", "Nubank", "checking", (1,), "0001", "1234567-8"), ())
OF_BRUNO = Conta(2, 1, None, Given("Lua do Bruno", "Banco Lua", "checking", (2,), "4321", "7654321-0"), ())


@pytest.mark.parametrize(("text", "shown"), [
    ("TED 4321 7654321-0 FAVORECIDO", "TED ••• •••3210 FAVORECIDO"),
    ("TED 999 4321 7654321-0", "TED 999 ••• •••3210"),
    ("PIX 4321/7654321-0 BRUNO", "PIX •••3210 BRUNO"),
    ("PIX 43217654321-0 BRUNO", "PIX •••3210 BRUNO"),
    ("PIX 4321 76543210, BRUNO", "PIX ••• •••3210, BRUNO"),
    ("AG 4321 CTA 7654321-0", "AG ••• CTA •••3210"),
    ("AGENCIA: 4321 CONTA CORRENTE: 007654321-0", "AGENCIA: ••• CONTA CORRENTE: •••3210"),
    ("CONTA 7654321-0 AG 4321", "CONTA •••3210 AG •••"),
    ("Transf 7654321 4321", "Transf •••4321 •••"),
    ("SAQUE AG4321 05/11", "SAQUE AG••• 05/11"),
    ("TED 1 1234567-8 ANA", "TED ••• •••5678 ANA"),
    # An equal number that is something else.
    ("LOJA 4321 COMPRA 45,00", "LOJA 4321 COMPRA 45,00"),
    ("PEDIDO 4321 PIX 1 DE 10", "PEDIDO 4321 PIX 1 DE 10"),
    ("PIX R$ 4.321,00 RONALDA", "PIX R$ 4.321,00 RONALDA"),
    ("PIX 7654321,00 RONALDA", "PIX 7654321,00 RONALDA"),
    ("AG 9999 CTA 05/11", "AG 9999 CTA 05/11"),
    ("LOJA LUA 3/10", "LOJA LUA 3/10"),
    ("Pix 12.345.678/0001-95", "Pix 12.345.678/0001-95"),
])  # fmt: skip
def test_what_is_shown_of_a_conta_of_the_casa(text, shown):
    """Its last four digits and nothing of its agência, wherever they stand."""
    assert hidden(text, [NUBANK, OF_BRUNO]) == shown
    assert hidden(shown, [NUBANK, OF_BRUNO]) == shown


@pytest.mark.parametrize(("agency", "number", "their_agency", "theirs", "is_it"), [
    ("0001", "1234567-8", "1", "1234567-8", True),  # Nubank
    ("0001", "1234567-8", "0001-9", "12345678", True),  # Inter
    ("0417", "56789-0", "", "0417567890", True),  # Itaú: all in one, without a BRANCHID
    ("0417", "56789-0", "", "041756789", True),
    ("0417", "56789-0", "", "0417/56789-0", True),  # Bradesco
    ("0417", "56789-0", "", "0417/0056789", True),
    ("0417", "01056789-0", "", "0417010567890", True),  # Santander
    ("", "56789-0", "0417", "56789-0", True),  # nobody wrote the agência
    ("0418", "56789-0", "0417", "56789-0", False),
    ("0417", "56789-0", "", "0417567891", False),
    ("0417", "", "0417", "56789-0", False),
    ("0417", "789-0", "", "0417567890", False),
])  # fmt: skip
def test_the_conta_a_file_names(agency, number, their_agency, theirs, is_it):
    assert is_in(agency, number, their_agency, theirs) is is_it


def test_in_words_it_is_added_up_and_has_no_whole_number():
    said = one(ofx(LUNCH, ("06", "5200.00", "Salário"), ("07", "-8.00", "Café Aurora"), closing=6147)).in_words()
    assert said.splitlines() == [
        "Nubank, conta final 5678, de 01/11/2026 a 30/11/2026", "Entrou: 5.200,00, em 1 movimentações", "Saiu: 53,00, em 2 movimentações", "Saldo no fim: 6.147,00",
        "05/11/2026 | -45,00 | Compra no débito - SABOR MINEIRO", "06/11/2026 | +5.200,00 | Salário", "07/11/2026 | -8,00 | Café Aurora",
    ]  # fmt: skip
