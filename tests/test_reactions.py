"""Reactions (#37): what a person leaves on a message, how everyone sees it, and what it never does.
Over HTTP, as a phone does it."""

from __future__ import annotations

import httpx
import pytest

from nheww.models import Attachment, Inbound
from tests.helpers import FakeLLM, say, use
from tests.phones import PASSWORD, Casa, write
from tests.pictures import receipt
from tests.test_files import send

QUIET = '{"kind": "talk"}'
LUNCH = {"kind": "expense", "amount": 45, "description": "Almoço", "counterparty": "Sabor Mineiro", "category": "Restaurantes", "method": "pix"}


@pytest.fixture
async def casa(tmp_path):
    casa = Casa(tmp_path / "nheww.db")
    casa.llm = FakeLLM()
    await casa.start()
    for name in ("Ana", "Bruno", "Carla"):
        await casa.identity.set_login(name, PASSWORD)
    yield casa
    await casa.stop()


async def talk(casa, phone, text: str = "busco sim, 17h", key: str = "talk") -> int:
    """A message nheww stays out of. -> its place."""
    casa.llm.route(QUIET)
    place = (await write(phone, text, key)).json()["id"]
    await casa.engine.idle()
    return place


async def react(phone, place: int, emoji: str | None) -> httpx.Response:
    return await phone.post("/api/conversa/react", json={"place": place, "emoji": emoji})


async def reactions(phone, place: int) -> list[tuple[str, str]]:
    items = (await phone.get("/api/conversa")).json()["items"]
    [found] = [item for item in items if item["id"] == place]
    return [(one["person"]["name"], one["emoji"]) for one in found["reactions"]]


# --- one for each person --------------------------------------------------------------------------


async def test_each_person_has_one_reaction_that_can_be_changed_and_taken_back(casa):
    ana, bruno = await casa.logged_in("Ana"), await casa.logged_in("Bruno")
    place = await talk(casa, ana)
    answer = await react(bruno, place, "👍")
    assert answer.status_code == 200
    assert answer.json()["reactions"] == [{"person": {"id": 2, "name": "Bruno"}, "emoji": "👍"}]
    await react(ana, place, "😂")
    assert await reactions(ana, place) == [("Bruno", "👍"), ("Ana", "😂")]
    await react(bruno, place, "❤️")
    assert await reactions(ana, place) == [("Bruno", "❤️"), ("Ana", "😂")]
    await react(bruno, place, None)
    assert (await react(bruno, place, None)).status_code == 200  # sent twice
    assert await reactions(ana, place) == [("Ana", "😂")]


async def test_a_reaction_changes_the_message_for_everyone_and_not_its_place(casa):
    ana, bruno = await casa.logged_in("Ana"), await casa.logged_in("Bruno")
    place = await talk(casa, ana)
    await talk(casa, bruno, "certo", "b")
    at = await casa.store.conversa_end()
    await react(bruno, place, "👍")
    [news] = await casa.store.conversa(at)
    assert news["id"] == place
    # The same one again is nothing new.
    at = await casa.store.conversa_end()
    await react(bruno, place, "👍")
    assert await casa.store.conversa(at) == []


@pytest.mark.parametrize("emoji", ["👍", "👍🏽", "❤️", "❤", "🇧🇷", "👩🏽‍👩🏽‍👧🏽‍👦🏽", "🏴󠁧󠁢󠁳󠁣󠁴󠁿", "🏳️‍🌈", "🧑🏿‍❤️‍💋‍🧑🏻", "1️⃣", "#️⃣", "🫩", "🪎", "⚠️"])
async def test_any_emoji_is_one_whatever_its_length(casa, emoji):
    ana = await casa.logged_in()
    place = await talk(casa, ana)
    assert (await react(ana, place, emoji)).status_code == 200
    assert await reactions(ana, place) == [("Ana", emoji)]


@pytest.mark.parametrize("other", ["", " ", "a", "1", "#", "👍👍", "👍 ", "👍a", "ok", "🇧", "\ufe0f", "\u200d", "👍\u200d", "🏽‍", "<b>", "👩" + "\u200d👩" * 40])
async def test_what_is_not_one_emoji_is_refused(casa, other):
    ana = await casa.logged_in()
    place = await talk(casa, ana)
    assert (await react(ana, place, other)).status_code == 422
    assert await reactions(ana, place) == []


async def test_lancamentos_and_what_nheww_says_take_reactions_too(casa):
    ana, bruno = await casa.logged_in("Ana"), await casa.logged_in("Bruno")
    casa.llm.queue(use(("record_transaction", LUNCH)), say("✅ Registrei o almoço, Ana."))
    await write(ana, "@nheww paguei 45 no almoço no Sabor Mineiro, pix", "a")
    await casa.engine.idle()
    [_, said, line] = (await ana.get("/api/conversa")).json()["items"]
    assert line["entry"] and said["author"] is None
    for item in (said, line):
        assert (await react(bruno, item["id"], "😮")).status_code == 200
        assert await reactions(ana, item["id"]) == [("Bruno", "😮")]


async def test_there_is_nothing_to_react_to_where_nobody_sees_a_message(casa):
    ana = await casa.logged_in()
    assert (await react(ana, 99, "👍")).status_code == 404
    casa.llm.queue(use(("ask_question", {"question": "Foi no Pix?", "options": ["Sim"]})))
    await write(ana, "@nheww paguei 45", "a")
    await casa.engine.idle()
    casa.llm.queue(say("Certo."))
    question = (await ana.get("/api/conversa")).json()["items"][-1]["question"]["id"]
    await ana.post("/api/conversa/answer", json={"question": question, "option": 0})
    await casa.engine.idle()
    [tapped] = [item["id"] for item in await casa.store.conversa() if item["kind"] == "button"]
    assert (await react(ana, tapped, "👍")).status_code == 404
    assert (await casa.phone().post("/api/conversa/react", json={"place": 1, "emoji": "👍"})).status_code == 401


# --- what it never does ---------------------------------------------------------------------------


async def test_nheww_never_acts_on_a_reaction_nor_takes_it_for_an_answer(casa):
    ana, bruno = await casa.logged_in("Ana"), await casa.logged_in("Bruno")
    casa.llm.queue(use(("ask_question", {"question": "Foi no Pix?", "options": ["Sim", "Não"], "entry": {"kind": "expense", "amount": 45, "counterparty": "Sabor Mineiro"}})))
    await write(ana, "paguei 45 no Sabor Mineiro", "a")
    await casa.engine.idle()
    asked, steps = len(casa.llm.requests), len(casa.llm.routed)
    line = (await ana.get("/api/conversa")).json()["items"][-1]
    await react(bruno, line["id"], "👍")
    await casa.engine.idle()
    now = (await ana.get("/api/conversa")).json()["items"]
    assert now[-1]["question"]["waits"] and now[-1]["pending"] and len(now) == 2
    assert (len(casa.llm.requests), len(casa.llm.routed)) == (asked, steps)
    # Nor is it shown one.
    casa.llm.queue(say("Oi, Ana."))
    await write(ana, "@nheww oi", "b")
    await casa.engine.idle()
    assert "👍" not in casa.llm.last_context


# --- who is told ----------------------------------------------------------------------------------


async def told(casa, seconds: float = 10) -> None:
    casa.pass_time(seconds=seconds)
    await casa.notify()


async def test_only_whoever_wrote_the_message_is_told(casa):
    ana, hers = await casa.notified_phone("Ana")
    bruno, his = await casa.notified_phone("Bruno")
    _, carlas = await casa.notified_phone("Carla")
    place = await talk(casa, ana)
    await told(casa)
    for browser in (his, carlas):
        browser.got.clear()
    await react(bruno, place, "👍")
    await react(ana, place, "😂")
    await told(casa)
    assert hers.told == [("Bruno", "Reagiu com 👍 a “busco sim, 17h”")]
    assert hers.got[0]["place"] == place
    assert his.told == carlas.told == []
    # Nobody wrote what nheww said or the line of a lançamento.
    casa.llm.queue(use(("record_transaction", LUNCH)), say("✅ Registrei o almoço, Ana."))
    await write(ana, "@nheww paguei 45 no almoço no Sabor Mineiro, pix", "b")
    await told(casa)
    hers.got.clear()
    for item in (await ana.get("/api/conversa")).json()["items"][-2:]:
        await react(bruno, item["id"], "👍")
    await told(casa)
    assert hers.told == []


async def test_changing_ones_mind_tells_once_and_the_last_word(casa):
    ana, hers = await casa.notified_phone("Ana")
    bruno = await casa.logged_in("Bruno")
    place = await talk(casa, ana)
    for emoji in ("👍", "😂", None, "❤️"):
        await react(bruno, place, emoji)
        await casa.notify()
    assert hers.told == []  # it waits a moment
    await told(casa)
    assert hers.told == [("Bruno", "Reagiu com ❤️ a “busco sim, 17h”")]
    # Once told, nothing that is done to it is told again.
    for emoji in ("😢", None, "👍"):
        await react(bruno, place, emoji)
        await told(casa)
    assert len(hers.told) == 1


async def test_one_taken_back_at_once_is_never_told(casa):
    ana, hers = await casa.notified_phone("Ana")
    bruno = await casa.logged_in("Bruno")
    place = await talk(casa, ana)
    await react(bruno, place, "👍")
    assert 0 < await casa.notifications.look() <= 10
    await react(bruno, place, None)
    await told(casa)
    assert hers.told == []


async def test_a_reaction_to_a_picture_says_so(casa):
    ana, hers = await casa.notified_phone("Ana")
    bruno = await casa.logged_in("Bruno")
    casa.llm.queue(use(("stay_quiet", {})))
    place = (await send(ana, receipt())).json()["id"]
    await casa.engine.idle()
    await react(bruno, place, "😮")
    await told(casa)
    assert hers.told == [("Bruno", "Reagiu com 😮 à sua foto")]


async def test_a_reaction_survives_a_restart_and_is_told_then(casa):
    ana, hers = await casa.notified_phone("Ana")
    bruno = await casa.logged_in("Bruno")
    place = await talk(casa, ana)
    await react(bruno, place, "👍")
    await casa.restart()
    await told(casa)
    assert await reactions(ana, place) == [("Bruno", "👍")]
    assert len(hers.told) == 1
    assert await casa.store.receive(Inbound(1, key="x", text="", attachments=[Attachment("image", "one")]))
