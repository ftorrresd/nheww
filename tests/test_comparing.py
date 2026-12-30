"""Which lançamento a movimento certainly is (#76), and the sum of an extrato: facts in, pairs out."""

from __future__ import annotations

from datetime import date

import pytest

from nheww.comparing import Entered, Told, certain, equal, happened, near, off, the_one

OURS, OTHER = 1, 2


def bank(*days_and_cents: tuple[int, int]) -> list[Entered]:
    """Movimentos of December, numbered from 1."""
    return [Entered(n, date(2026, 12, day), cents, OURS) for n, (day, cents) in enumerate(days_and_cents, 1)]


def told(*days_and_cents: tuple) -> list[Told]:
    """Lançamentos of December, numbered from 101, with the contas they can be of."""
    return [Told(n, date(2026, 12, day), cents, frozenset(more) or None) for n, (day, cents, *more) in enumerate(days_and_cents, 101)]


def pairs(entered: list[Entered], those: list[Told]) -> dict[int, int]:
    return {movimento.id: one.id for movimento, one in certain(entered, those)}


def test_the_only_one_that_fits_is_it():
    assert pairs(bank((3, -4500), (4, -1200)), told((3, -4500))) == {1: 101}


@pytest.mark.parametrize(("entered_on", "told_on", "linked"), [
    (7, 5, True),  # paid on Saturday 5, entered on Monday
    (7, 4, True), (7, 3, False),  # four days before
    (7, 7, True), (7, 8, False),  # no bank enters what did not happen yet
])
def test_the_bank_may_be_up_to_three_days_behind(entered_on, told_on, linked):
    assert pairs(bank((entered_on, -4500)), told((told_on, -4500))) == ({1: 101} if linked else {})


def test_neither_another_amount_nor_the_other_way_nor_another_conta_fits():
    assert pairs(bank((3, -4500)), told((3, -4501), (3, 4500), (3, -4500, OTHER))) == {}
    assert pairs(bank((3, -4500)), told((3, -4500, OURS), (3, -4500, OTHER))) == {1: 101}


def test_one_that_can_be_of_several_contas_fits_any_of_them_and_one_that_was_said_is_not_preferred():
    assert pairs(bank((3, -4500)), told((3, -4500, OTHER, OURS))) == {1: 101}
    assert pairs(bank((3, -4500)), told((3, -4500, OTHER, OURS), (3, -4500, OURS))) == {}


def test_two_equal_movimentos_and_one_told_leaves_one_to_settle():
    assert pairs(bank((3, -4500), (3, -4500)), told((3, -4500))) == {1: 101}
    assert pairs(bank((5, -4500), (3, -4500)), told((3, -4500))) == {2: 101}  # the nearest in days


def test_two_told_that_fit_one_movimento_are_a_doubt():
    assert pairs(bank((3, -4500)), told((3, -4500), (3, -4500))) == {}
    assert pairs(bank((3, -4500)), told((3, -4500), (2, -4500))) == {}


def test_the_same_every_day_is_sorted_out_from_the_first():
    """The bus, there and on every day: each fits the day before too, but that one has its own."""
    days = range(1, 6)
    assert pairs(bank(*((day, -450) for day in days)), told(*((day, -450) for day in days))) == {n: 100 + n for n in days}


def test_the_order_they_come_in_makes_no_difference():
    entered, those = bank((1, -450), (2, -450), (2, -450), (4, -900)), told((1, -450), (2, -450), (4, -900))
    assert pairs(entered, those) == pairs(entered[::-1], those[::-1]) == {1: 101, 2: 102, 4: 103}


def test_the_sum_is_right_wrong_or_not_known():
    assert off(100_000, [520_000, -123_456], 496_544) == 0
    assert off(100_000, [520_000], 496_544) == -123_456  # so much went out that is not on it
    assert off(None, [520_000], 496_544) is None and off(0, [1], None) is None


# --- equal ones, and nearly right ones (#77) -----------------------------------------------------------


def alike(*days: int, **more) -> list[Told]:
    return [Told(n, date(2026, 12, day), -800, None, **{"party": 7} | more) for n, day in enumerate(days, 101)]


def paired(entered: list[Entered], those: list[Told]) -> list[tuple[int, int]]:
    return sorted((movimento.id, one.id) for movimento, one in equal(entered, those))


def test_two_coffees_told_twice_go_in_order():
    assert paired(bank((3, -800), (3, -800)), alike(3, 3)) == [(1, 101), (2, 102)]
    assert paired(bank((4, -800), (3, -800)), alike(3, 2)) == [(1, 101), (2, 102)]  # the bank was a day late with both


def test_of_two_that_are_the_same_in_all_one_is_as_good_as_the_other():
    assert paired(bank((3, -800)), alike(3, 3)) == [(1, 101)]
    assert paired(bank((3, -800)), alike(3, 2)) == []  # and here it decides on which day the other one was


def test_what_is_not_equal_is_nobodys_to_pair():
    two = bank((3, -800), (3, -800))
    assert paired(two, [*alike(3), Told(102, date(2026, 12, 3), -800, None, party=8)]) == []  # of two contrapartes
    others = [Entered(1, date(2026, 12, 3), -800, OURS, "cafe aurora"), Entered(2, date(2026, 12, 3), -800, OURS, "padaria lua")]
    assert paired(others, alike(3, 3)) == []
    assert paired(bank((3, -800), (3, -800), (3, -800)), alike(3, 3)) == []  # one of the three was never told: which?


@pytest.mark.parametrize(("entered", "told", "right"), [
    (4590, 4500, True), (6000, 4500, False),
    (1500, 1000, True), (1501, 1000, False),  # R$ 5,00 for small ones
    (110000, 100000, True), (110001, 100000, False),  # a tenth for big ones
    (90000, 100000, True), (89999, 100000, False),
    (-4500, 4500, False),
])  # fmt: skip
def test_nearly_right(entered, told, right):
    assert near(entered, told) is right


def test_of_several_nearly_right_ones_the_exact_amount_decides_and_then_the_day():
    [movimento] = bank((3, -4500))
    a, b, c = told((3, -4400), (5, -4500), (3, -4500))
    assert the_one(movimento, [a]) == a and the_one(movimento, [a, b]) == b and the_one(movimento, [a, b, c]) == c
    assert the_one(movimento, told((3, -4400), (3, -4600))) is None


@pytest.mark.parametrize(("entered_on", "told_on", "day"), [(7, 5, 5), (7, 4, 4), (7, 3, 7), (7, 8, 7), (7, 7, 7)])
def test_the_day_that_was_told_stays_while_the_bank_may_have_been_slow(entered_on, told_on, day):
    assert happened(*bank((entered_on, -4500)), date(2026, 12, told_on)) == date(2026, 12, day)
