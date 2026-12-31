"""The casa that most tests over HTTP begin with, and the phones of the two people in it. A test file imports
the ones it asks for. (conftest.py has another `ana` and `bruno`: the people, without a phone.)"""

from __future__ import annotations

import pytest

from tests.helpers import FakeLLM
from tests.phones import PASSWORD, Casa


async def with_people(casa: Casa) -> Casa:
    await casa.start()
    for name in ("Ana", "Bruno"):
        await casa.identity.set_login(name, PASSWORD)
    return casa


@pytest.fixture
async def casa(tmp_path):
    """It is 12:00 of 1 December 2026, and the model says what its test tells it to."""
    casa = Casa(tmp_path / "nheww.db")
    casa.llm = FakeLLM()
    yield await with_people(casa)
    await casa.stop()


@pytest.fixture
async def ana(casa):
    return await casa.logged_in("Ana")


@pytest.fixture
async def bruno(casa):
    return await casa.logged_in("Bruno")


def filed(fields: dict) -> dict:
    """What the form sends: its categorias are a list, and here one may be said by its name."""
    if "category" not in fields:
        return fields
    rest = {name: value for name, value in fields.items() if name != "category"}
    return {"categories": [fields["category"]] if fields["category"] else []} | rest
