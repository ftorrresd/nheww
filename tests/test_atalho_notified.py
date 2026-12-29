"""Whoever sends a file through an atalho is notified of what came of it (#71). Over HTTP, as test_notifications.py."""

from __future__ import annotations

import asyncio

import pytest

from nheww.engine import MSG_ERROR
from nheww.llm import OutOfCredits
from tests.helpers import say, use
from tests.over_http import casa  # noqa: F401 - fixtures
from tests.pdfs import pdf
from tests.test_atalho import PIX, iphone, new_code, share
from tests.test_files import send
from tests.test_notifications import LUNCH, at, on_screen

# ruff: noqa: F811 - pytest's fixtures are imported, and then asked for by name

QUESTION = "Esse Pix para a Ronalda foi de quê?"
ASKED = ("ask_question", {"question": QUESTION, "options": ["Almoço", "Faxina"], "entry": {"kind": "expense", "amount": 45, "counterparty": "Ronalda", "method": "pix"}})
RECORDED = "Registrou Sabor Mineiro, R$ 45,00"


@pytest.fixture
async def people(casa):
    """Ana's phone, what it is notified of, her atalho, and Bruno's phone and what it is notified of."""
    ana, hers = await casa.notified_phone("Ana")
    bruno, his = await casa.notified_phone("Bruno")
    return ana, hers, iphone(casa, await new_code(ana)), bruno, his


async def shares(casa, atalho, *turns, data: bytes = PIX, text: str = "") -> None:
    casa.llm.queue(*turns)
    assert (await share(atalho, data, text)).text == "Recebido"
    await casa.notify()


async def message(phone) -> dict:
    return [item for item in (await phone.get("/api/conversa")).json()["items"] if item["files"]][-1]


async def answers(casa, phone, *turns, option: int = 0) -> None:
    items = (await phone.get("/api/conversa")).json()["items"]
    question = [item["question"]["id"] for item in items if item["question"]][-1]
    casa.llm.queue(*turns)
    assert (await phone.post("/api/conversa/answer", json={"question": question, "option": option})).status_code == 200


# --- the three things that are told ---------------------------------------------------------------


async def test_the_lancamento_is_told_to_whoever_sent_it_in_the_words_the_others_get(casa, people):
    ana, hers, atalho, _, his = people
    await shares(casa, atalho, use(("record_transaction", LUNCH)), say("-"))
    assert hers.told == [("nheww", RECORDED)] and his.told == [("Ana", RECORDED)]
    assert hers.got[0]["place"] == (await message(ana))["id"]


async def test_a_question_is_told(casa, people):
    ana, hers, atalho, _, his = people
    await shares(casa, atalho, use(ASKED))
    assert hers.told == [("nheww", QUESTION)] and his.told == [("Ana", "Enviou um PDF")]
    assert hers.got[0]["place"] == (await message(ana))["id"]


async def test_what_nheww_said_of_a_file_with_nothing_to_record_is_told_as_plain_words(casa, people):
    _, hers, atalho, _, _ = people
    await shares(casa, atalho, say("Este PDF não tem <b>nenhum pagamento</b>:\n\né um cardápio & só."))
    assert hers.told == [("nheww", "Este PDF não tem nenhum pagamento: é um cardápio & só.")]


async def test_a_file_that_could_not_be_read_is_told_with_why(casa, people):
    _, hers, atalho, _, _ = people
    await shares(casa, atalho, RuntimeError("503"))
    [(title, body)] = hers.told
    assert title == "nheww" and MSG_ERROR.startswith(body.rstrip("…"))


async def test_several_lancamentos_and_a_question_are_one_notification(casa, people):
    _, hers, atalho, _, _ = people
    more = LUNCH | {"counterparty": "Posto Sul", "amount": 80}
    await shares(casa, atalho, use(("record_transaction", LUNCH), ("record_transaction", more)), say("-"))
    assert hers.told == [("nheww", "Registrou 2 lançamentos: Sabor Mineiro, R$ 45,00; Posto Sul, R$ 80,00")]
    hers.got.clear()
    another = pdf([["PIX", "Padaria", "R$ 12,00"], ["PIX", "Ronalda", "R$ 45,00"]])
    bakery = LUNCH | {"counterparty": "Padaria", "amount": 12}
    await shares(casa, atalho, use(("record_transaction", bakery), ASKED), say("-"), data=another)
    assert hers.told == [("nheww", f"Registrou Padaria, R$ 12,00. {QUESTION}")]


@pytest.mark.parametrize(("turn", "told"), [(use(ASKED), QUESTION), (say("Nada aqui."), "Nada aqui.")])
async def test_it_does_not_depend_on_a_clock_that_stands_still(casa, people, turn, told):
    """nheww writes what a message came to a moment after it is done with it."""
    _, hers, atalho, _, _ = people

    def ticking():
        casa.pass_time(milliseconds=1)
        return casa.now

    casa.clock = ticking
    await shares(casa, atalho, turn)
    assert hers.told == [("nheww", told)]


async def test_each_file_has_its_own(casa, people):
    _, hers, atalho, _, _ = people
    await shares(casa, atalho, say("Nada aqui."))
    await shares(casa, atalho, say("Nem aqui."), data=pdf([["OUTRO"]]))
    assert [body for _, body in hers.told] == ["Nada aqui.", "Nem aqui."]
    assert hers.got[0]["tag"] != hers.got[1]["tag"]


# --- what is not told -----------------------------------------------------------------------------


async def test_what_is_sent_from_the_app_tells_its_author_nothing(casa, people):
    ana, hers, _, _, his = people
    for number, turns in enumerate([(use(("record_transaction", LUNCH)), say("-")), (use(ASKED),), (say("Nada aqui."),)]):
        casa.llm.queue(*turns)
        await send(ana, pdf([[f"PIX {number}"]]), key=str(number))
        await casa.notify()
    assert hers.told == [] and len(his.told) == 3


async def test_when_nheww_has_nothing_to_say_nothing_is_told(casa, people):
    _, hers, atalho, _, _ = people
    await shares(casa, atalho, use(("stay_quiet", {})), text="olha que lindo")
    assert casa.db.value("SELECT route FROM inbox") == "quiet"
    assert hers.told == []


async def test_a_file_refused_at_the_door_is_not_told(casa, people):
    _, hers, atalho, _, his = people
    assert (await share(atalho, b"")).status_code >= 400
    await casa.notify()
    assert hers.told == his.told == []


async def test_a_device_with_the_conversa_on_its_screen_is_not_told_and_the_persons_others_are(casa, people):
    ana, hers, atalho, _, _ = people
    _, computer = await casa.notified_phone("Ana", 2)
    await on_screen(ana)
    await shares(casa, atalho, say("Nada aqui."))
    assert hers.told == [] and computer.told == [("nheww", "Nada aqui.")]


# --- later, and once ------------------------------------------------------------------------------


async def test_it_is_told_when_there_is_something_to_tell_however_late_and_once(casa, people):
    _, hers, atalho, _, his = people
    casa.llm.queue(OutOfCredits("out"))
    await share(atalho)
    casa.pass_time(seconds=31)
    await casa.notify()
    assert ("Ana", "Enviou um PDF") in his.told
    assert not [one for one in hers.got if one["tag"] and one["tag"].startswith("mensagem")]
    hers.got.clear()
    casa.pass_time(days=2)
    casa.llm.queue(use(("record_transaction", LUNCH)), say("-"))
    await casa.restart()
    await casa.engine.drain()
    await casa.notify()
    assert hers.told[-1] == ("nheww", RECORDED)  # it happened on the day it was sent
    await casa.restart()
    await casa.notify()
    assert [body for _, body in hers.told].count(RECORDED) == 1


async def test_a_stop_before_it_was_told_tells_it_after_the_start_and_only_then(casa, people):
    _, hers, atalho, _, _ = people
    casa.llm.queue(say("Nada aqui."))
    await share(atalho)
    await casa.engine.idle()
    for _ in range(2):
        await casa.restart()
        await casa.notify()
    assert hers.told == [("nheww", "Nada aqui.")]


async def test_what_was_there_before_the_update_is_not_told(casa, people):
    """All of it came from the app, as far as the database knows."""
    ana, hers, _, _, _ = people
    casa.llm.queue(say("Nada aqui."))
    await send(ana, PIX)
    await casa.engine.idle()
    await casa.restart()
    await casa.notify()
    assert hers.told == []


async def test_nothing_is_told_while_nheww_is_still_at_it(casa, people):
    _, hers, atalho, _, his = people
    go = asyncio.Event()

    async def slow(messages):
        await go.wait()
        return say("Nada aqui.")

    casa.llm.respond = slow
    await share(atalho)
    casa.pass_time(seconds=31)
    await casa.notifications.look()
    await casa.notifications.idle()
    assert hers.told == [] and his.told == [("Ana", "Enviou um PDF")]
    go.set()
    await casa.notify()
    assert hers.told == [("nheww", "Nada aqui.")] and len(his.told) == 1


# --- the other person, and what comes later -------------------------------------------------------


async def test_the_answer_of_somebody_else_takes_the_place_of_the_question(casa, people):
    _, hers, atalho, bruno, _ = people
    await shares(casa, atalho, use(ASKED))
    await answers(casa, bruno, use(("record_transaction", LUNCH | {"counterparty": "Ronalda"})), say("-"))
    await casa.notify()
    assert hers.told == [("nheww", QUESTION), ("Bruno", "Registrou Ronalda, R$ 45,00")]
    assert hers.got[0]["tag"] == hers.got[1]["tag"] is not None


async def test_her_own_answer_in_the_app_tells_her_nothing(casa, people):
    ana, hers, atalho, _, his = people
    await shares(casa, atalho, use(ASKED))
    await answers(casa, ana, use(("record_transaction", LUNCH | {"counterparty": "Ronalda"})), say("-"))
    await casa.notify()
    assert len(hers.told) == 1 and his.told[-1] == ("Ana", "Registrou Ronalda, R$ 45,00")


async def test_a_question_that_was_answered_before_it_was_told_is_not_told(casa, people):
    _, hers, atalho, bruno, _ = people
    casa.llm.queue(use(ASKED))
    await share(atalho)
    await casa.engine.idle()
    casa.pass_time(seconds=1)
    await answers(casa, bruno, use(("record_transaction", LUNCH | {"counterparty": "Ronalda"})), say("-"))
    await casa.notify()
    assert hers.told == [("Bruno", "Registrou Ronalda, R$ 45,00")]


async def test_a_correction_by_somebody_else_takes_the_place_of_the_lancamento(casa, people):
    _, hers, atalho, bruno, _ = people
    _, carla = await casa.notified_phone("Bruno", 2)
    await shares(casa, atalho, use(("record_transaction", LUNCH)), say("-"))
    revision = (await bruno.get("/api/entries/1")).json()["entry"]["revision"]
    assert (await bruno.patch("/api/entries/1", json={"revision": revision, "amount": "54"})).status_code == 200
    await casa.notify()
    assert hers.told == [("nheww", RECORDED), ("Bruno", "Atualizou Sabor Mineiro, R$ 54,00")]
    assert hers.got[0]["tag"] == hers.got[1]["tag"] is not None
    assert len(carla.told) == 1


async def test_the_question_is_still_in_the_reminder_of_the_next_morning(casa, people):
    _, hers, atalho, _, his = people
    await shares(casa, atalho, use(ASKED))
    casa.now = at("2026-12-02 10:00")
    await casa.tick()
    reminder = ("nheww", f"Ainda não registrei Ronalda, R$ 45,00. {QUESTION}")
    assert hers.told == [("nheww", QUESTION), reminder] and his.told[-1] == reminder
    assert hers.got[0]["tag"] == hers.got[1]["tag"]
    assert his.got[-1]["tag"] == "pergunta"


async def test_two_questions_about_one_file_are_reminded_of_in_the_place_of_that_file(casa, people):
    _, hers, atalho, _, his = people
    other = {"question": "E o Pix para o Posto Sul?", "options": ["Gasolina", "Lavagem"], "entry": {"kind": "expense", "amount": 80, "counterparty": "Posto Sul", "method": "pix"}}
    await shares(casa, atalho, use(ASKED, ("ask_question", other)))
    assert hers.told == [("nheww", f"{QUESTION} E o Pix para o Posto Sul?")]
    casa.now = at("2026-12-02 10:00")
    await casa.tick()
    reminder = ("nheww", "2 lançamentos ainda esperam uma resposta para eu registrar.")
    assert hers.told[1:] == [reminder] and his.told[-1] == reminder
    assert hers.got[0]["tag"] == hers.got[1]["tag"] and his.got[-1]["tag"] == "pergunta"


async def test_questions_about_two_files_are_reminded_of_beside_them(casa, people):
    _, hers, atalho, _, _ = people
    await shares(casa, atalho, use(ASKED))
    other = {**ASKED[1], "question": "E este?", "entry": {**ASKED[1]["entry"], "counterparty": "Posto Sul", "amount": 80}}
    await shares(casa, atalho, use(("ask_question", other)), data=pdf([["OUTRO"]]))
    casa.now = at("2026-12-02 10:00")
    await casa.tick()
    assert hers.got[-1]["tag"] == "pergunta"


# --- a message that is deleted --------------------------------------------------------------------


async def deletes(casa, ana) -> None:
    assert (await ana.post("/api/conversa/delete", json={"place": (await message(ana))["id"]})).status_code == 200
    await casa.notify()


async def test_a_message_that_is_deleted_takes_its_notification_along(casa, people):
    ana, hers, atalho, _, _ = people
    await shares(casa, atalho, say("Este PDF é um cardápio."))
    await deletes(casa, ana)
    assert hers.told == [("nheww", "Este PDF é um cardápio."), ("nheww", "Mensagem apagada")]
    assert hers.got[0]["tag"] == hers.got[1]["tag"] and hers.got[1]["quiet"]


async def test_a_message_deleted_before_it_was_told_tells_her_nothing(casa, people):
    ana, hers, atalho, _, _ = people
    casa.llm.queue(say("Este PDF é um cardápio."))
    await share(atalho)
    await casa.engine.idle()
    await deletes(casa, ana)
    assert hers.told == []


async def test_a_message_deleted_while_nheww_is_at_it_tells_her_nothing(casa, people):
    ana, hers, atalho, _, his = people
    casa.llm.respond = lambda messages: asyncio.Event().wait()
    await share(atalho)
    casa.pass_time(seconds=31)
    await casa.notifications.look()
    await deletes(casa, ana)
    assert hers.told == [] and his.told[-1] == ("Ana", "Mensagem apagada")


async def test_a_lancamento_stays_told_when_its_message_is_deleted(casa, people):
    ana, hers, atalho, bruno, _ = people
    await shares(casa, atalho, use(ASKED))
    await answers(casa, bruno, use(("record_transaction", LUNCH | {"counterparty": "Ronalda"})), say("-"))
    await casa.notify()
    await deletes(casa, ana)
    assert hers.told[-1] == ("Bruno", "Registrou Ronalda, R$ 45,00")
