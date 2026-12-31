"""The conversa over HTTP: what a phone sends, what it gets back, and the live feed."""

from __future__ import annotations

import asyncio

import pytest

from nheww.conversa import StoredConversa
from nheww.models import Attachment, Inbound
from tests.helpers import FakeLLM, excluded, say, use
from tests.over_http import with_people
from tests.phones import Casa, ServedCasa, live, write


@pytest.fixture
async def casa(tmp_path):
    casa = await with_people(Casa(tmp_path / "nheww.db"))
    yield casa
    await casa.stop()


@pytest.fixture
async def served(tmp_path):
    casa = await with_people(ServedCasa(tmp_path / "nheww.db"))
    yield casa
    await casa.stop()


async def opened(phone, **asked) -> dict:
    answer = await phone.get("/api/conversa", params=asked)
    assert answer.status_code == 200, answer.text
    return answer.json()


def event(casa: Casa, **told) -> dict:
    """One piece of news, with what most of them say unless `told` otherwise."""
    return {"items": [], "quoted": [], "working": False, "doing": [], "people": [{"id": 1, "name": "Ana"}, {"id": 2, "name": "Bruno"}], "reached": [], "ledger": casa.db.ledger, "now": "2026-12-01T15:00:00Z", "today": "2026-12-01", "timezone": "America/Sao_Paulo", "restored": "", **told}


def texts(answer: dict) -> list[str]:
    return [item["text"] for item in answer["items"]]


# --- writing and reading --------------------------------------------------------------------------


async def test_what_one_person_writes_the_other_reads_as_it_was_typed(casa):
    ana, bruno = await casa.logged_in(), await casa.logged_in("Bruno")
    assert (await opened(ana))["people"] == [{"id": 1, "name": "Ana"}, {"id": 2, "name": "Bruno"}]
    typed = "mercado 120\n\n  farmácia 30\n<b>oi</b> &amp; 👩🏽‍👩🏽‍👧🏽 🇧🇷 1️⃣"
    sent = await write(ana, typed, "a")
    assert sent.status_code == 201
    casa.pass_time(minutes=1)
    await write(bruno, "certo", "b")

    first, second = (await opened(bruno))["items"]
    assert first == sent.json()
    assert (first["author"], first["text"], first["sent_at"]) == ({"id": 1, "name": "Ana"}, typed, "2026-12-01T15:00:00Z")
    assert (second["author"]["name"], second["text"]) == ("Bruno", "certo")


async def test_a_long_answer_goes_compressed_to_whoever_can_open_it(casa):
    ana = await casa.logged_in()
    assert "content-encoding" not in (await ana.get("/api/me")).headers  # one packet either way
    for number in range(20):
        await write(ana, f"paguei {number} na padaria, pix", f"{number}")
    sizes = {}
    for asked in ("gzip, deflate, br", "br", ""):
        async with ana.stream("GET", "/api/conversa", headers={"accept-encoding": asked}) as answer:
            sent = b"".join([piece async for piece in answer.aiter_raw()])
        assert int(answer.headers["content-length"]) == len(sent)
        assert ("content-encoding" in answer.headers) == (b"padaria" not in sent) == asked.startswith("gzip")
        sizes[asked] = len(sent)
    assert sizes["gzip, deflate, br"] < sizes[""] / 5 and sizes["br"] == sizes[""]


async def test_the_same_message_sent_again_is_one_message(casa):
    ana, bruno = await casa.logged_in(), await casa.logged_in("Bruno")
    first = await write(ana, "oi", "a")
    again = await write(ana, "oi", "a")
    assert (again.status_code, again.json()) == (200, first.json())
    assert (await write(bruno, "oi", "a")).status_code == 201  # another person's is another
    assert texts(await opened(ana)) == ["oi", "oi"]


@pytest.mark.parametrize("body", [
    {"key": "message-a", "text": " \n "}, {"key": "message-a", "text": "a" * 10_001}, {"key": "a", "text": "oi"},
    {"key": "message a", "text": "oi"}, {"text": "oi"}, {"key": "message-a", "text": "oi", "author": 2},
])
async def test_a_message_that_is_not_one_is_refused(casa, body):
    ana = await casa.logged_in()
    assert (await ana.post("/api/conversa", json=body)).status_code == 422
    assert texts(await opened(ana)) == []


async def test_the_longest_message_fits_whatever_it_is_made_of(casa):
    ana = await casa.logged_in()
    for key, char in (("a", "€"), ("b", "🍕"), ("c", "\x01")):
        assert (await write(ana, char * (10_000 // len(char.encode("utf-16-le")) * 2), key)).status_code == 201


async def test_older_messages_come_a_page_at_a_time(casa):
    ana = await casa.logged_in()
    for n in range(1, 121):
        await casa.store.receive(Inbound(1, key=str(n), text=str(n)))
    page = await opened(ana)
    read = texts(page)
    assert read == [str(n) for n in range(71, 121)]
    while page["before"] is not None:
        answer = await ana.get("/api/conversa/older", params={"before": page["before"]})
        page = answer.json()
        read = texts(page) + read
    assert read == [str(n) for n in range(1, 121)]


async def test_it_opens_with_everything_since_what_was_read(casa):
    ana = await casa.logged_in()
    for n in range(1, 121):
        await casa.store.receive(Inbound(1, key=str(n), text=str(n)))
    assert texts(await opened(ana, read=10))[0] == "10"
    assert texts(await opened(ana, read=119))[0] == "71"  # a page, at least


@pytest.mark.parametrize("address", ["/api/conversa?read=x", "/api/conversa/older", "/api/conversa/older?before=x", "/api/conversa/mine", "/api/conversa/mine?before=x", "/api/conversa/around", "/api/conversa/newer?after=x", "/api/conversa/live", "/api/conversa/live?after=9999999999999999999999"])
async def test_an_address_that_makes_no_sense_is_refused(casa, address):
    ana = await casa.logged_in()
    assert (await ana.get(address)).status_code == 422


# --- what one wrote ---------------------------------------------------------------------------------


async def mine(phone, before: int = 10**9) -> tuple[list[str], int | None]:
    answer = await phone.get("/api/conversa/mine", params={"before": before})
    assert answer.status_code == 200, answer.text
    return [one["text"] for one in answer.json()["texts"]], answer.json()["before"]


async def test_what_one_wrote_comes_a_round_at_a_time_and_only_to_who_wrote_it(casa):
    ana, bruno = await casa.logged_in(), await casa.logged_in("Bruno")
    for n in range(1, 46):
        await casa.store.receive(Inbound(1, key=str(n), text=f"ana {n}"))
        await casa.store.receive(Inbound(2, key=str(n), text=f"bruno {n}"))
    read, before = await mine(ana)
    assert read == [f"ana {n}" for n in range(26, 46)]
    while before is not None:
        texts, before = await mine(ana, before)
        read = texts + read
    assert read == [f"ana {n}" for n in range(1, 46)]
    assert (await mine(bruno))[0] == [f"bruno {n}" for n in range(26, 46)]
    assert await mine(bruno, 1) == ([], None)
    assert (await casa.phone().get("/api/conversa/mine", params={"before": 9})).status_code == 401


async def test_what_one_wrote_has_the_words_of_an_audio_and_no_file_without_words_or_deleted_message(casa):
    ana = await casa.logged_in()
    await casa.store.receive(Inbound(1, key="a", text="olha isso", attachments=[Attachment("image", "one")]))
    await casa.store.receive(Inbound(1, key="b", attachments=[Attachment("image", "two")]))
    spoken = await casa.store.receive(Inbound(1, key="c", attachments=[Attachment("voice", "three", duration=3)]))
    assert (await mine(ana))[0] == ["olha isso"]
    await casa.store.heard(spoken.message_id, "heard", "falei isto")
    gone = (await write(ana, "apagada", "d")).json()["id"]
    assert (await mine(ana))[0] == ["olha isso", "falei isto", "apagada"]
    assert (await ana.post("/api/conversa/delete", json={"place": gone})).status_code == 200
    assert await mine(ana) == (["olha isso", "falei isto"], None)


# --- replies --------------------------------------------------------------------------------------


async def reply(phone, text: str, key: str, to: int) -> dict:
    answer = await phone.post("/api/conversa", json={"key": f"message-{key}", "text": text, "reply_to": to})
    assert answer.status_code == 201, answer.text
    return answer.json()


def quotes(answer: dict) -> list[int | None]:
    return [item["quote"] for item in answer["items"]]


async def test_a_reply_says_what_it_quotes_and_brings_an_original_from_another_page(casa):
    ana, bruno = await casa.logged_in(), await casa.logged_in("Bruno")
    original = (await write(bruno, "você busca na escola?", "a")).json()
    near = await reply(ana, "busco", "b", original["id"])
    assert near["quote"] == original["id"]
    page = await opened(bruno)
    assert (quotes(page), page["quoted"]) == ([None, original["id"]], [])  # it is on the page

    for n in range(60):
        await casa.store.receive(Inbound(1, text=str(n)))
    await reply(ana, "já busquei", "c", original["id"])
    page = await opened(bruno)
    assert texts(page)[0] == "11" and page["quoted"] == [original]
    # An original that is a reply itself says so there too.
    await reply(bruno, "ótimo", "d", near["id"])
    assert (await opened(bruno))["quoted"] == [original, near]


async def test_a_reply_to_something_that_is_not_there_quotes_nothing(casa):
    ana = await casa.logged_in()
    assert (await reply(ana, "oi", "a", 99))["quote"] is None


@pytest.mark.parametrize("to", ["1", 0, -1, 10**15 + 1, 1.5])
async def test_a_reply_to_what_is_no_place_is_refused(casa, to):
    ana = await casa.logged_in()
    assert (await ana.post("/api/conversa", json={"key": "message-a", "text": "oi", "reply_to": to})).status_code == 422


async def test_an_answer_from_nheww_quotes_only_when_something_else_came_in_between(casa):
    ana, conversa = await casa.logged_in(), StoredConversa(casa.store)
    thread = await casa.store.create_thread(1)
    first = (await write(ana, "quanto gastei?", "a")).json()["id"]
    await conversa.say("Gastou R$ 45,00.", thread_id=thread, reply_to=first)
    assert quotes(await opened(ana)) == [None, None]
    # More of the same answer is nothing else.
    await conversa.say("E mais isto.", thread_id=thread)
    await conversa.say("É isso.", thread_id=thread, reply_to=first)
    assert quotes(await opened(ana))[-1] is None

    second = (await write(ana, "e em maio?", "b")).json()["id"]
    third = (await write(ana, "e em junho?", "c")).json()["id"]
    await conversa.say("Em maio, nada.", thread_id=thread, reply_to=second)
    await conversa.say("Em junho, também.", thread_id=thread, reply_to=third)
    assert quotes(await opened(ana))[-2:] == [second, third]


async def test_the_messages_around_an_old_one_and_the_ones_after_them(casa):
    ana = await casa.logged_in()
    for n in range(1, 301):
        await casa.store.receive(Inbound(1, text=str(n)))
    around = (await ana.get("/api/conversa/around", params={"place": 100})).json()
    assert texts(around) == [str(n) for n in range(51, 151)]
    assert (around["before"], around["after"]) == (51, 150)
    read, after = [], around["after"]
    while after is not None:
        page = (await ana.get("/api/conversa/newer", params={"after": after})).json()
        read, after = read + texts(page), page["after"]
    assert read == [str(n) for n in range(151, 301)]
    ends = (await ana.get("/api/conversa/around", params={"place": 300})).json()
    assert (ends["before"], ends["after"]) == (251, None)
    start = (await ana.get("/api/conversa/around", params={"place": 1})).json()
    assert (start["before"], start["after"]) == (None, 51)


# --- nheww is not in it yet -----------------------------------------------------------------------


LUNCH = {"kind": "expense", "amount": 1045, "date": "2026-12-01", "description": "Almoço", "category": "Restaurantes", "method": "credit_card", "installments": 3, "counterparty": "Sabor Mineiro"}


async def test_a_lancamento_appears_as_a_line_for_both(served):
    served.llm = llm = FakeLLM()
    await served.restart()
    ana, bruno = await served.logged_in(), await served.logged_in("Bruno")
    seen, turns = asyncio.Event(), [use(("record_transaction", LUNCH)), say("")]

    async def once_seen(_messages):
        await seen.wait()
        return turns.pop(0)

    llm.respond = once_seen
    async with live(bruno, 0) as news:
        assert (await anext(news))["working"] is False
        sent = await write(ana, "paguei 1045 no almoço no Sabor Mineiro, em 3x no crédito", "a")
        assert sent.status_code == 201 and sent.json()["entry"] is None
        items, working = [], []
        while len(items) < 2:
            told = await anext(news)
            items += told["items"]
            working.append(told["working"])
            if told["working"]:
                seen.set()
    # nheww was seen at work, and no longer when the line was there.
    assert True in working and working[-1] is False
    line = items[1]
    assert (line["author"], line["text"], line["quote"]) == (None, "", None)
    assert line["entry"] == {
        "number": 1, "kind": "expense", "amount": "1.045,00", "counterparty": "Sabor Mineiro", "category": "Restaurantes",
        "categories": ["Restaurantes"],
        "method": "Crédito em 3x de R$ 348,33", "date": "2026-12-01", "person": "Ana", "excluded": False, "edited": False, "revision": 1, "done": "registrado", "receipt": None,
        "parcelas": 3, "whole": True, "coming": False,
    }
    assert (await opened(ana))["items"] == items

    # It follows the ledger, and a reply to it quotes it.
    await served.store.update_transaction(1, {"method": "unknown", "installments": None})
    await excluded(served.store, 1)
    turns.append(say("Certo."))
    await reply(bruno, "que caro", "b", line["id"])
    await served.engine.idle()
    now = await opened(bruno)
    [line] = [i for i in now["items"] if i["entry"]]
    assert (line["entry"]["method"], line["entry"]["excluded"]) == (None, True)
    assert [i["quote"] for i in now["items"] if i["text"] == "que caro"] == [line["id"]]


async def test_a_message_sent_twice_is_worked_on_once(casa):
    casa.llm = llm = FakeLLM()
    await casa.restart()
    ana = await casa.logged_in()
    llm.queue(say("Bom dia, Ana."))
    first, again = await write(ana, "@nheww bom dia", "a"), await write(ana, "@nheww bom dia", "a")
    assert (first.status_code, again.status_code, first.json()) == (201, 200, again.json())
    await casa.engine.idle()
    assert texts(await opened(ana)) == ["@nheww bom dia", "Bom dia, Ana."]


# --- the live feed --------------------------------------------------------------------------------


async def test_a_message_appears_on_the_other_devices_by_itself(served):
    ana, bruno = await served.logged_in(), await served.logged_in("Bruno")
    at = (await opened(bruno))["at"]
    async with live(bruno, at) as news:
        assert (await anext(news))["items"] == []  # connected
        sent = (await write(ana, "oi\nBruno", "a")).json()
        assert await anext(news) == event(served, at=sent["changed"], items=[sent])


async def test_a_reply_that_arrives_brings_its_original(served):
    ana, bruno = await served.logged_in(), await served.logged_in("Bruno")
    original = (await write(ana, "oi", "a")).json()
    async with live(bruno, original["changed"]) as news:
        assert (await anext(news))["quoted"] == []
        sent = await reply(ana, "oi?", "b", original["id"])
        assert await anext(news) == event(served, at=sent["changed"], items=[sent], quoted=[original])


async def test_somebody_who_joins_the_casa_is_told_to_the_feeds_that_are_open(served):
    served.beat = 0.01
    await served.restart()
    ana = await served.logged_in()
    async with live(ana, 0) as news:
        assert [one["name"] for one in (await anext(news))["people"]] == ["Ana", "Bruno"]
        await served.store.add_person("Carla")
        async for piece in news:
            if len(piece["people"]) == 3:
                assert piece["people"][-1]["name"] == "Carla"
                break


async def test_a_device_catches_up_from_the_last_thing_it_had(served):
    ana, bruno = await served.logged_in(), await served.logged_in("Bruno")
    async with live(bruno, 0) as news:
        await anext(news)
        await write(ana, "um", "1")
        had = await anext(news)
    for n in range(2, 260):
        await served.store.receive(Inbound(1, key=str(n), text=str(n)))
    async with live(bruno, had["at"]) as news:
        missed = []
        while len(missed) < 258:
            missed += texts(await anext(news))
        assert missed == [str(n) for n in range(2, 260)]
        await write(ana, "agora", "agora")
        assert texts(await anext(news)) == ["agora"]


async def test_everyone_sees_what_was_written_at_the_same_moment_in_the_same_order(served):
    ana, bruno = await served.logged_in(), await served.logged_in("Bruno")
    async with live(ana, 0) as hers, live(bruno, 0) as his:
        await asyncio.gather(*(write(p, f"{n} {who}", f"{n}") for n in range(10) for p, who in ((ana, "Ana"), (bruno, "Bruno"))))

        async def seen(news) -> list[int]:
            ids: list[int] = []
            while len(ids) < 20:
                ids += [item["id"] for item in (await anext(news))["items"]]
            return ids

        first, second = await seen(hers), await seen(his)
    assert first == second == sorted(first) == [i["id"] for i in (await opened(ana))["items"]]


async def test_a_quiet_feed_gives_a_sign_of_life(served):
    served.beat = 0.01
    await served.restart()
    ana = await served.logged_in()
    async with live(ana, 0) as news:
        assert [await anext(news) for _ in range(3)] == [event(served, at=0)] * 3


async def test_a_feed_ends_when_its_device_is_disconnected(served):
    lost, ana = await served.logged_in(), await served.logged_in()
    async with live(lost, 0) as news:
        await anext(news)
        [device] = [d for d in (await lost.get("/api/devices")).json()["devices"] if d["this"]]
        await ana.delete(f"/api/devices/{device['id']}")
        await write(ana, "ninguém mais lê isto", "a")
        assert [piece async for piece in news] == []
    assert (await lost.get("/api/conversa/live?after=0")).status_code == 401


async def said(news) -> list[dict]:
    """The next items; what comes without any only says that the feed is alive."""
    while not (items := (await anext(news))["items"]):
        pass
    return items


async def test_a_device_has_three_feeds_and_the_oldest_gives_way(served):
    """A phone that changes networks leaves feeds behind that nobody reads any more."""
    ana, other = await served.logged_in(), await served.logged_in()
    async with live(other, 0) as elsewhere, live(ana, 0) as first, live(ana, 0) as second, live(ana, 0) as third:
        for news in (elsewhere, first, second, third):
            await anext(news)
        async with live(ana, 0) as fourth:
            await anext(fourth)
            assert [piece async for piece in first] == []  # it ended
            sent = (await write(ana, "oi", "a")).json()
            for news in (elsewhere, second, third, fourth):
                assert await said(news) == [sent]
        async with live(ana, 0) as fifth:  # the fourth left, so there is room
            await anext(fifth)
            again = (await write(ana, "oi", "b")).json()
            assert await said(second) == [again]


async def test_a_quiet_feed_ends_soon_after_a_password_reset_by_another_process(served):
    from nheww.db import Database
    from nheww.identity import Identity
    from nheww.store import Store

    served.beat = 0.01
    await served.restart()
    ana = await served.logged_in()
    async with live(ana, 0) as news:
        await anext(news)
        other = Database(served.path, "America/Sao_Paulo")
        await other.connect()
        await Identity(Store(other), work=2).set_login("Ana", "margarida branca")
        await other.close()
        assert [piece async for piece in news if piece["items"]] == []  # it ends


async def test_a_device_ahead_of_the_conversa_is_told_where_it_is(served):
    # The database was put back from a copy: what the device had last is no longer there.
    ana = await served.logged_in()
    await write(ana, "oi", "a")
    async with live(ana, 50) as news:
        assert await anext(news) == event(served, at=1)


async def test_nheww_stops_at_once_with_feeds_open(served):
    ana = await served.logged_in()
    async with live(ana, 0) as news:
        await anext(news)
        async with asyncio.timeout(3):  # not the 5 s that work in progress is given
            served.server.stop()
            assert [piece async for piece in news] == []
            await served.serving
