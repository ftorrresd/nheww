"""Deleting a message for everyone (#37): what goes, what stays, and what nheww does about one it was
about to read. Over HTTP, and then by looking through the whole database and the disk."""

from __future__ import annotations

import asyncio

import httpx
import pytest

from nheww import exclusion
from nheww.llm import OutOfCredits
from nheww.push import Unreachable
from tests.helpers import FakeLLM, excluded, rows_with, say, use
from tests.pdfs import pdf
from tests.phones import PASSWORD, Casa, write
from tests.pictures import receipt
from tests.sounds import wav
from tests.test_entries import midnight, opened
from tests.test_files import on_disk, send
from tests.test_reactions import react

QUIET = '{"kind": "talk"}'
LUNCH = {"kind": "expense", "amount": 45, "description": "Almoço", "counterparty": "Sabor Mineiro", "category": "Restaurantes", "method": "pix"}
ASKS = use(("ask_question", {"question": "Qual foi o valor?", "options": ["45", "54"], "entry": {"kind": "expense", "counterparty": "Sabor Mineiro"}}))


@pytest.fixture
async def casa(tmp_path):
    casa = Casa(tmp_path / "nheww.db")
    casa.llm = FakeLLM()
    await casa.start()
    for name in ("Ana", "Bruno"):
        await casa.identity.set_login(name, PASSWORD)
    yield casa
    await casa.stop()


@pytest.fixture
async def ana(casa):
    return await casa.logged_in("Ana")


@pytest.fixture
async def bruno(casa):
    return await casa.logged_in("Bruno")


async def said(casa, phone, text: str, key: str, *turns) -> int:
    """A message, worked on to the end: nheww answers with `turns`, or stays out of it. -> its place."""
    casa.llm.queue(*turns) if turns else casa.llm.route(QUIET)
    place = (await write(phone, text, key)).json()["id"]
    await casa.engine.idle()
    return place


async def delete(phone, place: int) -> httpx.Response:
    return await phone.post("/api/conversa/delete", json={"place": place})


async def items(phone) -> dict[int, dict]:
    opening = (await phone.get("/api/conversa")).json()
    return {item["id"]: item for item in [*opening["quoted"], *opening["items"]]}


async def came(phone, place: int) -> dict:
    answer = await phone.get(f"/api/conversa/came?place={place}")
    assert answer.status_code == 200, answer.text
    return answer.json()


# --- who can, and what everyone sees ---------------------------------------------------------------


async def test_whoever_wrote_a_message_deletes_it_for_everyone(casa, ana, bruno):
    first = await said(casa, ana, "a festa surpresa é sábado", "a")
    reply = (await bruno.post("/api/conversa", json={"key": "message-b", "text": "xi", "reply_to": first})).json()["id"]
    await casa.engine.idle()
    await react(bruno, first, "😮")
    at = await casa.store.conversa_end()
    answer = await delete(ana, first)
    assert answer.status_code == 200
    gone = (await items(bruno))[first]
    assert answer.json() == gone
    assert gone["deleted"] and gone["author"]["name"] == "Ana" and gone["key"] == "message-a"
    assert (gone["text"], gone["files"], gone["quote"], gone["reactions"]) == ("", [], None, [])
    # Its place stays, and the quote of it, whose device hears of it too.
    assert (await items(bruno))[reply]["quote"] == first
    assert {item["id"] for item in await casa.store.conversa(at)} == {first, reply}
    assert rows_with(casa.db, "surpresa", "😮") == []


async def test_nobody_else_can_and_neither_can_what_nheww_wrote_be_deleted(casa, ana, bruno):
    place = await said(casa, ana, "oi", "a")
    refused = await delete(bruno, place)
    assert (refused.status_code, refused.json()["error"]) == (403, "Só quem escreveu a mensagem pode apagar.")
    assert (await items(ana))[place]["text"] == "oi"
    asked = await said(casa, ana, "@nheww oi", "b", say("Oi, Ana."))
    [answer] = [place for place, item in (await items(ana)).items() if place > asked]
    assert (await delete(ana, answer)).status_code == 403
    assert (await delete(ana, 99)).status_code == 404
    assert (await bruno.get(f"/api/conversa/came?place={place}")).status_code == 403


async def test_deleting_twice_is_the_same_as_once_and_nothing_can_be_done_to_it_after(casa, ana, bruno):
    place = await said(casa, ana, "oi", "a")
    first = (await delete(ana, place)).json()
    assert (await delete(ana, place)).json() == first
    assert (await react(bruno, place, "👍")).status_code == 409
    # The device that sends it again, because it never got the answer, adds nothing.
    again = await write(ana, "oi", "a")
    assert again.status_code == 200 and again.json()["deleted"]
    assert rows_with(casa.db, "'oi'") == []


async def test_a_deleted_message_still_counts_for_how_far_people_read(casa, ana, bruno):
    await said(casa, ana, "um", "a")
    last = await said(casa, ana, "dois", "b")
    await delete(ana, last)
    await bruno.post("/api/conversa/reached", json={"delivered": last, "read": last})
    assert (await ana.get("/api/conversa")).json()["reached"] == [{"delivered": last, "read": last, "person": 2}]


# --- nothing is left of it ------------------------------------------------------------------------


async def test_nothing_of_a_message_is_left_in_the_database_or_on_the_disk(casa, ana):
    casa.llm.reading = "Exame Zebra: colesterol"
    casa.llm.queue(use(("find_transactions", {"text": "zebra"})), say("Não achei nada disso."))
    place = (await send(ana, receipt(), text="@nheww resultado da zebra azul")).json()["id"]
    await casa.engine.idle()
    casa.llm.queue(say("Li."))
    document = (await send(ana, pdf([["LAUDO ZEBRA"]]), key="2", text="@nheww", name="zebra.pdf")).json()["id"]
    await casa.engine.idle()
    words = ("zebra", "Zebra", "ZEBRA")
    assert len(on_disk(casa)) >= 2 and len(rows_with(casa.db, *words)) >= 5
    [photo] = (await items(ana))[place]["files"]
    for one in (place, document):
        await delete(ana, one)
        assert (await items(ana))[one]["files"] == []
    assert rows_with(casa.db, *words) == []
    assert (await ana.get(f"/api/files/{photo['id']}")).status_code == 404
    # The scheduler was woken, and does not wait a day for these.
    await casa.tick()
    assert on_disk(casa) == [] and casa.db.value("SELECT count(*) FROM files") == 0


async def test_a_file_that_another_message_has_stays(casa, ana, bruno):
    casa.llm.queue(use(("stay_quiet", {})), use(("stay_quiet", {})))
    picture = receipt()
    first = (await send(ana, picture)).json()["id"]
    await casa.engine.idle()
    second = (await send(bruno, picture)).json()
    await casa.engine.idle()
    await delete(ana, first)
    await casa.tick()
    assert (await ana.get(f"/api/files/{second['files'][0]['id']}")).status_code == 200


async def test_nheww_never_reads_it_again(casa, ana, bruno):
    place = await said(casa, ana, "vendi a bicicleta", "a", use(("stay_quiet", {})))
    await delete(ana, place)
    casa.llm.routed.clear()
    casa.llm.queue(say("Não sei."))
    await bruno.post("/api/conversa", json={"key": "message-b", "text": "@nheww quanto foi isso?", "reply_to": place})
    await casa.engine.idle()
    assert "bicicleta" not in str(casa.llm.routed) + casa.llm.last_context
    assert "quanto foi isso" in casa.llm.last_context


async def test_the_answer_somebody_wrote_to_a_question_goes_with_the_message(casa, ana):
    await said(casa, ana, "paguei o Sabor Mineiro", "a", ASKS)
    answer = await said(casa, ana, "foram quarenta e cinco", "b", use(("record_transaction", LUNCH | {"pending": "P1"})), say("-"))
    assert rows_with(casa.db, "quarenta")
    assert await came(ana, answer) == {"entries": 1, "pending": 0, "savings": 0}
    await delete(ana, answer)
    assert rows_with(casa.db, "quarenta") == []
    assert [item["entry"]["amount"] for item in (await items(ana)).values() if item["entry"]] == ["45,00"]


# --- what came of it ------------------------------------------------------------------------------


async def test_its_lancamento_stays_with_its_receipt(casa, ana):
    casa.llm.reading = "Recibo Sabor Mineiro: R$ 45,00"
    casa.llm.queue(use(("record_transaction", LUNCH | {"receipt": 1})), say("-"))
    place = (await send(ana, receipt(), text="zebra")).json()["id"]
    await casa.engine.idle()
    assert await came(ana, place) == {"entries": 1, "pending": 0, "savings": 0}
    await delete(ana, place)
    await casa.tick()
    [line] = [item["entry"] for item in (await items(ana)).values() if item["entry"]]
    assert line["amount"] == "45,00" and not line["excluded"] and line["receipt"]["kept"]
    assert (await ana.get(f"/api/files/{line['receipt']['id']}")).status_code == 200
    assert (await items(ana))[place]["files"] == []
    assert rows_with(casa.db, "zebra", "Recibo Sabor") == []
    # The same receipt sent again is still known.
    casa.llm.queue(say("Já estava registrado."))
    again = (await send(ana, receipt(), key="2", text="@nheww registra")).json()["id"]
    await casa.engine.idle()
    assert "Entries already made from it: #1" in casa.llm.last_context
    await delete(ana, again)
    # The receipt goes when the lançamento does.
    await excluded(casa.store, 1)
    exclusion.erase_final(casa.store, midnight("2027-02-01"))
    casa.pass_time(days=62)
    await casa.tick()
    assert on_disk(casa) == [] and casa.db.value("SELECT count(*) FROM attachments") == 0


async def test_its_pending_entry_goes_on_waiting(casa, ana, bruno):
    place = await said(casa, ana, "paguei o Sabor Mineiro na girafa", "a", ASKS)
    assert await came(ana, place) == {"entries": 0, "pending": 1, "savings": 0}
    await delete(ana, place)
    [line] = [item for item in (await items(ana)).values() if item["pending"]]
    assert line["question"]["waits"]
    casa.llm.queue(use(("record_transaction", LUNCH | {"pending": "P1"})), say("-"))
    await bruno.post("/api/conversa/answer", json={"question": line["question"]["id"], "option": 0})
    await casa.engine.idle()
    assert "girafa" not in casa.llm.last_context and "a message that was deleted" in casa.llm.last_context
    assert (await items(ana))[line["id"]]["entry"]["amount"] == "45,00"


async def test_a_question_about_nothing_any_more_is_closed(casa, ana):
    place = await said(casa, ana, "@nheww quanto gastei?", "a", use(("ask_question", {"question": "Em qual mês?", "options": ["Este"]})))
    [question] = [item["question"] for item in (await items(ana)).values() if item["question"]]
    assert question["waits"]
    await delete(ana, place)
    [question] = [item["question"] for item in (await items(ana)).values() if item["question"]]
    assert not question["waits"]
    refused = await ana.post("/api/conversa/answer", json={"question": question["id"], "option": 0})
    assert (refused.status_code, refused.json()["error"]) == (409, "Esta pergunta não espera mais resposta.")


# --- one nheww has not finished with ---------------------------------------------------------------


async def test_one_deleted_before_nheww_got_to_it_is_not_worked_on(casa, ana):
    casa.llm.queue(OutOfCredits("no credits"))
    held = (await write(ana, "@nheww paguei a girafa", "a")).json()["id"]
    await casa.engine.idle()
    later = (await write(ana, "@nheww paguei a zebra", "b")).json()["id"]
    await casa.engine.idle()
    asked = len(casa.llm.requests)
    for place in (held, later):
        assert (await delete(ana, place)).status_code == 200
    await casa.engine.idle()
    await casa.engine.drain()
    assert len(casa.llm.requests) == asked and await casa.store.queued_count() == 0
    assert rows_with(casa.db, "girafa", "zebra") == []
    assert casa.db.value("SELECT count(*) FROM threads WHERE status = 'open'") == 0


async def test_one_deleted_while_nheww_works_on_it_is_dropped(casa, ana, bruno):
    begun, answers = asyncio.Event(), asyncio.Event()

    async def slow(messages):
        begun.set()
        await answers.wait()
        return use(("record_transaction", LUNCH))

    casa.llm.respond = slow
    place = (await write(ana, "@nheww paguei a girafa", "a")).json()["id"]
    await asyncio.wait_for(begun.wait(), 5)
    await delete(ana, place)
    await casa.engine.idle()
    answers.set()
    assert list(await items(bruno)) == [place]
    assert casa.db.value("SELECT count(*) FROM transactions") == 0 and rows_with(casa.db, "girafa") == []
    # The next one of the same person is worked on as ever.
    casa.llm.respond = None
    await said(casa, ana, "@nheww oi", "b", say("Oi, Ana."))
    assert [item["text"] for item in (await items(ana)).values()] == ["", "@nheww oi", "Oi, Ana."]


async def test_what_was_recorded_before_it_was_deleted_is_shown(casa, ana):
    """The lançamento is in the ledger by then: nobody would know of it."""
    begun = asyncio.Event()

    async def slow(messages):
        if len(messages) == 2:
            return use(("record_transaction", LUNCH))
        begun.set()
        await asyncio.Event().wait()

    casa.llm.respond = slow
    place = (await write(ana, "paguei a girafa", "a")).json()["id"]
    await asyncio.wait_for(begun.wait(), 5)
    await delete(ana, place)
    await casa.engine.idle()
    [_, line] = (await items(ana)).values()
    assert line["entry"]["counterparty"] == "Sabor Mineiro" and rows_with(casa.db, "girafa") == []


async def test_a_question_waits_again_when_the_answer_is_deleted_before_it_was_read(casa, ana):
    await said(casa, ana, "paguei o Sabor Mineiro", "a", ASKS)
    begun = asyncio.Event()

    async def slow(messages):
        begun.set()
        await asyncio.Event().wait()

    casa.llm.respond = slow
    answer = (await write(ana, "@nheww foram quarenta e cinco", "b")).json()["id"]
    await asyncio.wait_for(begun.wait(), 5)
    await delete(ana, answer)
    await casa.engine.idle()
    [line] = [item for item in (await items(ana)).values() if item["pending"]]
    assert line["question"]["waits"] and line["question"]["answer"] is None


# --- notifications --------------------------------------------------------------------------------


async def test_nobody_is_told_of_one_that_was_deleted_first(casa, ana):
    _, his = await casa.notified_phone("Bruno")
    casa.llm.route(QUIET)
    place = (await write(ana, "a festa", "a")).json()["id"]
    await casa.engine.idle()
    await delete(ana, place)
    await casa.notify()
    assert his.told == []


async def test_a_notification_on_the_way_is_not_sent_any_more(casa, ana):
    _, his = await casa.notified_phone("Bruno")
    place = await said(casa, ana, "a festa", "a")
    paused, go = asyncio.Event(), asyncio.Event()

    async def wait(seconds):
        paused.set()
        await go.wait()

    casa.notifications._wait = wait
    casa.push.answers = [Unreachable("no route")]
    await casa.notifications.look()
    await asyncio.wait_for(paused.wait(), 5)
    await delete(ana, place)
    go.set()
    await casa.notify()
    assert "a festa" not in str(his.told)


async def test_the_notification_on_a_screen_gives_way_to_one_without_the_words(casa, ana):
    bruno, his = await casa.notified_phone("Bruno")
    place = await said(casa, ana, "a festa", "a")
    await casa.notify()
    await delete(ana, place)
    await casa.notify()
    assert his.told == [("Ana", "a festa"), ("Ana", "Mensagem apagada")]
    assert his.got[0]["tag"] == his.got[1]["tag"] is not None
    assert [one["quiet"] for one in his.got] == [False, True]
    # Whoever had the conversa on the screen since has no notification left to replace.
    second = await said(casa, ana, "o bolo", "b")
    await casa.notify()
    casa.pass_time(seconds=5)
    await bruno.put("/api/on-screen", json={"page": "a-page-1", "showing": True})
    await bruno.put("/api/on-screen", json={"page": "a-page-1", "showing": False})
    await delete(ana, second)
    await casa.notify()
    assert his.told[2:] == [("Ana", "o bolo")]


# --- purchases in parcelas ------------------------------------------------------------------------

FRIDGE = {"kind": "expense", "amount": 3000, "installments": 10, "description": "Geladeira", "category": "Casa", "method": "credit_card", "counterparty": "Loja Azul"}


async def test_a_purchase_in_parcelas_is_one_lancamento_that_stays(casa, ana):
    place = await said(casa, ana, "@nheww geladeira girafa 3.000 em 10x", "a", use(("record_transaction", FRIDGE)), say("-"))
    [line] = [item for item in (await items(ana)).values() if item["entry"]]
    assert line["entry"]["whole"] and line["entry"]["parcelas"] == 10
    assert await came(ana, place) == {"entries": 1, "pending": 0, "savings": 0}
    await delete(ana, place)
    assert rows_with(casa.db, "girafa") == []
    assert (await items(ana))[line["id"]]["entry"] == line["entry"]


async def test_a_purchase_is_one_when_it_was_divided_after_and_when_only_some_parcelas_are_left(casa, ana):
    place = await said(casa, ana, "@nheww geladeira 3.000", "a", use(("record_transaction", FRIDGE | {"installments": None})), say("-"))
    for change in ({"installments": 3}, {"installments": 2}):
        detail = await opened(ana, 1, whole=True)
        answer = await ana.patch("/api/entries/1", json={"revision": detail["entry"]["revision"], "whole": True, **change})
        assert answer.status_code == 200, answer.text
        assert await came(ana, place) == {"entries": 1, "pending": 0, "savings": 0}
    for number, left in ((1, 1), (2, 0)):
        revision = (await opened(ana, number))["entry"]["revision"]
        assert (await ana.post(f"/api/entries/{number}/exclude", json={"revision": revision, "whole": False})).status_code == 200
        assert await came(ana, place) == {"entries": left, "pending": 0, "savings": 0}


async def test_the_receipt_of_a_purchase_goes_with_its_last_parcela(casa, ana):
    casa.llm.queue(use(("record_transaction", FRIDGE | {"receipt": 1})), say("-"))
    place = (await send(ana, receipt(), text="@nheww geladeira")).json()["id"]
    await casa.engine.idle()
    assert await came(ana, place) == {"entries": 1, "pending": 0, "savings": 0}
    await delete(ana, place)
    await casa.files.tidy()
    kept = on_disk(casa)
    assert kept
    revision = (await opened(ana, 1, whole=True))["entry"]["revision"]
    assert (await ana.post("/api/entries/1/exclude", json={"revision": revision, "whole": True})).status_code == 200
    await casa.files.tidy()
    assert on_disk(casa) == kept  # it can still be brought back
    casa.pass_time(days=32)
    exclusion.erase_final(casa.store, casa.now)
    await casa.files.tidy()
    assert on_disk(casa) == [] and casa.db.value("SELECT count(*) FROM attachments") == 0


@pytest.mark.parametrize(("fields", "whole"), [({}, True), ({"amount": 300, "installment": 3}, False)])
async def test_a_purchase_recorded_before_its_message_was_deleted_is_shown_as_it_was_told(casa, ana, fields, whole):
    """All of it, or the one parcela the message was about, of a purchase that has another."""
    if not whole:
        other = {"amount": 300, "installment": 2, "date": "2026-11-01"}
        await said(casa, ana, "@nheww a parcela 2", "a", use(("record_transaction", FRIDGE | other)), say("-"))
    at_it, before = asyncio.Event(), set(await items(ana))

    async def slow(messages):
        if messages[-1]["role"] != "tool":
            return use(("record_transaction", FRIDGE | fields))
        at_it.set()
        await asyncio.Event().wait()

    casa.llm.respond = slow
    place = (await write(ana, "@nheww girafa", "b")).json()["id"]
    await asyncio.wait_for(at_it.wait(), 5)
    await delete(ana, place)
    await asyncio.wait_for(casa.engine.idle(), 5)
    [line] = [item["entry"] for item in (await items(ana)).values() if item["entry"] and item["id"] not in before]
    assert line["whole"] is whole
    assert line["amount"] == ("3.000,00" if whole else "300,00")


# --- audio ----------------------------------------------------------------------------------------


async def test_the_words_of_an_audio_go_with_it(casa, ana):
    casa.llm.transcript = "a festa surpresa é sábado"
    casa.llm.route(QUIET)
    place = (await send(ana, wav(3))).json()["id"]
    await casa.engine.idle()
    assert (await items(ana))[place]["text"] == "a festa surpresa é sábado"
    assert (await delete(ana, place)).status_code == 200
    shown = (await items(ana))[place]
    assert (shown["deleted"], shown["text"], shown["audio"], shown["files"]) == (True, "", None, [])
    assert rows_with(casa.db, "surpresa") == []


async def test_an_audio_deleted_while_it_waits_for_another_try_is_never_listened_to(casa, ana):
    casa.llm.perception_error = RuntimeError("down")
    place = (await send(ana, wav(3))).json()["id"]
    await casa.engine.idle()
    assert len(on_disk(casa)) == 1
    await delete(ana, place)
    casa.llm.perception_error = None
    casa.pass_time(minutes=20)
    await casa.engine.drain()
    await casa.engine.idle()
    assert casa.llm.audio == [] and casa.llm.requests == []
    assert await casa.store.next_try() is None
    await casa.files.tidy()
    assert on_disk(casa) == []


async def test_an_audio_deleted_while_nheww_listens_to_it(casa, ana):
    listening = asyncio.Event()

    async def transcribe(audio: bytes) -> str:
        listening.set()
        await asyncio.Event().wait()
        raise AssertionError

    casa.llm.transcribe = transcribe
    place = (await send(ana, wav(3))).json()["id"]
    await asyncio.wait_for(listening.wait(), 5)
    await delete(ana, place)
    await asyncio.wait_for(casa.engine.idle(), 5)
    assert list(await items(ana)) == [place]
    assert casa.llm.requests == []
    await casa.files.tidy()
    assert on_disk(casa) == []
