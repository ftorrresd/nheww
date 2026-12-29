"""Notifications (#15): what each phone is told of, what it is not, and what is lost when something
goes wrong. Over HTTP, with a push service that is only in memory."""

from __future__ import annotations

import asyncio
import logging
from datetime import datetime
from zoneinfo import ZoneInfo

import pytest

from nheww.llm import OutOfCredits
from nheww.models import Attachment, Inbound
from nheww.push import Unreachable
from nheww.scheduler import Scheduler
from nheww.web.wire import CLOCK, MADE_AT
from tests.helpers import FakeFiles, FakeLLM, say, use
from tests.pdfs import pdf
from tests.phones import PASSWORD, Browser, Casa, claims_of, log_in, turn_on, write
from tests.pictures import receipt
from tests.sounds import wav
from tests.test_files import send

LUNCH = {"kind": "expense", "amount": 45, "description": "Almoço", "counterparty": "Sabor Mineiro", "category": "Restaurantes", "method": "pix"}
QUIET = '{"kind": "talk"}'


@pytest.fixture
async def casa(tmp_path):
    casa = Casa(tmp_path / "nheww.db")
    casa.llm = FakeLLM()
    await casa.start()
    for name in ("Ana", "Bruno"):
        await casa.identity.set_login(name, PASSWORD)
    yield casa
    await casa.stop()


async def records(casa, phone, *entries: dict, text: str = "paguei 45 no almoço", key: str = "a") -> None:
    casa.llm.queue(use(*(("record_transaction", entry) for entry in entries)), say("-"))
    await write(phone, text, key)
    await casa.notify()


async def on_screen(phone, showing: bool = True, page: str = "a-page-1") -> None:
    answer = await phone.put("/api/on-screen", json={"page": page, "showing": showing})
    assert answer.status_code == 204


async def items(phone) -> list[dict]:
    return (await phone.get("/api/conversa")).json()["items"]


# --- what is told, and to whom --------------------------------------------------------------------


async def test_a_message_is_told_to_the_others_and_not_to_who_wrote_it(casa):
    ana, hers = await casa.notified_phone("Ana")
    _, her_computer = await casa.notified_phone("Ana", 2)
    _, his = await casa.notified_phone("Bruno")
    casa.llm.route(QUIET)
    place = (await write(ana, "busca as crianças\nàs 17h?", "a")).json()["id"]
    await casa.notify()
    assert his.told == [("Ana", "busca as crianças às 17h?")]
    assert his.got[0]["place"] == place
    assert hers.told == her_computer.told == []


async def test_a_message_that_becomes_a_lancamento_is_told_once_as_the_lancamento(casa):
    ana, hers = await casa.notified_phone("Ana")
    bruno, his = await casa.notified_phone("Bruno")
    await records(casa, ana, LUNCH)
    assert his.told == [("Ana", "Registrou Sabor Mineiro, R$ 45,00")]
    [line] = [item for item in await items(bruno) if item["entry"]]
    assert his.got[0]["place"] == line["id"]
    assert hers.told == []


async def test_while_nheww_works_on_a_message_nothing_is_told_yet(casa):
    ana = await casa.logged_in()
    _, his = await casa.notified_phone("Bruno")
    go = asyncio.Event()

    async def slow(messages):
        await go.wait()
        return use(("record_transaction", LUNCH)) if len(messages) == 2 else say("-")

    casa.llm.respond = slow
    await write(ana, "paguei 45 no almoço", "a")
    assert 0 < await casa.notifications.look() <= 30
    assert his.told == []
    go.set()
    await casa.notify()
    assert his.told == [("Ana", "Registrou Sabor Mineiro, R$ 45,00")]


async def test_a_message_nheww_takes_long_over_is_told_by_itself_and_then_what_it_comes_to(casa):
    ana = await casa.logged_in()
    _, his = await casa.notified_phone("Bruno")
    go = asyncio.Event()

    async def slow(messages):
        await go.wait()
        return use(("record_transaction", LUNCH)) if len(messages) == 2 else say("-")

    casa.llm.respond = slow
    await write(ana, "paguei 45 no almoço", "a")
    casa.pass_time(seconds=31)
    await casa.notifications.look()
    await casa.notifications.idle()
    await casa.notifications.look()  # and is told once, however long it takes
    go.set()
    await casa.notify()
    assert his.told == [("Ana", "paguei 45 no almoço"), ("Ana", "Registrou Sabor Mineiro, R$ 45,00")]
    # The second takes the place of the first on the screen.
    assert his.got[0]["tag"] == his.got[1]["tag"] is not None
    # The next message of the same subject is told as ever.
    casa.llm.respond = None
    casa.llm.queue(use(("update_transaction", {"transaction_id": 1, "amount": 54})), say("✅ Corrigi."))
    await write(ana, "foi 54", "b")
    await casa.notify()
    assert his.told[2:] == [("Ana", "Atualizou Sabor Mineiro, R$ 54,00")]


async def test_a_long_wait_that_comes_to_no_lancamento_is_told_once(casa):
    ana = await casa.logged_in()
    _, his = await casa.notified_phone("Bruno")
    go = asyncio.Event()

    async def slow(messages):
        await go.wait()
        return say("Foram R$ 0,00.")

    casa.llm.respond = slow
    await write(ana, "@nheww quanto gastamos?", "a")
    casa.pass_time(seconds=31)
    await casa.notifications.look()
    go.set()
    await casa.notify()
    await casa.notify()
    assert his.told == [("Ana", "@nheww quanto gastamos?")]


async def test_without_credits_messages_do_not_wait_for_nheww(casa):
    ana = await casa.logged_in()
    _, his = await casa.notified_phone("Bruno")
    casa.llm.route(OutOfCredits("out"))
    await write(ana, "oi", "a")
    await casa.notify()
    assert his.told[1:] == [("Ana", "oi")]  # after the credits themselves (test_credits.py)


async def test_several_lancamentos_of_one_message_are_one_notification_with_their_names(casa):
    ana = await casa.logged_in()
    _, his = await casa.notified_phone("Bruno")
    entries = [LUNCH | {"amount": 10 + n, "counterparty": f"Loja {n}"} for n in range(7)]
    await records(casa, ana, *entries[:2])
    await records(casa, ana, *entries[2:], text="mais cinco", key="b")
    first = "Loja 2, R$ 12,00; Loja 3, R$ 13,00; Loja 4, R$ 14,00"
    assert his.told == [
        ("Ana", "Registrou 2 lançamentos: Loja 0, R$ 10,00; Loja 1, R$ 11,00"),
        ("Ana", f"Registrou 5 lançamentos: {first}; e mais 2"),
    ]


async def test_what_is_done_by_hand_is_told_with_what_was_done(casa):
    ana, hers = await casa.notified_phone("Ana")
    bruno, his = await casa.notified_phone("Bruno")
    await records(casa, ana, LUNCH | {"kind": "income", "counterparty": "Acme"})
    line = next(item for item in await items(bruno) if item["entry"])
    his.got.clear()

    async def revision() -> dict:
        return {"revision": (await ana.get("/api/entries/1")).json()["entry"]["revision"]}

    assert (await ana.patch("/api/entries/1", json=await revision() | {"amount": "54"})).status_code == 200
    await casa.notify()
    assert (await ana.post("/api/entries/1/exclude", json=await revision())).status_code == 200
    await casa.notify()
    assert (await ana.post("/api/entries/1/restore")).status_code == 200
    await casa.notify()
    assert his.told == [("Ana", f"{did} Acme, +R$ 54,00") for did in ("Atualizou", "Excluiu", "Restaurou")]
    assert {(one["place"], one["tag"]) for one in his.got} == {(line["id"], "lancamento-1")}
    # And the other way around.
    assert hers.told == []
    assert (await bruno.patch("/api/entries/1", json=await revision() | {"amount": "60"})).status_code == 200
    await casa.notify()
    assert hers.told == [("Bruno", "Atualizou Acme, +R$ 60,00")] and len(his.told) == 3


async def test_nhewws_own_words_do_not_notify(casa):
    ana, hers = await casa.notified_phone("Ana")
    _, his = await casa.notified_phone("Bruno")
    casa.llm.queue(say("Em novembro foram R$ 100,00."))
    await write(ana, "@nheww quanto foi em novembro?", "a")
    await casa.notify()
    assert his.told == [("Ana", "@nheww quanto foi em novembro?")] and hers.told == []


async def test_an_answer_that_completes_a_lancamento_is_told_and_a_tap_that_changes_nothing_is_not(casa):
    ana, hers = await casa.notified_phone("Ana")
    bruno, his = await casa.notified_phone("Bruno")
    question = await asks(casa, ana)
    assert his.told == [("Ana", "pix de 45 no Sabor Mineiro")]
    casa.llm.queue(use(("record_transaction", LUNCH)), say("-"))
    tapped = await bruno.post("/api/conversa/answer", json={"question": question["question"]["id"], "option": 0})
    assert tapped.status_code == 200
    await casa.notify()
    assert hers.told == [("Bruno", "Registrou Sabor Mineiro, R$ 45,00")]
    assert hers.got[0]["place"] == question["id"]
    assert len(his.told) == 1


@pytest.mark.parametrize(("kind", "told"), [("image", "Enviou uma foto"), ("pdf", "Enviou um PDF")])
async def test_a_file_without_words_is_told_as_what_it_is(casa, kind, told):
    _, his = await casa.notified_phone("Bruno")
    casa.engine.files = FakeFiles()  # it has no such file: nheww cannot read it, and the message stays one
    await casa.engine.receive(Inbound(1, key="a", attachments=[Attachment(kind, "one", "")]))
    await casa.notify()
    assert his.told == [("Ana", told)]


async def test_an_audio_is_told_with_its_words_or_as_an_audio_when_they_do_not_come(casa):
    ana = await casa.logged_in()
    _, his = await casa.notified_phone("Bruno")
    casa.llm.routes = [QUIET] * 2
    casa.llm.transcript = "pega pão na volta"
    await send(ana, wav(3), key="a")
    await casa.notify()
    assert his.told == [("Ana", "pega pão na volta")]
    casa.llm.perception_error = RuntimeError("503")
    await send(ana, wav(4), key="b")
    await casa.notify()
    assert len(his.told) == 1
    casa.pass_time(seconds=31)
    await casa.notify()
    assert his.told[1:] == [("Ana", "Enviou um áudio")]
    casa.pass_time(minutes=2)
    casa.llm.perception_error = None
    await casa.tick()
    await casa.notify()
    assert len(casa.llm.audio) >= 2 and len(his.told) == 2  # not told again for the words


async def test_a_long_message_is_cut_and_still_fits(casa):
    ana = await casa.logged_in()
    _, his = await casa.notified_phone("Bruno")
    casa.llm.route(QUIET)
    await write(ana, "👨‍👩‍👧‍👦 família " * 500, "a")
    await casa.notify()
    [(_, body)] = his.told
    assert len(body) <= 200 and body.endswith("…")
    assert {len(body) for _, _, body in casa.push.asked} == {len(casa.push.asked[0][2])}


# --- the conversa on the screen ---------------------------------------------------------------------


async def test_a_device_that_shows_the_conversa_is_not_told_and_the_persons_others_are(casa):
    ana = await casa.logged_in()
    phone, his = await casa.notified_phone("Bruno")
    _, computer = await casa.notified_phone("Bruno", 2)
    casa.llm.route(*[QUIET] * 4)
    await on_screen(phone)
    await write(ana, "um", "a")
    await casa.notify()
    assert his.told == [] and computer.told == [("Ana", "um")]
    await on_screen(phone, False)
    casa.pass_time(seconds=1)
    await write(ana, "dois", "b")
    await casa.notify()
    assert his.told == [("Ana", "dois")]


async def test_one_tab_that_is_hidden_does_not_speak_for_another(casa):
    ana = await casa.logged_in()
    phone, his = await casa.notified_phone("Bruno")
    casa.llm.route(*[QUIET] * 2)
    await on_screen(phone, page="a-page-1")
    await on_screen(phone, page="a-page-2")
    await on_screen(phone, False, page="a-page-2")
    await write(ana, "um", "a")
    await casa.notify()
    assert his.told == []


async def test_a_phone_that_vanished_counts_as_showing_it_only_for_a_moment(casa):
    ana = await casa.logged_in()
    phone, his = await casa.notified_phone("Bruno")
    casa.llm.route(*[QUIET] * 2)
    await on_screen(phone)
    casa.pass_time(seconds=46)
    await write(ana, "um", "a")
    await casa.notify()
    assert his.told == [("Ana", "um")]


async def test_what_was_seen_is_not_told_after_leaving(casa):
    """Bruno read the message, and left while nheww was still deciding what it was."""
    ana = await casa.logged_in()
    phone, his = await casa.notified_phone("Bruno")
    casa.llm.route(QUIET)
    await on_screen(phone)
    await write(ana, "um", "a")
    casa.pass_time(seconds=1)
    await on_screen(phone, False)
    await casa.notify()
    assert his.told == []


# --- the question nobody answered -------------------------------------------------------------------


async def asks(casa, phone, key: str = "q", party: str = "Sabor Mineiro", amount: int = 45) -> dict:
    """nheww cannot record what this person told without asking. -> the line of the pending one."""
    known = {"kind": "expense", "amount": amount, "counterparty": party, "method": "pix"}
    casa.llm.queue(use(("ask_question", {"question": "Foi referente a quê?", "options": ["Almoço", "Jantar"], "entry": known})))
    await write(phone, f"pix de {amount} no {party}", key)
    await casa.notify()
    return [item for item in await items(phone) if item["pending"]][-1]


def at(text: str) -> datetime:
    return datetime.fromisoformat(text).replace(tzinfo=ZoneInfo("America/Sao_Paulo"))


async def pass_until(casa, scheduler: Scheduler, text: str) -> float:
    casa.now = at(text)
    seconds = await scheduler.tick(casa.now)
    await casa.notifications.idle()
    return seconds


async def test_a_question_nobody_answered_is_reminded_of_once_at_ten_the_next_morning(casa):
    ana, hers = await casa.notified_phone("Ana")
    _, his = await casa.notified_phone("Bruno")
    question = await asks(casa, ana)
    his.got.clear()
    scheduler = Scheduler(casa.engine.settings, casa.store, casa.engine, casa.files, casa.notifications)
    assert await pass_until(casa, scheduler, "2026-12-01 13:00") == 21 * 3600
    assert await pass_until(casa, scheduler, "2026-12-02 09:59") == 60
    assert hers.told == his.told == []
    await pass_until(casa, scheduler, "2026-12-02 10:00")
    reminder = ("nheww", "Ainda não registrei Sabor Mineiro, R$ 45,00. Foi referente a quê?")
    assert hers.told == his.told == [reminder]
    assert his.got[0]["place"] == question["id"]
    await casa.restart()
    scheduler = Scheduler(casa.engine.settings, casa.store, casa.engine, casa.files, casa.notifications)
    for moment in ("2026-12-02 10:01", "2026-12-03 10:00", "2026-12-04 12:00"):
        await pass_until(casa, scheduler, moment)
    assert hers.told == his.told == [reminder]


async def test_a_question_that_was_answered_or_given_up_is_not_reminded_of(casa):
    ana, hers = await casa.notified_phone("Ana")
    question = await asks(casa, ana)
    assert (await ana.post("/api/conversa/discard", json={"place": question["id"]})).status_code == 200
    scheduler = Scheduler(casa.engine.settings, casa.store, casa.engine, casa.files, casa.notifications)
    await pass_until(casa, scheduler, "2026-12-02 10:00")
    assert hers.told == []


async def test_a_question_asked_in_the_morning_waits_for_the_next_one(casa):
    casa.now = at("2026-12-01 09:00")
    ana, hers = await casa.notified_phone("Ana")
    await asks(casa, ana)
    scheduler = Scheduler(casa.engine.settings, casa.store, casa.engine, casa.files, casa.notifications)
    await pass_until(casa, scheduler, "2026-12-01 10:00")
    assert hers.told == []
    await pass_until(casa, scheduler, "2026-12-02 10:00")
    assert len(hers.told) == 1


async def test_several_questions_are_one_reminder_which_never_comes_at_night(casa):
    ana, hers = await casa.notified_phone("Ana")
    await asks(casa, ana)
    await asks(casa, ana, "r", "Padaria Pão Quente", 12)
    scheduler = Scheduler(casa.engine.settings, casa.store, casa.engine, casa.files, casa.notifications)
    await pass_until(casa, scheduler, "2026-12-02 23:00")  # nheww was off all day
    assert hers.told == []
    await pass_until(casa, scheduler, "2026-12-03 10:00")
    assert hers.told == [("nheww", "2 lançamentos ainda esperam uma resposta para eu registrar.")]


# --- turning them on and off ------------------------------------------------------------------------


async def test_each_device_turns_them_off_for_itself(casa):
    ana = await casa.logged_in()
    phone, his = await casa.notified_phone("Bruno")
    _, computer = await casa.notified_phone("Bruno", 2)
    assert (await phone.delete("/api/notifications")).status_code == 204
    casa.llm.route(QUIET)
    await write(ana, "oi", "a")
    await casa.notify()
    assert his.told == [] and computer.told == [("Ana", "oi")]


async def test_turning_them_on_again_at_every_opening_says_nothing(casa):
    phone, his = await casa.notified_phone("Bruno")
    assert (await turn_on(phone, his)).status_code == 204
    await casa.notifications.idle()
    assert his.told == []


@pytest.mark.parametrize("how", ["log out", "password reset", "unused"])
async def test_a_device_that_is_disconnected_is_not_told(casa, how):
    ana = await casa.logged_in()
    phone, his = await casa.notified_phone("Bruno")
    if how == "log out":
        [device] = (await phone.get("/api/devices")).json()["devices"]
        await phone.delete(f"/api/devices/{device['id']}")
    elif how == "password reset":
        await casa.identity.set_login("Bruno", "margarida branca")
    else:
        for _ in range(2):
            casa.pass_time(days=46)
            await ana.get("/api/me")
    casa.llm.route(QUIET)
    await write(ana, "oi", "a")
    await casa.notify()
    assert his.told == []


async def test_a_browser_belongs_to_whoever_turned_them_on_last(casa):
    """Bruno's login was lost with the cookies, and now Ana uses that browser."""
    _, browser = await casa.notified_phone("Bruno")
    ana = await casa.logged_in()
    assert (await turn_on(ana, browser)).status_code == 201
    await casa.notify()
    browser.got.clear()
    casa.llm.route(QUIET)
    await write(ana, "oi", "a")
    await casa.notify()
    assert browser.told == []


@pytest.mark.parametrize("gone", [404, 410])
async def test_a_browser_that_takes_them_no_more_is_not_sent_to_again(casa, gone):
    ana = await casa.logged_in()
    await casa.notified_phone("Bruno")
    casa.llm.route(*[QUIET] * 2)
    casa.push.answers = [gone]
    before = len(casa.push.asked)
    for key in "ab":
        await write(ana, "oi", key)
        await casa.notify()
    assert len(casa.push.asked) == before + 1


async def test_only_a_push_service_on_the_internet_is_taken(casa):
    phone = await casa.logged_in()
    good = Browser()
    bad = [
        {"address": "http://push.example.net/a"}, {"address": "https://127.0.0.1/a"}, {"address": "https://localhost/a"}, {"address": "https://push.example.net:22/a"},
        {"p256dh": good.p256dh[:-4]}, {"p256dh": "A" * 87}, {"auth": "AAAA"}, {"auth": "ç"}, {"address": None},
    ]  # fmt: skip
    for wrong in bad:
        sent = {"address": good.address, "p256dh": good.p256dh, "auth": good.auth} | wrong
        assert (await phone.put("/api/notifications", json=sent)).status_code == 422, wrong
    await casa.notifications.idle()
    assert casa.push.asked == []


async def test_without_a_login_there_is_nothing_to_turn_on(casa):
    stranger = casa.phone()
    assert (await stranger.get("/api/notifications")).status_code == 401
    assert (await turn_on(stranger, Browser())).status_code == 401
    assert (await stranger.put("/api/on-screen", json={"page": "a-page-1", "showing": True})).status_code == 401


async def test_the_servers_key_stays_the_same_and_goes_with_the_database(casa):
    phone = await casa.logged_in()
    key = (await phone.get("/api/notifications")).json()["key"]
    await casa.restart()
    assert (await phone.get("/api/notifications")).json()["key"] == key


# --- when something goes wrong ----------------------------------------------------------------------


async def test_what_push_services_are_told(casa):
    await casa.notified_phone("Bruno")
    [(_, headers, _)] = casa.push.asked
    claims = claims_of(headers["Authorization"])
    assert claims["sub"] == "https://example.duckdns.org" and claims["aud"] == "https://push.example.net"
    assert {name: headers[name] for name in ("TTL", "Urgency", "Content-Encoding")} == {"TTL": "86400", "Urgency": "high", "Content-Encoding": "aes128gcm"}


async def test_only_what_was_certainly_not_taken_is_sent_again(casa):
    ana = await casa.logged_in()
    _, his = await casa.notified_phone("Bruno")
    casa.llm.route(*[QUIET] * 6)
    before = len(casa.push.asked)
    for key, answers, tries, arrives in (
        ("a", [Unreachable(), 503, 201], 3, True), ("b", [429, 429, 429], 3, False), ("c", [TimeoutError()], 1, False), ("d", [500], 1, False), ("e", [413], 1, False),
    ):  # fmt: skip
        casa.push.answers = list(answers)
        his.got.clear()
        await write(ana, key, key)
        await casa.notify()
        assert (len(casa.push.asked) - before, bool(his.told)) == (tries, arrives), key
        before = len(casa.push.asked)
    assert casa.waits == [10, 60, 10, 60]


async def test_a_push_service_that_hangs_holds_up_nobody(casa):
    ana = await casa.logged_in()
    await casa.notified_phone("Bruno")
    _, computer = await casa.notified_phone("Bruno", 2)
    go, post = asyncio.Event(), casa.notifications._post

    async def hangs(address, headers, body):
        if address.endswith("Bruno-1"):
            await go.wait()
        return await post(address, headers, body)

    casa.notifications._post = hangs
    casa.llm.route(*[QUIET] * 2)
    for key in "ab":
        assert (await write(ana, key, key)).status_code == 201
        await casa.engine.idle()
        await casa.notifications.look()
    for _ in range(50):
        await asyncio.sleep(0)
    assert computer.told == [("Ana", "a"), ("Ana", "b")]
    assert [item["text"] for item in await items(ana)] == ["a", "b"]
    go.set()
    await casa.notifications.idle()


async def test_a_stop_before_it_was_sent_loses_it_and_never_repeats_it(casa):
    ana = await casa.logged_in()
    _, his = await casa.notified_phone("Bruno")
    casa.llm.route(*[QUIET] * 2)
    await write(ana, "um", "a")
    await casa.engine.idle()
    casa.notifications._post = lambda *_: asyncio.Event().wait()
    await casa.notifications.look()  # marked, and stopped before it went
    await casa.notifications.stop(0)
    await casa.restart()
    await casa.notify()
    assert his.told == []
    # What was not even marked is told after the start.
    await write(ana, "dois", "b")
    await casa.engine.idle()
    await casa.restart()
    await casa.notify()
    await casa.restart()
    await casa.notify()
    assert his.told == [("Ana", "dois")]


async def test_what_happened_long_ago_is_not_told_after_a_start(casa):
    ana = await casa.logged_in()
    _, his = await casa.notified_phone("Bruno")
    casa.llm.route(QUIET)
    await write(ana, "um", "a")
    await casa.engine.idle()
    casa.pass_time(days=2)
    await casa.restart()
    await casa.notify()
    assert his.told == []


async def test_it_looks_by_itself_when_something_happens(casa):
    ana = await casa.logged_in()
    _, his = await casa.notified_phone("Bruno")
    casa.llm.route(QUIET)
    running = asyncio.create_task(casa.notifications.run())
    await asyncio.sleep(0)
    await write(ana, "oi", "a")
    await casa.engine.idle()
    for _ in range(50):
        await asyncio.sleep(0)
    assert his.told == [("Ana", "oi")] and not await casa.notifications.stopped()
    running.cancel()
    await asyncio.gather(running, return_exceptions=True)
    assert await casa.notifications.stopped()


async def test_what_it_says_and_where_it_goes_are_in_no_log_and_not_kept(casa, caplog):
    caplog.set_level(logging.DEBUG)
    ana = await casa.logged_in()
    _, his = await casa.notified_phone("Bruno")
    kept = "\n".join(casa.db.conn.iterdump())
    casa.push.answers = [ValueError(f"{his.address} Sabor Mineiro")]
    await records(casa, ana, LUNCH, text="segredo 45")
    casa.push.answers = [500, 410]
    for key in "bc":
        casa.llm.route(QUIET)
        await write(ana, "outro segredo", key)
        await casa.notify()
    assert "device" in caplog.text
    private = casa.db.value("SELECT private FROM push_key")
    for secret in ("segredo", "Sabor Mineiro", his.address, his.auth, private):
        assert secret not in caplog.text
    assert his.address in kept  # only there
    assert "Registrou" not in "\n".join(casa.db.conn.iterdump())


async def test_another_part_of_nheww_can_tell_one_person_or_all_but_one(casa):
    """The way in for the tickets to come."""
    from nheww.notifications import Notice

    _, hers = await casa.notified_phone("Ana")
    _, his = await casa.notified_phone("Bruno")
    notice = Notice("nheww", "Algo", casa.now, place=3)
    casa.notifications.send(notice, to=[1])
    casa.notifications.send(notice, but=1)
    casa.notifications.send(notice)
    await casa.notifications.idle()
    assert len(hers.told) == len(his.told) == 2


async def test_logging_in_again_on_the_same_browser_moves_them(casa):
    phone, browser = await casa.notified_phone("Bruno")
    assert (await log_in(phone, "Ana")).status_code == 200
    ana = await casa.logged_in()
    casa.llm.route(QUIET)
    await write(ana, "oi", "a")
    await casa.notify()
    assert browser.told == []  # until the app of whoever is there now turns them on


async def test_files_sent_from_the_app_are_told_by_what_they_are_or_by_their_words(casa):
    ana = await casa.logged_in()
    _, his = await casa.notified_phone("Bruno")
    casa.llm.route(OutOfCredits("out"))
    photo, invoice = receipt(), pdf([["TOTAL 9,00"]])
    for key, text, files in (("a", "", [photo]), ("b", "", [photo, invoice]), ("c", "olha isso", [invoice]), ("d", "", [invoice])):
        assert (await send(ana, *files, key=key, text=text)).status_code == 201
        await casa.notify()
    assert his.told == [("Ana", "Enviou uma foto"), ("Ana", "Enviou 2 arquivos"), ("Ana", "olha isso"), ("Ana", "Enviou um PDF")]


# --- a lançamento of another day (#45) --------------------------------------------------------------


async def test_a_lancamento_of_another_day_is_told_with_its_day(casa):
    ana = await casa.logged_in()
    _, his = await casa.notified_phone("Bruno")
    days = "2026-11-30", "2026-12-01", "2025-11-30"
    for number, day in enumerate(days):
        await records(casa, ana, LUNCH | {"date": day, "amount": 45 + number}, key=str(number))
    assert his.told == [
        # In words that are still true when it is read on the next day: never "ontem".
        ("Ana", "Registrou Sabor Mineiro, R$ 45,00, de 30 de novembro"),
        ("Ana", "Registrou Sabor Mineiro, R$ 46,00"),
        ("Ana", "Registrou Sabor Mineiro, R$ 47,00, de 30 de novembro de 2025"),
    ]


async def test_one_written_the_day_before_it_arrived_is_told_with_its_day(casa):
    ana = await casa.logged_in()
    _, his = await casa.notified_phone("Bruno")
    written = casa.now
    casa.pass_time(days=1)
    casa.llm.queue(use(("record_transaction", LUNCH)), say("-"))
    made = {name: str(round(moment.timestamp() * 1000)) for name, moment in ((MADE_AT, written), (CLOCK, casa.now))}
    sent = {"key": "message-late", "text": "paguei 45 no almoço"}
    assert (await ana.post("/api/conversa", json=sent, headers=made)).status_code == 201
    await casa.engine.idle()
    await casa.notify()
    assert his.told[-1] == ("Ana", "Registrou Sabor Mineiro, R$ 45,00, de 1º de dezembro")


async def test_of_several_lancamentos_each_says_its_own_day(casa):
    ana = await casa.logged_in()
    _, his = await casa.notified_phone("Bruno")
    await records(casa, ana, LUNCH | {"date": "2026-11-28"}, LUNCH | {"counterparty": "Posto Sul", "amount": 80})
    assert his.told == [("Ana", "Registrou 2 lançamentos: Sabor Mineiro, R$ 45,00, de 28 de novembro; Posto Sul, R$ 80,00")]


async def test_the_day_of_the_message_is_the_casas(casa):
    """At 23:30 of the 1st in the casa it is the 2nd in UTC."""
    casa.now = at("2026-12-01 23:30")
    ana = await casa.logged_in()
    _, his = await casa.notified_phone("Bruno")
    casa.llm.queue(use(("record_transaction", LUNCH)), say("-"))
    await write(ana, "paguei 45 no almoço", "a")
    casa.now = at("2026-12-02 00:00")
    await casa.notify()
    assert his.told == [("Ana", "Registrou Sabor Mineiro, R$ 45,00")]


async def test_one_that_is_changed_by_hand_on_another_day_says_its_day(casa):
    ana = await casa.logged_in()
    _, his = await casa.notified_phone("Bruno")
    await records(casa, ana, LUNCH)
    his.got.clear()
    casa.now = at("2026-12-02 00:01")
    revision = (await ana.get("/api/entries/1")).json()["entry"]["revision"]
    await ana.patch("/api/entries/1", json={"revision": revision, "amount": "54"})
    await casa.notify()
    assert his.told == [("Ana", "Atualizou Sabor Mineiro, R$ 54,00, de 1º de dezembro")]
