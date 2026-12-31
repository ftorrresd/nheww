"""The two sides of a transferência without a database (#84): working days, whose name a bank wrote, and which movimento goes with which."""

from __future__ import annotations

from datetime import date

import pytest

from nheww import bankdays
from nheww.sides import Conta, Side, pairs, score, whose


@pytest.mark.parametrize(("one", "other", "apart"), [
    ("2026-11-06", "2026-11-09", 1),  # Friday to Monday
    ("2026-11-07", "2026-11-09", 1), ("2026-11-07", "2026-11-08", 0), ("2026-11-05", "2026-11-05", 0),
    ("2026-11-06", "2026-11-10", 2), ("2026-11-09", "2026-11-06", 1),
    ("2026-10-09", "2026-10-13", 1),  # Our Lady of Aparecida, a Monday
    ("2026-02-13", "2026-02-18", 1),  # over Carnaval
    ("2026-04-02", "2026-04-06", 1),  # over Easter
    ("2026-06-03", "2026-06-05", 1),  # Corpus Christi
    ("2023-11-17", "2023-11-20", 1), ("2023-11-20", "2023-11-21", 1),  # no holiday yet
])  # fmt: skip
def test_how_many_working_days_two_days_are_apart(one, other, apart):
    assert bankdays.between(date.fromisoformat(one), date.fromisoformat(other)) == apart


def a_conta(number: int, *names: str, kind: str = "checking", owner: int = 1, bank: str = "Nubank", registered: bool = True) -> Conta:
    return Conta(number, f"Conta {number}", bank, kind, frozenset({owner}), names, registered)


ANA, BRUNO, SAVINGS = a_conta(1, "Ana Prado Lima"), a_conta(2, "Bruno Lima", owner=2), a_conta(3, "Bruno Lima", owner=2, kind="savings")


@pytest.mark.parametrize(("text", "named", "sure"), [
    ("Pix enviado - BRUNO LIMA", {2, 3}, True), ("PIX TRANSF BRUNO L05/11", {2, 3}, False), ("TED 341.1234.ANA PRADO", {1}, True),
    ("Pix enviado - Ana Lima - •••.123.456-•• - BANCO INTER (0077) Conta: ••••1234", {1}, True), ("PIX TRANSF ANA P LIMA", {1}, True),
    ("Pix enviado - BRUNO LIMA SOUZA", {2, 3}, False),  # somebody else, perhaps
    ("Pix enviado - CARLA PRADO LIMA", None, False), ("Pix enviado - BRUNO", None, False), ("PIX ENVIADO", None, False),
    ("MOBILEPAG TIT 1234", {1}, True), ("TRANSF ENTRE CONTAS", set(), False), ("TRANSF ENTRE CONTAS RONALDA SOUZA", None, False),
])  # fmt: skip
def test_whose_name_it_is(text, named, sure):
    found = whose(text, ANA, [ANA, BRUNO, SAVINGS])
    assert (found and (set(found.contas), found.sure)) == (None if named is None else (named, sure))


def test_a_name_that_begins_another_one():
    mother, daughter = a_conta(1, "Maria Souza"), a_conta(2, "Maria Souza Lima", owner=2)
    assert whose("Pix - MARIA SOUZA LIMA", BRUNO, [mother, daughter]).contas == {2}
    both = whose("Pix - MARIA SOUZA", BRUNO, [mother, daughter])  # all of one, or the other cut
    assert both.contas == {1, 2} and both.sure
    assert not whose("Pix - MARIA SOUZA LIMA", BRUNO, [mother]).sure


def paired(contas: list[Conta], *sides: tuple) -> tuple[set, set]:
    """A side is (number, day, reais, conta, words). -> the pairs and the unsure ones, by number."""
    there = [Side(number, date(2026, 11, day), cents, conta, text) for number, day, cents, conta, text in sides]
    of = {one.id: one for one in contas}
    found, unsure = pairs([s for s in there if s.cents < 0], [s for s in there if s.cents > 0], lambda a, b: score(a, b, of))
    return {(out.id, into.id) for out, into, _ in found}, {one.id for one in unsure}


THREE = [ANA, BRUNO, SAVINGS]


def test_the_names_tell_which_of_three_contas():
    found = paired(THREE, (1, 3, -500, 1, "Pix enviado - BRUNO LIMA"), (2, 3, 500, 2, "Pix recebido - ANA PRADO LIMA"),
                   (3, 3, -500, 2, "Pix enviado - BRUNO LIMA"), (4, 3, 500, 3, "Pix recebido - BRUNO LIMA"))  # fmt: skip
    assert found == ({(1, 2), (3, 4)}, set())


def test_without_names_the_direction_leaves_one_way():
    found = paired(THREE, (1, 3, -500, 1, "PIX ENVIADO"), (2, 3, 500, 2, "PIX RECEBIDO"), (3, 3, -500, 2, "PIX ENVIADO"), (4, 3, 500, 3, "PIX RECEBIDO"))
    assert found == ({(1, 2), (3, 4)}, set())


def test_one_that_may_have_reached_two_contas_is_unsure():
    found = paired(THREE, (1, 3, -500, 1, "PIX ENVIADO"), (2, 3, 500, 2, "PIX RECEBIDO"), (3, 4, 500, 3, "PIX RECEBIDO"))
    assert found == (set(), {1, 2, 3})
    found = paired(THREE, (1, 3, -500, 1, "PIX ENVIADO"), (2, 3, 500, 2, "PIX RECEBIDO"), (3, 4, 500, 3, "PIX RECEBIDO - ANA PRADO LIMA"))
    assert found == ({(1, 3)}, set())


def test_two_between_the_same_contas_are_two_whichever_goes_with_which():
    twice = [(1, 3, -500, 1, "PIX ENVIADO"), (2, 3, -500, 1, "PIX ENVIADO"), (3, 3, 500, 2, "PIX RECEBIDO"), (4, 4, 500, 2, "PIX RECEBIDO")]
    found, unsure = paired(THREE, *twice)
    assert len(found) == 2 and not unsure
    assert paired(THREE, (1, 3, -500, 1, "PIX ENVIADO"), (2, 4, -500, 1, "PIX ENVIADO"), (3, 4, 500, 2, "PIX RECEBIDO")) == ({(2, 3)}, set())


@pytest.mark.parametrize(("left", "came"), [
    ("Pix enviado - RONALDA SOUZA", "Pix recebido - ANA PRADO LIMA"), ("Pix enviado - BRUNO LIMA", "Pix recebido - HORIZONTE AZUL"),
    ("Compra no débito - BRUNO LIMA", "PIX RECEBIDO"), ("PIX ENVIADO", "TED RECEBIDA"), ("SAQUE 24H", "DEPOSITO EM DINHEIRO"),
    ("Pagamento de fatura", "PIX RECEBIDO"), ("Aplicação RDB", "Resgate RDB"),
])  # fmt: skip
def test_what_is_no_pair(left, came):
    assert paired(THREE, (1, 3, -500, 1, left), (2, 3, 500, 2, came)) == (set(), set())


def test_a_holder_that_nobody_wrote_down():
    lua = a_conta(2, "Bruno", owner=2, registered=False)
    names = (1, 3, -500, 1, "Pix enviado - BRUNO LIMA"), (2, 3, 500, 2, "Pix recebido - ANA PRADO LIMA")
    assert paired([ANA, lua], *names) == ({(1, 2)}, set())
    assert paired([ANA, lua], (1, 3, -80, 1, "Pix enviado - RONALDA SOUZA"), (2, 3, 80, 2, "PIX RECEBIDO")) == (set(), set())


def test_many_equal_ones_take_no_time():
    outs = [(n, 1 + n % 28, -100, 1, "Aplicação automática") for n in range(100)]
    into = [(200 + n, 1 + n % 28, 100, 3, "Aplicação") for n in range(100)]
    found, unsure = paired([ANA, BRUNO, a_conta(3, "Ana Prado Lima", kind="savings")], *outs, *into)
    assert len(found) == 100 and not unsure
