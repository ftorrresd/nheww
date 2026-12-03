"""People are served at the same time; one person's messages are worked one after the other.

The model here is a function, so a test can keep one run in the air while it looks at what
the others do. Nothing below depends on how fast anything is: where two things have to
overlap, the model waits until they do (and the test fails, after a few seconds, if they
never can).
"""

from __future__ import annotations

import asyncio
import json
import re
from collections import Counter

from nheww.engine import MSG_CREDITS_BACK, MSG_HELD, MSG_NO_CREDITS
from nheww.llm import OutOfCredits
from nheww.models import Inbound, Sender
from nheww.scheduler import DAILY
from tests.helpers import ANA, BRUNO, let_in, said, say, talking_to, use

PATIENCE = 5  # seconds a run waits for something that should happen at once


def text(message_id: int, body: str, sender=ANA) -> Inbound:
    return Inbound(chat_id=sender.telegram_id, sender=sender, message_id=message_id, text=body)


def first_step(messages: list[dict]) -> bool:
    """Is this the first time the model is called in this run (no tool has answered yet)?"""
    return not any(m["role"] == "tool" for m in messages)


def own_messages(transport, chat: int) -> list[str]:
    """What a person got about their own messages, in order: the answers and the lines about
    their subjects, with the subject numbers and times taken out (which person gets which number
    depends on who was quicker). What they were told about other people's entries is left out."""
    mine = [m for m in transport.everything if m["chat"] == chat and (m in transport.notices or m["reply_to"])]
    return [re.sub(r"Assunto \d+", "Assunto N", re.sub(r"\d{1,2}:\d{2}\.\Z", "HH:MM.", m["text"])) for m in mine]


class Watch:
    """Counts the runs in progress, per person and in all, as the model sees them."""

    def __init__(self) -> None:
        self.running: Counter[str] = Counter()
        self.most: Counter[str] = Counter()  # the most runs one person ever had at once
        self.most_people = 0  # the most people ever served at once
        self.order: list[str] = []  # the messages, in the order their runs began

    def begin(self, messages: list[dict]) -> str:
        who = talking_to(messages)
        self.running[who] += 1
        self.most[who] = max(self.most[who], self.running[who])
        self.most_people = max(self.most_people, sum(1 for n in self.running.values() if n))
        self.order.append(said(messages))
        return who

    def end(self, who: str) -> None:
        self.running[who] -= 1


async def test_one_person_is_answered_while_another_is_still_waiting(engine, llm, transport, db, ana, bruno):
    ana_is_being_served, ana_may_be_answered = asyncio.Event(), asyncio.Event()

    async def respond(messages):
        if talking_to(messages) == "Ana":
            ana_is_being_served.set()
            await ana_may_be_answered.wait()  # her answer takes long
            return say("Resposta para Ana.")
        return say("Resposta para Bruno.")

    llm.respond = respond
    slow = asyncio.create_task(engine.handle(text(10, "quanto gastamos no ano?")))
    await asyncio.wait_for(ana_is_being_served.wait(), PATIENCE)

    # Ana's run is in the air. Bruno writes now, and is served from beginning to end.
    await asyncio.wait_for(engine.handle(text(20, "quanto gastamos hoje?", sender=BRUNO)), PATIENCE)
    assert transport.all_to(222) == ["Resposta para Bruno."]  # settled at once: no line about it
    assert len(transport.raw) == 1
    assert transport.all_to(111) == [] and not slow.done()
    assert [r["status"] for r in await db.fetch("SELECT status FROM threads ORDER BY id")] == ["open", "cleared"]
    assert [r["status"] for r in await db.fetch("SELECT status FROM inbox ORDER BY id")] == ["queued", "done"]

    ana_may_be_answered.set()
    await asyncio.wait_for(slow, PATIENCE)
    assert transport.all_to(111) == ["Resposta para Ana."]
    assert await db.fetchval("SELECT count(*) FROM inbox WHERE status = 'done'") == 2


async def test_one_persons_messages_are_worked_one_at_a_time_in_the_order_they_were_sent(engine, llm, transport, db, ana, bruno):
    watch, both_served = Watch(), asyncio.Event()

    async def respond(messages):
        who = watch.begin(messages)
        try:
            if watch.most_people == 2:
                both_served.set()
            # Nobody's first answer comes before both people are being served: were they
            # served one after the other, this would wait for ever.
            await asyncio.wait_for(both_served.wait(), PATIENCE)
            await asyncio.sleep(0)  # let whoever is ready cut in, if anything allows it
        finally:
            watch.end(who)
        return say(f"Resposta a {said(messages)}")

    llm.respond = respond
    # Three messages each, all sent at the same instant.
    sent = [text(10, "a1"), text(20, "b1", sender=BRUNO), text(11, "a2"), text(21, "b2", sender=BRUNO),
            text(12, "a3"), text(22, "b3", sender=BRUNO)]
    await asyncio.wait_for(asyncio.gather(*(engine.handle(event) for event in sent)), 4 * PATIENCE)

    # The two were served at the same time, and neither ever had two runs going at once.
    assert watch.most_people == 2 and watch.most == {"Ana": 1, "Bruno": 1}
    # The queue kept the order of arrival, and each person's runs began in that order.
    assert [r["tg_message_id"] for r in await db.fetch("SELECT tg_message_id FROM inbox ORDER BY id")] == [10, 20, 11, 21, 12, 22]
    assert [m for m in watch.order if m.startswith("[Ana]")] == ["[Ana] a1", "[Ana] a2", "[Ana] a3"]
    assert [m for m in watch.order if m.startswith("[Bruno]")] == ["[Bruno] b1", "[Bruno] b2", "[Bruno] b3"]
    # In each chat the answers came in the order of the messages, each settled at once.
    for chat, name, letter in ((111, "Ana", "a"), (222, "Bruno", "b")):
        expected = [f"Resposta a [{name}] {letter}{n}" for n in (1, 2, 3)]
        assert own_messages(transport, chat) == expected
        answers = [m["reply_to"] for m in transport.sent if m["chat"] == chat]
        assert answers == sorted(answers) and len(answers) == 3  # each under the message it answers
    # Every run saw one message, its own: six threads, none mixed with another.
    for request in llm.requests:
        conversation = request[1]["content"].split("# This conversation")[1]
        assert [line for line in conversation.splitlines() if line.startswith("[")] == [said(request)]
    assert await db.fetchval("SELECT count(*) FROM threads WHERE status = 'cleared'") == 6
    assert await db.fetchval("SELECT count(*) FROM inbox WHERE status = 'done'") == 6


async def test_five_people_writing_at_once_get_their_own_entries_in_their_own_order(engine, llm, transport, store, db, ana, bruno):
    people = {"Ana": ANA, "Bruno": BRUNO}
    for i, name in enumerate(("Carla", "Davi", "Elisa")):
        people[name] = Sender(telegram_id=333 + 111 * i, name=f"{name} Telegram", username=None)
        await let_in(store, people[name], name)
    watch, crowded = Watch(), asyncio.Event()

    async def respond(messages):
        if not first_step(messages):
            return say("✅ Gasto registrado com sucesso.")
        who = watch.begin(messages)
        try:
            if watch.most_people >= 3:
                crowded.set()
            await asyncio.wait_for(crowded.wait(), PATIENCE)  # at least three served at once
        finally:
            watch.end(who)
        number = int(said(messages).split()[-1])
        purchase = {
            "kind": "expense", "amount": 100 * list(people).index(who) + number, "date": "2026-12-01",
            "description": f"Compra {number} de {who}", "category": "Mercado", "counterparty": "Mercado do Bairro",
        }
        return use(("record_transaction", purchase))

    llm.respond = respond
    # Four purchases each, twenty messages at once: Ana's first, Bruno's first, ..., Elisa's fourth.
    sent = [
        text(100 * (index + 1) + number, f"compra {number}", sender=sender)
        for number in (1, 2, 3, 4)
        for index, sender in enumerate(people.values())
    ]
    await asyncio.wait_for(asyncio.gather(*(engine.handle(event) for event in sent)), 12 * PATIENCE)

    assert watch.most_people >= 3 and set(watch.most.values()) == {1}
    # Twenty entries. Each belongs to who reported it, and was made in a thread of that person.
    entries = await db.fetch(
        """
        SELECT t.description, t.amount_cents, who.name AS person, by.name AS reported_by, owner.name AS thread_of
        FROM transactions t
        JOIN users who ON who.id = t.user_id
        JOIN users by ON by.id = t.created_by
        JOIN threads th ON th.id = t.thread_id
        JOIN users owner ON owner.id = th.user_id
        WHERE t.status = 'confirmed'
        """
    )
    assert len(entries) == 20
    for entry in entries:
        name = entry["description"].split(" de ")[1]
        assert (entry["person"], entry["reported_by"], entry["thread_of"]) == (name, name, name)
    assert sorted(e["description"] for e in entries) == sorted(f"Compra {n} de {name}" for n in (1, 2, 3, 4) for name in people)
    # One thread per message, each with one message of its person and nothing of anyone else.
    assert await db.fetchval("SELECT count(*) FROM threads WHERE status = 'cleared'") == 20
    assert await db.fetchval("SELECT count(*) FROM inbox WHERE status = 'done'") == 20
    assert await db.fetchval("SELECT max(n) FROM (SELECT count(*) AS n FROM messages WHERE direction = 'in' GROUP BY thread_id) x") == 1
    # Each person was answered in the order of their own messages, one thread after the other.
    for index, (name, sender) in enumerate(people.items()):
        chat = sender.telegram_id
        answers = [m["reply_to"] for m in transport.sent if m["chat"] == chat and m["reply_to"]]
        assert answers == [100 * (index + 1) + number for number in (1, 2, 3, 4)]
        assert [m for m in watch.order if m.startswith(f"[{name}]")] == [f"[{name}] compra {n}" for n in (1, 2, 3, 4)]
        # Each settled at its first answer: four answers, and no line about a subject.
        mine = own_messages(transport, chat)
        assert len(mine) == 4 and not any(m.startswith("Assunto") for m in mine)
        # And was told about the sixteen entries of the other four.
        told = [m["text"] for m in transport.sent if m["chat"] == chat and not m["reply_to"]]
        assert len(told) == 16 and not any(f"de {name} " in line for line in told)


async def test_the_same_purchase_reported_by_two_people_at_once_is_saved_once(engine, llm, transport, store, ana, bruno):
    market = {"kind": "expense", "amount": 250, "date": "2026-12-01", "description": "Mercado", "category": "Mercado", "counterparty": "Mercado do Bairro"}
    asked, both_ready = set(), asyncio.Event()

    async def respond(messages):
        results = [json.loads(m["content"]) for m in messages if m["role"] == "tool"]
        if results:
            return say("✅ Gasto registrado com sucesso (#1)." if results[0]["ok"] else "⚠️ Esse gasto já está registrado (#1).")
        asked.add(talking_to(messages))
        if len(asked) == 2:
            both_ready.set()
        await asyncio.wait_for(both_ready.wait(), PATIENCE)  # the two record it at the same moment
        return use(("record_transaction", market))

    llm.respond = respond
    await asyncio.wait_for(
        asyncio.gather(engine.handle(text(10, "250 no mercado")), engine.handle(text(20, "mercado, 250", sender=BRUNO))),
        2 * PATIENCE,
    )

    # One of the two was saved; the other was shown the entry that already existed.
    [entry] = await store.find_transactions()
    outcomes = [json.loads(m["content"]) for request in llm.requests for m in request if m["role"] == "tool"]
    assert sorted(o["ok"] for o in outcomes) == [False, True]
    refused = next(o for o in outcomes if not o["ok"])
    assert refused["status"] == "possible_duplicate" and refused["candidates"][0]["id"] == entry["id"]
    answers = sorted(m["text"] for m in transport.sent if m["reply_to"])
    assert answers == ["⚠️ Esse gasto já está registrado (#1).", "✅ Gasto registrado com sucesso (#1)."]


async def test_credits_ending_for_two_people_at_once_are_announced_once(engine, llm, transport, store, db, ana, bruno):
    asked, both_in_the_air = set(), asyncio.Event()

    async def broke(messages):
        asked.add(talking_to(messages))
        if len(asked) == 2:
            both_in_the_air.set()
        await asyncio.wait_for(both_in_the_air.wait(), PATIENCE)
        raise OutOfCredits("insufficient balance")

    llm.respond = broke
    await asyncio.wait_for(
        asyncio.gather(engine.handle(text(10, "paguei 45 no almoço")), engine.handle(text(20, "gastei 30 de uber", sender=BRUNO))),
        2 * PATIENCE,
    )

    # Both runs met the missing credits. Everyone is told once, and both messages are kept.
    assert await engine.held() and await store.queued_count() == 2
    assert transport.to(111) == [MSG_NO_CREDITS] and transport.to(222) == [MSG_NO_CREDITS]
    assert await db.fetchval("SELECT count(*) FROM runs") == 0

    # What arrives meanwhile is kept behind them; the model is not called for it.
    await engine.handle(text(11, "e 12 de café"))
    assert transport.to(111)[-1] == MSG_HELD and len(llm.requests) == 2

    # An attempt while there are still no credits tries one event, the oldest, and no more.
    tried: list[str] = []

    async def still_broke(messages):
        tried.append(said(messages))
        raise OutOfCredits("still nothing")

    llm.respond = still_broke
    await engine.retry()
    assert tried == ["[Ana] paguei 45 no almoço"] and await store.queued_count() == 3
    assert transport.to(222) == [MSG_NO_CREDITS]  # nobody is told again

    # Credits are back. The oldest event goes through, everyone is told once, and then both
    # people's lines are worked, each in its order.
    watch = Watch()

    async def back(messages):
        who = watch.begin(messages)
        await asyncio.sleep(0)
        watch.end(who)
        return say(f"Resposta a {said(messages)}")

    llm.respond = back
    await asyncio.wait_for(engine.retry(), 2 * PATIENCE)
    assert not await engine.held() and await store.queued_count() == 0
    assert transport.to(111) == [
        MSG_NO_CREDITS, MSG_HELD, MSG_CREDITS_BACK, "Resposta a [Ana] paguei 45 no almoço", "Resposta a [Ana] e 12 de café",
    ]
    assert transport.to(222) == [MSG_NO_CREDITS, MSG_CREDITS_BACK, "Resposta a [Bruno] gastei 30 de uber"]
    assert watch.order[0] == "[Ana] paguei 45 no almoço" and watch.most == {"Ana": 1, "Bruno": 1}
    # Each event was answered once, however many times it was tried, and no subject waited.
    assert Counter(own_messages(transport, 111)) == Counter(
        [MSG_HELD, "Resposta a [Ana] paguei 45 no almoço", "Resposta a [Ana] e 12 de café"]
    )
    assert own_messages(transport, 222) == ["Resposta a [Bruno] gastei 30 de uber"]


async def test_a_run_that_began_before_the_credits_ended_does_not_end_the_hold(engine, llm, transport, store, db, ana, bruno):
    ana_is_being_served, ana_may_be_answered = asyncio.Event(), asyncio.Event()

    async def respond(messages):
        if said(messages) == "[Ana] quanto gastamos no ano?":
            ana_is_being_served.set()
            await ana_may_be_answered.wait()
            return say("Resposta para Ana.")
        raise OutOfCredits("insufficient balance")

    llm.respond = respond
    first = asyncio.create_task(engine.handle(text(10, "quanto gastamos no ano?")))
    await asyncio.wait_for(ana_is_being_served.wait(), PATIENCE)
    # A second message of hers waits behind the first, and then Bruno's run meets no credits.
    second = asyncio.create_task(engine.handle(text(11, "e no mês?")))
    async with asyncio.timeout(PATIENCE):
        while await store.queued_count() < 2:  # noqa: ASYNC110 - the queue has no event to wait on
            await asyncio.sleep(0.01)
    await asyncio.wait_for(engine.handle(text(20, "gastei 30 de uber", sender=BRUNO)), PATIENCE)
    assert await engine.held() and transport.to(222) == [MSG_NO_CREDITS]

    # The answer that was already on its way still arrives. It says nothing about the credits:
    # the queue stays held, nobody is told they are back, and her second message is not begun.
    ana_may_be_answered.set()
    await asyncio.wait_for(asyncio.gather(first, second), PATIENCE)
    assert transport.to(111) == [MSG_NO_CREDITS, "Resposta para Ana."]
    assert await engine.held() and MSG_CREDITS_BACK not in transport.texts
    assert await store.queued_count() == 2 and len(llm.requests) == 2

    # When the model answers a run begun during the hold, it is over, and both lines go on.
    async def back(messages):
        return say(f"Resposta a {said(messages)}")

    llm.respond = back
    await asyncio.wait_for(engine.retry(), 2 * PATIENCE)
    assert not await engine.held() and await store.queued_count() == 0
    assert transport.to(111)[2:] == [MSG_CREDITS_BACK, "Resposta a [Ana] e no mês?"]
    assert transport.to(222)[1:] == [MSG_CREDITS_BACK, "Resposta a [Bruno] gastei 30 de uber"]


async def test_waiting_for_restarted_lines_that_have_already_finished_ends(engine, monkeypatch):
    """When a hold ends the lines are restarted in the background, and whoever caused it waits
    for them. A line can finish just before that wait begins. Waiting for something already
    finished gives the event loop no turn, so a wait that counted on the loop to tidy up
    behind the lines would spin for ever, and freeze the bot with it (it did, once in fifty
    runs of these tests)."""
    waits, gather = 0, asyncio.gather

    def counted(*tasks, **options):
        nonlocal waits
        waits += 1
        assert waits < 50, "the wait for lines that have finished never ends"
        return gather(*tasks, **options)

    monkeypatch.setattr(asyncio, "gather", counted)

    async def line() -> None:
        return None

    finished = asyncio.create_task(line())
    await finished
    engine._background.add(finished)  # finished, and nothing has taken it out yet
    await engine._settled()
    assert engine._background == set() and waits == 1


async def test_a_scheduled_report_and_a_persons_message_do_not_wait_for_each_other(engine, llm, transport, db, ana, bruno):
    ana_is_being_served, ana_may_be_answered = asyncio.Event(), asyncio.Event()

    async def respond(messages):
        if talking_to(messages) == "Ana":
            ana_is_being_served.set()
            await ana_may_be_answered.wait()
            return say("Resposta para Ana.")
        return say("Ontem: nenhum lançamento.")

    llm.respond = respond
    slow = asyncio.create_task(engine.handle(text(10, "quanto gastamos no ano?")))
    await asyncio.wait_for(ana_is_being_served.wait(), PATIENCE)

    # The daily report comes due while Ana's run is in the air: it goes out to both.
    assert await asyncio.wait_for(engine.run_task(DAILY), PATIENCE) is True
    assert transport.to(222) == ["Ontem: nenhum lançamento."]
    assert transport.all_to(111) == ["Ontem: nenhum lançamento."] and not slow.done()

    ana_may_be_answered.set()
    await asyncio.wait_for(slow, PATIENCE)
    assert transport.all_to(111)[-1:] == ["Resposta para Ana."]
    # The report was a thread of nobody, and Ana's was settled at once: no line about either,
    # and Ana's run did not see the report.
    assert transport.notices == [] and "Scheduled task" not in llm.requests[0][1]["content"]
