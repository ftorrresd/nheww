"""What the words of a bank say without a model (#77). Everybody here is invented; the wording is that of real banks."""

from __future__ import annotations

import pytest

from nheww.bankwords import (
    apart,
    called,
    is_cash,
    method,
    name,
    of_company,
    resemble,
    share_nothing,
)


@pytest.mark.parametrize(("one", "other"), [
    ("Compra no débito - SABOR MINEIRO", "COMPRA NO DEBITO - Sabor Mineiro"),
    ("PIX TRANSF RONALDA05/11", "PIX TRANSF RONALDA 12/11"),
    ("COMPRA CARTAO 05/11 14:32 SABOR MINEIRO 0049381", "COMPRA CARTAO 19/11 09:10 SABOR MINEIRO 0071123"),
    ("Pix enviado - RONALDA SOUZA - •••.123.456-••", "Pix enviado - RONALDA SOUZA - ***.123.456-**"),
])  # fmt: skip
def test_what_is_another_one_each_time_is_no_part_of_the_name(one, other):
    assert called(one) == called(other) != ""


def test_two_places_are_two_names_and_a_way_of_paying_is_none():
    assert called("COMPRA CARTAO LOJA 7") != called("COMPRA CARTAO LOJA 8")
    for text in ("PIX ENVIADO", "Compra no débito", "PAGTO ELETRON COBRANCA 000123", "TRANSFERENCIA RECEBIDA 05/11", "TED 341.0001"):
        assert called(text) == ""


@pytest.mark.parametrize(("text", "what"), [
    ("Pagamento de fatura", "fatura"), ("PAGTO FATURA CARTAO", "fatura"), ("GASTOS CARTAO DE CREDITO", "fatura"),
    ("SAQUE 24H 0321", "cash"), ("DEPOSITO EM DINHEIRO", "cash"),
    ("Aplicação RDB", "invested"), ("RESGATE CDB", "invested"), ("Dinheiro guardado", "invested"),
    ("RENDIMENTOS", "yield"), ("REND PAGO APLIC AUT MAIS", "yield"),
    ("Pix enviado - ANA LUISA PRADO", "ours"), ("PIX TRANSF ANA LUI05/11", "ours"), ("TED ANA PRADO", "ours"),
    ("Compra no débito - SABOR MINEIRO", None), ("PIX ENVIADO ANA MARIA COSTA", None), ("PIX TRANSF ANA 05/11", None),
    ("TARIFA SAQUE", None), ("IOF", None), ("TAR PACOTE SERVICOS", None),
])  # fmt: skip
def test_money_that_only_changes_place(text, what):
    assert apart(text, ["Ana Luisa Prado"]) == what


@pytest.mark.parametrize(("text", "how"), [
    ("Compra no débito - SABOR MINEIRO", "debit_card"), ("RSHOP-SABOR MINEI-05/11", "debit_card"), ("Pix enviado - RONALDA", "pix"),
    ("PAGAMENTO DE BOLETO - LUZ DO VALE", "boleto"), ("TED RECEBIDA HORIZONTE AZUL", "ted"), ("DEB AUTOM LUZ DO VALE", "direct_debit"), ("SABOR MINEIRO", None),
    ("Debito visa electron brasil 11/12 loja azul", "debit_card"), ("Tarifa Pacote de Serviços - Cobrança referente a 11/2026", "direct_debit"), ("Cobrança de I.O.F.", "direct_debit"),
])  # fmt: skip
def test_how_the_money_moved(text, how):
    assert method(text) == how


@pytest.mark.parametrize(("text", "is_so"), [
    ("SAQUE 24H 0321", True), ("0000 13105 Saque no TAA 552313 17:55 AG CENTRO", True),  # after the numbers of other columns
    ("Compra no débito - BAR DO SAQUE", False), ("Pix enviado - LOJA SAQUE", False), ("TARIFA SAQUE", False),
])  # fmt: skip
def test_money_out_of_a_machine(text, is_so):
    assert is_cash(text, -30000) is is_so


def test_names_that_share_a_word_that_names_somebody():
    assert resemble("Farmácia Boa Hora", "FARMACIA BOA HORA BELO HORIZONTE")
    assert not resemble("Pix da Ronalda", "PIX DE BRUNO") and not resemble("Farmácia Sol", "FARMACIA BOA HORA")


@pytest.mark.parametrize(("text", "what"), [
    ("TED ANA T S SOUZA", "ours"), ("Aplicação Poupança - ANA T SILVA SOUZA", "invested"), ("Pix enviado - ANA T SILVA SO", "ours"), ("Pix enviado - ANA TAVARES", None),
    ("Proventos TED - 237 3739 00012345678909 ANA SOUZA", None), ("Remuneracao aplicacao automatica", "yield"), ("BB Rende Fácil - Rende Facil", "invested"),
])  # fmt: skip
def test_names_cut_in_the_middle_and_words_of_a_salary(text, what):
    assert apart(text, ["Ana Torres da Silva Souza"]) == what


def test_a_cnpj_is_told_from_a_cpf_that_is_as_long():
    assert of_company("Pix - Recebido - 11222333000181 ANA TORR") and of_company("PIX 11.222.333/0001-81 ANA")
    assert not of_company("TED - 102 0001 00012345678909 ANA SOUZA") and not of_company("PIX 11222333000182")


@pytest.mark.parametrize(("text", "who"), [
    ("Debito visa electron brasil 11/12 loja azul", "Loja Azul"), ("Prestação de Serviços LUA FIBRA", "Lua Fibra"),
    ("Ordem Bancária 11444777000161 CONSELHO DO VALE", "Conselho do Vale"), ("Pix enviado - ORDEM DO SOL", "Ordem do Sol"),
    ("Pagto cartão crédito", None), ("Prestação de Serviços", None), ("COMPRA CARTAO DEB MC LOJA AZUL", "Loja Azul"), ("COMPRA MC LANCHES", "Mc Lanches"),
])  # fmt: skip
def test_who_it_is_without_the_words_of_the_bank(text, who):
    assert name(text) == who


@pytest.mark.parametrize(("text", "said", "nothing"), [
    ("COMPRA CARTAO POSTO BOA ROTA", "Feira da Praça", True), ("COMPRA CARTAO J R ALIMENTOS LTDA", "Cantina da Vila", True),
    ("COMPRA CARTAO PADARIA ESTRELA DAL", "Padaria", False), ("COMPRA CARTAO SABOR MINEIRO", "Sabor Mineiro Almoço", False), ("PIX ENVIADO", "Feira da Praça", False),
])  # fmt: skip
def test_two_names_with_nothing_in_common(text, said, nothing):
    assert share_nothing(text, said) is nothing
