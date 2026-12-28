"""How far each person has the conversa, and who is writing, over HTTP: what a phone tells, and what the others hear."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

import pytest

from nheww.models import Inbound
from tests.helpers import FakeLLM
from tests.phones import PASSWORD, Casa, ServedCasa, live, write


async def _with_people(casa: Casa) -> Casa:
    await casa.start()
    for name in ("Ana", "Bruno"):
        await casa.identity.set_login(name, PASSWORD)
    return casa


@pytest.fixture
async def casa(tmp_path):
    casa = await _with_people(Casa(tmp_path / "nheww.db"))
    yield casa
    await casa.stop()


@pytest.fixture
async def served(tmp_path):
    casa = await _with_people(ServedCasa(tmp_path / "nheww.db"))
    yield casa
    await casa.stop()


async def reach(phone, delivered: int, read: int = 0) -> None:
    answer = await phone.post("/api/conversa/reached", json={"delivered": delivered, "read": read})
    assert answer.status_code == 204, answer.text


async def writing(phone) -> None:
    answer = await phone.post("/api/conversa/doing", json={"what": "writing"})
    assert answer.status_code == 204, answer.text


async def reached(phone) -> dict[int, tuple[int, int]]:
    """By person, as a device that opens the conversa gets it."""
    answer = await phone.get("/api/conversa")
    return {r["person"]: (r["delivered"], r["read"]) for r in answer.json()["reached"]}


# --- delivered and read ---------------------------------------------------------------------------


async def test_what_one_device_has_and_shows_counts_for_the_person_and_only_goes_forward(casa):
    ana, phone, computer = await casa.logged_in(), await casa.logged_in("Bruno"), await casa.logged_in("Bruno")
    for n in range(1, 6):
        await write(ana, str(n), str(n))
    assert await reached(ana) == {}  # nobody has said anything yet
    await reach(phone, 3)
    assert await reached(ana) == {2: (3, 0)}
    await reach(computer, 5, 4)
    assert await reached(ana) == {2: (5, 4)}
    # The phone was away for days, and tells what it knew.
    await reach(phone, 3, 2)
    assert await reached(ana) == {2: (5, 4)}
    # Neither goes with the device it came from.
    for device in (await phone.get("/api/devices")).json()["devices"]:
        await phone.delete(f"/api/devices/{device['id']}")
    assert await reached(ana) == {2: (5, 4)}
    await casa.restart()
    assert await reached(ana) == {2: (5, 4)}


async def test_nobody_is_further_than_the_conversa_goes(casa):
    ana, bruno = await casa.logged_in(), await casa.logged_in("Bruno")
    await write(ana, "oi", "a")
    await reach(bruno, 10**15, 10**15)
    assert await reached(ana) == {2: (1, 1)}
    await write(ana, "oi?", "b")
    assert await reached(ana) == {2: (1, 1)}
    # What was on the screen had arrived.
    await reach(bruno, 0, 2)
    assert await reached(ana) == {2: (2, 2)}


@pytest.mark.parametrize("body", [{}, {"read": 1}, {"delivered": "1", "read": 0}, {"delivered": -1, "read": 0}, {"delivered": 1, "read": 1.5}, {"delivered": 1, "read": 1, "person": 1}])
async def test_a_place_that_is_none_is_refused(casa, body):
    ana = await casa.logged_in()
    assert (await ana.post("/api/conversa/reached", json=body)).status_code == 422


async def test_a_new_device_opens_with_everything_since_what_was_read_on_another(casa):
    ana, phone = await casa.logged_in(), await casa.logged_in("Bruno")
    for n in range(1, 121):
        await write(ana, str(n), str(n))
    await reach(phone, 120, 10)
    computer = await casa.logged_in("Bruno")
    first = [(await computer.get("/api/conversa", params=asked)).json()["items"][0]["text"] for asked in ({}, {"read": 5}, {"read": 60})]
    assert first == ["10", "10", "60"]


# --- the live feed --------------------------------------------------------------------------------


async def test_the_others_hear_of_it_by_themselves(served):
    ana, bruno = await served.logged_in(), await served.logged_in("Bruno")
    sent = (await write(ana, "oi", "a")).json()
    async with live(ana, sent["changed"]) as news:
        assert (await anext(news))["reached"] == []
        await reach(bruno, 1)
        told = await anext(news)
        assert told["reached"] == [{"person": 2, "delivered": 1, "read": 0}]
        # It is no item of the conversa, nor a change to one.
        assert (told["at"], told["items"]) == (sent["changed"], [])
        await reach(bruno, 1, 1)
        assert (await anext(news))["reached"] == [{"person": 2, "delivered": 1, "read": 1}]


async def test_who_is_writing_is_told_to_the_others_and_to_nobody_twice(served):
    ana, bruno = await served.logged_in(), await served.logged_in("Bruno")
    async with live(ana, 0) as hers, live(bruno, 0) as his:
        assert (await anext(hers))["doing"] == (await anext(his))["doing"] == []
        for _ in range(3):  # Bruno goes on writing
            await writing(bruno)
            served.pass_time(seconds=4)
        assert (await anext(hers))["doing"] == [{"person": 2, "what": "writing"}]
        # The message takes its place, in the same piece of news.
        await write(bruno, "oi", "a")
        told = await anext(hers)
        assert (told["doing"], [item["text"] for item in told["items"]]) == ([], ["oi"])
        # His own devices hear only of the message.
        told = await anext(his)
        assert (told["doing"], [item["text"] for item in told["items"]]) == ([], ["oi"])


async def test_who_stops_writing_or_loses_the_connection_is_forgotten_in_seconds(served):
    ana, bruno = await served.logged_in(), await served.logged_in("Bruno")
    async with live(ana, 0) as news:
        await anext(news)
        await writing(bruno)
        assert (await anext(news))["doing"]
        served.pass_time(seconds=5)
        served.store.news.tell()
        served.pass_time(seconds=1)
        served.store.news.tell()
        assert (await anext(news))["doing"] == []


async def test_the_end_of_writing_is_told_with_nothing_else_happening(served, monkeypatch):
    monkeypatch.setattr("nheww.store.STILL_AT_IT", timedelta(milliseconds=20))
    served.clock = lambda: datetime.now(UTC)
    await served.restart()
    ana, bruno = await served.logged_in(), await served.logged_in("Bruno")
    async with live(ana, 0) as news:
        await anext(news)
        await writing(bruno)
        assert (await anext(news))["doing"]
        assert (await anext(news))["doing"] == []


async def test_reading_and_writing_give_a_feed_one_event_in_a_while_and_a_message_does_not_wait(served):
    served.pace = 60
    await served.restart()
    ana, bruno = await served.logged_in(), await served.logged_in("Bruno")
    async with live(ana, 0) as news:
        await anext(news)
        for n in range(1, 21):
            await served.store.receive(Inbound(1, text=str(n)))
        while (await anext(news))["at"] < 20:
            pass
        for n in range(1, 21):
            await reach(bruno, n, n)
            await writing(bruno)
        # Without the pause the first of the forty would be told here.
        await write(ana, "oi", "a")
        told = await anext(news)
        assert [item["text"] for item in told["items"]] == ["oi"]
        assert (told["reached"], len(told["doing"])) == ([{"person": 2, "delivered": 20, "read": 20}], 1)


async def test_none_of_it_is_a_message_or_wakes_nheww(served):
    served.llm = llm = FakeLLM()
    await served.restart()
    bruno = await served.logged_in("Bruno")
    await write(bruno, "oi", "a")
    await served.engine.idle()
    asked, before = len(llm.requests + llm.routed), await served.store.conversa()
    await writing(bruno)
    await reach(bruno, 1, 1)
    await served.engine.idle()
    assert len(llm.requests + llm.routed) == asked
    assert await served.store.conversa() == before
    assert "writing" not in "\n".join(served.db.conn.iterdump())


@pytest.mark.parametrize("body", [{}, {"what": "sleeping"}, {"what": "writing", "text": "é segredo"}])
async def test_what_is_being_written_cannot_even_be_told(casa, body):
    ana = await casa.logged_in()
    answer = await ana.post("/api/conversa/doing", json=body)
    assert answer.status_code == 422 and "segredo" not in answer.text
