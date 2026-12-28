"""A message counts from when it was written, however much later the phone delivers it (#44).

Tried as phones would, over HTTP, with a scripted model and a clock the test moves. A device says when
something was made and what its clock says while sending it. The casa here is on São Paulo time."""

from __future__ import annotations

import asyncio
from datetime import datetime, timedelta

import httpx
import pytest

from nheww.cotas import Cotas
from nheww.models import Inbound
from tests.helpers import FakeLLM, say, use
from tests.phones import PASSWORD, Casa
from tests.sounds import wav
from tests.test_files import upload

LUNCH = {"kind": "expense", "amount": 45, "description": "Almoço", "category": "Restaurantes", "counterparty": "Sabor Mineiro", "method": "pix"}
RECORDED = use(("record_transaction", LUNCH))
NOVEMBER, DECEMBER = "2026-11", "2026-12"


def at(text: str) -> datetime:
    """A moment on the casa's clock."""
    return datetime.fromisoformat(f"{text}-03:00")


LOGIN, EVENING, MORNING = at("2026-11-30T08:00"), at("2026-11-30T22:15"), at("2026-12-01T09:00")


@pytest.fixture
async def casa(tmp_path):
    casa = Casa(tmp_path / "nheww.db")
    casa.llm = FakeLLM()
    casa.now = LOGIN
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


def times(casa: Casa, made: datetime, wrong: timedelta = timedelta(0)) -> dict[str, str]:
    """What a device says of the time, with a clock that is `wrong` by so much."""
    milliseconds = [str(round((moment + wrong).timestamp() * 1000)) for moment in (made, casa.now)]
    return dict(zip(("nheww-made-at", "nheww-clock"), milliseconds, strict=True))


async def deliver(casa: Casa, phone: httpx.AsyncClient, text: str, key: str, made: datetime | None = None, *turns, headers: dict | None = None, **more) -> dict:
    """A message that was written at `made` arrives now, and nheww deals with it."""
    casa.llm.queue(*turns)
    if headers is None:
        headers = times(casa, made) if made else {}
    answer = await phone.post("/api/conversa", json={"key": f"message-{key}", "text": text, **more}, headers=headers)
    assert answer.status_code in (200, 201), answer.text
    await casa.engine.idle()
    return answer.json()


async def when(casa: Casa) -> list[tuple[str, str]]:
    """The day and hour of every lançamento, in the order they were recorded."""
    found = await casa.store.find_transactions()
    return [(one["date"], one["time"]) for one in sorted(found, key=lambda one: one["id"])]


async def spent(phone: httpx.AsyncClient, period: str) -> str:
    return (await phone.get(f"/api/painel?period={period}")).json()["spending"]


async def test_a_purchase_written_on_the_last_evening_of_a_month_is_of_that_month(casa, ana):
    casa.now = MORNING
    await deliver(casa, ana, "paguei 45 no almoço no Sabor Mineiro, pix", "a", EVENING, RECORDED, say("-"))
    assert await when(casa) == [("2026-11-30", "22:15")]
    assert (await spent(ana, NOVEMBER), await spent(ana, DECEMBER)) == ("45,00", "0,00")
    assert "Monday, 2026-11-30, 22:15 local time" in casa.llm.last_context


async def test_a_figure_asked_for_in_a_late_message_is_of_the_month_it_was_written_in(casa, ana):
    await deliver(casa, ana, "paguei 45 no almoço no Sabor Mineiro, pix", "a", None, RECORDED, say("-"))
    casa.now = MORNING
    sql = "SELECT today(), sum(spent), sum(coming) FROM ledger WHERE strftime('%Y-%m', occurred_on) = strftime('%Y-%m', today())"
    look = use(("get_figures", {"period": NOVEMBER}), ("get_figures", {"period": DECEMBER}), ("query_ledger", {"sql": sql}))
    await deliver(casa, ana, "nheww, quanto gastamos este mês?", "b", EVENING, look, say("R$ 45,00, Ana."))
    november, december, query = casa.llm.tool_results()
    assert "Monday, 2026-11-30, 22:15 local time" in casa.llm.last_context
    assert (november["state"], november["spending"]) == ("running", "45.00") and "today is 2026-11-30" in november["note"]
    assert december["state"] == "coming"
    assert query["rows"] == [["2026-11-30", 45, 0]]


async def test_what_was_coming_when_a_late_question_was_written_is_still_coming_in_its_answer(casa, ana):
    casa.now = MORNING
    rent = LUNCH | {"description": "Aluguel", "date": "2026-12-05"}
    await deliver(casa, ana, "aluguel de 45 dia 5", "a", None, use(("record_transaction", rent)), say("-"))
    look = use(("get_figures", {"period": "2026"}), ("query_ledger", {"sql": "SELECT sum(spent), sum(coming) FROM ledger"}))
    await deliver(casa, ana, "nheww, quanto gastamos este ano?", "b", EVENING, look, say("Nada, Ana."))
    year, query = casa.llm.tool_results()
    assert (year["spending"], year["coming"]) == ("0.00", "45.00") and query["rows"] == [[0, 45]]
    # The Painel is about now.
    assert await spent(ana, "2026") == "45,00"


# --- what a late message is read with -------------------------------------------------------------

ASK_WHAT = use(("ask_question", {"question": "Foi referente a quê?", "options": ["Diarista", "Jardim"], "entry": {"kind": "expense", "amount": 150, "counterparty": "Ronalda", "method": "pix"}}))
CLEANING = use(("record_transaction", {"kind": "expense", "amount": 150, "counterparty": "Ronalda", "method": "pix", "description": "Faxina", "category": "Diarista"}))
TALK = '{"kind": "talk"}'


async def test_what_the_cotas_say_is_of_the_month_the_question_was_written_in(casa, ana):
    """The model is told of them as of then, and people see them as of now."""
    eating = casa.store.find_category("Restaurantes")["id"]
    Cotas(casa.store).add(10_000, [eating], 1)
    await deliver(casa, ana, "paguei 45 no almoço no Sabor Mineiro, pix", "a", None, RECORDED, say("-"))
    casa.now = MORNING
    look = use(*(("get_figures", asked) for asked in ({"period": NOVEMBER}, {"period": NOVEMBER, "category": "Mercado"}, {"period": DECEMBER})))
    await deliver(casa, ana, "nheww, quanto ainda dá pra comer fora este mês?", "b", EVENING, look, say("R$ 55,00, Ana."))
    november, groceries, december = casa.llm.tool_results()
    assert [(one["spent"], one["left"]) for one in november["cotas"]] == [("45.00", "55.00")]
    assert "There is no cota for this" in groceries["note"]
    assert december["state"] == "coming" and "cotas" not in december

    seen = (await ana.get("/api/painel")).json()
    assert seen["cotas"]["each"][0]["spent"] == seen["cotas_now"]["spent"] == "0,00"
    # A late purchase is of a month that is over by now: no cota of this one, and nobody is told.
    await deliver(casa, ana, "paguei 50 no jantar no Café Aurora, pix", "c", EVENING, use(("record_transaction", LUNCH | {"amount": 50, "description": "Jantar", "counterparty": "Café Aurora"})), say("-"))
    assert (await spent(ana, NOVEMBER), await spent(ana, DECEMBER)) == ("95,00", "0,00")
    assert Cotas(casa.store).crossed() == []


async def test_a_pending_entry_keeps_the_time_it_was_written_whenever_it_is_completed(casa, ana, bruno):
    casa.store.add_category("Diarista")
    casa.now = MORNING
    await deliver(casa, ana, "pix de 150 pra Ronalda", "a", EVENING, ASK_WHAT)
    casa.now = at("2026-12-03T10:00")
    casa.llm.queue(CLEANING, say("-"))
    answer = await bruno.post("/api/conversa/answer", json={"question": 1, "option": 0}, headers=times(casa, at("2026-12-02T23:00")))
    assert answer.status_code == 200
    await casa.engine.idle()
    assert await when(casa) == [("2026-11-30", "22:15")]
    assert "Wednesday, 2026-12-02, 23:00 local time" in casa.llm.last_context
    assert "told by Ana, 2026-11-30 22:15" in casa.llm.last_context
    assert "(begun 2026-11-30 22:15: what was said then counts its days from then)" in casa.llm.last_context


async def test_a_late_message_is_read_with_what_had_been_written_before_it(casa, ana, bruno):
    casa.now = at("2026-11-30T22:10")
    casa.llm.route(TALK, TALK, TALK)
    await deliver(casa, bruno, "e o almoço, quanto deu?", "a")
    casa.now = MORNING
    await deliver(casa, bruno, "a padaria foi 12", "b", MORNING)
    await deliver(casa, bruno, "ontem não foi caro", "c", at("2026-11-30T22:12"))
    await deliver(casa, ana, "foi 45", "d", EVENING, RECORDED, say("-"))
    for shown in (casa.llm.routed[-1], casa.llm.last_context):
        assert "e o almoço, quanto deu?" in shown and "ontem não foi caro" in shown and "a padaria foi 12" not in shown
    assert '- 30/11 22:12 Bruno: "ontem não foi caro"' in casa.llm.routed[-1]
    assert 'New message, 30/11 22:15 Ana: "foi 45"' in casa.llm.routed[-1]
    assert "[Bruno, 2026-11-30 22:12; people talking: you stayed out of it]" in casa.llm.last_context


async def test_late_messages_follow_the_subjects_there_were_when_they_were_written(casa, ana, bruno):
    casa.now = at("2026-11-30T22:10")
    await deliver(casa, bruno, "nheww, quanto foi de mercado?", "a", None, say("Foram R$ 300,00, Bruno."))
    casa.now = MORNING
    await deliver(casa, bruno, "nheww, quanto foi de uber?", "b", None, say("Foram R$ 80,00, Bruno."))
    await deliver(casa, ana, "paguei 45 no almoço no Sabor Mineiro, pix", "c", EVENING, RECORDED, say("-"))
    await deliver(casa, ana, "foi no débito", "d", at("2026-11-30T22:16"), use(("update_transaction", {"transaction_id": 1, "method": "debit_card"})), say("✅ Corrigi."))
    earlier = casa.llm.last_context.split("# Earlier conversations")[1].split("--- end of the earlier")[0]
    assert "an earlier conversation, begun 2026-11-30 22:10" in earlier and "quanto foi de mercado?" in earlier
    assert "an earlier conversation, begun 2026-11-30 22:15" in earlier and "paguei 45 no almoço" in earlier
    assert "uber" not in earlier


async def test_a_question_that_was_fresh_when_the_answer_was_written_is_what_it_answers(casa, ana, bruno):
    casa.store.add_category("Diarista")
    casa.now = at("2026-11-30T22:10")
    await deliver(casa, bruno, "pix de 150 pra Ronalda", "a", None, ASK_WHAT)
    casa.now = MORNING
    # Written later than the time a question is fresh for, it is talk between the two.
    casa.llm.route(TALK, '{"kind": "answer", "thread": 1}')
    await deliver(casa, ana, "a diária", "b", at("2026-11-30T23:30"))
    assert "Foi referente a quê?" not in casa.llm.routed[-1].split("Said before")[0]
    await deliver(casa, ana, "a diária", "c", EVENING, CLEANING, say("✅ Registrei, Ana."))
    assert "Foi referente a quê?" in casa.llm.routed[-1].split("Said before")[0]
    assert await when(casa) == [("2026-11-30", "22:10")]


# --- what a device says of the time ---------------------------------------------------------------


@pytest.mark.parametrize("wrong", [timedelta(days=-366), timedelta(days=366), timedelta(hours=12)], ids=["a year behind", "a year ahead", "half a day ahead"])
async def test_a_device_with_a_wrong_clock_gives_the_right_moment(casa, ana, wrong):
    casa.now = MORNING
    headers = times(casa, EVENING, wrong)
    await deliver(casa, ana, "paguei 45 no almoço", "a", None, RECORDED, say("-"), headers=headers)
    assert await when(casa) == [("2026-11-30", "22:15")]


def strange(made: str | None, clock: str | None) -> dict[str, str]:
    return {name: value for name, value in (("nheww-made-at", made), ("nheww-clock", clock)) if value is not None}


NOW = str(round(MORNING.timestamp() * 1000))


@pytest.mark.parametrize("headers", [
    {}, strange(NOW, None), strange(None, NOW), strange("", ""), strange("ontem", NOW), strange("-5", NOW), strange("1.5", NOW),
    strange("0", NOW), strange("0", "9" * 15), strange("0", "9" * 400), strange("NaN", "Infinity"),
    strange(str(int(NOW) + 1), NOW),  # not made yet
])  # fmt: skip
async def test_a_time_that_cannot_be_is_left_aside_and_the_message_arrives(casa, ana, headers):
    casa.now = MORNING
    await deliver(casa, ana, "paguei 45 no almoço", "a", None, RECORDED, say("-"), headers=headers)
    assert await when(casa) == [("2026-12-01", "09:00")]


async def test_a_message_older_than_the_login_of_its_device_counts_from_its_arrival(casa, ana):
    casa.now = at("2026-11-30T23:00")
    again = await casa.logged_in("Ana")
    casa.now = MORNING
    await deliver(casa, again, "paguei 45 no almoço", "a", at("2026-11-30T22:59"), RECORDED, say("-"))
    await deliver(casa, again, "paguei 45 no almoço", "b", at("2026-11-30T23:00"), use(("record_transaction", LUNCH | {"allow_duplicate": True})), say("-"))
    assert await when(casa) == [("2026-12-01", "09:00"), ("2026-11-30", "23:00")]


async def test_a_message_sent_twice_is_one_with_the_time_it_had_at_first(casa, ana):
    casa.now = MORNING
    casa.llm.queue(RECORDED, say("-"))
    sent = {"json": {"key": "message-a", "text": "paguei 45 no almoço"}}
    first = await ana.post("/api/conversa", **sent, headers=times(casa, EVENING))
    casa.pass_time(minutes=5)  # the answer was lost, and meanwhile the clock of the phone was put right
    second = await ana.post("/api/conversa", **sent, headers=times(casa, at("2026-11-30T10:00")))
    assert (first.status_code, second.status_code) == (201, 200) and first.json()["id"] == second.json()["id"]
    await casa.engine.idle()
    assert await when(casa) == [("2026-11-30", "22:15")]


async def test_a_tap_counts_from_when_it_was_made_and_the_same_one_again_changes_nothing(casa, ana):
    hour = use(("ask_question", {"question": "Registro agora?", "options": ["Sim", "Não"]}))
    casa.now = at("2026-11-30T22:00")
    await deliver(casa, ana, "nheww, paguei 45 no almoço", "a", None, hour)
    casa.now = at("2026-11-30T22:09")
    made, casa.now = casa.now, at("2026-12-01T00:01")
    casa.llm.queue(RECORDED, say("-"))
    for tapped in (made, at("2026-11-30T10:00")):
        answer = await ana.post("/api/conversa/answer", json={"question": 1, "option": 0}, headers=times(casa, tapped))
        assert answer.status_code == 200, answer.text
    await casa.engine.idle()
    assert await when(casa) == [("2026-11-30", "22:09")]


async def test_an_audio_counts_from_when_it_was_recorded(casa, ana):
    casa.now = MORNING
    file = (await upload(ana, wav(7))).json()["file"]
    await deliver(casa, ana, "", "a", EVENING, RECORDED, say("-"), files=[{"file": file}])
    assert await when(casa) == [("2026-11-30", "22:15")]


# --- what stays as it is --------------------------------------------------------------------------


async def test_the_conversa_keeps_the_order_and_the_hours_of_arrival(casa, ana, bruno):
    casa.llm.route(TALK, TALK)
    casa.now = MORNING
    await deliver(casa, bruno, "bom dia", "a")
    casa.pass_time(minutes=1)
    sent = await deliver(casa, ana, "boa noite", "b", EVENING)
    assert sent["sent_at"] == "2026-12-01T12:01:00Z"
    items = (await bruno.get("/api/conversa")).json()["items"]
    assert [(item["text"], item["sent_at"]) for item in items] == [("bom dia", "2026-12-01T12:00:00Z"), ("boa noite", "2026-12-01T12:01:00Z")]


async def test_a_purchase_two_people_tell_is_noticed_also_when_one_message_arrives_days_later(casa, ana, bruno):
    casa.now = EVENING
    await deliver(casa, bruno, "almoço 45 no Sabor Mineiro", "a", None, RECORDED, say("-"))
    casa.now = at("2026-12-04T09:00")
    ask = use(("ask_question", {"question": "É outro almoço?", "options": ["É outro", "É o mesmo"], "transaction_id": 1}))
    await deliver(casa, ana, "paguei 45 no almoço no Sabor Mineiro", "b", at("2026-11-30T22:20"), RECORDED, ask)
    assert casa.llm.tool_results()[0]["status"] == "possible_duplicate"
    assert await when(casa) == [("2026-11-30", "22:15")]
    # It is another one after all: of the evening it was written.
    casa.llm.queue(use(("record_transaction", LUNCH | {"allow_duplicate": True})), say("-"))
    answer = await ana.post("/api/conversa/answer", json={"question": 1, "option": 0}, headers=times(casa, casa.now))
    assert answer.status_code == 200
    await casa.engine.idle()
    assert await when(casa) == [("2026-11-30", "22:15"), ("2026-11-30", "22:20")]


async def test_a_late_message_keeps_its_time_when_nheww_is_stopped_before_it_gets_to_it(casa, ana):
    casa.now = MORNING
    made = casa.now - timedelta(hours=10)
    await casa.store.receive(Inbound(1, key="message-a", text="paguei 45 no almoço", sent_at=made))
    casa.llm.queue(RECORDED, say("-"))
    casa.pass_time(days=1)
    await casa.restart()
    await casa.engine.start()
    assert await when(casa) == [("2026-11-30", "23:00")]


async def test_a_late_message_that_was_interrupted_is_taken_up_with_its_time(casa, ana):
    casa.now = MORNING
    recorded = asyncio.Event()

    async def model(messages: list[dict]):
        if not any(m["role"] == "tool" for m in messages):
            return RECORDED
        if not recorded.is_set():
            recorded.set()
            await asyncio.Event().wait()  # nheww is stopped here
        return say("-")

    casa.llm.respond = model
    sent = {"key": "message-a", "text": "paguei 45 no almoço"}
    await ana.post("/api/conversa", json=sent, headers=times(casa, EVENING))
    await asyncio.wait_for(recorded.wait(), 5)
    casa.pass_time(days=1)
    await casa.restart()
    await casa.engine.start()
    assert "already recorded" in casa.llm.tool_results()[0]["status"]
    assert await when(casa) == [("2026-11-30", "22:15")]


async def test_a_question_waits_from_when_it_was_asked_however_old_the_message_was(casa, ana):
    casa.now = MORNING
    await deliver(casa, ana, "nheww, e o almoço?", "a", EVENING, use(("ask_question", {"question": "Qual almoço?", "options": ["Hoje", "Ontem"]})))
    casa.pass_time(minutes=9)
    await casa.tick()
    assert len(await casa.store.open_questions()) == 1
    casa.pass_time(minutes=2)
    await casa.tick()
    assert await casa.store.open_questions() == []


async def test_what_is_expected_is_as_it_was_when_a_late_message_was_written(casa, ana):
    rent = {"kind": "expense", "name": "Aluguel", "counterparty": "Imobiliária Sol", "category": "Casa", "day": 30, "amount": "2.400,00", "varies": False, "month": NOVEMBER}
    assert (await ana.post("/api/fixos", json=rent)).status_code == 200
    casa.now = MORNING
    await deliver(casa, ana, "nheww, o aluguel está atrasado?", "a", EVENING, say("Não, Ana: é hoje."))
    assert "waits: 2026-11 on 2026-11-30" in casa.llm.last_context and "(late)" not in casa.llm.last_context
    await deliver(casa, ana, "nheww, e agora?", "b", MORNING, say("Venceu ontem, Ana."))
    assert "2026-11-30 (late)" in casa.llm.last_context


async def test_what_was_added_with_the_form_while_a_message_waited_is_not_what_it_is_about(casa, ana, bruno):
    form = {"kind": "expense", "date": "2026-11-30", "description": "", "category": "Restaurantes", "method": "pix", "person": 2}
    for moment, key, shop, amount in ((at("2026-11-30T22:10"), "a", "Sabor Mineiro", "45,00"), (MORNING, "b", "Café Aurora", "8,00")):
        casa.now = moment
        answer = await bruno.post("/api/entries", json=form | {"key": f"message-{key}", "counterparty": shop, "amount": amount, "description": shop})
        assert answer.status_code == 201, answer.text
    await deliver(casa, ana, "foi 54, não 45", "c", EVENING, say("-"))
    [shown] = casa.llm.routed
    assert "- 30/11 22:10 Bruno: " in shown and "Sabor Mineiro" in shown and "Café Aurora" not in shown
