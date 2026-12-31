"""What the words of a fatura say by themselves (cardwords.py), as the banks write them, with invented shops and people (#82)."""

import pytest

from nheww import cardwords
from nheww.extrato import masked


@pytest.mark.parametrize("text", [
    "Pagamento recebido", "Pagamento em 10 JUN", "PAGAMENTO ON LINE", "PAGAMENTO DEB AUTOMATIC", "Pagamento Pix", "PAGTO. POR DEB EM C/C", "PAGTO ANTECIPADO PIX", "PGTO DEBITO CONTA",
    "PGTO. QR CODE PIX", "OBRIGADO PELO PAGAMENTO", "PAGAMENTO DE FATURA-INTERNET", "Inclusao de Pagamento", "Pagamento da fatura de fevereiro/2026",
])  # fmt: skip
def test_the_payment_of_a_fatura(text):
    assert cardwords.pays(text)


@pytest.mark.parametrize("text", ["LOJA AZUL - Estorno", "Estorno de pagamento", "PAG*LOJA AZUL", "CANCELAMENTO DE COMPRA LOJA AZUL", "SABOR MINEIRO"])
def test_what_is_no_payment(text):
    assert not cardwords.pays(text)


@pytest.mark.parametrize(("text", "found"), [
    ("LOJA AZUL 3/10", (3, 10)), ("LOJA AZUL03/10BELO HORIZONTE", (3, 10)), ("LOJA AZUL PARC03/10", (3, 10)), ("LOJA AZUL (Parcela 03 de 10)", (3, 10)), ("LOJA AZUL - Parcela 3/10", (3, 10)),
    ("Anuidade Diferenciada - Parcela 5/12", None), ("ANUIDADE DIFERENCIADA ADC-PARC 10/12", None), ("DESC AUTOMATICO ANUID ADC-PARC 10/12", None), ("DESC AUTOMATICO ANUD. TIT-PARC 03/12", None), ("LOJA AZUL 1/1", None), ("LOJA 10/03", None), ("LOJA 24/7", None), ("SABOR MINEIRO", None), ("UBER 05/11", None),
])  # fmt: skip
def test_which_parcela_it_is(text, found):
    assert cardwords.parcela(text, days=[(5, 11)]) == found


def test_a_purchase_is_called_the_same_in_each_of_its_parcelas():
    assert {cardwords.without_parcela(text) for text in ("LOJA AZUL 3/10", "LOJA AZUL (Parcela 04 de 10)", "LOJA AZUL")} == {"LOJA AZUL"}


@pytest.mark.parametrize("line", [
    "CARTÃO 5364****1234", "ANA SOUZA - 4066 XXXX XXXX 1234", "ANA SOUZA (final 1234)", "Ana Souza (Cartão 1234)", "Cartão Visa [************1234]", "C6 Carbon Final 1234 - ANA SOUZA Subtotal deste cartão R$ 45,90",
    "05 JUN •••• 1234 SABOR MINEIRO R$ 45,90", "Data de Compra: 10/01/2026; Final do Cartão: 1234; Valor: 120.00", "ANA SOUZA ;;; 1234", "Picpay Card final 1234",
])  # fmt: skip
def test_which_card_a_line_names(line):
    assert cardwords.digits_in(line) == "1234"
    assert cardwords.digits_in(masked(line)) == "1234"


@pytest.mark.parametrize("line", ["05/03 SABOR MINEIRO 45,90", "Fatura | 2026", "Cartão de crédito", "Vencimento 10/12/2026", "Total do cartão 1.234,56"])
def test_which_names_none(line):
    assert cardwords.digits_in(line) is None


def test_of_the_number_of_a_card_only_the_end_is_left():
    assert masked("Cartão 5364 12** **** 1234") == "Cartão •••• 1234"
    assert masked("Cartão 5555 5555 5555 4444") == "Cartão •••• 4444" and masked("Cartão 5555555555554444") == "Cartão •••• 4444"
    assert masked("Documento 1234567890123456") == "Documento 1234567890123456"


@pytest.mark.parametrize(("text", "what"), [("IOF INTERNACIONAL", "IOF"), ("Repasse de IOF", "IOF"), ('IOF de "LOJA"', "IOF"), ("Juros de rotativo", "Juros do cartão"), ("ANUIDADE 01/12", "Anuidade do cartão"), ("Estorno de anuidade", "Anuidade do cartão"), ("LOJA MULTA", None)])
def test_what_the_bank_charges_for_itself(text, what):
    assert cardwords.fee(text) == what
