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
