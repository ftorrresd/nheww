"""The model's credits (#40): the warning before they run out, and who is told when they do. Over
HTTP, with an account that is only in memory."""

from __future__ import annotations

import asyncio
import logging
from decimal import Decimal

import httpx
import pytest

from nheww.config import Settings
from nheww.engine import MSG_CREDITS_BACK, MSG_NO_CREDITS
from nheww.llm import OutOfCredits
from tests.helpers import FakeLLM, left
from tests.phones import PASSWORD, Casa, write

QUIET = '{"kind": "talk"}'
LOW = "⚠️ Os créditos do modelo de linguagem estão acabando: restam US$ 0,80. Para que eu não pare de ler a conversa, adicionem mais em https://provider.example/add"
TOLD_LOW = ("nheww", "Os créditos do modelo de linguagem estão acabando: restam US$ 0,80.")
TOLD_OUT = ("nheww", "Os créditos do modelo de linguagem acabaram e parei de ler a conversa.")
HOUR = 3600


@pytest.fixture
async def casa(tmp_path):
    casa = Casa(tmp_path / "nheww.db")
    casa.llm = FakeLLM()
    await casa.start()
    for name in ("Ana", "Bruno"):
        await casa.identity.set_login(name, PASSWORD)
    yield casa
    await casa.stop()


async def said(phone) -> list[str]:
    """What nheww wrote."""
    return [item["text"] for item in (await phone.get("/api/conversa")).json()["items"] if item["author"] is None]


async def talks(casa, phone, key: str) -> None:
    """Somebody writes, and nheww asks the model whether it is for it."""
    casa.llm.route(QUIET)
    await write(phone, "busco às 17h", key)
    await casa.engine.idle()


async def test_both_are_warned_when_little_is_left_with_the_amount_and_where_to_add_more(casa):
    ana, hers = await casa.notified_phone("Ana")
    _, his = await casa.notified_phone("Bruno")
    casa.llm.account = left("0.80 USD")
    await casa.tick()
    assert await said(ana) == [LOW]
    assert hers.told == his.told == [TOLD_LOW]
    [item] = (await ana.get("/api/conversa")).json()["items"]
    assert hers.got[0]["place"] == item["id"]


async def test_the_warning_is_given_once_until_credits_were_added_and_ran_low_again(casa):
    ana, hers = await casa.notified_phone("Ana")
    casa.llm.account = left("0.80 USD")
    await casa.tick()
    for amount in ("0.50 USD", "0.90 USD"):  # used, and too little added
        await casa.restart()
        casa.pass_time(days=1)
        casa.llm.account = left(amount)
        await casa.tick()
    assert casa.llm.balance_reads == 3 and await said(ana) == [LOW] and hers.told == [TOLD_LOW]
    for amount in ("1.00 USD", "0.80 USD", "0.70 USD"):  # the limit itself is enough
        casa.pass_time(days=1)
        casa.llm.account = left(amount)
        await casa.tick()
    assert await said(ana) == [LOW, LOW] and hers.told == [TOLD_LOW, TOLD_LOW]


@pytest.mark.parametrize(("account", "amounts"), [
    (["0.99 CNY"], "CNY 0,99"),
    (["0.30 CNY", "0.05 USD"], "CNY 0,30 e US$ 0,05"),
    (["0.00 CNY", "0.05 USD"], "US$ 0,05"),
    (["0.00 CNY", "7.00 USD"], None),  # enough in one of them
])
async def test_the_warning_names_the_currencies_of_the_account(casa, account, amounts):
    ana = await casa.logged_in()
    casa.llm.account = left(*account)
    await casa.tick()
    texts = await said(ana)
    assert [f"restam {amounts}." in text for text in texts] == ([True] if amounts else [])


async def test_the_limit_is_a_setting(settings, monkeypatch):
    assert settings.low_credits == Decimal("1.00")
    monkeypatch.setenv("NHEWW_LOW_CREDITS", "2.50")
    assert Settings(_env_file=None).low_credits == Decimal("2.50")


async def test_a_higher_limit_warns_earlier(casa, monkeypatch):
    ana = await casa.logged_in()
    monkeypatch.setenv("NHEWW_LOW_CREDITS", "12")
    await casa.restart()
    await casa.tick()
    [text] = await said(ana)
    assert "restam US$ 10,00." in text


async def test_both_are_told_once_that_the_credits_ran_out_and_nobody_that_they_are_back(casa):
    ana, hers = await casa.notified_phone("Ana")
    bruno, his = await casa.notified_phone("Bruno")
    casa.llm.route(OutOfCredits("gone"))
    await write(ana, "oi", "a")
    await casa.notify()
    await write(bruno, "oi, Ana", "b")
    await casa.notify()
    assert hers.told == [TOLD_OUT, ("Bruno", "oi, Ana")]
    assert sorted(his.told) == [("Ana", "oi"), TOLD_OUT]
    [out] = [item for item in (await ana.get("/api/conversa")).json()["items"] if item["text"] == MSG_NO_CREDITS]
    assert hers.got[0]["place"] == out["id"]

    # From enough to nothing: a reading says no more, nor does a restart.
    casa.llm.account = left("0.00 USD", available=False)
    await casa.restart()
    casa.pass_time(days=1)
    casa.llm.route(OutOfCredits("still"), OutOfCredits("still"))
    for _ in range(3):
        await casa.tick()
        casa.pass_time(minutes=1)
    assert await said(ana) == [MSG_NO_CREDITS] and casa.llm.balance_reads == 0

    casa.llm.account = left("10.00 USD")
    casa.llm.routes = [QUIET, QUIET]
    hers.got.clear()
    his.got.clear()
    await casa.tick()
    await casa.notify()
    assert await said(ana) == [MSG_NO_CREDITS, MSG_CREDITS_BACK]
    assert hers.told == his.told == []


@pytest.mark.parametrize("account", [left("0.00 USD"), left("-0.02 USD"), left("0.01 USD", available=False)])
async def test_an_account_with_nothing_left_is_no_warning(casa, account):
    """The first call to the model that is refused says it."""
    ana, hers = await casa.notified_phone("Ana")
    casa.llm.account = account
    await casa.tick()
    assert casa.llm.balance_reads == 1 and await said(ana) == [] and hers.told == []


async def test_credits_that_run_out_while_the_balance_is_read_are_told_once(casa):
    ana, hers = await casa.notified_phone("Ana")
    casa.llm.route(OutOfCredits("gone"))

    async def balance():
        await write(ana, "oi", "a")
        await casa.engine.idle()
        return left("0.80 USD")

    casa.llm.balance = balance
    await casa.tick()
    assert await said(ana) == [MSG_NO_CREDITS] and hers.told == [TOLD_OUT]


async def test_it_is_read_once_a_day_and_at_most_once_an_hour_in_use(casa):
    ana = await casa.logged_in()
    reads = []

    async def pass_hours(hours: int) -> None:
        for _ in range(hours * 4):
            casa.pass_time(minutes=15)
            await casa.tick()
        reads.append(casa.llm.balance_reads)

    assert await casa.tick() == HOUR
    await pass_hours(23)
    await pass_hours(1)
    await talks(casa, ana, "a")
    await talks(casa, ana, "b")
    await casa.tick()
    await casa.restart()
    await casa.tick()
    reads.append(casa.llm.balance_reads)
    await pass_hours(1)
    await pass_hours(23)
    await pass_hours(1)
    assert reads == [1, 2, 2, 3, 3, 4]


async def test_reading_it_holds_up_no_answer(casa):
    ana = await casa.logged_in()
    go = asyncio.Event()

    async def balance():
        await go.wait()
        return left("0.80 USD")

    casa.llm.balance = balance
    reading = asyncio.create_task(casa.tick())
    await asyncio.sleep(0)
    await talks(casa, ana, "a")
    assert not reading.done() and await casa.store.queued_count() == 0
    go.set()
    await reading
    assert await said(ana) == [LOW]


async def test_a_provider_that_does_not_answer_is_asked_again_in_an_hour_and_nothing_is_said(casa, caplog):
    ana, hers = await casa.notified_phone("Ana")
    caplog.set_level(logging.DEBUG)
    casa.llm.account = httpx.ConnectError("no way to sk-test, 0.80 USD")
    assert await casa.tick() == HOUR
    assert casa.llm.balance_reads == 1 and await said(ana) == [] and hers.told == []
    assert "ConnectError" in caplog.text
    casa.pass_time(minutes=59)
    await casa.tick()
    assert casa.llm.balance_reads == 1
    casa.llm.account = left("0.80 USD")
    casa.pass_time(minutes=1)
    await casa.tick()
    assert await said(ana) == [LOW] and hers.told == [TOLD_LOW]
    assert not any(secret in caplog.text for secret in ("sk-test", "0.80", "0,80"))


async def test_a_device_with_the_conversa_on_its_screen_is_not_notified(casa):
    ana, hers = await casa.notified_phone("Ana")
    _, his = await casa.notified_phone("Bruno")
    assert (await ana.put("/api/on-screen", json={"page": "a-page-1", "showing": True})).status_code == 204
    casa.llm.account = left("0.80 USD")
    await casa.tick()
    assert hers.told == [] and his.told == [TOLD_LOW]


async def test_without_a_key_nothing_is_read_and_nothing_said(tmp_path):
    casa = Casa(tmp_path / "nheww.db")
    await casa.start()
    await casa.identity.set_login("Ana", PASSWORD)
    ana = await casa.logged_in()
    await casa.tick()
    assert await said(ana) == [] and await casa.store.job_key("balance-read") is None
    await casa.stop()
