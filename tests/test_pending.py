"""Pending entries: what nheww was told and cannot record yet, because a detail is missing (#10).

Tried as two phones would, over HTTP, with a scripted model."""

from __future__ import annotations

import asyncio
import contextlib
import json

import pytest

from nheww import exclusion
from nheww.conversa import StoredConversa
from nheww.db import Database
from nheww.engine import Engine
from nheww.llm import OutOfCredits
from nheww.models import Inbound
from nheww.store import Store
from tests.helpers import ANA, BRUNO, FakeFiles, FakeLLM, excluded, let_in, rows_with, say, use
from tests.phones import PASSWORD, Casa, write

PIX = {"kind": "expense", "amount": 150, "counterparty": "Ronalda", "method": "pix"}
ASK_WHAT = ("ask_question", {"question": "Foi referente a quê?", "options": ["Diarista", "Jardim"], "entry": PIX})
CLEANING = PIX | {"description": "Faxina", "category": "Diarista"}
LUNCH = {"kind": "expense", "amount": 45, "method": "pix", "category": "Restaurantes"}
ASK_WHERE = ("ask_question", {"question": "Onde foi o almoço?", "options": ["Sabor Mineiro"], "entry": LUNCH})


@pytest.fixture
async def casa(tmp_path):
    casa = Casa(tmp_path / "nheww.db")
    casa.llm = FakeLLM()
    await casa.start()
    for name in ("Ana", "Bruno"):
        await casa.identity.set_login(name, PASSWORD)
    for name in ("Diarista", "Lanches"):
        casa.store.add_category(name)
    yield casa
    await casa.stop()


@pytest.fixture
async def ana(casa):
    return await casa.logged_in("Ana")


@pytest.fixture
async def bruno(casa):
    return await casa.logged_in("Bruno")


async def items(phone) -> list[dict]:
    return (await phone.get("/api/conversa")).json()["items"]


async def line(phone, place: int) -> dict:
    [found] = [item for item in await items(phone) if item["id"] == place]
    return found


async def tell(casa, phone, text: str, key: str, *turns, route: str | None = None) -> None:
    """A message, and what the model answers to it."""
    if route:
        casa.llm.route(route)
    casa.llm.queue(*turns)
    answer = await write(phone, text, key)
    assert answer.status_code == 201, answer.text
    await casa.engine.idle()


async def pending(casa, phone) -> dict:
    """Bruno told of a Pix, and what it was for is missing. -> its line."""
    await tell(casa, phone, "pix de 150 pra Ronalda", "pix", use(ASK_WHAT))
    return (await items(phone))[-1]


async def tap(phone, item: dict, option: int = 0):
    return await phone.post("/api/conversa/answer", json={"question": item["question"]["id"], "option": option})


async def ledger(casa) -> list[dict]:
    return await casa.store.find_transactions()


async def test_a_tap_records_what_was_pending_in_the_same_place(casa, ana, bruno):
    asked = await pending(casa, bruno)
    assert asked["text"] == "Foi referente a quê?" and asked["entry"] is None and asked["author"] is None
    assert asked["question"]["options"] == ["Diarista", "Jardim"] and asked["question"]["waits"]
    assert (asked["pending"]["counterparty"], asked["pending"]["amount"], asked["pending"]["method"], asked["pending"]["category"]) == ("Ronalda", "150,00", "Pix", None)
    assert await ledger(casa) == []

    casa.pass_time(days=3)
    casa.llm.queue(use(("record_transaction", CLEANING)), say("-"))
    answer = await tap(ana, asked)
    assert answer.status_code == 200 and answer.json()["question"]["answer"] == "Diarista"
    assert answer.json()["question"]["by"] == "Ana" and not answer.json()["question"]["waits"]
    await casa.engine.idle()

    said = await items(bruno)
    assert [item["id"] for item in said] == [said[0]["id"], asked["id"]]  # nothing else was said
    done = said[-1]
    assert (done["entry"]["counterparty"], done["entry"]["category"], done["entry"]["done"]) == ("Ronalda", "Diarista", "registrado")
    assert (done["pending"], done["question"], done["text"]) == (None, None, "")
    # It is Bruno's, of the day he told of it, whoever answered and whenever.
    [entry] = await ledger(casa)
    assert (entry["person"], entry["date"], entry["time"]) == ("Bruno", "2026-12-01", "12:00")


def words_to(phone_items: list[dict]) -> list[str]:
    """What nheww said in words, and what people wrote."""
    return [item["text"] for item in phone_items if not item["pending"]]


@pytest.mark.parametrize("who", ["Ana", "Bruno"])
async def test_either_of_them_can_answer_in_words(casa, ana, bruno, who):
    asked = await pending(casa, bruno)
    phone = ana if who == "Ana" else bruno
    thread = (await casa.store.pending_entries())[0]["thread_id"]
    casa.pass_time(minutes=2)
    turns = use(("record_transaction", CLEANING)), say("✅ Registrei a faxina.")
    await tell(casa, phone, "foi a faxina", "answer", *turns, route=f'{{"kind": "answer", "thread": {thread}}}')
    said = await items(ana)
    assert (said[1]["id"], said[1]["entry"]["category"], said[1]["pending"]) == (asked["id"], "Diarista", None)
    assert [item["text"] for item in said] == ["pix de 150 pra Ronalda", "", "foi a faxina", "✅ Registrei a faxina."]
    assert (await ledger(casa))[0]["person"] == "Bruno"


async def test_what_was_said_of_it_before_the_answer_is_kept(casa, ana, bruno):
    known = {"kind": "expense", "amount": 150, "counterparty": "Ronalda", "method": "pix", "notes": "O Bruno devolve metade"}
    ask = use(("ask_question", {"question": "Foi de quê?", "options": ["Casa"], "entry": known}))
    await tell(casa, ana, "pix de 150 pra Ronalda, o Bruno devolve metade", "asked", ask)
    thread = (await casa.store.pending_entries())[0]["thread_id"]
    turns = use(("record_transaction", CLEANING)), say("✅ Registrei a faxina.")
    await tell(casa, ana, "foi a faxina", "answer", *turns, route=f'{{"kind": "answer", "thread": {thread}}}')
    assert (await casa.store.get_transaction(1))["notes"] == "O Bruno devolve metade"


async def test_what_an_answer_told_is_not_lost_in_the_next_question(casa, ana, bruno):
    ask = ("ask_question", {"question": "Quem recebeu, e quanto foi?", "entry": {"kind": "expense", "method": "pix"}})
    await tell(casa, ana, "fiz um pix", "asked", use(ask))
    [waiting] = await casa.store.pending_entries()
    again = {"question": "Quanto foi o Pix para a Ronalda?", "pending": waiting["id"]}
    # The first try leaves out who received it: nothing is asked, and the model is told.
    turns = use(("ask_question", again)), use(("ask_question", again | {"entry": {"counterparty": "Ronalda"}}))
    await tell(casa, ana, "foi pra Ronalda", "answer", *turns, route=f'{{"kind": "answer", "thread": {waiting["thread_id"]}}}')
    [waiting] = await casa.store.pending_entries()
    assert (waiting["draft"]["counterparty"], waiting["question"]) == ("Ronalda", "Quanto foi o Pix para a Ronalda?")


async def test_a_reply_to_its_line_answers_it_however_late_and_whatever_it_says(casa, ana, bruno):
    asked = await pending(casa, bruno)
    casa.pass_time(days=40)
    casa.llm.queue(use(("record_transaction", CLEANING)), say("✅ Registrei a faxina, Ana."))
    sent = {"key": "message-late", "text": "a de sempre", "reply_to": asked["id"]}
    assert (await ana.post("/api/conversa", json=sent)).status_code == 201
    await casa.engine.idle()
    assert (await line(ana, asked["id"]))["entry"]["date"] == "2026-12-01"
    assert len(casa.llm.routed) == 1  # only the first message was: a reply says where it belongs
    assert "It answers your question about P1." in casa.llm.last_context
    assert "(begun 2026-12-01 12:00" in casa.llm.last_context


async def test_the_first_of_two_taps_counts_and_the_second_person_is_told(casa, ana, bruno):
    asked = await pending(casa, bruno)
    casa.llm.queue(use(("record_transaction", CLEANING)), say("-"))
    first, second = await asyncio.gather(tap(bruno, asked, 0), tap(ana, asked, 1))
    assert (first.status_code, second.status_code) == (200, 409)
    assert second.json()["error"] == "Bruno já respondeu: Diarista."
    # The same tap again, whose answer was lost on the way, is no second answer.
    assert (await tap(bruno, asked, 0)).status_code == 200
    await casa.engine.idle()
    assert (await tap(bruno, asked, 0)).status_code == 200
    # One made without a connection, that arrives when all is settled.
    casa.pass_time(hours=5)
    assert (await tap(ana, asked, 0)).json()["error"] == "Bruno já respondeu: Diarista."
    assert len(await ledger(casa)) == 1 and len(casa.llm.requests) == 3
    assert len(await items(ana)) == 2


async def test_a_tap_and_words_at_the_same_moment_the_first_counts(casa, ana, bruno):
    asked = await pending(casa, bruno)
    release = asyncio.Event()
    turns = [use(("record_transaction", CLEANING)), say("-")]

    async def slow(messages):
        await release.wait()
        return turns.pop(0)

    casa.llm.respond = slow
    assert (await tap(bruno, asked)).status_code == 200
    # Ana writes while nheww is still at work on what Bruno tapped.
    sent = {"key": "message-late", "text": "foi o jardim", "reply_to": asked["id"]}
    assert (await ana.post("/api/conversa", json=sent)).status_code == 201
    await asyncio.sleep(0.05)
    release.set()
    await casa.engine.idle()
    [entry] = await ledger(casa)
    assert entry["category"] == "Diarista" and turns == []
    told = (await items(ana))[-1]
    assert told["text"] == (
        "⚠️ Bruno respondeu primeiro, Ana, e o lançamento já está registrado. "
        "Se algo nele não estiver certo, me diga e eu corrijo."
    )


async def test_two_written_answers_settle_it_once(casa, ana, bruno):
    asked = await pending(casa, bruno)
    casa.llm.queue_for("Ana", use(("record_transaction", CLEANING)), say("✅ Registrei a faxina."))
    casa.llm.queue_for("Bruno", use(("record_transaction", CLEANING)), say("✅ Registrei a faxina."))
    for phone, key in ((ana, "hers"), (bruno, "his")):
        await phone.post("/api/conversa", json={"key": f"message-{key}", "text": "a faxina", "reply_to": asked["id"]})
    await casa.engine.idle()
    assert len(await ledger(casa)) == 1
    said = words_to(await items(ana))
    assert len([text for text in said if text.startswith("✅")]) == 1
    assert len([text for text in said if "respondeu primeiro" in text]) == 1


async def test_it_survives_a_restart_and_any_time(casa, ana, bruno):
    asked = await pending(casa, bruno)
    await casa.restart()
    casa.pass_time(days=60)
    await casa.engine.sweep()
    assert await line(ana, asked["id"]) == asked
    assert await items(ana) == await items(bruno) and len(await items(ana)) == 2  # no notice either
    casa.llm.queue(use(("record_transaction", CLEANING)), say("-"))
    assert (await tap(ana, asked)).status_code == 200
    await casa.engine.idle()
    assert (await line(ana, asked["id"]))["entry"]["date"] == "2026-12-01"


async def test_a_tap_taken_just_before_a_stop_is_worked_on_after_it(casa, ana, bruno):
    asked = await pending(casa, bruno)
    working = asyncio.Event()

    async def never(messages):
        working.set()
        await asyncio.Event().wait()

    casa.llm.respond = never
    assert (await tap(ana, asked)).status_code == 200
    await working.wait()
    await casa.restart()
    casa.llm.respond = None
    casa.llm.queue(use(("record_transaction", CLEANING)), say("-"))
    await casa.engine.start()
    assert (await line(bruno, asked["id"]))["entry"]["category"] == "Diarista"
    assert len(await ledger(casa)) == 1


async def test_what_was_recorded_just_before_a_stop_is_not_recorded_again(casa, ana, bruno):
    asked = await pending(casa, bruno)
    recorded = asyncio.Event()
    turns = [use(("record_transaction", CLEANING))]

    async def stops_after_recording(messages):
        if turns:
            return turns.pop()
        recorded.set()
        await asyncio.Event().wait()

    casa.llm.respond = stops_after_recording
    assert (await tap(ana, asked)).status_code == 200
    await recorded.wait()
    await casa.restart()
    casa.llm.respond = None
    # The model does not see that it had, and records it once more.
    casa.llm.queue(use(("record_transaction", CLEANING)), say("-"))
    await casa.engine.start()
    assert len(await ledger(casa)) == 1
    assert [bool(item["entry"]) for item in await items(ana)] == [False, True]


@pytest.mark.parametrize("ending", ["fails", "says nothing", "asks again"])
async def test_it_goes_on_waiting_when_the_answer_comes_to_nothing(casa, ana, bruno, ending):
    asked = await pending(casa, bruno)
    again = use(("ask_question", {"question": "Diarista ou faxineira nova?", "options": ["Diarista", "Nova"]}))
    casa.llm.queue({"fails": RuntimeError("timeout"), "says nothing": say("Certo, Ana."), "asks again": again}[ending])
    await tap(ana, asked)
    await casa.engine.idle()
    now = await line(ana, asked["id"])
    assert now["question"]["waits"] and now["question"]["answer"] is None and now["pending"] == asked["pending"]
    said = await items(ana)
    if ending == "asks again":
        # The line asks what is asked now, and nothing else is seen of it.
        assert (now["text"], now["question"]["options"]) == ("Diarista ou faxineira nova?", ["Diarista", "Nova"])
        assert len(said) == 2
    else:
        assert now["text"] == asked["text"] and len(said) == 3
    casa.llm.queue(use(("record_transaction", CLEANING)), say("-"))
    assert (await tap(bruno, now)).status_code == 200
    await casa.engine.idle()
    assert (await line(ana, asked["id"]))["entry"]


async def test_without_credits_the_answer_waits_and_then_counts(casa, ana, bruno):
    asked = await pending(casa, bruno)
    casa.llm.queue(OutOfCredits("insufficient balance"))
    assert (await tap(ana, asked)).status_code == 200
    await casa.engine.idle()
    held = await line(bruno, asked["id"])
    assert (held["question"]["answer"], held["question"]["by"], held["question"]["waits"]) == ("Diarista", "Ana", False)
    casa.pass_time(hours=9)
    casa.llm.queue(use(("record_transaction", CLEANING)), say("-"))
    await casa.engine.drain()
    assert (await line(bruno, asked["id"]))["entry"]["category"] == "Diarista"


async def test_it_is_in_no_total_and_in_nothing_the_model_can_query(casa, ana, bruno):
    await pending(casa, bruno)
    asks = [
        ("query_ledger", {"sql": "SELECT count(*) AS n, sum(amount) AS total FROM ledger"}),
        ("query_ledger", {"sql": "SELECT draft FROM pending_entries"}),
        ("find_transactions", {"text": "Ronalda"}),
    ]
    await tell(casa, ana, "@nheww quanto gastamos?", "total", use(*asks), say("Ainda nada, Ana."))
    totals, table, found = casa.llm.tool_results()
    assert totals["rows"] == [[0, None]] and "Ronalda" not in json.dumps(found)
    assert table["ok"] is False and "Ronalda" not in json.dumps(table)
    # What the model knows of it says that it is not in the ledger.
    assert "# Pending entries (not in the ledger" in casa.llm.last_context


async def two_pending(casa, phone) -> tuple[dict, dict]:
    await tell(casa, phone, "pix de 150 pra Ronalda e 45 no almoço, no pix", "both", use(ASK_WHAT, ASK_WHERE))
    return tuple((await items(phone))[-2:])


async def test_one_message_may_leave_several_waiting_and_each_answer_is_its_own(casa, ana, bruno):
    pix, lunch = await two_pending(casa, bruno)
    assert (pix["pending"]["counterparty"], lunch["pending"]["amount"]) == ("Ronalda", "45,00")
    casa.llm.queue(use(("record_transaction", LUNCH | {"counterparty": "Sabor Mineiro", "description": "Almoço"})), say("-"))
    await tap(ana, lunch)
    await casa.engine.idle()
    assert (await line(ana, lunch["id"]))["entry"]["counterparty"] == "Sabor Mineiro"
    assert (await line(ana, pix["id"])) == pix  # untouched, and still to be tapped
    casa.llm.queue(use(("record_transaction", CLEANING)), say("-"))
    await tap(bruno, pix)
    await casa.engine.idle()
    assert (await line(ana, pix["id"]))["entry"]["category"] == "Diarista"


async def test_an_answer_recorded_on_the_wrong_one_is_refused(casa, ana, bruno):
    pix, lunch = await two_pending(casa, bruno)
    # The model takes the tap on the lunch for the Pix. Nothing of the lunch fits it.
    casa.llm.queue(use(("record_transaction", CLEANING)), say("Certo."))
    await tap(ana, lunch)
    await casa.engine.idle()
    assert await ledger(casa) == [] or (await line(ana, lunch["id"]))["pending"]
    [refused] = casa.llm.tool_results()
    assert refused["ok"] is False and "P1" in refused["error"]
    assert (await line(ana, lunch["id"]))["question"]["waits"] and (await line(ana, pix["id"]))["question"]["waits"]


async def test_an_hour_later_a_bare_number_settles_nothing(casa, ana, bruno):
    asked = await pending(casa, bruno)
    casa.pass_time(hours=1)
    # The first step is not even shown the question, and a run that insists is refused.
    insists = use(("record_transaction", CLEANING | {"pending": 1})), say("-")
    await tell(casa, ana, "foi a faxina", "talk", *insists, route='{"kind": "money"}')
    assert "Open questions" not in casa.llm.routed[-1]
    [refused] = casa.llm.tool_results()
    assert refused["ok"] is False and "does not say that it is about P1" in refused["error"]
    assert await line(ana, asked["id"]) == asked and await ledger(casa) == []


async def test_a_message_that_names_it_settles_it_days_later(casa, ana, bruno):
    asked = await pending(casa, bruno)
    casa.pass_time(days=2)
    turns = use(("record_transaction", CLEANING | {"pending": "P1"})), say("✅ Registrei a faxina da Ronalda, Ana.")
    await tell(casa, ana, "o pix da Ronalda foi a faxina", "named", *turns, route='{"kind": "answer", "thread": 1}')
    assert "• Pago a: Ronalda" in casa.llm.routed[-1]
    assert (await line(ana, asked["id"]))["entry"]["date"] == "2026-12-01"


async def test_when_it_is_told_again_the_model_has_to_say_whether_it_is_the_same(casa, ana, bruno):
    asked = await pending(casa, bruno)
    casa.pass_time(hours=3)
    # Ana tells the whole of it, in a message of her own.
    casa.llm.queue(use(("record_transaction", CLEANING)), use(("record_transaction", CLEANING | {"pending": 1})), say("-"))
    await tell(casa, ana, "paguei 150 de faxina pra Ronalda no pix", "again", route='{"kind": "money"}')
    refused, recorded = casa.llm.tool_results()
    assert "Is this the pending entry P1?" in refused["error"] and recorded["ok"]
    assert (await line(ana, asked["id"]))["entry"] and len(await ledger(casa)) == 1


async def test_deixa_pra_la_gives_it_up(casa, ana, bruno):
    asked = await pending(casa, bruno)
    casa.pass_time(minutes=1)
    await tell(casa, ana, "deixa pra lá", "leave", use(("discard_pending", {"pending": "P1"})), say("-"), route='{"kind": "answer", "thread": 1}')
    gone = await line(bruno, asked["id"])
    assert gone["pending"]["discarded_by"] == "Ana" and (gone["entry"], gone["question"], gone["text"]) == (None, None, "")
    assert (await items(ana))[-1]["text"] == "✅ Descartei o lançamento pendente."
    assert await ledger(casa) == []
    late = await tap(bruno, asked)
    assert (late.status_code, late.json()["error"]) == (409, "Ana já descartou este lançamento.")


async def discard(phone, item: dict):
    return await phone.post("/api/conversa/discard", json={"place": item["id"]})


async def test_anyone_gives_it_up_from_its_line_and_no_model_is_asked(casa, ana, bruno):
    asked = await pending(casa, bruno)
    answer = await discard(ana, asked)
    assert answer.status_code == 200 and answer.json()["pending"]["discarded_by"] == "Ana"
    assert (await discard(ana, asked)).status_code == 200  # the same tap again
    assert (await discard(bruno, asked)).json()["error"] == "Ana já descartou este lançamento."
    assert len(casa.llm.requests) == 1 and len(await items(ana)) == 2
    assert (await discard(ana, (await items(ana))[0])).status_code == 422  # not a pending one


async def test_it_cannot_be_given_up_while_an_answer_is_worked_on_nor_once_recorded(casa, ana, bruno):
    asked = await pending(casa, bruno)
    release = asyncio.Event()
    turns = [use(("record_transaction", CLEANING)), say("-")]

    async def slow(messages):
        await release.wait()
        return turns.pop(0)

    casa.llm.respond = slow
    await tap(ana, asked)
    refused = await discard(bruno, asked)
    assert (refused.status_code, refused.json()["error"]) == (409, "Ana já respondeu: Diarista.")
    release.set()
    await casa.engine.idle()
    assert (await discard(bruno, asked)).status_code == 409 and len(await ledger(casa)) == 1


async def test_a_hundred_old_ones_do_not_swell_what_the_model_is_sent(casa, ana, bruno):
    await tell(casa, ana, "@nheww oi", "before", say("Bom dia, Ana."))
    alone = len(casa.llm.last_context)
    known = PIX | {"date": "2026-11-01"}
    for number in range(100):
        thread = await casa.store.create_thread(1)
        await casa.store.add_message(thread_id=thread, direction="in", kind="text", user_id=1, text=f"pix de {number} pra Ronalda" + " x" * 400)
        await casa.store.add_question(thread, "Foi referente a quê?", ["Diarista", "Jardim"], user_id=1, draft=known | {"amount": number + 1})
        await casa.store.rest_thread(thread, casa.now)
    casa.pass_time(days=30)
    await tell(casa, ana, "@nheww oi", "after", say("Bom dia, Ana."))
    assert "(90 older ones are not shown)" in casa.llm.last_context
    assert len(casa.llm.last_context) - alone < 12_000
    # The first step is shown none for a message that names none, and a few for one that names all.
    await tell(casa, ana, "vou no mercado", "talk", route='{"kind": "talk"}')
    assert "Open questions" not in casa.llm.routed[-1]
    await tell(casa, ana, "a Ronalda vem hoje?", "named", route='{"kind": "talk"}')
    assert casa.llm.routed[-1].count("nheww is waiting for") == 8


async def test_a_repeat_that_nheww_asks_about_waits_too(casa, ana, bruno):
    coffee = {"kind": "expense", "amount": 8, "description": "Café", "counterparty": "Café Aurora", "category": "Lanches", "method": "pix"}
    await tell(casa, ana, "café 8 no Aurora, pix", "one", use(("record_transaction", coffee)), say("-"))
    ask = use(("ask_question", {"question": "É outro café?", "options": ["É outro", "É o mesmo"], "transaction_id": 1}))
    await tell(casa, ana, "café 8 no Aurora, pix", "two", use(("record_transaction", coffee)), ask)
    asked = (await items(ana))[-1]
    assert (asked["pending"]["counterparty"], asked["pending"]["amount"], asked["text"]) == ("Café Aurora", "8,00", "É outro café?")
    casa.pass_time(days=1)
    casa.llm.queue(use(("record_transaction", coffee | {"allow_duplicate": True})), say("-"))
    await tap(bruno, asked)
    await casa.engine.idle()
    assert (await line(ana, asked["id"]))["entry"]["date"] == "2026-12-01" and len(await ledger(casa)) == 2


class Killed(BaseException):
    """The program ends here."""


async def test_a_tap_counts_once_wherever_the_program_stops(tmp_path, settings, monkeypatch):
    """From the moment it is taken to the last word on it: the program dies at the nth statement,
    and is started again. The model does not remember what it did."""

    class Frail(FakeLLM):
        async def chat(self, messages, tools):
            if messages[-1]["role"] == "tool":
                return say("-")
            return use(("record_transaction", CLEANING))

    async def life(path, dies_at: int | None) -> tuple[bool, list, list]:
        async def begin() -> tuple[Database, Store, Engine]:
            db = Database(path, "America/Sao_Paulo")
            await db.connect()
            await db.initialize()
            store = Store(db)
            return db, store, Engine(settings, store, Frail(), StoredConversa(store), FakeFiles())

        db, store, engine = await begin()
        await let_in(store, ANA)
        await let_in(store, BRUNO)
        store.add_category("Diarista")
        thread = await store.create_thread(BRUNO.id)
        await store.add_message(thread_id=thread, direction="in", kind="text", user_id=BRUNO.id, text="pix de 150 pra Ronalda")
        await store.add_question(thread, "Foi o quê?", ["Diarista"], user_id=BRUNO.id, draft=PIX | {"date": "2026-12-01"})
        await store.rest_thread(thread, db.clock())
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

        with monkeypatch.context() as patch:
            patch.setattr(Database, "rows", frail(real[0]))
            patch.setattr(Database, "run", frail(real[1]))
            # As it is on a phone: a tap that was not taken stays there, and is sent again.
            with contextlib.suppress(Killed):
                await engine.handle(Inbound(ANA.id, button=(1, 0)))
        died = left[0] is not None and left[0] < 0
        await db.close()

        db, store, engine = await begin()
        await engine.start()
        await engine.handle(Inbound(ANA.id, button=(1, 0)))
        assert await store.queued_count() == 0
        entries = [(e["category"], e["date"], e["person"]) for e in await store.find_transactions()]
        shown = [(i["id"], i["kind"], i["text"], bool(i["entry"])) for i in await store.conversa() if i["direction"] == "out"]
        await db.close()
        return died, entries, shown

    _, *whole = await life(tmp_path / "whole.db", None)
    assert whole == [[("Diarista", "2026-12-01", "Bruno")], [(2, "question", "", True)]]
    at, died = 0, True
    while died:
        died, *came = await life(tmp_path / f"{at}.db", at)
        assert came == whole, f"stopped at statement {at}"
        at += 1
    assert at > 20


async def test_what_the_model_corrects_brings_back_and_asks_about_is_shown(casa, ana, bruno):
    """Each thing the engine writes in the conversa, read by the app."""
    known = LUNCH | {"counterparty": "Sabor Mineiro", "description": "Almoço"}
    await tell(casa, ana, "paguei 45 no Sabor Mineiro, pix", "one", use(("record_transaction", known)), say("-"))
    fix = use(("update_transaction", {"transaction_id": 1, "amount": 54}))
    await tell(casa, ana, "@nheww foi 54", "two", fix, say("✅ Corrigi o valor: R$ 54,00."))
    ask = use(("ask_question", {"question": "O almoço foi no Pix?", "options": ["Sim"], "transaction_id": 1}))
    await tell(casa, ana, "@nheww confere o almoço", "three", ask)
    await excluded(casa.store, 1)
    await tell(casa, ana, "@nheww restaura o almoço", "four", use(("restore_transaction", {"transaction_id": 1})), say("✅ Restaurei o almoço, Ana."), route='{"kind": "request"}')
    said = await items(ana)
    assert [item["entry"]["done"] for item in said if item["entry"]] == ["registrado", "atualizado", "restaurado"]
    [asked] = [item for item in said if item["question"]]
    assert (asked["text"], asked["entry"]) == ("O almoço foi no Pix?", None)


async def test_excluded_and_erased_it_leaves_nothing_of_when_it_was_pending(casa, ana, bruno):
    known = {"kind": "expense", "amount": 87.13, "counterparty": "Zebra Azul", "method": "pix"}
    ask = use(("ask_question", {"question": "O que veio da Zebra Azul?", "options": ["Tinta especial"], "entry": known}))
    await tell(casa, bruno, "@nheww paguei aquilo no pix", "that", ask)
    asked = (await items(ana))[-1]
    casa.llm.queue(use(("record_transaction", known | {"description": "Tinta especial", "category": "Casa"})), say("-"))
    await tap(ana, asked)
    await casa.engine.idle()
    entry = (await line(ana, asked["id"]))["entry"]
    assert (await ana.post("/api/entries/1/exclude", json={"revision": entry["revision"]})).status_code == 200
    assert (await line(bruno, asked["id"]))["entry"]["excluded"]

    casa.pass_time(days=40)
    exclusion.erase_final(casa.store, casa.db.clock())
    gone = await line(bruno, asked["id"])
    assert gone["text"] == exclusion.ERASED
    assert (gone["entry"], gone["pending"], gone["question"]) == (None, None, None)
    # What a person wrote stays, and so does the answer they gave.
    left = rows_with(casa.db, "Zebra", "Tinta", "87.13", "8713")
    assert [row for row in left if "'button'" not in row] == []
    assert (await tap(ana, asked)).status_code == 422


async def test_it_counts_in_no_figure_until_it_is_completed_and_then_on_the_day_it_was_told(casa, ana, bruno):
    async def spent(month: str) -> tuple[str, str]:
        """In the month, as the Painel and as nheww have it."""
        casa.llm.queue(use(("get_figures", {"period": month})), say("Aqui está."))
        await write(ana, "@nheww quanto gastamos?", f"asks-{casa.now:%d}")
        await casa.engine.idle()
        return (await ana.get("/api/painel", params={"period": month})).json()["spending"], casa.llm.tool_results()[-1]["spending"]

    async def top_bar() -> str:
        return (await ana.get("/api/painel")).json()["this_month"]["spending"]

    casa.pass_time(days=1)
    waiting = await pending(casa, bruno)
    behind = "/api/painel/entries?period=2026-12&of=spending"
    assert await spent("2026-12") == ("0,00", "0.00") and await top_bar() == "0,00"
    assert (await ana.get(behind)).json()["entries"] == []

    casa.pass_time(days=5)
    before = casa.db.ledger
    casa.llm.queue(use(("record_transaction", CLEANING | {"pending": 1})), say("Registrei."))
    assert (await tap(ana, waiting)).status_code == 200
    await casa.engine.idle()
    assert casa.db.ledger > before  # which the live feed tells every device
    assert await spent("2026-12") == ("150,00", "150.00") and await top_bar() == "150,00"
    [entry] = (await ana.get(behind)).json()["entries"]
    assert (entry["date"], entry["person"], entry["amount"]) == ("2026-12-02", "Bruno", "150,00")


async def test_one_completed_in_the_next_month_counts_in_the_one_it_was_told(casa, ana, bruno):
    casa.pass_time(days=30)  # December 31st
    waiting = await pending(casa, bruno)
    casa.pass_time(days=2)
    casa.llm.queue(use(("record_transaction", CLEANING | {"pending": 1})), say("Registrei."))
    await tap(ana, waiting)
    await casa.engine.idle()
    seen = (await ana.get("/api/painel?period=2026-12")).json()
    assert (seen["spending"], seen["this_month"]["month"], seen["this_month"]["spending"]) == ("150,00", "2027-01", "0,00")
