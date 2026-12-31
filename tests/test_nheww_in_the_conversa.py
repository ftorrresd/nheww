"""nheww in a conversa that people use to talk to each other: what it acts on, what it stays out
of, how it is seen at work, and that every message is handled once whatever happens (#9)."""

from __future__ import annotations

import asyncio
from decimal import Decimal

import pytest

from nheww.conversa import StoredConversa
from nheww.db import Database
from nheww.engine import (
    MSG_CREDITS_BACK,
    MSG_ERROR,
    MSG_GIVEN_UP,
    MSG_HELD,
    MSG_LIMIT,
    MSG_NO_CREDITS,
    MSG_UNREAD,
    Engine,
)
from nheww.llm import OutOfCredits
from nheww.models import Inbound
from nheww.store import Store
from tests.helpers import ANA, BRUNO, FakeFiles, FakeLLM, let_in, said, say, use

LUNCH = {
    "kind": "expense", "amount": 45, "description": "Almoço", "counterparty": "Sabor Mineiro",
    "category": "Restaurantes", "method": "pix",
}
TALK = '{"kind": "talk"}'
MONEY = '{"kind": "money"}'


def text(key: int, body: str, sender=ANA, **more) -> Inbound:
    return Inbound(sender.id, key=str(key), text=body, **more)


# --- staying out ----------------------------------------------------------------------------------


async def test_a_talk_between_two_people_gets_no_reply_and_records_nothing(engine, llm, conversa, store, db, ana, bruno):
    llm.route(TALK, TALK)
    await engine.handle(text(1, "você busca na escola hoje?"))
    await engine.handle(text(2, "busco às 17h", BRUNO))
    await engine.handle(text(3, "👍"))
    assert conversa.items == [] and conversa.worked == [] and llm.requests == []
    assert await store.find_transactions() == [] and await store.queued_count() == 0
    assert await db.fetchval("SELECT count(*) FROM threads") == 0
    assert len(llm.routed) == 2  # the 👍 needed no model


@pytest.mark.parametrize(("written", "left"), [
    ("✅ Registrei o almoço, Ana.", None),
    ("✅ Registrei o almoço, Ana.\n\nÉ a primeira vez que o Sabor Mineiro aparece por aqui.", "É a primeira vez que o Sabor Mineiro aparece por aqui."),
    ("✅ Registrei o almoço. Ficou como gasto do Bruno.", "Ficou como gasto do Bruno."),
    ("Ficou como gasto do Bruno, que pagou pelo Pix.", "Ficou como gasto do Bruno."),
    ("Mantive em Restaurantes, como das outras vezes.", None),
    ("Anotei como lançamento 1, no Pix.", None),
    ("O almoço deu R$ 45,00.", None),
    ("O outro, de R$ 45,00, já estava registrado.", "O outro, de R$ 45,00, já estava registrado."),
    ("Considerei o Sabor Mineiro, o único restaurante que conheço.", "Considerei o Sabor Mineiro, o único restaurante que conheço."),
])
async def test_what_the_line_says_is_not_said_again_to_people_who_called_nobody(engine, llm, conversa, ana, written, left):
    llm.queue(use(("record_transaction", LUNCH)), say(written))
    await engine.handle(text(1, "paguei 45 no almoço no Sabor Mineiro, pix"))
    assert [item["text"] for item in conversa.items if item["kind"] == "text"] == ([left] if left else [])
    assert [item["kind"] for item in conversa.items][-1] == "entry"


async def test_a_company_with_the_name_of_a_category_may_be_named(engine, llm, conversa, store, ana):
    store.add_category("Energia")
    remark = "Coloquei em Energia do Vale, a única conta de luz que conheço."
    llm.queue(use(("record_transaction", LUNCH | {"counterparty": "Energia do Vale", "category": "Energia"})), say(remark))
    await engine.handle(text(1, "paguei 45 na conta de luz, pix"))
    assert conversa.texts == [remark]


async def test_what_the_model_thinks_aloud_is_not_shown(engine, llm, conversa, ana):
    aloud = say("Actually, let me write the reply: the entry was recorded.")
    llm.queue(use(("record_transaction", LUNCH)), aloud, say("-"))
    await engine.handle(text(1, "paguei 45 no almoço no Sabor Mineiro, pix"))
    assert [item["kind"] for item in conversa.items] == ["entry"]


async def test_nobody_is_told_to_confirm_what_is_not_there(engine, llm, conversa, store, ana):
    llm.queue(use(("record_transaction", LUNCH)), say("-"))
    await engine.handle(text(1, "paguei 45 no almoço no Sabor Mineiro, pix"))
    # The model says that there is a button, and had not asked for it: it is told, and does.
    ready = say("É só confirmar no lançamento abaixo, Ana.")
    llm.queue(ready, use(("offer_exclusion", {"transaction_id": 1})), ready)
    await engine.handle(text(2, "@nheww apaga o almoço"))
    assert "neither offer_exclusion, offer_merge, offer_removal nor save_fixo put a button there" in llm.requests[-1][3]["content"]
    assert conversa.texts == ["É só confirmar no lançamento abaixo, Ana."]
    assert conversa.items[-1]["done"] == "a excluir"
    # If it insists, nobody is told.
    llm.queue(ready, say("Confirme abaixo, Ana."))
    await engine.handle(text(3, "@nheww apaga o almoço"))
    assert len([said for said in conversa.texts if "onfirm" in said]) == 1


async def test_a_question_does_not_end_the_run_while_another_call_was_refused(engine, llm, conversa, store, ana):
    """Seen with the real model: of two purchases in a message one was asked about, the call that records
    the other had a mistake, and it was lost."""
    ask = ("ask_question", {"question": "O Pix para a Ronalda foi de quê?", "options": ["Casa"], "entry": {"kind": "expense", "amount": 150, "counterparty": "Ronalda"}})
    wrong = {name: value for name, value in LUNCH.items() if name != "kind"}
    llm.queue(use(("record_transaction", wrong), ask), use(("record_transaction", LUNCH)), say("-"))
    await engine.handle(text(1, "45 no almoço no Sabor Mineiro e um pix de 150 pra Ronalda"))
    assert [entry["counterparty"] for entry in await store.find_transactions()] == ["Sabor Mineiro"]
    assert [entry["draft"]["counterparty"] for entry in await store.pending_entries()] == ["Ronalda"]


@pytest.mark.parametrize("nothing", ["-", " -\n", "—", ""])
async def test_a_recorded_entry_needs_no_words(engine, llm, conversa, ana, nothing):
    llm.queue(use(("record_transaction", LUNCH)), say(nothing))
    await engine.handle(text(1, "paguei 45 no almoço no Sabor Mineiro, pix"))
    assert [item["kind"] for item in conversa.items] == ["entry"]
    # Whoever called waits for a word.
    llm.queue(use(("record_transaction", LUNCH | {"amount": 12})), say(nothing))
    await engine.handle(text(2, "@nheww paguei 12 no Sabor Mineiro, pix"))
    assert [item["kind"] for item in conversa.items] == ["entry", "text", "entry"]
    assert conversa.items[1]["text"] == "✅ Registrei o lançamento."


@pytest.mark.parametrize(("written", "shown"), [("-\n\nCriei a categoria Lanches.", "Criei a categoria Lanches."), ("- um\n- dois", "- um\n- dois")])
async def test_the_mark_for_nothing_is_not_shown_before_a_remark(engine, llm, conversa, ana, written, shown):
    llm.queue(use(("record_transaction", LUNCH)), say(written))
    await engine.handle(text(1, "paguei 45 no almoço no Sabor Mineiro, pix"))
    assert conversa.items[0]["text"] == shown


async def test_what_the_first_step_let_through_the_run_may_still_leave_alone(engine, llm, conversa, store, db, ana, bruno):
    llm.queue(use(("stay_quiet", {})))
    await engine.handle(text(1, "o encanador cobra 200"))
    assert conversa.items == [] and len(llm.requests) == 1
    assert tuple(await db.fetchrow("SELECT route, routed_by, status, thread_id FROM inbox")) == ("quiet", "run", "done", None)
    # For who reads it next it was talk, and nothing of it is a conversation of nheww's.
    llm.queue(say("Certo."))
    await engine.handle(text(2, "@nheww oi", BRUNO))
    assert "you stayed out of it]\n| o encanador cobra 200" in llm.last_context
    assert "Earlier conversations (closed" not in llm.last_context


async def test_leaving_a_message_alone_keeps_the_question_that_was_open(engine, llm, conversa, store, ana):
    ask = ("ask_question", {"question": "Onde foi o almoço?", "options": ["Sabor Mineiro"]})
    llm.queue(use(ask))
    await engine.handle(text(1, "paguei 45 no almoço"))
    llm.route('{"kind": "answer", "thread": 1}')
    llm.queue(use(("stay_quiet", {})))
    await engine.handle(text(2, "já volto"))
    assert len(conversa.items) == 1 and len(await store.open_questions()) == 1
    # And it can still be answered.
    llm.route('{"kind": "answer", "thread": 1}')
    llm.queue(use(("record_transaction", LUNCH)), say(""))
    await engine.handle(text(3, "no Sabor Mineiro"))
    assert len(await store.find_transactions()) == 1 and "já volto" not in llm.last_context.split("# This conversation")[1]


async def test_called_it_cannot_leave_a_message_alone(engine, llm, conversa, ana):
    llm.queue(use(("stay_quiet", {})), say("Bom dia, Ana."))
    await engine.handle(text(1, "bom dia, nheww!"))
    assert conversa.texts == ["Bom dia, Ana."] and llm.tool_results()[0]["ok"] is False
    assert llm.last_context.endswith("The new message calls you: it gets an answer.")
    # A reply to something it said calls it too.
    llm.queue(use(("stay_quiet", {})), say("De nada."))
    await engine.handle(text(2, "obrigada", reply_to=conversa.items[-1]["id"]))
    assert conversa.texts[-1] == "De nada." and llm.routed == []


async def test_nor_after_it_did_something(engine, llm, conversa, ana):
    llm.queue(use(("record_transaction", LUNCH), ("stay_quiet", {})), say(""))
    await engine.handle(text(1, "paguei 45 no Sabor Mineiro, pix"))
    assert [i["kind"] for i in conversa.items] == ["entry"]  # the line is all that is said
    assert llm.tool_results()[1]["ok"] is False


async def test_a_run_knows_what_was_said_around_the_message(engine, llm, conversa, store, ana, bruno):
    llm.route(TALK, MONEY)
    await engine.handle(text(1, "e o almoço, quanto deu?"))
    llm.queue(use(("record_transaction", LUNCH)), say(""))
    await engine.handle(text(2, "foi 45", BRUNO))
    before, this = llm.last_context.split("# This conversation (oldest first)\n")
    assert "you stayed out of it]\n| e o almoço, quanto deu?" in before and "almoço" not in this
    assert [e["person"] for e in await store.find_transactions()] == ["Bruno"]


async def test_anyone_may_go_on_from_an_answer(engine, llm, conversa, ana, bruno):
    llm.queue(say("Em novembro foram R$ 80,00."))
    await engine.handle(text(1, "quanto gastamos no mercado em novembro?"))
    llm.queue(say("Em outubro foram R$ 70,00."))
    await engine.handle(text(2, "e em outubro?", BRUNO))
    assert "[Ana]\n| quanto gastamos no mercado em novembro?\n[nheww]\n| Em novembro foram R$ 80,00." in llm.last_context
    assert conversa.to(BRUNO) == ["Em outubro foram R$ 70,00."]


async def test_a_purchase_the_other_already_told_is_not_recorded_again_before_an_answer(engine, llm, conversa, store, ana, bruno):
    llm.queue(use(("record_transaction", LUNCH)), say(""))
    await engine.handle(text(1, "paguei 45 no Sabor Mineiro, pix"))
    ask = ("ask_question", {"question": "É o mesmo almoço que a Ana já contou?", "options": ["É o mesmo", "É outro"], "transaction_id": 1})
    llm.queue(use(("record_transaction", LUNCH)), use(ask))
    await engine.handle(text(2, "45 no Sabor Mineiro no pix", BRUNO))
    assert llm.tool_results()[0]["status"] == "possible_duplicate"
    assert len(await store.find_transactions()) == 1 and conversa.items[-1]["kind"] == "question"


# --- the daily limit, the credits, and a provider that fails --------------------------------------


async def test_the_first_step_does_not_count_and_over_the_limit_people_go_on(engine, llm, conversa, settings, db, ana, bruno):
    settings.daily_run_limit = 1
    llm.route(*[TALK] * 5)
    for n in range(5):
        await engine.handle(text(n, "conversa entre nós"))
    llm.queue(say("Foram R$ 45,00."))
    await engine.handle(text(10, "quanto gastamos?"))  # the one run of the day is still there
    assert conversa.texts == ["Foram R$ 45,00."]
    llm.route(TALK, MONEY)
    await engine.handle(text(11, "busco às 17h", BRUNO))
    assert len(conversa.texts) == 1
    await engine.handle(text(12, "paguei 45 no almoço", BRUNO))
    assert conversa.texts[1:] == [MSG_LIMIT] and conversa.items[-1]["answers"] == 12
    assert await db.fetchval("SELECT count(*) FROM runs") == 1


async def test_without_credits_only_who_called_is_answered_and_all_is_read_later_in_order(engine, llm, conversa, store, ana, bruno):
    llm.route(OutOfCredits("gone"))
    await engine.handle(text(1, "paguei 45 no almoço"))
    await engine.handle(text(2, "busco às 17h", BRUNO))
    await engine.handle(text(3, "e gastei 12 de café"))
    await engine.handle(text(4, "@nheww quanto gastei?", BRUNO))
    assert conversa.texts == [MSG_NO_CREDITS, MSG_HELD] and await store.queued_count() == 4

    read = []

    async def answer(messages):
        read.append(said(messages))
        return say(f"Resposta {len(read)}.")

    async def classify(_instructions, content):
        return say(TALK if "busco" in content.rpartition("New message")[2] else MONEY)

    llm.respond, llm.classify = answer, classify
    await engine.retry()
    assert await store.queued_count() == 0 and conversa.texts.count(MSG_CREDITS_BACK) == 1
    assert [one for one in read if "[Ana]" in one] == ["[Ana] paguei 45 no almoço", "[Ana] e gastei 12 de café"]
    assert sum("busco" in one for one in read) == 0


async def test_a_talk_at_the_head_of_the_queue_ends_the_hold(engine, llm, conversa, store, ana):
    llm.route(OutOfCredits("gone"), TALK)
    await engine.handle(text(1, "busco às 17h"))
    await engine.retry()
    assert conversa.texts == [MSG_NO_CREDITS, MSG_CREDITS_BACK] and not await engine.held()


async def test_when_the_provider_fails_what_may_be_money_is_never_lost_in_silence(engine, llm, conversa, ana, bruno):
    def down():
        llm.route(RuntimeError("timeout"))
        llm.queue(RuntimeError("timeout"))

    down()
    await engine.handle(text(1, "que dia lindo"))
    assert conversa.texts == [MSG_UNREAD]  # the first is told
    down()
    await engine.handle(text(2, "não é?", BRUNO))
    assert conversa.texts == [MSG_UNREAD]  # talk goes on without nheww butting in at each message
    down()
    await engine.handle(text(3, "paguei 45 no almoço"))
    assert conversa.texts == [MSG_UNREAD] * 2 and conversa.items[-1]["answers"] == 3
    llm.queue(RuntimeError("timeout"))
    await engine.handle(text(4, "@nheww e aí?"))
    assert conversa.texts[-1] == MSG_ERROR


# --- at work --------------------------------------------------------------------------------------


async def test_it_is_seen_at_work_only_on_what_it_acts_on_and_until_it_answers(engine, llm, conversa, store, ana):
    seen = []

    async def respond(_messages):
        seen.append(set(store.news.at_work))
        return say("Certo.")

    llm.respond = respond
    await engine.handle(text(1, "@nheww oi"))
    assert seen == [{ana.id}] and store.news.at_work == set()
    assert conversa.worked[-1][1] is False
    assert (ana.id, False, 0) in conversa.worked  # it ended before the answer was there
    llm.respond = None
    llm.queue(RuntimeError("down"))
    await engine.handle(text(2, "@nheww oi"))
    assert store.news.at_work == set()


async def test_who_writes_does_not_wait_for_nheww(engine, llm, store, ana, bruno):
    working, go = asyncio.Event(), asyncio.Event()

    async def slow(_messages):
        working.set()
        await go.wait()
        return say("Certo.")

    llm.respond = slow
    assert await engine.receive(text(1, "@nheww oi")) == (1, True)
    await working.wait()
    llm.route(TALK)
    assert await engine.receive(text(2, "busco às 17h")) == (2, True)
    assert await engine.receive(text(3, "ok", BRUNO)) == (3, True)
    assert [i["id"] for i in await store.conversa()] == [1, 2, 3]
    assert await engine.receive(text(1, "@nheww oi")) == (1, False)  # sent twice by the device
    go.set()
    await engine.idle()
    assert await store.queued_count() == 0


async def test_stopping_leaves_what_did_not_end_in_the_queue(engine, llm, store, ana):
    begun = asyncio.Event()

    async def never(_messages):
        begun.set()
        await asyncio.Event().wait()

    llm.respond = never
    await engine.receive(text(1, "@nheww oi"))
    await begun.wait()
    await engine.stop(0.01)
    assert await store.queued_count() == 1 and store.news.at_work == set()


# --- exactly once ---------------------------------------------------------------------------------


class Killed(BaseException):
    """The program ends here."""


class Frail(FakeLLM):
    """Like the real one, it does not remember what it did before a stop. `lives` calls and
    statements from now the program is gone."""

    async def chat(self, messages, tools):
        self.requests.append(messages)
        if messages[-1]["role"] == "tool":
            return say("✅ Registrei os dois, Ana.")
        return use(("record_transaction", LUNCH), ("record_transaction", LUNCH | {"amount": 12, "counterparty": "Café Aurora"}), ("remember", {"text": "Almoço é no Pix"}))


@pytest.mark.parametrize("body", ["@nheww anota 45 no Sabor Mineiro e 12 no Café Aurora, e lembra que almoço é no pix", "paguei 45 no Sabor Mineiro e 12 no Café Aurora"])
async def test_stopped_anywhere_and_started_again_it_handles_the_message_exactly_once(tmp_path, settings, monkeypatch, body):
    async def life(path, dies_at: int | None) -> tuple[bool, list, list, list]:
        """One message. The program dies at the nth statement, and is started again."""
        db = Database(path, "America/Sao_Paulo")
        await db.connect()
        await db.initialize()
        store = Store(db)
        await let_in(store, ANA)
        await store.receive(text(1, body))
        engine = Engine(settings, store, Frail(), StoredConversa(store), FakeFiles())
        left = [dies_at]
        real = Database.rows, Database.run

        def frail(original):
            def statement(self, sql, *args):
                if left[0] is not None:
                    left[0] -= 1
                    if left[0] < 0:
                        raise Killed
                return original(self, sql, *args)

            return statement

        died = False
        with monkeypatch.context() as patch:
            patch.setattr(Database, "rows", frail(real[0]))
            patch.setattr(Database, "run", frail(real[1]))
            try:
                await engine.start()
            except BaseException as exc:
                if not any(isinstance(e, Killed) for e in [exc, *getattr(exc, "exceptions", ())]):
                    raise
            died = left[0] is not None and left[0] < 0
        await db.close()

        db = Database(path, "America/Sao_Paulo")
        await db.connect()
        store = Store(db)
        engine = Engine(settings, store, Frail(), StoredConversa(store), FakeFiles())
        await engine.start()
        assert await store.queued_count() == 0
        entries = sorted(Decimal(e["amount"]) for e in await store.find_transactions())
        items = [(i["kind"], i["text"], i["entry"] and i["entry"]["amount"]) for i in await store.conversa() if i["direction"] == "out"]
        notes = [n["text"] for n in await store.list_notes()]
        await db.close()
        return died, entries, items, notes

    _, entries, items, notes = await life(tmp_path / "whole.db", None)
    assert entries == [12, 45] and len([i for i in items if i[0] == "entry"]) == 2 and len(notes) == 1
    at, died = 0, True
    while died:
        died, *came = await life(tmp_path / f"{at}.db", at)
        assert came[0] == entries and came[2] == notes, f"stopped at statement {at}"
        shown = [i for i in came[1] if i[0] in ("entry", "text")]
        assert sorted(map(str, shown)) == sorted(str(i) for i in items if i[0] in ("entry", "text")), f"stopped at statement {at}"
        at += 1
    assert at > 20


def another_life(settings, store, llm) -> Engine:
    return Engine(settings, store, llm, StoredConversa(store), FakeFiles())


async def test_a_message_that_ends_the_program_is_given_up_after_three_times(settings, store, ana, bruno):
    class Deadly(FakeLLM):
        async def chat(self, messages, tools):
            if "fatal\n  ↑ NEW MESSAGE" in messages[-1]["content"]:
                raise Killed
            return say("Certo.")

    await store.receive(text(1, "@nheww fatal"))
    await store.receive(text(2, "@nheww oi", BRUNO))
    await store.receive(text(3, "@nheww oi de novo"))
    for _ in range(3):
        with pytest.raises(Killed):
            await another_life(settings, store, Deadly()).start()
    await another_life(settings, store, Deadly()).start()
    assert await store.queued_count() == 0
    answers = {i["reply_to"]: i["text"] for i in await store.conversa() if i["direction"] == "out"}
    assert answers == {1: MSG_GIVEN_UP, 2: "Certo.", 3: "Certo."}


async def test_restarts_and_missing_credits_do_not_use_up_the_tries_of_a_message(settings, store, llm, ana):
    begun = asyncio.Event()

    async def never(_messages):
        begun.set()
        await asyncio.Event().wait()

    await store.receive(text(1, "@nheww oi"))
    for _ in range(5):  # as many deployments, each while nheww works on it
        begun.clear()
        llm.respond = never
        engine = another_life(settings, store, llm)
        working = asyncio.create_task(engine.start())
        await begun.wait()
        working.cancel()
        await asyncio.gather(working, return_exceptions=True)
    llm.respond = None
    llm.queue(*(OutOfCredits("no credits") for _ in range(5)), say("Certo."))
    engine = another_life(settings, store, llm)
    for _ in range(6):
        await engine.drain()
    assert await store.queued_count() == 0
    assert [i["text"] for i in await store.conversa() if i["direction"] == "out"][-1] == "Certo."
