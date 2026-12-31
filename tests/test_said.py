"""The figures, days and hours that are looked for in what people said (asked.py), however they say them."""

from __future__ import annotations

import datetime as dt

import pytest

from nheww.asked import Words


@pytest.mark.parametrize(("said", "amount", "day"), [
    ("aluguel todo dia dez, oitocentos reais", 800, 10),
    ("aluguel todo dia dez oitocentos reais", 800, 10),
    ("academia todo dia cinco, mil e duzentos", 1200, 5),
    ("todo dia 5, mil e duzentos reais", 1200, 5),
    ("todo dia 5 mil e duzentos reais", 1200, 5),
    ("todo dia vinte e cinco mil e duzentos reais", 1200, 25),
    ("aluguel no dia 5.\nMil e duzentos", 1200, 5),
    ("a academia é 90 todo dia um", 90, 1),
    ("academia todo dia um, noventa reais", 90, 1),
    ("800 reais todo dia 1º", 800, 1),
    ("todo dia 5 1.200", 1200, 5),
    ("R$1200 dia 5", 1200, 5),
    ("800reais dia 5", 800, 5),
    ("cota de 1.200,50 dia 5", 1200.5, 5),
    ("fecha dia três e vence dia dez, limite 1500", 1500, 3),
    ("fecha dia três e vence dia dez, limite 1500", 1500, 10),
    ("dias cinco e vinte, cento e vinte e cinco reais", 125, 20),
    ("dia trinta e um, dois mil e trezentos e quarenta e cinco", 2345, 31),
    ("três mil, quinhentos reais no dia 7", 3500, 7),
    ("vinte e dois mil e quinhentos dia 7", 22500, 7),
    ("duzentos mil, dia 7", 200000, 7),
    ("3 mil e 500 dia 7", 3500, 7),
    ("2,5 mil dia 7", 2500, 7),
    ("5k dia 7", 5000, 7),
])  # fmt: skip
def test_an_amount_and_a_day_are_told_apart(said, amount, day):
    words = Words(said)
    assert words.amount(int(amount * 100)) and words.day(day)


@pytest.mark.parametrize(("said", "amount"), [
    ("todo dia dez, oitocentos reais", 810), ("todo dia 5, mil e duzentos", 5200), ("um aluguel de oitocentos", 1), ("mil e duzentos", 200), ("vinte e cinco", 5),
])  # fmt: skip
def test_what_nobody_said_is_not_found(said, amount):
    assert not Words(said).amount(amount * 100)


@pytest.mark.parametrize(("said", "hour"), [("todo domingo às nove e meia", "09:30"), ("toda sexta às 19h30", "19:30"), ("todo dia à uma da tarde", "13:00"), ("todo dia às dez, vinte reais", "10:00")])
def test_an_hour_is_found(said, hour):
    assert Words(said).hour(dt.time.fromisoformat(hour))


@pytest.mark.parametrize(("said", "new", "old"), [
    ("muda Restaurantes para Comer fora", "Comer fora", "Restaurantes"),
    ("a categoria restaurante vira comida na rua", "Comida na rua", "Restaurantes"),
    ("troca o nome da categoria Restaurantse", "Restaurantes", "Restaurantse"),
    ("põe um nome melhor nessa categoria", "Alimentação fora de casa", "Restaurantes"),
    ("muda o Aluguel da casa pra só aluguel", "Aluguel", "Aluguel da casa"),
    ("o aluguel agora é aluguel da casa nova", "Aluguel da casa nova", "Aluguel"),
    ("muda restaurantes pra restaurante", "Restaurante", "Restaurantes"),
    ("junta viagem com passeio nessa categoria aí, fica viagem e passeio", "Viagens e passeios", "Viagem"),
    ("muda pra resturante e bar", "Restaurantes e bares", "Comida"),
    ("carro passa a ser AP", "AP", "Carro"),
    ("a academia agora é a Smart, 95", "Academia Smart", "Academia"),
])  # fmt: skip
def test_another_name_is_known_in_the_forms_that_people_give_it(said, new, old):
    assert Words(said).renamed(new, old)


@pytest.mark.parametrize(("said", "new", "old"), [
    ("quanto foi em restaurantes?", "Comida fora", "Restaurantes"),
    ("quanto foi em restaurantes?", "Restaurante", "Restaurantes"),
    ("a academia agora é 95", "Outro nome", "Academia"),
    ("quanto pagamos de aluguel?", "Aluguel", "Aluguel da casa"),
])  # fmt: skip
def test_a_name_that_nobody_said_is_not(said, new, old):
    assert not Words(said).renamed(new, old)


@pytest.mark.parametrize(("said", "another"), [
    ("a academia agora é dia 20", False), ("a academia passou pro dia vinte e cinco", False), ("todo dia 10 e 95 reais", True), ("dia 5 mil e duzentos", True),
    ("50 a mais", True), ("o dobro", True), ("subiu 10%", True), ("agora é noventa", True), ("e o aluguel?", False),
])  # fmt: skip
def test_a_day_is_no_other_amount(said, another):
    assert Words(said).another() is another


@pytest.mark.parametrize("said", ["passa pro dia 20", "vence dois dias depois", "adia uma semana", "agora é no quinto dia útil", "passa pro fim do mês", "no mesmo dia do aluguel"])
def test_another_day_may_be_said_without_its_number(said):
    assert Words(said).another_day(20)
